"""The same result rules must govern every mode before it can request a replay."""

import threading
import unittest
from unittest.mock import Mock, patch

from aa_cli.config.commands import RunOptions
from aa_cli.gameplay.goals import FarmProgress
from aa_cli.gameplay.live import Run
from aa_cli.gameplay.recovery import complete_match
from aa_cli.gameplay.session import Live
from aa_cli.modes import summer
from aa_cli.vision.field import MatchOver
from tests.support.screens import Lines, game


class MatchGoals(unittest.TestCase):
    def test_repeat_claims_final_rewards_as_play(self):
        run = Run(None, "Summer Hunt", threading.Event(), "repeat", options=RunOptions(wins=2, runs=6))
        run.desktop = Mock()
        run.desktop.capture.return_value = game()
        run.reader = Lines()
        run.play_field = Mock(
            side_effect=[MatchOver(x) for x in ("Match results", "Victory", "Defeat", "Victory")]
        )
        modes = []
        with (
            patch.object(summer, "enter"),
            patch.object(summer, "active", return_value=False),
            patch("aa_cli.navigation.results.replay_match", side_effect=lambda r: modes.append(r.mode)),
        ):
            self.assertEqual(summer.farm(run), "Victory")
        self.assertEqual(modes, ["repeat", "repeat", "repeat", "play"])
        self.assertEqual((run.completed, run.progress.wins, run.progress.losses), (4, 2, 1))
        self.assertIn("Win goal", run.progress.reason)

    def test_generic_title_checked_on_same_frame_without_input(self):
        run = Run(None, "Challenge", threading.Event(), "repeat", options=RunOptions(loss_streak=1))
        run.desktop = Mock()
        run.reader = Lines()
        run.frame = game()
        run.reader.line = Mock(return_value="DEFEAT")
        result = complete_match(run, MatchOver("Match results"))
        self.assertEqual(str(result), "Defeat")
        self.assertEqual(run.mode, "play")
        run.desktop.capture.assert_not_called()

    def test_unknown_breaks_loss_streak_and_counts_toward_run_limit(self):
        progress = FarmProgress(RunOptions(loss_streak=2, runs=3))
        for n, event in enumerate(("Defeat", "Match results", "Defeat"), 1):
            progress.record(event, n)
        self.assertEqual(progress.loss_streak, 1)
        self.assertEqual(progress.wins, 0)
        self.assertIn("Run limit", progress.reason)

    def test_finish_request_preserves_the_current_match(self):
        live = Live(None)
        run = live.session = Run(None, "Snowy Town Infinite", threading.Event(), "repeat")
        live.thread = Mock()
        live.thread.is_alive.return_value = True
        live.finish()
        self.assertEqual(run.mode, "repeat")
        self.assertFalse(run.cancel.is_set())
        complete_match(run, MatchOver("Defeat"))
        self.assertEqual(run.mode, "play")
        self.assertTrue(run.progress.reason)

    def test_no_limits_leave_repeat_running(self):
        run = Run(None, "Challenge", threading.Event(), "repeat")
        for _ in range(8):
            complete_match(run, MatchOver("Defeat"))
            run.reset_match()
        self.assertEqual(run.mode, "repeat")
        self.assertEqual(run.completed, 8)
        self.assertFalse(run.progress.reason)
