"""Follow result-sheet credits through Repeat, history, alerts and queue resume."""

import csv
import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from unittest.mock import Mock, patch

from PIL import Image

from aa_cli.cli import Shell
from aa_cli.config.commands import RunOptions, parse_run, words
from aa_cli.config.levels import Levels
from aa_cli.config.plan import Plan
from aa_cli.config.settings import Settings
from aa_cli.config.tasks import Task, validate_queue
from aa_cli.gameplay.alerts import AlertChannel, summary
from aa_cli.gameplay.checkpoints import Position, QueueCheckpoint
from aa_cli.gameplay.handoff import ready_for_next
from aa_cli.gameplay.live import Run
from aa_cli.gameplay.recovery import complete_match, credit_currencies
from aa_cli.gui.model import command
from aa_cli.navigation.results import replay_match
from aa_cli.storage.files import read_json, write_json
from aa_cli.storage.history import recent
from aa_cli.storage.statistics import report
from aa_cli.vision.field import MatchOver
from aa_cli.vision.reading import Reader
from tests.support.events import EventReader, gem_result
from tests.support.files import REPORTS, gameplay_image
from tests.support.screens import Lines, word

LEVEL = "Walled City Act 2"


class RewardTasks(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.settings = Settings.load(self.root)
        self.levels = Levels(self.root)

    def task(self, line):
        return Task.parse(line, self.levels, Plan())

    def test_run_form_and_console_reach_the_same_live_options_as_queue(self):
        shell = Shell(self.settings)
        self.addCleanup(shell.close)
        for route, goal in (
            ("infinite Navy Bay", "gems"),
            ("story Walled City 2", "gold"),
            ("dungeon", "chests"),
            ("dungeon", "rare_chests"),
            ("summer", "pearls"),
        ):
            with (
                self.subTest(goal=goal),
                patch.object(shell, "prepare_live"),
                patch("aa_cli.gameplay.session.threading.Thread.start") as start,
            ):
                text = command(route, "Repeat", goals={goal: "12", "loss_streak": "3"})
                expected = self.task(text)
                shell.execute(words(text))
                start.assert_called_once()
                actual = shell.live.session
                self.assertEqual(actual.start_options, expected.options)
                self.assertEqual(actual.level, expected.level)
                self.assertEqual(actual.progress.options.resource, goal)
                self.assertIn("12", shell.execute(["status"]))
                shell.live.thread = None

    def worker(self, line="repeat story Walled City 2 --gems 300"):
        task = self.task(line)
        run = Run(self.settings, task.level, Event(), task.mode, options=task.options)
        run.track_history = True
        run.desktop = Mock()
        run.reader = Lines()
        run.reader.line = lambda frame, box, score: {183: "Waves Completed 15", 145: "Victory"}.get(
            box[0], ""
        )
        run.wait = Mock()
        run.queue_position = (1, 2)
        run.checkpoint = QueueCheckpoint(self.root, [task, self.task("challenge")])
        run.checkpoint.begin(run)
        return run

    def panel(self, run, *lines, after=None):
        run.frame = Image.new("RGB", (800, 600), "#111111")
        run.visual_mode = True
        run.desktop.capture.return_value = run.frame.copy()
        run.reader.full.side_effect = [
            [word(text, 0.45, 0.24 + 0.4 * i) for i, text in enumerate(group)]
            for group in (lines, lines if after is None else after)
        ]

    def test_one_new_receipt_per_match_aggregates_even_when_only_one_goal_is_active(self):
        run = self.worker()
        self.panel(run, "+125 Gems", "Gold +90")
        complete_match(run, MatchOver("Victory"))
        credit_currencies(run)
        self.assertEqual((run.progress.gems, run.progress.gold), (125, 90))
        self.assertEqual(run.mode, "repeat")
        run.desktop.capture.assert_called_once()
        run.desktop.click.assert_not_called()
        self.assertIn("125 / 300", summary(run, "Update"))
        saved = run.checkpoint.read()
        self.assertEqual((saved.runs, saved.gems, saved.gold), (1, 125, 90))
        self.assertIn("125/300 gems", saved.describe(run.checkpoint.tasks))
        resumed = Run(self.settings, LEVEL, Event(), "repeat", options=run.start_options)
        resumed.checkpoint, resumed.queue_position, resumed.track_history = run.checkpoint, (1, 2), True
        resumed.desktop, resumed.reader, resumed.wait = run.desktop, run.reader, run.wait
        saved.restore(resumed)
        self.panel(resumed, "Gems +175", "+40 Gold")
        complete_match(resumed, MatchOver("Victory"))
        self.assertEqual((resumed.mode, resumed.completed, resumed.progress.gems), ("play", 2, 300))
        self.assertEqual(resumed.checkpoint.read(), Position(2))
        self.assertIn("Gems goal reached", resumed.progress.reason)
        self.assertEqual(resumed.progress.gold, 130)
        history = report(self.root)
        self.assertEqual((history.total.completed, history.total.gems, history.total.gold), (2, 300, 130))
        self.assertEqual((history.total.gem_receipts, history.total.gold_receipts), (2, 2))
        self.assertIn("+175 gems", recent(self.root))
        exported = history.export(self.root).read_text(encoding="utf-8-sig").splitlines()
        (row,) = csv.DictReader(exported)
        self.assertEqual((row["Confirmed gems"], row["Confirmed gold"]), ("300", "130"))

    def check_mansion_goal(self, frame, reader):
        """Run the same end check, queue checkpoint, reward and stop path as the worker."""
        run = self.worker("repeat mansion --gems 150")
        run.visual_mode, run.phase, run.reader = True, "abilities", reader
        run.desktop.capture.return_value = frame.copy()
        with self.assertRaises(MatchOver) as caught:
            run.check_match_end(frame)
        complete_match(run, caught.exception)
        credit_currencies(run)
        self.assertEqual((run.completed, run.progress.gems, run.progress.missing_rewards), (1, 150, 0))
        self.assertEqual((run.mode, run.task_complete), ("play", True))
        self.assertEqual(run.checkpoint.read(), Position(2))
        self.assertEqual(report(self.root).total.gems, 150)
        run.phase = "replay"
        replay_match(run)
        run.desktop.confirmed_click.assert_not_called()
        run.desktop.click.assert_not_called()

    def test_mansion_gems_stop_before_next_room(self):
        self.check_mansion_goal(gem_result(), EventReader())

    def test_saved_mansion_gems_stop_before_next_room(self):
        with gameplay_image(REPORTS / "mansion-result.png") as frame:
            self.check_mansion_goal(frame, Reader())

    def test_mansion_cannot_advance_a_different_room_with_the_same_button(self):
        run = self.worker("repeat mansion --gems 400")
        run.reader = EventReader()
        run.frame = gem_result(room=1)
        run.read = Mock(return_value=[])
        run.phase = "replay"
        run.desktop.confirmed_click.side_effect = lambda point, guard: guard(gem_result(room=2))
        with self.assertRaisesRegex(ValueError, "result changed"):
            replay_match(run)
        run.desktop.confirmed_click.assert_called_once()
        run.desktop.click.assert_not_called()

    def test_replay_dispatch_uses_stop_path_before_requesting_another_round(self):
        run = self.worker("repeat story Walled City 2 --gold 40 --runs 9")
        run.checkpoint = run.queue_position = None
        modes = []

        def finish():
            self.panel(run, "+20 Gold")
            raise MatchOver("Defeat")

        run.play_field = Mock(side_effect=finish)
        with (
            patch("aa_cli.gameplay.live.enter_match"),
            patch(
                "aa_cli.gameplay.live.replay_match", side_effect=lambda session: modes.append(session.mode)
            ),
        ):
            self.assertEqual(run.run(offline=run.desktop, reader=run.reader), "Defeat")
        self.assertEqual(modes, ["repeat", "play"])
        self.assertEqual((run.progress.gold, run.completed), (40, 2))
        self.assertTrue(run.task_complete)

    def test_unreadable_goal_holds_queue_even_when_other_currency_was_clear(self):
        run = self.worker()
        for i in range(3):
            run.reset_match()
            self.panel(run, "Gems +500", "Gold +5", after=("Gems +700", "Gold +5"))
            complete_match(run, MatchOver("Victory"))
            self.assertEqual(run.progress.missing_rewards, i + 1)
        self.assertEqual((run.progress.gems, run.progress.gold), (0, 15))
        self.assertEqual(run.mode, "play")
        self.assertFalse(run.task_complete)
        self.assertIn("three unreadable", run.progress.reason)
        self.assertFalse(ready_for_next(run))
        with self.assertRaisesRegex(ValueError, "safety limit"):
            run.checkpoint.read()
        channel = Mock()
        AlertChannel.ended(channel, run, False)
        channel.send.assert_called_once_with(run, "Currency rewards unreadable", problem=True, final=True)
        run.desktop.confirmed_click.assert_not_called()

    def test_miss_streak_resets_on_the_requested_currency_and_caps_still_apply(self):
        run = self.worker("repeat story Walled City 2 --gold 1000 --runs 4")
        for n, text in enumerate(("Gold 5", "+50 Gold", "Gold 55", "Gold 110"), 1):
            run.reset_match()
            self.panel(run, text)
            complete_match(run, MatchOver("Victory"))
            self.assertEqual(run.progress.missing_rewards, (1, 0, 1, 1)[n - 1])
        self.assertEqual(run.progress.gold, 50)
        self.assertIn("Run limit", run.progress.reason)
        self.assertTrue(run.task_complete)
        self.assertEqual(run.checkpoint.read(), Position(2))

    def test_stopping_between_reads_preserves_match_and_withholds_the_amount(self):
        run = self.worker()
        self.panel(run, "Gems +999")
        run.wait.side_effect = InterruptedError("Stopped")
        with self.assertRaises(InterruptedError):
            complete_match(run, MatchOver("Victory"))
        self.assertEqual((run.progress.gems, run.checkpoint.read().runs), (0, 1))
        row = json.loads((self.root / "matches.jsonl").read_text())
        self.assertNotIn("gems", row)
        self.assertTrue(row["complete"])
        run.desktop.capture.assert_not_called()

    def test_interrupted_match_and_old_result_at_launch_give_no_credit(self):
        run = self.worker()
        self.panel(run, "Gems +500")
        run.save_match("Lobby return")
        run.reset_match()
        run.checkpoint = run.queue_position = None
        run.play_field = Mock(return_value="joined")
        with (
            patch("aa_cli.gameplay.live.enter_match", side_effect=MatchOver("Victory")),
            patch("aa_cli.gameplay.live.replay_match"),
        ):
            run.run(offline=run.desktop, reader=run.reader)
        self.assertEqual((run.progress.gems, run.completed), (0, 0))
        self.assertEqual(report(self.root).total.gem_receipts, 0)
        run.reader.full.assert_not_called()

    def test_legacy_checkpoints_and_impossible_currency_counts(self):
        for line in ("repeat story Walled City 2 --runs 5", "repeat story Walled City 2 --gems 300"):
            run = self.worker(line)
            book = run.checkpoint
            data = read_json(book.path)
            for name in ("gems", "gold"):
                data["position"].pop(name)
            write_json(book.path, data)
            if run.start_options.resource:
                with self.assertRaisesRegex(ValueError, "fields"):
                    book.read()
            else:
                self.assertEqual(book.read(), Position())
            for value in (True, -1, 1000000):
                book.write(Position(runs=1, gold=value))
                with self.assertRaises(ValueError):
                    book.read()

    def test_queue_validation_and_hidden_options(self):
        for route, key in (
            ("infinite Navy Bay", "gems"),
            ("story Walled City 2", "gold"),
            ("dungeon", "rare_chests"),
            ("dungeon", "chests"),
            ("summer", "pearls"),
        ):
            text = command(route, "Repeat", goals={key: "12"})
            task = self.task(text)
            self.assertEqual(task.options.resource, key)
            self.assertEqual(getattr(task.options, key), 12)
            validate_queue([task, self.task("challenge")])
        self.assertEqual(
            command("challenge", "Repeat", goals={"gems": "5", "rare_chests": "7"}), "repeat challenge"
        )
        for line in (
            "repeat story Walled City 2 --gems 1 --gold 2",
            "story Walled City 2 --gold 5",
            "repeat portal Puppet --gems 4",
            "repeat dungeon --gold 50",
            "repeat summer --chests 1",
            "repeat dungeon keys --rare-chests 2",
            "repeat dungeon --chests 0",
            "repeat dungeon --chests 10000",
        ):
            with self.subTest(line=line), self.assertRaises(ValueError):
                self.task(line)
        self.assertEqual(
            parse_run("repeat", "infinite Navy Bay --wave 20 --gems 45000".split())[2],
            {"wave_goal": 20, "gems": 45000},
        )
        with self.assertRaises(ValueError):
            RunOptions(gems=True).validate(LEVEL, "repeat")
