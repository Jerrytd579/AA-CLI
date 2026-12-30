"""Rank Regular Stages walks and keep one verified minimap pace during Repeat."""

import logging

from .files import read_json, write_json

logger = logging.getLogger(__name__)
HISTORY = 12
ROUTES = (1, 2, 3)


class RouteMemory:
    """Persist only route numbers and whether each walk reached the shared selector."""

    def __init__(self, root):
        """Start with the original route order and no failed walk in this session."""
        self.path = root / "route-memory.json"
        self.enabled = True
        self.history = []
        self.last_attempt = None
        # This route shape and measured speed stay in memory for this session.
        self.last_lane = None

    @classmethod
    def load(cls, root):
        """Ignore damaged files without overwriting them during play."""
        memory = cls(root)
        try:
            if memory.path.stat().st_size > 4096:
                raise ValueError("Oversized route history")
            data = read_json(memory.path)
            if (
                not isinstance(data, dict)
                or data.get("version") != 1
                or type(data.get("enabled")) is not bool
            ):
                raise ValueError("Invalid route preferences")
            rows = data.get("history")
            if not isinstance(rows, list) or len(rows) > HISTORY:
                raise ValueError("Invalid route history")
            for row in rows:
                if (
                    not isinstance(row, list)
                    or len(row) != 2
                    or type(row[0]) is not int
                    or row[0] not in ROUTES
                    or type(row[1]) is not bool
                ):
                    raise ValueError("Invalid route result")
            memory.enabled = data["enabled"]
            memory.history = rows
        except FileNotFoundError:
            pass
        except (OSError, ValueError, RecursionError):
            logger.warning("Route memory unavailable. Using the original walks.")
            memory.enabled = False
        return memory

    def save(self):
        """Replace a complete history atomically between walks."""
        write_json(self.path, {"version": 1, "enabled": self.enabled, "history": self.history})

    def order(self, retries=0):
        """Favor recent successes, keeping an immediate retry off the last failed path."""
        offset = retries % len(ROUTES)
        routes = ROUTES[offset:] + ROUTES[:offset]
        if not self.enabled:
            return routes
        scores = dict.fromkeys(ROUTES, 0)
        for weight, (route, reached) in enumerate(self.history, 1):
            scores[route] += weight if reached else -weight
        avoid = self.last_attempt if retries else None
        if avoid is None and self.history and not self.history[-1][1]:
            avoid = self.history[-1][0]
        return tuple(sorted(routes, key=lambda index: (index == avoid, -scores[index])))

    def observe(self, index, reached):
        """Let older evidence expire as the hall or the player's setup changes."""
        if not self.enabled:
            return
        self.history.append([index, reached])
        del self.history[:-HISTORY]
        try:
            self.save()
        except (OSError, ValueError):
            logger.warning("Could not save route memory. Continuing in memory.")


def manage_routes(root, args):
    """Inspect or change route preferences between runs."""
    memory = RouteMemory.load(root)
    if args:
        if args == ["clear"]:
            memory.history.clear()
        elif args in (["on"], ["off"]):
            memory.enabled = args == ["on"]
        else:
            raise ValueError("Use routes, routes on, routes off or routes clear.")
        memory.save()
    order = ", ".join(map(str, memory.order()))
    reached = sum(success for _, success in memory.history)
    return (
        f"Route memory {'on' if memory.enabled else 'off'} | next order {order} | "
        f"selector reached {reached}/{len(memory.history)}"
    )
