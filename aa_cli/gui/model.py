"""Translate the GUI into the same inputs as the terminal.

A form produces a command string. The priority editor works on a mutable
Order and commits a fresh Plan when applied. Profiles persist the commands
needed to rebuild that Plan, so GUI, terminal and saved teams share validation.
"""

from dataclasses import dataclass, replace

from aa_cli.config.commands import GOAL_FLAGS, LOCAL_ONLY, RESOURCES, SOLO_MODES, resource_choices
from aa_cli.config.levels import AREAS

# Retain the original imports for older scripts that use the GUI model.
from aa_cli.config.profiles import load_priorities as load_priorities
from aa_cli.config.profiles import parse_priorities as parse_priorities
from aa_cli.config.profiles import profiles as profiles
from aa_cli.config.profiles import save_priorities as save_priorities
from aa_cli.config.profiles import save_profile as save_profile

MODES = {
    "infinite": "Infinite",
    "story": "Story",
    "legend": "Legend",
    "raid": "Raid",
    "portal": "Portal",
    "challenge": "Challenge",
    "daily": "Daily Challenge",
    "stadium": "Heaven's Stadium",
    "mansion": "Infinity Mansion",
    "dungeon": "Dungeon",
    "summer": "Summer Event",
    "misty": "Misty Village",
    "other": "Other",
    "area": "Lobby teleport",
}
PARTIES = ("Default", "Solo", "Multiplayer")
ACTIONS = ("Once", "Repeat", "Record")
SLOTS = tuple(range(1, 7))


def catalog(levels):
    """mode -> readable destination -> act or empty string -> exact route"""
    result = {mode: {} for mode in MODES}
    special = {
        "summer": "Summer Hunt",
        "dungeon": "Combat",
        "dungeon keys": "Free key claims",
        "misty": "Auto · Night first",
        "misty day": "Day",
        "misty night": "Night",
        "stadium climb": "Climb",
        "daily challenge": "Daily Challenge",
    }
    for route in levels.routes():
        mode, _, stage = route.partition(" ")
        act = ""
        if mode in ("story", "legend", "raid"):
            stage, _, act = stage.rpartition(" ")
        stage = special.get(route, stage or MODES[mode])
        result[mode].setdefault(stage, {})[act] = route
    result["area"] = {v: {"": "area " + k} for k, v in AREAS.items()}
    return result


def command(
    route, action="Once", party="Default", wave="", keys="", hordes=False, *, goals=None, hard=False
):
    """Exclude stale controls when the user switches modes. Shell validates arguments."""
    mode = route.split()[0]
    if mode == "area":
        return route
    args = [route]
    if action != "Once":
        args.insert(0, action.lower())
    if party == "Solo" and mode in SOLO_MODES:
        args.append("--solo")
    if party == "Multiplayer" and mode not in LOCAL_ONLY:
        args.append("--multiplayer")
    if mode == "infinite" and party != "Multiplayer" and wave.strip():
        args.extend(("--wave", wave.strip()))
    if mode == "stadium" and hordes:
        args.append("--hordes")
    if mode == "mansion" and hard:
        args.append("--hard")
    if route == "dungeon" and keys.strip():
        args.extend(("--keys", keys.strip()))
    if action == "Repeat" and goals and route != "dungeon keys":
        for flag, name in GOAL_FLAGS.items():
            if (name == "wins" and mode == "infinite") or (
                name in RESOURCES and name not in resource_choices(mode)
            ):
                continue
            value = str(goals.get(name, "")).strip()
            if value:
                args.extend((flag, value))
    return " ".join(args)


@dataclass
class Order:
    """A draft keeps the implicit (game-defined) order until explicitly edited."""

    placement: list
    upgrades: list
    caps: dict
    enabled: set
    focus: bool
    custom_place: bool
    custom_upgrade: bool
    economy_first: bool = True
    supports_last: bool = True

    @classmethod
    def from_plan(cls, plan):
        """Expand a saved plan into six editable rows, retaining which slots were selected."""
        caps = dict(plan.placement)

        def full(order):
            """Append missing slots so the editor can re-enable them later."""
            return list(order) + [s for s in SLOTS if s not in order]

        return cls(
            full(caps),
            full(plan.upgrades),
            {s: str(caps.get(s) or "") for s in SLOTS},
            set(caps or SLOTS),
            plan.focus,
            bool(caps),
            bool(plan.upgrades),
            plan.economy_first,
            plan.supports_last,
        )

    def move(self, placing, slot, index):
        """Reorder a row in one list and mark just that list as explicitly edited."""
        order = self.placement if placing else self.upgrades
        if 0 <= index < len(order) and order.index(slot) != index:
            order.remove(slot)
            order.insert(index, slot)
            if placing:
                self.custom_place = True
            else:
                self.custom_upgrade = True

    def plan(self, previous):
        """Turn edited rows back into validated Plan commands while retaining room and card
        rules.
        """
        if not self.enabled:
            raise ValueError("Enable at least one placement slot.")
        # Rebuild just the hotbar choices. Keep the team's movement, room
        # and card settings even when clearing a custom order.
        plan = replace(
            previous,
            placement=(),
            upgrades=(),
            focus=False,
            economy_first=self.economy_first,
            supports_last=self.supports_last,
        )
        if self.custom_place:
            items = []
            for s in self.placement:
                if s in self.enabled:
                    count = self.caps[s].strip()
                    items.append(f"{s}:{count}" if count else str(s))
            plan = plan.edit(["place", *items])
        if self.custom_upgrade or self.focus:
            # Preserve a partial console plan when only placement was changed.
            slots = self.upgrades
            if previous.upgrades and slots == Order.from_plan(previous).upgrades:
                slots = previous.upgrades
            plan = plan.edit(["upgrade", *(["--focus"] if self.focus else []), *map(str, slots)])
        return plan
