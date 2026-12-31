"""Read the dungeon map and rank the rooms the player can currently select.

The board is the branching map between battles. Depth is the current step
through that map. A room can show several reward icons, so compare them in
the priority order from the plan before using the tie-breaking scores.
These functions only read the frame. run.py rechecks the selected card.
"""

import re

import numpy as np

from aa_cli.config.fixed import normalized, reference_pixel
from aa_cli.config.plan import ROOM_ORDER
from aa_cli.vision.reading import read_key


def board(frame, reader):
    """Recognize the branching room map by its Dungeon Depth heading."""
    return read_key(reader, frame, (290, 182, 408, 201), 0.65) == "dungeondepth"


def panel_heading(frame, reader):
    """Read the upper-left heading shared by the Dungeon menus in an 800 × 600 view.

    During the opening animation the panel can slide up far enough for
    the Open Chests subtitle to occupy the same rectangle as Dungeon Run.
    """
    return read_key(reader, frame, (84, 122, 378, 184), 0.65)


def green(frame, x, y, *, half_width=60):
    """Check the green fill of a likely action button near the given center."""
    area = frame.crop((x - half_width, y - 10, x + half_width, y + 10))
    r, g, b = np.asarray(area.convert("RGB")).transpose(2, 0, 1)
    return ((g > 140) & (r < 130) & (b < 105)).mean() > 0.35


def continue_aligned(frame):
    """Check the top edge of Continue before reading shop rows or chest counts.

    In an 800 × 600 picture the green button starts at y=389. A moving
    panel can still show a readable title while its small prices are ten
    pixels below the expected row. Sample the blank area left of the text,
    away from the cursor, allowing two pixels for window scaling.
    """
    red, g, b = np.asarray(frame.crop((427, 382, 452, 395)).convert("RGB")).transpose(2, 0, 1)
    rows = np.flatnonzero(((g > 140) & (red < 130) & (b < 105)).mean(axis=1) > 0.7)
    return bool(rows.size and abs(382 + rows[0] - 389) <= 2)


ROOM_VALUES = {
    "rarechest": 200,
    "chest": 100,
    "hoard": 8,
    "shop": 150,
    "shrine": 4,
    "relic": 3,
    "boss": 2,
    "curse": -30,
}


ROOM_CENTERS = (245, 322, 400, 477, 555)


def active_card(frame, x):
    """Distinguish an available room from a dimmed card with a readable title."""
    # Locked cards still have legible text, but their rim and art dim.
    rim = np.asarray(frame.crop((x - 32, 310, x + 32, 324)).convert("RGB"))
    tile = np.asarray(frame.crop((x - 29, 331, x + 29, 387)).convert("RGB"))
    return (rim[:, :, 2] > 95).sum() >= 65 and np.median(tile[:, :, 2]) >= 28


def checkpoint_card(frame, x):
    """Green checkpoint cards have a dim blue channel even when unlocked."""
    rim = np.asarray(frame.crop((x - 32, 305, x + 32, 325)).convert("RGB"))
    tile = np.asarray(frame.crop((x - 29, 331, x + 29, 387)).convert("RGB"))
    return (rim[:, :, 1] > 95).sum() >= 60 and np.median(tile[:, :, 1]) >= 35


def boss_frame(frame):
    """Look for both red sides of the single final card in the 800 × 600 board.

    Boss and Open normally share one row. Shop can push the skull into
    the top right and Open into a second row. Sample both vertical edges
    outside the artwork so neither the badges nor their order matters.
    """
    r, g, b = np.asarray(frame.crop((360, 326, 440, 392)).convert("RGB")).transpose(2, 0, 1)
    red = (r > 30) & (g < 20) & (b < 20)
    # The highlighted tile expands a few pixels. Require several red
    # pixels in each side strip on the same rows, away from retry hearts.
    left, right = red[:, :10].sum(axis=1), red[:, -10:].sum(axis=1)
    return bool((np.minimum(left, right) >= 4).mean() >= 0.75)


def rewards(frame, reader, x):
    """Collect the reward types visible on a single room card."""
    found = set()
    for y in (356, 389, 372):
        for center in (x - 16, x + 17) if y != 372 else (x, x - 17, x + 17):
            if y == 372:
                label = frame.crop((center - 17, 366, center + 17, 379)).resize((136, 52))
                name = read_key(reader, label, (0, 0, 136, 52), 0.60)
            else:
                label = frame.crop((center - 16, y - 6, center + 16, y + 6)).resize((160, 60))
                name = read_key(reader, label, (0, 0, 160, 60), 0.48)
            # The retry hearts can cover the CHEST caption. The chest
            # itself has a burgundy body with gold or silver trim.
            r, g, b = np.asarray(
                frame.crop((center - 13, y - 22, center + 13, y - 6)).convert("RGB"), dtype=int
            ).transpose(2, 0, 1)
            body = ((r > 60) & (g < 55) & (b < 60) & (r > g * 1.6)).sum()
            if name in {"chest", "cheat", "chcst"} or body >= 140:
                gold = ((r > 170) & (g > 90) & (b < 65)).sum() > 20
                found.add("rarechest" if gold else "chest")
            elif name in {"curae", "curse"}:
                found.add("curse")
            elif name == "rare":
                found.add("rarechest")
            elif name in ROOM_VALUES:
                found.add(name)
    return found


def room_rank(labels, order=ROOM_ORDER):
    """Build a comparison tuple in the order of the user-selected room priorities."""
    # Compare each priority in order, then use curse and boss weights for ties.
    # Python compares tuples left to right. A room with the first requested reward beats
    # one without it, regardless of their final numeric scores.
    return (*(item in labels for item in order), sum(ROOM_VALUES[label] for label in labels))


def room_choice(frame, reader, order=ROOM_ORDER, *, on_board=None):
    """Handle an already selected room or choose the highest-ranked available card."""
    if on_board is None:
        on_board = board(frame, reader)
    # Roblox puts five full hearts on a selected tile while teleporting.
    # The tile and its rewards still look clickable during that interval.
    if on_board and read_key(reader, frame, (310, 409, 490, 442), 0.55) == "roomselected":
        return None
    for x in (539, 411, 384, 337, 461, 616, 260, 694):
        if green(frame, x, 448) and (
            read_key(reader, frame, (x - 72, 244, x + 74, 275), 0.63) == "dungeonroom"
            or (on_board and read_key(reader, frame, (x - 42, 434, x + 42, 461), 0.65) == "enter")
        ):
            return "enterroom", normalized((x, 448))
        if green(frame, x, 409) and (
            read_key(reader, frame, (x - 72, 284, x + 74, 315), 0.68) == "dungeonroom"
            or (on_board and read_key(reader, frame, (x - 42, 394, x + 42, 424), 0.6) == "enter")
        ):
            return "enterroom", normalized((x, 409))
    # Green checkpoint cards can put OPEN below other rewards.
    # Activating this card leads to the save/open dialog, not a chest spend.
    if on_board:
        # Keep the checkpoint action for existing routes. Selecting the
        # tile reveals Enter. It neither spends a key nor opens inventory.
        if boss_frame(frame):
            if depth_label(frame, reader) == 20:
                return "openchest", normalized((400, 339))
            return None
        for x in ROOM_CENTERS:
            if not checkpoint_card(frame, x):
                continue
            for cx, cy in ((x - 17, 389), (x + 17, 389), (x, 372), (x - 17, 372), (x + 17, 372)):
                box = (cx - 18, cy - 6, cx + 18, cy + 6)
                badge = frame.crop(box).resize((180, 60))
                if read_key(reader, badge, (0, 0, 180, 60), 0.52) == "open":
                    return "openchest", normalized((x, 339))
    if any(read_key(reader, frame, (378, y, 422, y + 16), 0.65) == "open" for y in (365, 366, 367)):
        return "openchest", normalized((400, 339))
    choices = []
    for x in ROOM_CENTERS:
        if not active_card(frame, x):
            continue
        labels = rewards(frame, reader, x)
        if labels:
            score = room_rank(labels, order)
            choices.append((score, x, labels))
    if not choices:
        for x in (322, 477, 400, 245, 555):
            if not active_card(frame, x):
                continue
            tile = np.asarray(frame.crop((x - 32, 329, x + 32, 391)), dtype=int)
            rim = np.asarray(frame.crop((x - 30, 317, x + 30, 322)))
            if (abs(tile - [30, 31, 44]) < 5).all(axis=2).mean() > 0.95 and (
                rim[:, :, 2] > 95
            ).mean() > 0.08:
                return "emptyroom", normalized((x, 341))
    if choices:
        _, x, labels = max(choices)
        # Avoid obscuring the small reward labels with the pointer.
        return "+".join(sorted(labels)), normalized((x, 341))


def room_depth(frame, reader):
    """Read the active battle depth from the title above the field."""
    title = read_key(reader, frame, (155, 15, 650, 50), 0.50)
    match = re.search(r"dungeonroomdepth([0-9]{1,2})(?![0-9])", title)
    return int(match[1]) if match else None


def depth_label(frame, reader):
    """Read the counter once the Dungeon Depth heading has been recognized."""
    label = reader.line(frame, (423, 180, 485, 200), 0.5).replace(" ", "")
    match = re.fullmatch(r"([1-9]|1[0-9]|20)/20", label)
    return int(match[1]) if match else None


def board_depth(frame, reader):
    """Read the same depth from the map between battles."""
    return depth_label(frame, reader) if board(frame, reader) else None


def targets_card(choice, x):
    """Match a card or its preview to a room center in 800 × 600 reference pixels."""
    action, point = choice
    target_x, _ = reference_pixel(point)
    if action == "enterroom":
        # The preview opens beside the room. Its Enter button is
        # about 140 pixels left or right of the card.
        return 130 <= abs(target_x - x) <= 150
    return is_room_card(action) and target_x == x


def has_heart(frame, depth, choice):
    """Look for a filled life on the usable card that owns this action.

    Hearts fill from the left. The first one sits 26 reference pixels
    left of the tile center. The orange difficulty multiplier in a room
    preview can overlap another tile, but has much more green than a heart.
    """
    for x in ROOM_CENTERS:
        if not targets_card(choice, x):
            continue
        if not (
            active_card(frame, x)
            or (depth in (5, 10, 15) and checkpoint_card(frame, x))
            or (depth == 20 and x == 400)
        ):
            continue
        red, g, b = np.asarray(frame.crop((x - 33, 393, x - 18, 406)).convert("RGB")).transpose(2, 0, 1)
        if ((red > 120) & (g < 28) & (b < 28)).sum() >= 28:
            return True
    return False


def retry_allowed(frame, reader, depth, choice=None):
    """Recheck the depth and a remaining heart together on a fresh board."""
    if not depth or board_depth(frame, reader) != depth:
        return False
    if choice is None:
        choice = room_choice(frame, reader, on_board=True)
    return bool(choice and has_heart(frame, depth, choice))


def is_room_card(action):
    """Recognize an open chest, an empty card or a combination like hoard+shop."""
    return action in ("openchest", "emptyroom") or set(action.split("+")) <= ROOM_VALUES.keys()


def enter_margin(frame, point):
    """Find the green space to the left of Enter, in 800 × 600 reference pixels.

    The button is about 136 pixels wide. Keeping the pointer 47 pixels
    left of center leaves the whole label readable. This only locates a
    second hover. The normal room and depth checks still authorize a press.
    """
    x, y = reference_pixel(point)
    if green(frame, x, y) and green(frame, x - 47, y, half_width=13):
        return normalized((x - 47, y))


def same_choice(frame, reader, original, fresh):
    """Check the action again after hovering, allowing a highlighted room to expand.

    Hover can reveal Enter Room or shift the letters, even though the
    same room is still under the pointer. Other controls must keep the
    same action and stay within a small fraction of their previous location.
    """
    if not fresh:
        return False
    action, point = original
    if fresh[0] == "enterroom" and is_room_card(action) and board(frame, reader):
        # A green strip at the original card is independent evidence that
        # this hover opened the room preview. Cast before adding to 8-bit
        # color channels so bright pixels cannot wrap back around to zero.
        x, _ = reference_pixel(point)
        if not targets_card(fresh, x):
            return False
        # The glow extends onto adjacent tiles. Sample only the middle.
        r, g, b = np.asarray(frame.crop((x - 27, 307, x + 27, 316))).transpose(2, 0, 1)
        return bool(((g > 65) & (g > r.astype(int) + 25) & (g > b.astype(int) + 15)).sum() > 35)
    if set(action.split("+")) <= ROOM_VALUES.keys():
        x, _ = reference_pixel(point)
        return (
            set(fresh[0].split("+")) <= ROOM_VALUES.keys() and fresh[1] == point and active_card(frame, x)
        )
    return fresh[0] == action and max(abs(a - b) for a, b in zip(fresh[1], point)) < 0.008
