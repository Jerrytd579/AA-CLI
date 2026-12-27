"""Named colors for the desktop companion, independent of team and gameplay settings.

The companion has one Tk root. Widgets look up current colors when drawing,
including rows that get recreated after a priority drag. Existing widgets
keep a copy of the old color strings until the user changes the theme.
"""

from typing import NamedTuple

from aa_cli.storage.files import read_json, write_json


class Palette(NamedTuple):
    """UI roles, with distinct values within a palette for one-to-one recoloring."""

    bg: str
    panel: str
    field: str
    edge: str
    text: str
    muted: str
    accent: str
    tint: str
    good: str
    error: str
    hover: str
    stop: str
    caption: str


DEFAULT = "Midnight"
# Rows group the four surfaces, four text and accent roles, then the
# success, error, hover, stop button and landscape caption colors.
# fmt: off
PALETTES = {
    "Midnight": Palette(
        "#0c0e18", "#151827", "#222638", "#303649",
        "#f1f3ff", "#a4aec9", "#b49aff", "#382f57",
        "#60e1c2", "#ff8b9c", "#cebdff", "#392233", "#d1d5ed",
    ),
    "Forest": Palette(
        "#091815", "#112421", "#1b3430", "#30504a",
        "#ebfff7", "#aacac0", "#69e0af", "#20483d",
        "#e0db8e", "#ff9f9a", "#9ef5d1", "#412729", "#c9ecdb",
    ),
    "Ember": Palette(
        "#1a100e", "#291b17", "#392823", "#5b4035",
        "#fff6ed", "#d4b7a6", "#ffb067", "#57311c",
        "#a7e4bc", "#ff9890", "#ffd296", "#482325", "#f4dbbf",
    ),
    "Rose": Palette(
        "#1b0e17", "#291723", "#392335", "#57374b",
        "#fff2f9", "#d6b4c6", "#ff98c5", "#562844",
        "#8de8da", "#ffad94", "#ffc1dc", "#46222c", "#f3cfdf",
    ),
}
# fmt: on
current = PALETTES[DEFAULT]


def preference(path):
    """Keep an old or damaged appearance file from blocking a valid team profile."""
    try:
        data = read_json(path)
    except (OSError, ValueError):
        return DEFAULT
    name = data.get("theme") if isinstance(data, dict) else None
    return name if isinstance(name, str) and name in PALETTES else DEFAULT


def save(path, name):
    """Commit a known theme using the same atomic writer as the team library."""
    if name not in PALETTES:
        raise ValueError("Unknown theme.")
    write_json(path, {"theme": name})


def select(name):
    """Select future drawing colors and map previously drawn roles to their replacements."""
    global current
    old, current = current, PALETTES[name]
    return dict(zip(old, current))
