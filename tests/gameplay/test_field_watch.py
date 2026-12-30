"""Fast waiting still gives ambiguous screens, results and votes their usual checks."""

from threading import Event
from unittest import TestCase
from unittest.mock import Mock, patch

from aa_cli.gameplay.live import Run
from aa_cli.vision.field import MatchOver
from aa_cli.vision.signals import FIELD
from tests.support.screens import game


class WatchReadings(TestCase):
    def setUp(self):
        r = self.run_game = Run(None, "Summer Hunt", Event())
        r.visual_mode = True
        r.phase = "abilities"
        r.entering = False
        r.desktop = Mock()
        r.reader = Mock()
        r.frame = game()
        r.desktop.capture.return_value = r.frame
        r.clock = Mock(return_value=50)
        r.placement_scan = Mock(return_value=[FIELD])

    def test_watch_uses_targeted_reads_except_for_ambiguous_or_scheduled_checks(self):
        r = self.run_game
        self.assertEqual(r.watch_scan(r.frame), [FIELD])
        r.placement_scan.return_value = None
        self.assertIsNone(r.watch_scan(r.frame))
        r.placement_scan.return_value = [FIELD]
        r.clock.return_value = 65
        r.manager.schedule.upcoming = Mock(return_value=True)
        self.assertEqual(r.watch_scan(r.frame), [FIELD])
        r.manager.schedule.upcoming.return_value = False
        self.assertIsNone(r.watch_scan(r.frame))
        self.assertEqual(r.watch_scan(r.frame), [FIELD])
        r.reset_match()
        self.assertIsNone(r.next_field_detail)

    def test_result_and_vote_take_priority_over_a_clear_field_scan(self):
        r = self.run_game
        r.check_match_end = Mock(side_effect=[None, MatchOver("Defeat")])
        with patch("aa_cli.modes.summer.vote", return_value=True) as vote:
            with self.assertRaises(MatchOver):
                r.read(scan=r.watch_scan)
        vote.assert_called_once_with(r, r.frame)
        r.placement_scan.assert_not_called()
        r.reader.assert_not_called()
