"""Translate the small map in the bottom right into local directions.

The map is a sketch. Its pixels have a different scale from the field.
The avatar arrow supplies position and heading, and the heart marks the
defended end. The approach reader uses connected road pixels to suggest a
walk. The route reader gives board.py a shape to match against terrain.
"""

from dataclasses import dataclass

import numpy as np
from PIL import Image, ImageFilter

from aa_cli.vision.reading import is_reference_frame

# Normalized capture coordinates, excluding both outlines and the rounded corners.
BOX = (655, 455, 786, 583)


def green_route(frame):
    """Keep the early, unobstructed route, but never cache a player position."""
    if not is_reference_frame(frame):
        return None
    rim = np.asarray(frame.crop((662, 443, 778, 594)).convert("RGB"), dtype=np.int16)
    for strip in (rim[:7], rim[-7:]):
        r, g, b = np.moveaxis(strip, 2, 0)
        if np.count_nonzero(((g > 145) & (b > 145) & (g - r > 40) & (b - r > 40)).any(axis=0)) < 85:
            return None
    r, g, b = np.moveaxis(np.asarray(frame.crop(BOX).convert("RGB"), dtype=np.int16), 2, 0)
    green = (g > 140) & (g - r > 68) & (g - b > 45)
    if 100 <= green.sum() <= 2200 and max(green.sum(axis=0).max(), green.sum(axis=1).max()) >= 12:
        return green
    return None


def _components(mask, lo=10, hi=30, limit=360):
    """Group touching pixels so disconnected dots cannot impersonate a route."""
    # Bound work on bright popups and map-sized areas of solid color.
    if not lo <= mask.sum() <= limit:
        return
    pending = set(zip(*np.nonzero(mask)))
    while pending:
        cells = [pending.pop()]
        for y, x in cells:
            for j in range(y - 1, y + 2):
                for i in range(x - 1, x + 2):
                    if (j, i) in pending:
                        pending.remove((j, i))
                        cells.append((j, i))
        if lo <= len(cells) <= hi:
            yield np.asarray(cells, dtype=float).T


def _arrow(frame, box=BOX):
    """Fit a chevron in 32 directions, rejecting the solid heart and other dots."""
    intensity = np.min(np.asarray(frame.crop(box).convert("RGB")), axis=2)
    white = intensity >= 172
    hits = []
    angles = np.arange(32) * np.pi / 16
    co, si = np.cos(angles)[:, None], np.sin(angles)[:, None]
    for y, x in _components(white):
        if max(np.ptp(y), np.ptp(x)) > 8 or intensity[y.astype(int), x.astype(int)].mean() < 200:
            continue
        dx, dy = x - x.mean(), y - y.mean()
        across, forward = abs(co * dx + si * dy), si * dx - co * dy
        # Squared distance from two short arms extending from the tip.
        along = np.clip((across + 1.8 - forward) / 2, 0, 3.2)
        error = ((along - across) ** 2 + (1.8 - along - forward) ** 2).mean(axis=1)
        idx = int(error.argmin())
        if error[idx] <= 0.62 and error[(idx + 16) % 32] - error[idx] > 0.38:
            hits.append((float(x.mean()), float(y.mean()), float(angles[idx])))
    return hits[0] if len(hits) == 1 else None


@dataclass(frozen=True)
class Approach:
    """Progress along the lane, a possible movement target and the player marker."""

    progress: float  # fraction of the traced lane measured from the base
    target: tuple[float, float] | None
    marker: tuple[float, float]
    distance: float = 0.0  # shortest gap to the route in minimap pixels


def _marker_crossings(frame, green, marker):
    """Bridge short breaks where a player icon covers a visible green line.

    The blue chevrons in a party and the white local arrow are drawn over
    the road. Only join green strokes touching opposite sides of one small
    icon group. Never let an icon create a new route endpoint.
    """
    red, middle, blue = np.moveaxis(np.asarray(frame.crop(BOX).convert("RGB"), dtype=np.int16), 2, 0)
    markers = (blue > 117) & (blue - red > 76) & (blue - middle > 27)
    # Include the independently verified white arrow, even at the rim.
    x, y = (round(v) for v in marker)
    markers[max(0, y - 3) : y + 4, max(0, x - 3) : x + 4] = True
    extra = np.zeros_like(green)
    for ys, xs in _components(_dilate(markers, 3), 22, 260, 700):
        if max(np.ptp(xs), np.ptp(ys)) > 21:
            continue
        x0, x1 = max(0, int(xs.min()) - 1), int(xs.max()) + 2
        y0, y1 = max(0, int(ys.min()) - 1), int(ys.max()) + 2
        local = green[y0:y1, x0:x1]
        # Only fill short gaps between separate strokes. Connect the
        # nearest green ends through the icon, never fill its entire box.
        parts = [c.T for c in _components(local, 2, 160, 260)]
        if not 2 <= len(parts) <= 3:
            continue
        for index, a in enumerate(parts):
            for b in parts[index + 1 :]:
                spans = ((a[:, None] - b) ** 2).sum(axis=2)
                i, j = np.unravel_index(spans.argmin(), spans.shape)
                length = int(np.max(np.abs(a[i] - b[j]))) + 1
                if length > 15:
                    continue
                yy, xx = np.rint(np.linspace(a[i], b[j], length)).astype(int).T
                if not markers[y0 + yy, x0 + xx].any():
                    continue
                extra[y0 + yy, x0 + xx] = True
    return extra & ~green


def approach(frame, early=None, *, reference=None):
    """Trace from the heart before play. Never steer on a dot or a disconnected stub."""
    green = green_route(frame)
    if green is None:
        return None
    # At spawn the player can extend beyond the lane crop, into the map rim.
    box = (651, 452, 790, 586)
    arrow = _arrow(frame, box)
    if arrow is None:
        return None
    ax, ay, heading = arrow
    # When the chevron crosses the heart, the heart itself is obscured.
    # Reuse only the route and heart while the live green line still agrees.
    if reference is not None:
        original = green_route(reference)
        if original is None or (original & green).sum() < 0.78 * max(original.sum(), green.sum()):
            return None
        green = original
    else:
        reference = frame
    white = np.min(np.asarray(reference.crop(box).convert("RGB")), axis=2) >= 172
    hearts = [
        (x.mean(), y.mean())
        for y, x in _components(white, 35, 85)
        if 6 <= np.ptp(x) <= 13 and 6 <= np.ptp(y) <= 13
    ]
    if len(hearts) != 1:
        return None
    hx, hy = hearts[0]
    if early is not None and early.shape == green.shape and (early & green).sum() >= 0.85 * green.sum():
        green = green | early  # fill the short gap under the moving arrow
    y, x = np.nonzero(green)
    x, y = x + BOX[0] - box[0], y + BOX[1] - box[1]
    d2 = (x - hx) ** 2 + (y - hy) ** 2
    if d2.min() > 13**2:
        return None
    start = int(x[d2.argmin()]), int(y[d2.argmin()])
    road = set(zip(x.tolist(), y.tolist()))
    remaining = road.copy()
    # Use unaltered pixels first. Most solo maps need no repair at all.
    for attempt in range(2):
        remaining.remove(start)
        queue = [start]
        parent = {start: None}
        for u, v in queue:
            for i in range(u - 1, u + 2):
                for j in range(v - 1, v + 2):
                    if (i, j) in remaining:
                        remaining.remove((i, j))
                        parent[i, j] = (u, v)
                        queue.append((i, j))
        if len(road & parent.keys()) >= 0.72 * len(road):
            break
        if attempt:
            return None
        dx, dy = BOX[0] - box[0], BOX[1] - box[1]
        # When following an earlier route, cover the old arrow in the
        # reference. The live arrow still supplies the current position.
        original_marker = (ax, ay) if reference is frame else _arrow(reference, box)
        if not original_marker:
            return None
        gap = _marker_crossings(reference, green, (original_marker[0] - dx, original_marker[1] - dy))
        if not gap.any():
            return None
        v, u = np.nonzero(gap)
        remaining = road.copy()
        remaining.update(zip((u + dx).tolist(), (v + dy).tolist()))
    path = []
    point = next(p for p in reversed(queue) if p in road)
    while point is not None:
        path.append(point)
        point = parent[point]
    if len(path) < 60:
        return None
    delta = np.asarray(path[::-1]) - [ax, ay]
    distances = np.linalg.norm(delta, axis=1)
    idx = int(distances.argmin())
    progress = idx / (len(path) - 1)
    gap = float(distances[idx])
    if gap > 25 or (0.30 <= progress <= 0.70 and gap <= 8):
        return Approach(progress, None, (ax, ay), gap)
    # Follow a bend instead of aiming through scenery at the far side of a loop.
    mid = len(path) // 2
    # Far from the track, aim for a nearby section first. Once close,
    # follow the traced path inward without crossing the inside of a loop.
    stride = 8 if gap > 8 and 0.24 <= progress <= 0.76 else 22
    goal = min(idx + stride, mid) if idx < mid else max(idx - stride, mid)
    dx, dy = delta[goal]
    co, si = np.cos(heading), np.sin(heading)
    sx, sy = dx * co + dy * si, dy * co - dx * si
    if distances[goal] < 8:
        return None
    scale = min(198 / distances[goal], 140 / max(1, abs(sy)))
    return Approach(
        progress,
        (round(float(0.5 + sx * scale / 800), 4), round(float(0.5 + sy * scale / 600), 4)),
        (ax, ay),
        gap,
    )


def _dilate(mask, width):
    """Expand each marked point into nearby pixels to tolerate small gaps."""
    return np.asarray(Image.fromarray(mask.astype(np.uint8)).filter(ImageFilter.MaxFilter(width))) > 0


def _bridge(frame, green):
    """Recover short gaps hidden under red enemy markers, only near visible green."""
    r, g, b = np.moveaxis(np.asarray(frame.crop(BOX).convert("RGB"), dtype=np.int16), 2, 0)
    red = (r > 136) & (r - g > 45) & (r - b > 35)
    icons = np.zeros_like(green)
    for y, x in _components(red, 6, 240, 1400):
        width, height = int(np.ptp(x)), int(np.ptp(y))
        if not 3 <= max(width, height) <= 30 or min(width, height) > 10:
            continue
        a, c = round((x.max() + x.min()) / 2), round((y.max() + y.min()) / 2)
        rx, ry = max(1, width // 2 - 2), max(1, height // 2 - 2)
        icons[max(0, c - ry) : c + ry + 1, max(0, a - rx) : a + rx + 1] = True
    if not icons.any():
        return green

    # Bridge along an axis between visible strokes and icons. Neither
    # isolated red dots nor arbitrary gaps in green become a new lane.
    def before(mask):
        """Count pixels since the nearest earlier marked point along each row."""
        u = np.arange(mask.shape[1])
        return u - np.maximum.accumulate(np.where(mask, u, -99), axis=1)

    def after(mask):
        """Reverse the rows to make the same distance calculation from the other direction."""
        return before(mask[:, ::-1])[:, ::-1]

    joined = green.copy()
    nearby = _dilate(icons, 5)
    for road, dots, out in ((green, nearby, joined), (green.T, nearby.T, joined.T)):
        padded = np.pad(road, ((0, 0), (4, 4)))
        support = sum(padded[:, k : k + road.shape[1]].astype(int) for k in range(9)) >= 5
        strokes = road & support
        out |= (before(strokes) + after(dots) <= 13) | (before(dots) + after(strokes) <= 13)
    return joined


def _strips(mask):
    """Center samples along narrow runs, without counting a wide green patch as a road."""
    y, x = np.nonzero(mask)
    pad = np.pad(mask, 5)
    cx, cy = x + 5, y + 5
    cross = np.arange(-4, 5)[:, None]
    column = pad[cy + cross, cx]
    across = pad[cy, cx + cross]
    # Center of a 2- or 3-pixel stroke. Allow a hole or a partially hidden end.
    mean = (column * cross).sum(axis=0) / column.sum(axis=0)
    keep = (across.sum(axis=0) >= 5) & (column.sum(axis=0) <= 5) & (mean >= -0.5) & (mean < 0.5)
    return x[keep], (y + mean)[keep]


@dataclass
class Route:
    """Player position, heading and relative lane offsets measured in the corner map."""

    x: float
    y: float
    heading: float  # clockwise radians, zero points towards the top of the map
    points: np.ndarray  # (3, N) offsets from arrow and vertical/horizontal flag
    used_early: bool


def read_route(frame, early=None):
    """Locate the arrow and describe the green route relative to its position."""
    green = green_route(frame)
    if green is None:
        return None
    arrow = _arrow(frame)
    if arrow is None:
        return None
    x, y, heading = arrow
    # Enemies cover the path. Only borrow green pixels from an earlier view
    # when this frame independently confirms the same map in the same place.
    reuse = False
    if early is not None and early.shape == green.shape:
        agreement = (_dilate(early, 3) & green).sum()
        if agreement >= max(100, green.sum() * 0.82, early.sum() * 0.38):
            green = early | green
            reuse = True
    if not reuse:
        green = _bridge(frame, green)
    hx, hy = _strips(green)
    vy, vx = _strips(green.T)
    dx = np.r_[hx, vx] - x
    dy = np.r_[hy, vy] - y
    vertical = np.r_[np.zeros(len(hx)), np.ones(len(vx))]
    local = np.square(dx) + np.square(dy) < 58**2
    if len(dx) < 34 or not 12 <= local.sum() <= 400:
        return None
    return Route(x + BOX[0], y + BOX[1], heading, np.array([dx, dy, vertical])[:, local], reuse)


def _ridges(small):
    """Perpendicular contrast on both sides of a strip, in four orientations."""
    a = np.asarray(small, dtype=np.int16)
    result = []
    for dx, dy in [(0, 4), (-3, 3), (-4, 0), (-3, -3)]:
        left = np.roll(a, (dy, dx), axis=(0, 1))
        right = np.roll(a, (-dy, -dx), axis=(0, 1))
        # Both flanks should differ in the same channel and direction.
        d1, d2 = a - left, a - right
        strength = np.maximum(np.minimum(d1, d2), np.minimum(-d1, -d2)).max(axis=2)
        scores = np.clip((strength - 12) / 38, 0, 1)
        result.append(scores)
    return np.asarray(result, dtype=np.float32)


def _align(route, small, bounds):
    """Fit scale and small yaw/anchor errors around the live player marker."""
    l, t, r, b = bounds
    w, h = small.size
    dx, dy, vertical = route.points
    # Try nearby compass bearings for pixel quantization of the tiny arrow.
    # Scale is measured in coarse world cells per minimap pixel.
    yaw, scale, shift_x, shift_y = [
        a.ravel()[:, None]
        for a in np.meshgrid(
            np.arange(-2, 3) * np.pi / 32,
            np.arange(0.6, 2.01, 0.1),
            np.arange(-4, 5, 2),
            np.arange(-4, 7, 2),
            indexing="ij",
        )
    ]
    angle = route.heading + yaw
    co, si = np.cos(angle) * scale, np.sin(angle) * scale
    x = np.rint((w - 1) / 2 + shift_x + dx * co + dy * si).astype(np.int16)
    y = np.rint((h - 1) / 2 + shift_y - dx * si + dy * co).astype(np.int16)
    inside = (x >= l) & (x < r) & (y >= t) & (y < b)
    orientation = (np.rint(-angle * 4 / np.pi) + vertical * 2).astype(np.int16) % 4
    ridges = _ridges(small)
    scores = ridges[orientation, y.clip(0, h - 1), x.clip(0, w - 1)] * inside
    total = inside.sum(axis=1)
    hits = scores.sum(axis=1)
    # A tiny portion of the line over a single object isn't enough. Prefer
    # a longer supported stretch and a match close to the player's position.
    quality = hits / np.maximum(16, total) + np.minimum(hits, 35) * 0.009
    quality -= (0.007 * (abs(shift_x) + abs(shift_y)) + 0.24 * abs(yaw)).ravel()
    idx = int(quality.argmax())
    # Highly textured scenes can match an arbitrary route. Require the
    # projected strip to be markedly clearer than its surroundings.
    background = (ridges[:, t:b, l:r] >= 0.52).mean()
    if (scores[idx] >= 0.52).sum() < (background + 0.28) * total[idx]:
        return 0, x[idx], y[idx], scores[idx], inside[idx]
    return quality[idx], x[idx], y[idx], scores[idx], inside[idx]


def route_lane(route, small, bounds):
    """Require agreement with the real road before returning world grid cells."""
    if route is None:
        return set()
    quality, x, y, scores, inside = _align(route, small, bounds)
    supported = (scores >= 0.52) & inside
    points = np.column_stack((x, y))
    hits = np.unique(points[supported], axis=0)
    if (
        quality < 0.73
        or supported.sum() < inside.sum() * 0.6
        or len(hits) < 12
        or max(np.ptp(hits, axis=0)) < 12
    ):
        return set()
    # Omit distant unsupported branches. Join small gaps at bends and between
    # consecutive projected samples. This mask is only used on the main scene.
    mask = np.zeros((small.height, small.width), dtype=bool)
    mask[y[supported], x[supported]] = True
    vicinity = _dilate(mask, 13)
    mask[y[inside], x[inside]] = True
    # Add a margin for road width and sub-cell error in the estimated pose.
    lane = _dilate(mask & vicinity, 5)
    l, t, r, b = bounds
    ys, xs = np.nonzero(lane[t:b, l:r])
    return set(zip((xs + l).tolist(), (ys + t).tolist()))
