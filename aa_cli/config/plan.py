"""Shared run preferences for the GUI, terminal and saved recordings."""

import re
from dataclasses import dataclass, replace

from .reserves import Reserve, parse_reserves
from .support import COMMANDER, ELFY, SPA_DEFAULTS, SPA_LABELS, WINDSONG, SupportTiming, seconds
from .unit_rules import MAX_RULES, edit_rules, find_rule, ranked

# Keep the saved reward codes so a pre-rework team keeps its priority
# order. The editor displays the corresponding room on the new floor.
ROOM_NAMES = {
    "rarechest": "Cursed Room · Rare Chest",
    "shop": "Shop · Assisted",
    "star": "Star Room",
    "chest": "Vault · Normal Chest",
    "hoard": "Battle Room · Coins",
    "shrine": "Shrine · Super Curse",
    "relic": "Treasure Room",
    "secret": "Secret Room",
    "forge": "Forge",
    "crossroads": "Crossroads · Assisted",
    "lotus": "Lotus Garden",
    "boss": "Floor Boss",
}
ROOM_ORDER = tuple(ROOM_NAMES)
DEFAULT_LANE_PERCENT = 50
# Old profiles opt into neither lasting penalties nor manual room stops.
OPT_IN = ("dungeon-shrines", "dungeon-curses", "dungeon-assisted")
SWITCHES = (
    "economy-first",
    "supports-last",
    "walk-to-lane",
    "click-to-move",
    "teleport-spawn",
    "dungeon-swaps",
    *OPT_IN,
)
PLAN_OPTIONS = ("place", "upgrade", "rooms", "cards", "lane", "unit", "reserves", *SWITCHES, *SPA_DEFAULTS)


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
    lane_percent: int = DEFAULT_LANE_PERCENT
    walk_to_lane: bool = True
    click_to_move: bool = True
    teleport_spawn: bool = True
    unit_rules: tuple = ()
    commander_spa: SupportTiming = COMMANDER
    windsong_spa: SupportTiming = WINDSONG
    elfy_spa: SupportTiming = ELFY
    dungeon_swaps: bool = True
    reserves: tuple[Reserve, ...] = ()
    dungeon_shrines: bool = False
    dungeon_curses: bool = False
    dungeon_assisted: bool = False

    @property
    def support_timings(self):
        """Use the same order for the settings button, plan output and signed SPA editor."""
        return {SPA_LABELS[key]: getattr(self, key.replace("-", "_")) for key in SPA_DEFAULTS}

    @classmethod
    def from_commands(cls, commands):
        """Rebuild a saved plan from a GUI profile or a recorded match."""
        # Each general setting appears once. A unit may have one named rule.
        if not isinstance(commands, list) or len(commands) > len(PLAN_OPTIONS) + MAX_RULES:
            raise ValueError("Invalid saved plan. Too many commands or no list.")
        plan = cls()
        seen = set()
        for args in commands:
            if not isinstance(args, list) or not args or not all(isinstance(arg, str) for arg in args):
                raise ValueError("Invalid saved plan. Each command must be a list of words.")
            if args[0] == "unit":
                updated = plan.edit(args)
                if len(updated.unit_rules) != len(plan.unit_rules) + 1:
                    raise ValueError("Invalid saved plan. Repeated or missing unit rule.")
                plan = updated
            else:
                if args[0] in seen:
                    raise ValueError("Invalid saved plan. Repeated setting.")
                seen.add(args[0])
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
        if kind == "unit":
            return replace(self, unit_rules=edit_rules(self.unit_rules, tokens))
        if kind == "reserves":
            return replace(self, reserves=parse_reserves(tokens))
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
        if kind == "lane":
            if len(tokens) != 1 or not re.fullmatch(r"[0-9]{1,3}", tokens[0]) or int(tokens[0]) > 100:
                raise ValueError(
                    "Use plan lane with a whole percentage from 0 (heart) to 100 (enemy entrance)."
                )
            return replace(self, lane_percent=int(tokens[0]))
        if kind in SPA_DEFAULTS:
            if len(tokens) != 1:
                raise ValueError(f"Use plan {kind} with one signed SPA percentage or reset.")
            timing = SPA_DEFAULTS[kind] if tokens == ["reset"] else SupportTiming.parse(tokens[0])
            return replace(self, **{kind.replace("-", "_"): timing})
        if kind in SWITCHES:
            if tokens not in (["on"], ["off"]):
                raise ValueError(f"Use plan {kind} on or off.")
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
        for name in SWITCHES:
            enabled = getattr(self, name.replace("-", "_"))
            if enabled != (name not in OPT_IN):
                commands.append([name, "on" if enabled else "off"])
        if self.lane_percent != DEFAULT_LANE_PERCENT:
            commands.append(["lane", str(self.lane_percent)])
        for key, default in SPA_DEFAULTS.items():
            timing = getattr(self, key.replace("-", "_"))
            if timing != default:
                commands.append([key, f"{timing.spa:g}"])
        if self.rooms != ROOM_ORDER:
            commands.append(["rooms", *self.rooms])
        if self.reserves:
            commands.append(["reserves", *(r.token() for r in self.reserves)])
        if self.cards != CARD_ORDER:
            commands.append(["cards", *self.cards])
        commands.extend(rule.command() for rule in self.unit_rules)
        return commands

    def describe(self):
        """Explain the effective priorities in the terminal."""
        place = " ".join(self.commands()[0][1:]) if self.placement else ""
        order = " ".join(map(str, self.upgrades))
        walk = f"walk to {self.lane_percent}% from heart" if self.walk_to_lane else "walking off"
        return (
            "Dungeon priority | "
            + " > ".join(self.rooms)
            + f"\nDungeon | Shrine deals {'on' if self.dungeon_shrines else 'off'}"
            + f" | Cursed rooms {'on' if self.dungeon_curses else 'off'}"
            + f" | Assisted rooms {'on' if self.dungeon_assisted else 'off'}"
            + "\nDungeon reserves | "
            + (
                " > ".join([*(r.token() for r in self.reserves), "random allowed elements"])
                if self.dungeon_swaps
                else "automatic swaps off"
            )
            + "\nSummer priority | "
            + " > ".join(self.cards)
            + f"\nPosition | Spawn {'on' if self.teleport_spawn else 'off'}, {walk}"
            + (", Click to Move fallback" if self.walk_to_lane and self.click_to_move else "")
            + "\n"
            + "".join(
                f"{name} SPA {timing.signed}% | cooldown {seconds(timing.cooldown)}s | Auto (s) {timing.targets()}\n"
                for name, timing in self.support_timings.items()
            )
            + "".join("Unit | " + " ".join(rule.command()[1:]) + "\n" for rule in self.unit_rules)
            + f"Place only | {place or 'all detected slots to game limits'}\n"
            "Upgrade each pass | "
            + ("max CEO and Bulby first, then " if self.economy_first else "")
            + f"{order or 'saved order'}"
            + (", then remaining towers" if order else "")
            + (". Commander, Windsong and Elfy (Sylph) upgrade last." if self.supports_last else ".")
            + (" Focus one damage tower at a time until Max or stalled." if self.focus else "")
        )

    def rule(self, unit):
        """Look up only the actual card title, never a GUI label or clicked tower title."""
        return find_rule(self.unit_rules, getattr(unit, "name", ""))

    def terrain_for(self, unit):
        """An explicit evolution wins. Only terrain can pass from a base name to a form.

        A player can mark Water Goddess as a hill unit once. Water Goddess
        (Holy) may have a different limit and role, so copy counts and order
        still use the complete card name through rule().
        """
        exact = self.rule(unit)
        if exact and exact.terrain != "auto":
            return exact.terrain
        base, _, form = unit.name.partition("(")
        if form.endswith(")") and (family := find_rule(self.unit_rules, base)):
            if family.terrain != "auto":
                return family.terrain
        return unit.terrain

    def copy_limit(self, slot, units):
        """A rule can lower a slot budget, never raise one or enable an excluded slot."""
        cap = dict(self.placement).get(slot)
        if self.unit_rules and (rule := self.rule(units.get(slot))) and rule.cap:
            return min(cap, rule.cap) if cap else rule.cap
        return cap

    def for_team(self, units, slots=None):
        """Bind ranks to the current hotbar. Leave the stored plan untouched for replays."""
        if not self.unit_rules:
            return self
        matched = {slot: r for slot, unit in units.items() if (r := self.rule(unit))}
        if not matched:
            return self
        visible = sorted(units if slots is None else slots)
        placement = self.placement
        upgrades = self.upgrades
        if any(r.place or r.cap for r in matched.values()):
            allowed = [s for s, _ in placement if s in visible] if placement else visible
            if allowed:
                placement = tuple((s, self.copy_limit(s, units)) for s in ranked(allowed, matched, "place"))
        if any(r.upgrade for r in matched.values()):
            order = sorted(visible, key=self.rank)
            upgrades = tuple(ranked(order, matched, "upgrade"))
        return replace(self, placement=placement, upgrades=upgrades)

    def pending(self, slots, done, placed):
        """Filter the configured order by visible slots, completed slots and copy limits."""
        choices = self.placement or tuple((s, None) for s in sorted(slots))
        return [
            s for s, n in choices if s in slots and s not in done and (n is None or placed.get(s, 0) < n)
        ]

    def rank(self, slot):
        """Give unlisted slots a common rank after the explicitly ordered ones."""
        return self.upgrades.index(slot) if slot in self.upgrades else len(self.upgrades)
