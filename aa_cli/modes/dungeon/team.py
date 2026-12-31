"""Choose replacements without sending any equip clicks.

The room shows bans on the right and strikes through affected hotbar cards.
The Collection supplies available substitutes. Keeping these three sources
separate prevents a bonus icon or a preferred name from overriding a ban.
"""

from dataclasses import dataclass
from random import Random

from aa_cli.config.reserves import ELEMENTS, Reserve
from aa_cli.config.unit_rules import identity


@dataclass(frozen=True)
class Restrictions:
    """Verified secondary elements and affected one-based hotbar slots."""

    banned: frozenset[str] = frozenset()
    slots: tuple[int, ...] = ()


@dataclass(frozen=True)
class Candidate:
    """A verified reserve. Re-find it by identity, never reuse an old click position."""

    name: str
    element: str
    level: int


def plan_swaps(room, preferences, find, *, rng: Random):
    """Return all slot and reserve pairs or stop before altering the first slot.

    find(request) may open a filter and search, but never equips anything.
    Try named choices in order. Then shuffle *elements*, so owning many
    copies of one unit does not make that type more likely. One room can
    ban two elements yet affect zero, one or several slots.
    """
    if not room.slots:
        return ()
    slots = tuple(sorted(set(room.slots)))
    if (
        not room.banned
        or not room.banned.issubset(ELEMENTS)
        or len(slots) != len(room.slots)
        or not set(slots) <= set(range(1, 7))
    ):
        raise ValueError("Dungeon bans or crossed-out team slots are unclear. Team unchanged.")
    allowed = [e for e in ELEMENTS if e not in room.banned]
    if len(allowed) < len(slots):
        raise ValueError("Too few distinct allowed elements for the banned slots. Team unchanged.")
    rng.shuffle(allowed)
    choices = []
    used = set()
    names = set()
    for request in (*preferences, *(Reserve("", e) for e in allowed)):
        if request.element and (request.element not in allowed or request.element in used):
            continue
        unit = find(request)
        if not unit or unit.element not in allowed or unit.element in used:
            continue
        name = identity(unit.name)
        if (
            len(name) < 2
            or name in names
            or name in ("unknown", "unreadable")
            or unit.level <= 0
            or (request.element and request.element != unit.element)
            or (request.name and name != identity(request.name))
        ):
            continue
        names.add(name)
        used.add(unit.element)
        choices.append(unit)
        if len(choices) == len(slots):
            return tuple(zip(slots, choices, strict=True))
    raise ValueError(
        f"Only {len(choices)} of {len(slots)} legal Dungeon substitutes confirmed. Team unchanged."
    )
