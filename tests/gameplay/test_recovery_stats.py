"""Verify the worker's incident boundaries without a real player or wall-clock delays."""

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from unittest.mock import Mock, patch

from aa_cli.config.settings import Settings
from aa_cli.desktop.control import InputStalled
from aa_cli.gameplay.errors import CameraMismatch, LobbyReturn, PlacementBlocked
from aa_cli.gameplay.live import Run
from aa_cli.gameplay.recovery import prepare_reentry
from aa_cli.gameplay.recovery_stats import cause
from aa_cli.gameplay.session import Live
from aa_cli.navigation.movement import WalkBlocked
from aa_cli.storage.recoveries import recovery_report


class Incidents(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.run = run = Run(Settings.load(self.root), "Walled City Act 2", Event(), mode="repeat")
        self.tracker = run.recovery_stats
        self.now = 100
        run.clock = lambda: self.now
        self.tracker.connect(run)

    def test_three_retries_and_lobby_return_close_once_after_confirmed_deployment(self):
        run, stats = self.run, self.tracker
        stats.begin(run, PlacementBlocked("private window text"))
        for error in (WalkBlocked("no movement"), CameraMismatch("shifted")):
            self.now += 20
            stats.begin(run, error)
            stats.retry()
        prepare_reentry(run, LobbyReturn("lobby"))
        run.control.idle += 10
        self.now += 50
        self.assertIn("1m 20s", stats.current(run))
        self.assertEqual(stats.total.incidents, 0)
        self.assertEqual(stats.pending.retries, 3)
        live = Live(run.settings)
        live.session = run
        self.assertIn("Retries 3", live.status())
        run.record_tower(1, (0.4, 0.5))
        stats.close(run, "Result")
        saved = recovery_report(self.root, "session")
        self.assertEqual((saved.total.incidents, saved.total.seconds, saved.total.retries), (1, 80, 3))
        self.assertEqual(saved.total.causes, {"Placement": 1})
        self.assertEqual(saved.total.outcomes, {"Resumed": 1})
        self.assertNotIn("private", (self.root / "recovery.jsonl").read_text())

    def test_disconnect_is_pending_until_reentry_reaches_field_management(self):
        run, stats = self.run, self.tracker
        stats.begin(run, disconnect=True)
        prepare_reentry(run, LobbyReturn("back"))
        self.assertEqual(stats.total.incidents, 0)
        run.placement_pass_done = Mock(return_value=True)
        run.placements_only = True
        run.manage_field()
        self.assertEqual(stats.total.causes, {"Disconnect": 1})
        self.assertEqual(stats.total.outcomes, {"Resumed": 1})
        self.assertEqual(stats.total.retries, 1)

    def test_f8_stops_pending_wait_without_marking_a_failure_or_success_rate(self):
        run, stats = self.run, self.tracker
        stats.begin(run, InputStalled("no input"))
        run.cancel.set()
        run.run = Mock(side_effect=InterruptedError("Stopped"))
        self.assertFalse(run.worker())
        self.assertEqual(stats.total.outcomes, {"Stopped": 1})
        self.assertEqual(stats.total.rate, "—")
        self.assertEqual(stats.total.causes, {"Stall": 1})

    def test_unwritable_log_does_not_mask_the_original_outcome(self):
        self.assertEqual(cause(CameraMismatch("moved")), "View")
        self.tracker.begin(self.run, LobbyReturn("lobby"))
        with (
            patch("aa_cli.gameplay.recovery_stats.append_recovery", side_effect=OSError),
            self.assertLogs("aa_cli.gameplay.recovery_stats", level="WARNING"),
        ):
            self.tracker.close(self.run, "Blocked")
        self.assertEqual(self.tracker.total.outcomes, {"Blocked": 1})
        self.assertIsNone(self.tracker.pending)
