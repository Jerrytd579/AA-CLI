"""Summarize local recovery incidents independently of completed matches."""

import csv
import json
from collections import Counter, deque
from dataclasses import dataclass, field
from datetime import datetime, timezone
from io import StringIO

from .files import write_bytes
from .statistics import PERIODS, Report, duration, fraction, number, read_period

CAUSES = ("Placement", "Movement", "View", "Stall", "Disconnect", "Lobby", "Other")
OUTCOMES = ("Resumed", "Blocked", "Stopped", "Result")


def append_recovery(root, session, level, *, kind="Start", outcome="", retries=0, seconds=0):
    """Write fixed fields only. A start marker also identifies sessions with no failures."""
    row = dict(
        time=datetime.now(timezone.utc).isoformat(timespec="seconds"),
        session=session,
        level=level,
        kind=kind,
        outcome=outcome,
        retries=retries,
        seconds=round(seconds, 1),
    )
    with (root / "recovery.jsonl").open("a", encoding="utf8") as stream:
        stream.write(json.dumps(row) + "\n")


@dataclass
class RecoveryTotals:
    """Measure downtime once per incident even when it required several retries."""

    incidents: int = 0
    retries: int = 0
    seconds: float = 0
    causes: Counter = field(default_factory=Counter)
    outcomes: Counter = field(default_factory=Counter)
    recent: deque = field(default_factory=lambda: deque(maxlen=20))

    def record(self, kind, outcome, retries, seconds):
        """Count a closed incident. Keep the last twenty outcomes for the colored strip."""
        self.incidents += 1
        self.retries += retries
        self.seconds += seconds
        self.causes[kind] += 1
        self.outcomes[outcome] += 1
        self.recent.append(outcome)

    @property
    def rate(self):
        """A manual stop or a match ending during a wait does not prove a retry worked."""
        return fraction(self.outcomes["Resumed"], self.outcomes["Resumed"] + self.outcomes["Blocked"])

    def describe(self):
        """Format the same outcomes and rates as the companion dashboard."""
        counts = self.outcomes
        causes = ", ".join(f"{name} {self.causes[name]}" for name in CAUSES if self.causes[name])
        return (
            f"{self.incidents} failures | {self.retries} retries | {counts['Resumed']} resumed, "
            f"{counts['Blocked']} blocked, {counts['Stopped']} stopped, {counts['Result']} ended at results"
            f" | Recovery rate {self.rate} | Downtime {duration(self.seconds)}"
            + (f" | {causes}" if causes else "")
        )


@dataclass
class RecoveryReport(Report):
    """Group the selected recovery period by destination, without adding match results."""

    total: RecoveryTotals = field(default_factory=RecoveryTotals)

    @staticmethod
    def parse(row):
        """Reject unrecognized categories and invalid counters before grouping a row."""
        if row["kind"] == "Start" and not row["outcome"]:
            return None
        if (
            row["kind"] not in CAUSES
            or row["outcome"] not in OUTCOMES
            or type(row["retries"]) is not int
            or not 0 <= row["retries"] <= 1000
            or type(row["seconds"]) not in (int, float)
            or number(row, "seconds") != row["seconds"]
        ):
            raise ValueError("Unreadable recovery record")
        return row["outcome"]

    def add(self, level, row, outcome):
        """Session markers change only the session filter."""
        if outcome is None:
            return
        if level not in self.levels:
            self.levels[level] = RecoveryTotals()
        for total in (self.total, self.levels[level]):
            total.record(row["kind"], outcome, row["retries"], row["seconds"])

    @property
    def names(self):
        """Show destinations with frequent interruptions first."""
        return sorted(self.levels, key=lambda name: (-self.levels[name].incidents, name.casefold()))

    def export(self, root):
        """Export aggregates per level without raw errors or session identifiers."""
        if not self.levels:
            raise ValueError("No recoveries for that period.")
        output = StringIO(newline="")
        writer = csv.writer(output)
        writer.writerow(
            ["Level", "Failures", "Retries", *OUTCOMES, "Recovery rate", "Downtime seconds", *CAUSES]
        )
        for name in self.names:
            total = self.levels[name]
            label = "'" + name if name.lstrip().startswith(("=", "+", "-", "@")) else name
            writer.writerow(
                [
                    label,
                    total.incidents,
                    total.retries,
                    *(total.outcomes[o] for o in OUTCOMES),
                    total.rate if total.rate != "—" else "",
                    round(total.seconds, 1),
                    *(total.causes[k] for k in CAUSES),
                ]
            )
        path = root / f"recovery-{self.period}.csv"
        write_bytes(path, output.getvalue().encode("utf-8-sig"))
        return path


def recovery_report(root, period="all", *, today=None):
    """Select the same periods used by Farming stats, including a full queue session."""
    if period not in PERIODS:
        raise ValueError("Choose recovery session, today, 7d, 30d or all.")
    return read_period(root / "recovery.jsonl", period, RecoveryReport, today=today)


def recovery_command(root, args):
    """Print the recovery dashboard or write its level totals to a local CSV."""
    export = bool(args and args[0] == "export")
    if len(args) > 1 + int(export):
        raise ValueError("Use recovery [export] [session|today|7d|30d|all].")
    summary = recovery_report(root, args[int(export)] if len(args) > int(export) else "all")
    return f"Saved {summary.export(root)}" if export else summary.describe()
