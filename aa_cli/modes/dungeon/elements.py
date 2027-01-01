"""Read Dungeon ban marks and secondary damage from an 800 x 600 game image.

The small symbol below Physical or Magic is the element. An orange flame
and a gold spark can be small, so identify colored pixels across the icon
instead of trusting whichever pixel the mouse happens to point at.
"""

import numpy as np

from aa_cli.vision.reading import is_reference_frame, read_key

from .team import Restrictions

# Reference pixel centers in the bottom row, in slot order. Collection has
# a separate grid. Never use the grid position to infer a hotbar slot.
HOTBAR = (238, 303, 367, 432, 496, 560)
# Pillow expresses hue (color angle) on a 0–255 scale. Skip the red strike
# drawn across banned icons. Water's blue and Lightning's cyan are close,
# so reject weak mixtures instead of assigning a nearest color.
HUES = {
    "fire": (4, 21),
    "light": (31, 48),
    "wind": (56, 107),
    "lightning": (123, 140),
    "water": (141, 158),
    "dark": (172, 200),
    "rose": (209, 232),
}


def element_at(frame, x, y, *, banned=False, dim=False):
    """Return a strong secondary color or None for an unreadable or blank icon."""
    size = 7 if banned else 5
    region = frame.crop((x - size, y - size, x + size + 1, y + size + 1)).convert("HSV")
    hue, saturation, value = np.asarray(region).transpose(2, 0, 1)
    active = (saturation > (40 if dim else 60)) & (value > (60 if dim else 72 if banned else 95))
    if banned:
        # Omit the diagonal and its pink anti-aliased edge.
        yy, xx = np.indices(active.shape)
        active &= np.abs(yy - xx) > 2
    counts = sorted(
        ((int((active & (hue >= lo) & (hue <= hi)).sum()), name) for name, (lo, hi) in HUES.items()),
        reverse=True,
    )
    (hits, name), (runner_up, _) = counts[:2]
    if hits < (18 if banned else 22) or hits < runner_up * 1.18:
        return None
    return name


def slot_element(frame, slot, *, dim=False):
    """Read the lower of the two icons on a one-based hotbar card."""
    return element_at(frame, HOTBAR[slot - 1] + 18, 544, dim=dim)


def red_strokes(crop):
    """Isolate the red of a slash, allowing for brightness and screenshot compression."""
    r, g, b = np.asarray(crop.convert("RGB"), dtype=np.int16).transpose(2, 0, 1)
    return (r > 125) & (r - g > 48) & (r - b > 20) & (g < 135)


def crossed_slots(frame):
    """Require a long diagonal with clear edges, unlike a red costume or border."""
    affected = []
    for slot, x in enumerate(HOTBAR, 1):
        red = red_strokes(frame.crop((x - 21, 525, x + 21, 567)))
        # The fitted 800 and 1200 pixel players put the slash up to five
        # pixels apart. Check the edges relative to its observed center.
        lengths = [int(np.diagonal(red, offset=k).sum()) for k in range(-14, 15)]
        peak = max(lengths[7:-7])
        center = max(range(7, 22), key=lambda i: sum(lengths[i - 2 : i + 3]))
        if (
            lengths[center] >= 25
            and min(lengths[center - 1 : center + 2]) >= 19
            and max(lengths[center - 7], lengths[center + 7]) < 14
        ):
            affected.append(slot)
        elif peak >= 18:
            raise ValueError(f"Dungeon ban mark on slot {slot} is unclear.")
    return tuple(affected)


def ban_row(frame):
    """Locate the right-aligned row of slashed symbols at different preview heights.

    Find a thin diagonal within the rightmost icon. Tall red fills such as
    the lower half of Battle have red pixels on both sides and fail this test.
    """
    red = red_strokes(frame.crop((537, 225, 629, 375)))
    ys, xs = np.arange(14), np.arange(14)
    # Each row in scores is one possible start for a 14-pixel diagonal.
    rows = np.arange(red.shape[0] - 13)[:, None] + ys

    def strokes(x):
        """Count just the strike and reject wide regions of unrelated red."""
        columns = x - 537 - 7 + xs
        center = red[rows, columns].sum(axis=1)
        edges = red[rows, columns - 4].sum(axis=1) + red[rows, columns + 4].sum(axis=1)
        return np.where(edges <= 9, center, 0)

    scores = np.maximum.reduce([strokes(x) for x in (615, 616, 617)])
    best = int(scores.argmax())
    if scores[best] < 10:
        return None
    # Consecutive symbols are about twenty reference pixels apart.
    centers = []
    for x in (616, 596, 576, 556):
        count = max(strokes(x + dx)[best] for dx in (-2, -1, 0, 1, 2))
        if count >= 9:
            centers.append(x)
        elif count >= 5:
            raise ValueError("A Dungeon ban symbol is partially covered.")
        else:
            break
    return best + 232, centers


def restrictions(frame, reader):
    """Read only bans. Bonus multipliers on an open battle never force a swap."""
    if not is_reference_frame(frame):
        raise ValueError("Dungeon preview needs a fitted game window.")
    slots = crossed_slots(frame)
    row = ban_row(frame)
    if not row:
        if slots:
            raise ValueError("Crossed-out units are visible but the ban list is obscured.")
        return Restrictions()
    y, centers = row
    label = read_key(reader, frame, (492, y - 8, 552, y + 10), 0.52)
    types = frozenset(element_at(frame, x, y, banned=True) for x in centers)
    if "banned" not in label or None in types or len(types) != len(centers):
        raise ValueError("Dungeon ban list unreadable. No team changes or battle click.")
    for slot in slots:
        if slot_element(frame, slot, dim=True) not in types:
            raise ValueError(f"Slot {slot} does not match the Dungeon ban list.")
    return Restrictions(types, slots)
