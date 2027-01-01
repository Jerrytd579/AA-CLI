"""Identify hotbar tooltips and manage placed units using their visible panels."""

import re
import time
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from math import dist

from PIL import Image, ImageChops, ImageStat

from aa_cli.config.plan import Plan
from aa_cli.navigation.selector import label
from aa_cli.vision.field import amount, blackout
from aa_cli.vision.ryn import locate
from aa_cli.vision.text import key

from .commander import SupportSchedule

SUPPORTS = {
    "commander": "physical",
    "erwin": "physical",
    "commandererwin": "physical",
    "erwincommander": "physical",
    "wenda": "magic",
    "wendy": "magic",
    "winddragon": "magic",
    "windsong": "magic",
}
NAMED_CASTS = {
    "physical": ("dedicate your hearts", "dedicate your hearts!", "sasageyo"),
    "magic": ("sky enchantment", "sky enchantment!"),
}
KNOWN_TERRAIN = {
    "honey": "hill",
    "carrot": "hill",
    "water goddess": "hill",
    "explosion mage": "ground",
    "player": "ground",
    "elfy": "hybrid",
}


def is_sylph(title):
    """Require the evolution on both the hotbar and the panel. Plain Elfy has no active buff."""
    return key(title) in {"elfysylph", "elfysylphshiny", "elfysylphskin"}


def support_key(title):
    """Normalize spacing and cosmetics the same way for cards, upgrades and Auto."""
    return key(title).removesuffix("shiny").removesuffix("skin")


def rotation_family(title):
    """Return a schedule only for an explicitly recognized four-copy support."""
    if is_sylph(title):
        return "elfy"
    name = support_key(title)
    if name == "windsong":
        return "magic"
    if SUPPORTS.get(name) == "physical":
        return "physical"
    return None


def is_income_unit(name):
    """Recognize CEO and Bulby across punctuation and case differences in the printed name."""
    return key(name) in {"ceo", "bulby"}


def currency_slots(units):
    """Use confirmed names so an empty or unfamiliar slot never gets income priority."""
    return {slot for slot, unit in units.items() if is_income_unit(unit.name)}


def known_terrain(title):
    """Use a recognized base name to suggest ground, hill or another placement rule."""
    if is_sylph(title):
        return "hybrid"
    base = title.partition("(")[0].strip().casefold()
    return KNOWN_TERRAIN.get(base, "unknown")


DANGEROUS = re.compile(
    r"\b(sacrifice|transform|adaptation|choose a target|select a target|set target|reroll|consume|evolve)\b",
    re.I,
)


@dataclass
class Unit:
    """The identity and placement requirements associated with one hotbar slot."""

    name: str = ""
    terrain: str = "unknown"
    # The wide upgrade panel can have clearer text than a tiny hotbar.
    # Use its label only for display. A neighboring tower must never
    # change a slot's placement rules, priority or ability schedule.
    panel_name: str = field(default="", init=False, compare=False, repr=False)

    @property
    def display_name(self):
        """Prefer the title seen on a successful upgrade when the hotbar was unclear."""
        return self.panel_name or self.name

    @property
    def covers_lane(self):
        """Count defenders toward lane coverage. Farms and buffers only occupy space."""
        return not self.support and not is_income_unit(self.name)

    @property
    def support(self):
        """Identify units that strengthen allies, ignoring cosmetic suffixes."""
        if is_sylph(self.name):
            return "magic"
        return SUPPORTS.get(support_key(self.name))

    @property
    def rotation(self):
        """Restrict the coordinated four-unit schedule to the supported families."""
        return rotation_family(self.name)


def identify(words, fallback=""):
    """Infer a unit from its hover text and optional portrait match."""
    lines = [w.text.strip() for w in sorted(words, key=lambda w: w.y)]
    text = "\n".join(lines)
    terrain = re.search(
        r"^(?:(?:placement|terrain|type)\s*[:\-]\s*)?(ground|hill|hybrid)(?: only)?$",
        text,
        re.I | re.M,
    )
    name = re.search(r"^(?:unit|name)\s*:\s*([^\n]{2,50})$", text, re.I | re.M)
    title = name[1] if name else fallback
    # A short unit name and the parenthesized evolution may occupy two
    # adjacent lines. Never infer the evolution from the name alone.
    if not title or key(title) == "elfy":
        for i, line in enumerate(lines):
            base = re.sub(r"^(?:unit|name)\s*:\s*", "", line, flags=re.I)
            if is_sylph(base) or (
                key(base) == "elfy" and i + 1 < len(lines) and is_sylph(base + lines[i + 1])
            ):
                title = "Elfy (Sylph)"
                break
    if not title:
        for s in lines:
            if support_key(s) in SUPPORTS or known_terrain(s) != "unknown":
                title = s
                break
        else:
            # Accept a single new title above recognized tooltip stat rows.
            stats = [
                i
                for i, s in enumerate(lines)
                if re.match(
                    r"(?:level\b|lv\.?\s*\d|damage\b|range\b|spa\b|ground$|hill$|hybrid$)",
                    s,
                    re.I,
                )
            ]
            if stats:
                names = [
                    s
                    for s in lines[: stats[0]]
                    if re.fullmatch(r"[A-Z][\w '’()-]{1,45}", s)
                    and s.casefold() not in ("legendary", "mythical", "rare", "epic", "secret", "shiny")
                ]
                if len(names) == 1:
                    title = names[0]
    return Unit(
        title,
        terrain[1].lower() if terrain else known_terrain(title),
    )


def terrain_restriction(words):
    """Read placement feedback that tells us a unit belongs on different terrain."""
    text = " ".join(w.text.lower() for w in words if 0.15 < w.x < 0.85 and 0.05 < w.y < 0.8)
    for term in ("hill", "ground"):
        if re.search(r"(?:only|must|requires?).{0,32}\b" + term + r"s?\b", text):
            return term
    return None


@dataclass
class Tower:
    """One confirmed copy, with its own position, upgrade status and ability checks."""

    slot: int
    point: tuple
    upgrades: int = 0
    maxed: bool = False
    automatic: bool = False
    ability_check: float = 0
    upgrade_check: float = 0
    last_cast: float = -10000
    auto_visible: bool = False
    ability_probe: int = 0
    upgrade_probe: int = 0
    # A probe stores evidence from a previous check. A later visit can compare against it
    # before treating this individual copy as complete.
    max_probe: tuple | None = None
    selected_probe: tuple | None = None
    # A wrong title is evidence about this individual click position.
    # Keep the latest disagreements local to this one placed copy.
    missed_title: str = field(default="", compare=False)
    missed_points: set = field(default_factory=set, compare=False, repr=False)
    max_title: str = ""
    # A disabled button applies to one copy at its current tier. Keep a
    # tiny balance crop and an expiry, never an assumed price for the slot.
    income_wait: tuple[float, Image.Image] | None = field(default=None, repr=False, compare=False)
    dim_streak: int = 0
    income_wave: int | None = None
    income_balance: int | None = None
    # Unlike Auto, Set Target is a two-click operation. Each copy owns
    # its next retry time and its own confirmed client-relative target.
    explosion_due: float | None = None
    explosion_target: tuple | None = None

    def clear_max(self):
        """Forget provisional or disputed Max evidence while keeping the location and Auto state."""
        self.maxed = False
        self.max_probe = None
        self.max_title = ""
        self.income_wait = None
        self.dim_streak = 0
        self.income_wave = None
        self.income_balance = None


def confirmed_copies(run, *, towers=None):
    """Count known copies per slot, including units already on the field at attachment.

    The hotbar gives the number deployed. The saved list gives positions
    we can click. They describe the same units, so take the larger count
    for each slot. A requested limit or failed click never adds a copy.
    """
    # The companion reads Max and placed counts together. Reuse the
    # same list when its caller already captured the worker's towers.
    if towers is None:
        towers = list(run.manager.towers)
    counts = Counter(t.slot for t in towers)
    counts |= Counter(dict(run.placed))
    # A placement-limit message describes capacity. In a public match
    # it can appear at 1/6 when teammates have used the remaining spaces.
    # Only the numerator of the selected hotbar card is a personal count.
    for slot, (seen, _) in dict(run.card_counts).items():
        counts[slot] = max(counts[slot], seen)
    return +counts


def panel_words(words):
    """Keep text that lies inside the selected tower panel."""
    return [w for w in words if 0.025 < w.x < 0.57 and 0.12 < w.y < 0.88]


def upgrade_price(words):
    """Locate a price associated with the upgrade control."""
    for w in words:
        if "upgrade" not in w.text.lower():
            continue
        m = re.search(r"(?:[¥￥$]\s*[\d,]+|[\d,]+\s*[¥￥$])", w.text)
        if m:
            return amount(m[0])
        costs = [
            amount(c.text)
            for c in words
            if abs(c.x - w.x) < 0.09 and abs(c.y - w.y) < 0.055 and re.search(r"[¥￥$]", c.text)
        ]
        if len(costs) == 1 and costs[0] is not None:
            return costs[0]
    return None


def auto_button(words, state):
    """Find an explicit automatic ability control on the selected panel."""
    explicit = label(
        words,
        "auto ability " + state,
        "auto: " + state,
        "auto " + state,
        "auto ability: " + state,
    )
    if explicit:
        return explicit
    auto = label(words, "auto ability", "auto")
    flag = label(words, state)
    if auto and flag and dist((auto.x, auto.y), (flag.x, flag.y)) < 0.09:
        return flag
    return None


def panel_evidence(frame, words, opened):
    """Add only localized evidence from the left tower panel, never the drawer."""
    if not isinstance(frame, Image.Image):
        return opened
    panel = panel_words(words)
    if not opened:
        max_label = label(panel, "max", "maxed")
        opened = bool(
            max_label
            and 0.19 < max_label.x < 0.42
            and 0.29 < max_label.y < 0.72
            and any(
                re.search(
                    r"^(?:sell|auto ability|target priority|use ability|damage|range)\b", w.text, re.I
                )
                for w in panel
            )
        )
        if not opened:
            for name in ("MaxText", "MaxText2", "UpgradeText", "UpgradeText2"):
                marker = locate(frame, name)
                if marker:
                    words.append(marker)
                    opened = True
                    break
    if opened and not (auto_button(panel, "on") or auto_button(panel, "off")):
        toggle = locate(frame, "AutoOff")
        if toggle:
            words.append(toggle)
    return opened


def same_action(reader, frame, fresh, button):
    """Verify the hovered label or mask and a separate stable panel landmark."""
    if frame.size != fresh.size or blackout(fresh) or locate(fresh, "ElyssiaSummons"):
        return False
    # The value or cost can change, but a different panel should not be acted on.
    box = tuple(round(t * n) for t, n in zip((0.06, 0.30, 0.37, 0.46), frame.size * 2, strict=True))
    delta = ImageChops.difference(frame.crop(box), fresh.crop(box)).convert("L")
    if ImageStat.Stat(delta).mean[0] > 26:
        return False
    if button.bounds is None:
        marker = locate(fresh, "AutoOff") if button.text == "Auto Off" else None
        return bool(marker and dist((marker.x, marker.y), (button.x, button.y)) < 0.013)
    left, top, right, bottom = [round(v * n) for v, n in zip(button.bounds, frame.size * 2, strict=True)]

    if not key(button.text):
        return False
    for pad in (2, 4):
        value = reader.line(fresh, (left - pad, top - pad, right + pad, bottom + pad), 0.80)
        if key(value) == key(button.text):
            return True
    return False


def cooldown(words):
    """Parse a visible duration in seconds, rejecting implausible timer values."""
    for w in words:
        m = re.fullmatch(
            r"(?:cooldown\s*[:\-]?\s*)?(\d+(?:\.\d+)?)\s*s(?:ec(?:onds?)?)?",
            w.text.strip(),
            re.I,
        )
        if m and 0 < float(m[1]) < 600:
            return float(m[1])
    return None


class Manager:
    """Retain confirmed towers and the shared support schedule for one match."""

    def __init__(self, run):
        """Start with empty tower and timing records for this field."""
        self.run = run
        plan = getattr(run, "plan", None)
        self.schedule = SupportSchedule(plan) if isinstance(plan, Plan) else SupportSchedule()
        self.commander = self.schedule.commander
        self.windsong = self.schedule.windsong
        self.elfy = self.schedule.elfy
        self.towers = []
        self.next_group = defaultdict(float)
        self.casts = defaultdict(int)
        self.observed_peak = {}
        self.first_expires = {}

    def open(self, tower):
        """Select a stored position and inspect the new panel before acting on it."""
        run = self.run
        if run.last_hud.panel:
            run.close_panel()
        run.desktop.click(tower.point)
        # Wait through the opening animation instead of repeatedly clicking
        # a unit. On a confirmed miss, try Ryn's small upward offset once.
        for attempt, delay in enumerate((0.14, 0.16, 0.24, 0.22)):
            run.wait(delay)
            hud = run.observe()
            if hud.panel:
                break
            if hud.feedback or hud.placement_hint:
                return None
            if attempt == 1 and isinstance(run.frame, Image.Image):
                x, y = tower.point
                run.desktop.click((x, y - 3 / run.frame.height))
        else:
            return None
        words = panel_words(run.words)
        unit = run.units[tower.slot]
        named = identify(words)
        if locate(run.frame, "ElyssiaSummons") or (
            named.name and unit.name and named.name.casefold() != unit.name.casefold()
        ):
            run.close_panel()
            return None
        if not unit.name and named.name:
            run.units[tower.slot] = named
        if label(words, "max", "maxed", "max upgrade", "max upgrades"):
            tower.maxed = True
        return hud, words

    def press(self, button, latest=None):
        """Guard a panel interaction against a changed selection or stale button."""
        run = self.run
        point = (button.x, button.y)
        if not hasattr(type(run.desktop), "confirmed_click"):
            run.desktop.click(point)
            return True

        def current(f):
            """Require the hovered action and optional extra conditions to remain valid."""
            return same_action(run.reader, run.frame, f, button) and (
                latest is None or time.monotonic() <= latest
            )

        return run.desktop.confirmed_click(point, current)

    def toggle(self, button, desired):
        """One toggle only. The new state must appear on the same panel."""
        run = self.run
        if not self.press(button):
            return None
        other = "on" if desired == "off" else "off"
        for delay in (0.10, 0.15, 0.26):
            run.wait(delay)
            run.observe()
            if not run.last_hud.panel:
                return None
            fresh = panel_words(run.words)
            if auto_button(fresh, desired) and not auto_button(fresh, other):
                return fresh
        run.note(f"Auto ability {desired} unconfirmed. Waiting before another check")
        return None

    def reserved_ability(self, unit):
        """Keep four-copy switches out of the ordinary one-tower Auto path.

        The older text-only mode can still cast Windsong's named spell.
        It has no equivalent control for Commander or evolved Elfy.
        """
        rotation = unit.rotation
        return bool(rotation) and (rotation != "magic" or getattr(self.run, "visual_mode", False) is True)

    def due(self, tower, now):
        """Decide whether this copy is eligible for another ability check."""
        if self.reserved_ability(self.run.units[tower.slot]):
            return False
        if tower.automatic or tower.ability_check > now:
            return False
        family = self.run.units[tower.slot].support
        return not family or self.next_group[family] <= now

    def ability(self, tower, now):
        """Inspect the available ability and update this tower's next eligible time."""
        run = self.run
        if self.reserved_ability(run.units[tower.slot]):
            return
        tower.ability_check = now + 7
        panel = self.open(tower)
        if not panel:
            return
        _, words = panel
        unit = run.units[tower.slot]
        if not unit.name or any(DANGEROUS.search(w.text) for w in words):
            return
        family = unit.support
        if self.reserved_ability(unit):
            return
        on, off = auto_button(words, "on"), auto_button(words, "off")
        if on and off:
            return
        if not family:
            if on:
                tower.automatic = True
                return
            if off:
                tower.automatic = bool(self.toggle(off, "on"))
                return
        elif on:
            words = self.toggle(on, "off")
            if not words:
                return
        left = cooldown(words)
        if left:
            tower.ability_check = now + left
            return
        action = label(
            words,
            "use ability",
            "activate ability",
            "activate",
            *NAMED_CASTS.get(family, ()),
        )
        if not action:
            return
        if not self.press(action):
            return
        for delay in (0.12, 0.16, 0.24):
            run.wait(delay)
            run.observe()
            refreshed = panel_words(run.words) if run.last_hud.panel else []
            cd = cooldown(refreshed)
            if cd is not None or label(refreshed, "on cooldown", "ability on cooldown"):
                break
        else:
            tower.ability_check = now + 30
            run.note("Ability activation unconfirmed for " + unit.name)
            return
        now = time.monotonic()
        tower.last_cast = now
        tower.ability_check = now + (cd or 60)
        if family:
            count = sum(run.units[t.slot].support == family for t in self.towers)
            self.casts[family] += 1
            # For four closely grouped supports, cast the next pair on expiry
            # of the first effect. Re-anchor to a visible effect timer when available.
            effect_re = rf"\b{family}(?: damage)?(?: buff)?\s*[:+ ]+\s*(\d{{1,3}})\s*%([^%]*)"
            effect = next(
                (m for w in refreshed if (m := re.search(effect_re, w.text, re.I))),
                None,
            )
            remaining = re.search(r"(\d+(?:\.\d+)?)\s*s\b", effect[2]) if effect else None
            if effect and int(effect[1]) <= 100:
                self.observed_peak[family] = max(self.observed_peak.get(family, 0), int(effect[1]))
            if count < 4:
                delay = (cd or 60) / max(1, count)
            elif self.casts[family] % 2:
                duration = float(remaining[1]) if remaining and 1 <= float(remaining[1]) <= 90 else 30
                self.first_expires[family] = now + duration
                delay = min(5, duration / 2)
            else:
                delay = max(0.25, self.first_expires.get(family, now + 25) - now)
            self.next_group[family] = now + delay
            run.note(
                f"{unit.name} cast confirmed"
                + (f" | panel reports {effect[1]}% {family}" if effect else "")
            )

    def upgrade(self, tower, now):
        """In the price-based path, confirm the spend against the observed balance."""
        run = self.run
        if run.phase == "placing" or not run.deployed():
            return
        tower.upgrade_check = now + 4
        panel = self.open(tower)
        if not panel:
            return
        before, words = panel
        if label(words, "max", "maxed", "max upgrade", "max upgrades"):
            tower.maxed = True
            return
        price = upgrade_price(words)
        if not price or price > before.cash:
            return
        run.desktop.upgrade()
        for _ in range(3):
            run.wait(0.3)
            after = run.observe()
            if before.cash - after.cash == price:
                tower.upgrades += 1
                run.note(f"Upgraded {run.units[tower.slot].name or 'card ' + str(tower.slot)} for {price}")
                return
        raise ValueError("Upgrade spend could not be confirmed.")

    def tick(self, allow_upgrade):
        """Choose one due support, upgrade or ordinary ability and then release the panel."""
        now = time.monotonic()
        due = [t for t in self.towers if self.due(t, now)]
        if self.run.visual_mode is True:
            # Ordinary switches are handled on the direct upgrade panel.
            due = [t for t in due if self.run.units[t.slot].support == "magic"]
        # Give time-sensitive support casts precedence. Round-robin ordinary
        # panels so locked abilities and missing buttons do not starve upgrades.
        supports = [t for t in due if self.run.units[t.slot].support]
        upgrades = [t for t in self.towers if allow_upgrade and not t.maxed and t.upgrade_check <= now]
        if supports:
            self.ability(min(supports, key=lambda t: (t.last_cast, t.ability_check)), now)
        elif upgrades and (not due or getattr(self, "last_kind", "") != "upgrade"):
            self.upgrade(min(upgrades, key=lambda t: (t.upgrades, t.upgrade_check)), now)
            self.last_kind = "upgrade"
        elif due:
            self.ability(min(due, key=lambda t: t.ability_check), now)
            self.last_kind = "ability"
        else:
            return False
        if self.run.last_hud.panel:
            self.run.close_panel()
        return True
