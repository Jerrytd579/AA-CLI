"""Per-terminal hotbar preferences, immutable during a match."""

import re
from dataclasses import dataclass, replace

ROOM_ORDER = ("rarechest", "shop", "chest", "hoard", "shrine", "relic")


# Before "pearls" the user can force a pick. After it, order breaks bonus ties.
CARD_NAMES = {
    "pearls": "Highest pearl bonus",
    "tsunami": "Tsunami",
    "rising": "Rising Tide",
    "doomsday": "Doomsday",
    "storm": "Arcane Storm",
    "starforged": "Starforged",
    "arcane": "Arcane Ward",
    "health": "Enemy Health",
    "speed": "Enemy Speed",
    "regen": "Enemy Regen",
    "plated": "Plated Enemies",
    "armored": "Armored Enemies",
    "spellproof": "Spellproof Enemies",
    "resist": "Resistant Enemies",
    "shield": "Enemy Shields",
    "mana": "Mana Shield",
    "explosive": "Explosive Death",
    "yen": "Yen",
    "stardust": "Stardust",
    "wish": "Wishing Star",
    "surge": "Mana Surge",
    "attack": "Attack",
    "damage": "Damage",
    "cooldown": "Cooldown",
    "range": "Range",
    "low": "Low Tide",
    "leyline": "Leyline",
    "dispel": "Dispel",
    "cosmic": "Cosmic Rays",
    "other": "Other cards",
}
CARD_NAMES.update(
    curses="Random Curses", blessings="Random Blessings", activecd="Active Cooldown", boss="Boss Damage"
)
# The supplied RYN priorities apply to standard cards. Weather uses payout.
STANDARD_CARDS = (
    "shield",
    "regen",
    "health",
    "speed",
    "range",
    "cooldown",
    "attack",
    "yen",
    "explosive",
    "resist",
    "spellproof",
    "plated",
    "curses",
    "blessings",
    "activecd",
    "boss",
)
CARD_ORDER = STANDARD_CARDS + tuple(k for k in CARD_NAMES if k not in STANDARD_CARDS)


@dataclass(frozen=True)
class Plan:
    """One immutable set of preferences for a run. A slot is a numbered card in the bottom
    row. A tower is one copy of that unit placed on the map.
    """

    # Pairs are (slot number, optional copy limit). An empty tuple delegates the choice to
    # the detected team. None lets the game decide the copy limit.
    placement: tuple = ()
    upgrades: tuple = ()
    focus: bool = False
    economy_first: bool = True
    supports_last: bool = True
    rooms: tuple = ROOM_ORDER
    cards: tuple = CARD_ORDER

    @classmethod
    def from_commands(cls, commands):
        """Rebuild a saved plan from a GUI profile or a recorded match."""
        # commands() emits at most one entry each for placement, upgrades,
        # two priority toggles, Dungeon rooms and Summer cards. Earlier
        # recordings may only have the first two or no saved preferences.
        if not isinstance(commands, list) or len(commands) > 6:
            raise ValueError("Invalid saved plan. Expected up to six commands.")
        plan = cls()
        for args in commands:
            if not isinstance(args, list) or not all(isinstance(arg, str) for arg in args):
                raise ValueError("Invalid saved plan. Each command must be a list of words.")
            plan = plan.edit(args)
        return plan

    def edit(self, args):
        """Validate one command and return a replacement so active matches keep their
        settings.
        """
        if not args:
            return self
        if args == ["reset"]:
            return Plan()
        kind, *tokens = args
        # An edit can name only the first few choices. Append the remaining defaults so
        # every possible card or room still has a rank.
        if kind == "cards":
            if tokens == ["reset"]:
                return replace(self, cards=CARD_ORDER)
            if not tokens or len(set(tokens)) != len(tokens) or not set(tokens) <= set(CARD_ORDER):
                raise ValueError("Choose unique cards from " + ", ".join(CARD_ORDER))
            return replace(self, cards=tuple(tokens) + tuple(k for k in CARD_ORDER if k not in tokens))
        if kind == "rooms":
            if tokens == ["reset"]:
                return replace(self, rooms=ROOM_ORDER)
            if not tokens or len(set(tokens)) != len(tokens) or not set(tokens) <= set(ROOM_ORDER):
                raise ValueError("List each room once using " + ", ".join(ROOM_ORDER))
            return replace(self, rooms=tuple(tokens) + tuple(v for v in ROOM_ORDER if v not in tokens))
        if kind in ("economy-first", "supports-last") and tokens in (["on"], ["off"]):
            return replace(self, **{kind.replace("-", "_"): tokens == ["on"]})
        focus = kind == "upgrade" and tokens[:1] == ["--focus"]
        if focus:
            tokens = tokens[1:]
        if kind not in ("place", "upgrade") or not tokens:
            raise ValueError("Use plan place 2:1 1 4 5, plan upgrade 2 1, or plan reset.")
        # Use insertion order for priority and keys for duplicate detection. For example,
        # 2:1 requests one copy of slot 2.
        slots = {}
        for token in tokens:
            if not re.fullmatch(r"[1-6](:[1-9][0-9]?)?" if kind == "place" else r"[1-6]", token):
                raise ValueError("Use slots 1–6. Only placement accepts a copy limit of 1–99.")
            slot, _, count = token.partition(":")
            if int(slot) in slots:
                raise ValueError("List each slot only once.")
            slots[int(slot)] = int(count) if count else None
        if kind == "place":
            return replace(self, placement=tuple(slots.items()))
        return replace(self, upgrades=tuple(slots), focus=focus)

    def commands(self):
        """Encode only deviations from defaults as lists that edit() can read back."""
        commands = []
        if self.placement:
            commands.append(["place", *(f"{s}:{n}" if n else str(s) for s, n in self.placement)])
        if self.upgrades:
            commands.append(["upgrade", *(["--focus"] if self.focus else []), *map(str, self.upgrades)])
        if not self.economy_first:
            commands.append(["economy-first", "off"])
        if not self.supports_last:
            commands.append(["supports-last", "off"])
        if self.rooms != ROOM_ORDER:
            commands.append(["rooms", *self.rooms])
        if self.cards != CARD_ORDER:
            commands.append(["cards", *self.cards])
        return commands

    def describe(self):
        """Explain the effective priorities in the terminal."""
        place = " ".join(self.commands()[0][1:]) if self.placement else ""
        order = " ".join(map(str, self.upgrades))
        return (
            "Dungeon priority | "
            + " > ".join(self.rooms)
            + "\nSummer priority | "
            + " > ".join(self.cards)
            + "\n"
            + f"Place only | {place or 'all detected slots to game limits'}\n"
            "Upgrade each pass | "
            + ("max CEO and Bulby first, then " if self.economy_first else "")
            + f"{order or 'saved order'}"
            + (", then remaining towers" if order else "")
            + (". Commander and Windsong upgrade last." if self.supports_last else ".")
            + (" Focus one damage tower at a time until Max or stalled." if self.focus else "")
        )

    def pending(self, slots, done, placed):
        """Filter the configured order by visible slots, completed slots and copy limits."""
        choices = self.placement or tuple((s, None) for s in sorted(slots))
        return [
            s for s, n in choices if s in slots and s not in done and (n is None or placed.get(s, 0) < n)
        ]

    def rank(self, slot):
        """Give unlisted slots a common rank after the explicitly ordered ones."""
        return self.upgrades.index(slot) if slot in self.upgrades else len(self.upgrades)
