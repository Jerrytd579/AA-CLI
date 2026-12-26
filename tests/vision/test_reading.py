"""Follow one observation from a cropped screenshot back to its point on the full image."""

import unittest
from unittest.mock import Mock

from PIL import Image

from aa_cli.vision.reading import (
    Word,
    is_reference_frame,
    read_key,
    read_letters,
    region_words,
    supports_lines,
    words_from_crop,
)


class ReadingTests(unittest.TestCase):
    def test_label_comparison_keeps_the_requested_crop_and_confidence(self):
        reader = Mock()
        frame = Image.new("RGB", (800, 600))
        box = (40, 80, 120, 110)
        reader.line.return_value = "Room #12"
        self.assertEqual(read_key(reader, frame, box, 0.76), "room12")
        reader.line.assert_called_once_with(frame, box, 0.76)
        reader.line.reset_mock()
        reader.line.return_value = "Play Here (3)"
        self.assertEqual(read_letters(reader, frame, box, 0.65), "playhere")
        reader.line.assert_called_once_with(frame, box, 0.65)
        reader.line.return_value = ""
        self.assertEqual(read_key(reader, frame, box, 0.76), "")
        self.assertEqual(read_letters(reader, frame, box, 0.65), "")

    def test_word_centers_return_to_full_frame_coordinates(self):
        # A half-width and quarter-height point in a 200 x 100 crop maps to
        # (400, 150). The output fractions depend on the original image.
        for size in ((800, 600), (1200, 900)):
            with self.subTest(size=size):
                frame = Image.new("RGB", size)
                reader = Mock(return_value=[Word("Start", 0.5, 0.25)])
                box = (300, 125, 500, 225)
                expected = [Word("Start", 400 / size[0], 150 / size[1])]
                self.assertEqual(region_words(frame, reader, box), expected)
                crop = reader.call_args.args[0]
                self.assertEqual(crop.size, (200, 100))
                self.assertEqual(words_from_crop(frame, reader, crop, box[:2]), expected)

    def test_fixed_readers_need_an_image_in_reference_coordinates(self):
        self.assertFalse(is_reference_frame(None))
        self.assertFalse(is_reference_frame(Mock(size=(800, 600))))
        self.assertFalse(is_reference_frame(Image.new("RGB", (1200, 900))))
        self.assertTrue(is_reference_frame(Image.new("RGB", (800, 600))))

    def test_whole_frame_only_reader_does_not_claim_line_support(self):
        class LocalReader:
            def line(self, frame, box, threshold):
                return "Start"

        self.assertTrue(supports_lines(LocalReader()))
        self.assertFalse(supports_lines(None))
        self.assertFalse(supports_lines(lambda frame: []))
        self.assertFalse(supports_lines(Mock()))
