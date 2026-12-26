"""Read special dialogs, shrine choices and stored chest counts.

A chest can be saved until the final boss. After an opening, the room
loop waits for a changed count. A missing number and a verified zero
therefore lead to different decisions.
"""

import re

from aa_cli.config.fixed import normalized
from aa_cli.vision.reading import read_key
from aa_cli.vision.text import key

from .rooms import green, room_depth


def special(words):
    """Only spend clearly labeled Dungeon Hoard. Never buy entry keys."""
    labels = [(key(w.text), w) for w in words if 0.13 < w.x < 0.88 and 0.12 < w.y < 0.90]
    names = {n for n, _ in labels}

    def button(*options):
        """Find an allowed action in the current reward dialog."""
        for option in options:
            hits = [(w.x, w.y) for name, w in labels if name == option]
            if len(hits) == 1:
                return option, hits[0]

    if any(any(t in n for t in ("robux", "gems", "revive", "buykeys", "quitdungeon")) for n in names):
        return None
    if names & {"dungeonshop", "blessingshop"}:
        balances = [int(n[5:]) for n in names if re.fullmatch(r"hoard[0-9]{1,6}", n)]
        offers = []
        if len(balances) == 1:
            for n, w in labels:
                price = re.fullmatch(r"buy([0-9]{1,6})hoard", n)
                if price and 0 < int(price[1]) <= balances[0]:
                    offers.append((int(price[1]), w.x, w.y))
        if offers:
            cost, x, y = min(offers)
            return f"buy {cost} hoard", (x, y)
        return button("leaveshop", "exitshop", "skip", "continue")
    if names & {"shrine", "dungeonshrine", "relicshrine", "dungeonrelic"}:
        if not any(t in n for n in names for t in ("curse", "sacrifice", "cost", "lose")):
            action = button("rarechest", "chest", "claim", "take", "accept")
            if action:
                return action
        return button("decline", "refuse", "skip", "leave")
    if names & {"dungeonrewards", "dungeoncomplete", "dungeoncleared"}:
        return button("claimall", "claim", "returntolobby", "continue")
    if names & {"dungeon", "dungeonrun", "startdungeon"}:
        counts = [int(m[1]) for n in names if (m := re.fullmatch(r"(?:dungeon)?keys?([0-9]{1,4})", n))]
        if len(counts) == 1 and counts[0] > 0:
            return button("usedungeonkey", "usekey", "startdungeon")
    return None


def shrine(frame, reader):
    """Accept a well-supported chest benefit only when no recognized risky effect appears."""
    if (
        read_key(reader, frame, (170, 181, 344, 219), 0.65) != "shrine"
        or read_key(reader, frame, (84, 122, 378, 184), 0.65) != "dungeonrun"
    ):
        return None
    effects = [read_key(reader, frame, (416, y, 593, y + 16), 0.48) for y in (244, 255, 298, 309, 352, 364)]
    # An enemy regeneration curse can prevent clearing later rooms.
    risky = any(t in line for line in effects for t in ("vampir", "regen", "revive"))
    chest = any("chest" in line or "treasure" in line for line in effects)
    if chest and not risky and sum(bool(x) for x in effects) >= 4:
        return "acceptshrine", normalized((464, 411))
    return "denyshrine", normalized((591, 410))


def chest_count(frame, reader, y):
    """Enlarge one inventory count and reject ambiguous or malformed values."""
    crop = frame.crop((376, y - 7, 405, y + 9)).resize((145, 80))
    count = read_key(reader, crop, (0, 0, 145, 80), 0.56)
    if re.fullmatch(r"x?[0-9]{1,2}", count):
        return count
    return None


def chest_inventory(frame, reader):
    """Read the two remaining chest totals together for the final exit check."""
    counts = [chest_count(frame, reader, y) for y in (336, 275)]
    if all(counts):
        return tuple(int(c.lstrip("x")) for c in counts)
    return None


def chests(frame, reader):
    """Save at intermediate checkpoints and open rare then ordinary chests at the boss."""
    if read_key(reader, frame, (155, 178, 355, 219), 0.68) != "openchests":
        return None
    depth = room_depth(frame, reader)
    # Saving keeps earlier chests available for later reward improvements. An unknown depth
    # cannot authorize opening them.
    if depth in (5, 10, 15):
        if green(frame, 482, 408):
            return "savechests", normalized((553, 407))
        return None
    # At the final checkpoint even an unreadable counter must block Finish. A missing digit
    # could still represent a chest.
    if depth != 20:
        return None
    for kind, y in (("rare", 336), ("treasure", 275)):
        count = chest_count(frame, reader, y)
        if count is None:
            return None
        if int(count.lstrip("x")):
            return f"open-{kind}-{count}", normalized((583, y - 17))
    if green(frame, 482, 408):
        return "finishchests", normalized((553, 407))


def chest_progress(previous, current):
    """Require a decrease before another boss chest click."""
    if not previous or not previous.startswith("open-"):
        return True
    if current == "finishchests":
        return True
    if not current.startswith("open-"):
        return False
    _, kind, count = previous.split("-")
    _, new_kind, remaining = current.split("-")
    if kind != new_kind:
        return kind == "rare" and new_kind == "treasure"
    return int(remaining.lstrip("x")) < int(count.lstrip("x"))


def chest_action_ready(run, frame, action):
    """Read both counters before opening a chest or finishing collection."""
    counts = chest_inventory(frame, run.reader)
    if counts is not None:
        rare, normal = counts
        run.room_selection = f"Chests | {rare} rare, {normal} regular"
        if counts != getattr(run, "chest_counts", None):
            run.note(run.room_selection)
        run.chest_counts = counts
    if action.startswith("open-"):
        return counts is not None
    if action == "finishchests":
        return counts == (0, 0)
    # Save is still appropriate when an animation covers the counts.
    return True
