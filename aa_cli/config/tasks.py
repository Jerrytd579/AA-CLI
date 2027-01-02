"""A farming queue is a list of validated destinations, never a script.

Each row stores the same command shown on the Run tab and a copy of the
active priorities. Loading a file only reconstructs data. Starting the
worker is a separate, explicit action.
"""

import re
from dataclasses import dataclass, replace

from aa_cli.storage.files import read_json, write_json

from .commands import RunOptions, parse_run, words
from .levels import RUN_MODES
from .plan import Plan
from .profiles import PROFILE_FILE, checked_name, profiles, saved_name


@dataclass(frozen=True)
class Task:
    """One fixed route, including the plan that was applied when the row was added."""

    line: str
    level: str
    mode: str
    options: RunOptions
    plan: Plan
    profile: str = ""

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
            and not (self.options.runs or self.options.wins or self.options.resource)
        ):
            raise ValueError("Give this Repeat a match or reward goal, or move it to the end.")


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
        self.library = root / "routines.json"
        self.teams = root / PROFILE_FILE
        self.levels = levels

    def load(self):
        """Read the local list without starting it, including after an application restart."""
        return self.decode(read_json(self.path)) if self.path.exists() else []

    def decode(self, rows):
        """Reparse an entire list before replacing any working queue."""

        if not isinstance(rows, list):
            raise ValueError("Expected a list of saved tasks.")
        tasks = []
        for i, row in enumerate(rows, 1):
            if not isinstance(row, dict) or set(row) - {"profile"} != {"command", "plan"}:
                raise ValueError(f"Invalid saved task {i}.")
            try:
                command = row["command"]
                # Older queues filed Sky under Other. Translate only saved
                # routes, so the editor and terminal still share one spelling.
                if isinstance(command, str) and command.isprintable():
                    command = re.sub(
                        r"^(repeat +)?other +sky +portal(?= +--|$)",
                        r"\1portal Sky",
                        command.strip(),
                        flags=re.IGNORECASE,
                    )
                task = Task.parse(command, self.levels, Plan.from_commands(row["plan"]))
                if "profile" in row:
                    task = replace(task, profile=checked_name(row["profile"]))
                tasks.append(task)
            except ValueError as exc:
                raise ValueError(f"Task {i} | {exc}") from exc
        return tasks

    @staticmethod
    def encode(tasks):
        """Store profile names as labels beside snapshots, never as mutable references."""
        return [
            {"command": t.line, "plan": t.plan.commands(), **({"profile": t.profile} if t.profile else {})}
            for t in tasks
        ]

    def save(self, tasks):
        """Use the same portable plan commands as team profiles."""
        write_json(self.path, self.encode(tasks))

    def routines(self):
        """Load named lists independently of the active queue. Only the chosen list is parsed."""
        saved = read_json(self.library) if self.library.exists() else {}
        if not isinstance(saved, dict) or any(checked_name(name, "routine") != name for name in saved):
            raise ValueError("Unreadable routine library.")
        return saved

    def routine(self, verb, parts):
        """Copy a complete routine into or out of the editor. No operation starts play."""
        saved = self.routines()
        if verb == "list" and not parts:
            return "\n".join(sorted(saved, key=str.casefold)) or "No saved routines."
        name = checked_name(" ".join(parts), "routine")
        existing = saved_name(saved, name)
        if verb == "save":
            if existing:
                raise ValueError(f"Already saved. Use queue update {existing} to replace it.")
        elif not existing or verb == "list":
            raise ValueError("Choose a saved routine with queue list.")
        name = existing or name
        if verb == "load":
            tasks = self.decode(saved[name])
            validate_queue(tasks)
            self.save(tasks)
            return f"Loaded {name} | {len(tasks)} tasks. Review before starting."
        if verb == "delete":
            del saved[name]
            result = f"Deleted {name}. Current tasks unchanged."
        else:
            tasks = self.load()
            validate_queue(tasks)
            saved[name] = self.encode(tasks)
            result = f"Saved {name} | {len(tasks)} tasks."
        write_json(self.library, saved)
        return result

    def edit(self, args, plan):
        """Apply the GUI or terminal edit. Row numbers presented to players start at one."""
        if args and args[0] in ("save", "update", "load", "delete", "list"):
            return self.routine(args[0], args[1:])
        tasks = self.load()
        if not args:
            return (
                "\n".join(
                    f"{i}. {t.line}" + (f"  [{t.profile}]" if t.profile else "")
                    for i, t in enumerate(tasks, 1)
                )
                or "Queue empty."
            )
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
        elif verb == "profile" and parts:
            row = index(parts[0])
            name = ""
            if len(parts) > 1:
                teams = profiles(self.teams)
                name = saved_name(teams, checked_name(" ".join(parts[1:])))
                if not name:
                    raise ValueError("Choose a saved team from Profiles.")
                plan, _ = teams[name]
            tasks[row] = replace(tasks[row], plan=plan, profile=name)
        elif verb == "clear" and not parts:
            tasks.clear()
        else:
            raise ValueError(
                "Use queue, queue add ROUTE, replace N ROUTE, move N M, remove N, clear or start."
            )
        self.save(tasks)
        return f"Queue saved | {len(tasks)} tasks."
