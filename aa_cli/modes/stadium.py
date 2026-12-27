"""One Heaven's Stadium Climb, using the game's next-floor selection."""

import re
import time
from math import cos, hypot, sin, tau

from aa_cli.config.fixed import normalized
from aa_cli.desktop.control import active_time
from aa_cli.navigation.lobby import travel_area
from aa_cli.navigation.party import solo_host
from aa_cli.vision.ballot import ballot
from aa_cli.vision.reading import is_reference_frame, region_words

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


def line(reader, frame, box):
    """Normalize the text from one fixed rectangle on the Stadium menu."""
    return reader.line(frame, box, 0.70).lower().replace(" ", "").rstrip(":?")


def floor_number(reader, frame):
    """Read the chosen floor before allowing a room to start."""
    text = line(reader, frame, (346, 377, 464, 407))
    match = re.fullmatch(r"climbfloor([1-9]\d{0,2})", text)
    if match:
        return int(match[1])
    # Hover shrinks the label and the wide crop can lose the final
    # digit. Verify the static heading and selected row independently.
    if is_reference_frame(frame):
        heading = line(reader, frame, (276, 218, 340, 237))
        row = line(reader, frame, (164, 245, 247, 263)).replace(":", "")
        tight = line(reader, frame, (360, 382, 452, 405))
        number = re.fullmatch(r"floor([1-9][0-9]{0,2})\(climb\)", heading)
        if (
            number
            and row == "climbfloor" + number[1]
            and (tight == row or (tight == "climbfloor" and text == "climbfloor"))
        ):
            return int(number[1])
    # Short line recognition can lose the last digit. Require the card
    # heading and selected floor row to agree before trusting the button.
    labels = region_words(frame, reader, (145, 208, 490, 414))
    floors = set()
    for word in labels:
        key = re.sub(r"[\s:]", "", word.text.casefold())
        if 260 < word.x * 800 < 350 and 217 < word.y * 600 < 240:
            heading = re.fullmatch(r"floor([1-9]\d*)\(climb\)", key)
            if heading:
                floors.add(heading[1])
    for number in floors:
        if (
            len(floors) == 1
            and any(
                150 < w.x * 800 < 255 and re.sub(r"[\s:]", "", w.text.casefold()) == "climbfloor" + number
                for w in labels
            )
            and any(
                350 < w.x * 800 < 460
                and 378 < w.y * 600 < 410
                and w.text.lower().replace(" ", "").startswith("climbfloor")
                for w in labels
            )
        ):
            return int(number)
    return None


def screen(reader, frame):
    """Classify the visible Stadium stage of navigation from its named controls."""
    if not is_reference_frame(frame):
        return None

    def read(box):
        """Read one label from this same screenshot."""
        return line(reader, frame, box)

    if read((739, 481, 796, 500)) == "elevator":
        if read((238, 179, 464, 211)) == "heaven'sstadium":
            if read((290, 345, 407, 373)) == "enterstadium":
                return "intro"
            if read((360, 240, 453, 268)) == "climb":
                return "climb"
            return "unknown"
        if read((230, 214, 565, 260)) == "selectmode":
            return "fight" if read((280, 332, 390, 355)) == "stadium" else "unknown"
        return "play"
    if read((280, 136, 520, 176)) == "stadiumelevator":
        if read((230, 214, 565, 260)) == "publicorprivate":
            return "privacy"
        if re.fullmatch(r"gotofloors\d+-\d+", read((309, 426, 490, 458))):
            return "elevator"
        return "unknown"
    return None


def host(reader, frame, floor, solo):
    """Check the selected floor and any requested solo restriction on the host screen."""
    return (
        line(reader, frame, (20, 233, 206, 259)) == "heaven'sstadium"
        and line(reader, frame, (22, 259, 172, 281)) == f"climb:floor{floor}"
        and line(reader, frame, (341, 444, 458, 487)) == "start"
        and (not solo or solo_host(frame, reader))
    )


def horde_state(frame, reader):
    """Read whether the optional horde setting is already enabled."""
    if not is_reference_frame(frame) or line(reader, frame, (327, 57, 466, 92)) != "autohordes":
        return None
    if (
        line(reader, frame, (589, 58, 645, 90)) != "yes"
        or not re.fullmatch(r"wave[1-9]\d*\.*", line(reader, frame, (151, 52, 257, 86)))
        or not re.fullmatch(r"heaven'sstadiumclimb:floor\d+", line(reader, frame, (257, 20, 542, 49)))
    ):
        return None

    def yellow(x):
        """Check for the bright yellow part of the setting at a known horizontal position."""
        red, green, blue = frame.getpixel((x, 84))[:3]
        return red > 200 and green > 190 and blue < 70

    red, green, blue = frame.getpixel((633, 84))[:3]
    if red > 200 and green < 80 and blue < 80:
        return True
    if yellow(575) or yellow(513):
        return False


def enable_hordes(run):
    """Request the optional setting once and check the visible response."""
    d, r = run.desktop, run.reader
    if horde_state(d.capture(), r) is False:
        if d.confirmed_click(normalized((636, 74)), lambda f: horde_state(f, r) is False):
            d.aim((0.5, 0.32))
            d.nudge()
            run.wait(0.4)
    if horde_state(d.capture(), r) is True:
        run.note("Stadium | Auto Hordes confirmed")
    else:
        run.note("Stadium | Auto Hordes unconfirmed. Continuing without more clicks")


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
    """Read the completed floor and its available continuation action."""
    if not is_reference_frame(f):
        return None
    title = line(r, f, (257, 20, 542, 49)).rstrip(".")
    match = re.fullmatch(r"heaven'sstadiumclimb:floor([1-9]\d*)", title)
    if match:
        button = line(r, f, (430, 100, 550, 141))
        if button not in ("retry", "nextfloor"):
            # Exclude the red Auto Hordes warning crossing the top edge.
            for box in ((451, 111, 525, 137), (426, 111, 552, 137)):
                button = line(r, f, box)
                if button in ("retry", "nextfloor"):
                    break
        if button in ("retry", "nextfloor") and line(r, f, (230, 103, 395, 141)) == "returntolobby":
            return int(match[1]), button


def continue_climb(run, action):
    """Verify the previous result before requesting the next floor or retry."""
    from aa_cli.navigation.party import solo_replay

    def ready(f):
        """Recheck floor, button and any solo requirement on the latest frame."""
        return result_action(f, run.reader) == action and (not run.solo or solo_replay(f, run.reader))

    if (
        run.mode != "repeat"
        or not action
        or not run.desktop.confirmed_click(normalized((418, 120)), ready, settle=0.14)
    ):
        raise ValueError("Stadium continuation withheld. Check the floor and player count.")
    floor, button = action
    run.note(f"Stadium | {button} selected after Climb Floor {floor}")
    wait_vote(run)


def climb(run):
    """Move through the Stadium entrance and floor chooser in verified stages."""
    from aa_cli.navigation.party import await_public, join_public, public

    d, r = run.desktop, run.reader

    def press(point, guard):
        """Wait for a confirmed menu click to settle before reading the next stage."""
        if not d.confirmed_click(normalized(point), guard):
            raise ValueError("Stadium control changed. Click withheld.")
        run.wait(0.48)

    frame = run.frame = d.capture()
    pending = result_action(frame, r)
    if pending:
        d.deselect()
        run.wait(0.15)
        return continue_climb(run, pending)
    room = re.fullmatch(r"climb:floor([1-9]\d*)", line(r, frame, (22, 259, 172, 281)))
    if room and host(r, frame, int(room[1]), True):
        return start_room(run, int(room[1]))
    stage = screen(r, frame)
    if stage is None:
        travel_area(run, "Heaven's Stadium")
        run.wait(0.5)
        stage = screen(r, d.capture())
    actions = {
        "elevator": (323, 442),
        "privacy": (465 if run.solo else 335, 307),
        "play": (85, 297),
        "fight": (335, 307),
        "intro": (314, 360),
    }
    for _ in range(8):
        if public(run) and join_public(run):
            return
        if stage == "climb":
            break
        if stage not in actions:
            raise ValueError("No recognized Stadium selection. Open Stadium Fight.")
        run.note("Stadium | " + stage)

        def guard(f):
            """Reject a control if its surrounding menu changed during hover."""
            if screen(r, f) != stage:
                return False
            if stage == "privacy":
                return (
                    line(r, f, (416, 332, 516, 355)) == "private"
                    if run.solo
                    else line(r, f, (280, 332, 390, 355)) == "public"
                )
            return True

        press(actions[stage], guard)
        deadline = active_time(run, time.monotonic()) + (85 if stage == "privacy" else 6)
        while active_time(run, time.monotonic()) < deadline:
            new = screen(r, d.capture())
            if new in (*actions, "climb") and new != stage:
                stage = new
                break
            run.wait(0.3)
        else:
            raise ValueError("Stadium did not advance after " + stage)
    if stage != "climb":
        raise ValueError("Stadium Climb unavailable.")
    d.aim((0.84, 0.60))
    d.nudge()
    run.wait(0.45)
    floor = floor_number(r, d.capture())
    if not floor:
        raise ValueError("No readable Climb Floor button.")
    run.note(f"Stadium | Climb Floor {floor}")
    for attempt, point in enumerate(((425, 397), (385, 397), (405, 398)), 1):

        def same_floor(f):
            """Require the floor number to stay fixed as the pointer approaches."""
            run.frame = f
            return screen(r, f) == "climb" and floor_number(r, f) == floor

        if d.confirmed_click(normalized(point), same_floor, settle=0.21):
            run.note(f"Stadium | selected Floor {floor}")
            run.wait(0.48)
            break
        run.note(f"Stadium | Floor {floor} hover unconfirmed ({attempt}/3)")
        run.wait(0.2)
    else:
        raise ValueError(f"Stadium Floor {floor} could not be verified on hover. Click withheld.")
    if public(run):
        return await_public(run)
    for _ in range(13):
        if host(r, d.capture(), floor, run.solo):
            break
        run.wait(0.35)
    else:
        raise ValueError("Stadium host or floor unverified. Start withheld.")
    start_room(run, floor)


def start_room(run, floor):
    """Choose the requested party route and wait for a fresh start ballot."""
    from aa_cli.navigation.party import await_public, public

    if public(run):
        return await_public(run)
    d, r = run.desktop, run.reader
    for _ in range(4):
        if d.confirmed_click(normalized((335, 465)), lambda f: host(r, f, floor, run.solo), settle=0.14):
            break
        run.wait(0.25)
    else:
        raise ValueError("Stadium host check failed. Start withheld.")
    wait_vote(run)


def wait_vote(run):
    """Confirm the match has arrived and pass opening control to the gameplay loop."""
    d, r = run.desktop, run.reader
    run.note("Waiting for Stadium opening vote")
    deadline = active_time(run, time.monotonic()) + 100
    while active_time(run, time.monotonic()) < deadline:
        run.frame = d.capture()
        vote = ballot(run.frame, r)
        if vote and vote[0] == "start":
            run.launched_match = run.prestart = True
            return
        # A late join can miss the entire start ballot.
        if is_reference_frame(run.frame) and re.fullmatch(
            r"heaven'sstadiumclimb:floor[1-9]\d*", line(r, run.frame, (257, 20, 542, 49)).rstrip(".")
        ):
            from aa_cli.navigation.spawn import field_wave

            if field_wave(run.frame, r) and not result_action(run.frame, r):
                run.wait(0.35)
                fresh = d.capture()
                if (
                    line(r, fresh, (257, 20, 542, 49)) == line(r, run.frame, (257, 20, 542, 49))
                    and field_wave(fresh, r)
                    and not result_action(fresh, r)
                ):
                    run.frame = fresh
                    run.launched_match, run.prestart = True, False
                    run.note("Stadium | active floor confirmed after vote")
                    return
        run.wait(0.23)
    raise ValueError("Stadium opening vote missing.")
