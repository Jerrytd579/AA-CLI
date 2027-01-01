"""Translate the small map in the bottom right into local directions.

The map is a sketch. Its pixels have a different scale from the field.
The avatar arrow supplies position and heading, and the heart marks the
defended end. The approach reader uses connected road pixels to suggest a
walk. The route reader gives board.py a shape to match against terrain.
"""

from dataclasses import dataclass, field
from math import dist

import numpy as np
from PIL import Image, ImageFilter

from aa_cli.vision.lane_trace import BASE_GAP, DEFAULT_GOAL, LaneTrace, at_goal
from aa_cli.vision.reading import is_reference_frame

# Normalized capture coordinates, excluding both outlines and the rounded corners.
BOX = (655, 455, 786, 583)
# At spawn the white arrow and heart can extend into the map rim. Use the
# wider box for icons only, keeping the blue border out of the road mask.
ICONS = (651, 452, 790, 586)
OFFSET = (BOX[0] - ICONS[0], BOX[1] - ICONS[1])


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


def _white_level(frame, box=ICONS):
    """Measure the dimmest color channel so bright colored markers stay below white."""
    return np.min(np.asarray(frame.crop(box).convert("RGB")), axis=2)


def _arrow(frame, box=BOX, *, heart=None, trace=None):
    """Fit a chevron in 32 directions, rejecting the solid heart and other dots."""
    intensity = _white_level(frame, box)
    # Bright edges can join two white icons. Only tighten the threshold on
    # a second pass with a known base from an independently matched road.
    white = intensity >= (200 if heart is not None else 172)
    hits = []
    angles = np.arange(32) * np.pi / 16
    co, si = np.cos(angles)[:, None], np.sin(angles)[:, None]
    for y, x in _components(white):
        if max(np.ptp(y), np.ptp(x)) > 8 or intensity[y.astype(int), x.astype(int)].mean() < 200:
            continue
        # Enlarged HUD markers contain about 28 white pixels instead of
        # 15–18. Fit the same chevron at that scale without loosening the
        # shape test for unrelated white marks.
        scale = min(1.3, max(1.0, (len(x) / 18) ** 0.5))
        dx, dy = (x - x.mean()) / scale, (y - y.mean()) / scale
        across, forward = abs(co * dx + si * dy), si * dx - co * dy
        # Squared distance from two short arms extending from the tip.
        along = np.clip((across + 1.8 - forward) / 2, 0, 3.2)
        error = ((along - across) ** 2 + (1.8 - along - forward) ** 2).mean(axis=1)
        idx = int(error.argmin())
        contrast = error[(idx + 16) % 32] - error[idx]
        if error[idx] <= 0.62 and contrast > 0.38:
            hits.append(((float(x.mean()), float(y.mean()), float(angles[idx])), contrast, error[idx]))
    if heart is not None:
        # The leftover crescent of the heart can itself look directional.
        # It must be at the established base, with just one much cleaner
        # arrow next to it. Another player elsewhere keeps the reading ambiguous.
        candidates = [
            p
            for p, strength, err in hits
            if strength > 0.95 and err < 0.39 and 2.5 <= dist(p[:2], heart) <= 8
        ]
        if len(candidates) != 1 or len(hits) > 2:
            return None
        point = candidates[0]
        if any(p != point and (dist(p[:2], heart) > 2.5 or err < 0.46) for p, _, err in hits):
            return None
        return point
    if len(hits) == 1:
        return hits[0][0]
    if len(hits) == 2:
        # At spawn a remaining sliver of the heart can look like a second
        # arrow. Only resolve a tight overlap with one clear directional
        # shape. Two equally plausible markers remain ambiguous.
        (best, strong, fit), (other, weak, other_fit) = sorted(hits, key=lambda h: -h[1])
        if strong >= 1.0 and weak <= 0.7:
            if dist(best[:2], other[:2]) <= 9:
                return best
            # A party member can keep the heart covered after we walk
            # away. Only discount a faint mark inside a two-lobed heart
            # at the established base. A lower fit error is a closer match.
            if trace is not None and fit < 0.39 and other_fit >= 0.46:
                center = _heart_lobes(intensity, best, trace=trace)
                if center is not None and dist(other[:2], center) <= 4:
                    return best
    return None


@dataclass(frozen=True)
class Approach:
    """Progress along the lane, a possible movement target and the player marker."""

    progress: float  # fraction of the traced lane measured from the base
    target: tuple[float, float] | None
    marker: tuple[float, float]
    distance: float = 0.0  # shortest gap to the route in minimap pixels
    stride: float = 0.0  # straight-line distance to the next waypoint, in the same units
    trace: LaneTrace | None = field(default=None, compare=False, repr=False)
    goal: float = DEFAULT_GOAL  # desired fraction of the whole route, independent of camera angle

    @property
    def centered(self):
        """Only an observed arrow close to the selected track position counts as arrival."""
        return at_goal(self.progress, self.distance, self.goal)


def _coverings(frame, marker):
    """Yield small icon regions that can hide a road, in minimap pixels.

    Player arrows can overlap in a party. The larger orange circles on
    some maps get a stricter test because their area can cover a turn.
    """
    red, middle, blue = np.moveaxis(np.asarray(frame.crop(BOX).convert("RGB"), dtype=np.int16), 2, 0)
    markers = (blue > 117) & (blue - red > 76) & (blue - middle > 27)
    # Include the independently verified white arrow, even at the rim.
    x, y = (round(v) for v in marker)
    # The arrow's dark outline also hides the road when just its edge touches it.
    markers[max(0, y - 5) : y + 6, max(0, x - 5) : x + 6] = True
    for ys, xs in _components(_dilate(markers, 3), 22, 260, 700):
        if max(np.ptp(xs), np.ptp(ys)) <= 21:
            yield ys, xs, markers, False

    orange = (red > 135) & (red - middle > 48) & (middle - blue >= 25) & (2 * red > 3 * middle)
    for ys, xs in _components(orange, 220, 490, 2800):
        width, height = np.ptp(xs), np.ptp(ys)
        if not (17 <= min(width, height) and max(width, height) <= 24 and abs(width - height) <= 4):
            continue
        # Only consider the outline of this particular circle. Adjacent
        # dots must not combine to authorize a bridge across open space.
        disk = np.zeros_like(orange)
        disk[ys.astype(int), xs.astype(int)] = True
        yield ys, xs, _dilate(disk, 7), True


def _marker_crossings(frame, green, marker):
    """Join existing green strokes separated by an icon, without inventing endpoints."""
    extra = np.zeros_like(green)
    # A tight bend can enter this small box twice. Label entire connected
    # strokes first so a marker can't create a shortcut across the bend.
    labels = np.zeros_like(green, dtype=np.int16)
    for label, (ys, xs) in enumerate(_components(green, 2, 2200, 2200), 1):
        labels[ys.astype(int), xs.astype(int)] = label
    for ys, xs, cover, circle in _coverings(frame, marker):
        margin = 3 if circle else 1
        x0, x1 = max(0, int(xs.min()) - margin), int(xs.max()) + margin + 1
        y0, y1 = max(0, int(ys.min()) - margin), int(ys.max()) + margin + 1
        local = labels[y0:y1, x0:x1]
        if circle:
            # The yellow rim and antialiasing can hide up to three pixels.
            local = local * cover[y0:y1, x0:x1]
        # Only fill short gaps between separate strokes. Connect the
        # nearest green ends through the icon, never fill its entire box.
        parts = [np.argwhere(local == label) for label in np.unique(local) if label]
        if not 2 <= len(parts) <= 3:
            continue
        if circle and (len(parts) != 2 or min(map(len, parts)) < 3):
            continue
        for index, a in enumerate(parts):
            for b in parts[index + 1 :]:
                spans = ((a[:, None] - b) ** 2).sum(axis=2)
                i, j = np.unravel_index(spans.argmin(), spans.shape)
                length = int(np.max(np.abs(a[i] - b[j]))) + 1
                if length > (25 if circle else 15):
                    continue
                yy, xx = np.rint(np.linspace(a[i], b[j], length)).astype(int).T
                covered = cover[y0 + yy, x0 + xx]
                if not (covered.all() if circle else covered.any()):
                    continue
                extra[y0 + yy, x0 + xx] = True
    return extra & ~green


def _heart_lobes(intensity, arrow, *, trace=None):
    """Locate the two white halves left above a party marker covering the heart tip.

    Coordinates are in the minimap icon crop. The lobes are level, with a
    dark notch above a narrow gray seam. Two unrelated dots lack the seam.
    The chevron itself is excluded by distance from the live arrow.
    """
    lobes = []
    for y, x in _components(intensity >= 172, 9, 22):
        if not (2 <= np.ptp(x) <= 5 and 2 <= np.ptp(y) <= 5):
            continue
        gap = dist((x.mean(), y.mean()), arrow[:2])
        if gap >= 4 and (trace is not None or gap <= 10):
            lobes.append((int(x.min()), int(x.max()), int(y.min()), len(x)))
    if len(lobes) != 2:
        return None
    (left, end, top, left_size), (start, right, other_top, right_size) = sorted(lobes)
    if top != other_top or start - end != 2 or not 7 <= right - left <= 11 or left_size + right_size < 22:
        return None
    middle = end + 1
    if intensity[top, middle] >= 120 or intensity[top + 1 : top + 3, middle].min() < 125:
        return None
    center = middle, top + 3
    if trace is not None:
        # The icon crop is slightly larger than the road crop. Compare
        # in road pixels, using the same endpoint limit as the lane trace.
        base = np.asarray(center) - OFFSET
        if trace.heart is not None:
            if dist(base, trace.heart) > 2:
                return None
        elif dist(base, trace.points[0]) > BASE_GAP:
            return None
    return center


def _opening_trace(frame, early, arrow, green, *, overlap=False, current=None):
    """Read the base and road once, before enemies and moving players cover them."""
    intensity = _white_level(frame)
    white = intensity >= 172
    hearts = [
        (x.mean(), y.mean())
        for y, x in _components(white, 35, 85)
        if 6 <= np.ptp(x) <= 13 and (6 <= np.ptp(y) <= 13 or (y.min() <= 2 and np.ptp(y) == 5))
    ]
    partial = not hearts
    if partial and current is not None:
        # Both pictures must independently put the two lobes at the same
        # point. Neither lobe alone can orient a custom route. A covered
        # base also needs the full-road check below.
        center = _heart_lobes(intensity, arrow)
        if center is not None:
            fresh, marker = current
            if center == _heart_lobes(_white_level(fresh), marker):
                hearts = [center]
    if not hearts and overlap:
        # Teleport can put the arrow over the same heart on every frame.
        # Only consider the remaining white lobe beside it, and only for
        # the halfway point, which is identical from either end of the road.
        hearts = [
            ((x.mean() + arrow[0]) / 2, (y.mean() + arrow[1]) / 2)
            for y, x in _components(white, 13, 40)
            if 3 <= min(np.ptp(x), np.ptp(y))
            and 5 <= max(np.ptp(x), np.ptp(y)) <= 10
            and 4 <= dist((x.mean(), y.mean()), arrow[:2]) <= 9
        ]
    if len(hearts) != 1:
        return None
    if early is not None and early.shape == green.shape:
        if (early & green).sum() >= 0.85 * max(early.sum(), green.sum()):
            green = green | early
    # Repair icon-sized interruptions even near the far end. Previously
    # a long first fragment could pass as a complete route on its own.
    bridges = _marker_crossings(frame, green, np.asarray(arrow[:2]) - OFFSET)
    trace = LaneTrace.from_mask(green, bridges, np.asarray(hearts[0]) - OFFSET, full_heart=not partial)
    if trace and partial:
        # A white speck halfway along a lane cannot define its start.
        # The traced line must account for almost the entire green road.
        line = np.zeros_like(green)
        x, y = np.rint(trace.points).astype(int).T
        line[y, x] = True
        if (green & _dilate(line, 7)).sum() < 0.94 * green.sum():
            return None
    return trace


def approach(frame, early=None, *, reference=None, goal=DEFAULT_GOAL):
    """Read a live player on a fixed route. Never borrow an old player position."""
    green = green_route(frame)
    if green is None:
        return None
    walking = isinstance(reference, Approach)
    arrow = _arrow(frame, ICONS, trace=reference.trace if walking else None)
    if arrow is None and reference is None:
        return None
    previous = None
    if walking:
        # A turn, a pause or a camera correction can change the next key
        # press. Keep the original destination along the same fixed track.
        goal = reference.goal
        trace = reference.trace
    elif reference is not None:
        # A saved opening frame can supply a heart hidden under the live arrow.
        original = green_route(reference)
        original_arrow = _arrow(reference, ICONS)
        if original is None or original_arrow is None:
            return None
        current = (frame, arrow) if arrow is not None and reference is not frame else None
        trace = _opening_trace(
            reference, early, original_arrow, original, overlap=goal == 0.5, current=current
        )
    else:
        trace = _opening_trace(frame, early, arrow, green)
    if trace is None or not trace.agrees(green):
        return None

    if arrow is None and trace.heart is not None:
        arrow = _arrow(frame, ICONS, heart=np.asarray(trace.heart) + OFFSET)
    if arrow is None:
        return None
    ax, ay, heading = arrow
    marker = (ax, ay)
    if walking:
        previous = reference.progress, dist(marker, reference.marker)
    player = np.asarray(marker) - OFFSET
    index, gap = trace.locate(player, previous)
    progress = index / (len(trace.points) - 1)
    if at_goal(progress, gap, goal) or gap > 25:
        return Approach(progress, None, marker, gap, trace=trace, goal=goal)

    dx, dy = trace.waypoint(index, gap, goal) - player
    stride = float(np.hypot(dx, dy))
    if stride < 1:
        return None
    # Rotate the minimap direction into camera-relative controls. The same
    # point feeds keyboard walking and Roblox's Click to Move fallback.
    co, si = np.cos(heading), np.sin(heading)
    sx, sy = dx * co + dy * si, dy * co - dx * si
    scale = min(10.0, 198 / stride, 140 / max(1, abs(sy)))
    target = round(float(0.5 + sx * scale / 800), 4), round(float(0.5 + sy * scale / 600), 4)
    return Approach(progress, target, marker, gap, stride, trace, goal)


def opening_approach(frames, early=None, *, goal=DEFAULT_GOAL, before_spawn=None):
    """Require two matching views before walking or accepting an initial position."""
    if len(frames) < 2:
        return None
    fresh = frames[-1]
    step = approach(fresh, early, goal=goal)
    if step is None:
        # The latest marker may cover the heart. Only reuse an earlier road
        # when the live minimap still agrees and shows its own white arrow.
        for frame in (before_spawn, frames[-2], frames[0], frames[len(frames) // 2]):
            if frame is None:
                continue
            step = approach(fresh, early, reference=frame, goal=goal)
            if step:
                break
    if not step or not (step.target or step.centered):
        return None
    prior = approach(frames[-2], reference=step)
    if not prior or dist(prior.marker, step.marker) > 3:
        return None
    if step.target and (not prior.target or dist(prior.target, step.target) > 0.04):
        return None
    return step


def route_issue(frame):
    """Describe missing evidence on the last opening view, only on a failed walk."""
    if green_route(frame) is None:
        return "track hidden or incomplete"
    if _arrow(frame, ICONS) is None:
        return "player arrow missing or ambiguous"
    return "heart, connected route or two matching positions unavailable"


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
