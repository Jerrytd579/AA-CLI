"""Upgrade towers at the map locations confirmed during placement.

The manager holds one Tower per copy. The slot number identifies the unit
type, while the saved position identifies the individual copy. Opening its
panel enables a fast sequence of clicks on a fixed button. The loop yields
for card votes and timed abilities. A final independent audit may request
another pass over the saved positions.
"""

import os
import re
from collections import Counter
from zipfile import ZipFile

import numpy as np

from aa_cli.config.fixed import SIZE, normalized
from aa_cli.config.plan import Plan
from aa_cli.desktop.driver import WindowChanged
from aa_cli.storage.performance import count
from aa_cli.storage.recording import read_frame, read_manifest
from aa_cli.vision.match_hud import BalanceProbe
from aa_cli.vision.reading import read_key
from aa_cli.vision.results import result_strip_hint
from aa_cli.vision.scene import BALANCE_BOX, balance_changed
from aa_cli.vision.signals import selected_neighbor, tower_close_visible, tower_footer
from aa_cli.vision.text import key

from . import explosion
from .commander import auto_state, enable, switch_offset, switch_state
from .errors import PlacementBlocked
from .recovery import resume_field_window
from .roster import corroborated_title
from .squad import DANGEROUS, Tower, Unit, confirmed_copies, currency_slots, is_income_unit
from .squad import rotation_family as panel_rotation
from .watchdog import FieldWatch

UPGRADE = normalized((210, 382))
CLOSE = normalized((283, 226))

# Gold digits also change on tiny payouts. Once this same copy has shown
# a disabled button repeatedly, briefly group those changes together.
# The first reading and the first check after buying a tier have no delay.
INCOME_CHECKS = (0.0, 0.0, 1.25, 2.5, 3.5)
INCOME_TIMEOUT = 5.0


def restore(run, path):
    """Only reuse the user's own complete placement tape for this camera."""
    from aa_cli.vision.scene import moved

    with ZipFile(path) as z:
        meta = read_manifest(z)
        if meta["level"] != run.level or run.manager.towers:
            raise ValueError("Recording does not match this resumed game.")
        ref = next((e for e in meta["events"] if e["phase"] == "placing" and e["op"] == "capture"), None)
        if not ref:
            raise ValueError("No placement reference in recording.")
        if moved(run.reference, read_frame(z, ref)):
            raise ValueError("Recorded camera differs from this field.")
        points = [
            Tower(
                t["slot"],
                tuple(t["point"]),
                maxed=t.get("maxed") is True,
                automatic=t.get("automatic") is True,
            )
            for t in meta["towers"]
        ]
        expected = dict(run.reported_limits)
        expected.update({s: run.card_counts[s][0] for s in run.commander_targets})
        if (
            Counter(t.slot for t in points) != expected
            or set(expected) != run.capped | run.commander_targets
            or len(set(t.point for t in points)) != len(points)
        ):
            raise ValueError("Recording and current hotbar limits disagree.")
        for tower in points:
            x, y = tower.point
            if not (0.08 <= x <= 0.92 and 0.17 <= y <= 0.80 and not (x > 0.79 and y > 0.71)):
                raise ValueError("Saved position is outside the playfield.")
    run.manager.towers.extend(points)
    run.used.update(t.point for t in points)
    run.note(f"Restored {len(points)} tower positions from the selected recording")


def panel(f):
    """Recognize a selected tower by the colors of multiple controls on its left panel."""
    if f.size != SIZE:
        return False

    r, g, b = np.moveaxis(np.asarray(f.crop((264, 214, 293, 240)).convert("RGB")), 2, 0)
    return bool(((r > 145) & (g < 114) & (b < 140)).sum() >= 145 and tower_footer(f))


def selected_panel(frame):
    """Decide whether the fixed X is safe to use, even on a partly covered panel."""
    return panel(frame) or tower_close_visible(frame)


def upgrade_ready(f):
    """Look for the enabled button fill without depending on a particular price."""
    r, g, b = np.moveaxis(np.asarray(f.crop((160, 371, 258, 391)).convert("RGB")), 2, 0)
    # Roblox highlights ability-unlocking tiers in yellow (Zombie level 1).
    normal = (g > 165) & (b < 120) & ((r < 152) | (r > 200))
    fusion = (r < 95) & (g > 175) & (b > 175)
    # Hover enlarges the label and the pointer covers the button center.
    # Require both a bright top edge and saturated fill around the text.
    red, green, blue = np.asarray(f.crop((154, 369, 264, 392)).convert("RGB"), dtype=int).transpose(2, 0, 1)
    filled = (green > 120) & (green > blue + 35) & ((green > red + 55) | ((red > 200) & (green > 165)))
    # The gold unlock button shades down to amber below its white label.
    gold = (red > 155) & (green > 95) & (red >= green) & (green > blue + 48)
    # Hovering the cyan Ritual unlock enlarges its text across the center.
    cyan = (red < 110) & (green > 135) & (blue > 180) & (blue > red + 95)
    return bool(
        (cyan[:5].mean() > 0.70 and cyan.mean() > 0.36)
        or normal.mean() > 0.30
        or fusion.mean() > 0.30
        or (gold[:5].mean() > 0.70 and gold.mean() > 0.30)
        or (filled[:5].mean() > 0.78 and filled.mean() > 0.39)
    )


def dim_upgrade(frame):
    """Recognize the dark green fill on an unaffordable upgrade.

    A missing, gray or partly drawn button is inconclusive. Require both
    the top stripe and most of the button around the price to be dim green.
    These coordinates use the 800 x 600 game view.
    """
    if getattr(frame, "size", None) != SIZE:
        return False
    red, green, blue = np.moveaxis(
        np.asarray(frame.crop((154, 369, 264, 392)).convert("RGB"), dtype=np.int16), 2, 0
    )
    dark = (green > 26) & (green < 138) & (green > red + 11) & (green > blue + 9)
    return bool(dark[:5].mean() > 0.70 and dark.mean() > 0.46)


def wait_for_income(run, tower, frame, *, bought, farm):
    """Remember one dim panel without blocking other copies, buffs or card votes."""
    streak = 0 if bought else min(tower.dim_streak + 1, 2 if farm else len(INCOME_CHECKS) - 1)
    tower.clear_max()
    tower.dim_streak = streak
    tower.income_wave = getattr(run, "last_wave_number", None)
    now = run.clock()
    probe = getattr(run, "balance_probe", None)
    if streak >= 2 and isinstance(probe, BalanceProbe):
        tower.income_balance = probe.read(frame, run.reader, now, baseline=True)
    tower.income_wait = now + INCOME_TIMEOUT, frame.crop(BALANCE_BOX)


def awaiting_income(run, tower):
    """Wake the first eligible copy on a payout, a new wave or a bounded retry."""
    if tower.income_wait is None:
        return False
    until, previous = tower.income_wait
    now = run.clock()
    wave = getattr(run, "last_wave_number", None)
    next_wave = tower.income_wave is not None and wave is not None and wave != tower.income_wave
    # The initial five-second fallback stays short for farms, new tiers
    # and unreadable digits. A repeatedly dim damage unit can wait up to
    # four extra seconds if we know what balance already failed.
    baseline = tower.income_balance
    deadline = until + (4 if baseline is not None and tower.dim_streak >= 4 else 0)
    if now < deadline and not next_wave and getattr(run.frame, "size", None) == SIZE:
        if now < until - INCOME_TIMEOUT + INCOME_CHECKS[tower.dim_streak]:
            return True
        if not balance_changed(previous, run.frame.crop(BALANCE_BOX)):
            return True
        if baseline is not None:
            current = run.balance_probe.read(run.frame, run.reader, now)
            # A purchase by a different copy also changes the digits. Only
            # wake on growth. Group tiny payouts after several failed visits.
            if current is None:
                if now < until:
                    return True
            elif current <= baseline or (tower.dim_streak >= 3 and current * 10 < baseline * 11):
                return True
    tower.income_wait = None
    tower.income_balance = None
    return False


def maximum(f, reader):
    """Require an explicit Max reading before removing this tower from the upgrade cycle."""
    if not panel(f) or upgrade_ready(f):
        return False
    for box in ((165, 276, 250, 303), (173, 370, 250, 392), (144, 232, 233, 255)):
        label = read_key(reader, f, box, 0.75)
        if label in {"max", "maxed", "upgmax", "upgrademax", "maxupgrade"}:
            return True
    # The last crop is the tier header, independent of the cursor over Max.
    return bool(re.fullmatch(r"upg[0-9]{1,2}max", label))


BASE_PROBES = ((0, 0), (0, -4), (0, 5), (-5, 0), (5, 0), (-4, -5), (4, -5))
UPGRADE_PROBES = BASE_PROBES + ((0, -9), (-9, 0), (9, 0), (0, 9), (-7, 6), (7, 6))


def summer_timer(run, frame):
    """Check for an interrupting card vote only during Summer Hunt."""
    if getattr(run, "level", None) != "Summer Hunt":
        return False
    from aa_cli.modes.summer import timer_visible

    return timer_visible(frame)


def service_ballot(run, frame):
    """Yield the panel to a visible Summer card vote before another input."""
    if not summer_timer(run, frame):
        return False
    from aa_cli.modes.summer import vote

    return vote(run, frame)


def tower_input_clear(run, frame):
    """Interrupt even a fast upgrade burst when the result appears during hover."""
    if getattr(run, "level", None) == "Heaven's Stadium Climb" and result_strip_hint(frame):
        run.check_match_end(frame)
    return not summer_timer(run, frame)


def select_panel(run, tower, *, spending=False, guard=None):
    """Probe around a saved map point to select the intended tower."""
    d = run.desktop
    slot = tower.slot
    run.note(f"Slot {slot} | selecting saved tower")
    probes = UPGRADE_PROBES if spending else BASE_PROBES
    prior_vote = getattr(run, "last_summer_vote", None)
    # Rotate past a wrong neighbor, but return to a point that actually
    # upgraded this unit. A second Max confirmation still uses another point.
    start = (
        tower.upgrade_probe % len(probes) if spending else getattr(tower, "ability_probe", 0) % len(probes)
    )
    ordered = probes[start:] + probes[:start]
    if spending and tower.missed_points:
        # Avoid a point that opened another title. When all useful offsets
        # have been tried, let the next pass revisit the original set.
        fresh = [p for p in ordered if p not in tower.missed_points and p != tower.max_probe]
        if fresh:
            ordered = fresh
        else:
            tower.missed_points.clear()
    for dx, dy in ordered[:3]:
        x, y = tower.point
        if not spending:
            tower.ability_probe = (probes.index((dx, dy)) + 1) % len(probes)
        if spending:
            if (dx, dy) == tower.max_probe:
                continue
            tower.selected_probe = (dx, dy)
            tower.upgrade_probe = (probes.index((dx, dy)) + 1) % len(probes)
        point = (x + dx / 800, y + dy / 600)
        if guard or getattr(run, "level", None) in ("Summer Hunt", "Heaven's Stadium Climb"):
            if not d.confirmed_click(point, guard or (lambda f: tower_input_clear(run, f)), settle=0.018):
                service_ballot(run, d.capture())
                return None
        else:
            d.click(point)
        # Check early, retaining the original 390 ms window for slow panels.
        run.wait(0.15)
        f = d.capture()
        if panel(f):
            if not spending:
                tower.ability_probe = probes.index((dx, dy))
            return f
        run.wait(0.24)
        f = d.capture()
        if panel(f):
            if not spending:
                tower.ability_probe = probes.index((dx, dy))
            return f
        if tower_close_visible(f):
            # A covered X is enough evidence to dismiss the panel, never
            # enough evidence to upgrade. Keep the saved point for later.
            close_selected(run, f)
            return None
        run.observe()
        if getattr(run, "last_summer_vote", None) is not prior_vote:
            # A card ballot closed the panel during the field read. Let
            # the scheduler check the time before probing another tower.
            return None
    if spending:
        # Positions that failed to open any panel can hide all remaining
        # options. Let the next pass recheck older offsets after animation.
        tower.missed_points.clear()
    run.note(f"Slot {slot} | saved tower not visible, retrying later")
    return None


def ability_on_panel(run, tower, frame, name):
    """Handle ordinary Auto controls while leaving coordinated supports to their scheduler."""
    if name in explosion.TITLES:
        explosion.request(tower, name)
        explosion.assign(run, tower, frame)
        return
    if is_income_unit(name) or name == "elfy" or "shadowsorcerer" in name or "ritual" in name:
        return
    if tower.automatic or not panel(frame):
        return
    state = switch_state(run, frame) if run.level == "Heaven's Stadium Climb" else auto_state(frame)
    if not state:
        return
    unit = run.units[tower.slot]
    tower.auto_visible = True
    if unit.rotation:
        return
    if unit.support or not name or Unit(name).support:
        return
    if unit.name and not same_unit(key(unit.name), name):
        return
    if state == "off":
        dy = switch_offset(run, frame)
        words = run.reader(frame.crop((289, 286 + dy, 352, 346 + dy)))
        if any(DANGEROUS.search(w.text) for w in words):
            return
    _, confirmed = enable(run, tower, frame, expected=name)
    run.note(f"Slot {tower.slot} | Auto ability {'on' if confirmed else 'unconfirmed'}")


def ritual_ready(frame, reader):
    """Require both the Ritual form and its specific ability control."""
    return (
        panel(frame)
        and read_key(reader, frame, (10, 228, 139, 249), 0.72) == "shadowsorcererritual"
        and maximum(frame, reader)
        and read_key(reader, frame, (290, 304, 350, 328), 0.75) == "ritual"
    )


def activate_ritual(run, tower):
    """Remember a possible cast even if focus changes between mouse down and up."""

    def ready(frame):
        """Recheck the exact tower and button after hovering."""
        return tower_input_clear(run, frame) and ritual_ready(frame, run.reader)

    try:
        if not run.desktop.confirmed_click(normalized((318, 335)), ready):
            return False
    except WindowChanged as change:
        if change.press_sent:
            # Only the card counter can now tell us whether this copy disappeared.
            run.ritual_sent = True
            run.pending_ritual = tower
        else:
            # The tower had just reached Max. Keep it eligible for the same
            # identity and button checks after the original window returns.
            tower.clear_max()
        raise
    run.ritual_sent = True
    run.note("Shadow Sorcerer | Ritual pressed once")
    replace_ritual(run, tower)
    return True


def ritual_vacancy(run, slot):
    """Read a matching pair of counters from this slot without casting again."""
    from aa_cli.vision.signals import selection_count

    card = next(c for i, c in enumerate(run.initial, 1) if (c.slot or i) == slot)
    known = run.card_counts.get(slot)
    # Ritual animation can swallow the first selection. Repeat selection,
    # never the summon. Later visits need just one pair between upgrades.
    for delay in (0.25,) if run.ritual_check_at else (0.65, 1.2, 2.0, 3.0):
        # A late summon animation must not consume a scheduled support deadline.
        remaining = delay
        while remaining > 0:
            if run.manager.schedule.upcoming(run):
                run.manager.schedule.service(run)
            step = min(0.25, remaining)
            run.wait(step)
            remaining -= step
        if run.manager.schedule.upcoming(run, 1.2):
            run.manager.schedule.service(run)
        run.observe()
        if panel(run.frame) and not close_selected(run, run.frame):
            continue
        run.desktop.click((card.x, card.y))
        run.desktop.aim(run.neutral)
        if hasattr(type(run.desktop), "nudge"):
            run.desktop.nudge()
        run.wait(0.3)
        sample = run.desktop.capture()
        run.check_match_end(sample)
        count = selection_count(sample, run.reader, slot)
        run.wait(0.12)
        fresh = run.desktop.capture()
        run.check_match_end(fresh)
        again = selection_count(fresh, run.reader, slot)
        # Results transfer control immediately. A focus change gets a fresh
        # preview check on resume. Neither should send a blind deselect.
        run.desktop.deselect()
        if getattr(run, "recording", None) is not None:
            run.recording.remember("ritual-counter", fresh, counter=again)
        run.note(f"Ritual | slot {slot} after selection: {count}, {again}")
        if count and again and count != again:
            run.note(f"Ritual | inconsistent card readings {count}, {again}")
            return None
        if (
            count
            and count == again
            and count[0] == run.placed[slot] - 1
            and (not known or known[1] == count[1])
        ):
            return count
    return None


def replace_ritual(run, tower):
    """Transfer responsibility from a possible cast to the regular placement plan.

    Until the two counters agree, the original tower keeps its position.
    Once it is released, an open slot or a deferred retry owns the work.
    Neither a window change nor a delayed receipt can request another cast.
    """
    slot = tower.slot
    run.pending_ritual = tower
    count = ritual_vacancy(run, slot)
    if not count:
        run.ritual_check_at = run.clock() + 10
        run.note("Ritual | vacancy unconfirmed. Retaining the caster and rechecking later")
        return
    run.note(f"Ritual | slot {slot} now {count[0]}/{count[1]}. Replacing caster")
    run.phase = "placing"
    run.manager.towers.remove(tower)
    if getattr(run, "audited_max", None):
        run.audited_max.pop(slot, None)
    run.placed[slot] -= 1
    run.used.discard(tower.point)
    run.ritual_site = (slot, tower.point)
    run.rebuild_coverage()
    run.capped.discard(slot)
    run.planned_done.discard(slot)
    run.card_counts[slot] = count
    run.unverified[slot].clear()
    run.placement_stalls[slot] = 0
    run.pending_ritual = None
    run.ritual_check_at = 0.0
    run.wait(0.2)
    run.finish_placement_pass()
    run.phase = "abilities"
    run.note(f"Ritual | slot {slot} placement pass complete")


def same_unit(expected, actual):
    """Allow a close spelling match while rejecting ambiguous or incompatible names."""
    if expected == actual:
        return True
    family, opened = panel_rotation(expected), panel_rotation(actual)
    if family or opened:
        return family == opened
    if expected in {"zombiorisan", "zombiorison"}:
        return actual == "zombierisen"
    # Allow small OCR errors in long names, but require the complete
    # Ritual identity before using its one-shot summon or retiring it.
    if "shadowsorcerer" in expected or "shadowsorcerer" in actual:
        return False
    from difflib import SequenceMatcher

    return (
        len(expected) >= 7
        and expected[:3] == actual[:3]
        and SequenceMatcher(None, expected, actual).ratio() >= 0.86
    )


def read_identity(reader, frame, expected):
    """Read the panel title and retry a nearby crop if the first reading is unclear."""
    title = reader.line(frame, (10, 228, 139, 249), 0.72)
    if not title or (expected and not same_unit(expected, key(title))):
        for box in ((8, 231, 140, 247), (10, 226, 130, 250)):
            alternate = reader.line(frame, box, 0.60)
            if alternate and (not expected or same_unit(expected, key(alternate))):
                return alternate
    return title


def peer_points(run, tower):
    """Copies in the same slot have the same title. Their selection markers differ."""
    return [t.point for t in run.manager.towers if t is not tower and t.slot == tower.slot]


def wrong_copy(run, tower, frame):
    """Reject positive evidence that a nearby copy owns the opened panel."""
    peers = peer_points(run, tower)
    return bool(peers) and selected_neighbor(frame, tower.point, peers)


def accept_max(run, tower, frame, name, expected):
    """Record Max evidence for one copy. A foreign panel must be closed.

    A first valid reading can still be provisional. Return whether the
    caller may service an ability on this panel. Only tower.maxed retires it.
    """
    slot = tower.slot
    match = expected or name
    if not same_unit(match, key(read_identity(run.reader, frame, match))):
        tower.clear_max()
        run.note(f"Slot {slot} | identity changed before Max. Retrying")
        return False
    peers = peer_points(run, tower)
    if peers and selected_neighbor(frame, tower.point, peers):
        tower.clear_max()
        run.note(f"Slot {slot} | Max belongs to a neighboring copy. Trying another point")
        return False
    if (peers or name == "shadowsorcererritual") and (
        tower.max_probe is None
        or tower.max_probe == tower.selected_probe
        or not same_unit(tower.max_title, name)
    ):
        tower.max_probe = tower.selected_probe
        tower.max_title = name
        run.note(f"Slot {slot} at {tower.point} | rechecking Max from another point")
    else:
        tower.maxed = True
    return True


def upgrade(run, tower, *, retry_summon=True):
    """Visit one confirmed tower and make a bounded burst of verified purchases."""
    if tower.maxed or run.phase == "placing" or not run.placement_pass_done():
        return
    tower.income_wait = None
    slot = tower.slot
    d = run.desktop
    f = select_panel(run, tower, spending=True)
    if f is None or service_ballot(run, f):
        return
    expected = key(run.units[slot].name)
    title = read_identity(run.reader, f, expected)
    name = key(title)
    if name in {"abyssaleel", "abyssaljelly"}:
        close_selected(run, f)
        run.note(f"Slot {slot} | ignored summon {name}")
        if retry_summon and not run.manager.schedule.upcoming(run, 2.5):
            return upgrade(run, tower, retry_summon=False)
        return
    if expected and not same_unit(expected, name):
        count(run, "identity_misses")
        if name and tower.selected_probe is not None:
            if tower.missed_title != name:
                tower.missed_points.clear()
                tower.missed_title = name
            tower.missed_points.add(tower.selected_probe)
            if (
                len(tower.missed_points) == 3
                and not run.manager.schedule.upcoming(run, 2.0)
                and not selected_neighbor(
                    f, tower.point, [t.point for t in run.manager.towers if t is not tower]
                )
                and corroborated_title(run, slot, f, title)
            ):
                # Keep terrain learned from placements. Reopen on the next
                # visit so this disagreement itself never authorizes spending.
                replacement = Unit(title.strip(), run.units[slot].terrain)
                replacement.panel_name = replacement.name
                run.remember_unit(slot, replacement)
                tower.clear_max()
                tower.missed_points.clear()
                count(run, "identity_corrections")
                run.note(f"Slot {slot} | card and three selections confirmed {title}. Reopening")
                close_selected(run, f)
                return
        run.note(
            f"Slot {slot} | expected {expected}, saw {name or 'unreadable'} at {tower.selected_probe}. Trying another point"
        )
        close_selected(run, f)
        return
    rotation = panel_rotation(title)
    if name:
        tower.missed_points.clear()
        tower.missed_title = ""
    if rotation and rotation != run.units[slot].rotation:
        run.note(f"Slot {slot} | opened {title} instead. Withholding upgrades")
        close_selected(run, f)
        return
    if not name:
        run.note(f"Slot {slot} | tower title unreadable. Withholding upgrades")
        close_selected(run, f)
        return
    # An unknown portrait is common for Elyssia. A neighbor can still
    # be identified by a different slot even when its name is misspelled
    # on the small hotbar (for example Zombio versus Zombie).
    if not expected and any(
        s != slot and unit.name and same_unit(key(unit.name), name) for s, unit in run.units.items()
    ):
        run.note(f"Slot {slot} | {name} belongs to another slot. Trying another point")
        close_selected(run, f)
        return
    # Identify the income slots once for this panel. Looking up a tower
    # in the set then costs the same regardless of how many copies exist.
    income = currency_slots(run.units)
    sent = 0
    initial = f
    ready = upgrade_ready(f)
    dim = not ready and dim_upgrade(f)
    if (
        name == expected
        and slot in income
        and not ready
        and not dim
        and not maximum(f, run.reader)
        and sum(not t.maxed and t.slot in income for t in run.manager.towers) == 1
    ):
        # When only one farm remains, watch for affordability without
        # clicking its portrait repeatedly. Yield promptly to buff timers.
        polls = 8 if getattr(run.plan, "economy_first", True) else 2
        for _ in range(polls):
            if run.manager.schedule.upcoming(run, 1.8):
                break
            run.wait(0.24)
            fresh = d.capture()
            if service_ballot(run, fresh) or not panel(fresh):
                return
            f = fresh
            ready = upgrade_ready(f)
            if ready:
                if not same_unit(expected, key(read_identity(run.reader, f, expected))):
                    close_selected(run, f)
                    return
                break
    # A neighbor with the same title can be selected through a crowd. Do
    # not spend on it, or save its dim button as evidence about this copy.
    if (ready or dim or f is not initial) and wrong_copy(run, tower, f):
        tower.clear_max()
        run.note(f"Slot {slot} | selected a neighboring copy. Trying another point")
        close_selected(run, f)
        return
    if ready:
        # A vote or result can appear while a tower panel remains clickable.
        # Ordinary hover checks use pixels only and send no mouse input.
        def can_upgrade(fresh):
            """Check fresh button state and the absence of an interrupting vote at click time."""
            return tower_input_clear(run, fresh) and panel(fresh) and upgrade_ready(fresh)

        counts = run.overview.farm_upgrades if slot in income else run.overview.team_upgrades
        misses = 0
        while sent < 10:
            if run.manager.schedule.upcoming(run, 1.6):
                break
            if not d.confirmed_click(UPGRADE, can_upgrade, settle=0.018):
                run.wait(0.14)
                fresh = d.capture()
                if service_ballot(run, fresh):
                    return
                if not panel(fresh) or maximum(fresh, run.reader) or misses >= 2:
                    break
                # A tier purchase dims the button when funds run out. Verify
                # away from the cursor before ending the burst early.
                if sent and not upgrade_ready(fresh):
                    d.aim((0.54, 0.30))
                    d.nudge()
                    run.wait(0.10)
                    clear = d.capture()
                    if not panel(clear) or not upgrade_ready(clear):
                        break
                misses += 1
                continue
            misses = 0
            sent += 1
            # A vote can interrupt the burst before its final panel read.
            tower.upgrades += 1
            counts[slot] += 1
            run.wait(0.05)
        if sent:
            d.aim((0.54, 0.30))
            d.nudge()
            run.wait(0.18)
            f = d.capture()
            if service_ballot(run, f):
                return
    # A positive dim reading is useful evidence on this exact frame.
    # Reclassify only if the burst or the final-farm poll replaced it.
    if f is not initial:
        dim = panel(f) and dim_upgrade(f) and not upgrade_ready(f)
    if not dim and maximum(f, run.reader):
        if not accept_max(run, tower, f, name, expected):
            close_selected(run, f)
            return
    else:
        # A dim upgrade still confirms a useful click point. Keep it for
        # the next payout. A subsequent Max check will use a second point.
        if dim:
            wait_for_income(run, tower, f, bought=bool(sent), farm=slot in income)
        else:
            tower.clear_max()
        if (sent or dim) and tower.selected_probe in UPGRADE_PROBES:
            tower.upgrade_probe = UPGRADE_PROBES.index(tower.selected_probe)
    deferred = False
    if (
        tower.maxed
        and name == "shadowsorcererritual"
        and not run.ritual_sent
        and not run.manager.schedule.upcoming(run, 2.5)
        and ritual_ready(f, run.reader)
    ):
        if activate_ritual(run, tower):
            return
    if not run.ritual_sent and tower.maxed and name == "shadowsorcererritual":
        tower.maxed = False
    # Reuse a title we already read on a useful visit. This leaves
    # the original identity used for all future checks untouched.
    if name != expected and (sent or tower.maxed):
        run.units[slot].panel_name = title.strip()
    if name in explosion.TITLES and run.manager.schedule.upcoming(run, 3.0):
        explosion.request(tower, name)
    elif not run.units[slot].support and run.manager.schedule.upcoming(run, 1.8):
        deferred = tower.maxed and not tower.automatic and auto_state(f) == "off"
    else:
        ability_on_panel(run, tower, f, name)
    if run.recording is not None:
        run.recording.remember(
            f"direct-{slot}", f, point=tower.point, clicks=sent, maxed=tower.maxed, label=name
        )
    state = "Max" if tower.maxed else "waiting for income" if tower.income_wait else "retry later"
    count(run, "upgrade_visits")
    count(run, "upgrade_clicks", sent)
    if not sent and tower.income_wait:
        count(run, "income_misses")
    run.note(f"Slot {slot} at {tower.point} | {sent} direct upgrade clicks | {state}")
    close_selected(run, f)
    return deferred


def close_selected(run, frame):
    """Try both sides of the X. Return control to the field if one click missed.

    A fresh frame must still show the selection, since the same screen
    location falls inside a Summer card once the panel disappears.
    """
    for point in (CLOSE, normalized((271, 230))):
        visible = selected_panel(frame)
        if visible:
            run.desktop.confirmed_click(point, selected_panel, settle=0.04)
        # Give an animating panel the full 230 ms before another click.
        for delay in (0.16, 0.07) if visible else (0,):
            if delay:
                run.wait(delay)
            run.frame = frame = run.desktop.capture()
            if not selected_panel(frame):
                return True
    # Let the next observation handle results or an expiring ballot.
    # Do not click elsewhere on the field through a lingering selection.
    run.note("Unit panel still visible. Rechecking before the next action")
    return False


def manage(run):
    """Run upgrade passes iteratively, distinguishing a new tower from an incomplete final
    check.
    """
    result = RESUME
    # These markers are internal instructions, compared by identity. RESUME preserves
    # confirmed Max flags after new placements. RECHECK invalidates the flags because the
    # overview found a real upgrade that still needs a direct check.
    resuming = False
    while result is RECHECK or result is RESUME:
        if result is RECHECK:
            for tower in run.manager.towers:
                tower.clear_max()
        try:
            if resuming:
                # A second move can arrive while recapturing the field.
                # Keep it inside the same recovery boundary.
                run.phase = "abilities"
                run.observe()
                resuming = False
            # A window change can interrupt the wait after releasing the
            # caster. At that point the regular plan already owns the slot.
            if open_placements(run):
                run.finish_placement_pass()
            if ritual_due(run):
                replace_ritual(run, run.pending_ritual)
            result = direct_cycle(run, audit_done=result is RECHECK)
        except WindowChanged as change:
            resume_field_window(run, change)
            resuming = True
            result = RESUME
    return result


RECHECK = object()
RESUME = object()


def open_placements(run):
    """An interrupted live placement can still need its first pass, outside the retry queue."""
    return run.visual_mode is True and bool(run.initial) and not run.placement_pass_done()


def placement_pending(run):
    """Include open plan slots as well as intentionally postponed placements."""
    retries = getattr(run, "placement_retries", None)
    return (isinstance(retries, dict) and bool(retries)) or open_placements(run)


def ritual_due(run):
    """Retry only the vacancy check, leaving the support schedule first in line."""
    return (
        isinstance(getattr(run, "pending_ritual", None), Tower)
        and run.clock() >= run.ritual_check_at
        and not run.manager.schedule.upcoming(run, 1.5)
    )


def upgrade_groups(units, plan):
    """Use recognized hotbar identities for the two optional spending priorities."""
    farms = currency_slots(units) if plan.economy_first else set()
    supports = {slot for slot, unit in units.items() if plan.supports_last and unit.rotation}
    return farms, supports


def direct_cycle(run, audit_done):
    """Apply team priorities, sharing input turns with abilities and placement retries."""
    base_plan = run.plan if isinstance(getattr(run, "plan", None), Plan) else Plan()
    plan = base_plan.for_team(run.units)
    farms, supports = upgrade_groups(run.units, plan)
    towers = run.manager.towers
    if not towers and not (run.visual_mode is True and confirmed_copies(run)):
        raise PlacementBlocked("No confirmed map positions in this run. Direct upgrades withheld.")
    run.phase = "abilities"
    run.direct_scan = True
    chain = run.manager.schedule
    chain.register(towers, run.units, note=run.note)
    # A recovered match can bring in saved copies without going through
    # record_tower. Keep existing confirmations when another copy arrives.
    for tower in towers:
        if tower.slot in run.units:
            explosion.request(tower, run.units[tower.slot].name)
    run.note(f"Using {len(towers)} saved positions for direct upgrades")
    run.note(
        f"Upgrade order | income {sorted(farms)} | team "
        f"{sorted(set(run.units) - farms - supports)} | supports last {sorted(supports)}"
    )
    if plan.upgrades:
        run.note(plan.describe().splitlines()[-1])
    dungeon = getattr(run, "level", "") == "Dungeon"
    deferred = []
    stalled = {}
    waiting = {}
    retry_ready = False
    # Take a fresh snapshot each pass. A placement retry or Ritual can
    # add a new level-zero copy while the previous pass is running.
    while pending := [t for t in towers if not t.maxed]:
        if plan.upgrades:
            pending.sort(key=lambda t: plan.rank(t.slot))
        # Choose the spending group BEFORE applying the retry timer.
        # A waiting CEO or Bulby is still unfinished. Save the next
        # payout for it while continuing to handle votes and abilities.
        income = [t for t in pending if t.slot in farms]
        ordinary = [t for t in pending if t.slot not in supports]
        # In short Dungeon rooms cheap upgrades can consume every payout
        # before a carry can afford its next tier. Give one copy a bounded
        # saving window, then allow the team through if it stalls.
        if not income:
            if plan.focus:
                # Yield a full pass after a stall. Skipping only the first
                # stuck copy could otherwise starve it indefinitely.
                target = next(
                    (t for t in ordinary if t.slot not in farms and t.slot in plan.upgrades), None
                )
                if target and stalled.get(id(target), 0) < 12:
                    ordinary = [target]
            elif dungeon and not plan.upgrades:
                carry = next(
                    (
                        t
                        for t in ordinary
                        if key(run.units[t.slot].name).startswith("elyss")
                        and waiting.get(id(t), 0) <= run.clock()
                        and stalled.get(id(t), 0) < 12
                    ),
                    None,
                )
                if carry is not None:
                    ordinary = [carry]
        waiting_for_income = False
        observed = None
        for tower in income or ordinary or pending:
            if tower.maxed:
                continue
            # A row of unaffordable towers can share one fresh field
            # observation. Any intervening input consumes that picture.
            obs = run.observe() if observed is None else observed
            observed = None
            if obs.panel:
                run.close_panel()
                continue
            if not obs.placement_hint and chain.service(run):
                continue
            if getattr(run, "hordes", False) is True and run.try_hordes(obs):
                continue
            if explosion.service(run, obs):
                continue
            if not obs.placement_hint and not obs.feedback:
                if ritual_due(run):
                    return RESUME
                # Give upgrades the first turn and at least one visit
                # between short searches for an unfinished placement.
                if retry_ready and placement_pending(run) and run.retry_placement():
                    retry_ready = False
                    # A clearer hotbar can identify a late farm. Rebuild
                    # the groups before the next upgrade gets a turn.
                    plan = base_plan.for_team(run.units)
                    farms, supports = upgrade_groups(run.units, plan)
                    break
                if chain.upcoming(run, 1.6):
                    run.wait(0.04)
                    break
                if waiting.get(id(tower), 0) > run.clock():
                    observed = obs
                    continue
                if awaiting_income(run, tower):
                    waiting_for_income = True
                    observed = obs
                    continue
                before = (tower.maxed, tower.automatic, tower.upgrades, tower.max_probe)
                if upgrade(run, tower):
                    deferred.append(tower)
                if isinstance(getattr(run, "field_watch", None), FieldWatch):
                    run.field_watch.upgrade_visit(run, tower, before[3])
                retry_ready = True
                # Several copies can share the same slot. Track stalls by object identity
                # so an obscured copy cannot delay every other copy.
                identity = id(tower)
                if tower.maxed or before != (tower.maxed, tower.automatic, tower.upgrades, tower.max_probe):
                    stalled.pop(identity, None)
                else:
                    stalled[identity] = stalled.get(identity, 0) + 1
                    if tower.income_wait is not None:
                        # A real payout may arrive during the ordinary
                        # three-second cooldown for an unreadable panel.
                        waiting_for_income = True
                    elif stalled[identity] >= 3:
                        waiting[identity] = run.clock() + 3
                        if stalled[identity] == 3 or stalled[identity] % 10 == 0:
                            run.note(
                                f"Slot {tower.slot} at {tower.point} | Max unconfirmed. Retrying in 3s"
                            )
        if all(t.maxed for t in pending):
            continue
        if chain.upcoming(run, 1.5):
            continue
        if not income and all(
            t.maxed or t.slot not in run.units or not run.units[t.slot].support for t in towers
        ):
            run.direct_scan = False
            run.observe()
            run.manager.tick(False)
            run.direct_scan = True
        run.wait(0.20 if waiting_for_income else 0.45)
    # A Max tower whose switch yielded to a deadline needs only the switch.
    for tower in deferred:
        run.observe()
        chain.service(run)
        frame = select_panel(run, tower)
        if frame is not None:
            name = read_key(run.reader, frame, (10, 228, 139, 249), 0.72)
            ability_on_panel(run, tower, frame, name)
            close_selected(run, frame)
    run.direct_scan = False
    post_max_abilities = os.environ.get("AA_POST_MAX_ABILITIES") == "1"
    # An ability may have replaced its tower during the final visits.
    # Send that new copy back through the same priority rules.
    if any(not t.maxed for t in towers):
        return RESUME
    close_selected(run, run.desktop.capture())
    if isinstance(getattr(run, "pending_ritual", None), Tower):
        run.note("Ritual | awaiting a confirmed vacancy before the final Max check")
        return watch_match(run, post_max_abilities)
    if open_placements(run):
        return RESUME
    missing = confirmed_copies(run) - Counter(t.slot for t in towers)
    if placement_pending(run) and not missing:
        run.note("Saved towers at Max. Continuing placement until the counters are full")
        return watch_match(run, post_max_abilities)
    if missing:
        run.note(f"Recovering copies without saved positions | {dict(missing)}")
    if run.visual_mode is True and not audit_done:
        from .audit import verify

        result = verify(run)
        if missing and result is not True:
            run.note("Untracked copies still need a final check. Keeping confirmed Max positions")
            return watch_match(run, post_max_abilities, recheck=True)
        if result is False:
            run.note("Overview found an outstanding upgrade. Returning to saved positions")
            # The outer loop owns this single follow-up pass.
            return RECHECK
        if result is None:
            # All copies have saved positions with their own Max evidence.
            # Unreadable rows are not a reason to erase those observations.
            run.note("Overview count unavailable. Keeping individually confirmed Max positions")
    if audit_done:
        run.note("Direct recheck finished. Independent Max count unconfirmed")
        # After a disputed upgrade has been checked directly, only a copy
        # with no map position needs a timed return to the drawer.
        return watch_match(
            run,
            post_max_abilities,
            recheck=bool(missing),
            verified=not missing and not placement_pending(run),
        )
    if placement_pending(run):
        run.note("Existing units verified at Max. Continuing placement")
        return watch_match(run, post_max_abilities)
    run.mark_setup("All recorded towers maxed")
    run.note(f"All {len(towers) + sum(missing.values())} towers at Max. Upgrades complete.")
    return watch_match(run, post_max_abilities, verified=True)


def watch_match(run, abilities, *, recheck=False, verified=False):
    """Keep checking results and outstanding work after ordinary upgrade clicks stop."""
    retry_at = run.clock() + 20 if recheck else None
    run.next_idle_jump = None
    while True:
        if run.visual_mode is True and not abilities:
            run.direct_scan = run.manager.schedule.upcoming(run, 2.5)
        try:
            obs = run.observe()
        except WindowChanged as exc:
            resume_field_window(run, exc)
            continue
        if run.visual_mode is True and (obs.panel or panel(run.frame)):
            run.close_panel()
            continue
        if not obs.panel and not obs.placement_hint and run.manager.schedule.service(run):
            continue
        if getattr(run, "hordes", False) is True and run.try_hordes(obs):
            continue
        if not obs.panel and not obs.placement_hint and not obs.feedback and ritual_due(run):
            return RESUME
        if explosion.service(run, obs):
            continue
        if (
            retry_at is not None
            and run.clock() >= retry_at
            and not obs.panel
            and not obs.placement_hint
            and not run.manager.schedule.upcoming(run, 3)
        ):
            run.note("Rechecking outstanding Max evidence")
            return RESUME
        if (
            placement_pending(run)
            and not obs.panel
            and not obs.placement_hint
            and not obs.feedback
            and run.retry_placement(continuous=not recheck)
        ):
            if not placement_pending(run) or any(not t.maxed for t in run.manager.towers):
                return RESUME
            continue
        if abilities:
            run.manager.tick(False)
        if verified and run.standard_play is True and run.jump_due(obs):
            continue
        run.wait(0.4)
