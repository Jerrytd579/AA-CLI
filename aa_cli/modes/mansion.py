"""Enter the Mansion circle, verify a room and difficulty, then hand off to normal gameplay."""

import re

import numpy as np

from aa_cli.config.fixed import normalized
from aa_cli.desktop.control import active_time
from aa_cli.navigation.movement import WalkBlocked, checked_walk
from aa_cli.navigation.party import entry_frame, event_press
from aa_cli.vision.ballot import ballot
from aa_cli.vision.field import MatchOver
from aa_cli.vision.reading import PanelText, is_reference_frame, read_key
from aa_cli.vision.results import mansion_controls, mansion_heading, result_sheet

# Centers of the two squares in the 800 × 600 game image. Normal is the
# easier green option. Hard is the red option with the extra room skip.
DIFFICULTIES = {"Normal": 418, "Hard": 485}


def room(f, reader):
    """Recognize an Infinity Mansion room panel and return the displayed number."""
    line = lambda box: read_key(reader, f, box, 0.55)
    if not line((226, 171, 567, 205)).startswith("infinitymansion"):
        return None
    title = re.fullmatch(r"infinitymansionroom([1-9][0-9]*)", line((347, 214, 558, 246)))
    if title and line((350, 418, 452, 459)) == "start" and line((396, 387, 447, 407)) == "normal":
        return int(title[1])


def dialogue(f, reader):
    """Require the entrance character and the Enter Infinity Mansion option together."""
    return (
        read_key(reader, f, (232, 468, 400, 496), 0.55) == "enterinfinitymansion"
        and read_key(reader, f, (246, 345, 345, 377), 0.55) == "nakimo"
    )


def difficulty(frame):
    """Identify the selected square in a verified room, or None while it is changing.

    Hover alone lights up the middle. Selection adds a bright white outline
    *beside* the green or red rim on both sides. Sample strips instead of
    individual pixels because scaling the window can move a thin line.
    """
    if not is_reference_frame(frame):
        return None
    selected = []
    for name, x in DIFFICULTIES.items():
        square = np.asarray(frame.crop((x - 26, 369, x + 27, 389)).convert("RGB"), dtype=np.int16)
        # Pair the strips for each row so a partial border or pointer cannot
        # stand in for both sides. Signed subtraction keeps red and green distinct.
        sides = np.stack((square[:, :9], square[:, -9:]))
        tint = sides[..., 1] - sides[..., 0]
        if name == "Hard":
            tint = -tint
        if (tint.max(axis=2) > 55).all(axis=0).sum() < 14:
            return None
        white = sides.min(axis=3).max(axis=2) > 120
        if white.all(axis=0).sum() >= 14:
            selected.append(name)
    return selected[0] if len(selected) == 1 else None


def start_room(run, number):
    """Apply the requested difficulty, then recheck the room and outline at Start."""
    wanted = "Hard" if run.start_options.hard else "Normal"

    def same_room(frame):
        """Never act on a different room after a scroll, window move or user click."""
        return room(frame, run.reader) == number

    def selected(frame):
        """Check the inexpensive outline before reading the labels again."""
        return difficulty(frame) == wanted and same_room(frame)

    frame = entry_frame(run)
    if not same_room(frame):
        raise ValueError("Mansion room changed before difficulty selection.")
    if difficulty(frame) != wanted:
        point = normalized((DIFFICULTIES[wanted], 378))
        if not event_press(run, point, same_room):
            raise ValueError("Mansion difficulty unavailable.")
        for delay in (0.23, 0.22, 0.35, 0.45):
            run.wait(delay)
            if selected(entry_frame(run)):
                break
        else:
            raise ValueError(f"Mansion {wanted} outline unconfirmed. Start withheld.")
    # Leave the Start lettering clear when the mouse changes to a hand.
    if not event_press(run, normalized((359, 437)), selected):
        raise ValueError("Mansion room or difficulty changed. Start withheld.")
    run.note(f"Infinity Mansion | Room {number} | {wanted} verified, Start selected")


def approach(run):
    """Resume from a verified dialog after a window change instead of walking twice."""
    from aa_cli.desktop.driver import WindowChanged

    for attempt in range(3):
        try:
            return walk_to_nakimo(run)
        except WindowChanged as change:
            if attempt == 2:
                raise
            run.recover_window(change)
            frame = run.desktop.capture()
            if dialogue(frame, run.reader) or room(frame, run.reader):
                return frame


def walk_to_nakimo(run):
    """Step inside Nakimo's circle from the Areas pad without moving the camera."""
    from aa_cli.navigation.lobby import center_modal, travel_area
    from aa_cli.vision.signals import confirmed_lobby, invitation, lobby_icons

    travel_area(run, "Infinity Mansion")
    run.wait(0.85)
    frame = entry_frame(run)
    if not confirmed_lobby(frame, run.reader):
        raise WalkBlocked("Mansion landing unconfirmed.")

    def interrupted(f):
        """Release movement for a menu. The dark wooden wall can fill the camera on this walk."""
        return not lobby_icons(f) or center_modal(f, on_path=True) or bool(invitation(f))

    # A alone hits a lantern next to the entrance. Keep A held and add
    # W just before it. Entering the glowing circle opens the room menu
    # automatically. Pressing E here would open a second dialogue over it.
    run.note("Infinity Mansion | walking into the entrance circle")
    checked_walk(run, "AW", 3.54, lead=2.68, stop_when=interrupted)
    for delay in (0.45, 0.3, 0.5, 0.7):
        run.wait(delay)
        frame = entry_frame(run)
        if room(frame, run.reader) or dialogue(frame, run.reader):
            return frame
    raise WalkBlocked("Mansion room did not open at the entrance circle.")


def friends(f, r):
    """Read the restricted room option, including the two-line variant."""
    line = lambda box: read_key(r, f, box, 0.55)
    return (
        line((280, 218, 523, 265)) == "openportal"
        and any(
            line(box).startswith("portaltoinfinitymansionroom")
            for box in ((195, 291, 610, 323), (201, 289, 590, 322))
        )
        and line((334, 332, 465, 356)) == "openfriends"
        and line((361, 352, 444, 374)) == "only"
    )


def open_private(run):
    """Confirm a private Mansion portal and wait for the dialog to leave the screen."""
    # The button shrinks inward on hover. Its old outer edge can receive a
    # Windows click that the game ignores. Both points stay inside the smaller
    # yellow button, below the first line of text and clear of "Only".
    for x in (354, 445, 360):
        if not event_press(run, normalized((x, 359)), lambda f: friends(f, run.reader)):
            raise ValueError("Mansion Friends Only prompt changed.")
        run.wait(0.95)
        if not friends(entry_frame(run), run.reader):
            run.note("Mansion | Friends Only prompt closed")
            return
        run.note("Mansion | Friends Only still open")
    raise ValueError("Mansion Friends Only prompt remained open.")


def host_room(frame, reader, hard):
    """Read the actual difficulty and room on the left of the host screen."""
    title = read_key(reader, frame, (28, 256, 194, 279), 0.6)
    match = re.fullmatch(r"infinitymansionroom([1-9][0-9]*)", title)
    if match and read_key(reader, frame, (24, 277, 123, 300), 0.6) == ("hard" if hard else "normal"):
        return int(match[1])


def enter(run):
    """Resolve the current Mansion screen and proceed to the room launch."""
    d, r = run.desktop, run.reader
    f = d.capture()
    from aa_cli.navigation.party import fixed_start, play_here_visible, public

    if controls := mansion_controls(f, r):
        if run.mode != "repeat":
            raise ValueError("Mansion already finished. Use repeat to advance.")
        return advance(run, controls)
    if (sheet := result_sheet(f, r)) and mansion_heading(f, r):
        # Use the same reward and Repeat gates as an uninterrupted run.
        run.frame = f
        raise MatchOver(sheet)
    if fixed_start(f, r):
        number = host_room(f, r, run.start_options.hard)
        if not number or public(run):
            raise ValueError("Open the requested Mansion room and difficulty before starting.")
        return launch(run, number=number, hosting=True)
    if friends(f, r):
        return launch(run)
    if play_here_visible(f, r) and read_key(r, f, (226, 171, 552, 201), 0.55).startswith("infinitymansion"):
        return launch(run)
    number = room(f, r)
    if not number:
        if not dialogue(f, r):
            f = approach(run)
        if dialogue(f, r):
            # An already-open conversation can also reach the selector. Hover
            # at its right edge so the pointer does not cover "Infinity".
            if not event_press(run, normalized((393, 484)), lambda f: dialogue(f, r)):
                raise ValueError("Nakimo dialogue changed.")
            run.wait(0.9)
            f = entry_frame(run)
        number = room(f, r)
    if not number:
        raise ValueError("Could not verify the current Mansion room.")
    start_room(run, number)
    return launch(run, number=number)


def launch(run, *, number=None, hosting=False, continuation=None):
    """Follow the shared Mansion and Raid launch sequence through the start vote."""
    from aa_cli.navigation.party import await_public, fixed_start, play_here_visible, public, solo_host

    if public(run):
        return await_public(run)
    d, r = run.desktop, run.reader
    raid = "(Raid)" in run.level
    name = "Raid" if raid else "Mansion"

    def host(f):
        """Check the expected host label and player count for this room type."""
        if not raid:
            current = host_room(f, r, run.start_options.hard)
            if not current or (number and current != number):
                return False
            # At 840 × 630 the narrow crop sometimes loses the slash in
            # 1/4. The shared panel reader requires an exact second reading
            # in that rectangle. Never treat "14" as proof of a solo room.
            return solo_host(f, r, panel=PanelText(f, r))
        return (
            r.line(f, (167, 303, 196, 324), 0.75).strip() == "1/6"
            and read_key(r, f, (59, 339, 149, 362), 0.7) == "youhost"
        )

    played = opened = hosting
    host_checks = 0
    started = False
    deadline = active_time(run) + 90
    while active_time(run) < deadline:
        run.wait(0.3)
        run.frame = d.capture()
        if continuation and not played and number is None:
            # A direct transfer can go straight to the opening vote. If
            # the game instead offers a room selector, keep the requested
            # difficulty and reject a stale room left behind by Next Room.
            if current := room(run.frame, r):
                title, action = continuation
                old = int(title.rsplit("room", 1)[1])
                expected = current > old if action == "nextroom" else current == old
                if not expected:
                    raise ValueError("Unexpected Mansion room after results. Start withheld.")
                number = current
                start_room(run, number)
                continue
        if not raid and not opened and friends(run.frame, r):
            open_private(run)
            played = opened = True
            continue
        if not played and play_here_visible(run.frame, r):
            if not d.confirmed_click(normalized((336, 325)), lambda f: bool(play_here_visible(f, r))):
                raise ValueError("Mansion Play Here prompt changed.")
            played = True
            run.note(f"{name} | Play Here selected")
            run.wait(0.6)
            continue
        if played and not started and fixed_start(run.frame, r):
            point = normalized((400 if raid else 464, 466))
            if not d.confirmed_click(point, lambda f: fixed_start(f, r) and host(f)):
                host_checks += 1
                if not raid and host_checks < 3:
                    # Start sometimes appears before the occupancy text,
                    # or vanishes because a transfer has already begun.
                    continue
                if raid:
                    raise ValueError("Raid host count unverified.")
                raise ValueError("Mansion room, difficulty or host count unverified.")
            started = True
            run.note(f"{name} | sole host confirmed, waiting for the opening vote")
            continue
        vote = ballot(run.frame, r)
        if vote and vote[0] == "start":
            run.launched_match = run.prestart = True
            return
    raise ValueError(f"{name} start vote not detected.")


def action(f, r):
    """Require a Mansion results title and companion lobby button before continuing."""
    controls = mansion_controls(f, r)
    return controls[1] if controls else None


def result(f, r):
    """Tell the generic results loop whether Mansion should take over."""
    return bool(action(f, r))


def advance(run, controls):
    """Continue the verified room only when the user requested Repeat."""
    if run.mode != "repeat":
        return
    if not controls:
        raise ValueError("Mansion result changed. Continuation withheld.")
    action = controls[1]
    label = {"nextroom": "Next Room", "retry": "Retry", "replay": "Replay"}[action]
    # A button can shrink under the pointer. Only try again when the
    # original title and action survive two checks after the first click.
    for x in (425, 550):
        if not event_press(
            run, normalized((x, 120)), lambda f: mansion_controls(f, run.reader) == controls
        ):
            raise ValueError("Mansion result changed. Continuation withheld.")
        run.note(f"Mansion | {label} selected")
        run.wait(0.85)
        if mansion_controls(run.desktop.capture(), run.reader) != controls:
            break
        run.wait(0.55)
        if mansion_controls(run.desktop.capture(), run.reader) != controls:
            break
    else:
        raise ValueError(f"Mansion {label} stayed open after two presses.")
    from aa_cli.navigation.party import public, wait_for_public_match

    if public(run):
        return wait_for_public_match(run)
    launch(run, continuation=controls)
