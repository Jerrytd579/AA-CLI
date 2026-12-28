"""Infinity Mansion. Enter via Nakimo, use the displayed Normal room."""

import re

from aa_cli.config.fixed import normalized
from aa_cli.desktop.control import active_time
from aa_cli.navigation.movement import WalkBlocked, checked_walk
from aa_cli.vision.ballot import ballot
from aa_cli.vision.reading import read_key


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
                return


def walk_to_nakimo(run):
    """Travel from the lobby and approach the character who opens Mansion rooms."""
    from aa_cli.navigation.lobby import travel_area
    from aa_cli.vision.signals import confirmed_lobby

    d, r = run.desktop, run.reader
    travel_area(run, "Infinity Mansion")
    run.wait(0.85)
    # From the standard post-login view the NPC is directly left.
    # Reacquire the dialogue after every movement. Never drag the camera.
    for seconds in (3.15, 0.32, 0.28):
        f = d.capture()
        if dialogue(f, r) or room(f, r):
            return
        if not confirmed_lobby(f, r):
            break
        checked_walk(run, "A", seconds)
        run.wait(0.22)
        if not confirmed_lobby(d.capture(), r):
            break
        d.interact()
        for delay in (0.65, 0.35, 0.5, 0.7):
            run.wait(delay)
            if dialogue(d.capture(), r):
                return
    raise WalkBlocked("Could not confirm Nakimo at the Mansion entrance.")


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


def enter(run):
    """Resolve the current Mansion screen and proceed to the room launch."""
    d, r = run.desktop, run.reader
    f = d.capture()
    from aa_cli.navigation.party import play_here_visible

    if result(f, r):
        if run.mode != "repeat":
            raise ValueError("Mansion already finished. Use repeat to advance.")
        return advance(run)
    if friends(f, r):
        return launch(run)
    if play_here_visible(f, r) and read_key(r, f, (226, 171, 552, 201), 0.55).startswith("infinitymansion"):
        return launch(run)
    if not room(f, r) and not dialogue(f, r):
        approach(run)
    if dialogue(d.capture(), r):
        if not d.confirmed_click(normalized((315, 482)), lambda f: dialogue(f, r)):
            raise ValueError("Nakimo dialogue changed.")
        run.wait(0.9)
    number = room(d.capture(), r)
    if not number:
        raise ValueError("Could not verify the current Mansion room.")
    run.note(f"Infinity Mansion | Room {number} | Normal")
    same = lambda f: room(f, r) == number
    if not d.confirmed_click(normalized((418, 377)), same):
        raise ValueError("Mansion difficulty unavailable.")
    run.wait(0.35)
    if not d.confirmed_click(normalized((400, 440)), same):
        raise ValueError("Mansion room changed. Start withheld.")
    return launch(run)


def launch(run):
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
            return solo_host(f, r)
        return (
            r.line(f, (167, 303, 196, 324), 0.75).strip() == "1/6"
            and read_key(r, f, (59, 339, 149, 362), 0.7) == "youhost"
        )

    played = started = opened = False
    deadline = active_time(run) + 90
    while active_time(run) < deadline:
        run.wait(0.3)
        run.frame = d.capture()
        if not raid and not opened and friends(run.frame, r):
            if not d.confirmed_click(normalized((400, 350)), lambda f: friends(f, r)):
                raise ValueError("Mansion Friends Only prompt changed.")
            played = opened = True
            run.note("Mansion | Friends Only selected")
            run.wait(0.8)
            continue
        if not played and play_here_visible(run.frame, r):
            if not d.confirmed_click(normalized((336, 325)), lambda f: bool(play_here_visible(f, r))):
                raise ValueError("Mansion Play Here prompt changed.")
            played = True
            run.note(f"{name} | Play Here selected")
            run.wait(0.6)
            continue
        if played and not started and fixed_start(run.frame, r):
            if not d.confirmed_click(normalized((400, 466)), lambda f: fixed_start(f, r) and host(f)):
                raise ValueError(f"{name} host count unverified.")
            started = True
            continue
        vote = ballot(run.frame, r)
        if vote and vote[0] == "start":
            run.launched_match = run.prestart = True
            return
    raise ValueError(f"{name} start vote not detected.")


def action(f, r):
    """Require a Mansion results title and companion lobby button before continuing."""
    button = read_key(r, f, (406, 102, 570, 139), 0.6)
    if button not in ("nextroom", "retry", "replay"):
        return None
    if read_key(r, f, (230, 103, 395, 141), 0.6) != "returntolobby":
        return None
    if "infinitymansionroom" in read_key(r, f, (188, 19, 600, 49), 0.55):
        return button


def result(f, r):
    """Tell the generic results loop whether Mansion should take over."""
    return bool(action(f, r))


def advance(run):
    """Continue the verified room only when the user requested Repeat."""
    if run.mode != "repeat":
        return
    button = action(run.desktop.capture(), run.reader)
    if not button or not run.desktop.confirmed_click(
        normalized((488, 120)), lambda f: action(f, run.reader) == button
    ):
        raise ValueError("Mansion result changed. Continuation withheld.")
    run.note(f"Mansion | {button} selected")
    from aa_cli.navigation.party import public, wait_for_public_match

    if public(run):
        return wait_for_public_match(run)
    launch(run)
