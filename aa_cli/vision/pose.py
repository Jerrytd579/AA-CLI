"""Compare fixed scenery to tell a camera change from a moving effect.

A pose describes how a scene rotated, scaled and shifted. It helps decide
whether old click points still line up. A separate offset gives signed
horizontal and vertical movement for translating points. None means the
comparison was inconclusive. It must never be treated as a measured zero.
"""

import math
from functools import cached_property

import numpy as np

from aa_cli.vision.reading import same_reference_size


class TerrainPair:
    """Compute each expensive measurement once for two immutable screenshots.

    The opening terrain stays fixed until a remap or verified translation.
    Its list of distinctive points can serve the next comparison. A new
    capture always needs new points, a new pose and a new signed offset.
    """

    def __init__(self, source, frame, previous=None):
        self.source, self.frame = source, frame
        # Keep only the original features. Linking entire pairs would retain
        # a full image for every recovery attempt in a long game.
        self._original = previous._original if previous is not None and previous.source is source else None

    @cached_property
    def pose(self):
        """Estimate rotation, zoom and displacement. Cache inconclusive readings too."""
        if not same_reference_size(self.source, self.frame):
            return None
        if self._original is None:
            self._original = _features(self.source)
        return _fit(self._original, _features(self.frame))

    @cached_property
    def offset(self):
        """Measure signed horizontal and vertical movement in 800 × 600 pixels on demand."""
        return field_offset(self.source, self.frame)

    def close(self):
        """Use the same limits as a single comparison while sharing the offset fallback."""
        return _close(self, self.pose)


def terrain_pose(before, after):
    """Return rotation in degrees, zoom ratio and center displacement in pixels, or None."""
    return TerrainPair(before, after).pose


def _features(frame):
    """Describe distinctive points on the fixed ground of one reference-sized frame."""
    import cv2

    # White pixels allow matching. Exclude the moving avatar, combat effects and fixed
    # controls because none reliably follows the ground.
    mask = np.zeros((600, 800), np.uint8)
    mask[123:452, 48:750] = 255
    mask[220:380, 320:480] = 0
    # Shared UI can produce a perfect zero shift on entirely different maps.
    mask[120:201, 245:555] = 0
    mask[180:357, :110] = 0
    mask[:, 625:] = 0
    # Scale-Invariant Feature Transform (SIFT) describes corners and textures using
    # brightness changes around them. Require a much better match to the
    # first candidate than the second to rule out repeated floor tiles.
    detector = cv2.SIFT_create(nfeatures=2400)
    return detector.detectAndCompute(np.asarray(frame.convert("L")), mask)


def _fit(a, b):
    """Fit corresponding points from two views, rejecting sparse or localized agreement."""
    import cv2

    if min(len(a[0]), len(b[0])) < 12:
        return None
    pairs = [m for m, n in cv2.BFMatcher().knnMatch(a[1], b[1], k=2) if m.distance < 0.72 * n.distance]
    if len(pairs) < 12:
        return None
    src = np.float32([a[0][m.queryIdx].pt for m in pairs])
    dst = np.float32([b[0][m.trainIdx].pt for m in pairs])
    # Fit one shift, rotation and scale to many pairs. The robust fit ignores outliers such
    # as enemies. Require agreement across a wide area to avoid tracking a single moving
    # object.
    matrix, good = cv2.estimateAffinePartial2D(src, dst, ransacReprojThreshold=3)
    if matrix is None or good.sum() < max(16, 0.27 * len(src)):
        return None
    points = src[good.ravel() != 0]
    if np.ptp(points[:, 0]) < 220 or np.ptp(points[:, 1]) < 100:
        return None
    # Measure displacement at the center, where the avatar stands. A rotation around the
    # center can move the corners a long way while leaving this point almost still.
    offset = matrix @ [400, 300, 1] - [400, 300]
    return (
        math.degrees(math.atan2(matrix[1, 0], matrix[0, 0])),
        math.hypot(*matrix[:, 0]),
        float(np.linalg.norm(offset)),
    )


def stable_patches(before, after):
    """Verify small drift on distributed, textured terrain outside the central fight."""
    import cv2

    if not same_reference_size(before, after):
        return False
    a, b = (np.asarray(f.convert("L")) for f in (before, after))
    hits = []
    # On flat or foggy maps the few sharp edges may all be animated.
    # Sample the quieter terrain too, keeping HUD, ballots and avatar out.
    for x in range(38, 610, 42):
        for y in range(148, 430, 40):
            if (y < 210 and 215 < x < 572) or (y < 390 and 305 < x < 480) or (x < 120 and 160 < y < 380):
                continue
            patch = a[y - 19 : y + 19, x - 19 : x + 19]
            if patch.std() < 3:
                continue
            scores = cv2.matchTemplate(b[y - 33 : y + 33, x - 33 : x + 33], patch, cv2.TM_CCOEFF_NORMED)
            _, score, _, (i, j) = cv2.minMaxLoc(scores)
            if score < 0.88 or math.hypot(i - 14, j - 14) > 7:
                continue
            scores[max(0, j - 4) : j + 5, max(0, i - 4) : i + 5] = 0
            if scores.max() < score - 0.04:
                hits.append((x, y, i, j))
    for _, _, i, j in hits:
        agree = [(x, y) for x, y, u, v in hits if math.hypot(u - i, v - j) <= 2.5]
        if (
            len(agree) >= 7
            and sum(x < 300 for x, y in agree) >= 2
            and sum(x > 480 for x, y in agree) >= 2
            and np.ptp(agree, axis=0)[1] >= 140
        ):
            return True
    return False


def field_offset(before, after):
    """Signed motion in the 800x600 field, excluding UI and the avatar."""
    if not same_reference_size(before, after):
        return None
    # Fog can render differently colored surfaces at the same brightness.
    # Preserve the faster luminance pass, then try all channels under the
    # same agreement and coverage rules. Never combine duplicate votes.
    delta = _patch_offset(before, after, "L")
    return delta if delta is not None else _patch_offset(before, after, "RGB")


def stable_offset(samples, source, frame, delta):
    """Check successive signed offsets against one reference image.

    A single 800 x 600 reference pixel can round differently across frames.
    Two exact readings are sufficient. If they disagree by a pixel, require
    a third reading that returns to the first one. A moving view, a repeated
    capture or a mix of the opening map and a backup cannot prove stability.
    Keep only the two most recent independent frames in the caller's list.
    """
    if delta is None:
        samples.clear()
        return False
    if samples and samples[-1][0] is not source:
        samples.clear()
    if any(frame is picture for _, picture, _ in samples):
        return False
    stable = False
    if samples:
        last = samples[-1][2]
        stable = delta == last or (
            len(samples) == 2
            and samples[0][2] == delta
            and (0, 0) not in (last, delta)
            and math.dist(last, delta) <= math.sqrt(2)
        )
    samples.append((source, frame, delta))
    del samples[:-2]
    return stable


def _patch_offset(before, after, mode):
    """Estimate a signed pixel shift from patches agreeing across the field."""
    import cv2

    def edges(f):
        """Subtract a blurred copy from a sharper one to emphasize local outlines over
        lighting.
        """
        pixels = np.asarray(f.convert(mode), dtype=np.float32)
        return cv2.GaussianBlur(pixels, (3, 3), 0.75) - cv2.GaussianBlur(pixels, (13, 13), 3.2)

    a, b = edges(before), edges(after)
    hits = []
    radius = 32
    size = 15
    for y in range(136, 436, 32):
        for x in range(56, 626, 32):
            if (y < 205 and 236 < x < 556) or (y < 385 and 312 < x < 488) or (x < 121 and 165 < y < 378):
                continue
            patch = a[y - size : y + size, x - size : x + size]
            # A solid color can have a high spread between channels but
            # no spatial detail. Only count variation within a channel.
            contrast = patch.std() if mode == "L" else patch.std(axis=(0, 1)).max()
            if contrast < 0.65:
                continue
            extent = radius + size
            # Slide the patch over a small search window. Each score measures how well the
            # same details line up at that offset. A second strong peak suggests a repeated
            # texture.
            scores = cv2.matchTemplate(
                b[y - extent : y + extent, x - extent : x + extent], patch, cv2.TM_CCOEFF_NORMED
            )
            _, score, _, (i, j) = cv2.minMaxLoc(scores)
            if score < 0.79:
                continue
            scores[max(0, j - 4) : j + 5, max(0, i - 4) : i + 5] = 0
            if scores.max() < score - 0.06:
                hits.append((x, y, i - radius, j - radius))
    if len(hits) < 10:
        return None
    # Match a common displacement, not just a similar background. Alternating
    # rotation/scale or moving effects produce inconsistent local offsets.
    points = np.asarray(hits)
    delta = np.rint(np.median(points[:, 2:], axis=0)).astype(int)
    inliers = points[np.linalg.norm(points[:, 2:] - delta, axis=1) <= 1.5]
    if (
        len(inliers) < max(10, 0.75 * len(hits))
        or np.ptp(inliers[:, 0]) < 260
        or np.ptp(inliers[:, 1]) < 140
        or (inliers[:, 0] < 300).sum() < 2
        or (inliers[:, 0] > 480).sum() < 2
        or np.linalg.norm(delta) > 30
    ):
        return None
    return tuple(map(int, delta))


def fixed_edges(before, after):
    """Check both flanks when combat hides the lane on a dark map."""
    if not same_reference_size(before, after):
        return False
    old, new = [np.asarray(f.convert("RGB"), dtype=np.int16) for f in (before, after)]
    if np.median(old[130:440:8, ::8]) > 55:
        return False
    diff = np.abs(old - new).max(axis=2)
    hits = []
    for x in (*range(15, 229, 32), *range(559, 705, 32)):
        for y in range(135, 408, 32):
            if (x < 115 and 145 <= y < 350) or (x >= 623 and y < 190):
                continue
            tile = old[y : y + 32, x : x + 32]
            if (diff[y : y + 32, x : x + 32] <= 4).mean() > 0.83 and tile.std((0, 1)).max() >= 4:
                hits.append((x, y))
    return (
        len(hits) >= 10
        and sum(x < 260 for x, y in hits) >= 3
        and sum(x > 530 for x, y in hits) >= 3
        and np.ptp(hits, axis=0)[1] >= 160
    )


def close_view(before, after, pose):
    """Accept small differences only when terrain or edge checks support alignment."""
    return _close(TerrainPair(before, after), pose)


def _close(pair, pose):
    """Allow callers with a measured pose to use the same fallback checks as recovery."""
    before, after = pair.source, pair.frame
    if aligned(pose):
        return True
    if pose is not None and (abs(pose[0]) >= 0.8 or abs(pose[1] - 1) >= 0.016 or pose[2] > 7):
        return False
    if stable_patches(before, after) or (pose is None and fixed_edges(before, after)):
        return True
    # Strong lighting can hide texture on one flank. Compare local edges
    # before declaring motion. Larger translations need a second observation.
    if pose is None:
        delta = pair.offset
        return delta is not None and math.hypot(*delta) <= 2
    return False


def aligned(pose):
    """Check the angle, scale and center displacement against the click tolerances."""
    return pose is not None and abs(pose[0]) < 0.8 and abs(pose[1] - 1) < 0.016 and pose[2] < 5
