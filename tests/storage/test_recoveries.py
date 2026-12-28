"""Exercise recovery filtering, validation and export independently of the live game."""

import csv
import json
import unittest
from datetime import date, datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory

from aa_cli.cli import Shell
from aa_cli.config.settings import Settings
from aa_cli.storage.recoveries import append_recovery, recovery_command, recovery_report
from aa_cli.storage.statistics import report


class RecoveryHistory(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.path = self.root / "recovery.jsonl"

    def write(self, status="Resumed", level="Walled City Act 1", session="one", **options):
        append_recovery(
            self.root,
            session,
            level,
            **dict({"kind": "Movement", "outcome": status, "retries": 2, "seconds": 13.5}, **options),
        )

    def test_session_includes_full_queue_and_resets_even_without_new_failures(self):
        self.write("Blocked", session="old")
        self.write("Resumed")
        self.write("Stopped", level="Infinity Castle", kind="Disconnect")
        last = recovery_report(self.root, "session")
        self.assertEqual(last.names, ["Infinity Mansion", "Walled City Act 1"])
        self.assertEqual(last.total.rate, "100.0%")
        self.assertEqual(last.total.seconds, 27)
        append_recovery(self.root, "clean", "Summer Hunt")
        self.assertFalse(recovery_report(self.root, "session").levels)
        self.assertEqual(recovery_report(self.root, "all").total.rate, "50.0%")
        self.assertFalse(report(self.root).levels)

    def test_calendar_durations_and_excluded_outcomes(self):
        self.write("Result")
        self.write("Stopped")
        today = (
            datetime.fromisoformat(json.loads(self.path.read_text().splitlines()[0])["time"])
            .astimezone()
            .date()
        )
        for days, count in ((0, 2), (6, 2), (7, 0), (-1, 0)):
            view = recovery_report(self.root, "7d", today=today + timedelta(days=days))
            self.assertEqual(view.total.incidents, count)
            self.assertEqual(view.total.rate, "—")
        self.assertFalse(recovery_report(self.root, "today", today=date(2000, 1, 1)).levels)

    def test_invalid_entries_do_not_hide_valid_earlier_incidents(self):
        self.write()
        original = json.loads(self.path.read_text())
        for bad in (
            dict(kind="secret"),
            dict(retries=True),
            dict(retries=-1),
            dict(seconds=1e90),
            dict(seconds=-2),
            dict(seconds=True),
            dict(seconds=float("nan")),
        ):
            with self.path.open("a") as stream:
                stream.write(json.dumps({**original, "session": "bad", **bad}) + "\n")
        with self.path.open("a") as stream:
            stream.write('{"unfinished":')
        last = recovery_report(self.root, "session")
        self.assertEqual((last.total.incidents, last.total.retries, last.skipped), (1, 2, 8))

    def test_shell_and_export_share_counts_and_bound_the_recent_strip(self):
        shell = Shell(Settings.load(self.root))
        self.addCleanup(shell.close)
        self.write("Blocked", "=SUM(A1)", session="private", kind="Placement", seconds=100)
        for _ in range(22):
            self.write("Resumed", "=SUM(A1)", session="private")
        result = shell.execute(["recovery", "session"])
        self.assertIn("Recovery rate 95.7%", result)
        self.assertIn("Movement 22", result)
        self.assertEqual(len(recovery_report(self.root).total.recent), 20)
        shell.execute(["recovery", "export", "all"])
        text = (self.root / "recovery-all.csv").read_text(encoding="utf-8-sig")
        self.assertNotIn("private", text)
        (row,) = list(csv.DictReader(text.splitlines()))
        self.assertEqual((row["Level"], row["Retries"], row["Placement"]), ("'=SUM(A1)", "46", "1"))
        self.assertEqual(row["Downtime seconds"], "397.0")

    def test_bad_arguments_or_missing_history(self):
        self.assertIn("No records", recovery_command(self.root, []))
        for args in (["export"], ["yesterday"], ["today", "all"]):
            with self.assertRaises(ValueError):
                recovery_command(self.root, args)
