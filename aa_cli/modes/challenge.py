"""Enter the rotating or Daily Challenge and return through the lobby.

Both routes reuse Run.play_field(). Their difference is the entrance
and the condition for another trip. A cleared Daily stops even when
Repeat was selected. A rotating challenge can re-enter after results.
"""

import re
from math import dist

from aa_cli.config.fixed import PLAY_HERE, SIZE, normalized
from aa_cli.config.levels import STORY
from aa_cli.desktop.control import active_time
from aa_cli.gameplay.recovery import complete_match
from aa_cli.gameplay.resume import enter_with_recovery
from aa_cli.navigation.lobby import travel_area, walk_approach
from aa_cli.navigation.movement import WalkBlocked, checked_walk
from aa_cli.navigation.results import capture, return_lobby
from aa_cli.vision.ballot import ballot
from aa_cli.vision.field import MatchOver, blackout
from aa_cli.vision.reading import read_letters, region_words
from aa_cli.vision.results import results_controls
from aa_cli.vision.signals import confirmed_lobby, lobby_icons
from aa_cli.vision.text import letters

WORLDS = {letters(name) for name in STORY}


def action(words):
    """Choose the next rotating Challenge step while excluding Daily signs and other rooms."""
    if any("dailychallenge" in letters(w.text) or letters(w.text) == "daily" for w in words):
        return None
    if any(letters(w.text) == "playhere" or letters(w.text).startswith("join") for w in words):
        # Never keep walking while a chooser obscures the stage sign.
        return None
    signs = [w for w in words if letters(w.text) in ("challenge", "challenges", "currentchallenge")]
    if not signs:
        doors = [
            w
            for w in words
            if 0.12 < w.y < 0.65
            and (letters(w.text) in WORLDS or re.fullmatch(r"act\s*[1-6]", w.text.lower()))
        ]
        if doors:
            door = min(doors, key=lambda w: abs(w.x - 0.5))
            return "approach", (door.x, door.y)
        return None
    for name in ("startchallenge", "enterchallenge"):
        buttons = [w for w in words if letters(w.text) == name and 0.18 < w.x < 0.82 and 0.35 < w.y < 0.91]
        if buttons:
            if len(buttons) == 1:
                return name, (buttons[0].x, buttons[0].y)
            return None
    if len(signs) == 1 and 0.10 < signs[0].y < 0.65:
        return "approach", (signs[0].x, signs[0].y)


def room_action(frame, reader):
    """Identify a local staging prompt from the paired controls it displays."""
    if read_letters(reader, frame, (278, 339, 396, 373), 0.65) == "playhere":
        return "playhere", normalized(PLAY_HERE)
    if (
        read_letters(reader, frame, (341, 444, 458, 487), 0.65) == "start"
        and read_letters(reader, frame, (344, 506, 456, 545), 0.65) == "cancel"
    ):
        # Keep the Roblox hand cursor outside the label during verification.
        return "start", normalized((333, 465))


def walk_from_pad(run, x):
    """Use the sign's fraction of the window width to choose the path from the pad."""
    # The outer purple door is around x=0.15–0.21 in the login view. A short
    # sidestep followed by W hits the boxes beside it and loses the sign off
    # the left edge. Cross the pad diagonally instead. The shared lobby walk
    # releases both keys when the room chooser covers the middle of the view.
    # Daily only calls this helper for a centered gold door (within 0.17).
    if abs(x - 0.5) >= 0.25:
        walk_approach(run, [("AW" if x < 0.5 else "DW", 3.45)], 0, run.frame)
        return
    # Move laterally without changing the heading used by subsequent teleports.
    if abs(x - 0.5) > 0.045:
        checked_walk(run, "A" if x < 0.5 else "D", min(1.25, abs(x - 0.5) * 3.6))
        run.wait(0.12)
    checked_walk(run, "W", 2.85)


def doorway_offset(frame):
    """A close, clipped Challenge door can lose both its map and Act labels."""
    import numpy as np

    rgb = np.asarray(frame.convert("RGB"), dtype=np.int16)[110:360, 112:688]
    r, g, b = np.moveaxis(rgb, 2, 0)
    purple = (b > 175) & (b - g > 58) & (b - r > 32) & (r > 69) & (r - g > 14)
    cols = np.flatnonzero(purple.sum(axis=0) > 65)
    if len(cols) >= 95:
        return (112 + float(np.median(cols))) / 800


def daily_sign(frame, reader):
    """Require the gold board and its title. Purple portals share map names."""
    import cv2
    import numpy as np
    from PIL import ImageOps

    r, g, b = np.asarray(frame.convert("RGB"), dtype=np.int16).transpose(2, 0, 1)
    gold = ((r > 220) & (g > 138) & (b < 155) & (g - b > 60)).astype("uint8")
    mask = cv2.dilate(gold, np.ones((5, 5), "uint8"))
    for x, y, width, height, area in cv2.connectedComponentsWithStats(mask)[2][1:]:
        if not (125 <= width <= 290 and 65 <= height <= 190 and y < 205 and area > 1800):
            continue
        center = int(x + width // 2)

        def line(offset):
            """Read a candidate line at a vertical offset from the door marker."""
            mid = int(y + offset)
            crop = ImageOps.autocontrast(
                frame.crop((center - 64, mid - 10, center + 64, mid + 10)).convert("L")
            )
            return read_letters(reader, crop, (0, 0, 128, 20), 0.60)

        title = next((d for d in (21, 40, 26, 34, 16, 46) if line(d) == "dailychallenge"), None)
        if title is None:
            continue
        # Cleared text can be distorted by perspective. Its green lettering
        # is an additional stop signal only inside the verified gold sign.
        green = (g > 155) & (r < 120) & (b < 130)
        status = green[y + title + 15 : y + title + 52, center - 65 : center + 65]
        cleared = status.sum() >= 85 and (status.sum(axis=0) > 0).sum() >= 55
        if not cleared:
            cleared = any("cleared" in line(title + d) for d in (35, 28))
        return center / 800, bool(cleared)


def gold_door(frame):
    """The gold doorway fills the view before the room prompt opens."""
    import numpy as np

    if getattr(frame, "size", None) != SIZE:
        return False
    r, g, b = np.asarray(frame.crop((113, 85, 686, 383)).convert("RGB"), int).transpose(2, 0, 1)
    gold = (r > 225) & (g > 180) & (b < 190) & (g - b > 42)
    # The modal hides the lower portion. Check the exposed upper frame.
    upper = gold[:103]
    if upper.sum() > 3500 and (upper.sum(0) > 70).sum() > 14 and (upper.sum(1) > 16).sum() > 90:
        return True
    return bool(gold.sum() > 8000 and (gold.sum(0) > 155).sum() >= 8 and (gold.sum(1) > 16).sum() > 185)


def find_daily(run):
    """Locate the Daily entrance and check whether the reward was already earned."""
    run.wait(0.65)
    frame = capture(run)
    if not confirmed_lobby(frame, run.reader):
        raise ValueError("Challenge landing unavailable.")
    sign = daily_sign(frame, run.reader)
    if sign:
        x, cleared = sign
        if cleared:
            run.note("Daily Challenge already cleared. No match started")
            return False
        if abs(x - 0.5) < 0.17:
            walk_from_pad(run, x)
            return True
        raise ValueError("Daily sign off center. Restore the initial lobby view.")
    seen = False
    for step in range(6):
        if room_action(frame, run.reader) or not lobby_icons(frame):
            break
        checked_walk(run, "SA", 0.55 if step < 4 else 0.28)
        run.wait(0.21)
        frame = capture(run)
        if gold_door(frame):
            seen = True
            run.note("Daily Challenge | gold doorway confirmed")
        if room_action(frame, run.reader):
            break
    if not seen:
        raise WalkBlocked("Gold doorway unconfirmed. No room input sent.")
    return True


def enter(run):
    """Approach the correct doorway and hand over once its match is confirmed."""
    daily = getattr(run, "level", "") == "Daily Challenge"
    run.note("Finding the Daily Challenge" if daily else "Finding the current Challenge")
    travel_area(run, "Challenges")
    deadline = active_time(run) + 120
    if daily and not find_daily(run):
        return False
    steps = 1 if daily else 0
    sent = set()
    from aa_cli.navigation.party import NO_FIND_MATCH, join_public, public

    local_prompts = 0
    while active_time(run) < deadline:
        run.wait(0.27)
        run.frame = frame = capture(run)
        if blackout(frame):
            continue
        vote = ballot(frame, run.reader)
        if vote and vote[0] == "start":
            run.launched_match = run.prestart = True
            run.entering = False
            return
        if public(run) and join_public(run):
            run.entering = False
            return
        if sent.intersection(("start", "startchallenge")):
            continue
        choice = room_action(frame, run.reader)
        if daily and not choice:
            if not sent and steps < 4 and lobby_icons(frame) and daily_sign(frame, run.reader):
                checked_walk(run, "W", 0.32)
                steps += 1
            continue
        if not choice and not sent:
            # The teleport clears in a checkerboard pattern. A map label
            # can be readable before the lobby icons and the rest of the
            # doorway return. Never steer from that partial landing.
            if not steps and not lobby_icons(frame):
                continue
            if 0 < steps < 6 and lobby_icons(frame):
                x = doorway_offset(frame)
                if x is not None and abs(x - 0.5) > 0.14:
                    run.note(f"Challenge | sidestepping toward door at {x:.2f}")
                    checked_walk(run, "A" if x < 0.5 else "D", 0.32)
                    steps += 1
                    continue
            choice = action(region_words(frame, run.reader, (0, 96, 800, 228))) if steps == 0 else None
            if not choice:
                choice = action(run.reader(frame))
        if not choice:
            continue
        name, point = choice
        if name == "approach":
            if not sent and steps < 16 and lobby_icons(frame):
                run.note(f"Challenge approach {steps} | {point}")
                if steps == 0:
                    walk_from_pad(run, point[0])
                else:
                    x = point[0]
                    checked_walk(run, ("A" if x < 0.5 else "D") if abs(x - 0.5) > 0.10 else "W", 0.32)
                steps += 1
            continue
        if public(run) and name in ("playhere", "start", "startchallenge"):
            # These start a local room. Allow time for Find Match, never press them.
            local_prompts += 1
            if local_prompts >= 12:
                raise ValueError(NO_FIND_MATCH)
            continue
        if name in sent:
            continue

        def verify(fresh):
            """Confirm the same target on a new frame, checking the Daily title separately."""
            if daily and name in ("start", "startchallenge"):
                title = run.reader.line(fresh, (23, 256, 203, 282), 0.60)
                if letters(title) != "dailychallenge":
                    return False
            again = room_action(fresh, run.reader) or action(run.reader(fresh))
            return again and again[0] == name and dist(point, again[1]) < 0.025

        if run.desktop.confirmed_click(point, verify):
            sent.add(name)
            deadline = active_time(run) + 100
            run.note(f"Challenge | selected {name}")
            run.wait(0.72)
    if steps and not sent:
        raise WalkBlocked("Challenge entrance not confirmed after walking.")
    raise ValueError("Challenge entrance or opening vote unconfirmed. Check the lobby screen.")


def await_result(run):
    """Wait for results when the camera no longer supports reliable field clicks."""
    from aa_cli.gameplay.direct import close_selected, panel
    from aa_cli.vision.results import result_sheet

    run.note("Challenge | camera changed. Watching for results without tower clicks")
    while True:
        run.wait(0.7)
        run.frame = frame = capture(run)
        if blackout(frame):
            continue
        if panel(frame):
            close_selected(run, frame)
            continue
        result = result_sheet(frame, run.reader)
        if result or results_controls(frame, run.reader):
            raise MatchOver(result or "Results available")


def challenges(run):
    """Play, save the outcome and return to the lobby, stopping on a successful Daily."""
    from aa_cli.gameplay.errors import CameraMismatch

    while True:
        if enter_with_recovery(run, enter) is False:
            run.task_complete = True
            return "Daily Challenge already cleared."
        run.note(f"Challenge {run.completed + 1} | opening vote")
        try:
            try:
                return run.play_field()
            except CameraMismatch:
                await_result(run)
        except MatchOver as result:
            result = complete_match(run, result)
            run.note(f"Challenge {run.completed} | {result}. Returning to lobby")
            return_lobby(run)
            if getattr(run, "level", "") == "Daily Challenge" and not re.search(
                r"defeat|lost|loss", str(result), re.I
            ):
                run.task_complete = True
                return str(result)
            if run.mode != "repeat":
                return str(result)
        run.reset_match()
