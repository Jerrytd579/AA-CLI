"""Check inventory filters and require the selected portal label before use."""

import unittest
from unittest.mock import Mock, patch

from PIL import Image

from aa_cli.config.levels import PORTALS
from aa_cli.modes.portal import portal_card, search_word, verified_use
from aa_cli.vision.reading import Word


class PortalSearch(unittest.TestCase):
    def test_catalog_filters(self):
        queries = [search_word(name) for name in PORTALS]
        self.assertEqual(len(set(queries)), len(PORTALS))
        self.assertEqual(search_word("Shibuya Portal"), "shibuya")
        self.assertEqual(search_word("Demon Leader's Portal"), "demon")
        with self.assertRaises(ValueError):
            search_word("Shibuya District")

    def test_scrolled_labels(self):
        with patch(
            "aa_cli.modes.portal.region_words",
            return_value=[Word("Shibuya District", 0.27, 0.5), Word("ShibuyaPortal", 0.45, 0.59)],
        ):
            x, y = portal_card(None, None, "Shibuya Portal")
            self.assertAlmostEqual(x, 0.45)
            self.assertAlmostEqual(y, 0.55)

    @patch("aa_cli.modes.portal.player_profile", return_value=None)
    def test_use_requires_matching_title_and_green_button(self, _):
        frame = Image.new("RGB", (800, 600), "lime")
        reader = Mock()
        point = (332 / 800, 418 / 600)
        for gap, name in ((264, "Shibuya Portal"), (242, "Puppet Portal")):

            def line(image, box, threshold):
                return {407: "Use", 418 - gap - 11: name}.get(box[1], "")

            reader.line.side_effect = line
            self.assertTrue(verified_use(frame, reader, name, point))
            self.assertFalse(verified_use(frame, reader, "Noble Portal", point))
            self.assertFalse(verified_use(Image.new("RGB", frame.size, "red"), reader, name, point))
