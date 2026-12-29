"""Heaven's Stadium Climb from the elevator to the next verified floor."""

import re
import time
from math import cos, hypot, sin, tau

from aa_cli.config.fixed import normalized
from aa_cli.desktop.control import active_time
from aa_cli.navigation.lobby import travel_area
from aa_cli.navigation.party import await_public, event_press, public, solo_host, solo_replay
from aa_cli.navigation.results import capture, continuing
from aa_cli.navigation.selector import require_clear
from aa_cli.vision.ballot import ballot
from aa_cli.vision.field import blackout, loading_text
from aa_cli.vision.reading import PanelText, is_reference_frame, read_letters, region_words
from aa_cli.vision.signals import FIELD, confirmed_lobby, invitation
from aa_cli.vision.stadium import (
    NUMBER,
    active_floor,
    elevator_range,
    field_floor,
    floor_label,
    line,
    room_floor,
    screen,
)

LEVEL = "Heaven's Stadium Climb"


def base_sites():
    """Propose several rings of points around the central defense objective."""
    # Overhead spawn centers the player on the defended base. Leave the
    # model and its selection box clear. Probe opposite sides first.
    return [
        normalized((round(400 + radius * cos(i * tau / 16)), round(300 + radius * sin(i * tau / 16))))
        for radius in (55, 86, 119)
        for i in (2, 10, 6, 14, 0, 8, 4, 12, 1, 9, 5, 13, 3, 11, 7, 15)
    ]


def defend_center(candidates, towers):
    """Prefer useful spacing near the center where the paths converge."""

    def score(point):
        """Rank by distance bands, breaking ties in favor of room between towers."""
        x, y = point
        radius = hypot(800 * x - 400, 600 * y - 300)
        spacing = min((hypot(800 * (x - t.point[0]), 600 * (y - t.point[1])) for t in towers), default=100)
        return (radius < 38, round(radius / 20), -min(spacing, 100), radius)

    return min(candidates, key=score)


def matching_buttons(number, wide, tight):
    """Cross-check two crops after the card title and row agree on the floor.

    Hover can clip a trailing digit. A single mistaken letter in "Floor"
    also occurred on the wide crop. That case requires the entire number
    and an exact reading of the other crop. Never repair a digit.
    """
    expected = f"climbfloor{number}"
    exact = any(floor_label(text) == number for text in (wide, tight))
    for text in (wide, tight):
        if not text or floor_label(text) == number:
            continue
        if text.startswith("climbfloor") and expected.startswith(text):
            continue
        damaged = re.fullmatch(r"climb:?([a-z]{5})" + str(number), text)
        if not exact or not damaged or sum(a != b for a, b in zip(damaged[1], "floor")) != 1:
            return False
    return bool(wide or tight)


def floor_number(reader, frame):
    """Read the selected floor and cross-check other visible numbers before a press."""
    wide = line(reader, frame, (346, 377, 464, 407))
    if is_reference_frame(frame):
        title = line(reader, frame, (276, 218, 340, 237))
        heading = re.fullmatch(r"floor" + NUMBER + r"\(climb\)", title)
        number = int(heading[1]) if heading else None
        row = floor_label(line(reader, frame, (164, 245, 247, 263)))
        if number and row and number != row:
            return None
        if number and row:
            tight = line(reader, frame, (360, 382, 452, 405))
            if wide or tight:
                return number if matching_buttons(number, wide, tight) else None
        direct = floor_label(wide)
        if direct:
            return direct if (not number or number == direct) and (not row or row == direct) else None
    # Short crops can cut a digit in half. Re-read the card and selected
    # row in one larger rectangle, excluding unrelated floor labels.
    labels = region_words(frame, reader, (145, 208, 490, 414))
    headings, rows, buttons = set(), set(), set()
    for word in labels:
        name = re.sub(r"[\s:]", "", word.text.casefold())
        x, y = word.x * 800, word.y * 600
        if 260 < x < 350 and 217 < y < 240:
            found = re.fullmatch(r"floor" + NUMBER + r"\(climb\)", name)
            if found:
                headings.add(int(found[1]))
        elif 150 < x < 255 and 242 < y < 268 and floor_label(name):
            rows.add(floor_label(name))
        elif 350 < x < 460 and 378 < y < 410 and name.startswith("climbfloor"):
            buttons.add(name)
    if len(headings) == 1 and rows == headings and len(buttons) == 1:
        number = next(iter(rows))
        if f"climbfloor{number}".startswith(next(iter(buttons))):
            return number
    return None


def host(reader, frame, floor, solo):
    """Require the same floor and, for Solo, one player and the host label."""
    panel = PanelText(frame, reader)
    if room_floor(reader, frame, panel) != floor or invitation(frame):
        return False
    if solo:
        return solo_host(frame, reader, panel=panel)
    return bool(panel.label((59, 339, 149, 362), 0.75, "youhost"))


def horde_state(frame, reader, floor=None):
    """Read the optional switch only on its own active floor and outside result screens."""
    panel = PanelText(frame, reader)
    if not is_reference_frame(frame) or not panel.label((327, 57, 466, 92), 0.70, "autohordes"):
        return None
    if not panel.label((589, 58, 645, 90), 0.70, "yes"):
        return None
    view = active_floor(frame, reader)
    if not view or not view[1] or (floor is not None and view[0] != floor):
        return None

    def yellow(x):
        """Check the bright yellow part of the switch at a reference pixel."""
        red, green, blue = frame.getpixel((x, 84))[:3]
        return red > 200 and green > 190 and blue < 70

    red, green, blue = frame.getpixel((633, 84))[:3]
    if red > 200 and green < 80 and blue < 80:
        return True
    if yellow(575) or yellow(513):
        return False
    return None


def enable_hordes(run):
    """Recheck a delayed switch at intervals, allowing at most one delivered toggle."""
    from aa_cli.desktop.driver import WindowChanged

    d, r = run.desktop, run.reader
    floor = run.stadium_floor
    run.horde_attempts += 1
    run.next_horde_check = active_time(run) + min(2**run.horde_attempts, 12)

    def state(frame):
        """Check against the floor verified during entry, even after a slow hover."""
        return horde_state(frame, r, floor) if floor else None

    initial = state(d.capture())
    if initial is True:
        run.wait(0.16)
        if state(d.capture()) is True:
            run.hordes_checked = True
            run.note("Stadium | Auto Hordes already on")
            return
    elif initial is False:
        try:
            sent = d.confirmed_click(normalized((636, 74)), lambda f: state(f) is False)
        except WindowChanged as change:
            run.hordes_checked = change.press_sent
            raise
        if sent:
            # Mark delivery before moving the cursor or doing another capture.
            run.hordes_checked = True
            d.aim((0.5, 0.32))
            d.nudge()
            for delay in (0.25, 0.4, 0.6):
                run.wait(delay)
                if state(d.capture()) is True:
                    run.note("Stadium | Auto Hordes confirmed")
                    return
            run.note("Stadium | Auto Hordes sent once. Change unconfirmed")
            return
    if run.horde_attempts >= 5:
        run.hordes_checked = True
        run.note("Stadium | Auto Hordes unavailable after five checks. Continuing")
    else:
        run.note(f"Stadium | Auto Hordes unclear. Will recheck ({run.horde_attempts}/5)")


def try_decoy(run, frame):
    """Attempt one opening decoy only with the matching card and placement UI."""
    d, r = run.desktop, run.reader
    card = normalized((85, 343))
    # Floor 3 showed the central exclusion zone extending through y=420.
    # Probe diagonally outside it and reject a red preview.
    site = normalized((303, 395))

    def available(f):
        """Check the defense inventory before opening the decoy placement tool."""
        return line(r, f, (41, 290, 145, 325)) == "defenses" and line(r, f, (63, 347, 113, 374)) == "2/2"

    def tooltip(f):
        """Confirm which defense would be selected by this button."""
        return available(f) and line(r, f, (173, 254, 322, 282)) == "crusaderdecoy"

    def placement(f):
        """Verify the placement preview and target area after selecting the defense."""
        from aa_cli.vision.preview import blocked_sites

        if getattr(run, "defense_capture", None):
            f.save(run.defense_capture)
        vote = ballot(f, r)
        return (
            vote
            and vote[0] == "start"
            and available(f)
            and not blocked_sites(frame, f, [site])
            and line(r, f, (332, 424, 416, 443)) == "place"
            and line(r, f, (332, 467, 416, 486)) == "cancel"
        )

    if not available(frame):
        return
    if not d.confirmed_click(card, tooltip, settle=0.58):
        return
    try:
        run.wait(0.2)
        if d.confirmed_click(site, placement, settle=0.3):
            run.wait(0.45)
            if line(r, d.capture(), (63, 347, 113, 374)) == "1/2":
                run.note("Stadium | one Crusader Decoy confirmed")
                return
        run.note("Stadium | decoy unconfirmed. No further defense clicks")
    finally:
        d.deselect()


def confirm_opening(run):
    """Handle the warning shown when starting before placing defenses."""

    def warning(f):
        """Require the specific warning and its Start action to appear together."""
        return (
            line(run.reader, f, (245, 283, 555, 314)) == "youhaven'tplacedanydefenses!"
            and line(run.reader, f, (240, 242, 560, 277)) == "areyousureyouwanttostart"
            and line(run.reader, f, (251, 327, 391, 360)) == "start"
        )

    for _ in range(5):
        run.wait(0.14)
        if warning(run.desktop.capture()):
            if run.desktop.confirmed_click(normalized((268, 344)), warning):
                run.note("Stadium | confirmed start without extra defenses")
                run.wait(0.35)
                return


def result_action(f, r):
    """Pair a named completed floor with its continuation button and Return to Lobby."""
    floor = field_floor(f, r)
    if floor:
        # The warning above the strip can cross the top of the wide crop.
        for box in ((430, 100, 550, 141), (451, 111, 525, 137), (426, 111, 552, 137)):
            button = line(r, f, box)
            if button in ("retry", "nextfloor"):
                if line(r, f, (230, 103, 395, 141)) == "returntolobby":
                    return floor, button
                break
    return None


def continue_climb(run, action):
    """Retry the completed floor or advance exactly one floor after a verified result."""
    if run.mode != "repeat" or not action or action[1] not in ("retry", "nextfloor"):
        raise ValueError("Stadium continuation requires Repeat and a named result.")
    floor, button = action
    if run.last_stadium_floor is not None and run.last_stadium_floor != floor:
        raise ValueError("The Stadium result does not match the completed floor. Replay withheld.")

    def ready(f):
        """Recheck the result and any required solo count immediately before the press."""
        return result_action(f, run.reader) == action and (not run.solo or solo_replay(f, run.reader))

    if not event_press(run, normalized((418, 120)), ready, settle=0.14):
        raise ValueError("Stadium continuation withheld. Check the floor and player count.")
    target = floor + int(button == "nextfloor")
    run.note(f"Stadium | {button} selected after Climb Floor {floor}. Waiting for Floor {target}")
    wait_vote(run, target, retry=button == "retry")


def menu_state(frame, reader, panel=None):
    """Identify a resumable Stadium menu and any visible range or host identity."""
    if not is_reference_frame(frame) or blackout(frame) or invitation(frame):
        return None
    panel = panel or PanelText(frame, reader)
    floor = room_floor(reader, frame, panel)
    if floor:
        return "host", floor
    stage = screen(reader, frame, panel)
    if stage in (None, "unknown"):
        return None
    if stage == "elevator":
        return stage, elevator_range(reader, frame, panel)
    if stage == "climb":
        return stage, floor_number(reader, frame)
    return stage, None


def next_menu(run, visited, timeout):
    """Let the old panel and transfer fade disappear without resending a request."""
    deadline = active_time(run, time.monotonic()) + timeout
    while active_time(run, time.monotonic()) < deadline:
        run.wait(0.3)
        if not continuing(run):
            raise InterruptedError("Finished before the next Stadium menu")
        frame = capture(run)
        state = menu_state(frame, run.reader)
        if state and state[0] not in visited:
            return state
    raise ValueError("Stadium did not reach a new menu. No duplicate press sent.")


def climb(run):
    """Resume a named field or navigate from the closest verified Stadium screen."""
    r = run.reader
    for _ in range(60):
        frame = capture(run)
        if not blackout(frame):
            if pending := result_action(frame, r):
                return continue_climb(run, pending)
            if field_floor(frame, r):
                return wait_vote(run, first=frame)
            if state := menu_state(frame, r):
                break
            if (
                confirmed_lobby(frame, r)
                or read_letters(r, frame, (195, 132, 574, 176), 0.75) == "areasclicktoteleport"
            ):
                require_clear(r(frame))
                if not continuing(run):
                    raise InterruptedError("Finished before the Stadium teleport")
                travel_area(run, "Heaven's Stadium")
                state = next_menu(run, set(), 35)
                break
            words = r(frame)
            if not loading_text(words):
                require_clear(words)
        run.wait(0.35)
    else:
        raise ValueError("Open the lobby, Stadium elevator, Climb menu or the requested field.")
    actions = {
        "elevator": (323, 442),
        "privacy": (465 if run.solo else 335, 307),
        "play": (85, 297),
        "fight": (335, 307),
        "intro": (314, 360),
    }
    visited = set()
    while state[0] in actions:
        stage = state[0]
        run.note("Stadium | " + stage)

        def guard(f):
            """Check the same range and the chosen privacy option again on hover."""
            panel = PanelText(f, r)
            if menu_state(f, r, panel) != state:
                return False
            require_clear(panel.words())
            if stage == "privacy":
                if run.solo:
                    return bool(panel.label((416, 332, 516, 355), 0.70, "private"))
                return bool(panel.label((280, 332, 390, 355), 0.70, "public"))
            return True

        if not event_press(run, normalized(actions[stage]), guard):
            raise ValueError("Stadium control changed. Click withheld.")
        visited.add(stage)
        state = next_menu(run, visited, 85 if stage == "privacy" else 12)

    if state[0] == "host":
        if public(run):
            raise ValueError("Find Match needs the Climb selector. The visible local room was left alone.")
        return start_room(run, state[1])
    if state[0] != "climb":
        raise ValueError("Stadium Climb unavailable.")
    return select_floor(run, state[1])


def select_floor(run, shown):
    """Allow the card to settle and verify the selection again during hover."""
    d, r = run.desktop, run.reader
    d.aim((0.84, 0.60))
    d.nudge()
    run.wait(0.45)
    for _ in range(10):
        state = menu_state(capture(run), r)
        if state and state[0] == "climb" and state[1]:
            floor = state[1]
            break
        run.wait(0.25)
    else:
        raise ValueError("No readable Climb Floor button.")
    if shown and shown != floor:
        raise ValueError("Selected Stadium floor changed before hover. Click withheld.")
    run.note(f"Stadium | Climb Floor {floor}")

    def same_floor(f):
        """Require the same stage and floor while moving across the button."""
        panel = PanelText(f, r)
        require_clear(panel.words())
        return menu_state(f, r, panel) == ("climb", floor)

    # Try alternate hover points only while no press has been sent.
    for point in ((425, 397), (385, 397), (405, 398)):
        if event_press(run, normalized(point), same_floor, settle=0.21):
            run.note(f"Stadium | selected Floor {floor}")
            break
        run.wait(0.2)
    else:
        raise ValueError(f"Stadium Floor {floor} could not be verified on hover. Click withheld.")
    if not public(run):
        for _ in range(45):
            run.wait(0.35)
            frame = capture(run)
            panel = PanelText(frame, r)
            room = room_floor(r, frame, panel)
            if room and room != floor:
                raise ValueError("Stadium host floor changed. Start withheld.")
            if room == floor and (not run.solo or solo_host(frame, r, panel=panel)):
                break
        else:
            raise ValueError("Stadium host or floor unverified. Start withheld.")
    return start_room(run, floor)


def start_room(run, floor):
    """Keep the party path and the selected floor through the transfer."""
    if public(run):
        await_public(run)
    else:
        for _ in range(4):
            if event_press(
                run, normalized((335, 465)), lambda f: host(run.reader, f, floor, run.solo), settle=0.14
            ):
                break
            run.wait(0.25)
        else:
            raise ValueError("Stadium host check failed. Start withheld.")
    wait_vote(run, floor)


def wait_vote(run, expected=None, *, retry=False, first=None):
    """Accept two matching Stadium observations, never a Start vote on its own.

    A retry can leave the old wave visible after the result buttons vanish.
    Only an actual transfer or a fresh Start can unlock that same floor.
    """
    from aa_cli.gameplay.errors import PlacementBlocked
    from aa_cli.gameplay.resume import replay_eligible, replay_interrupted, wait_for_view

    run.stadium_target = expected
    run.note("Waiting for Stadium opening vote or active floor")
    deadline = active_time(run, time.monotonic()) + 100
    prior = None
    transferred = False
    while active_time(run, time.monotonic()) < deadline:
        if not continuing(run) and run.phase == "replay":
            raise InterruptedError("Finished before the next Stadium floor")
        if first is not None:
            frame, first = first, None
        else:
            frame = capture(run)
        if blackout(frame):
            transferred = True
            prior = None
        elif replay_interrupted(run, frame):
            prior = None
        else:
            view = active_floor(frame, run.reader, solo=run.solo is True)
            if view and not transferred:
                if not view[1] and view[0] == expected:
                    transferred = True
                elif view[1] and (retry or (expected and view[0] == run.last_stadium_floor)):
                    view = None
            if view and prior and view[0] == prior[0]:
                floor, wave = view
                if expected and floor != expected:
                    raise ValueError(
                        f"Stadium Floor {floor} arrived instead of Floor {expected}. Gameplay withheld."
                    )
                run.frame, run.words = frame, [FIELD]
                run.stadium_floor, run.stadium_target = floor, None
                run.launched_match, run.prestart = True, wave == 0
                run.note(f"Stadium | Floor {floor} confirmed twice")
                return
            prior = view
        run.wait(0.28)
    if expected and replay_eligible(run):
        wait_for_view(run, PlacementBlocked("Stadium transfer timed out."), 0, replay=True)
        run.stadium_floor, run.stadium_target = expected, None
        return
    raise ValueError("Stadium arrival unconfirmed. Solo requires a 0/1 opening vote.")
