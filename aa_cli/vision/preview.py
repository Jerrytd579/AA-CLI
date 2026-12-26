"""Compare the field before and after selecting a unit card.

The game draws a translucent preview before a placement is confirmed.
New red circles can rule out occupied ground. Green highlights can suggest
a hill platform. Comparing to the original picture avoids mistaking red
roofs or grass for these overlays. A candidate remains provisional until
the placement code receives evidence from the game.
"""

import numpy as np
from PIL import Image

from aa_cli.config.fixed import normalized, reference_pixel
from aa_cli.vision.reading import is_reference_frame, same_reference_size


def red_gain(base, selected):
    """Include a translucent tint over blue ground without treating blue as red."""
    r0, g0, b0 = np.moveaxis(np.asarray(base, dtype=np.int16), 2, 0)
    r, g, b = np.moveaxis(np.asarray(selected, dtype=np.int16), 2, 0)
    # Use signed integers for subtraction. On unsigned 8-bit pixels a decrease from 10 to 5
    # would wrap around to 251 and look like a large increase.
    gain = r - r0
    # Walled City dirt has an existing red bias. Its road turns solid
    # scarlet during selection, unlike a red roof that stays unchanged.
    scarlet = (r > 222) & (g < 35) & (b < 40) & (g0 - g > 35) & (b0 - b > 25)
    already_red = (r0 - g0 > 38) & (r0 - b0 > 16) & ~scarlet
    # White text can become pink without a further increase in its red
    # channel. Require both other channels to fall together in that case.
    tint = (gain >= 30) | ((r0 >= 180) & (gain >= -8) & (g0 - g >= 48) & (b0 - b >= 48))
    return (
        ~already_red
        & tint
        & (r >= 90)
        & (r - g >= 36)
        & (r - b >= -52)
        & (gain - (g - g0) >= 40)
        & (gain - (b - b0) >= 40)
    )


def placement_rings(before, selected):
    """Find circular placement boundaries. A ring is never a placement receipt."""
    import cv2

    if not same_reference_size(before, selected):
        return []
    old = np.asarray(before.convert("RGB"), dtype=np.float32)
    rgb = np.asarray(selected.convert("RGB"), dtype=np.float32)
    # White-pink rims glow on dark ground. Search for the thin rim, not the
    # solid red tint on paths or rooftops.
    red = rgb[:, :, 0]
    signal = red - 0.48 * rgb[:, :, 1]
    response = signal - cv2.GaussianBlur(signal, (11, 11), 2.3)
    response = np.clip(response, 0, 36)
    response[(red < 144) | (red + 18 < rgb[:, :, 1])] = 0
    y, x = np.ogrid[-26:27, -26:27]
    radius = np.hypot(x, y)
    hits = []
    if not np.any(np.abs(old - rgb) > 30):
        return []
    for r in (18, 20, 22, 24):
        rim = np.exp(-0.5 * ((radius - r) / 1.15) ** 2).astype(np.float32)
        score = cv2.matchTemplate(response, rim, cv2.TM_CCORR_NORMED)
        peaks = (score >= 0.47) & (score == cv2.dilate(score, np.ones((17, 17), np.uint8)))
        for j, i in zip(*np.where(peaks)):
            cx, cy = int(i + 26), int(j + 26)
            if not (130 < cx < 630 and 135 < cy < 470):
                continue
            ring = np.abs(radius - r) <= 2
            gain = red[j : j + 53, i : i + 53] - old[j : j + 53, i : i + 53, 0]
            if (gain[ring] > 18).mean() >= 0.22:
                hits.append((float(score[j, i]), cx, cy, r))
    circles = []
    for _, cx, cy, r in sorted(hits, reverse=True):
        if all((cx - x) ** 2 + (cy - y) ** 2 >= 16**2 for x, y, _ in circles):
            circles.append((cx, cy, r))
    return circles


def neighboring_sites(before, selected, towers, slot, avoid, cursor):
    """Rank clear patches just beyond occupied circles, including other players."""
    from math import cos, dist, radians, sin

    import cv2

    if not same_reference_size(before, selected):
        return []
    own = [reference_pixel(t.point) for t in towers if t.slot == slot]
    centers = {reference_pixel(t.point): 22 for t in towers}
    for x, y, r in placement_rings(before, selected):
        if dist((x, y), reference_pixel(cursor)) < 15:
            continue
        nearest = min(centers, key=lambda c: dist(c, (x, y)), default=None)
        if nearest is not None and dist(nearest, (x, y)) < 12:
            centers[nearest] = r
        else:
            centers[x, y] = r
    if not centers:
        return []
    unavailable = [reference_pixel(p) for p in avoid]
    red = red_gain(before, selected).astype(np.uint8)
    # Keep a buffer against solid red paths and roofs. A few stray
    # particles are allowed. The final hover is still checked separately.
    density = cv2.boxFilter(red, cv2.CV_32F, (21, 21))
    scores = {}
    for center, radius in centers.items():
        for angle in range(0, 360, 30):
            gap = radius + 11
            x = round(center[0] + gap * cos(radians(angle)))
            y = round(center[1] + gap * sin(radians(angle)))
            p = x, y
            if (
                not (145 <= x <= 615 and 162 <= y <= 465)
                or (x > 570 and y > 422)
                or dist(p, (400, 300)) < 30
                or density[y, x] > 0.18
                or any(dist(p, t) < 15 for t in unavailable)
                or any(dist(p, t) < max(r + 5, 27) for t, r in centers.items())
            ):
                continue
            # Prefer the edge of a group that already accepted this unit.
            nearest = min((dist(p, t) for t in own), default=0)
            scores[p] = (
                nearest > 48,
                round(density[y, x] * 20),
                nearest,
                -sum(dist(p, t) <= 62 for t in centers),
                x,
                y,
            )
    return [normalized((x, y)) for x, y in sorted(scores, key=scores.get)]


def overlay_only(reference, before, after):
    """Camera guard for a broad tint. Require unchanged, distributed landmarks."""
    gain = red_gain(before, after)
    # Commander also paints hills green and a cyan range circle over the
    # ground. Test actual RGB agreement with the last clear view across
    # all four quadrants, excluding the brightened placement effects.
    previous = np.asarray(before, dtype=np.int16)
    current = np.asarray(after, dtype=np.int16)
    unchanged = np.max(abs(previous - current), axis=2) < 16
    unchanged &= np.max(abs(np.asarray(reference, dtype=np.int16) - current), axis=2) < 32
    green = (current[:, :, 1] > 155) & (current[:, :, 1] - previous[:, :, 1] > 55)
    if (
        gain.mean() > 0.04
        and green.mean() > 0.08
        and unchanged.mean() > 0.28
        and all(
            part.sum() >= 3
            for row in np.array_split(unchanged, 2)
            for part in np.array_split(row, 2, axis=1)
        )
    ):
        return True
    diff = np.asarray(reference.convert("L"), dtype=np.int16) - np.asarray(
        after.convert("L"), dtype=np.int16
    )
    stable = ~gain & (np.abs(diff) <= 24)
    # Small red footprints can still cover a quarter of the map. Require
    # more unchanged background than for a full-screen tint in that case.
    if gain.mean() < 0.28 and (gain.mean() < 0.12 or stable.mean() < 0.43):
        return False
    if stable.mean() < 0.21 or stable.sum() < 0.70 * (~gain).sum():
        return False
    return all(part.any() for row in np.array_split(stable, 2) for part in np.array_split(row, 2, axis=1))


def dim_edge_match(before, current):
    """Check distributed stationary texture outside the central battle and HUD."""
    import cv2

    a, b = [np.asarray(f.convert("L")) for f in (before, current)]
    if a.shape != (600, 800) or a.shape != b.shape or np.median(a[100:470]) > 55:
        return False
    hits = []
    for y in (100, 160, 220, 280, 340, 400):
        for x in range(60, 621, 70):
            if 180 < y < 400 and 190 < x < 550:
                continue
            patch = a[y : y + 48, x : x + 56]
            if patch.std() < 4:
                continue
            scores = cv2.matchTemplate(b[y - 10 : y + 58, x - 10 : x + 66], patch, cv2.TM_CCOEFF_NORMED)
            if scores[10, 10] < 0.86 or scores[10, 10] < scores.max() - 0.003:
                continue
            scores[8:13, 8:13] = -1
            if scores.max() < 0.96:
                hits.append((x, y))
    return (
        len(hits) >= 4
        and max(x for x, y in hits) - min(x for x, y in hits) >= 210
        and max(y for x, y in hits) - min(y for x, y in hits) >= 180
    )


def dark_landmarks(before, current):
    """Check fine texture on dim maps when ordinary edges are too faint."""

    def tiles(frame):
        """Divide fixed terrain into patches so one large spell cannot decide the comparison."""
        a = np.asarray(frame.convert("L"), dtype=np.int16)[110:470, 80:720]
        return a.reshape(6, 60, 8, 80).transpose(0, 2, 1, 3)

    old, new = tiles(before), tiles(current)
    if np.median(old) > 55:
        return False

    def gradient(a):
        """Measure horizontal brightness changes, which preserve edges under uniform lighting."""
        return np.diff(a, axis=-1)

    a, b = gradient(old), gradient(new)
    stable = (abs(a) >= 5) & (abs(a - b) <= 2) & (abs(old[..., 1:] - new[..., 1:]) <= 6)
    hits = (stable.sum(axis=(2, 3)) >= 48) & ((abs(old - new) < 8).mean(axis=(2, 3)) > 0.75)
    hits[1:5, 2:6] = False
    hits[:3, -1] = False
    return bool(
        hits.sum() >= 5 and hits[:2].any() and hits[-2:].any() and hits[:, :3].any() and hits[:, 5:].any()
    )


def landmarks_match(before, selected, *, require_tint=True):
    """Find stationary map edges outside the avatar and the HUD during a broad tint."""
    if not same_reference_size(before, selected):
        return False

    def tile(f):
        """Reduce the picture and retain the central terrain for comparison."""
        small = f.convert("RGB").resize((400, 300), Image.Resampling.BOX)
        return np.asarray(small, dtype=np.int16)[58:215, 25:375]

    old, new = tile(before), tile(selected)
    if require_tint and (
        red_gain(old, new).mean() < 0.035 or (new[:, :, 1] - old[:, :, 1] > 55).mean() < 0.06
    ):
        return False
    same = np.max(abs(old - new), axis=2) < 18
    if same.mean() < 0.21:
        return False
    # Both ends of an edge have to stay in the same pixels. Uniform blue
    # ground, a fixed player model or a single staircase cannot pass alone.
    edges = np.zeros_like(same)
    edges[1:] |= (np.max(abs(np.diff(old, axis=0)), axis=2) > 26) & same[1:] & same[:-1]
    edges[:, 1:] |= (np.max(abs(np.diff(old, axis=1)), axis=2) > 26) & same[:, 1:] & same[:, :-1]
    edges[62:118, 142:208] = False
    edges[:46, 285:] = False
    cells = np.array(
        [[c.sum() >= 24 for c in np.array_split(row, 4, axis=1)] for row in np.array_split(edges, 3)]
    )
    return bool(
        cells.sum() >= 5 and cells[:, 0].any() and cells[:, -1].any() and cells[0].any() and cells[-1].any()
    )


def pink_range(frame, site):
    """A pink range circle around the cursor suggests moving to a clearer site."""
    if not is_reference_frame(frame):
        return False
    small = frame.convert("RGB").resize((400, 300), Image.Resampling.BOX)
    r, g, b = np.moveaxis(np.asarray(small, dtype=np.int16), 2, 0)
    pink = (r > 180) & (b > 130) & (r - g > 43) & (b - g > 14)
    if pink.sum() < 500:
        return False
    y, x = np.ogrid[:300, :400]
    radius = np.hypot(x - site[0] * 400, y - site[1] * 300).astype(np.int32)
    total = np.bincount(radius.ravel())
    count = np.bincount(radius[pink], minlength=len(total))
    # Exclude small tower effects, straight lanes and partial arcs.
    return bool(((count[36:149] > 150) & (count[36:149] > 0.42 * total[36:149])).any())


def highlighted_sites(before, selected):
    """Suggest centers of new solid green platforms. Never certify a placement."""
    if (
        not isinstance(before, Image.Image)
        or not isinstance(selected, Image.Image)
        or not same_reference_size(before, selected)
    ):
        return []
    old = np.asarray(before.getchannel("G"), dtype=np.int16)
    red, green, blue = np.moveaxis(np.asarray(selected.convert("RGB"), dtype=np.int16), 2, 0)
    gain = (green > 184) & (green - old > 64) & (green - red > 68) & (green - blue > 50)
    # Integral image of 24px footprints in the playable area. Ignore
    # health bars, small effects, HUD, avatar and occupied unit circles.
    sums = np.pad(gain.cumsum(0).cumsum(1), ((1, 0), (1, 0)))
    area = sums[24:, 24:] + sums[:-24, :-24] - sums[24:, :-24] - sums[:-24, 24:]
    ys, xs = np.nonzero(area[104:412:4, 112:656:4] >= 400)
    found = []
    # Give separate hills a first pass before a large distant platform
    # can consume all 18 candidates. Lane scoring happens in next_site.
    ranked = sorted(zip(ys * 4 + 116, xs * 4 + 124), key=lambda p: -area[p[0] - 12, p[1] - 12])
    regions = {}
    for y, x in ranked:
        regions.setdefault((x // 96, y // 96), (y, x))
    from itertools import chain

    for y, x in chain(regions.values(), ranked):
        if (x < 260 and y < 160) or (x > 545 and y < 180) or (x > 620 and y > 405):
            continue
        if (x - 400) ** 2 + (y - 300) ** 2 < 32**2:
            continue
        if all((x - a) ** 2 + (y - b) ** 2 >= 27**2 for a, b in found):
            found.append((int(x), int(y)))
            if len(found) >= 18:
                break
    return [normalized((x, y)) for x, y in found]


def blocked_sites(before, selected, sites):
    """Filter candidate centers only. Thin bars and scattered pixels get no vote."""
    if not (
        isinstance(before, Image.Image)
        and isinstance(selected, Image.Image)
        and before.size == selected.size
    ):
        return set()

    def field(f):
        """Scale both pictures identically before measuring new placement highlights."""
        return f.convert("RGB").resize((400, 300), Image.Resampling.BOX)

    mask = red_gain(field(before), field(selected))
    blocked = set()
    for site in sites:
        x, y = round(400 * site[0]), round(300 * site[1])
        if not (32 <= x <= 367 and 54 <= y <= 240) or (x > 317 and y > 215):
            continue
        # Test a ~24 px footprint in the 800 x 600 client. A horizontal
        # health bar or vertical streak will not cover both axes.
        square = mask[y - 6 : y + 6, x - 6 : x + 6]
        if (
            square.sum() >= 76
            and (square.sum(axis=1) >= 5).sum() >= 9
            and (square.sum(axis=0) >= 5).sum() >= 9
            and square[4:8, 4:8].sum() >= 9
        ):
            blocked.add(site)
            continue
        # A health bar can hide the center of a much larger patch. Require
        # substantial new tint in all four corners and across the footprint.
        if square.sum() >= 42:
            large = mask[y - 10 : y + 10, x - 10 : x + 10]
            if large.sum() >= 212 and all(
                large[i : i + 7, j : j + 7].sum() >= 14 for i in (0, 13) for j in (0, 13)
            ):
                blocked.add(site)
    return blocked
