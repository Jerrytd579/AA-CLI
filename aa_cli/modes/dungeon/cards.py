"""Read Collection levels and hover titles on the 800 x 600 reference image.

The small printed levels help decide where to look first. The larger panel
that follows the pointer verifies each identity before a right-click.
"""

import re
from dataclasses import dataclass

import numpy as np

from .elements import element_at
from .team import Candidate


@dataclass(frozen=True)
class Layout:
    """Card centers and controls in reference pixels for a settled Collection.

    Roblox uses a larger text scale on a short window. The pinned row moves
    down, the card spacing shrinks, and the filter flyout moves separately.
    Pick a layout from the rendered title strip, never the monitor resolution.
    """

    columns: tuple[int, ...]
    equipped: int
    reserve: int
    search: tuple[int, int]
    clear_search: tuple[int, int]
    funnel: tuple[int, int]
    close: tuple[int, int]
    first_filter: tuple[int, int]
    spacing: int
    clear: tuple[int, int]
    gutter: int

    def button(self, index):
        """Locate one of seven secondary damage filters, four per row."""
        x, y = self.first_filter
        return x + self.spacing * (index % 4), y + self.spacing * (index // 4)


REGULAR = Layout(
    (207, 285, 364, 442, 520, 599),
    269,
    359,
    (474, 172),
    (553, 172),
    (600, 173),
    (671, 177),
    (685, 341),
    24,
    (723, 398),
    640,
)
COMPACT = Layout(
    (215, 291, 366, 441, 516, 592),
    282,
    368,
    (474, 186),
    (547, 186),
    (593, 188),
    (660, 192),
    (680, 351),
    25,
    (719, 411),
    632,
)


def layout(frame):
    """The orange Collection banner extends below row 193 on the short player."""
    red, green, blue = np.asarray(frame.crop((165, 194, 302, 200))).transpose(2, 0, 1)
    return COMPACT if ((red > 160) & (green > 98) & (blue < 105)).sum() > 180 else REGULAR


def card_level(frame, reader, x, y):
    """Read a level printed on a card, excluding the cost in its lower corner."""
    label = reader.line(frame, (x - 33, y - 31, x + 10, y - 13), 0.5)
    match = re.search(r"(?i)^l[vy]?\.?\s*(\d{1,3})\b", label)
    return int(match[1]) if match else 0


def candidates(frame, reader, element):
    """Return the first visible reserve row in descending level order.

    The equipped row and the half-visible, darkened row at the bottom are
    deliberately excluded. Name search brings a named reserve into view.
    """
    cards = []
    grid = layout(frame)
    for x in grid.columns:
        observed = element_at(frame, x + 23, grid.reserve - 2)
        if observed and (not element or observed == element):
            cards.append((card_level(frame, reader, x, grid.reserve), x, observed))
    return sorted(cards, key=lambda entry: -entry[0])


def panel_origin(frame, x, y):
    """Locate a dark hover panel next to the pointed card.

    Showing an extra stat increases its height. The game also flips the
    panel to the other side of the card when space is tight. Look for its
    flat charcoal background just above the white title on either side.
    """
    for left in (x + 49, x - 179):
        region = np.asarray(frame.crop((left + 7, y - 92, left + 123, y - 20)))
        dark = (region.max(axis=2) < 36) & (region.min(axis=2) > 8)
        # A single dark divider from the header can sit above the tooltip.
        # Require five adjacent rows to belong to the panel.
        lines = np.flatnonzero(np.convolve(dark.sum(axis=1) > 92, np.ones(5), "valid") == 5)
        if not len(lines):
            continue
        top = int(lines[0])
        if 12 <= top <= 36:
            yield left, y - 92 + top


def hover_card(frame, reader, x, y, element):
    """Read the complete title, including a second line, and current level."""
    for left, top in panel_origin(frame, x, y):
        level = reader.line(frame, (left + 5, top + 42, left + 78, top + 61), 0.52)
        match = re.search(r"(\d{1,3})\s*/\s*(\d{1,3})", level)
        if not match or not 1 <= int(match[1]) <= int(match[2]):
            continue
        title = np.asarray(frame.crop((left + 13, top, left + 111, top + 28)))
        white = (title.min(axis=2) > 150).sum(axis=1) > 2
        # A padlock can overlap the left edge of the title. A dark gap
        # between two rows of white letters is a better line-break signal.
        lines = (
            ((2, 16), (16, 30))
            if white[5:11].any() and not white[15:17].any() and white[18:24].any()
            else ((3, 27),)
        )
        words = [reader.line(frame, (left + 5, top + a, left + 126, top + b), 0.56) for a, b in lines]
        if not all(words):
            continue
        name = " ".join(words).replace("（", "(").replace("）", ")")
        # The font makes uppercase I and lowercase l nearly identical in II.
        name = re.sub(r"\bI[lI](?=\))", "II", name)
        if name.count("(") == name.count(")"):
            return Candidate(name, element, int(match[1]))
    return None
