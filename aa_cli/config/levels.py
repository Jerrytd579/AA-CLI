"""Names connect three parts of the application.

The GUI builds its choices from routes(), the shell passes a chosen command
to destination(), and the live worker receives the resulting game label.
A saved recording may already contain that label, so resolve() accepts it.
"""

import re
from dataclasses import dataclass

from aa_cli.storage.files import read_json, write_json

STORY = (
    "Planet Greenie",
    "Walled City",
    "Snowy Town",
    "Sand Village",
    "Navy Bay",
    "Fiend City",
    "Spirit World",
    "Ant Kingdom",
    "Magic Town",
    "Haunted Academy",
    "Magic Hills",
    "Space Center",
    "Alien Spaceship",
    "Fabled Kingdom",
    "Ruined City",
    "Puppet Island",
    "Virtual Dungeon",
    "Snowy Kingdom",
    "Dungeon Throne",
    "Mountain Temple",
    "Rain Village",
    "Shibuya District",
)
LEGEND = (
    "Magic Hills",
    "Spirit Invasion",
    "Space Center",
    "Fabled Kingdom",
    "Ruined City",
    "Virtual Dungeon",
    "Dungeon Throne",
    "Rain Village",
)
RAIDS = (
    "Ant Kingdom (Midnight)",
    "Sacred Planet",
    "Strange Town",
    "Ruined City (The Menace)",
    "Cursed Festival",
    "Sand Village",
    "Nightmare Train",
    "Future City",
    "Future City (Tyrant's Invasion)",
    "Storm Hideout",
)
PORTALS = (
    "Alien Portal",
    "Puppet Portal",
    "Demon Leader's Portal",
    "Eclipse Portal",
    "Noble Portal",
    "Shibuya Portal",
)
MODES = (
    "Dungeon",
    "Infinity Castle",
    "Cursed Womb",
    "Fool's Hunt",
    "Misty Village",
    "Misty Village Day Stage",
    "Misty Village Night Stage",
    "Misty Tower",
    "Summer Hunt",
    "Sky Portal",
    "Kai Planet",
    "Bloodstained Streets (Artifact)",
)
BUILTIN = (
    list(STORY)
    + [f"{name} (Legend)" for name in LEGEND]
    + [f"{name} (Raid)" for name in RAIDS]
    + list(PORTALS)
    + list(MODES)
)


def act_choices(name):
    """List the chapters available under a world. An Infinite run has no act number."""
    if name in STORY:
        return [f"Act {i}" for i in range(1, 7)] + ["Infinite"]
    if name.endswith(" (Raid)"):
        return [f"Act {i}" for i in range(1, 6)]
    if name.endswith(" (Legend)"):
        return [f"Act {i}" for i in range(1, 4)]
    return []


# Friendly menu names map back to the canonical labels used by live play,
# saved recordings and replay. Preserve full names in the legacy catalog.
AREAS = {
    "mansion": "Infinity Mansion",
    "challenges": "Challenges",
    "raids": "Raids",
    "stadium": "Heaven's Stadium",
}


def area_name(query):
    """Translate a short teleport command into its label in the lobby."""
    names = AREAS
    if query.casefold() not in names:
        raise ValueError("Use area mansion, area challenges, area raids or area stadium.")
    return names[query.casefold()]


MODES_BY_NAME = {
    "story": {n: n for n in STORY},
    "infinite": {n: f"{n} Infinite" for n in STORY},
    "legend": {n: f"{n} (Legend)" for n in LEGEND},
    "raid": {n: f"{n} (Raid)" for n in RAIDS},
    "portal": {n.removesuffix(" Portal"): n for n in PORTALS},
}


RUN_MODES = (
    *MODES_BY_NAME,
    "challenge",
    "daily",
    "stadium",
    "mansion",
    "dungeon",
    "misty",
    "summer",
    "other",
)


def run_catalog(extra=()):
    """Map each terminal spelling to the label used by live runs and recordings."""
    routes = {}
    for mode, names in MODES_BY_NAME.items():
        for name, label in names.items():
            if mode in ("story", "legend", "raid"):
                for act in act_choices(label):
                    if act.startswith("Act "):
                        routes[f"{mode} {name} {act[4:]}"] = f"{label} {act}"
            else:
                routes[f"{mode} {name}"] = label
    routes["summer"] = "Summer Hunt"
    routes["misty"] = "Misty Village"
    routes["misty day"] = "Misty Village Day Stage"
    routes["misty night"] = "Misty Village Night Stage"
    routes["dungeon"] = "Dungeon"
    routes["dungeon keys"] = "Dungeon Keys"
    routes["mansion"] = "Infinity Castle"
    routes["challenge"] = "Challenge"
    routes["daily challenge"] = "Daily Challenge"
    routes["stadium climb"] = "Heaven's Stadium Climb"
    reserved = {n.casefold() for n in (*BUILTIN, *routes.values(), *routes)}
    for name in MODES:
        if name in routes.values():
            continue
        routes[f"other {name}"] = name
    for name in extra:
        name = " ".join(name.split())
        if name.casefold() not in reserved:
            routes[f"other {name}"] = name
            reserved.add(name.casefold())
    return routes


@dataclass
class Target:
    """A world name, the list that contains it, and the requested act or Infinite option."""

    name: str
    mode: str
    act: str

    @classmethod
    def parse(cls, text):
        """Split the saved level label. Infinite is a choice inside the Story list."""
        raw = re.sub(r" (?:Act [1-6]|Infinite)$", "", text)
        act = text[len(raw) :].strip() or "Act 1"
        for mode in ("Raid", "Legend"):
            if raw.endswith(f" ({mode})"):
                return cls(raw[: -(len(mode) + 3)], mode, act)
        return cls(raw, "Story" if raw in STORY else raw, act)


class Levels:
    """Combine the built-in catalog with names in the active user data folder."""

    def __init__(self, root):
        """Validate the saved list before the terminal or GUI builds its menu."""
        self.path = root / "levels.json"
        self.extra = read_json(self.path) if self.path.exists() else []
        if not isinstance(self.extra, list) or not all(
            isinstance(s, str) and s.strip() for s in self.extra
        ):
            raise ValueError("Invalid levels.json. Expected a list of level names.")

    def routes(self):
        """Return the command-to-display-name map used by both interfaces."""
        return run_catalog(self.extra)

    def destination(self, command):
        """Resolve an exact command and suggest the canonical spelling for common near misses."""
        query = " ".join(command.split()).casefold()
        routes = self.routes()
        for route, label in routes.items():
            if route.casefold() == query:
                return label
        for route, label in routes.items():
            if query == label.casefold() or (route.endswith(" 1") and query == route[:-2].casefold()):
                raise ValueError(f"Use {route}.")
        raise ValueError("Unknown destination. Type levels for exact commands. Acts require a number.")

    def names(self):
        """List each display name once, preserving the order of the game menu."""
        return list(dict.fromkeys(BUILTIN + self.extra))

    def resolve(self, value):
        """Match a stored game label, including labels saved by earlier recordings."""
        value = " ".join(value.split()).casefold()
        for name in self.names():
            if name.casefold() == value:
                return name
        for name in BUILTIN:
            for act in act_choices(name):
                label = f"{name} {act}"
                if value == label.casefold():
                    return label
        raise ValueError("Unknown level. Type levels, or use levels add NAME for a new map.")

    def add(self, value):
        """Save a new custom label unless the same destination is already known."""
        name = " ".join(value.split())
        if not re.fullmatch(r"[\w][\w .,()'’&-]{0,79}", name):
            raise ValueError("Use a level name of 1 to 80 characters.")
        try:
            return self.resolve(name)
        except ValueError:
            pass
        if f"other {name}" not in run_catalog([name]):
            raise ValueError("That name is reserved for a built-in command.")
        updated = self.extra + [name]
        # Update the in-memory menu only after the new catalog reached disk.
        write_json(self.path, updated)
        self.extra = updated
        return name

    def suggestions(self, value):
        """Offer partial name matches while typing, putting numbered acts first."""
        query = value.casefold()
        variants = [
            f"{name} {act}"
            for name in BUILTIN
            if query.startswith(name.casefold() + " ")
            for act in act_choices(name)
            if f"{name} {act}".casefold().startswith(query)
        ]
        if variants:
            return variants + [name for name in self.names() if name.casefold().startswith(query)]
        return [name for name in self.names() if query in name.casefold()]
