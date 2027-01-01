"""Read a three-floor Dungeon map before choosing any action.

All points use the 800 by 600 reference image. The map scrolls behind
the two bottom buttons. Their position also tells us how far down the
game has drawn the panel on this particular window.
"""

import re
from dataclasses import dataclass

import numpy as np

from aa_cli.config.fixed import normalized
from aa_cli.vision.reading import is_reference_frame, read_key, supports_lines
from aa_cli.vision.signals import confirmed_lobby, minimap_frame

from .elements import crossed_slots, restrictions
from .team import Restrictions


def lobby_row(frame):
    """Find the cyan Treasure Book and purple Room Atlas flanking the lobby action."""
    if not is_reference_frame(frame):
        return False
    r, g, b = frame.getpixel((259, 443))[:3]
    if r > 100 or min(g, b) < 175:
        return False
    r, g, b = frame.getpixel((467, 443))[:3]
    return r > 124 and g < 168 and b > 195


def lobby_entry(frame, reader):
    """Require the lobby, two flanking labels and a consistent center button.

    This layout has another button for the Depths above the row. Only
    green Enter Dungeon requests a Run Key. Yellow Resume never does.
    The caller also checks this same row just before pressing.
    """
    if minimap_frame(frame) or not supports_lines(reader):
        return None
    # The wide lobby prints Profile where the compact view shows Areas.
    # Keep that exception local to this exact three-button menu.
    if not confirmed_lobby(frame, reader) and (
        read_key(reader, frame, (7, 386, 52, 408), 0.6) != "dungeon"
        or read_key(reader, frame, (745, 474, 792, 495), 0.6) != "profile"
    ):
        return None
    if (
        read_key(reader, frame, (242, 444, 346, 466), 0.59) != "treasurebook"
        or read_key(reader, frame, (454, 444, 556, 466), 0.59) != "roomatlas"
    ):
        return None
    name = read_key(reader, frame, (345, 444, 455, 466), 0.59)
    r, g, b = frame.getpixel((365, 443))[:3]
    if g < 165 or b > 80:
        return None
    point = normalized((400, 468))
    if r > 198 and name == "resumedungeon":
        return "resumedungeon", point
    if r < 121 and name == "enterdungeon":
        return "startdungeon", point
    return None


def field_floor(frame, reader):
    """Recognize the left Dungeon map at the vote and during combat.

    The right-hand Inventory label belonged to the old Dungeon. The word
    Floor by itself can also appear in the Stadium, so check View Dungeon
    and the battle minimap before handing control to the combat worker.
    """
    if not is_reference_frame(frame) or not supports_lines(reader) or not minimap_frame(frame):
        return None
    if read_key(reader, frame, (51, 454, 146, 481), 0.58) != "viewdungeon":
        return None
    label = read_key(reader, frame, (82, 216, 146, 238), 0.53)
    match = re.fullmatch(r"fl[o0][o0]r([123])", label)
    return int(match[1]) if match else None


@dataclass(frozen=True)
class Floor:
    """A visible normal floor and the height of its Menu button in pixels."""

    number: int
    menu: int

    @property
    def center(self):
        """Center the generated map before measuring its zoom."""
        return (453, self.menu - 39)

    @property
    def zoom_out(self):
        """The minus button sits to the left of plus and Center on the same row."""
        return (409, self.menu - 39)

    @property
    def middle(self):
        """Midpoint of the map viewport after Center, distinct from the selected tile."""
        return (330, self.menu - 142)


def floor(frame, reader):
    """Require the paired controls and a normal Floor n/3 label. Never click End Dungeon."""
    if not is_reference_frame(frame) or not supports_lines(reader):
        return None
    r, g, b = np.asarray(frame.crop((293, 392, 507, 463))).transpose(2, 0, 1)
    red = (r[:, :100] > 165) & (g[:, :100] < 72) & (b[:, :100] < 75)
    gold = (r[:, 116:] > 205) & (g[:, 116:] > 144) & (b[:, 116:] < 105)
    rows = np.flatnonzero((red.sum(axis=1) > 47) & (gold.sum(axis=1) > 50))
    if len(rows) < 7:
        return None
    y = 392 + int(rows[0]) + 15
    if not 412 <= y <= 450 or read_key(reader, frame, (294, y - 18, 396, y + 18), 0.65) != "enddungeon":
        return None
    label = read_key(reader, frame, (156, y - 284, 260, y - 263), 0.55)
    match = re.fullmatch(r"fl[o0][o0]r([123])3", label)
    return Floor(int(match[1]), y) if match else None


def coins(frame, reader, board):
    """Read only the rightmost count. The key and chest counts slide as this grows."""
    y = board.menu - 274
    for x in (612, 604, 598):
        text = reader.line(frame, (x, y - 8, 645, y + 10), 0.68).replace(",", "").strip()
        if re.fullmatch("[1-9][0-9]{1,4}", text):
            return int(text)
    return None


@dataclass(frozen=True)
class Preview:
    """The selected room, its stage and the action the game currently offers."""

    board: Floor
    room: str
    stage: str
    action: str
    point: tuple[int, int]
    limits: Restrictions = Restrictions()


ROOMS = {
    "battleroom": "battle",
    "cursedroom": "cursed",
    "treasureroom": "treasure",
    "forge": "forge",
    "floorboss": "boss",
    "vault": "vault",
    "lotusgarden": "lotus",
    "shop": "shop",
    "shrine": "shrine",
    "starroom": "star",
    "crossroads": "crossroads",
    "secretroom": "secret",
}


def preview(frame, reader, board):
    """Read a playable preview. A locked Forge also lists bans but has no Battle button."""
    if not board:
        return None
    y = board.menu
    for action, offset in (("battle", 63), ("enter", 85), ("reveal", 88)):
        cy = y - offset
        # The pointer hovers over the blank left margin. Check the fill on
        # the opposite side and require the complete label in the middle.
        r, g, b = np.asarray(frame.crop((590, cy - 9, 604, cy + 9))).transpose(2, 0, 1)
        fill = (
            (r > 174) & (g > 50) & (g < 180) & (b < 77)
            if action == "battle"
            else (r < 120) & (g > 129) & (b < 92)
        )
        if fill.mean() < 0.61 or read_key(reader, frame, (526, cy - 12, 600, cy + 12), 0.61) != action:
            continue
        fight = action == "battle"
        top = y - 228 if fight else y - 205
        title = read_key(reader, frame, (491, top - (10 if fight else 15), 632, top + 13), 0.56)
        room = ROOMS.get(title)
        if not room:
            return None
        stage = read_key(reader, frame, (491, top + 12, 632, top + 39), 0.56) if fight else ""
        if fight and not stage:
            return None
        rules = restrictions(frame, reader) if fight else Restrictions()
        return Preview(board, room, stage, action, (525, cy), rules)
    return None


@dataclass(frozen=True)
class Prompt:
    """The confirm and review controls move together when the popup changes height."""

    y: int

    @property
    def battle(self):
        """Aim inside the shrinking button, off its label."""
        return (272, self.y)

    @property
    def review(self):
        """Review never launches a fight or modifies a slot by itself."""
        return (475, self.y + 8)


def prompt(frame, reader):
    """Recognize both buttons and the title before treating this as a confirmation."""
    if not is_reference_frame(frame) or not supports_lines(reader):
        return None
    r, g, b = np.asarray(frame.crop((248, 292, 551, 445))).transpose(2, 0, 1)
    green = (g[:, :145] > 125) & (r[:, :145] < 147) & (b[:, :145] < 124)
    blue = (g[:, 161:] > 99) & (r[:, 161:] < 113) & (b[:, 161:] > 172)
    rows = np.flatnonzero((green.sum(axis=1) > 48) & (blue.sum(axis=1) > 44))
    if len(rows) < 10:
        return None
    y = 292 + round((int(rows[0]) + int(rows[-1])) / 2)
    if (
        read_key(reader, frame, (245, y - 24, 397, y + 24), 0.57) == "battle"
        and read_key(reader, frame, (406, y - 21, 552, y + 22), 0.55) == "reviewunits"
        and read_key(reader, frame, (277, 575 - y, 526, 618 - y), 0.6) == "startbattle"
    ):
        return Prompt(y)
    return None


def ready(frame, reader, expected):
    """The displayed boosts alone require no substitutions."""
    seen = prompt(frame, reader)
    return bool(seen and abs(seen.y - expected.y) <= 3 and not crossed_slots(frame))


@dataclass(frozen=True)
class Deal:
    """A right-side Shrine offer. The game gives only one Accept control."""

    treasure: str
    curse: str
    effect: str
    point: tuple[int, int]

    def matches(self, other):
        """Allow the small button animation only while every offer label agrees."""
        return bool(
            other
            and self.treasure == other.treasure
            and self.curse == other.curse
            and self.effect == other.effect
            and abs(self.point[1] - other.point[1]) <= 3
        )


def shrine_offer(frame, reader):
    """Only recognize the separate Make a Deal panel, including its persistent curse."""
    if not is_reference_frame(frame) or not supports_lines(reader):
        return None
    r, g, b = np.asarray(frame.crop((515, 287, 558, 375))).transpose(2, 0, 1)
    rows = np.flatnonzero(((g > 135) & (r < 146) & (b < 144)).sum(axis=1) >= 15)
    if len(rows) < 10:
        return None
    # The green clover for Luck sits immediately above the button. Only
    # count the final button-height strip, where the white label splits the fill.
    if (rows >= rows[-1] - 27).sum() < 10:
        return None
    y = 287 + int(rows[-1]) - 13

    def label(left, top, right, bottom):
        """Measure text relative to the green button to allow for vertical offsets."""
        return reader.line(frame, (left, y + top, right, y + bottom), 0.56)

    if (
        read_key(reader, frame, (512, y - 15, 560, y + 14), 0.63) != "accept"
        or read_key(reader, frame, (264, y - 147, 348, y - 120), 0.64) != "shrine"
        or read_key(reader, frame, (449, y - 146, 567, y - 119), 0.62) != "makeadeal"
    ):
        return None
    treasure = label(378, -74, 508, -43)
    curse = label(378, -22, 510, 0)
    effect = label(379, -3, 511, 21)
    if not (treasure and effect and "curse" in curse.lower()):
        return None
    return Deal(treasure, curse, effect, (521, y + 9))
