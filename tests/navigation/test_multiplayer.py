"""Distinguish party choices and wait for other players after a ready vote."""

import unittest
from unittest import mock

from aa_cli.config.commands import words
from aa_cli.gui.model import command
from aa_cli.modes import stadium
from aa_cli.navigation import party


class Reader:
    def __init__(self, labels):
        self.labels = labels  # left edge and centre y of each OCR box

    def line(self, frame, box, score):
        return self.labels.get((box[0], (box[1] + box[3]) // 2), "")


class Multiplayer(unittest.TestCase):
    def test_two_button_prompt(self):
        for y in (356, 326):
            reader = Reader({(278, y): "Play Here", (405, y): "Find Match"})
            self.assertEqual(party.find_match(None, reader), (465, y))

    def test_misty_three_button_prompt_clicks_middle(self):
        reader = Reader({(236, 360): "Play Here", (350, 360): "Find Match"})
        self.assertEqual(party.find_match(None, reader), (400, 326))

    def test_both_labels_required(self):
        self.assertIsNone(party.find_match(None, Reader({(405, 356): "Find Match"})))

    def test_flag_and_gui(self):
        self.assertEqual(words("raid Some Map Act 1 --multiplayer")[-1], "--multiplayer")
        self.assertTrue(command("challenge", "Repeat", "Multiplayer").endswith("--multiplayer"))
        self.assertNotIn("--multiplayer", command("dungeon", party="Multiplayer"))

    def test_stadium_never_starts_locally(self):
        run = mock.Mock(multiplayer=True)
        with mock.patch.object(party, "find_match", return_value=None):
            with self.assertRaisesRegex(ValueError, "Nothing was started"):
                stadium.start_room(run, 3)
        run.desktop.confirmed_click.assert_not_called()


if __name__ == "__main__":
    unittest.main()
