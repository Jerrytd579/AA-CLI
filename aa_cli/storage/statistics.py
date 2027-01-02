"""Read local match summaries on demand, without opening a screenshot or a game.

A worker can write a last record when the user stops. That record describes
an interruption. It must never add a match, victory, loss or tower to a
completed farming session. Older records have only an outcome string.
"""

import csv
import json
from collections import deque
from dataclasses import dataclass, field
from datetime import date, datetime
from io import StringIO, TextIOWrapper
from math import isfinite

from aa_cli.config.commands import CURRENCY_LEVELS

from .files import log_tail, write_bytes
from .history import outcome_kind

PERIODS = {
    "session": "Last session",
    "today": "Today",
    "7d": "Last 7 days",
    "30d": "Last 30 days",
    "all": "All time",
}


def number(row, name):
    """Accept only bounded, nonnegative numbers. Treat missing data in older versions as zero."""
    value = row.get(name, 0)
    if type(value) in (int, float) and 0 <= value < 1_000_000_000 and isfinite(value):
        return value
    return 0


def fraction(part, total):
    """An absent denominator gives no evidence for a zero percent success rate."""
    return f"{part / total:.1%}" if total else "—"


def duration(seconds):
    """Format active time compactly for both the terminal and the narrow companion."""
    minutes, seconds = divmod(int(seconds), 60)
    hours, minutes = divmod(minutes, 60)
    return f"{hours}h {minutes:02}m" if hours else f"{minutes}m {seconds:02}s"


@dataclass
class Totals:
    """Accumulate one group, keeping only a short tail for the outcome bar."""

    completed: int = 0
    wins: int = 0
    defeats: int = 0
    interrupted: int = 0
    upgrade_visits: int = 0
    income_misses: int = 0
    identity_misses: int = 0
    screen_reads: int = 0
    screen_ms: int = 0
    seconds: float = 0
    placements: int = 0
    attempts: int = 0
    maxed: int = 0
    tracked: int = 0
    wave: int = 0
    pearls: int = 0
    pearl_receipts: int = 0
    summer_results: int = 0
    pearl_seconds: float = 0
    timed_pearls: int = 0
    gems: int = 0
    gold: int = 0
    gem_receipts: int = 0
    gold_receipts: int = 0
    regular_chests: int = 0
    rare_chests: int = 0
    recent_rewards: deque = field(default_factory=lambda: deque(maxlen=20))
    recent: deque = field(default_factory=lambda: deque(maxlen=20))

    @property
    def unknown(self):
        """A result panel can be confirmed without its title being legible."""
        return self.completed - self.wins - self.defeats

    @property
    def win_rate(self):
        """Exclude unreadable titles and partial attempts from the denominator."""
        return fraction(self.wins, self.wins + self.defeats)

    @property
    def missing_pearls(self):
        """Count Summer results without an amount, including records from older versions."""
        return self.summer_results - self.pearl_receipts

    @property
    def pearls_per_hour(self):
        """Only matches with a readable reward and time belong in the farming rate."""
        return round(self.timed_pearls * 3600 / self.pearl_seconds) if self.pearl_seconds else None

    def record(self, row, outcome):
        """Aggregate a sanitized row. The same rule is used for overall and per-level totals."""
        if outcome == "Chest":
            rare = row["chest"] == "rare"
            self.rare_chests += int(rare)
            self.regular_chests += int(not rare)
            self.recent_rewards.append("Rare" if rare else "Regular")
            return
        if outcome == "Interrupted":
            self.interrupted += 1
            return
        self.recent.append(outcome)
        self.completed += 1
        metrics = row.get("performance")
        if isinstance(metrics, dict):
            for name in ("upgrade_visits", "income_misses", "identity_misses", "screen_reads", "screen_ms"):
                setattr(self, name, getattr(self, name) + int(number(metrics, name)))
        self.wins += outcome == "Victory"
        self.defeats += outcome == "Defeat"
        seconds = number(row, "seconds")
        self.seconds += seconds
        if row.get("level") == "Summer Hunt":
            self.summer_results += 1
            amount = row.get("pearls")
            if type(amount) is int and 0 < amount < 1_000_000:
                self.pearls += amount
                self.recent_rewards.append("Pearls")
                self.pearl_receipts += 1
                if seconds:
                    self.pearl_seconds += seconds
                    self.timed_pearls += amount
        if row.get("level") in CURRENCY_LEVELS or row.get("level") == "Infinity Mansion":
            for key, receipts in (("gems", "gem_receipts"), ("gold", "gold_receipts")):
                value = row.get(key)
                if type(value) is int and 0 < value < 1_000_000:
                    setattr(self, key, getattr(self, key) + value)
                    setattr(self, receipts, getattr(self, receipts) + 1)
                    self.recent_rewards.append(key.title())
        self.wave = max(self.wave, int(number(row, "wave")))
        for name in ("placements", "attempts", "maxed", "tracked"):
            setattr(self, name, getattr(self, name) + int(number(row, name)))

    def describe(self):
        """Summarize a group without implying every title could be read."""
        return (
            f"{self.completed} results | {self.wins} wins, {self.defeats} losses, {self.unknown} unknown "
            f"| Win rate {self.win_rate} | {self.interrupted} interrupted | {duration(self.seconds)} "
            f"| Max {self.maxed}/{self.tracked} | Placed {self.placements}/{self.attempts} | Best wave {self.wave or '—'}"
            + (
                f" | {self.pearls:,} confirmed pearls ({self.pearl_receipts}/{self.summer_results} payouts)"
                if self.summer_results
                else ""
            )
            + (f" | {self.pearls_per_hour:,} pearls/h" if self.pearls_per_hour else "")
            + (f" | {self.gems:,} gems" if self.gem_receipts else "")
            + (f" | {self.gold:,} gold" if self.gold_receipts else "")
            + (
                f" | Chests opened {self.rare_chests} rare, {self.regular_chests} regular"
                if self.rare_chests or self.regular_chests
                else ""
            )
        )


def classify(row):
    """Separate actual matches from stop records, including older history without a flag."""
    outcome = outcome_kind(row["outcome"])
    if type(row.get("complete")) is bool:
        return outcome if row["complete"] else "Interrupted"
    if outcome != "Unknown" or row["outcome"].strip().lower() in ("match results", "replay available"):
        return outcome
    return "Interrupted"


@dataclass
class Report:
    """One pass over the log produces every level filter, the overview and the CSV."""

    period: str
    total: Totals = field(default_factory=Totals)
    levels: dict = field(default_factory=dict)
    skipped: int = 0

    @staticmethod
    def parse(row):
        """Validate the match outcome before advancing a session filter."""
        if row.get("type") == "chest":
            if row["level"] != "Dungeon" or row["chest"] not in ("rare", "regular"):
                raise ValueError("Invalid chest record")
            return "Chest"
        if not isinstance(row["outcome"], str):
            raise ValueError("Unreadable match outcome")
        return classify(row)

    def add(self, level, row, outcome):
        """Include one result in both the selected level and the overall totals."""
        self.total.record(row, outcome)
        if level not in self.levels:
            self.levels[level] = Totals()
        self.levels[level].record(row, outcome)

    @property
    def names(self):
        """Sort the busiest destinations first. Tie breakers keep the order stable."""
        return sorted(self.levels, key=lambda name: (-self.levels[name].completed, name.casefold()))

    def describe(self):
        """Return a compact multi-line report for the console."""
        if not self.levels:
            return f"No records for {PERIODS[self.period].lower()}."
        lines = [f"{PERIODS[self.period]} | {self.total.describe()}"]
        t = self.total
        if isinstance(t, Totals) and (t.upgrade_visits or t.identity_misses or t.screen_reads):
            lines.append(
                f"Measured results | Income waits without clicks {t.income_misses}/{t.upgrade_visits} "
                f"({fraction(t.income_misses, t.upgrade_visits)}) | Name mismatches {t.identity_misses} "
                f"| Full screens {t.screen_reads} in {t.screen_ms / 1000:.1f}s"
            )
        lines.extend(f"{name} | {self.levels[name].describe()}" for name in self.names)
        if self.skipped:
            lines.append(f"Skipped {self.skipped} unreadable records.")
        return "\n".join(lines)

    def export(self, root):
        """Write totals only, excluding identifiers, diagnostic text and raw history."""
        if not self.levels:
            raise ValueError("No records for that period.")
        output = StringIO(newline="")
        writer = csv.writer(output)
        writer.writerow(
            [
                "Level",
                "Results",
                "Wins",
                "Defeats",
                "Unknown",
                "Interrupted",
                "Seconds",
                "Placements",
                "Attempts",
                "Maxed",
                "Tracked",
                "Highest wave",
                "Confirmed pearls",
                "Readable rewards",
                "Pearls per hour",
                "Confirmed gems",
                "Gem rewards",
                "Confirmed gold",
                "Gold rewards",
                "Rare chests opened",
                "Regular chests opened",
                "Unconfirmed pearl payouts",
            ]
        )
        for name in self.names:
            t = self.levels[name]
            # A hand-edited stage name must remain text in spreadsheet software.
            label = "'" + name if name.lstrip().startswith(("=", "+", "-", "@")) else name
            writer.writerow(
                [
                    label,
                    t.completed,
                    t.wins,
                    t.defeats,
                    t.unknown,
                    t.interrupted,
                    round(t.seconds, 1),
                    t.placements,
                    t.attempts,
                    t.maxed,
                    t.tracked,
                    t.wave or "",
                    t.pearls if t.pearl_receipts else "",
                    t.pearl_receipts or "",
                    t.pearls_per_hour or "",
                    t.gems if t.gem_receipts else "",
                    t.gem_receipts or "",
                    t.gold if t.gold_receipts else "",
                    t.gold_receipts or "",
                    t.rare_chests or "",
                    t.regular_chests or "",
                    t.missing_pearls if t.summer_results else "",
                ]
            )
        path = root / f"stats-{self.period}.csv"
        write_bytes(path, output.getvalue().encode("utf-8-sig"))
        return path


def report(root, period="all", *, today=None):
    """Select by local calendar day. A queue counts as one session across all its tasks."""
    if period not in PERIODS:
        raise ValueError("Choose stats session, today, 7d, 30d or all.")
    return read_period(root / "matches.jsonl", period, Report, today=today)


def _records(lines, report_type, period, today):
    """Validate each row before it can change the active session. Keep bad rows as gaps."""
    days = {"today": 1, "7d": 7, "30d": 30}.get(period)
    for line in lines:
        try:
            row = json.loads(line)
            if not isinstance(row, dict):
                raise ValueError
            outcome = report_type.parse(row)
            level = row["level"]
            if (
                not isinstance(level, str)
                or not level.strip()
                or not level.isprintable()
                or len(level) > 160
            ):
                raise ValueError
            if level == "Infinity Castle":
                level = "Infinity Mansion"
            if days:
                when = datetime.fromisoformat(row["time"]).astimezone().date()
                if not 0 <= (today - when).days < days:
                    continue
            if period == "session":
                current = row.get("session")
                if not isinstance(current, str) or not current:
                    continue
        except (ValueError, KeyError, TypeError, OverflowError, OSError, RecursionError):
            yield None
            continue
        yield row, level, outcome


def _period_records(stream, period, report_type, today):
    """Use a short read only when the entire latest session is accounted for."""
    if period == "session":
        lines, complete = log_tail(stream)
        session = None
        records = []
        for record in _records(reversed(lines), report_type, period, today):
            if record is not None:
                current = record[0]["session"]
                if session is not None and current != session:
                    # A different valid session proves the newest one
                    # cannot extend into the unread part of the file.
                    complete = True
                    break
                session = current
            records.append(record)
        if complete:
            # Keep the original order for outcome strips and skipped counts.
            yield from reversed(records)
            return
        stream.seek(0)

    # Long queues and calendar reports still stream one row at a time.
    with TextIOWrapper(stream, encoding="utf8", errors="replace") as text:
        yield from _records(text, report_type, period, today)


def read_period(path, period, report_type, *, today=None):
    """Stream one local log, sharing the time and level filters across both dashboards."""
    summary = report_type(period)
    if not path.exists():
        return summary
    today = today or date.today()
    session = None
    with path.open("rb") as stream:
        for record in _period_records(stream, period, report_type, today):
            if record is None:
                summary.skipped += 1
                continue
            row, level, outcome = record
            if period == "session" and row["session"] != session:
                # Discard invalid lines preceding the first valid row of
                # this session, exactly as in the full chronological scan.
                session = row["session"]
                summary = report_type(period)
            summary.add(level, row, outcome)
    return summary


def stats_command(root, args):
    """Keep the original ten-row view and provide the same summaries as the GUI."""
    if not args:
        from .history import recent

        return recent(root)
    export = args[0] == "export"
    if len(args) > 1 + int(export):
        raise ValueError("Use stats [export] [session|today|7d|30d|all].")
    period = args[int(export)] if len(args) > int(export) else "all"
    summary = report(root, period)
    return f"Saved {summary.export(root)}" if export else summary.describe()
