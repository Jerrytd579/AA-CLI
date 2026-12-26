"""Check both the party choice and the visible privacy controls before a solo start."""

import unittest
from unittest.mock import Mock, patch

from PIL import Image

from aa_cli.navigation.party import restrict_room, solo_host, solo_vote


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
