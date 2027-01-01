"""The command grammar shared by the GUI, terminal and script entry points.

The form produces a line of text. words() keeps a multi-word destination
together. parse_run() separates the action, canonical route and options.
Levels resolves the route to the game label before Live starts a worker.
This module does not import any GUI or desktop code.
"""

import re
import shlex
from dataclasses import dataclass

from .levels import RUN_MODES, run_catalog

# A bare mode may be a complete command or the start of a longer route.
STANDALONE = {"challenge", "mansion", "dungeon", "misty", "summer"}
SOLO_MODES = {"story", "legend", "infinite", "stadium"}
LOCAL_ONLY = {"area", "dungeon"}
# This order also controls the Repeat fields in the desktop form.
CURRENCY_MODES = {"story", "legend", "infinite", "raid", "mansion", "stadium"}
CURRENCY_LEVELS = frozenset(
    level for command, level in run_catalog().items() if command.split()[0] in CURRENCY_MODES
)
RESOURCES = {"pearls": "Pearls", "gems": "Gems", "gold": "Gold", "chests": "Chests", "rare_chests": "Rare"}
GOALS = {"runs": "Runs", "wins": "Wins", "loss_streak": "Loss streak", **RESOURCES}
GOAL_FLAGS = {"--" + name.replace("_", "-"): name for name in GOALS}


def resource_choices(mode):
    """List the resource controls available for one command family."""
    if mode in CURRENCY_MODES:
        return ("gems", "gold")
    if mode == "dungeon":
        return ("chests", "rare_chests")
    return ("pearls",) if mode == "summer" else ()


def goal_maximum(name):
    """Currency totals need more digits than match or chest counts."""
    return 99_999_999 if name in ("pearls", "gems", "gold") else 9999


@dataclass(frozen=True)
class RunOptions:
    """Keep the requested route settings separate from changes made during a match."""

    solo: bool = False
    multiplayer: bool = False
    hordes: bool = False
    wave_goal: int | None = None
    key_limit: int = 1
    runs: int | None = None
    wins: int | None = None
    loss_streak: int | None = None
    pearls: int | None = None
    gems: int | None = None
    gold: int | None = None
    chests: int | None = None
    rare_chests: int | None = None
    # Keep the old default for saved queues and recordings made before Hard.
    hard: bool = False

    @property
    def resource(self):
        """Return the selected resource name, if any, alongside ordinary run limits."""
        return next((name for name in RESOURCES if getattr(self, name) is not None), None)

    @classmethod
    def from_recording(cls, data):
        """Read only named route options. Earlier recordings can use the defaults."""
        if not isinstance(data, dict):
            raise ValueError("Invalid recording options.")
        try:
            return cls(**data)
        except TypeError as exc:
            raise ValueError("Unknown recording option.") from exc

    def validate(self, level, mode):
        """Check resolved settings for a live session or an offline recording."""
        for flag, name in GOAL_FLAGS.items():
            value = getattr(self, name)
            if value is not None:
                if mode != "repeat" or level == "Dungeon Keys":
                    raise ValueError("Match goals require Repeat on a playable stage.")
                if type(value) is not int or not 1 <= value <= goal_maximum(name):
                    raise ValueError(f"Use {flag} with a whole number from 1 to {goal_maximum(name)}.")
        if self.pearls and level != "Summer Hunt":
            raise ValueError("--pearls is only available for Repeat Summer Hunt.")
        if sum(getattr(self, name) is not None for name in RESOURCES) > 1:
            raise ValueError("Choose one resource goal per task.")
        if (self.gems or self.gold) and level not in CURRENCY_LEVELS:
            raise ValueError(
                "Gem and Gold goals require Story, Legend, Infinite, Raid, Mansion or Stadium."
            )
        if (self.chests or self.rare_chests) and level != "Dungeon":
            raise ValueError("Chest goals require Repeat Dungeon.")
        if self.wins and level.endswith(" Infinite"):
            raise ValueError("Infinite ends in defeat. Use --runs with an optional --wave cutoff.")
        if not all(isinstance(flag, bool) for flag in (self.solo, self.multiplayer, self.hordes)):
            raise ValueError("Solo, multiplayer and hordes must be true or false.")
        # In Python a boolean is also an integer. Do not accept True as a
        # request for wave one or permission to use one Dungeon key.
        if type(self.key_limit) is not int or not 0 <= self.key_limit <= 999:
            raise ValueError("Use a Dungeon key limit from 0 to 999.")
        if self.multiplayer and (
            self.solo
            or self.wave_goal is not None
            or mode not in ("play", "repeat")
            or level in ("Dungeon", "Dungeon Keys")
        ):
            raise ValueError("--multiplayer works with match modes, without --solo, --wave or Dungeon.")
        if self.wave_goal is not None and (
            type(self.wave_goal) is not int
            or not 1 <= self.wave_goal <= 9998
            or not level.endswith(" Infinite")
        ):
            raise ValueError("Use a wave from 1 to 9998 on an Infinite stage.")
        if self.hordes and level != "Heaven's Stadium Climb":
            raise ValueError("--hordes applies only to stadium climb.")
        if type(self.hard) is not bool or (self.hard and level != "Infinity Castle"):
            raise ValueError("--hard applies only to mansion.")

    def validate_party(self, level):
        """Only promise solo verification where the room layout is known."""
        if not self.solo:
            return
        from aa_cli.config.fixed import MAP_ROWS
        from aa_cli.config.levels import Target

        target = Target.parse(level)
        if level != "Heaven's Stadium Climb" and target.name not in MAP_ROWS.get(target.mode, {}):
            raise ValueError("Solo verification is available on Story, Infinite and Legend stages.")


def words(line):
    """Split a command line without breaking quoted paths or multi-word level names."""
    # Keep Windows backslashes literal while supporting quoted filenames.
    raw = line.strip().split(maxsplit=1)
    if len(raw) == 2 and raw[0].lower() == "queue":
        # Keep embedded stage names, including apostrophes, intact for the
        # ordinary command parser. No general command is ever queued.
        return [raw[0], *raw[1].split()]
    if len(raw) == 2 and raw[0].lower() in (
        *RUN_MODES,
        "area",
        "play",
        "repeat",
        "record",
        "replay",
        "preview",
        "pick",
        "levels",
    ):
        # Map names can include apostrophes, spaces and parentheses.
        tail = raw[1]
        if raw[0].lower() in RUN_MODES and tail.startswith("--"):
            return [raw[0], *tail.split()]
        if raw[0].lower() in (*RUN_MODES, "repeat", "record"):
            match = re.search(r"\s+(?=--[a-z])", tail)
            if match:
                return [raw[0], tail[: match.start()].strip('"'), *tail[match.end() :].split()]
        if raw[0].lower() == "levels" and tail.lower().startswith("add "):
            return [raw[0], "add", tail[4:].strip().strip('"')]
        return [raw[0], tail.strip('"')]
    lexer = shlex.shlex(line, posix=True)
    lexer.whitespace_split = True
    lexer.commenters = ""
    lexer.escape = ""
    return list(lexer)


def stage_name(text):
    """Accept the full in-game name after Repeat or Record without duplicating the catalog."""
    return re.sub(r"^infinity\s+mansion(?=\s|$)", "mansion", text, flags=re.IGNORECASE)


def parse_run(cmd, arguments):
    """Split a mode, repeat or record command without mutating the input list.

    For example, repeat infinite Snowy Town --wave 10 produces the action
    repeat, route infinite Snowy Town and the option wave_goal=10.
    """
    options = {}
    rest = list(arguments)
    if cmd in RUN_MODES:
        rest = [cmd, *rest]
        cmd = "play"
    # Remove complete option pairs together. This lets a wave or key limit
    # precede or follow a goal without accidentally borrowing its value.
    for flag, name in GOAL_FLAGS.items():
        if flag not in rest:
            continue
        index = rest.index(flag)
        if cmd != "repeat":
            raise ValueError(f"{flag} requires Repeat.")
        if (
            rest.count(flag) != 1
            or index + 1 >= len(rest)
            or not re.fullmatch(r"[1-9][0-9]{0,7}", rest[index + 1])
            or int(rest[index + 1]) > goal_maximum(name)
        ):
            raise ValueError(f"Use {flag} once with a whole number from 1 to {goal_maximum(name)}.")
        options[name] = int(rest[index + 1])
        del rest[index : index + 2]
    # Remove the on/off switches wherever they occur before parsing options with values.
    # This allows a solo flag on either side of a wave cutoff.
    for flag in ("--solo", "--multiplayer", "--hordes", "--hard"):
        if flag in rest:
            rest.remove(flag)
            options[flag[2:]] = True
    if "--keys" in rest:
        if (
            len(rest) != 3
            or rest[0].lower() != "dungeon"
            or rest[-2] != "--keys"
            or not re.fullmatch(r"0|[1-9][0-9]{0,2}", rest[-1])
        ):
            raise ValueError("Use dungeon --keys N (0 to 999)")
        options["key_limit"] = int(rest[-1])
        rest = rest[:-2]
    if "--wave" in rest:
        if (
            len(rest) < 3
            or rest[-2] != "--wave"
            or not re.fullmatch(r"[1-9][0-9]{0,3}", rest[-1])
            or int(rest[-1]) > 9998
        ):
            raise ValueError("Use infinite LEVEL --wave NUMBER (1 to 9998)")
        options["wave_goal"] = int(rest[-1])
        rest = rest[:-2]
    selection = stage_name(" ".join(rest).strip())
    mode = selection.casefold().partition(" ")[0]
    if "multiplayer" in options and (mode in LOCAL_ONLY or {"solo", "wave_goal"} & set(options)):
        raise ValueError("--multiplayer cannot be used with --solo, --wave, Dungeon.")
    if "hordes" in options and mode != "stadium":
        raise ValueError("--hordes applies only to stadium climb.")
    if "hard" in options and selection.casefold() != "mansion":
        raise ValueError("--hard applies only to mansion.")
    if "solo" in options and mode not in SOLO_MODES:
        raise ValueError("--solo requires Story, Infinite, Legend or Stadium.")
    if "wave_goal" in options and mode != "infinite":
        raise ValueError("--wave is only available on Infinite stages")
    return cmd, selection, options
