"""Recognize the Stadium elevator, selected floor and in-match labels in reference pixels."""

import re

from .ballot import ballot, pair
from .field import blackout
from .reading import PanelText, is_reference_frame
from .results import result_sheet, results_controls
from .signals import central_notice, confirmed_lobby, invitation

NUMBER = r"([1-9][0-9]{0,3})"


def line(reader, frame, box):
    """Normalize the text from one fixed rectangle on the Stadium menu."""
    return reader.line(frame, box, 0.70).lower().replace(" ", "").rstrip(":?")


def stadium_title(reader, frame, box):
    """Allow either apostrophe and a missing punctuation mark in the place name only."""
    return line(reader, frame, box).replace("’", "'").replace("heavensstadium", "heaven'sstadium")


def floor_label(text):
    """Parse just the Climb action or row, excluding costs, adjacent digits and Floor 0."""
    found = re.fullmatch(r"climb:?floor" + NUMBER, text)
    return int(found[1]) if found else None


def field_floor(frame, reader):
    """Read the named Climb title, which can also remain above an old result."""
    if not is_reference_frame(frame):
        return None
    title = stadium_title(reader, frame, (257, 20, 542, 49)).rstrip(".")
    match = re.fullmatch(r"heaven'sstadiumclimb:?floor" + NUMBER, title)
    return int(match[1]) if match else None


def wave_number(frame, reader):
    """Look for an actual wave number in the Stadium HUD and normal wave crop."""
    for box in ((151, 52, 257, 86), (153, 55, 232, 81), (150, 52, 252, 80)):
        found = re.fullmatch(r"wave[:#-]?" + NUMBER, line(reader, frame, box).rstrip("."))
        if found:
            return int(found[1])
    return None


def active_floor(frame, reader, *, solo=False):
    """Return (floor, wave) for a live field. Wave zero denotes a verified Start vote."""
    if not is_reference_frame(frame) or blackout(frame):
        return None
    floor = field_floor(frame, reader)
    if not floor or (
        confirmed_lobby(frame, reader)
        or central_notice(frame)
        or invitation(frame)
        or result_sheet(frame, reader)
        or results_controls(frame, reader)
        or line(reader, frame, (230, 103, 395, 141)) == "returntolobby"
    ):
        return None
    if pair(frame):
        vote = ballot(frame, reader)
        if not vote:
            return None
        if vote[0] == "start":
            if solo and line(reader, frame, (375, 64, 425, 88)) != "0/1":
                return None
            return floor, 0
    wave = wave_number(frame, reader)
    if wave and not solo:
        return floor, wave
    return None


def elevator_range(reader, frame, panel=None):
    """Require one consistent, ascending floor range on the Go To Floors control."""
    panel = panel or PanelText(frame, reader)
    box = (309, 426, 490, 458)
    values = set()
    for text in (line(reader, frame, box), panel.single(box)):
        match = re.fullmatch(r"gotofloors" + NUMBER + "-" + NUMBER, text.replace("–", "-"))
        if match:
            if int(match[1]) > int(match[2]):
                return None
            values.add((int(match[1]), int(match[2])))
    return values.pop() if len(values) == 1 else None


def screen(reader, frame, panel=None):
    """Distinguish the lobby shortcut from the elevator panel and the fight menu."""
    if not is_reference_frame(frame) or blackout(frame):
        return None
    panel = panel or PanelText(frame, reader)
    if panel.label((280, 136, 520, 176), 0.70, "stadiumelevator"):
        if panel.label((230, 214, 565, 260), 0.70, "publicorprivate"):
            return "privacy"
        return "elevator" if elevator_range(reader, frame, panel) else "unknown"
    if not panel.label((739, 481, 796, 500), 0.70, "elevator"):
        return None
    if panel.label((238, 179, 464, 211), 0.70, "heavensstadium"):
        if panel.label((290, 345, 407, 373), 0.70, "enterstadium"):
            return "intro"
        if panel.label((360, 240, 453, 268), 0.70, "climb"):
            return "climb"
        return "unknown"
    if panel.label((230, 214, 565, 260), 0.70, "selectmode"):
        return "fight" if panel.label((280, 332, 390, 355), 0.70, "stadium") else "unknown"
    # The Elevator shortcut remains visible behind other menus.
    if (
        not central_notice(frame)
        and not invitation(frame)
        and panel.label((65, 300, 108, 323), 0.60, "play")
    ):
        return "play"
    return "unknown"


def room_floor(reader, frame, panel=None):
    """Require the named host panel, selected Climb row and Start button together."""
    if not is_reference_frame(frame):
        return None
    panel = panel or PanelText(frame, reader)
    if not panel.label((20, 233, 206, 259), 0.70, "heavensstadium") or not panel.label(
        (341, 444, 458, 487), 0.70, "start"
    ):
        return None
    box = (22, 259, 172, 281)
    floors = {floor_label(value) for value in (line(reader, frame, box), panel.single(box))}
    floors.discard(None)
    return floors.pop() if len(floors) == 1 else None
