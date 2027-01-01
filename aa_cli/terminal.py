"""Interactive command suggestions. Accepting a completion only edits the line.

The GUI console uses the same Menu as the terminal. Shell.execute validates
the completed command when the user submits it.
"""

from prompt_toolkit import PromptSession
from prompt_toolkit.completion import Completer, Completion
from prompt_toolkit.key_binding import KeyBindings

from aa_cli.config.commands import (
    GOAL_FLAGS,
    LOCAL_ONLY,
    RESOURCES,
    SOLO_MODES,
    STANDALONE,
    resource_choices,
    stage_name,
)
from aa_cli.config.levels import AREAS, RUN_MODES
from aa_cli.config.plan import PLAN_OPTIONS, SWITCHES
from aa_cli.config.support import SPA_DEFAULTS

COMMANDS = (
    "modes",
    "plan",
    "area",
    *RUN_MODES,
    "checkplay",
    "checkwalk",
    "repeat",
    "finish",
    "queue",
    "record",
    "replay",
    "preview",
    "pick",
    "levels",
    "status",
    "stats",
    "recovery",
    "sites",
    "routes",
    "alerts",
    "stop",
    "demo",
    "team",
    "limits",
    "pause",
    "resume",
    "step",
    "lookup",
    "window",
    "capture",
    "teach",
    "hotbar",
    "portrait",
    "inspect",
    "paths",
    "help",
    "quit",
)


class Menu(Completer):
    """Suggest valid next words based on the catalog and text before the cursor."""

    def __init__(self, levels):
        """Keep the catalog object so custom levels appear immediately after they are added."""
        self.levels = levels

    def get_completions(self, document, complete_event):
        """Offer categories, stage names and compatible options for the current input."""
        if document.text_after_cursor:
            return
        line = document.text_before_cursor.lstrip()
        command, space, query = line.partition(" ")
        if not space:
            for cmd in COMMANDS:
                if cmd.startswith(command.casefold()):
                    yield Completion(cmd, start_position=-len(command))
        elif command.lower() == "alerts":
            from aa_cli.config.alerts import CHANNELS, EVENTS

            for item in (
                "off",
                *(f"{channel} {event}" for channel in CHANNELS if channel != "off" for event in EVENTS),
            ):
                if item.startswith(query):
                    yield Completion(item, start_position=-len(query))
        elif command.lower() in ("sites", "routes"):
            for item in ("on", "off", "clear"):
                if item.startswith(query):
                    yield Completion(item, start_position=-len(query))
        elif command.lower() in ("stats", "recovery"):
            from aa_cli.storage.statistics import PERIODS

            for item in (*PERIODS, "export ", *("export " + span for span in PERIODS)):
                if item.startswith(query):
                    yield Completion(item, start_position=-len(query))
        elif command.lower() == "queue":
            for item in (
                "add ",
                "replace ",
                "move ",
                "remove ",
                "clear",
                "start",
                "progress",
                "resume",
                "profile ",
                "save ",
                "load ",
                "delete ",
                "update ",
                "list",
            ):
                if item.startswith(query):
                    yield Completion(item, start_position=-len(query))
        elif command.lower() == "plan":
            for option in (*PLAN_OPTIONS, "reset"):
                name = option if option == "reset" else option + " "
                if name.startswith(query) and name != query:
                    yield Completion(name, start_position=-len(query))
                elif query.startswith(name):
                    if option in SWITCHES:
                        values = ("on", "off")
                    elif option in SPA_DEFAULTS:
                        values = (SPA_DEFAULTS[option].signed, "0", "reset")
                    else:
                        continue
                    for value in values:
                        if (name + value).startswith(query):
                            yield Completion(name + value, start_position=-len(query))
        elif command.lower() == "area":
            for name in AREAS:
                if name.startswith(query.casefold()):
                    yield Completion(name, start_position=-len(query))
        elif command.lower() in ("pick", "preview"):
            for name in self.levels.suggestions(query.strip('"')):
                yield Completion(name, start_position=-len(query))
        elif command.lower() in (*RUN_MODES, "repeat", "record", "levels"):
            mode = command.lower()
            if mode in ("repeat", "record"):
                query = stage_name(query)
            if mode == "repeat" and query.endswith(" "):
                stage = query.split(" --", 1)[0].strip().casefold()
                if stage != "dungeon keys" and any(stage == k.casefold() for k in self.levels.routes()):
                    flags = query.split()
                    choices = resource_choices(stage.partition(" ")[0])
                    selected = any(GOAL_FLAGS.get(flag) in RESOURCES for flag in flags)
                    for flag, name in GOAL_FLAGS.items():
                        if name in RESOURCES and (name not in choices or selected):
                            continue
                        if flag not in flags and not (flag == "--wins" and stage.startswith("infinite ")):
                            yield Completion(flag + " ", display_meta="Repeat limit")
            if mode == "levels":
                for route in self.levels.routes():
                    if query.casefold() in route.casefold():
                        yield Completion(route, start_position=-len(query))
                return
            if mode in ("repeat", "record"):
                mode, sep, tail = query.partition(" ")
                if not sep:
                    for name in RUN_MODES:
                        if name.startswith(mode.casefold()):
                            yield Completion(
                                name + ("" if name in STANDALONE else " "), start_position=-len(mode)
                            )
                    return
                mode, query = mode.casefold(), tail
            if mode == "mansion":
                # This route has no stage name, so there is no name prefix
                # to match in the general stage completion loop below.
                prefix = query.rpartition(" ")[2]
                if "--hard" not in query.split() and "--hard".startswith(prefix):
                    yield Completion("--hard", start_position=-len(prefix), display_meta="Hard difficulty")
            for route in self.levels.routes():
                category, _, name = route.partition(" ")
                if category != mode or not name:
                    continue
                if query.casefold().startswith(name.casefold() + " "):
                    flags = query[len(name) + 1 :].split()
                    if mode in SOLO_MODES and not {"--solo", "--multiplayer"} & set(flags):
                        if query.endswith(" "):
                            yield Completion("--solo")
                    if (
                        query.endswith(" ")
                        and mode not in LOCAL_ONLY
                        and not {"--solo", "--wave", "--multiplayer"} & set(flags)
                    ):
                        yield Completion("--multiplayer")
                    if (
                        query.endswith(" ")
                        and mode == "infinite"
                        and not {"--wave", "--multiplayer"} & set(flags)
                    ):
                        yield Completion("--wave ", display_meta="Stop after completing a wave")
                    if query.endswith(" ") and mode == "stadium" and "--hordes" not in flags:
                        yield Completion("--hordes")
                elif query.casefold() in name.casefold():
                    yield Completion(name, start_position=-len(query))


def interactive_prompt(levels, live_bar=None):
    """Build a terminal prompt with history and optional completion choices."""
    keys = KeyBindings()

    @keys.add("tab")
    def complete(event):
        """Open the suggestions list or step through existing suggestions."""
        buf = event.current_buffer
        state = buf.complete_state
        if state and state.completions:
            choice = state.current_completion or state.completions[0]
            buf.apply_completion(choice)
        else:
            buf.start_completion(select_first=False)

    return PromptSession(
        "aa> ",
        completer=Menu(levels),
        complete_while_typing=True,
        bottom_toolbar=live_bar,
        refresh_interval=0.5 if live_bar else None,
        reserve_space_for_menu=8,
        key_bindings=keys,
    ).prompt
