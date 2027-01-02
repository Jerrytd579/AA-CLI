"""Record confirmed task boundaries and match counts for an explicit queue resume.

The editable queue remains the only source of commands. A checkpoint cannot
supply a new destination, plan, mouse position or permission to spend a key.
The saved snapshot is compared with the current list before using its counts.
"""

from dataclasses import asdict, dataclass

from aa_cli.config.commands import CURRENCY_LEVELS
from aa_cli.config.levels import PORTALS
from aa_cli.config.tasks import TaskBook, validate_queue
from aa_cli.storage.files import read_json, write_json


def protected(task):
    """A partial run may already have consumed a key, portal life or raid attempt."""
    level = task.level
    return level in PORTALS or level.endswith(" Portal") or " (Raid)" in level or level == "Dungeon"


@dataclass(frozen=True)
class Position:
    """The next one-based row and confirmed counts within that task, never a live map."""

    task: int = 1
    runs: int = 0
    wins: int = 0
    losses: int = 0
    loss_streak: int = 0
    pearls: int = 0
    missing_rewards: int = 0
    hold: str = ""
    gems: int = 0
    gold: int = 0
    missed_payouts: int = 0

    def validate(self, tasks):
        """Check arithmetic as well as field types before consulting the player."""
        if any(type(value) is not int or value < 0 for key, value in asdict(self).items() if key != "hold"):
            raise ValueError("Invalid saved queue counts.")
        if not 1 <= self.task <= len(tasks) or self.hold not in ("", "resource", "guard"):
            raise ValueError("Invalid saved task position.")
        task = tasks[self.task - 1]
        if (
            self.wins + self.losses > self.runs
            or self.loss_streak > self.losses
            or max(self.pearls, self.gems, self.gold) > self.runs * 999999
            or self.missing_rewards > self.runs
            or self.missed_payouts > self.runs
            or (task.level != "Summer Hunt" and (self.pearls or self.missed_payouts))
            or (task.level not in CURRENCY_LEVELS and (self.gems or self.gold))
            or (
                self.missing_rewards
                and task.level != "Summer Hunt"
                and task.options.resource not in ("gems", "gold")
            )
            or (self.runs and task.mode != "repeat" and not self.hold)
            or (protected(task) and self.runs and not self.hold)
        ):
            raise ValueError("Inconsistent saved task counts.")
        if self.hold == "resource":
            raise ValueError("Review spent keys or attempts. This interrupted task needs a fresh start.")
        if self.hold or self.safety_limit(task):
            raise ValueError("A safety limit stopped this queue. Review it before a fresh start.")
        if self.reached(task):
            raise ValueError("Saved task already reached its goal. Review the queue.")

    def reached(self, task):
        """Evaluate ordinary stop targets separately from guards and Finish requests."""
        return any(
            (limit := getattr(task.options, key)) and getattr(self, key) >= limit
            for key in ("runs", "wins", "pearls", "gems", "gold")
        )

    def safety_limit(self, task):
        """A streak or unreadable reward guard must never silently re-arm after a restart."""
        o = task.options
        return (o.loss_streak and self.loss_streak >= o.loss_streak) or (
            o.resource in ("pearls", "gems", "gold") and self.missing_rewards >= 3
        )

    def restore(self, run):
        """Apply only totals. New gameplay starts with blank towers and a fresh camera."""
        run.completed = self.runs
        for name in (
            "wins",
            "losses",
            "loss_streak",
            "pearls",
            "missing_rewards",
            "gems",
            "gold",
            "missed_payouts",
        ):
            setattr(run.progress, name, getattr(self, name))

    def describe(self, tasks):
        """A short preview for the queue editor and the terminal."""
        task = tasks[self.task - 1]
        details = [f"Task {self.task}/{len(tasks)}", task.level]
        if self.runs:
            details.append(f"{self.runs} result" if self.runs == 1 else f"{self.runs} results")
        if task.options.wins:
            details.append(f"{self.wins}/{task.options.wins} wins")
        if task.options.pearls:
            details.append(f"{self.pearls:,} pearls")
        if self.missed_payouts:
            details.append(f"{self.missed_payouts} missed payouts")
        for name in ("gems", "gold"):
            if target := getattr(task.options, name):
                details.append(f"{getattr(self, name):,}/{target:,} {name}")
        return " · ".join(details)


class QueueCheckpoint:
    """One atomic local file per data directory. Only live queues can update it."""

    def __init__(self, root, tasks):
        self.path = root / "queue-progress.json"
        self.tasks = tuple(tasks)
        self.snapshot = TaskBook.encode(self.tasks)
        # A future level catalog may resolve the same command to a different world.
        for row, task in zip(self.snapshot, self.tasks):
            row["destination"] = task.level
        self.position = Position()

    def read(self):
        """Reject a changed editor, unsupported fields and malformed counts before resume."""
        validate_queue(self.tasks)
        if not self.path.exists():
            raise ValueError("No saved queue progress.")
        data = read_json(self.path)
        if (
            not isinstance(data, dict)
            or set(data) != {"version", "tasks", "position"}
            or type(data["version"]) is not int
            or data["version"] != 1
        ):
            raise ValueError("Unsupported queue progress file.")
        if data["tasks"] != self.snapshot:
            raise ValueError("Saved progress belongs to a different queue. Restore that routine to resume.")
        raw = data["position"]
        fields = set(asdict(Position()))
        # Older saves only recorded *consecutive* misses. Preserve known
        # gaps without treating the ordinary gem and gold guard as pearls.
        if (
            isinstance(raw, dict)
            and "missed_payouts" not in raw
            and type(raw.get("task")) is int
            and 1 <= raw["task"] <= len(self.tasks)
        ):
            summer = self.tasks[raw["task"] - 1].level == "Summer Hunt"
            raw = dict(raw, missed_payouts=raw.get("missing_rewards") if summer else 0)
        # Older snapshots predate currency goals. Accept their exact field
        # set only when the current task cannot need missing currency totals.
        if (
            isinstance(raw, dict)
            and set(raw) == fields - {"gems", "gold"}
            and type(raw["task"]) is int
            and 1 <= raw["task"] <= len(self.tasks)
            and self.tasks[raw["task"] - 1].options.resource not in ("gems", "gold")
        ):
            raw = dict(raw, gems=0, gold=0)
        if not isinstance(raw, dict) or set(raw) != fields:
            raise ValueError("Invalid queue progress fields.")
        position = Position(**raw)
        position.validate(self.tasks)
        self.position = position
        return position

    def write(self, position):
        """Publish a complete position between matches, never inside a placement loop."""
        if position.task > len(self.tasks):
            self.path.unlink(missing_ok=True)
        else:
            write_json(self.path, {"version": 1, "tasks": self.snapshot, "position": asdict(position)})
        self.position = position

    def begin(self, run):
        """Mark resource tasks before the first possible entry action, including after a restart."""
        current = run.queue_position[0]
        if current != self.position.task:
            raise ValueError("The saved queue and active task are out of step.")
        if protected(self.tasks[current - 1]):
            self.write(Position(current, hold="resource"))
        elif not self.path.exists() or current == 1:
            self.write(self.position)

    def record(self, run):
        """Update a result or the later Summer receipt. An advanced task stays advanced."""
        current = run.queue_position[0]
        if current != self.position.task:
            return
        task = self.tasks[current - 1]
        p = run.progress
        here = Position(
            current,
            run.completed,
            p.wins,
            p.losses,
            p.loss_streak,
            p.pearls,
            p.missing_rewards,
            gems=p.gems,
            gold=p.gold,
            missed_payouts=p.missed_payouts,
        )
        if here.safety_limit(task):
            self.write(Position(current, hold="guard"))
        elif here.reached(task) or (run.task_complete and (task.mode == "play" or not p.finish_requested)):
            # Persist before Return to lobby. Its failure cannot repeat completed work.
            self.write(Position(current + 1))
        elif not protected(task) and here != self.position:
            self.write(here)


def save_progress(run):
    """Other modes, standalone commands and offline replays never write a checkpoint."""
    checkpoint = getattr(run, "checkpoint", None)
    if isinstance(checkpoint, QueueCheckpoint):
        checkpoint.record(run)
