"""Ordered Dungeon substitutes shared by the terminal and team profiles.

Elements follow the Collection's Secondary Damage buttons, in reading order.
A unit's title is a preference, never evidence for its element. The game can
show very different secondary damage on two cards with similar names.
"""

from dataclasses import dataclass

from .unit_rules import identity

ELEMENTS = ("fire", "water", "lightning", "wind", "rose", "light", "dark")


@dataclass(frozen=True)
class Reserve:
    """An optional element narrows the search for an exact Collection title."""

    name: str
    element: str = ""

    def token(self):
        """Keep multi-word names together as one argument in a saved plan."""
        return f"{self.element}={self.name}" if self.element else self.name


def parse_reserves(tokens):
    """Validate the whole list before replacing the previous, working order."""
    if tokens == ["reset"]:
        return ()
    if not 1 <= len(tokens) <= 64:
        raise ValueError("Choose 1 to 64 reserve units or use plan reserves reset.")
    seen = set()
    result = []
    for token in tokens:
        element, _, name = token.rpartition("=")
        element = element.strip().casefold()
        if element == "storm":
            element = "lightning"
        if "=" in token and element not in ELEMENTS:
            raise ValueError("Choose an element from " + ", ".join(ELEMENTS))
        name = name.strip()
        title = identity(name)
        if (
            not name.isprintable()
            or len(name) > 50
            or len(title) < 2
            or title in ("unknown", "unreadable", "reset")
        ):
            raise ValueError("Enter the full unit name shown in Collection.")
        if title in seen:
            raise ValueError("List each reserve unit once.")
        result.append(Reserve(name, element))
        seen.add(title)
    return tuple(result)
