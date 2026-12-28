"""A farming queue is a list of validated destinations, never a script.

Each row stores the same command shown on the Run tab and a copy of the
active priorities. Loading a file only reconstructs data. Starting the
worker is a separate, explicit action.
"""

from dataclasses import dataclass

from aa_cli.storage.files import read_json, write_json

from .commands import RunOptions, parse_run, words
from .levels import RUN_MODES
from .plan import Plan


@dataclass(frozen=True)
class Task:
    """One fixed route, including the plan that was applied when the row was added."""

    line: str
    level: str
    mode: str
    options: RunOptions
    plan: Plan

    @classmethod
    def parse(cls, line, levels, plan):
        """Resolve one ordinary run line without evaluating other console commands."""
        if not isinstance(line, str) or not line.strip() or not line.isprintable():
            raise ValueError("Choose a destination to add to the queue.")
        line = line.strip()
        verb, *args = words(line)
        if verb.lower() not in (*RUN_MODES, "repeat"):
            raise ValueError("Only Once and Repeat destinations can be queued.")
        mode, selection, values = parse_run(verb.lower(), args)
        level = levels.destination(selection)
        options = RunOptions(**values)
        options.validate(level, mode)
        options.validate_party(level)
        return cls(line, level, mode, options, plan)

    def check_handoff(self):
        """Reject unreachable later rows before starting the first game."""
        if self.level == "Dungeon Keys":
            raise ValueError("Put free key checks last. They can leave the Quests screen open.")
        if self.level == "Dungeon":
            # An ordinary room ends on the dungeon board. The exit to
            # the lobby appears after the full run and its chest sequence.
            if self.mode != "repeat" or self.options.runs or self.options.wins:
                raise ValueError("Put room limits last or use Repeat Dungeon with a key budget.")
        elif (
            self.mode == "repeat"
            and self.level != "Daily Challenge"
            and not (self.options.runs or self.options.wins)
        ):
            raise ValueError("Give this Repeat a Runs or Wins limit, or move it to the end.")


def validate_queue(tasks):
    """Only the last task may farm indefinitely. A loss guard ends the entire queue."""
    if not tasks:
        raise ValueError("The queue is empty. Add a run first.")
    for index, task in enumerate(tasks[:-1], 1):
        try:
            task.check_handoff()
        except ValueError as exc:
            raise ValueError(f"Task {index} | {exc}") from exc


class TaskBook:
    """Persist edits atomically and recheck all commands when loading a saved queue."""

    def __init__(self, root, levels):
        self.path = root / "queue.json"
        self.levels = levels

    def load(self):
        """Read the local list without starting it, including after an application restart."""
        if not self.path.exists():
            return []
        rows = read_json(self.path)
        if not isinstance(rows, list):
            raise ValueError("Expected a list of saved tasks.")
        tasks = []
        for i, row in enumerate(rows, 1):
            if not isinstance(row, dict) or set(row) != {"command", "plan"}:
                raise ValueError(f"Invalid saved task {i}.")
            try:
                tasks.append(Task.parse(row["command"], self.levels, Plan.from_commands(row["plan"])))
            except ValueError as exc:
                raise ValueError(f"Task {i} | {exc}") from exc
        return tasks

    def save(self, tasks):
        """Use the same portable plan commands as team profiles."""
        write_json(self.path, [{"command": t.line, "plan": t.plan.commands()} for t in tasks])

    def edit(self, args, plan):
        """Apply the GUI or terminal edit. Row numbers presented to players start at one."""
        tasks = self.load()
        if not args:
            return "\n".join(f"{i}. {t.line}" for i, t in enumerate(tasks, 1)) or "Queue empty."
        verb, *parts = args

        def index(raw):
            """Convert a visible one-based task number to a checked list index."""
            if not raw.isascii() or not raw.isdigit() or not 1 <= int(raw) <= len(tasks):
                raise ValueError("Select a task number in the current queue.")
            return int(raw) - 1

        if verb == "add" and parts:
            tasks.append(Task.parse(" ".join(parts), self.levels, plan))
        elif verb == "remove" and len(parts) == 1:
            tasks.pop(index(parts[0]))
        elif verb == "move" and len(parts) == 2:
            old, new = map(index, parts)
            tasks.insert(new, tasks.pop(old))
        elif verb == "replace" and len(parts) >= 2:
            tasks[index(parts[0])] = Task.parse(" ".join(parts[1:]), self.levels, plan)
        elif verb == "clear" and not parts:
            tasks.clear()
        else:
            raise ValueError(
                "Use queue, queue add ROUTE, replace N ROUTE, move N M, remove N, clear or start."
            )
        self.save(tasks)
        return f"Queue saved | {len(tasks)} tasks."
