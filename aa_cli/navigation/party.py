"""Read room controls and implement the requested party option.

A room is the staging screen before a match. Private play, solo play and
public queues have different controls. Check the chosen option before
starting and wait for evidence of a transition after sending input.
"""

import re
import time

import numpy as np

from aa_cli.config.fixed import normalized
from aa_cli.config.levels import MISTY_ROUTES
from aa_cli.desktop.control import active_time
from aa_cli.desktop.driver import WindowChanged
from aa_cli.vision.ballot import ballot, pair
from aa_cli.vision.field import blackout
from aa_cli.vision.reading import PanelText, is_reference_frame, read_letters, supports_lines
from aa_cli.vision.ryn import locate
from aa_cli.vision.signals import invitation
from aa_cli.vision.text import letters

from .popup import locate_popup, solve_popup
from .spawn import field_wave


def entry_frame(run):
    """Give an event route a fresh view after clearing any verified invitation."""
    from .results import capture, continuing

    run.frame = capture(run)
    run.desktop.last_lobby_click = None
    attempts = 0
    while not blackout(run.frame) and (close := invitation(run.frame)):
        if not continuing(run):
            raise InterruptedError("Finished before event invitation dismissal")
        attempts += 1
        run.frame = run.dismiss_invitation(run.frame, close, attempts)
    return run.frame


def event_press(run, point, verify, **options):
    """Submit a verified event control once, using fractions of the game window.

    A window change during release can hide a successful press. Let the caller
    watch for the next screen instead of sending the same request twice.
    """
    from .results import continuing

    def ready(frame):
        """Check Finish again after the hover and the potentially slow text read."""
        return continuing(run) and verify(frame) and continuing(run)

    if not continuing(run):
        raise InterruptedError("Finished before the next event action")
    try:
        return run.desktop.confirmed_click(point, ready, **options)
    except WindowChanged as change:
        run.recover_window(change)
        return change.press_sent


def friends_only(frame, reader):
    """Return checked, unchecked or unknown. An obscured check box is ambiguous."""
    if (
        not is_reference_frame(frame)
        or reader.line(frame, (484, 426, 565, 451), 0.72).lower().replace(" ", "") != "friendsonly"
    ):
        return None
    box = np.asarray(frame.crop((466, 429, 484, 447)).convert("RGB"))
    red = (box[:, :, 0] > 180).sum()
    check = box.min(2) > 170
    white = check.sum()
    tick = check[7:14, 3:9].sum() >= 5 and check[2:9, 9:16].sum() >= 5
    if red > 200 and white > 12:
        return True
    if white >= 20 and tick:
        # The glow beside Select dims the red fill during hover. Count
        # saturated red separately from white so a cursor on a dark,
        # unchecked box cannot stand in for the red background.
        fill = (box[:, :, 0] > 145) & (box[:, :, 1:].max(2) < 75)
        if red >= 135 or fill.sum() >= 135:
            return True
    # Current Walled City selector uses a dim red outline while unchecked.
    outline = (box[:, :, 0] > 75) & (box[:, :, 1] < 45) & (box[:, :, 2] < 45)
    dark_center = box[4:14, 4:14].max(2) < 60
    if white < 6 and (20 < red < 130 or (outline.sum() >= 30 and dark_center.all())):
        return False
    return None


def restrict_room(run, private=True, *, selector=None):
    """Change the setting only from a known state, then verify the requested state."""
    d = run.desktop
    state = friends_only(d.capture(), run.reader)
    if state is not None and state is not private:
        # Hover covers the small checkmark. Recheck the adjacent label
        # here and verify the box after moving the cursor away.
        if d.confirmed_click(
            normalized((475, 438)),
            lambda f: (
                (selector is None or selector(f))
                and run.reader.line(f, (487, 426, 565, 451), 0.64).lower().replace(" ", "") == "friendsonly"
            ),
        ):
            d.aim((0.51, 0.52))
            d.nudge()
            for delay in (0.24, 0.16):
                run.wait(delay)
                state = friends_only(d.capture(), run.reader)
                if state is private:
                    break
    if not private:
        if state is not False:
            raise ValueError("Cannot verify public settings for Find Match.")
        run.note("Friends Only off. Looking for Find Match")
        return
    if state is not True:
        raise ValueError("Friends Only could not be verified. Solo launch withheld.")
    run.note("Friends Only verified. Checking host count before Start")


def travelling(frame, reader):
    """Recognize the short transition banner before the old room disappears."""
    if not is_reference_frame(frame) or not supports_lines(reader):
        return False
    return reader.line(frame, (14, 37, 157, 68), 0.65).lower().startswith(("travelling", "traveling"))


def solo_host(frame, reader, *, panel=None):
    """Require the host label and a single occupant before launching alone."""
    if not is_reference_frame(frame):
        return False
    if panel is not None:
        return bool(
            panel.label((167, 303, 196, 324), 0.80, "1/4", count=True)
            and panel.label((59, 339, 149, 362), 0.75, "youhost")
        )
    count = reader.line(frame, (167, 303, 196, 324), 0.8).replace(" ", "")
    host = reader.line(frame, (59, 339, 149, 362), 0.75).lower().replace(" ", "")
    return count == "1/4" and host == "you(host)"


def start_solo(run, point):
    """Return True for a verified Start click or False if a transfer has already begun."""
    desktop, reader = run.desktop, run.reader
    # The host name and occupancy are drawn separately. Give both time
    # to appear, then check again after positioning the mouse. Another
    # player may have joined in the meantime.
    for _ in range(3):
        if solo_host(desktop.capture(), reader):
            break
        run.wait(0.22)
    if desktop.confirmed_click(normalized(point), lambda frame: solo_host(frame, reader)):
        run.note("Solo host verified. Starting match")
        run.wait(0.14)
        return True

    fresh = desktop.capture()
    if travelling(fresh, reader):
        run.note("Automatic transfer detected. Waiting for solo opening vote")
        return False

    def can_cancel(frame):
        """The matching Start and Cancel pair distinguishes this room from other dialogs."""
        return (
            bool(locate(frame, "StartStoryButton"))
            and reader.line(frame, (345, 506, 456, 545), 0.75).lower() == "cancel"
        )

    if can_cancel(fresh):
        desktop.confirmed_click(normalized((400, 526)), can_cancel)
    raise ValueError("Solo requires You (Host) and 1/4. Start withheld.")


def solo_vote(frame, reader):
    """Verify the start ballot is waiting for exactly one voter."""
    vote = ballot(frame, reader)
    return bool(
        vote
        and vote[0] == "start"
        and reader.line(frame, (375, 64, 425, 88), 0.75).replace(" ", "") == "0/1"
    )


def replay_count(frame, reader):
    """Read the exact party fraction, or None while the results row is unclear.

    The label and fraction are printed over the battlefield. On Walled
    City a bright effect just beyond the 1 looked like a trailing dash.
    If a wide read fails, verify the label and digits separately in the
    same 800 × 600 picture. Never guess a slash, zero or missing digit.
    """
    # Settings can stay behind the strip and bleed into the wider crop.
    for box in ((263, 151, 539, 182), (252, 148, 550, 185)):
        text = reader.line(frame, box, 0.75).lower().replace(" ", "")
        if match := re.fullmatch(r"waitingforplayers:?(\d+/\d+)", text):
            return match[1]
    if not is_reference_frame(frame):
        return None
    label = reader.line(frame, (263, 151, 493, 182), 0.75).lower().replace(" ", "")
    if label not in ("waitingforplayers:", "waitingforplayers"):
        return None
    count = reader.line(frame, (490, 151, 536, 178), 0.75).replace(" ", "")
    return count if re.fullmatch(r"\d+/\d+", count) else None


def solo_replay(frame, reader):
    """Require a single-player count on the results screen, including after hover."""
    return replay_count(frame, reader) == "0/1"


def fixed_start(frame, reader):
    """The green host Start and red Cancel buttons share a stable layout."""
    if not is_reference_frame(frame) or not supports_lines(reader):
        return False
    r, g, b = frame.getpixel((333, 458))[:3]
    if g < 160 or r > 125 or b > 130:
        return False
    return (
        reader.line(frame, (343, 445, 458, 485), 0.70).strip().lower() == "start"
        and reader.line(frame, (344, 506, 456, 545), 0.70).strip().lower() == "cancel"
    )


def play_here_visible(frame, reader):
    """Check the local start option at the known dialog positions."""
    for y in (356, 326):
        text = reader.line(frame, (278, y - 17, 396, y + 17), 0.70)
        if letters(text) == "playhere":
            return True
    return False


def public(run):
    """Read the explicit multiplayer choice for this run."""
    return getattr(run, "multiplayer", False) is True


def find_match(frame, reader, *, misty=False, stadium=False):
    """Return the Find Match click point only when Play Here is visible beside it."""

    def text(left, top, right, bottom):
        """Read one button title inside the supplied rectangle."""
        return read_letters(reader, frame, (left, top, right, bottom), 0.70)

    names = ("findmatch", "findamatch")
    if misty:
        # In the event layout the rightmost button is Auto. Use the
        # center only after identifying the left button and the heading.
        from aa_cli.vision.signals import mode_dialog

        panel = PanelText(frame, reader)
        if mode_dialog(frame, reader, panel=panel) and panel.label((350, 343, 450, 377), 0.70, *names):
            return (400, 326)
        return None
    if stadium:
        panel = PanelText(frame, reader)
        for y in (356, 326):
            if panel.label((278, y - 17, 396, y + 17), 0.70, "playhere") and panel.label(
                (405, y - 17, 528, y + 17), 0.70, *names
            ):
                return (465, y)
        return None
    for y in (356, 326):
        if text(278, y - 17, 396, y + 17) == "playhere" and text(405, y - 17, 528, y + 17) in names:
            return (465, y)
    # Misty Village: Play Here, Find Match, Auto. Find Match is in the middle.
    if text(236, 343, 337, 377) == "playhere" and text(350, 343, 450, 377) in names:
        return (400, 326)


def join_public(run):
    """Click a visible Find Match and wait for the match. False without a prompt."""
    level = getattr(run, "level", None)

    def locate_button(frame):
        """Use the original party layout on both the initial and hover pictures."""
        return find_match(
            frame,
            run.reader,
            misty=level in MISTY_ROUTES.values(),
            stadium=level == "Heaven's Stadium Climb",
        )

    point = locate_button(run.desktop.capture())
    if not point:
        return False
    if not event_press(run, normalized(point), lambda f: locate_button(f) == point):
        raise ValueError("Find Match prompt changed. No local launch sent.")
    wait_for_public_match(run)
    return True


NO_FIND_MATCH = "No Find Match button found. Nothing was started locally."


def await_public(run):
    """Allow the room prompt time to appear, without choosing a local fallback."""
    for _ in range(25):
        run.wait(0.4)
        if join_public(run):
            return
    raise ValueError(NO_FIND_MATCH)


def wait_for_public_match(run):
    """Handle the number popup. Otherwise only observe until a match is visible."""
    deadline = active_time(run, time.monotonic()) + 600
    run.note("Find Match clicked. Waiting for match controls")
    attempts = 0
    while active_time(run, time.monotonic()) < deadline:
        run.wait(0.4)
        try:
            frame = run.desktop.capture()
        except WindowChanged as change:
            run.recover_window(change)
            continue
        if blackout(frame):
            continue
        # A ready vote also has paired green/red buttons. Check the match
        # first so the lobby dialog handler cannot consume a start vote.
        words = field_wave(frame, run.reader)
        if words:
            run.frame, run.words = frame, words
            run.launched_match = True
            run.prestart = bool(pair(frame))
            run.note("Public match controls detected")
            return
        if locate_popup(frame):
            if attempts >= 3:
                raise ValueError("Number popup still open after 3 attempts.")
            try:
                attempts += solve_popup(run, frame)
            except WindowChanged as change:
                run.recover_window(change)
            continue
    raise ValueError("Find Match timed out. No local match started.")
