"""Restore only verified queue progress in a new process, never an old game field."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from aa_cli.cli import Shell
from aa_cli.config.levels import Levels
from aa_cli.config.plan import Plan
from aa_cli.config.settings import Settings
from aa_cli.config.tasks import Task
from aa_cli.gameplay.checkpoints import Position, QueueCheckpoint, save_progress
from aa_cli.gameplay.handoff import ready_for_next, verify_resume_lobby
from aa_cli.gameplay.recovery import complete_match
from aa_cli.gameplay.session import Live
from aa_cli.storage.files import write_json
from aa_cli.vision.field import MatchOver
from aa_cli.vision.reading import Reader
from tests.support.files import REPORTS, gameplay_image


class QueueRecovery(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.settings = Settings.load(self.root)
        self.levels = Levels(self.root)
        self.tasks = [self.task("daily challenge"), self.task("repeat summer --runs 5 --pearls 40000")]
        self.book = QueueCheckpoint(self.root, self.tasks)

    def task(self, command):
        return Task.parse(command, self.levels, Plan(lane_percent=37))

    def start(self, *, resume=False):
        live = Live(self.settings)
        with patch("aa_cli.gameplay.session.threading.Thread.start"):
            live.start_queue(self.tasks, resume=resume)
        return live.session

    def test_queued_teams_use_their_own_spa_on_first_field_and_resume(self):
        from aa_cli.config.tasks import TaskBook

        book = TaskBook(self.root, self.levels)
        first_plan = Plan.from_commands(
            [["commander-spa", "0"], ["windsong-spa", "5"], ["elfy-spa", "+3.5"]]
        )
        second_plan = Plan.from_commands([["commander-spa", "9"], ["windsong-spa", "-2"]])
        book.save(
            [
                Task.parse("daily challenge", self.levels, first_plan),
                Task.parse("repeat summer --runs 2", self.levels, second_plan),
            ]
        )
        self.tasks = book.load()
        first = self.start()
        self.assertEqual(first.manager.commander.cooldown, 60)
        self.assertEqual(first.manager.windsong.cooldown, 63)
        self.assertEqual(first.manager.elfy.cooldown, 62.1)
        first.checkpoint.begin(first)
        complete_match(first, MatchOver("Victory"))
        resumed = self.start(resume=True)
        self.assertEqual(resumed.queue_position, (2, 2))
        self.assertEqual(resumed.manager.commander.offsets, (0, 7, 32.7, 39.7))
        self.assertEqual(resumed.manager.windsong.offsets, (0, 5, 29.4, 34.4))
        # An older saved task with no Elfy override must start with no curse.
        self.assertEqual(resumed.manager.elfy.offsets, (0, 5, 30, 35))

    def test_restore_second_task_and_resume_toward_remaining_goals(self):
        first = self.start()
        first.checkpoint.begin(first)
        complete_match(first, MatchOver("Victory"))
        self.assertEqual(self.book.read(), Position(2))
        second = self.start(resume=True)
        second.checkpoint.begin(second)
        complete_match(second, MatchOver("Defeat"))
        second.progress.reward(4947)
        save_progress(second)
        second.placed[2] = 3
        second.progress.finish_requested = True
        complete_match(second, MatchOver("Victory"))
        second.progress.reward(13329)
        save_progress(second)
        restored = self.start(resume=True)
        self.assertTrue(restored.resuming_queue)
        self.assertEqual(restored.queue_position, (2, 2))
        self.assertEqual(restored.plan.lane_percent, 37)
        self.assertEqual(restored.completed, 2)
        self.assertEqual((restored.progress.wins, restored.progress.losses), (1, 1))
        self.assertEqual(restored.progress.pearls, 18276)
        self.assertFalse(restored.progress.finish_requested)
        self.assertFalse(restored.placed)
        self.assertEqual(restored.mode, "repeat")
        complete_match(restored, MatchOver("Victory"))
        restored.progress.reward(23000)
        save_progress(restored)
        self.assertFalse(self.book.path.exists())

    def test_changed_queue_rejected_before_player_preparation(self):
        self.book.write(Position(2, runs=1, losses=1))
        prepare = Mock()
        for changed in (
            [self.task("challenge"), self.tasks[1]],
            [self.tasks[0], Task.parse(self.tasks[1].line, self.levels, Plan())],
            list(reversed(self.tasks)),
        ):
            with self.assertRaises(ValueError):
                Live(self.settings).start_queue(changed, resume=True, prepare=prepare)
        prepare.assert_not_called()
        self.assertEqual(self.book.read().runs, 1)

    def test_dialog_result_and_incorrect_counters_never_trigger_a_start(self):
        self.book.write(Position(2, runs=2))
        saved = json.loads(self.book.path.read_text(encoding="utf8"))
        for field, wrong in (
            ("runs", True),
            ("runs", -1),
            ("task", 0),
            ("task", 3),
            ("wins", 9),
            ("runs", 5),
            ("loss_streak", 2),
            ("pearls", 40000),
            ("missed_payouts", 3),
            ("hold", "?"),
        ):
            with self.subTest(field=field, wrong=wrong):
                write_json(self.book.path, {**saved, "position": {**saved["position"], field: wrong}})
                with self.assertRaises(ValueError):
                    self.book.read()
        self.book.path.write_text('{"tasks":', encoding="utf8")
        with self.assertRaises(ValueError):
            self.start(resume=True)

    def test_older_pearl_guard_and_new_cumulative_misses_resume_separately(self):
        self.book.write(Position(2, runs=2, pearls=4947, missing_rewards=1, missed_payouts=1))
        old = json.loads(self.book.path.read_text(encoding="utf8"))
        del old["position"]["missed_payouts"]
        write_json(self.book.path, old)
        resumed = self.start(resume=True)
        self.assertEqual(resumed.progress.missed_payouts, 1)
        resumed.checkpoint.begin(resumed)
        complete_match(resumed, MatchOver("Victory"))
        resumed.progress.reward(9000)
        save_progress(resumed)
        restored = self.start(resume=True)
        self.assertEqual(restored.progress.pearls, 13947)
        self.assertEqual(restored.progress.missing_rewards, 0)
        self.assertEqual(restored.progress.missed_payouts, 1)
        self.assertIn("1 missed", restored.progress.earnings(restored.level))

    def test_guard_or_partial_resource_task_requires_review(self):
        for text in ("repeat dungeon --keys 1", "portal Puppet", "raid Sand Village 2"):
            with self.subTest(text=text):
                self.tasks = [self.task(text)]
                r = self.start()
                r.checkpoint.begin(r)
                with self.assertRaisesRegex(ValueError, "keys or attempts"):
                    self.start(resume=True)
        self.tasks = [self.task("repeat challenge --runs 2 --loss-streak 1")]
        run = self.start()
        run.checkpoint.begin(run)
        complete_match(run, MatchOver("Defeat"))
        with self.assertRaisesRegex(ValueError, "safety limit"):
            self.start(resume=True)

    def test_failed_return_preserves_next_task_without_replaying_last_result(self):
        run = self.start()
        run.checkpoint.begin(run)
        complete_match(run, MatchOver("Defeat"))
        with (
            patch("aa_cli.gameplay.handoff.return_lobby", side_effect=InterruptedError),
            self.assertRaises(InterruptedError),
        ):
            ready_for_next(run)
        self.assertEqual(self.book.read(), Position(2))

    def test_shell_reports_progress_without_launching(self):
        with patch("aa_cli.cli.StopKey"):
            shell = Shell(self.settings)
            try:
                shell.tasks.save(self.tasks)
                self.book.write(Position(2, runs=1, pearls=8000))
                self.assertIn("8,000 pearls", shell.execute(["queue", "progress"]))
                self.assertIsNone(shell.live.session)
                with (
                    patch.object(shell, "prepare_live") as prepare,
                    patch("aa_cli.gameplay.session.threading.Thread.start"),
                ):
                    shell.execute(["queue", "resume"])
                prepare.assert_called_once()
                self.assertEqual(shell.live.session.completed, 1)
            finally:
                shell.live.thread = None
                shell.close()

    def test_resuming_on_later_row_creates_a_fresh_device_before_routing(self):
        self.book.write(Position(2, runs=1, pearls=4947))
        run = self.start(resume=True)
        run.wait = Mock()
        run.window_description = Mock(return_value="")
        with (
            patch("aa_cli.gameplay.live.Desktop") as device,
            patch("aa_cli.gameplay.live.Reader"),
            patch("aa_cli.gameplay.handoff.clear_lobby", side_effect=[True, True]) as check,
            patch("aa_cli.modes.summer.farm", return_value="new match") as farm,
        ):
            self.assertEqual(run.run(), "new match")
            device.assert_called_once_with(run.cancel)
            self.assertEqual(check.call_count, 2)
            farm.assert_called_once_with(run)
        self.assertEqual(self.book.read().pearls, 4947)

    def test_real_lobby_screens_reject_battle_results_and_dungeon_overlay(self):
        self.book.write(Position(2, runs=1))
        run = self.start(resume=True)
        run.wait = Mock()
        run.desktop = Mock()
        run.reader = Reader()
        frames = []
        for name in (
            "d38-1797999802175141900",
            "d38-1797999803748630100",
            "d38-1797999810204385400",
            "challenge_after",
            "Fiend-City-results",
        ):
            with gameplay_image(REPORTS / (name + ".png")) as image:
                frames.append(image.convert("RGB"))
        run.desktop.capture.side_effect = frames[:2]
        verify_resume_lobby(run)
        for frame in frames[2:]:
            run.desktop.capture.side_effect = [frames[0], frame]
            with self.assertRaises(ValueError):
                verify_resume_lobby(run)
        run.desktop.click.assert_not_called()
        run.desktop.confirmed_click.assert_not_called()
        self.assertEqual(self.book.read().runs, 1)
