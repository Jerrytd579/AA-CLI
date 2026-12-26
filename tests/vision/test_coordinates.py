"""Follow an observed hotbar slot from the reference image to a second monitor."""

import unittest

from PIL import Image

from aa_cli.config.fixed import hotbar_center, normalized, reference_pixel
from aa_cli.desktop.viewport import screen_point
from aa_cli.vision.field import Card
from aa_cli.vision.reading import same_reference_size


class CoordinateTests(unittest.TestCase):
    def test_hotbar_geometry_is_independent_of_price_and_empty_neighbors(self):
        for slot, x in enumerate((239, 303, 367, 431, 495, 559), 1):
            with self.subTest(slot=slot):
                self.assertEqual(hotbar_center(slot), (x, 543))
                for cost in (None, 800):
                    card = Card.from_slot(slot, cost)
                    self.assertEqual(card.slot, slot)
                    self.assertEqual(card.cost, cost)
                    self.assertEqual(reference_pixel((card.x, card.y)), (x, 543))

    def test_reading_and_input_use_different_coordinate_spaces(self):
        # The screenshot origin is always (0, 0). This player's physical
        # origin is to the left of the primary display.
        center = normalized((400, 300))
        self.assertEqual(center, (0.5, 0.5))
        self.assertEqual(reference_pixel(center), (400, 300))
        self.assertEqual(screen_point(center, (-1320, 60, 1200, 900)), (-720, 510))

    def test_comparisons_require_two_reference_images(self):
        frame = Image.new("RGB", (800, 600))
        larger = Image.new("RGB", (1200, 900))
        self.assertTrue(same_reference_size(frame, frame.copy()))
        self.assertFalse(same_reference_size(frame, larger))
        self.assertFalse(same_reference_size(larger, frame))
        self.assertFalse(same_reference_size(larger, larger.copy()))
