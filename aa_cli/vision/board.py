"""Estimate where enemies walk and rank nearby locations for towers.

The enemy lane is a set of (column, row) cells in a small version of the
image. Ground and hill candidates use fractions of the full frame instead.
detect_board() collects the evidence, rank_sites() proposes positions, and
LaneCoverage tracks which parts of the road those positions could reach.
Actual placement still needs confirmation from the game.
"""

from collections import deque
from itertools import pairwise
from math import dist
from statistics import median

import numpy as np
from PIL import Image, ImageChops, ImageFilter

from aa_cli.config.fixed import SIZE, normalized, reference_pixel
from aa_cli.vision.reading import is_reference_frame, same_reference_size

from .minimap import read_route, route_lane


def enemy_lane(frame, size, bounds):
    """Use aligned enemy health bars if terrain colours leave multiple answers."""
    if frame.size != SIZE:
        return set()

    r, g, b = np.moveaxis(np.asarray(frame.convert("RGB")), 2, 0)
    red = (r > 146) & (g < 88) & (b < 96)
    # The white HP fraction interrupts each bar. Join both sides only on
    # the same scanline, then require several matching consecutive lines.
    bands = []
    for y in range(95, 463):
        xs = np.flatnonzero(red[y, 125:675]) + 125
        if len(xs) < 27:
            continue
        for group in np.split(xs, np.flatnonzero(np.diff(xs) > 34) + 1):
            if len(group) < 27:
                continue
            width = group[-1] - group[0] + 1
            if not 50 <= width <= 115 or len(group) < width * 0.48:
                continue
            x = int(group[0] + group[-1]) // 2
            band = next((p for p in reversed(bands) if p[2] == y - 1 and abs(x - p[0]) <= 3), None)
            if band:
                band[2] = y
            else:
                bands.append([x, y, y])
    bars = [(x, (top + base) // 2) for x, top, base in bands if 2 <= base - top <= 7]
    chains = []
    for x, y in bars:
        chain = [(x, y)]
        for a, c in bars:
            if abs(a - x) <= 10 and 10 <= c - chain[-1][1] <= 64:
                chain.append((a, c))
        if len(chain) >= 4 and chain[-1][1] - y >= 92:
            chains.append(chain)
    if not chains:
        return set()
    primary = max(chains, key=len)
    if any(abs(other[0][0] - primary[0][0]) > 22 for other in chains):
        return set()

    cols, rows = size
    left, top, right, bottom = bounds

    def cell(x, y):
        """Convert a point from reference pixels to an integer analysis cell."""
        return int(x * cols / 800), int(y * rows / 600)

    # The feet are slightly below the HP label. Only extend to a second
    # cluster if a contrasting strip supports BOTH legs of the connecting bend.
    spine = [cell(x, y + 10) for x, y in primary]
    sx, sy = spine[0]
    small = np.asarray(frame.convert("RGB").resize(size, Image.Resampling.BOX), dtype=float)

    def ridge(points, dx, dy):
        """Check for a contrasting strip between enemy labels before connecting a bend."""
        hits = 0
        for a, c in points:
            center = small[c, a]
            if all(np.max(center - small[c + k * dy, a + k * dx]) >= 35 for k in (-1, 1)):
                hits += 1
        return len(points) >= 6 and hits >= 0.45 * len(points)

    for x, y in reversed(bars):
        if not (55 < primary[0][1] - y < 165 and 65 < abs(x - primary[0][0]) < 185):
            continue
        if not any(abs(a - x) < 10 and 10 <= y - c <= 40 for a, c in bars):
            continue
        ax, ay = cell(x, y + 11)
        if not ridge([(ax, j) for j in range(ay + 1, sy - 2)], 4, 0):
            continue
        # A turn is often partially obscured by the player. Allow a small
        # vertical offset relative to the first visible enemy.
        for turn in range(sy - 2, sy + 2):
            if ridge([(i, turn) for i in range(min(ax, sx) + 2, max(ax, sx) - 2)], 0, 4):
                spine[:1] = [(ax, ay), (ax, turn), (sx, turn)]
                break
        if spine[0] != (sx, sy):
            break

    lane = set()
    for (x, y), (a, c) in pairwise(spine):
        steps = max(abs(a - x), abs(c - y), 1)
        for n in range(steps + 1):
            i = round(x + (a - x) * n / steps)
            j = round(y + (c - y) * n / steps)
            lane.update(
                (u, v)
                for u in range(i - 1, i + 2)
                for v in range(j - 1, j + 2)
                if left <= u < right and top <= v < bottom
            )
    return lane


def arrow_lane(samples, frame, size, bounds):
    """Trace the enemy arrows while the Start ballot is visible."""
    if len(samples) < 4 or frame.size != SIZE:
        return set()
    import cv2

    from .pose import aligned, terrain_pose

    if not aligned(terrain_pose(samples[0], frame)):
        return set()
    tracks = []
    for sample in samples:
        # SDR arrows are pale cyan rather than clipped white. Keep the
        # component geometry and multi-frame motion checks below.
        rgb = np.asarray(sample.convert("RGB"))
        light = rgb.min(2)
        # Extract bright cores separately. Merging them with the halo
        # turned a 480-pixel arrow into a 950-pixel blob on Sand Village.
        marks = []
        for mask in (light > 224, (light > 160) & (rgb[:, :, 1] >= 185) & (rgb[:, :, 2] >= 185)):
            stats = cv2.connectedComponentsWithStats(mask.astype(np.uint8))[2]
            for x, y, w, h, n in stats[1:]:
                if (
                    80 < x < 775
                    and 60 < y < 482
                    and not (280 < x < 510 and y < 180)
                    and 160 <= n <= 680
                    and 15 <= min(w, h)
                    and 22 <= max(w, h) <= 46
                    and 0.28 < n / (w * h) < 0.74
                ):
                    center = int(x + w // 2), int(y + h // 2)
                    if all(dist(center, other) > 8 for other in marks):
                        marks.append(center)
        tracks.append(marks)
    # Only join moving, arrow-sized marks. Static badges and isolated
    # flashes do not provide a path. Bridge a single occluded sample.
    points = set()
    for i, group in enumerate(tracks):
        for p in group:
            for gap in (1, 2):
                if i + gap >= len(tracks):
                    break
                near = sorted((dist(p, q), q) for q in tracks[i + gap])
                if near and near[0][0] < 9:
                    break
                if near and 12 * gap <= near[0][0] <= 65 * gap:
                    points.update((p, near[0][1]))
                    break
    if len(points) < 5:
        return set()
    mask = np.zeros(size[::-1], np.uint8)

    def grid(p):
        """Project an opening arrow point into the lane grid."""
        return (int(p[0] * size[0] / 800), int(p[1] * size[1] / 600))

    for p in points:
        for q in points:
            if p < q and dist(p, q) <= 102:
                cv2.line(mask, grid(p), grid(q), 1, 3)
    l, t, r, b = bounds
    # Measure the complete track before clipping. A bend can enter
    # from beyond the safe click bounds (Snowy Town).
    _, labels, stats, _ = cv2.connectedComponentsWithStats(mask)
    lane = set()
    for i, (x, y, w, h, n) in enumerate(stats[1:], 1):
        if max(w, h) >= 17 and sum(labels[grid(p)[1], grid(p)[0]] == i for p in points) >= 4:
            ys, xs = np.nonzero(labels == i)
            visible = {(int(i), int(j)) for i, j in zip(xs, ys) if l <= i < r and t <= j < b}
            if visible and max(np.ptp(axis) for axis in zip(*visible)) >= 10:
                lane.update(visible)
    return lane


def detect_board(frames, *, early_route=None, report=None, arrows=()):
    """Combine map evidence and return ground sites, hill sites, lane cells and grid size."""
    cols = 104
    rows = max(24, round(cols * frames[-1].height / frames[-1].width))
    size = cols, rows
    small = frames[-1].convert("RGB").resize(size, Image.Resampling.BOX).filter(ImageFilter.MedianFilter(3))
    bounds = (
        round(0.15 * cols),
        round(0.19 * rows),
        round(0.85 * cols),
        round(0.74 * rows),
    )
    # Opening arrows trace real movement while the minimap shows a tiny overhead sketch.
    # The sketch must line up with the visible terrain before it can inform a placement.
    route = read_route(frames[-1], early_route)
    traced = arrow_lane(arrows, frames[-1], size, bounds)
    lane = route_lane(route, small, bounds)
    if traced:
        if report is not None:
            report.update(source="Opening arrows")
        # Merge the two estimates only with substantial overlap. Otherwise the more direct
        # arrow trace wins.
        if lane and len(traced & lane) >= 0.65 * len(traced):
            traced |= lane
            if report is not None:
                report.update(source="Opening arrows + minimap")
        return rank_sites(small, traced, bounds)
    if lane:
        if report is not None:
            report.update(
                source="Minimap + terrain",
                marker=[round(route.x), round(route.y)],
                heading=round(float(np.degrees(route.heading))) % 360,
                early=route.used_early,
            )
    else:
        lane = terrain_lane(frames, small, bounds, report)
    return rank_sites(small, lane, bounds)


def dim_road(small, bounds):
    """Storm Hideout's brown road is only slightly brighter than the blue ground."""
    l, t, r, b = bounds
    rgb = np.asarray(small, dtype=np.int16)[t:b, l:r]
    if np.median(rgb) > 40:
        return set()
    red, green, blue = rgb.transpose(2, 0, 1)
    mask = (red > green + 8) & (red > blue + 1) & (red < 82) & (green < 50)
    lane = set()
    visited = set()
    axes = set()
    for y, x in zip(*np.nonzero(mask)):
        point = (int(x) + l, int(y) + t)
        if point in visited:
            continue
        region = {point}
        queue = [point]
        for a, c in queue:
            for i, j in ((a - 1, c), (a + 1, c), (a, c - 1), (a, c + 1)):
                if l <= i < r and t <= j < b and mask[j - t, i - l] and (i, j) not in region:
                    region.add((i, j))
                    queue.append((i, j))
        visited.update(region)
        width, height = (max(v) - min(v) + 1 for v in zip(*region))
        if max(width, height) >= 12 and 2 <= min(width, height) <= 5 and len(region) >= 22:
            lane.update(region)
            axes.add(width > height)
    return lane if len(axes) == 2 else set()


def terrain_lane(frames, small, bounds, report):
    """Find connected patches of similar ground color and rank likely road shapes."""
    cols, rows = size = small.size
    if report is not None:
        report.update(source="Terrain")
    delta = ImageChops.difference(frames[0].resize(size), frames[-1].resize(size)).convert("L")
    pixels = small.load()
    l, t, r, b = bounds
    # A wide absolute tolerance merges dim roads with adjacent grass
    # and rooftops. Scale it down on low-luminance views.
    interior = np.asarray(small.convert("L"))[t:b, l:r]
    # The median is a typical brightness in the play area. On a dark map even a small color
    # difference can distinguish two surfaces.
    tolerance = 20 if np.median(interior) < 65 else 32
    seen = set()
    options = []
    for y in range(t + 1, b, 3):
        for x in range(l + 1, r, 3):
            if (x, y) in seen:
                continue
            seed = pixels[x, y]
            component = {(x, y)}
            queue = deque(component)
            perimeter = motion = 0
            while queue:
                a, c = queue.popleft()
                motion += delta.getpixel((a, c)) > 18
                for i, j in ((a + 1, c), (a - 1, c), (a, c + 1), (a, c - 1)):
                    if (i, j) in component:
                        continue
                    if (
                        l <= i < r
                        and t <= j < b
                        and max(abs(p - q) for p, q in zip(seed, pixels[i, j])) <= tolerance
                    ):
                        component.add((i, j))
                        queue.append((i, j))
                    else:
                        perimeter += 1
            seen.update(component)
            area = len(component)
            if not 25 <= area <= (r - l) * (b - t) * 0.34:
                continue
            xs, ys = zip(*component)
            span = max(max(xs) - min(xs), max(ys) - min(ys))
            width = 2 * area / max(perimeter, 1)
            stretch = span / max(1, width)
            if span < cols * 0.18 or not 1.1 <= width <= 9 or stretch < 4.5:
                continue
            central = [
                p
                for p in component
                if 0.21 * cols < p[0] < 0.79 * cols and 0.24 * rows < p[1] < 0.68 * rows
            ]
            if not central:
                continue
            mid = median(xs), median(ys)
            center = min(central, key=lambda p: dist(p, mid))
            score = stretch * min(span, 55) * (1 + min(0.65, motion / area * 4))
            options.append((score, center, component))
    options.sort(key=lambda item: item[0], reverse=True)
    lane = options[0][2] if options else set()
    ambiguous = any(
        rival >= 0.86 * options[0][0] and len(other & lane) < 0.3 * min(len(other), len(lane))
        for rival, _, other in options[1:]
    )
    if ambiguous or not lane:
        lane = enemy_lane(frames[-1], size, bounds)
        if report is not None:
            report.update(source="Enemy health bars" if lane else "Unconfirmed")
        if not lane:
            lane = dim_road(small, bounds)
            if lane and report is not None:
                report.update(source="Dim road edges")
        if not lane:
            if ambiguous:
                raise ValueError("Two possible lanes appear equally likely")
            raise ValueError("No distinct enemy lane found in this view")
    return lane


def rank_sites(small, lane, bounds):
    """Accumulate lane distances once for both ground and hill candidates."""
    cols, rows = size = small.size
    l, t, r, b = bounds
    # Pad by the maximum search radius to handle short and wide windows.
    radius = 12
    u = np.arange(-radius, radius + 1, dtype=np.int32) ** 2
    d2 = u[:, None] + u
    weights = np.maximum(0, 81 - d2)
    nearest = np.full((rows + 2 * radius, cols + 2 * radius), 999, dtype=np.int32)
    reach = np.zeros_like(nearest)
    mask = np.zeros((rows, cols), dtype=bool)
    for a, c in lane:
        local = np.s_[c : c + len(u), a : a + len(u)]
        np.minimum(nearest[local], d2, out=nearest[local])
        reach[local] += weights
        mask[c, a] = True
    nearest = nearest[radius:-radius, radius:-radius]
    reach = reach[radius:-radius, radius:-radius]
    ground_scores = [
        (int(reach[j, i]), i, j)
        for j in range(t + 2, b - 1, 2)
        for i in range(l + 2, r - 1, 2)
        if 4 <= nearest[j, i] <= 36
    ]
    cells = []
    for _, i, j in sorted(ground_scores, reverse=True):
        if all(dist((i, j), cell) >= 4 for cell in cells):
            cells.append((i, j))
    if not cells:
        raise ValueError("No buildable edge found along the visible lane")
    sites = [((i + 0.5) / cols, (j + 0.5) / rows) for i, j in cells]

    # A relatively flat top with a vertical change immediately below is a hill
    # hypothesis. The game's placement receipt decides whether it was legal.
    # 3x3 means and deviations for all surfaces, including ledges.
    def average(a):
        """Smooth a local neighborhood so single bright pixels cannot dominate the score."""
        return sum(a[dy : dy + rows, dx : dx + cols] for dy in range(3) for dx in range(3)) / 9

    pixels = np.pad(np.asarray(small, dtype=float), ((1, 1), (1, 1), (0, 0)))
    means = average(pixels)
    std = np.sqrt(np.maximum(0, average(pixels * pixels) - means * means))
    diff = means - np.roll(means, -3, axis=0)
    edge, drop = abs(diff).mean(axis=2), diff.mean(axis=2)
    faces = np.logical_or.reduce(
        [np.roll(mask, (-y, x), axis=(0, 1)) for x in (-1, 0, 1) for y in range(1, 5)]
    )
    strengths = 0.4 * edge + 0.9 * np.maximum(-20, drop) - std.sum(axis=2) / 6 - 40 * faces

    def ledge(site):
        """Look up the local platform edge strength of a proposed site."""
        return float(strengths[int(site[1] * rows), int(site[0] * cols)])

    # Also scan terraces along the rest of the visible lane. A hill-only card
    # may have no legal spot inside the small bend used for ground defenders.
    extra = []
    for j in range(t + 2, b - 3, 3):
        for i in range(l + 3, r - 3, 3):
            if (i, j) in lane:
                continue
            near = int(nearest[j, i])
            if 5 <= near <= 140:
                point = ((i + 0.5) / cols, (j + 0.5) / rows)
                strength = ledge(point)
                if strength >= 15:
                    extra.append((strength / (1 + near / 140), point))
    hills = sorted(sites, key=ledge, reverse=True)
    for _, point in sorted(extra, reverse=True)[:60]:
        if all(dist(point, p) > 0.027 for p in hills):
            hills.append(point)
    hills.sort(key=ledge, reverse=True)
    ground = sorted(sites, key=lambda p: ledge(p) > 23)
    return ground, hills, lane, size


def open_ground(frame, tried, anchors, *, allowed=None):
    """Find extra sites after repeated misses on a crowded or misread lane."""
    if not is_reference_frame(frame):
        return []
    # Roof tiles, props and units are busier than bare ground. This ranks
    # probes only. The live preview and selected counter still decide.
    gray = np.asarray(frame.convert("L"), dtype=np.float32)
    avoid = [(800 * x, 600 * y) for x, y in tried]
    group = [(800 * x, 600 * y) for x, y in anchors] or [(400, 300)]
    scores = []
    # A partially filled support group may have only a thin lens of
    # reachable ground. Sample that area more closely. Apply the caller's
    # range rule before the global shortlist can fill with unrelated points.
    step = 8 if allowed else 16
    for y in range(124, 465, step):
        for x in range(140 + (y // step % 2) * (step // 2), 663, step):
            if (x > 620 and y >= 414) or (x > 542 and y < 180) or (x < 265 and y < 160):
                continue
            if allowed and not allowed(normalized((x, y))):
                continue
            if dist((x, y), (400, 300)) < 32 or any(dist((x, y), q) < step for q in avoid):
                continue
            gap = min(dist((x, y), q) for q in group)
            if gap < (24 if allowed else 31):
                continue
            patch = gray[y - 12 : y + 12, x - 12 : x + 12]
            score = float(patch.std()) + 0.10 * gap
            scores.append((score, x, y))
    result = []
    for _, x, y in sorted(scores):
        if all(dist((x, y), p) >= (14 if allowed else 30) for p in result):
            result.append((x, y))
            if len(result) == 36:
                break
    return [normalized((x, y)) for x, y in result]


class LaneCoverage:
    """Prefer strong bend coverage and give uncovered lane segments extra weight."""

    def __init__(self, lane, size, sites):
        """Build the cell sets reachable from each candidate before any unit is placed."""
        self.lane, self.size = lane, size
        self.covered = set()
        self.reach = {}
        self.extend(sites)

    def extend(self, sites):
        """Add coverage for later sites discovered while a unit is selected."""
        cols, rows = self.size
        for point in sites:
            x, y = point[0] * cols, point[1] * rows
            self.reach[point] = {
                cell for cell in self.lane if (cell[0] + 0.5 - x) ** 2 + (cell[1] + 0.5 - y) ** 2 <= 9**2
            }

    def confirm(self, site):
        """Mark the estimated lane cells covered by a confirmed tower."""
        # A preview can add a spot next to an occupied circle between
        # terrain scans. Count its coverage just like any original site.
        if site not in self.reach:
            self.extend([site])
        self.covered.update(self.reach[site])

    def near_lane(self, candidates):
        """Keep sites near reliable lane cells, broadening the search when none are left."""
        candidates = list(candidates)
        self.extend(p for p in candidates if p not in self.reach)
        # Isolated terrain pixels do not establish a route for clustering.
        if len(self.lane) < 8:
            return candidates
        # Roughly 54 px on the normalized client. Expand only if no
        # remaining legal candidate is beside the route.
        cols, rows = self.size
        near = [
            p
            for p in candidates
            if any(
                (i + 0.5 - p[0] * cols) ** 2 + (j + 0.5 - p[1] * rows) ** 2 <= 7**2
                for i, j in self.reach[p]
            )
        ]
        return near or [p for p in candidates if self.reach[p]] or candidates

    def best(self, candidates, *, hints=()):
        """Favor useful total coverage plus extra weight for previously uncovered lane cells."""
        # Keep terrain rank as a prior: weak ledge candidates should only be
        # explored after the more convincing platform tops have been tried.
        shortlist = self.near_lane(candidates)[:8]

        def score(p):
            """Reward both total reach and new lane cells."""
            return len(self.reach[p]) + 1.5 * len(self.reach[p] - self.covered)

        if not hints:
            return max(shortlist, key=score)
        scores = {p: score(p) for p in shortlist}
        cutoff = max(scores.values()) * 0.95

        def preference(p):
            """Prefer proven spots and demote repeated refusals only among comparable choices."""
            x, y = reference_pixel(p)
            weight = max(
                (
                    count
                    for a, b, count in hints
                    if (a - x) ** 2 + (b - y) ** 2 <= (14 if count > 0 else 10) ** 2
                ),
                default=0,
            )
            return weight, scores[p]

        return max((p for p in shortlist if scores[p] >= cutoff), key=preference)


def preview_road(before, preview, *, edges=False):
    """Use newly red, narrow connected strips, excluding broad cliffs and HUD."""
    if not same_reference_size(before, preview):
        return None
    size = (104, 78)

    def small(frame):
        """Reduce two views to the same grid so road highlights can be compared cell by cell."""
        return frame.convert("RGB").resize(size, Image.Resampling.BOX)

    base = small(before)
    r, g, b = np.asarray(small(preview), dtype=int).transpose(2, 0, 1)
    red = (
        (r > (135 if edges else 175))
        & (r > g + 95)
        & (r > b + 55)
        & (r > np.asarray(base)[:, :, 0].astype(int) + 65)
    )
    # A distant bend may be clipped by the HUD. Expand detection only,
    # retaining the original safe bounds for actual placement clicks.
    red[: 9 if edges else 14] = red[59:] = False
    red[:, : 7 if edges else 16] = red[:, 97 if edges else 88 :] = False
    # Cut out patches with a solid 7-cell core. Roads span about 3-5 cells.
    mask = Image.fromarray(red.astype("uint8") * 255)
    broad = mask.filter(ImageFilter.MinFilter(7)).filter(ImageFilter.MaxFilter(9))
    red &= np.asarray(broad) == 0
    remaining = set(zip(*np.where(red.T)))
    lanes = []
    while remaining:
        todo = [remaining.pop()]
        group = set(todo)
        for x, y in todo:
            for q in ((x - 1, y), (x + 1, y), (x, y - 1), (x, y + 1)):
                if q in remaining:
                    group.add(q)
                    todo.append(q)
                    remaining.remove(q)
        xs, ys = zip(*group)
        w, h = max(xs) - min(xs) + 1, max(ys) - min(ys) + 1
        if (
            max(w, h) >= (10 if edges else 19)
            and (1.25 if edges else 2) * (w + h) <= len(group) <= 5 * (w + h)
            and (min(w, h) <= 5 or len(group) < 0.55 * w * h)
        ):
            lanes.append(group)
    if not lanes:
        return None
    lane = (
        min(lanes, key=lambda group: min(dist(p, (52, 39)) for p in group))
        if edges
        else max(lanes, key=len)
    )
    return rank_sites(base, lane, (16, 15, 88, 58))


def supported_lane(lane):
    """Discard isolated arrow specks only when a coherent lane is visible."""
    cells = set(lane)
    if len(cells) < 6:
        return cells
    linked = {
        p
        for p in cells
        if any((p[0] + dx, p[1] + dy) in cells for dx in (-1, 0, 1) for dy in (-1, 0, 1) if dx or dy)
    }
    return linked if len(linked) >= max(5, len(cells) * 0.65) else cells


def interior_target(pixels):
    """At the end of a lane, follow its supported section away from spawn."""
    near = [(x - 400, y - 300) for x, y in pixels if 45 <= dist((x, y), (400, 300)) <= 205]
    if len(near) < 8:
        return None
    # A through-road has substantial support behind the avatar too.
    ux = sum(x / dist((x, y), (0, 0)) for x, y in near)
    uy = sum(y / dist((x, y), (0, 0)) for x, y in near)
    length = dist((ux, uy), (0, 0))
    if length < 0.72 * len(near):
        return None
    ux, uy = ux / length, uy / length
    forward = [(x, y) for x, y in near if x * ux + y * uy > 0]
    if not all(any(lo <= dist(p, (0, 0)) < lo + 36 for p in forward) for lo in (45, 81, 117)):
        return None
    x, y = min(forward, key=lambda p: dist(p, (137 * ux, 137 * uy)))
    if dist((x, y), (0, 0)) < 95:
        return None
    return normalized((400 + x, 300 + y))


def walk_target(lane, size):
    """Return only the movement point for callers that do not need a distance."""
    return lane_approach(lane, size)[1]


def lane_approach(lane, size):
    """Measure once from the avatar to the best connected road, then choose a safe step."""
    w, h = size
    pixels = [((x + 0.5) * 800 / w, (y + 0.5) * 600 / h) for x, y in sorted(supported_lane(lane))]
    if not pixels:
        return None, None
    x, y = min(pixels, key=lambda p: dist(p, (400, 300)))
    distance = dist((x, y), (400, 300))
    if distance <= 115:
        return distance, (interior_target(pixels) if distance <= 65 else None)
    scale = min(190, distance - 44) / distance
    # Shorten the step along the same ray to avoid the HUD.
    if y != 300:
        scale = min(scale, (170 if y < 300 else 145) / abs(y - 300))
    px, py = 400 + (x - 400) * scale, 300 + (y - 300) * scale
    if 160 < px < 630 and 125 < py < 454:
        return distance, (float(px / 800), float(py / 600))
    return distance, None
