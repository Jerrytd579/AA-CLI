"""Script the boss inventory around real Dungeon decisions, receipts and goal checks."""

import csv
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from unittest.mock import Mock, patch

from aa_cli.config.commands import RunOptions
from aa_cli.config.fixed import reference_pixel
from aa_cli.config.levels import Levels
from aa_cli.config.plan import Plan
from aa_cli.config.settings import Settings
from aa_cli.config.tasks import Task
from aa_cli.gameplay.checkpoints import Position, QueueCheckpoint, save_progress
from aa_cli.gameplay.live import Run
from aa_cli.modes.dungeon import rewards
from aa_cli.modes.dungeon import run as dungeon
from aa_cli.storage.history import recent
from aa_cli.storage.statistics import report
from tests.support.screens import game


class ChestTargets(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.clicks = []
        self.now = 0

    def simulate(self, states, *, key_limit=3, **goals):
        options = RunOptions(key_limit=key_limit, **goals)
        self.run = run = Run(Settings.load(self.root), "Dungeon", Event(), "repeat", options=options)
        run.desktop = Mock()
        run.reader = Mock()
        run.completed = 1
        run.track_history = True
        run.clock = lambda: self.now
        levels = Levels(self.root)
        flag = options.resource.replace("_", "-")
        task = Task.parse(
            f"repeat dungeon --keys {key_limit} --{flag} {goals[options.resource]}", levels, Plan()
        )
        run.queue_position = (1, 2)
        run.checkpoint = QueueCheckpoint(self.root, [task, Task.parse("challenge", levels, Plan())])
        run.checkpoint.begin(run)
        frames = iter(states)
        frame = game()

        def wait(pause):
            self.now += pause

        def capture():
            frame.info["step"] = next(frames)
            return frame

        def confirm(point, verify):
            self.assertTrue(verify(frame))
            self.clicks.append(reference_pixel(point))
            return True

        def chest_count(current, reader, y):
            pair = current.info["step"]
            value = pair[0 if y == 336 else 1]
            return f"x{value}" if value is not None else None

        def route(current, reader, *args, **kwargs):
            if current.info["step"] == "key":
                return "usekey", (0.5, 0.5)
            return rewards.chests(current, reader, title="openchests")

        run.wait = wait
        run.desktop.capture.side_effect = capture
        run.desktop.confirmed_click.side_effect = confirm
        with (
            patch.object(dungeon, "board", return_value=False),
            patch.object(dungeon, "dungeon_reward", return_value=False),
            patch.object(dungeon, "leave_prompt", side_effect=lambda f, r: f.info["step"] == "finish"),
            patch.object(dungeon, "entry_menu", side_effect=lambda f, r: f.info["step"] == "lobby"),
            patch.object(dungeon, "route", side_effect=route),
            patch.object(rewards, "room_depth", return_value=20),
            patch.object(rewards, "green", return_value=True),
            patch.object(rewards, "chest_count", side_effect=chest_count),
            patch.object(dungeon, "return_lobby", side_effect=AssertionError("Unexpected new key route")),
        ):
            message = dungeon.farm(run)
        save_progress(run)
        return message

    def test_rare_goal_completes_inventory_without_a_new_key_or_extra_match(self):
        message = self.simulate(
            [(2, 2), (2, 2), (1, 1), (1, 2), (None, 2), (0, 2), (0, 1), (0, 0), "finish", "lobby"],
            rare_chests=1,
        )
        run = self.run
        self.assertTrue(run.task_complete)
        self.assertEqual(run.checkpoint.read(), Position(2))
        self.assertIn("Rare chests", message)
        self.assertEqual((run.dungeon_keys_used, run.dungeon_clears), (0, 1))
        self.assertEqual((run.progress.chests, run.progress.rare_chests), (4, 2))
        self.assertEqual(self.clicks, [(583, 319)] * 2 + [(583, 258)] * 2 + [(553, 407), (320, 344)])
        history = report(self.root, "session")
        self.assertEqual((history.total.completed, history.total.interrupted), (0, 0))
        self.assertEqual((history.total.rare_chests, history.total.regular_chests), (2, 2))
        self.assertEqual(list(history.total.recent_rewards), ["Rare", "Rare", "Regular", "Regular"])
        (row,) = csv.DictReader(history.export(self.root).read_text(encoding="utf-8-sig").splitlines())
        self.assertEqual((row["Rare chests opened"], row["Regular chests opened"]), ("2", "2"))
        self.assertEqual(recent(self.root).count("Opened one"), 4)
        self.assertEqual(run.completed, 1)

    def test_total_includes_both_kinds_and_respects_a_zero_key_budget(self):
        self.simulate([(1, 1), (0, 1), (0, 0), "finish", "lobby"], key_limit=0, chests=2)
        self.assertTrue(self.run.task_complete)
        self.assertTrue(self.run.progress.chest_goal_met)
        self.assertEqual(self.run.progress.rare_chests, 1)
        self.assertEqual(self.run.dungeon_keys_used, 0)

    def test_exhausted_key_budget_does_not_claim_or_advance_unmet_goal(self):
        message = self.simulate([(0, 1), (0, 0), "finish", "lobby"], key_limit=0, rare_chests=1)
        self.assertIn("before chest goal", message)
        self.assertFalse(self.run.task_complete)
        self.assertFalse(self.run.progress.chest_goal_met)
        self.assertEqual(self.run.dungeon_keys_used, 0)
        with self.assertRaisesRegex(ValueError, "keys or attempts"):
            self.run.checkpoint.read()

    def test_stuck_counter_never_adds_an_opening_or_repeats_a_press(self):
        with self.assertRaisesRegex(ValueError, "count change unconfirmed"):
            self.simulate([(0, 4)] * 40, chests=1)
        self.assertEqual(self.clicks, [(583, 258)])
        self.assertEqual(self.run.progress.chests, 0)
        self.assertFalse(report(self.root).levels)
