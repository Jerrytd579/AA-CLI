"""Check both the party choice and the visible privacy controls before a solo start."""

import unittest
from unittest.mock import Mock, patch

from PIL import Image

from aa_cli.config.fixed import START, normalized
from aa_cli.navigation.party import restrict_room, solo_host, solo_vote, start_solo


class Solo(unittest.TestCase):
    frame = Image.new("RGB", (800, 600))

    def test_host_requires_both_labels(self):
        reader = Mock()
        for count, host, ok in [
            ("1/4", "You (Host)", True),
            ("2/4", "You (Host)", False),
            ("1/4", "Other (Host)", False),
            ("", "", False),
        ]:
            reader.line.side_effect = [count, host]
            self.assertEqual(solo_host(self.frame, reader), ok)

    def test_host_still_alone_after_moving_the_mouse(self):
        run = Mock()
        run.desktop.capture.return_value = self.frame
        run.reader.line.side_effect = ["1/4", "You (Host)"] * 2
        run.desktop.confirmed_click.side_effect = lambda point, verify: verify(self.frame)
        self.assertTrue(start_solo(run, START))
        self.assertEqual(run.reader.line.call_count, 4)
        self.assertEqual(run.desktop.confirmed_click.call_args.args[0], normalized(START))

    @patch("aa_cli.navigation.party.locate", return_value=True)
    def test_second_player_before_start_only_cancels_if_room_still_visible(self, locate):
        for after_hover, expected in (("Cancel", [normalized((400, 526))]), ("", [])):
            with self.subTest(button=after_hover):
                run = Mock()
                run.desktop.capture.return_value = self.frame
                # Read the room, move to Start, see the second player, then
                # read Cancel before and after moving to that button.
                run.reader.line.side_effect = [
                    "1/4",
                    "You (Host)",
                    "2/4",
                    "You (Host)",
                    "Cancel",
                    after_hover,
                ]
                clicks = []

                def confirmed_click(point, verify):
                    if not verify(self.frame):
                        return False
                    clicks.append(point)
                    return True

                run.desktop.confirmed_click.side_effect = confirmed_click
                with self.assertRaisesRegex(ValueError, "Start withheld"):
                    start_solo(run, START)
                self.assertEqual(clicks, expected)

    @patch("aa_cli.navigation.party.travelling", return_value=True)
    def test_automatic_transfer_never_clicks_cancel(self, travelling):
        run = Mock()
        run.desktop.capture.return_value = self.frame
        run.reader.line.side_effect = ["1/4", "You (Host)"]
        run.desktop.confirmed_click.return_value = False
        self.assertFalse(start_solo(run, START))
        run.desktop.confirmed_click.assert_called_once()
        travelling.assert_called_once_with(self.frame, run.reader)

    @patch("aa_cli.navigation.party.ballot")
    def test_opening_only(self, ballot):
        reader = Mock()
        for kind, count, ok in [
            ("start", "0/1", True),
            ("start", "0/2", False),
            ("skip", "0/1", False),
            ("start", "", False),
        ]:
            ballot.return_value = (kind, None)
            reader.line.return_value = count
            self.assertEqual(solo_vote(self.frame, reader), ok)

    @patch("aa_cli.navigation.party.friends_only", return_value=None)
    def test_unreadable_checkbox(self, state):
        run = Mock()
        with self.assertRaises(ValueError):
            restrict_room(run)
        run.desktop.confirmed_click.assert_not_called()
