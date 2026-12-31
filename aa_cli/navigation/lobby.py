"""Recognize lobby screens and reach a room without changing the camera.

LobbyScan reads likely menu locations first. A missing reading can trigger a
full text pass. Travel and walking helpers compare consecutive screenshots
after input, so a held movement key alone never proves that we arrived.
"""

import re
import time

import numpy as np
from PIL import Image, ImageStat

from aa_cli.config.fixed import AREA_TILES, PLAY, REGULAR, REGULAR_TILE, normalized
from aa_cli.desktop.control import active_time
from aa_cli.desktop.driver import WindowChanged
from aa_cli.navigation.party import travelling
from aa_cli.navigation.selector import (
    chooser,
    controls_in_menu,
    label,
    patch_change,
    regular_button,
    require_clear,
    room_count,
    room_menu,
    selector_scan,
    selector_title,
)
from aa_cli.storage.route_memory import ROUTES, RouteMemory
from aa_cli.vision.field import blackout
from aa_cli.vision.reading import (
    Word,
    is_reference_frame,
    read_letters,
    region_words,
    supports_lines,
    words_from_crop,
)
from aa_cli.vision.ryn import STORY_WALKS, locate
from aa_cli.vision.signals import central_notice, field_visible, invitation, lobby_icons, lobby_surface
from aa_cli.vision.text import letters

from .movement import WalkBlocked, checked_walk
from .spawn import field_wave, gear_visible, panel_visible


class LobbyScan:
    """Read the menu and hall without repeatedly decoding the chat and hotbar.

    A result is specific to the current 800 x 600 HUD. Returning None requests
    the ordinary full read in Run.read, including on other layouts or a fade.
    """

    def __init__(self, *, walk_retry=0):
        """Keep the route attempt number while discarding all previous screen readings."""
        self.walk_retry = walk_retry
        self.previous = None
        self.center = []
        self.started = None
        self.times = {}
        self.expect = "lobby"

    def read(self, frame, reader):
        """Read the likely controls for this stage. Return None to request a full scan."""
        if not is_reference_frame(frame):
            return None

        def line(rect):
            """Turn one known rectangle into a Word at its relative center."""
            x0, y0, x1, y1 = rect
            return Word(reader.line(frame, rect, 0.80), (x0 + x1) / 1600, (y0 + y1) / 1200)

        # Look inside the two controls that matter. The lobby remains
        # animated, so caching an entire background rarely saves any OCR.
        # Pick Teleport expands during the first few frames. Its lower
        # right tile lies below the old chooser, including on hall retries.
        if lobby_icons(frame) or self.expect in ("chooser", "hall"):
            # The tile briefly expands past its final size. Both layouts
            # include the same safe click inside the lower-right picture.
            for rect in ((420, 402, 605, 440), (421, 421, 643, 463)):
                w = line(rect)
                if regular_button([w]):
                    return [w]
        if self.expect == "chooser":
            # During expansion the same tile label passes through y=359.
            # Its current position cannot predict where a delayed click
            # will land. Return just the title so click_play waits a frame.
            for rect in ((345, 221, 466, 246), (307, 180, 494, 225)):
                title = line(rect)
                if label([title], "Pick Teleport"):
                    return [title]
        if self.expect in ("chooser", "hall"):
            for rect in (
                (410, 345, 496, 366),  # Small again as the picker closes.
                (410, 365, 539, 394),
                (453, 304, 605, 335),
                (452, 323, 610, 350),
                (456, 281, 606, 308),
            ):
                w = line(rect)
                if regular_button([w]):
                    return [w]
            if self.expect == "chooser":
                tile = region_words(frame, reader, (399, 206, 659, 383))
                if regular_button(tile):
                    return tile
        if locate(frame, "ModeCancel"):
            return None
        play = line((66, 304, 108, 321))
        areas = line((742, 480, 790, 500))
        sign = line((615, 174, 671, 196))
        if not room_count([sign]):
            sign = line((617, 175, 669, 195))
        if lobby_icons(frame) and (label([play], "play") or label([areas], "area", "areas")):
            play = Word("Play", *normalized(PLAY))
            areas = Word("Areas", 0.96, 0.81)
        if label([play], "play") and label([areas], "area", "areas"):
            # A centered modal or the chooser deserves its own read.
            if self.expect != "chooser" and not invite_cross(frame) and not center_modal(frame):
                return [play, areas, sign]
        if (
            self.expect == "hall"
            and room_count([sign])
            and not invite_cross(frame)
            and not center_modal(frame)
        ):
            return [sign, play, areas]
        if not label([play], "play"):
            return None
        if not label([areas], "areas", "area"):
            return None
        # Include the entire central modal, even when a loading message or
        # purchase prompt overlays the usual lobby controls. Only reuse OCR
        # when every pixel of this region is identical.
        left, top, right, bottom = 116, 54, 714, 545
        crop = frame.crop((left, top, right, bottom))
        if crop != self.previous:
            self.center = words_from_crop(frame, reader, crop, (left, top))
            self.previous = crop
        words = [play, areas, *self.center]
        if selector_title(words) or locate(frame, "ModeCancel"):
            return None  # Include outer world rows, scroll bars and Cancel.
        if not room_count(words):
            sign = line((617, 175, 669, 195))
            if room_count([sign]):
                words.append(sign)
        if invite_cross(frame):
            require_clear(words)
            invitation = [
                line(rect) for rect in ((605, 218, 758, 243), (603, 256, 756, 274), (642, 295, 719, 322))
            ]
            if not mansion_close(invitation, frame):
                return None
            words = [
                w for w in words if not (0.73 < w.x < 0.98 and 0.34 < w.y < 0.55 and label([w], "accept"))
            ] + invitation
        return words


def mark_route(run, step=None):
    """Record the first time each navigation milestone appeared."""
    scan = getattr(run, "lobby_scan", None)
    if not isinstance(scan, LobbyScan):
        return
    if scan.started is None:
        scan.started = active_time(run, time.monotonic())
    if step:
        scan.times.setdefault(step, round(active_time(run, time.monotonic()) - scan.started, 2))


def center_modal(frame, *, on_path=False):
    """Look for a dark dialog, allowing a verified entrance on a shadowed path."""
    # A dark neutral body over the playfield, including purchase dialogs.
    import numpy as np

    # Sampling every fifth row and column is enough for a large dialog. A neutral color has
    # similar red, green and blue values.
    a = np.asarray(frame.crop((226, 166, 574, 419)).convert("RGB"))[::5, ::5]
    hi, lo = a.max(axis=2), a.min(axis=2)
    dark = (hi < 103) & (hi - lo < 29)
    if dark.mean() <= 0.39:
        return False
    if not on_path:
        return True
    # With an event landmark visible, distinguish the neutral gray menu
    # from the dark blue pier and the green tree in front of the Misty
    # camera. The tree can briefly cover almost the entire center.
    neutral = dark & (hi - lo < 7)
    return (neutral.mean(axis=1) > 0.8).sum() >= 4


def walk_approach(run, steps, index, frame, *, heading=None, landmark=None, follow=None):
    """Follow consecutive lobby directions until a menu needs a closer look.

    Each step is a pair of movement keys and seconds. The returned index
    identifies the first unused step. Old recordings have one hold per
    step, so the caller can also resume from an intermediate stop.

    A landmark tells us whether the event is visible. With follow, it
    also supplies the entrance's horizontal position for the next turn.
    Event callers pass a fresh list so a partial step can be shortened
    for their next call. The caller reads menu text after release.
    """
    from .results import continuing

    # Raid doors hide the two lobby icon columns and put the world
    # selector at the far right. There may be no central dialog at all.
    had_icons = lobby_icons(frame)
    obscured = False

    def observe(f):
        """Use one landmark reading for both the shadow check and the next turn."""
        nonlocal obscured
        if not continuing(run) or blackout(f) or (had_icons and not lobby_icons(f)):
            return True, None
        x = landmark(f) if landmark else None
        # A player can cross the sign for a single sample on the dark pier.
        # Ignore only weak shadows then. A wide panel still stops at once,
        # and only a fresh position may extend the walk beyond its route.
        on_path = bool(x) or (follow is not None and not obscured)
        obscured = not x
        blocked = center_modal(f, on_path=on_path) or central_notice(f) or panel_visible(f)
        return blocked or bool(invitation(f)), x

    def interrupted(f):
        """A possible obstruction is enough to release the keys, never enough to click."""
        blocked, _ = observe(f)
        return blocked

    def direction(f):
        """A visible sign may refine the next direction after the first hold."""
        nonlocal index, obscured
        # Limit the shadow allowance to one sample per leg. Recordings
        # retain the turn frames but omit the checks between them.
        obscured = False
        keys, seconds = steps[index]
        if index and heading and (correction := heading(f)):
            keys, seconds = correction, min(seconds, 0.75)
        index += 1
        return keys, seconds

    def turn(f, elapsed):
        """Continue on a clear view. A popup at a waypoint also ends the hold."""
        if index == len(steps) and follow is None:
            return None
        blocked, x = observe(f)
        if blocked:
            return None
        if index < len(steps):
            return *direction(f), 0.0
        if x is not None and (step := follow(x)):
            return *step, 0.0

    if not continuing(run):
        raise InterruptedError("Finished before the next lobby walk")
    keys, seconds = direction(frame)
    next_leg = turn if index < len(steps) or follow is not None else None
    checked_walk(run, keys, seconds, stop_when=interrupted, next_leg=next_leg)
    # Only the last direction can be incomplete. Keep what remains of
    # an interrupted diagonal, for example. Once Summer is steering
    # directly from the sign it will choose a fresh direction instead.
    trace = getattr(run.desktop, "last_walk", None)
    fixed = index < len(steps) or follow is None
    if fixed and isinstance(steps, list) and isinstance(trace, dict) and trace.get("last_leg_ms"):
        last = trace["turns"][-1] if trace.get("turns") else trace
        remaining = last["requested_ms"] - trace["last_leg_ms"]
        if remaining >= 120:
            index -= 1
            steps[index] = (last["keys"], remaining / 1000)
    return index


def expect(run, stage):
    """Tell the next scan which stage of the trip is most likely visible."""
    if isinstance(getattr(run, "lobby_scan", None), LobbyScan):
        run.lobby_scan.expect = stage


def fixed_area(frame, reader, destination):
    """Use a known tile only when both the scroll position and title agree."""
    tile = AREA_TILES.get(destination)
    if not tile or not is_reference_frame(frame):
        return None
    # The scrollbar dims when the mouse leaves the grid. Verify both
    # ends of the rail as well as the requested label.
    rail = np.asarray(frame.crop((594, 186, 600, 438)).convert("L"))
    if (rail[:12].max(axis=1) > 105).sum() < 8 or (rail[-12:].max(axis=1) > 105).sum() > 3:
        return None
    box, point = tile
    title = reader.line(frame, box, 0.65)
    if letters(title) == destination.casefold().replace(" ", ""):
        return normalized(point)


def travel_area(run, destination=None):
    """Select a named lobby teleport."""
    desktop = run.desktop
    destination = destination or run.level

    def menu(frame):
        """Check that the Areas teleport list is visible."""
        return (
            is_reference_frame(frame)
            and read_letters(run.reader, frame, (195, 132, 574, 176), 0.75) == "areasclicktoteleport"
        )

    def card(frame):
        """Find one matching destination inside the visible part of the list."""
        words = region_words(frame, run.reader, (204, 184, 594, 440))
        hits = [w for w in words if letters(w.text) == letters(destination) and 195 < w.y * 600 < 431]
        return hits[0] if len(hits) == 1 else None

    lobby_read(run)
    if not menu(run.frame):
        if not desktop.confirmed_click(
            normalized((764, 475)), lambda f: is_reference_frame(f) and lobby_icons(f) and not invitation(f)
        ):
            raise ValueError("Open the lobby before selecting an area.")
        # The Areas grid bounces vertically at 460 ms on the live client.
        run.wait(0.56)
    for step in range(6):
        frame = desktop.capture()
        opened = menu(frame)
        fixed = fixed_area(frame, run.reader, destination) if opened else None
        if not step and (not opened or (destination in AREA_TILES and not fixed)):
            run.wait(0.09)
            frame = desktop.capture()
            opened = menu(frame)
            fixed = fixed_area(frame, run.reader, destination) if opened else None
        if not opened:
            break
        target = None if fixed else card(frame)
        if fixed or target:
            if fixed:
                run.note(f"Areas | fixed tile for {destination}")

            def same_card(f):
                """Reject the click if the list shifted under the cursor."""
                if not menu(f):
                    return False
                if fixed:
                    return fixed_area(f, run.reader, destination) == fixed
                fresh = card(f)
                return bool(fresh and abs(fresh.x - target.x) < 0.055 and abs(fresh.y - target.y) < 0.035)

            point = fixed or (target.x, min(0.716, target.y + 0.036))
            if not desktop.confirmed_click(point, same_card):
                raise ValueError("Area changed before selection. No teleport sent.")
            run.wait(0.56)
            if menu(desktop.capture()):
                run.wait(0.24)
                if menu(desktop.capture()):
                    raise ValueError("Areas menu stayed open. Teleport unconfirmed.")
            return f"Selected {destination}. Stopped before starting a match."
        if step == 5:
            break
        # Areas retains its scroll position across teleports. The first
        # three destinations are all visible at the top, Stadium at the bottom.
        direction = -1 if destination in ("Heaven's Stadium", "Misty Village") else 1
        edge = 434 if direction < 0 else 187
        if min(frame.getpixel((596, edge))[:3]) > 200:
            break
        if not desktop.confirmed_menu_tick(normalized((400, 315)), direction, menu):
            break
        run.wait(0.42)
    raise ValueError(f"Could not verify {destination} in Areas. No destination clicked.")


def lobby_read(run):
    """Read a navigation frame while handling loading and early match arrivals."""
    mark_route(run)
    if isinstance(getattr(run, "lobby_scan", None), LobbyScan) and supports_lines(run.reader):

        def scan(frame):
            """Choose a small lobby or wave read before falling back to full text detection."""
            if travelling(frame, run.reader):
                return [Word("Loading", 0.5, 0.5)]
            if lobby_surface(frame) or (
                lobby_icons(frame) and not field_visible(frame, gear_visible(frame))
            ):
                return run.lobby_scan.read(frame, run.reader)
            return field_wave(frame, run.reader) or run.lobby_scan.read(frame, run.reader)

        return run.read(scan=scan)
    return run.read()


def click_play(run, allow_direct=False):
    """One attempt shared by checkplay and the normal lobby route."""
    expect(run, "chooser")
    navigation_press(run, normalized(PLAY), "Play")
    title_frames = 0
    # Reading a half-sized card costs a full text scan and can give a
    # point above the button. The first two short waits fit one expansion.
    for delay in (0.20, 0.12, 0.2, 0.3, 0.35, 0.4, 0.45, 0.5):
        run.wait(delay)
        words = lobby_read(run)
        require_clear(words)
        if chooser(words):
            title_frames += 1
            if regular_button(controls_in_menu(words)) or title_frames >= 3:
                return words, True
            continue
        title_frames = 0
        # The old Empty doorway stays visible behind the expanding chooser.
        if allow_direct and (room_menu(words, run.frame) or (delay >= 0.2 and room_count(words))):
            return words, False
    return words, chooser(run.read_region((0.23, 0.32, 0.79, 0.63)))


def navigation_press(run, point, lobby_button=None):
    """Never replay a click blindly if the window changed during the press."""
    try:
        if lobby_button:
            if run.desktop.lobby_click(point, lobby_button) is False:
                return False
            mark_route(run, lobby_button)
        else:
            run.desktop.click(point)
    except WindowChanged as change:
        run.recover_window(change)
        # The next observation tells the caller whether the click registered.
        return False
    return True


def chooser_patch(frame):
    """Reduce the central picker to a small brightness image for comparison."""
    if isinstance(frame, Image.Image):
        return frame.crop((215, 226, 585, 346)).convert("L").resize((74, 24))
    return None


def rendered_hall(words, frame, faded, opened=None):
    """Require a fade or changed picker plus evidence the hall has rendered."""
    current = chooser_patch(frame)
    hud = label(words, "areas", "area") or label(words, "play") or locate(frame, "AreaText")
    scene = current is not None and ImageStat.Stat(current).stddev[0] >= 10
    return bool((faded and (hud or scene)) or (hud and patch_change(opened, current) >= 16))


def regular_destination(run):
    """Choose an interior point from the settled picker, including on direct entry.

    Positions are in the 800 by 600 reference view. Text-only readers
    describe the original menu. On a live client, recheck a moving label
    before falling back to the old layout, and never click a title alone.
    """
    tile = regular_button(controls_in_menu(getattr(run, "words", []) or []))
    can_read = is_reference_frame(run.frame) and supports_lines(getattr(run, "reader", None))
    previous = None
    for delay in (0, 0.12, 0.16, 0.22):
        if delay:
            run.wait(delay)
            words = lobby_read(run)
            require_clear(words)
            previous, tile = tile, regular_button(controls_in_menu(words))
        if tile and 0.52 < tile.x < 0.78 and 0.60 < tile.y < 0.77:
            return REGULAR_TILE
        if not can_read:
            return REGULAR
        if (
            previous
            and tile
            and 0.59 < tile.x < 0.75
            and 0.46 < tile.y < 0.58
            and abs(previous.y - tile.y) < 0.01
            and abs(previous.x - tile.x) < 0.01
        ):
            return REGULAR
    raise ValueError("Regular Stages did not settle in the teleport picker. No tile clicked.")


def enter_hall(run):
    """Retry only a still-open chooser. A fade does not send us back to Play."""
    expect(run, "hall")
    opened = chooser_patch(run.frame)
    for attempt in range(3):
        point = regular_destination(run)
        run.note(f"Click Regular Stages at {point}, attempt {attempt + 1}")
        before = run.transitions
        resumes = run.window_resumes
        navigation_press(run, normalized(point), "Regular Stages")
        run.note("Waiting for the Regular Stages teleport")
        clear = still_open = 0
        # Run.read pauses inside black frames and loading screens. Count only
        # observations of the UI after it returns.
        for poll in range(50):
            run.wait(0.08 if poll < 6 else 0.20)
            words = lobby_read(run)
            require_clear(words)
            faded = run.transitions != before
            if faded:
                run.desktop.last_lobby_click = None
            if chooser(words):
                clear = 0
                still_open += 1
                if still_open >= 12:
                    break
                continue
            still_open = 0
            if room_menu(words, run.frame) or room_count(words):
                return words
            # Accept a rendered hall with unreadable signs after a confirmed fade.
            # A window interruption can hide the entire fade. Require a changed
            # scene before accepting this alternative signal.
            restored = (
                run.window_resumes != resumes and patch_change(opened, chooser_patch(run.frame)) >= 16
            )
            rendered = rendered_hall(words, run.frame, faded or restored, opened)
            if rendered and (
                faded or not chooser(region_words(run.frame, run.reader, (184, 192, 632, 378)))
            ):
                clear += 1
                if clear >= (2 if faded else 3):
                    return words
                continue
            clear = 0
        else:
            raise ValueError(
                "The stage chooser closed but the hall never became visible. No movement sent."
            )
    raise ValueError("Regular Stages stayed open after three attempts. No movement sent.")


def doorway(frame):
    """Stop walking on a fade or on the appearance of the room menu."""
    # Keep OCR out of the key hold. The desktop releases every key before
    # a potentially long wait for an animation to end.
    return blackout(frame) or locate(frame, "ModeCancel") is not None


def mansion_close(words, frame):
    """Only the red X in the specific 800 x 600 Infinity Mansion invitation."""
    if not is_reference_frame(frame):
        return None
    panel = [w for w in words if 0.73 < w.x < 0.98 and 0.34 < w.y < 0.55]
    compact = letters("".join(w.text for w in panel))
    if "dontmissout" not in compact or "infinitymansion" not in compact or not label(panel, "accept"):
        return None
    return normalized((760, 216)) if invite_cross(frame) else None


def invite_cross(frame):
    """Check for the red background and light strokes of the invitation close button."""
    pixels = frame.crop((748, 205, 771, 227)).convert("RGB")
    red = light = 0
    for y in range(22):
        for x in range(23):
            r, g, b = pixels.getpixel((x, y))
            red += r > 170 and g < 100 and b < 115
            light += abs(abs(x - 11) - abs(y - 11)) <= 2 and min(r, g, b) > 185
    return red >= 190 and light >= 38


def signed_direction(words):
    """Report the sign's direction for diagnostics independently of the scripted walk."""
    signs = [
        w
        for w in words
        if 0.10 < w.x < 0.90
        and 0.13 < w.y < 0.62
        and re.fullmatch(r"empty(?: room)?(?:\s*\(?0\s*/\s*\d+\)?)?", w.text.strip(), re.IGNORECASE)
    ]
    if not signs:
        return None
    x = min(signs, key=lambda w: abs(w.x - 0.5)).x
    return "WD" if x > 0.59 else "WA" if x < 0.41 else "W"


def send_walk(run, keys, seconds, lead=0.0):
    """Hold the requested keys briefly and record rejected input for diagnostics."""
    mode = run.walk_monitor.mode
    kwargs = {"stop_when": doorway} if seconds > 0.5 else {}
    if lead:
        kwargs["lead"] = lead
    if mode == "virtual":
        kwargs["mode"] = "virtual"
    return checked_walk(run, keys, seconds, **kwargs)


def observe_walk(run, before, transitions, resumes, *, interrupted=False):
    """Link the before and after screenshots to the movement just attempted."""
    words = run.read(scan=lambda f: selector_scan(f, run.reader, lists=True))
    require_clear(words)
    if chooser(words):
        raise ValueError("Stage chooser reopened during the room walk.")
    selector = room_menu(words, run.frame)
    outcome = run.walk_monitor.record(
        getattr(run.desktop, "last_walk", None),
        before,
        run.frame,
        selector=selector,
        changed_window=interrupted or transitions != run.transitions or resumes != run.window_resumes,
    )
    return words, selector, outcome


def check_walk(run):
    """One bounded forward hold. Never navigate, select a stage or retry here."""
    words = run.read()
    require_clear(words)
    if (
        not room_count(words)
        or chooser(words)
        or room_menu(words, run.frame)
        or any("wave" in w.text.casefold() for w in words if w.y < 0.34)
    ):
        return "Stand in Regular Stages with an Empty door visible and the selector closed. No keys sent."
    run.note("Testing W in the stage hall")
    baseline = run.frame, run.transitions, run.window_resumes
    send_walk(run, "W", 0.8)
    run.wait(0.22)
    observe_walk(run, *baseline)
    return run.walk_monitor.report(run, run.walk_monitor.summary())


def stalled_walk(run):
    """Give a late menu time to appear before reporting that walking failed."""
    # The stage menu sometimes animates in after movement stops.
    words = wait_for_selector(run)
    if room_menu(words, run.frame):
        return words
    raise WalkBlocked(run.walk_monitor.summary() + ". Check for an open chat box or game menu.")


def walk_to_room(run, route, index):
    """Follow one route in short segments, observing the window between attempts."""
    run.note(f"Stage hall visible. Waiting for movement to unlock, route {index}")
    expect(run, "walk")
    # Let movement unlock after the teleport without breaking the hold.
    run.wait(0.24 if room_count(getattr(run, "words", [])) else 0.36)
    words = lobby_read(run)
    require_clear(words)
    close = mansion_close(words, run.frame)
    if close and not room_menu(words, run.frame) and not chooser(words):
        run.note("Closing the Infinity Mansion invitation")
        navigation_press(run, close)
        for delay in (0.09, 0.15, 0.25, 0.35):
            run.wait(delay)
            words = lobby_read(run)
            require_clear(words)
            if not mansion_close(words, run.frame):
                break
        else:
            raise ValueError("The Infinity Mansion invitation is still open. No movement sent.")
    if room_menu(words, run.frame):
        return words
    if chooser(words):
        raise ValueError("Stage chooser reopened before the room walk.")
    if signed_direction(words):
        mark_route(run, "Door sign")
    # Merge W -> WD (or S -> SD) into one hold. The keyboard loop checks
    # for a fade or the Cancel marker while the avatar keeps walking.
    legs = [(keys, duration, 0.0) for keys, duration in route]
    if len(legs) == 2 and legs[1][0].startswith(legs[0][0]):
        lead = legs[0][1]
        # Follow Ryn's fixed diagonal on both routes. A distant Empty label
        # can belong to the other room and must not steer the character.
        legs = [(legs[1][0], lead + legs[1][1], lead)]
    interruptions = 0
    retried = False
    for keys, duration, lead in legs:
        remaining = duration
        while remaining > 0.02:
            run.note(f"Walking {keys} | room route {index} | {run.walk_monitor.mode}")
            mark_route(run, "Walk")
            baseline = run.frame, run.transitions, run.window_resumes
            started = active_time(run, time.monotonic())
            interrupted = reached = False
            try:
                reached = send_walk(run, keys, remaining, lead)
                remaining = 0
            except WindowChanged as exc:
                # Never include time spent waiting for focus in movement time.
                elapsed = active_time(run, time.monotonic()) - started
                remaining -= elapsed
                lead = max(0.0, lead - elapsed)
                interruptions += 1
                if interruptions > 4:
                    raise ValueError(f"Window kept changing during the room walk. {exc}") from exc
                run.recover_window(exc)
                interrupted = True
            run.wait(0.15)
            words, selector, outcome = observe_walk(run, *baseline, interrupted=interrupted)
            if selector:
                return words
            if reached is True:
                return wait_for_selector(run)
            if interrupted and not (
                room_count(words)
                or label(words, "play")
                or label(words, "areas")
                or locate(run.frame, "AreaText")
            ):
                return wait_for_selector(run)
            if outcome == "still":
                if retried:
                    return stalled_walk(run)
                run.note("No hall movement detected. Waiting before one retry")
                run.wait(1.25)
                words = run.read()
                require_clear(words)
                if room_menu(words, run.frame):
                    return words
                if chooser(words) or not (
                    room_count(words) or (label(words, "play") and label(words, "areas"))
                ):
                    return stalled_walk(run)
                run.walk_monitor.mode = "virtual" if run.walk_monitor.mode == "scan" else "scan"
                retried = True
                remaining = duration
    return wait_for_selector(run)


def wait_for_selector(run):
    """Poll for the stage menu while the avatar settles at the doorway."""
    run.note("Waiting for the stage selector to open")
    started = active_time(run, time.monotonic())
    for attempt in range(12):
        run.wait(0.09 if attempt < 4 else 0.25)
        words = (
            lobby_read(run)
            if attempt < 2
            else run.read(scan=lambda f: selector_scan(f, run.reader, lists=True))
        )
        require_clear(words)
        if room_menu(words, run.frame) or chooser(words):
            break
        if (
            attempt >= 2
            and active_time(run, time.monotonic()) - started > 3
            and lobby_surface(run.frame, words)
        ):
            break
    return words


def measured_walk(run, route, index, memory):
    """Learn only from fresh confirmed key holds with a visible hall or destination."""
    if not isinstance(memory, RouteMemory) or not memory.enabled:
        return walk_to_room(run, route, index)
    previous = tuple(run.walk_monitor.events)
    resumes = run.window_resumes
    memory.last_attempt = index

    def observed(words):
        """Reject incomplete, interrupted or ambiguous evidence from any leg of the walk."""
        events = [e for e in run.walk_monitor.events if not any(e is old for old in previous)]
        if (
            not events
            or resumes != run.window_resumes
            or any(
                not e.get("all_down") or e.get("outcome") not in ("still", "changed", "selector")
                for e in events
            )
        ):
            return
        reached = room_menu(words, run.frame)
        # A pause or switching to the companion can end a hold early.
        # Without a selector, that is no evidence against the route.
        if not reached and any(e.get("hold_ms", 0) + 75 < e.get("requested_ms", 0) for e in events):
            return
        if reached or room_count(words):
            memory.observe(index, bool(reached))

    try:
        words = walk_to_room(run, route, index)
    except WalkBlocked as exc:
        if exc.__cause__ is None:
            observed(run.words)
        raise
    observed(words)
    return words


def fixed_hall(run, first_words):
    """Choose among three known walks, resetting at the hall before each alternate."""
    words = first_words
    routes = (*STORY_WALKS, (("D", 1.65), ("W", 2.94)))
    # A failed hold may have covered only part of the route. Start the
    # next walk at a verified landing, trying a different direction first.
    scan = getattr(run, "lobby_scan", None)
    retries = scan.walk_retry if isinstance(scan, LobbyScan) else 0
    memory = getattr(run, "route_memory", None)
    offset = retries % len(ROUTES)
    order = memory.order(retries) if isinstance(memory, RouteMemory) else ROUTES[offset:] + ROUTES[:offset]
    for attempt_number, index in enumerate(order):
        require_clear(words)
        if room_menu(words, run.frame):
            return
        # Re-enter through Play to reset position before each alternate route.
        direct = attempt_number == 0 and not retries
        if not direct or not room_count(words):
            opened = chooser(words)
            if not opened:
                for attempt in range(3):
                    run.note(f"Click Play at (86, 297), attempt {attempt + 1}")
                    before = run.transitions
                    words, opened = click_play(run, allow_direct=direct)
                    if opened or room_menu(words, run.frame) or (direct and room_count(words)):
                        break
                    if run.transitions != before:
                        # Some layouts go straight from Play to the hall.
                        if rendered_hall(words, run.frame, faded=True):
                            break
                        raise ValueError("Play faded out but the stage hall is unclear. No movement sent.")
                else:
                    raise ValueError(
                        "Play click sent, but the stage chooser could not be confirmed after three attempts. No movement sent."
                    )
            if opened:
                words = enter_hall(run)
            run.desktop.last_lobby_click = None
            if room_menu(words, run.frame):
                return
        words = measured_walk(run, routes[index - 1], index, memory)
        if room_menu(words, run.frame):
            return
    raise WalkBlocked("The scripted room routes did not reach the stage selector.")
