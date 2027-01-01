"""Apply one verified Dungeon lineup through Review Units.

The preview owns the list of bans. The Collection supplies names and
levels. A complete plan must exist before replacing even one unit.
Successful substitutions belong to the current Run so a later room can
put the original units back when their elements become legal again.
"""

from random import Random

from aa_cli.config.reserves import Reserve
from aa_cli.config.unit_rules import identity
from aa_cli.desktop.control import MovementHeld, PointerMoved
from aa_cli.desktop.driver import WindowChanged

from .cards import layout
from .collection import Collection, click, settle
from .elements import crossed_slots
from .floor import prompt
from .team import Restrictions, plan_swaps


def same_unit(first, second):
    """Check identity even when a returning reserve earned a level in the previous fight."""
    return first.element == second.element and identity(first.name) == identity(second.name)


def prepare(collection, limits, saved, preferences, rng):
    """Read the whole affected lineup and available reserves without sending equip clicks."""
    restore = {s for s, (original, _) in saved.items() if original.element not in limits.banned}
    affected = sorted(restore.union(limits.slots))
    originals = {s: collection.equipped(s) for s in affected}
    for slot, current in originals.items():
        if slot in saved and not same_unit(saved[slot][1], current):
            raise ValueError(f"Dungeon slot {slot} was changed manually. No further swaps.")
        if slot in limits.slots and current.element not in limits.banned:
            raise ValueError(f"Slot {slot} no longer matches the banned elements.")
    replacements = {}
    for slot in sorted(restore):
        original = saved[slot][0]
        found = collection.locate(Reserve(original.name, original.element), level=original.level)
        collection.park()
        if not found or not same_unit(found[1], original):
            raise ValueError(f"Could not confirm the original slot {slot} for restoration.")
        replacements[slot] = found[1]

    def find(request):
        """A returning original cannot also fill a second slot."""
        unit = collection.find(request)
        if unit and not any(same_unit(unit, u) for u in replacements.values()):
            return unit
        return None

    remaining = Restrictions(limits.banned, tuple(s for s in limits.slots if s not in restore))
    replacements.update(plan_swaps(remaining, preferences, find, rng=rng))
    return tuple((slot, originals[slot], replacements[slot]) for slot in affected)


def apply_changes(collection, changes, saved):
    """Keep a reversible list. On an uncertain click read the slot before undoing it."""
    attempted = []
    try:
        for slot, outgoing, incoming in changes:
            current = collection.equipped(slot)
            if not same_unit(current, outgoing) or current.level != outgoing.level:
                raise ValueError(f"Dungeon team changed before replacing slot {slot}.")
            attempted.append((slot, current, incoming))
            collection.replace(slot, current, incoming)
    except (WindowChanged, PointerMoved, MovementHeld):
        # These also inherit ValueError. After losing the window or
        # pointer we cannot safely inspect, close or undo a pending swap.
        raise
    except ValueError as exc:
        if not attempted:
            raise
        # Only undo changes we can prove on a visible Collection.
        try:
            collection.close_picker()
            for slot, old, new in reversed(attempted):
                current = collection.equipped(slot)
                if same_unit(current, new):
                    collection.replace(slot, current, old)
                elif not same_unit(current, old):
                    raise ValueError(f"Review slot {slot} manually.")
        except (WindowChanged, PointerMoved, MovementHeld):
            raise
        except ValueError as rollback:
            raise ValueError(f"{exc} Could not restore all Dungeon slots. {rollback}") from exc
        raise
    for slot, old, new in attempted:
        original = saved.get(slot, (old, old))[0]
        if same_unit(original, new):
            saved.pop(slot, None)
        else:
            saved[slot] = (original, new)


def review(run, frame, limits):
    """Open the room's own Collection and return to the same Battle confirmation."""
    if not run.plan.dungeon_swaps:
        raise ValueError("Dungeon swaps are disabled. Review the banned slots before starting.")
    at = prompt(frame, run.reader)
    if not at or crossed_slots(frame) != limits.slots:
        raise ValueError("Dungeon preview and Start Battle disagree about the team.")
    collection = Collection(run)

    def same_dialog(f):
        """A different room or crossed slot cancels the pending Review click."""
        fresh = prompt(f, run.reader)
        return bool(fresh and abs(fresh.y - at.y) <= 3 and crossed_slots(f) == limits.slots)

    frame = click(run, at.review, same_dialog, delay=0.54)
    settle(run, frame, collection.visible, "Review Units did not open the Collection.")
    if not hasattr(run, "dungeon_lineup"):
        run.dungeon_lineup = {}
    # The fitted confirmation's pixels vary on every live run. Seeding
    # with the recorded view keeps an offline replay on the same filters.
    seed = frame.crop((0, 0, 80, 80)).tobytes()
    changes = prepare(collection, limits, run.dungeon_lineup, run.plan.reserves, Random(seed))
    apply_changes(collection, changes, run.dungeon_lineup)
    frame = collection.clear(collection.park())
    frame = click(run, layout(frame).close, collection.visible, delay=0.45)
    return settle(
        run, frame, lambda f: prompt(f, run.reader), "Review closed without returning to Start Battle."
    )
