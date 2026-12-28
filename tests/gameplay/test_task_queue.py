"""The queue can be checked without opening a player or clicking a real result."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from aa_cli.cli import Shell
from aa_cli.config.commands import words
from aa_cli.config.levels import Levels
from aa_cli.config.plan import Plan
from aa_cli.config.settings import Settings
from aa_cli.config.tasks import Task, TaskBook, validate_queue
from aa_cli.gameplay import handoff
from aa_cli.gameplay.live import Run
from aa_cli.gameplay.recovery import complete_match
from aa_cli.gameplay.session import Live
from aa_cli.vision.field import MatchOver


class FarmQueue(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.levels = Levels(self.root)
        self.book = TaskBook(self.root, self.levels)
        self.live = Live(Settings.load(self.root))

    def task(self, text, lane=50):
        return Task.parse(text, self.levels, Plan(lane_percent=lane))

    def test_command_edits_save_independent_priorities_without_dispatching(self):
        with patch("aa_cli.cli.StopKey"):
            shell = Shell(self.live.settings)
            self.addCleanup(shell.close)
            shell.execute(words("queue add repeat daily challenge"))
            shell.execute(words("plan lane 34"))
            shell.execute(words("queue add repeat infinite Ant Kingdom --solo --wave 50 --runs 2"))
            shell.execute(words("queue add repeat summer --multiplayer"))
            shell.execute(words("queue move 2 1"))
            first, second, last = self.book.load()
            self.assertEqual(first.plan.lane_percent, 34)
            self.assertEqual(first.options.wave_goal, 50)
            self.assertEqual(second.plan, Plan())
            self.assertTrue(last.options.multiplayer)
            self.assertIsNone(shell.live.session)
            shell.execute(words("queue remove 1"))
            shell.execute(words("queue replace 1 summer"))
            self.assertIn("1. summer", shell.execute(["queue"]))
            for line in (
                "queue add stop",
                "queue add plan reset",
                "queue add queue start",
                "queue move 1 0",
            ):
                with self.assertRaises(ValueError):
                    shell.execute(words(line))
            self.assertEqual(len(self.book.load()), 2)
            shell.execute(["queue", "clear"])
            self.assertEqual(self.book.load(), [])

    def test_reject_corrupt_or_unreachable_work_before_input(self):
        self.book.path.write_text('[{"command":"exit","plan":[]}]', encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "Task 1"):
            self.book.load()
        with self.assertRaises(ValueError):
            self.live.start_queue([])
        last = self.task("repeat summer")
        for first in (
            "repeat challenge",
            "repeat summer --loss-streak 2",
            "dungeon keys",
            "dungeon",
            "repeat dungeon --runs 1",
        ):
            with self.subTest(first=first), self.assertRaisesRegex(ValueError, "Task 1"):
                self.live.start_queue([self.task(first), last])
        self.assertIsNone(self.live.session)
        validate_queue([self.task("repeat dungeon --keys 1"), self.task("repeat daily challenge"), last])

    def play(self, first="repeat summer --runs 1", *, result="Victory", stop=None, lobby=True):
        tasks = [self.task(first), self.task("daily challenge", 35)]
        sessions = []

        def route(run):
            sessions.append(run)
            if len(sessions) == 1:
                run.desktop = Mock()
                run.reader = Mock()
            if result:
                complete_match(run, MatchOver(result))
            return result or "No dungeon hearts left"

        with (
            patch("aa_cli.gameplay.session.threading.Thread.start") as start,
            patch.object(Run, "run", autospec=True, side_effect=route),
            patch.object(Run, "save_match"),
            patch.object(Run, "wait"),
            patch.object(handoff, "return_lobby", side_effect=stop) as landing,
            patch.object(handoff, "capture"),
            patch.object(handoff, "confirmed_lobby", return_value=lobby),
        ):
            self.live.start_queue(tasks)
            start.assert_called_once()
            self.live._run_queue(tasks)
        return sessions, landing

    def test_new_run_after_confirmed_lobby_shares_only_input_and_reader(self):
        (a, b), landing = self.play()
        landing.assert_called_once_with(a, dismiss=None)
        self.assertEqual([a.queue_position, b.queue_position], [(1, 2), (2, 2)])
        self.assertEqual(a.session_id, b.session_id)
        self.assertTrue(a.result_confirmed and b.result_confirmed)
        self.assertIs(a.control, b.control)
        self.assertIs(a.cancel, b.cancel)
        self.assertIs(a.desktop, b.desktop)
        self.assertIs(a.reader, b.reader)
        self.assertIsNot(a.progress, b.progress)
        self.assertEqual((a.completed, b.completed, b.plan.lane_percent), (1, 1, 35))
        self.assertIn("Queue complete", b.message)

    def test_early_return_and_loss_guard_do_not_click_lobby(self):
        for arguments in (
            dict(result=None),
            dict(first="repeat summer --runs 1 --loss-streak 1", result="Defeat"),
        ):
            sessions, landing = self.play(**arguments)
            self.assertEqual(len(sessions), 1)
            landing.assert_not_called()
            self.assertIn("Queue stopped", self.live.message)

    def test_finish_stop_and_lobby_change_during_handoff(self):
        for stop in (
            lambda r, **kw: r.cancel.set(),
            lambda r, **kw: setattr(r.progress, "finish_requested", True),
        ):
            sessions, landing = self.play(stop=stop)
            landing.assert_called_once()
            self.assertEqual(len(sessions), 1)
        with self.assertLogs(level="ERROR"):
            sessions, landing = self.play(lobby=False)
        self.assertEqual(len(sessions), 1)
        self.assertIn("Next task withheld", self.live.message)
