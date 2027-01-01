"""Locate room icons in a fitted, randomly generated Dungeon map.

The white frame marks the room being inspected. The pin marks progress.
Center preserves the selection but can leave outside rooms clipped.
Measuring its border lets us adapt the zoom before revisiting an icon.
Only the right-hand preview can authorize a fight or a room action.
"""

from dataclasses import dataclass
from itertools import combinations

import numpy as np


@dataclass(frozen=True)
class Grid:
    """Measured spacing in reference pixels and the selected room's center."""

    x: int
    y: int
    width: float
    height: float

    def centers(self, board):
        """Yield possible tiles inside the fitted viewport, excluding Bag and the bottom controls.

        An odd number of columns puts a tile in the middle. An even count
        puts a seam there. The observed white outline tells us which.
        """

        def axis(center, chosen, step, low, high):
            """Use the nearest half-cell to avoid accumulating outline rounding errors."""
            half = round(2 * (chosen - center) / step) % 2
            return [
                v for i in range(-10, 11) if low <= (v := round(center + (i + half * 0.5) * step)) <= high
            ]

        cx, cy = board.middle
        xs = axis(cx, self.x, self.width, 205, 474)
        ys = axis(cy, self.y, self.height, cy - 95, cy + 81)
        for y in ys:
            for x in xs:
                yield x, y


def outline(frame, board, *, dim=False):
    """Find two white edges of the same rectangle. Ignore the pin and the Shrine's cream border."""
    import cv2

    left, top = 184, board.menu - 255
    area = np.asarray(frame.crop((left, top, 484, board.menu - 52)))
    white = (area.min(axis=2) > (132 if dim else 174)) & (np.ptp(area, axis=2) < (68 if dim else 42))
    # Keep individual rows because adjoining white rooms can touch for
    # one row. On the second pass, a Vault's two gold locks can cover
    # the middle of one horizontal edge. Bridge only gaps that leave
    # substantial white segments on both sides. The two upright edges
    # below still have to support the resulting rectangle.
    mask = cv2.morphologyEx(white.astype("uint8"), cv2.MORPH_CLOSE, np.ones((1, 5), np.uint8))
    lines = []
    for i in np.flatnonzero(mask.sum(axis=1) >= 16):
        edges = np.flatnonzero(np.diff(np.pad(mask[i], (1, 1)))).reshape(-1, 2)
        if dim:
            for (x, stop), (start, end) in zip(edges, edges[1:]):
                if min(stop - x, end - start) >= 8 and start - stop <= min(22, (end - x) // 2):
                    lines.append((int(x + end) // 2, int(i), int(end - x)))
        for x, end in edges:
            if 16 <= end - x <= 100:
                lines.append((int(x + end) // 2, int(i), int(end - x)))
    choices = []
    for (x1, y1, w1), (x2, y2, w2) in combinations(lines, 2):
        length = y2 - y1
        width = max(w1, w2)
        # A selected tile is outlined just outside the artwork. Its
        # artwork is seven pixels wide for every five pixels of height.
        if abs(x1 - x2) > 4 or not 16 <= length <= 76 or abs(w1 - w2) > 9:
            continue
        pitch = length - 3
        if not 1.1 * pitch <= width <= 1.4 * pitch + 6:
            continue
        x = (x1 + x2) // 2
        y = (y1 + y2) // 2
        # Count both upright sides near the expected edges. This also
        # rejects text and equipment artwork with two bright stripes.
        half = round(0.7 * pitch + 1)
        sides = white[y1 + 3 : y2 - 2]
        support = [
            sides[:, max(0, edge - 4) : edge + 5].any(axis=1).mean() for edge in (x - half, x + half)
        ]
        if max(support) < 0.6:
            continue
        score = sum(support) + 0.02 * length
        # Use both dimensions if the left and right edges are visible.
        # Near the viewport rim the game darkens part of one edge.
        step = (pitch * 1.4 + width - 2) / 2 if abs(width - 2 - pitch * 1.4) < 4 else pitch * 1.4
        choices.append((score, Grid(x + left, y + top, step, step / 1.4)))
    if choices:
        return max(choices, key=lambda pair: pair[0])[1]
    # The red Boss artwork bleeds through its white outline at a small zoom.
    return None if dim else outline(frame, board, dim=True)


def tiles(frame, board, *, prefer=None):
    """Propose icons to inspect. Only the full preview can authorize an action.

    On a resumed map, every inspection can mean a reset and three zoom
    clicks. A brown Shop or red Boss background can move its preview up
    the list, but an incorrect hint never changes eligibility or rank.
    """
    grid = outline(frame, board)
    if not grid:
        return ()
    points = []
    first = []
    dx, dy = round(0.31 * grid.width), round(0.3 * grid.height)
    for x, y in grid.centers(board):
        area = np.asarray(frame.crop((x - dx, y - dy, x + dx, y + dy)))
        bright = area.max(axis=2) > 116
        color = (np.ptp(area, axis=2) > 47) & bright
        r, g, b = area.transpose(2, 0, 1)
        check = (g > 150) & (r < 190) & (b < 87)
        # The unlit background, question marks and blank connectors lack
        # colored ink. A cleared room has a large green tick in its place.
        if check.sum() > 0.7 * color.sum() and check.mean() > 0.065:
            continue
        if color.mean() < 0.022:
            # The Forge has a gray anvil on a nearly black tile. Its
            # muted blue-gray ink is easy to miss in the color check.
            steel = (b > 65) & (b > r * 1.07) & (b > g * 1.04) & (b < g * 1.28)
            if steel[dy - 3 : dy + 4].mean() < 0.065 or np.median(r) > 15:
                continue
        likely = (prefer == "shop" and ((r > 58) & (r > g * 1.25) & (g > b * 1.25)).mean() > 0.30) or (
            prefer == "boss" and np.median(r) > 42 and np.median(g) < 30 and np.median(b) > 20
        )
        (first if likely else points).append((x, y))
    return tuple(first + points)
