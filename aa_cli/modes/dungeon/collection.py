"""Use the lobby Collection to find and equip verified Dungeon reserves.

All coordinates in this module are reference pixels on the 800 x 600 view.
The top row contains equipped units even when filters dim them. Right-clicking
one of those would remove it, so only accept a reserve below all six ticks.
"""

import re

import numpy as np

from aa_cli.config.fixed import normalized
from aa_cli.config.reserves import ELEMENTS, Reserve
from aa_cli.config.unit_rules import identity
from aa_cli.navigation.results import capture
from aa_cli.vision.reading import is_reference_frame, read_key
from aa_cli.vision.signals import invitation, player_profile, visible_cards

from .cards import COMPACT, candidates, hover_card, layout
from .elements import crossed_slots, element_at, slot_element
from .team import Candidate

UNITS = (35, 230)
PICKER = (213, 288, 363, 438, 513, 587)


def collection(frame, reader):
    """Use the fixed title. A partial opening animation does not count."""
    if not is_reference_frame(frame):
        return False
    title = (164, 171, 303, 196) if layout(frame) is COMPACT else (156, 156, 292, 184)
    return read_key(reader, frame, title, 0.7) == "collection"


def picker(frame, reader):
    """Verify the full swap prompt. The Collection title also stays visible behind it."""
    return "equippedunittoreplace" in read_key(reader, frame, (181, 237, 620, 271), 0.65)


def pinned_team(frame):
    """Six green check marks at the top prove a full team and the correct scroll depth."""
    grid = layout(frame)
    row = np.asarray(
        frame.crop((0, grid.equipped - 41, 640, grid.equipped - 21)).convert("RGB"), dtype=np.int16
    )
    r, g, b = row.transpose(2, 0, 1)
    checks = (g > 120) & (r < 215) & (b < 145) & (g > r + 30)
    return all(checks[:, x + 20 : x + 37].sum() >= 35 for x in grid.columns)


def full_team(frame):
    """A ban stripe can cover the printed level. Only count proven strikes for missing cards."""
    present = {card.slot for card in visible_cards(frame)}
    if len(present) == 6:
        return True
    return len(present.union(crossed_slots(frame))) == 6


def scrolled(frame):
    """Only a displaced gold thumb in the Collection gutter permits a wheel tick."""
    grid = layout(frame)
    x, y = grid.gutter, grid.equipped - 39
    r, g, b = np.asarray(frame.crop((x, y, x + 8, 444))).transpose(2, 0, 1)
    gold = (r > 165) & (g > 130) & (b < 90)
    return gold[:6].sum() < 5 and gold[7:].sum() > 18


def filter_open(frame, reader):
    """Match the filter title even if recognition loses the thin n in Units."""
    title = (678, 249, 762, 273) if layout(frame) is COMPACT else (681, 245, 762, 264)
    return read_key(reader, frame, title, 0.56) in ("filterunits", "filteruits")


def active_filters(frame):
    """Read the seven buttons separately. Inactive icons are dim even on a bright map."""
    grid = layout(frame)
    return frozenset(
        name
        for name, (x, y) in zip(ELEMENTS, map(grid.button, range(len(ELEMENTS))), strict=True)
        if np.asarray(frame.crop((x - 8, y - 8, x + 8, y + 8))).max(axis=2).mean() > 119
    )


def can_clear(frame):
    """A yellow Clear button also catches primary and offscreen filters."""
    x, y = layout(frame).clear
    r, g, b = np.asarray(frame.crop((x - 29, y - 9, x + 29, y + 9))).transpose(2, 0, 1)
    return ((r > 160) & (g > 120) & (b < 105)).sum() > 340


def has_query(frame):
    """A black circular X replaces the placeholder at the right of a populated search."""
    x, y = layout(frame).clear_search
    badge = np.asarray(frame.crop((x - 6, y - 6, x + 6, y + 6)))
    return (badge.max(axis=2) < 100).sum() > 39


def search_word(name):
    """Send one alphabetic word, then check the entire title including its evolution."""
    words = re.findall("[A-Za-z]{2,}", name.partition("(")[0])
    # A narrow panel can lose the space between words. A short prefix
    # still finds the row. The full title is verified separately.
    return max(words, key=len, default="")[:6].lower()


def observe(run, delay=0.0):
    """Read fresh pixels after a transition and remove only verified overlays."""
    if delay:
        run.wait(delay)
    return clear_overlays(run, capture(run))


def clear_overlays(run, frame):
    """Reuse the current picture if nothing covers a Dungeon control."""
    run.frame = frame
    for attempt in range(1, 4):
        close = invitation(frame)
        if not close:
            break
        frame = run.frame = run.dismiss_invitation(frame, close, attempt)
    if invitation(frame):
        raise ValueError("Invitation still covers the Dungeon controls.")
    return run.clear_profile(frame) if player_profile(frame, run.reader) else frame


def settle(run, frame, ready, message, *, reads=6):
    """Wait for the result of one input without toggling the same control twice."""
    for attempt in range(reads):
        if attempt:
            frame = observe(run, 0.16)
        if ready(frame):
            return frame
    raise ValueError(message)


def click(run, point, confirm, *, right=False, delay=0.2):
    """Check the same control after moving there. A stale image cannot authorize input."""
    if not run.desktop.confirmed_click(
        normalized(point), lambda f: not invitation(f) and confirm(f), right=right
    ):
        raise ValueError("Dungeon controls changed before the click. Recheck the visible menu.")
    return observe(run, delay)


class Collection:
    """Open one Collection session and keep searches separate from equip actions."""

    def __init__(self, run):
        """Use the same game reader, action lock and pause/stop checks as combat."""
        self.run = run
        self.reader = run.reader

    def visible(self, frame):
        """Only the normal list accepts search, filter and reserve inputs."""
        return collection(frame, self.reader) and not picker(frame, self.reader)

    def top(self, frame):
        """Return to the pinned row after a filter or a previous manual scroll."""
        if not self.visible(frame):
            raise ValueError("Collection is not ready for Dungeon reserves.")
        # A panel covering a tick must never turn a list scroll into a camera
        # zoom. Only move one notch while the gold scroll thumb is below the top.
        for _ in range(24):
            if pinned_team(frame) or not scrolled(frame):
                break
            if not self.run.desktop.confirmed_menu_tick(
                normalized((402, 371)), 1, lambda f: self.visible(f) and scrolled(f) and not invitation(f)
            ):
                break
            self.run.desktop.aim(normalized((377, 209)))
            self.run.desktop.nudge()
            frame = observe(self.run, 0.21)
        # Animated portraits may briefly cover a level label or check mark
        # when the results repopulate. Retry the read without clicking again.
        for attempt in range(3):
            if attempt:
                frame = observe(self.run, 0.18)
            if self.visible(frame) and pinned_team(frame) and full_team(frame):
                return frame
        raise ValueError("Need six equipped units and a visible reserve row. Team changes withheld.")

    def clear(self, frame):
        """Reset both name and damage filters, including filters left by a previous run."""
        run = self.run
        if not self.visible(frame):
            raise ValueError("Open the Collection before selecting a Dungeon substitute.")
        grid = layout(frame)
        if not filter_open(frame, self.reader):
            frame = click(run, grid.funnel, self.visible, delay=0.35)
            frame = settle(
                run,
                frame,
                lambda f: filter_open(f, self.reader),
                "Could not verify the Secondary Damage filters.",
            )
        if has_query(frame):
            frame = click(run, grid.clear_search, lambda f: self.visible(f) and has_query(f))
            frame = settle(run, frame, lambda f: not has_query(f), "Collection search did not clear.")
        if can_clear(frame):
            frame = click(run, grid.clear, lambda f: self.visible(f) and can_clear(f))
        frame = settle(
            run,
            frame,
            lambda f: not (has_query(f) or active_filters(f) or can_clear(f)),
            "Collection filters did not clear.",
        )
        return self.top(frame)

    def search(self, request):
        """Narrow results with an optional element and name. Never send Enter."""
        run = self.run
        frame = self.clear(observe(run))
        grid = layout(frame)
        if request.element:
            frame = click(
                run,
                grid.button(ELEMENTS.index(request.element)),
                lambda f: self.visible(f) and filter_open(f, self.reader) and not can_clear(f),
            )
            frame = settle(
                run,
                frame,
                lambda f: active_filters(f) == {request.element} and can_clear(f),
                "Collection did not apply the requested element.",
            )
        word = search_word(request.name)
        if word:
            click(run, grid.search, lambda f: self.visible(f) and not has_query(f), delay=0.08)
            run.desktop.portal_search(word)
            frame = observe(run, 0.22)
            frame = settle(run, frame, has_query, "Collection search did not accept the unit name.")
            # Blank menu space can pass clicks through to a player behind
            # it. Right-clicking the chosen reserve will release text focus.
        return self.top(frame)

    def park(self):
        """Hide any hover panel without clicking through to a player in the lobby."""
        self.run.desktop.aim(normalized((377, 209)))
        self.run.desktop.nudge()
        return observe(self.run, 0.12)

    def inspect(self, x, y, element):
        """Read a card under the pointer, waiting once for a late tooltip."""
        run = self.run
        run.desktop.aim(normalized((x, y)))
        run.desktop.nudge()
        for delay in (0.18, 0.21):
            frame = observe(run, delay)
            unit = hover_card(frame, self.reader, x, y, element)
            if unit and self.visible(frame):
                return unit
        return None

    def equipped(self, slot):
        """Confirm the title and element in a full, unfiltered pinned team row."""
        frame = self.clear(self.park())
        grid = layout(frame)
        x = grid.columns[slot - 1]
        for attempt in range(4):
            if attempt:
                frame = observe(self.run, 0.15)
            kind = element_at(frame, x + 23, grid.equipped - 2)
            if kind and kind == slot_element(frame, slot, dim=True):
                unit = self.inspect(x, grid.equipped, kind)
                self.park()
                if unit:
                    return unit
        raise ValueError(f"Could not confirm the equipped unit in slot {slot}.")

    def locate(self, request, *, level=None):
        """Find a matching reserve. Prefer the highest visible level, then left to right."""
        frame = self.search(request)
        for printed, x, element in candidates(frame, self.reader, request.element):
            if level and printed and printed != level:
                continue
            unit = self.inspect(x, layout(frame).reserve, element)
            if (
                unit
                and (not printed or unit.level == printed)
                and (not level or unit.level == level)
                and (not request.name or identity(unit.name) == identity(request.name))
            ):
                return (x, layout(frame).reserve), unit
        return None

    def find(self, request):
        """Preflight one preference or one random type. Never change the team here."""
        result = self.locate(request)
        self.park()
        return result[1] if result else None

    def close_picker(self):
        """Close a still-open replacement prompt before checking for a partial swap."""
        frame = observe(self.run)
        if picker(frame, self.reader):
            frame = click(self.run, (629, 226), lambda f: picker(f, self.reader), delay=0.42)
        settle(self.run, frame, self.visible, "Collection is covered. Check the equipped slots.")

    def replace(self, slot, outgoing: Candidate, incoming: Candidate):
        """Right-click a reserve, check the picker, replace one slot and prove the result."""
        run = self.run
        request = Reserve(incoming.name, incoming.element)
        result = self.locate(request, level=incoming.level)
        if result is None:
            raise ValueError(f"Lost sight of {incoming.name}. No replacement click sent.")
        point, selected = result

        def still_selected(frame):
            """Hover tints the symbol, so verify the selected filter and the large title."""
            return (
                self.visible(frame)
                and pinned_team(frame)
                and active_filters(frame) == {incoming.element}
                and hover_card(frame, self.reader, *point, incoming.element) == selected
            )

        run.note(f"Dungeon | right-click {incoming.name} Lv.{incoming.level} ({incoming.element})")
        frame = click(run, point, still_selected, right=True, delay=0.34)
        if not picker(frame, self.reader):
            frame = observe(run, 0.27)
        if not picker(frame, self.reader):
            raise ValueError("Replace prompt missing. No slot selected.")

        # The dark prompt is also drawn above the pinned row. Only a
        # matching hotbar and a fresh prompt authorize this one left click.
        def same_target(f):
            """Do not reapply a swap that already succeeded during a delayed refresh."""
            return (
                picker(f, self.reader)
                and slot_element(f, slot, dim=True) == outgoing.element
                and full_team(f)
            )

        for _ in range(4):
            if same_target(frame):
                break
            frame = observe(run, 0.15)
        frame = click(run, (PICKER[slot - 1], 323), same_target, delay=0.41)
        if picker(frame, self.reader):
            raise ValueError(f"Replacement of slot {slot} did not close the prompt.")
        actual = self.equipped(slot)
        if (
            actual.level != incoming.level
            or actual.element != incoming.element
            or identity(actual.name) != identity(incoming.name)
        ):
            raise ValueError(f"Could not verify {incoming.name} in slot {slot}. Battle withheld.")
        run.note(f"Dungeon | verified slot {slot} | {outgoing.name} → {actual.name} ({actual.element})")
        return actual
