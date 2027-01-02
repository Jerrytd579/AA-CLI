"""Only completed matches contribute to rates, time or tower counts."""

import csv
import json
import tempfile
import unittest
from datetime import date
from pathlib import Path

from aa_cli.storage.statistics import duration, report, stats_command


class FarmingStats(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.path = self.root / "matches.jsonl"

    def append(self, outcome, level="Summer Hunt", **extra):
        row = {
            "outcome": outcome,
            "level": level,
            "time": "2026-08-09T12:00:00",
            "seconds": 110.4,
            "attempts": 5,
            "placements": 3,
            "maxed": 2,
            "tracked": 3,
            "wave": 15,
            **extra,
        }
        with self.path.open("a", encoding="utf8") as stream:
            stream.write(json.dumps(row) + "\n")

    def test_legacy_and_new_interruptions_are_not_results(self):
        for outcome in ("Victory", "Defeat!", "Match results", "Replay available", "Stopped", "Blocked"):
            self.append(outcome)
        self.append("Victory", complete=False)
        self.append("Unreadable header", complete=True)
        t = report(self.root).total
        self.assertEqual((t.completed, t.wins, t.defeats, t.unknown, t.interrupted), (5, 1, 1, 3, 3))
        self.assertEqual(t.win_rate, "50.0%")
        self.assertAlmostEqual(t.seconds, 552)
        self.assertEqual((t.maxed, t.tracked, t.placements, t.attempts), (10, 15, 15, 25))
        self.assertEqual(duration(t.seconds), "9m 12s")
        self.assertIn("5 results", stats_command(self.root, ["all"]))

    def test_last_session_groups_all_its_levels_and_no_legacy_rows(self):
        self.append("Match results")
        self.assertFalse(report(self.root, "session").levels)
        self.append("Victory", session="old")
        self.append("Defeat", session="new")
        self.append("Match results", "Dungeon", session="new")
        s = report(self.root, "session")
        self.assertEqual(s.total.completed, 2)
        self.assertEqual(s.total.wins, 0)
        self.assertEqual(s.names, ["Dungeon", "Summer Hunt"])
        self.assertEqual(s.levels["Dungeon"].win_rate, "—")

    def test_measured_visits_only_include_completed_observations(self):
        """Old history, bad values and interrupted attempts cannot dilute the ratio."""
        self.append(
            "Victory",
            performance={
                "upgrade_visits": 4,
                "income_misses": 3,
                "screen_ms": 1234,
                "screen_reads": 3,
                "identity_misses": 2,
            },
        )
        self.append("Defeat", performance={"upgrade_visits": 2, "screen_reads": -4})
        self.append("Stopped", performance={"upgrade_visits": 20})
        self.append("Victory", performance="invalid")
        self.append("Victory")
        text = stats_command(self.root, ["all"])
        self.assertIn("3/6 (50.0%)", text)
        self.assertIn("Name mismatches 2", text)
        self.assertIn("Full screens 3 in 1.2s", text)

    def test_local_calendar_boundaries_and_same_destination(self):
        self.append("Victory", "Infinity Castle", time="2026-08-03T00:00:01")
        self.append("Victory", "Infinity Mansion")
        self.append("Defeat", time="2026-08-02T23:59:59")
        self.append("Defeat", time="2026-08-10T00:00:00")
        today = date(2026, 8, 9)
        last = report(self.root, "7d", today=today)
        self.assertEqual(last.names, ["Infinity Mansion"])
        self.assertEqual(last.total.completed, 2)
        self.assertEqual(report(self.root, "today", today=today).total.completed, 1)
        self.assertEqual(report(self.root, "30d", today=today).total.completed, 3)

    def test_unreadable_tail_and_invalid_values_leave_usable_data(self):
        self.append("Victory", attempts="99", tracked=True, seconds=-3, wave=float("nan"))
        with self.path.open("a", encoding="utf8") as stream:
            stream.write('[]\n{"level":7}\n{"broken"')
        result = report(self.root)
        self.assertEqual(result.skipped, 3)
        self.assertEqual(result.total.completed, 1)
        self.assertEqual(
            (result.total.seconds, result.total.attempts, result.total.tracked, result.total.wave),
            (0, 0, 0, 0),
        )
        self.assertIn("Skipped 3", result.describe())

    def test_export_aggregates_and_escapes_formula_like_names(self):
        self.append("Victory", "=2+2", session="private", path="private")
        self.append("Blocked", "=2+2")
        self.assertIn("stats-all.csv", stats_command(self.root, ["export", "all"]))
        with (self.root / "stats-all.csv").open(encoding="utf-8-sig") as stream:
            rows = list(csv.DictReader(stream))
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["Level"], "'=2+2")
        self.assertEqual(rows[0]["Interrupted"], "1")
        self.assertNotIn("private", str(rows))
        self.assertNotIn("Blocked", str(rows))

    def test_pearl_rate_uses_only_matching_timed_rewards(self):
        self.append("Victory", pearls=6000, seconds=1800)
        self.append("Defeat", pearls=None, seconds=1200)
        self.append("Victory", pearls=700, seconds=0)
        self.append("Stopped", pearls=999)
        self.append("Victory", "Daily Challenge", pearls=1000)
        overview = report(self.root)
        self.assertEqual(overview.total.pearls, 6700)
        self.assertEqual(overview.total.pearl_receipts, 2)
        self.assertEqual(overview.total.summer_results, 3)
        self.assertEqual(overview.total.missing_pearls, 1)
        self.assertEqual(overview.total.pearls_per_hour, 12000)
        self.assertIn("12,000 pearls/h", overview.describe())

    def test_partial_session_does_not_hide_missing_summer_payouts(self):
        self.append("Victory", pearls=4947)
        self.append("Victory", pearls=None)
        self.append("Defeat")
        self.append("Stopped")
        self.append("Victory", "Challenge")
        overview = report(self.root)
        self.assertIn("4,947 confirmed pearls (1/3 payouts)", overview.describe())
        overview.export(self.root)
        with (self.root / "stats-all.csv").open(encoding="utf-8-sig") as stream:
            rows = {row["Level"]: row for row in csv.DictReader(stream)}
        self.assertEqual(rows["Summer Hunt"]["Confirmed pearls"], "4947")
        self.assertEqual(rows["Summer Hunt"]["Unconfirmed pearl payouts"], "2")
        self.assertEqual(rows["Challenge"]["Unconfirmed pearl payouts"], "")

    def test_empty_and_bad_arguments(self):
        self.assertIn("No saved", stats_command(self.root, []))
        for args in (["export"], ["export", "7d", "file"], ["30d", "unexpected"], ["../"]):
            with self.assertRaises(ValueError):
                stats_command(self.root, args)
