"""Turn the green pixels of one opening minimap into a measuring tape along the lane.

The input mask uses rows then columns (y, x). Points passed to the game use
(x, y). All distances in this module are in minimap pixels, independent of
the size of the Roblox window and of the zoom level of the main camera.
"""

from dataclasses import dataclass
from heapq import heappop, heappush
from math import hypot

import numpy as np

from aa_cli.config.plan import DEFAULT_LANE_PERCENT

DEFAULT_GOAL = DEFAULT_LANE_PERCENT / 100
MARGIN = 0.035
NEAR_LANE = 5.0
# Measured in minimap pixels. The heart icon and an overlapping player
# can hide the first segment between the base and the visible green line.
BASE_GAP = 13


def at_goal(progress, gap, goal):
    """Allow for the arrow's width, but require both progress and proximity."""
    return goal - MARGIN <= progress <= goal + MARGIN and gap <= NEAR_LANE


_NEIGHBORS = tuple((dx, dy, hypot(dx, dy)) for dx in (-1, 0, 1) for dy in (-1, 0, 1) if dx or dy)


def _backbone(green, bridges, heart):
    """Find the connected road from the heart to its most distant visible end."""
    y, x = np.nonzero(green)
    squared = (x - heart[0]) ** 2 + (y - heart[1]) ** 2
    first = int(squared.argmin())
    if squared[first] > BASE_GAP**2:
        return None
    start = int(x[first]), int(y[first])
    road = set(zip(x.tolist(), y.tolist()))
    y, x = np.nonzero(bridges)
    allowed = road.union(zip(x.tolist(), y.tolist()))

    # Dijkstra's algorithm visits the cheapest next pixel first. A diagonal
    # costs sqrt(2), and a slight preference for the middle of a thick stroke
    # keeps the line from zigzagging between its two edges.
    queue = [(0.0, start)]
    best = {start: 0.0}
    parent = {start: None}
    end = start
    while queue:
        cost, point = heappop(queue)
        if cost > best[point]:
            continue
        if point in road:
            end = point
        u, v = point
        edge = any(p not in allowed for p in ((u - 1, v), (u + 1, v), (u, v - 1), (u, v + 1)))
        for dx, dy, length in _NEIGHBORS:
            neighbor = u + dx, v + dy
            total = cost + length + (0.12 if edge else 0)
            if neighbor in allowed and total < best.get(neighbor, float("inf")):
                best[neighbor] = total
                parent[neighbor] = point
                heappush(queue, (total, neighbor))

    # Small detached icons at the enemy entrance are common. A large
    # disconnected piece would give a misleading length for the whole road.
    if len(road.intersection(parent)) < 0.82 * len(road):
        return None
    path = []
    while end is not None:
        path.append(end)
        end = parent[end]
    return np.asarray(path[::-1], dtype=float) if len(path) >= 60 else None


@dataclass(frozen=True, eq=False)
class LaneTrace:
    """One fixed map and equally spaced samples along it, always starting at the heart."""

    pixels: np.ndarray
    points: np.ndarray
    # Center of an independently identified base, in the road mask coordinates.
    # A partial heart can give a midpoint but cannot identify a later overlap.
    heart: tuple[float, float] | None = None

    @classmethod
    def from_mask(cls, green, bridges, heart, *, full_heart=True):
        """Smooth pixel stair-steps and resample by distance traveled around bends."""
        path = _backbone(green, bridges, heart)
        if path is None:
            return None
        path[2:-2] = sum(path[i : len(path) - 4 + i] for i in range(5)) / 5
        lengths = np.r_[0, np.cumsum(np.linalg.norm(np.diff(path, axis=0), axis=1))]
        # An even number of intervals gives the exact halfway point its own
        # sample. This lets later frames project the player without re-tracing.
        positions = np.linspace(0, lengths[-1], 2 * round(lengths[-1] / 2) + 1)
        points = np.column_stack([np.interp(positions, lengths, axis) for axis in path.T])
        return cls(green, points, tuple(heart) if full_heart else None)

    def agrees(self, visible):
        """A matching live road is required even if an icon now hides the heart."""
        return (self.pixels & visible).sum() >= 0.78 * max(self.pixels.sum(), visible.sum())

    def locate(self, marker, previous=None):
        """Project the arrow onto the lane, keeping close parallel turns distinct."""
        gaps = np.linalg.norm(self.points - marker, axis=1)
        nearest = int(gaps.argmin())
        if previous is not None:
            # Two sides of a hairpin may be only a few pixels apart. Prefer
            # the section just walked if the two readings are almost tied.
            last, moved = previous
            nearby = abs(np.arange(len(gaps)) - last * (len(gaps) - 1)) <= 1.6 * moved + 5
            local = int(np.where(nearby, gaps, np.inf).argmin())
            if gaps[local] <= gaps[nearest] + 2:
                nearest = local
        return nearest, float(gaps[nearest])

    def waypoint(self, index, gap, goal=DEFAULT_GOAL):
        """Look ahead along the lane, shortening each stride before a sharp turn."""
        # Equal spacing makes 75% mean three quarters of the distance
        # around bends. Index zero is the heart, the last index is the entrance.
        destination = round(goal * (len(self.points) - 1))
        direction = 1 if index < destination else -1
        # Approach from either end. Off-road players join a nearby section
        # first. A player beside the selected point heads directly to it.
        reach = min(abs(destination - index), 8 if gap > 8 else 18)
        stretch = self.points[index + direction * np.arange(reach + 1)]
        for count in range(reach, 3, -1):
            straight = np.linspace(stretch[0], stretch[count], count + 1)
            if np.max(np.linalg.norm(stretch[: count + 1] - straight, axis=1)) <= 2.5:
                return stretch[count]
        return stretch[min(3, reach)]
