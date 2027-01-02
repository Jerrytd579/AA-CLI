"""Exercise the real result boundary, including the reset that clears gameplay counters."""

import json
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from PIL import Image

from aa_cli.config.commands import RunOptions, words
from aa_cli.config.levels import Levels
from aa_cli.config.plan import Plan
from aa_cli.config.settings import Settings
from aa_cli.config.tasks import Task, validate_queue
from aa_cli.gameplay.live import Run
from aa_cli.gameplay.recovery import complete_match
from aa_cli.modes import summer
from aa_cli.modes.summer_rewards import check_reward, check_summary, collecting, pearl_value
from aa_cli.storage.statistics import report
from aa_cli.vision.field import MatchOver
from aa_cli.vision.reading import Reader
from tests.support.events import EventReader, replay_row, summer_summary, with_pearls
from tests.support.files import REPORTS, gameplay_image
from tests.support.screens import Lines, game


class PearlGoals(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        r = self.run_session = Run(
            Settings.load(self.root),
            "Summer Hunt",
            threading.Event(),
            "repeat",
            options=RunOptions(pearls=5000),
        )
        r.desktop = Mock()
        r.wait = Mock()
        r.reader = Lines()
        r.track_history = True
        r.frame = game()
        r.frame.paste((245, 150, 255), (122, 86, 194, 97))
        r.frame.paste((240, 151, 235), (201, 83, 220, 96))
        r.desktop.capture.return_value = r.frame

    def test_new_match_only_one_credit_and_preserve_pre_reset_data(self):
        r = self.run_session
        r.reader.line = Mock(return_value="+5,001")
        r.placed[3] = 4
        r.attempts[3] = 7
        self.assertFalse(check_reward(r, (312, 120)))
        self.assertEqual(r.progress.pearls, 0)
        with collecting(r), patch.object(summer, "replay_point", return_value=(312, 120)):
            complete_match(r, MatchOver("Victory"))
            frame = r.frame
            r.reset_match()
            r.frame = frame
            self.assertTrue(check_reward(r, (312, 120)))
            self.assertFalse(check_reward(r, (312, 120)))
        self.assertEqual(r.progress.pearls, 5001)
        self.assertTrue(r.task_complete)
        self.assertEqual(r.mode, "play")
        self.assertIn("5,001", r.progress.reason)
        t = report(self.root, "session").total
        self.assertEqual((t.wins, t.placements, t.attempts, t.pearls), (1, 4, 7, 5001))
        self.assertEqual(t.pearl_receipts, 1)

    def test_amount_requires_pink_number_icon_plus_sign_and_agreement(self):
        r = self.run_session
        for text in ("5001", "+0", "-400", "+3.45", "+12,34", "Wave 60", "+99 +50"):
            r.reader.line = Mock(return_value=text)
            self.assertIsNone(pearl_value(r.frame, r.reader))
        r.reader.line = Mock(return_value="+4200")
        self.assertIsNone(pearl_value(game(), r.reader))
        plain = r.frame.copy()
        plain.paste((0, 0, 0), (198, 79, 226, 103))
        self.assertIsNone(pearl_value(plain, r.reader))
        r.reader.line = Mock(side_effect=["+5100", "+6100"])
        with collecting(r), patch.object(summer, "replay_point", return_value=(312, 120)):
            self.assertFalse(check_reward(r, (312, 120)))
        self.assertEqual(r.progress.pearls, 0)
        self.assertEqual(r.progress.missing_rewards, 1)

    def test_summary_credit_survives_a_missing_strip_and_repeated_checks(self):
        r = self.run_session
        r.reader = EventReader()
        r.frame = with_pearls(summer_summary(), "+4947", beside_xp="+4,947")
        with collecting(r):
            complete_match(r, MatchOver("Defeat"))
            check_summary(r)
            check_summary(r)
            self.assertFalse(check_reward(r, None))
        self.assertEqual((r.progress.pearls, r.progress.missed_payouts), (4947, 0))
        self.assertEqual(report(self.root).total.pearls, 4947)
        r.desktop.capture.assert_not_called()

    def test_unverified_summary_waits_for_a_stable_replay_amount(self):
        r = self.run_session
        r.reader = EventReader()
        for frame in (
            with_pearls(summer_summary("Challenge"), "+5001", beside_xp="+5001"),
            with_pearls(summer_summary(), "+5001", beside_xp="+5007"),
            with_pearls(replay_row(), "+5001", beside_xp="+5001"),
        ):
            with self.subTest(labels=frame.info["labels"]), collecting(r):
                r.frame = frame
                check_summary(r)
                self.assertFalse(r.summer_result.checked)
        r.frame = replay_row()
        confirmed = with_pearls(replay_row(), "+5021")
        r.desktop.capture.side_effect = [confirmed, replay_row(), confirmed]
        with collecting(r):
            self.assertTrue(check_reward(r, (312, 120)))
            self.assertFalse(check_reward(r, (312, 120)))
        self.assertEqual(r.desktop.capture.call_count, 3)
        self.assertEqual(r.progress.pearls, 5021)

    def test_changed_strip_cannot_contribute_a_second_read_and_saves_only_digits(self):
        r = self.run_session
        r.reader = EventReader()
        r.frame = with_pearls(replay_row(), "+7777")
        r.desktop.capture.return_value = with_pearls(replay_row(center=400), "+7777")
        with collecting(r):
            complete_match(r, MatchOver("Defeat"))
            self.assertFalse(check_reward(r, (312, 120)))
        self.assertEqual(r.progress.pearls, 0)
        self.assertEqual(r.progress.missed_payouts, 1)
        self.assertEqual(r.desktop.capture.call_count, 1)
        with Image.open(self.root / "captures" / "last-unreadable-pearls.png") as crop:
            self.assertEqual(crop.size, (122, 25))
        r.progress.reward(700)
        self.assertEqual(r.progress.missing_rewards, 0)
        self.assertIn("1 missed", r.progress.earnings(r.level))

    def test_finish_timeout_records_missing_payout_instead_of_guessing(self):
        r = self.run_session
        r.progress.finish_requested = True
        with collecting(r):
            complete_match(r, MatchOver("Defeat"))
        self.assertEqual(r.progress.missed_payouts, 1)
        self.assertEqual(r.progress.reason, "Finished on request")
        self.assertIsNone(json.loads((self.root / "matches.jsonl").read_text(encoding="utf8"))["pearls"])
        r.desktop.capture.assert_not_called()

    def test_saved_duplicate_print_and_scenery_beside_plus_sign(self):
        r = self.run_session
        r.reader = Reader()
        with (
            gameplay_image(REPORTS / "field46-1798045380150348200.png") as sheet,
            gameplay_image(REPORTS / "field46-1798045388153885700.png") as row,
            gameplay_image(REPORTS / "challenge_after.png") as gem,
        ):
            self.assertIsNone(pearl_value(gem, r.reader))
            self.assertEqual(pearl_value(row, r.reader), 4947)
            r.frame = sheet.convert("RGB")
            with collecting(r):
                complete_match(r, MatchOver("Defeat"))
                check_summary(r)
                self.assertEqual(r.progress.pearls, 4947)
                r.frame = row.convert("RGB")
                self.assertFalse(check_reward(r, (312, 120)))
                self.assertEqual(r.progress.pearls, 4947)

    def test_unreadable_rewards_stop_only_a_pearl_goal_and_withhold_next_task(self):
        r = self.run_session
        r.reader.line = Mock(return_value="")
        for expected in (False, False, True):
            with collecting(r):
                self.assertEqual(check_reward(r, (400, 120)), expected)
        self.assertEqual(r.mode, "play")
        self.assertFalse(r.task_complete)
        self.assertIn("unreadable", r.progress.reason)
        other = Run(None, "Summer Hunt", threading.Event(), "repeat")
        for _ in range(4):
            other.progress.reward(None)
        self.assertFalse(other.progress.reason)

    def test_lost_result_strip_counts_as_one_miss_and_honors_third_miss_guard(self):
        from aa_cli.gameplay.errors import ReplayReturn
        from aa_cli.gameplay.resume import replay_lobby

        run = self.run_session
        with patch("aa_cli.modes.summer_rewards.pearl_value") as read:
            for count in (1, 2, 3):
                with collecting(run):
                    with self.assertRaises(ReplayReturn if count < 3 else InterruptedError):
                        replay_lobby(run)
                    self.assertEqual(run.progress.missing_rewards, count)
                    self.assertFalse(check_reward(run, (400, 120)))
            read.assert_not_called()
        self.assertFalse(run.task_complete)
        self.assertEqual(run.mode, "play")

    def test_history_survives_a_stop_during_result_handling(self):
        r = self.run_session
        with self.assertRaises(InterruptedError), collecting(r):
            complete_match(r, MatchOver("Defeat"))
            raise InterruptedError()
        item = json.loads((self.root / "matches.jsonl").read_text(encoding="utf8"))
        self.assertEqual(item["outcome"], "Defeat")
        self.assertNotIn("pearls", item)
        self.assertIsNone(r.summer_result)

    def test_only_summer_repeat_accepts_a_pearls_goal(self):
        levels = Levels(self.root)
        t = Task.parse("repeat summer --pearls 50000 --runs 9", levels, Plan())
        self.assertEqual(t.options.pearls, 50000)
        validate_queue([t, Task.parse("daily challenge", levels, Plan())])
        for line in (
            "summer --pearls 50",
            "repeat challenge --pearls 50",
            "repeat summer --pearls 0",
            "repeat summer --pearls 100000000",
            "repeat summer --pearls 10 --pearls 10",
        ):
            with self.subTest(command=words(line)), self.assertRaises(ValueError):
                Task.parse(line, levels, Plan())

    def test_saved_three_and_four_button_results_end_before_replay(self):
        reader = Reader()
        for name, amount, point in (
            ("Fiend-City-results", 4947, (312, 120)),
            ("route49-victory", 13329, (400, 120)),
        ):
            with self.subTest(name=name), gameplay_image(REPORTS / (name + ".png")) as image:
                frame = image.convert("RGB")
                if name == "route49-victory":
                    frame = frame.crop((1, 31, 801, 631))
                self.assertEqual(summer.replay_point(frame, reader), point)
                self.assertEqual(pearl_value(frame, reader), amount)
                r = Run(None, "Summer Hunt", threading.Event(), "repeat", options=RunOptions(pearls=amount))
                r.desktop = Mock()
                r.desktop.capture.return_value = frame
                r.reader = reader
                r.play_field = Mock(side_effect=[MatchOver("Match results")])
                r.wait = Mock()

                def read():
                    r.frame = frame
                    return []

                r.read = Mock(side_effect=read)
                with patch.object(summer, "active", return_value=False), patch.object(summer, "enter"):
                    self.assertEqual(summer.farm(r), "Match results")
                self.assertEqual(r.progress.pearls, amount)
                self.assertEqual(r.read.call_count, 1)
                r.desktop.confirmed_click.assert_not_called()
