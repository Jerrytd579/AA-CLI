"""Compare short history reads with complete queues, including interrupted writes."""

import json
import unittest
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from aa_cli.storage.files import log_tail
from aa_cli.storage.history import recent
from aa_cli.storage.recoveries import append_recovery, recovery_report
from aa_cli.storage.statistics import Report, report


class HistoryWindow(unittest.TestCase):
    def setUp(self):
        """Keep these logs separate from the player's real history."""
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.path = self.root / "matches.jsonl"

    @staticmethod
    def line(session, index, **values):
        """Return a complete, identifiable match row with a Windows line ending."""
        row = dict(
            session=session,
            time=f"row-{index}",
            level="Summer Hunt",
            outcome="Victory" if index % 2 else "Defeat",
            seconds=index,
            placements=1,
            attempts=1,
            maxed=1,
            tracked=1,
            path="lane",
        )
        return json.dumps({**row, **values}, ensure_ascii=False).encode("utf8") + b"\r\n"

    def test_short_read_skips_fragment_even_inside_unicode_and_windows_newline(self):
        """Only physical newlines split records. Preserve blank rows and an unfinished last line."""
        suffix = "a\u2028b\r\n\nlast".encode()
        data = "old \u2603\r\n".encode() + suffix
        for size in (len(suffix) + 1, len(suffix) + 3):
            self.assertEqual(log_tail(BytesIO(data), size), (["a\u2028b\n", "\n", "last"], False))
        self.assertEqual(log_tail(BytesIO(b"")), ([], True))
        self.assertEqual(log_tail(BytesIO(data), len(data))[0][0], "old \u2603\n")

    def test_latest_history_does_not_read_the_old_prefix(self):
        """Prove that both views skip an unrelated file prefix when the end is sufficient."""
        prefix = self.line("past", 0, detail="x" * 90000)
        payload = prefix + b"".join(self.line("past", i) for i in range(1, 12))
        payload += self.line("new", 12) + self.line("new", 13)
        self.path.write_bytes(payload)
        with patch.object(Path, "open", return_value=BytesIO(payload)) as opened:
            stream = opened.return_value
            with patch.object(stream, "read", wraps=stream.read) as read:
                rows = recent(self.root).splitlines()
                size = read.call_args.args[0]
                self.assertGreater(size, 0)
                self.assertLess(size, len(prefix))
        self.assertEqual([text.split(" |")[0] for text in rows], [f"row-{i}" for i in range(4, 14)])
        with patch.object(Report, "parse", wraps=Report.parse) as parse:
            summary = report(self.root, "session")
            self.assertEqual(parse.call_count, 3)
        self.assertEqual(list(summary.total.recent), ["Defeat", "Victory"])

    def test_bad_rows_cannot_split_or_replace_a_session(self):
        """Only count unreadable rows after the current queue begins, in original order."""
        data = self.line("current", 1) + self.line("other", 2) + b"[]\r\n"
        data += self.line("current", 3) + self.line("fake", 4, level="")
        data += self.line("", 5) + self.line("current", 6, level="Infinity Castle")
        self.path.write_bytes(data + b'{"broken":')
        summary = report(self.root, "session")
        self.assertEqual(summary.skipped, 2)
        self.assertEqual(summary.names, ["Infinity Mansion", "Summer Hunt"])
        self.assertEqual(list(summary.total.recent), ["Victory", "Defeat"])
        self.assertEqual(report(self.root, "all").skipped, 3)

    def test_long_session_and_long_row_fall_back_without_losing_early_matches(self):
        """Even one record can exceed the short read, and a damaged tail still takes a row."""
        data = self.line("earlier", 0) + b"".join(self.line("long", i) for i in range(1, 15))
        data += self.line("long", 15, detail="x" * 90000) + b"{"
        self.path.write_bytes(data)
        summary = report(self.root, "session")
        self.assertEqual((summary.total.completed, summary.total.seconds, summary.skipped), (15, 120, 1))
        rows = recent(self.root).splitlines()
        self.assertEqual([text.split(" |")[0] for text in rows], [f"row-{i}" for i in range(7, 16)])

    def test_new_recovery_marker_discards_old_failures_in_a_long_log(self):
        """A session with no failures must remain empty even if its first write is followed by junk."""
        path = self.root / "recovery.jsonl"
        path.write_bytes(b"?" * 90000 + b"\n")
        append_recovery(self.root, "old", "Summer Hunt", kind="Movement", outcome="Blocked")
        append_recovery(self.root, "new", "Summer Hunt")
        with path.open("ab") as stream:
            stream.write(b"{")
        latest = recovery_report(self.root, "session")
        self.assertFalse(latest.levels)
        self.assertEqual(latest.skipped, 1)
        self.assertEqual(recovery_report(self.root).total.incidents, 1)
