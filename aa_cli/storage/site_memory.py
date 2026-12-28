"""Keep a small local history of confirmed tower locations on comparable lanes.

Each record holds a lane mask, unit identity, terrain and reference pixels.
No screenshots, account names or executable actions are stored. A match can
only change the rank of a site found by the current board reader.
"""

import logging
from collections import Counter

from aa_cli.config.fixed import reference_pixel
from aa_cli.config.unit_rules import identity

from .files import read_json, write_json

logger = logging.getLogger(__name__)
MAX_BOARDS = 48
MAX_SITES = 96


def lane_mask(coverage):
    """Encode the 104 by 78 lane grid as bits, skipping sparse or unsupported maps."""
    if not coverage or coverage.size != (104, 78) or len(coverage.lane) < 20:
        return 0
    mask = 0
    for x, y in coverage.lane:
        if 0 <= x < 104 and 0 <= y < 78:
            mask |= 1 << (int(y) * 104 + int(x))
    return mask if mask.bit_count() >= 20 else 0


def card_key(unit):
    """Use the recognized card and terrain, so moving a unit to a new slot still works."""
    if unit is None or unit.support:
        return ""
    name = identity(unit.name)
    if not 2 <= len(name) <= 50 or name in ("unknown", "unreadable"):
        return ""
    return f"{name}/{unit.terrain}"


def _board(row):
    if not isinstance(row, dict) or not isinstance(row.get("level"), str):
        raise ValueError("Invalid level")
    mask = row.get("mask")
    if not isinstance(mask, str) or not 1 <= len(mask) <= 2028 or not mask.isalnum():
        raise ValueError("Invalid lane")
    mask = int(mask, 16)
    if mask.bit_count() < 20:
        raise ValueError("Sparse lane")
    sites = row.get("sites")
    if not isinstance(sites, list) or len(sites) > MAX_SITES:
        raise ValueError("Invalid sites")
    counts = Counter()
    for item in sites:
        if not isinstance(item, list) or len(item) != 4:
            raise ValueError("Invalid placement")
        card, x, y, weight = item
        if (
            not isinstance(card, str)
            or len(card) > 70
            or any(type(n) is not int for n in (x, y, weight))
            or not (0 <= x < 800 and 0 <= y < 600 and 1 <= weight <= 10)
        ):
            raise ValueError("Invalid placement")
        counts[card, x, y] = weight
    return row["level"], mask, counts


class SiteMemory:
    """Match a current field to one previously observed layout and rank its legal choices."""

    def __init__(self, root):
        """Keep results local to the selected AA-CLI data directory."""
        self.path = root / "site-memory.json"
        self.enabled = True
        self.boards = []
        self._current = None
        self._match = None

    @classmethod
    def load(cls, root):
        """Preserve an unreadable file and use the normal ranking for this session."""
        memory = cls(root)
        try:
            if memory.path.stat().st_size > 1_500_000:
                raise ValueError("Site memory too large")
            data = read_json(memory.path)
            if (
                not isinstance(data, dict)
                or data.get("version") != 1
                or type(data.get("enabled")) is not bool
            ):
                raise ValueError("Invalid site memory")
            rows = data.get("boards")
            if not isinstance(rows, list) or len(rows) > MAX_BOARDS:
                raise ValueError("Invalid board count")
            memory.boards = [_board(row) for row in rows]
            memory.enabled = data["enabled"]
        except FileNotFoundError:
            pass
        except (OSError, ValueError, RecursionError):
            logger.warning("Placement memory unavailable. Using the current map alone.")
            memory.enabled = False
        return memory

    def save(self):
        """Replace the local file only after all boards serialize successfully."""
        boards = [
            {
                "level": level,
                "mask": format(mask, "x"),
                "sites": [[*key, count] for key, count in counts.items()],
            }
            for level, mask, counts in self.boards
        ]
        write_json(self.path, {"version": 1, "enabled": self.enabled, "boards": boards})

    def match(self, level, coverage):
        """Require at least 88 percent overlap against the larger of the two road masks."""
        if not self.enabled or not coverage:
            return None
        if self._current == (level, coverage):
            return self._match
        self._current = (level, coverage)
        self._match = None
        mask = lane_mask(coverage)
        best = 0
        if mask:
            for row in self.boards:
                if row[0] != level:
                    continue
                overlap = (row[1] & mask).bit_count() / max(mask.bit_count(), row[1].bit_count())
                if overlap >= 0.88 and overlap > best:
                    best, self._match = overlap, row
        return self._match

    def hints(self, level, coverage, unit):
        """Return previously confirmed pixels for this same card and terrain only."""
        card = card_key(unit)
        row = self.match(level, coverage) if card else None
        if not row:
            return []
        return [(x, y, count) for (name, x, y), count in row[2].items() if name == card]

    def remember(self, level, coverage, towers, units):
        """After a result, count surviving verified placements once each, newest board first."""
        if not self.enabled or not towers or not (mask := lane_mask(coverage)):
            return
        latest = {}
        for tower in towers:
            card = card_key(units.get(tower.slot))
            if card:
                x, y = reference_pixel(tower.point)
                if 0 <= x < 800 and 0 <= y < 600:
                    latest[card, x, y] = 1
        if not latest:
            return
        row = self.match(level, coverage)
        counts = Counter(latest)
        if row:
            # Keep the original mask as an anchor so repeated small changes
            # cannot gradually transfer a preference to a different view.
            self.boards.remove(row)
            mask = row[1]
            for point, weight in row[2].items():
                if len(counts) >= MAX_SITES and point not in counts:
                    continue
                counts[point] = min(10, counts[point] + weight)
        self.boards.insert(0, (level, mask, Counter(dict(counts.most_common(MAX_SITES)))))
        del self.boards[MAX_BOARDS:]
        self._current = self._match = None
        try:
            self.save()
        except (OSError, ValueError):
            logger.warning("Could not save placement memory. Continuing the run.")


def manage_sites(root, args):
    """Describe, enable, disable or empty the local placement history."""
    memory = SiteMemory.load(root)
    if args:
        if args == ["clear"]:
            memory.boards.clear()
        elif args in (["on"], ["off"]):
            memory.enabled = args == ["on"]
        else:
            raise ValueError("Use sites, sites on, sites off or sites clear.")
        memory.save()
    total = sum(len(counts) for _, _, counts in memory.boards)
    boards = len(memory.boards)
    return (
        f"Placement memory {'on' if memory.enabled else 'off'} | "
        f"{boards} map{'s' if boards != 1 else ''} | {total} site{'s' if total != 1 else ''}"
    )
