"""Player-defined exceptions for recognized cards, independent of the slot number.

The visible name in the hotbar is the identity. A typed GUI label, a partial
substring and a nearby unit's upgrade panel are never evidence for a rule.
"""

import re
from dataclasses import dataclass
from functools import lru_cache

from aa_cli.vision.text import key

TERRAINS = ("auto", "ground", "hill", "hybrid")
NUMERIC = {"cap": 99, "place": 6, "upgrade": 6}
MAX_RULES = 256


def identity(name):
    """Ignore cosmetic tags, case and punctuation while preserving evolution names."""
    name = re.sub(r"\s*\((?:shiny|skin)\)$", "", name.strip(), flags=re.I)
    return key(name)


@dataclass(frozen=True)
class UnitRule:
    """A missing field leaves the detected card and the corresponding slot plan alone."""

    name: str
    terrain: str = "auto"
    cap: int | None = None
    place: int | None = None
    upgrade: int | None = None

    def command(self):
        """Use the same option names for plans, queues and recordings."""
        words = ["unit", self.name]
        if self.terrain != "auto":
            words.extend(["--terrain", self.terrain])
        for kind in NUMERIC:
            if value := getattr(self, kind):
                words.extend(["--" + kind, str(value)])
        return words

    @classmethod
    def parse(cls, args):
        """Read a complete rule without guessing which words belong to a unit name."""
        split = next((i for i, t in enumerate(args) if t.startswith("--")), len(args))
        name = " ".join(args[:split]).strip()
        key = identity(name)
        if not name.isprintable() or len(key) < 2 or len(name) > 50 or key in ("unknown", "unreadable"):
            raise ValueError("Enter a complete unit name from the hotbar.")
        options = args[split:]
        if not options or len(options) % 2:
            raise ValueError("Choose terrain, a copy cap, placement order or upgrade order.")
        fields = {}
        for flag, value in zip(options[::2], options[1::2]):
            kind = flag.removeprefix("--")
            if not flag.startswith("--") or kind in fields:
                raise ValueError("Use each unit option once.")
            if kind == "terrain" and value in TERRAINS[1:]:
                fields[kind] = value
            elif kind in NUMERIC:
                if not re.fullmatch(r"[0-9]{1,2}", value) or not 1 <= int(value) <= NUMERIC[kind]:
                    raise ValueError(f"{kind.capitalize()} must be between 1 and {NUMERIC[kind]}.")
                fields[kind] = int(value)
            else:
                raise ValueError("Use --terrain ground, hill or hybrid, --cap, --place or --upgrade.")
        return cls(name, **fields)


@lru_cache(maxsize=128)
def find_rule(rules, name):
    """Avoid rechecking the same team on every placement pass."""
    if rules and name:
        key = identity(name)
        return next((r for r in rules if identity(r.name) == key), None)
    return None


def edit_rules(rules, tokens):
    """Return an immutable replacement. A later edit cannot change an active session."""
    if tokens == ["reset"]:
        return ()
    remove = tokens[:1] == ["remove"]
    rule = None if remove else UnitRule.parse(tokens)
    name = " ".join(tokens[1:]) if remove else rule.name
    old = find_rule(rules, name)
    if remove and not old:
        raise ValueError("Choose a unit with a saved rule.")
    if old:
        return tuple(rule if item == old else item for item in rules if not remove or item != old)
    if len(rules) >= MAX_RULES:
        raise ValueError("Remove a unit rule before adding another.")
    return (*rules, rule)


def ranked(slots, matched, field):
    """Reserve requested positions, then fill gaps with the original slot order.

    Ranks start at one. If two cards request the same place they retain their
    relative order. A sixth-place request on a three-card team sorts to the end.
    """
    ordered = [slot for slot in slots if slot in matched and getattr(matched[slot], field)]
    if not ordered:
        return slots
    # Reserve ranks in ascending order. Leave one place for each later
    # ranked card, even when several requested the last position.
    result = [None] * len(slots)
    previous = -1
    for i, slot in enumerate(sorted(ordered, key=lambda s: getattr(matched[s], field))):
        rank = getattr(matched[slot], field) - 1
        previous = min(max(previous + 1, rank), len(slots) - len(ordered) + i)
        result[previous] = slot
    rest = iter(s for s in slots if s not in ordered)
    return [s if s is not None else next(rest) for s in result]
