"""Separate daily and rotating Challenge entrances."""
import re
from math import dist

from aa_cli.vision.ballot import ballot
from aa_cli.vision.field import MatchOver, blackout
from aa_cli.desktop.driver import WindowChanged
from aa_cli.navigation.journey import claim_items, confirmed_lobby, replay_colors, reward_prompt, results_controls, travel_area
from aa_cli.vision.signals import lobby_icons, region_words
from aa_cli.config.levels import STORY
from aa_cli.config.fixed import CHALLENGE_LOBBY, normalized

WORLDS = {re.sub("[^a-z]", "", name.lower()) for name in STORY}



def capture(run):
    try:
        return run.desktop.capture()
    except WindowChanged as change:
        run.recover_window(change)
        return run.desktop.capture()


def key(word):
    return re.sub("[^a-z]", "", word.text.lower())


def action(words):
    if any("dailychallenge" in key(w) or key(w) == "daily" for w in words):
        return None
    if any(key(w) == "playhere" or key(w).startswith("join") for w in words):
        # Never keep walking while a chooser obscures the stage sign.
        return None
    signs = [w for w in words if key(w) in ("challenge", "challenges", "currentchallenge")]
    if not signs:
        doors = [w for w in words if .12 < w.y < .65 and
                 (key(w) in WORLDS or re.fullmatch(r"act\s*[1-6]", w.text.lower()))]
        if doors:
            door = min(doors, key=lambda w: abs(w.x-.5))
            return "approach", (door.x, door.y)
        return None
    for name in ("startchallenge", "enterchallenge"):
        buttons = [w for w in words if key(w) == name and .18 < w.x < .82 and .35 < w.y < .91]
        if buttons:
            if len(buttons) == 1:
                return name, (buttons[0].x, buttons[0].y)
            return None
    if len(signs) == 1 and .10 < signs[0].y < .65:
        return "approach", (signs[0].x, signs[0].y)


def room_action(frame, reader):
    def line(box):
        return re.sub("[^a-z]", "", reader.line(frame, box, .65).lower())
    if line((278,339,396,373)) == "playhere":
        return "playhere", (335/800, 326/600)
    if line((341,444,458,487)) == "start" and line((344,506,456,545)) == "cancel":
        # Keep the Roblox hand cursor outside the label during verification.
        return "start", (333/800, 465/600)


def walk_from_pad(run, x):
    # Move laterally without changing the heading used by subsequent teleports.
    if abs(x-.5) > .045:
        run.desktop.walk("A" if x < .5 else "D", min(1.25,abs(x-.5)*3.6))
        run.wait(.12)
    run.desktop.walk("W", 2.85)


def doorway_offset(frame):
    """A close, clipped Challenge door can lose both its map and Act labels."""
    import numpy as np
    rgb = np.asarray(frame.convert("RGB"), dtype=np.int16)[110:360, 112:688]
    r,g,b = np.moveaxis(rgb, 2, 0)
    purple = (b > 175) & (b-g > 58) & (b-r > 32) & (r > 69) & (r-g > 14)
    cols = np.flatnonzero(purple.sum(axis=0) > 65)
    if len(cols) >= 95:
        return (112 + float(np.median(cols))) / 800


def daily_sign(frame, reader):
    """Require the gold board and its title. Purple portals share map names."""
    import cv2
    import numpy as np
    from PIL import ImageOps
    r, g, b = np.asarray(frame.convert("RGB"), dtype=np.int16).transpose(2, 0, 1)
    gold = ((r > 220) & (g > 138) & (b < 155) & (g-b > 60)).astype("uint8")
    mask = cv2.dilate(gold, np.ones((5, 5), "uint8"))
    for x, y, width, height, area in cv2.connectedComponentsWithStats(mask)[2][1:]:
        if not (125 <= width <= 290 and 65 <= height <= 190 and y < 205 and area > 1800):
            continue
        center = int(x + width//2)
        def line(offset):
            mid = int(y + offset)
            crop = ImageOps.autocontrast(frame.crop((center-64, mid-10, center+64, mid+10)).convert("L"))
            return re.sub("[^a-z]", "", reader.line(crop, (0,0,128,20), .60).lower())
        title = next((d for d in (21, 40, 26, 34, 16, 46) if line(d) == "dailychallenge"), None)
        if title is None:
            continue
        # Cleared text can be distorted by perspective. Its green lettering
        # is an additional stop signal only inside the verified gold sign.
        green = (g > 155) & (r < 120) & (b < 130)
        status = green[y+title+15:y+title+52, center-65:center+65]
        cleared = (status.sum() >= 85 and (status.sum(axis=0)>0).sum() >= 55)
        if not cleared:
            cleared = any("cleared" in line(title+d) for d in (35, 28))
        return center/800, bool(cleared)


def gold_door(frame):
    """The gold doorway fills the view before the room prompt opens."""
    import numpy as np
    if getattr(frame, "size", None) != (800,600):
        return False
    r,g,b = np.asarray(frame.crop((113,85,686,383)).convert("RGB"),int).transpose(2,0,1)
    gold = (r>225) & (g>180) & (b<190) & (g-b>42)
    # The modal hides the lower portion. Check the exposed upper frame.
    upper = gold[:103]
    if upper.sum()>3500 and (upper.sum(0)>70).sum()>14 and (upper.sum(1)>16).sum()>90:
        return True
    return bool(gold.sum()>8000 and (gold.sum(0)>155).sum()>=8
                and (gold.sum(1)>16).sum()>185)


def find_daily(run):
    run.wait(.65)
    frame = capture(run)
    if not confirmed_lobby(frame,run.reader):
        raise ValueError("Challenge landing unavailable.")
    sign = daily_sign(frame, run.reader)
    if sign:
        x, cleared = sign
        if cleared:
            run.note("Daily Challenge already cleared. No match started")
            return False
        if abs(x-.5)<.17:
            walk_from_pad(run,x)
            return True
        raise ValueError("Daily sign off center. Restore the initial lobby view.")
    seen = False
    for step in range(6):
        if room_action(frame,run.reader) or not lobby_icons(frame):
            break
        run.desktop.walk("SA", .55 if step < 4 else .28)
        run.wait(.21)
        frame = capture(run)
        if gold_door(frame):
            seen = True
            run.note("Daily Challenge | gold doorway confirmed")
        if room_action(frame,run.reader):
            break
    if not seen:
        raise ValueError("Gold doorway unconfirmed. No room input sent.")
    return True


def enter(run):
    daily = getattr(run, "level", "") == "Daily Challenge"
    run.note("Finding the Daily Challenge" if daily else "Finding the current Challenge")
    travel_area(run, "Challenges")
    deadline = run.clock() + 120
    if daily and not find_daily(run):
        return False
    steps = 1 if daily else 0
    sent = set()
    from aa_cli.navigation.journey import public, join_public, NO_FIND_MATCH
    local_prompts = 0
    while run.clock() < deadline:
        run.wait(.27)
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
                run.desktop.walk("W", .32)
                steps += 1
            continue
        if not choice and not sent:
            if 0 < steps < 6 and lobby_icons(frame):
                x = doorway_offset(frame)
                if x is not None and abs(x-.5) > .14:
                    run.note(f"Challenge | sidestepping toward door at {x:.2f}")
                    run.desktop.walk("A" if x < .5 else "D", .32)
                    steps += 1
                    continue
            choice = action(region_words(frame, run.reader, (0,96,800,228))) if steps == 0 else None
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
                    run.desktop.walk(("A" if x < .5 else "D") if abs(x-.5)>.10 else "W", .32)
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
            if daily and name in ("start", "startchallenge"):
                title = run.reader.line(fresh,(23,256,203,282),.60)
                if re.sub("[^a-z]", "", title.lower()) != "dailychallenge":
                    return False
            again = room_action(fresh, run.reader) or action(run.reader(fresh))
            return again and again[0] == name and dist(point, again[1]) < .025

        if run.desktop.confirmed_click(point, verify):
            sent.add(name)
            deadline = run.clock() + 100
            run.note(f"Challenge | selected {name}")
            run.wait(.72)
    raise ValueError("Challenge entrance or opening vote unconfirmed. Check the lobby screen.")


def lobby_button(words):
    hits = [w for w in words if key(w) in ("returntolobby", "backtolobby", "lobby")
            and .1 < w.x < .9 and .12 < w.y < .9]
    if len(hits) == 1:
        return hits[0].x, hits[0].y


def result_lobby(frame, reader):
    # The two-button strip is also used by Mansion and Stadium.
    if hasattr(type(reader), "line") and not replay_colors(frame):
        title = reader.line(frame,(230,103,395,141),.70)
        if re.sub("[^a-z]", "", title.lower()) in ("returntolobby","backtolobby"):
            return normalized((311,120))
    if replay_colors(frame) and hasattr(type(reader), "line"):
        title = reader.line(frame, (142,104,307,137), .65)
        if re.sub("[^a-z]", "", title.lower()) in ("returntolobby", "backtolobby"):
            return normalized(CHALLENGE_LOBBY)
    return lobby_button(reader(frame))


def return_lobby(run):
    from aa_cli.gameplay.live import result_sheet

    def next_ready(frame):
        return bool(result_sheet(frame, run.reader)) and any(
            run.reader.line(frame, (left,377,375,414), .75).strip().lower() == "next"
            for left in (268,289))

    run.phase = "replay"
    run.navigating = True
    deadline = run.clock() + 150
    sent = False
    while run.clock() < deadline:
        run.wait(.45)
        run.frame = frame = capture(run)
        if blackout(frame):
            continue
        if confirmed_lobby(frame, run.reader):
            run.note("Challenge | lobby confirmed")
            return
        if sent:
            continue
        if not run.result_advanced and next_ready(frame):
            run.result_advanced = run.desktop.confirmed_click((362/800,395/600), next_ready)
            if run.result_advanced:
                claim_items(run)
            continue
        if not results_controls(frame, run.reader) and reward_prompt(frame, run.reader):
            claim_items(run)
            continue
        point = result_lobby(frame, run.reader)
        if point:
            def verify(fresh):
                again = result_lobby(fresh, run.reader)
                return again and dist(point, again) < .025
            sent = run.desktop.confirmed_click(point, verify)
    raise ValueError("Challenge lobby return unconfirmed. No Replay sent.")


def await_result(run):
    from aa_cli.gameplay.direct import panel, close_selected
    from aa_cli.gameplay.live import result_sheet
    run.note("Challenge | camera changed. Watching for results without tower clicks")
    while True:
        run.wait(.7)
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
    from aa_cli.gameplay.live import CameraMismatch
    while True:
        if enter(run) is False:
            return "Daily Challenge already cleared."
        run.note(f"Challenge {run.completed + 1} | opening vote")
        try:
            try:
                return run.play_field()
            except CameraMismatch:
                await_result(run)
        except MatchOver as result:
            run.completed += 1
            run.save_match(result)
            run.note(f"Challenge {run.completed} | {result}. Returning to lobby")
            return_lobby(run)
            if getattr(run, "level", "") == "Daily Challenge" and not re.search(
                    r"defeat|lost|loss", str(result), re.I):
                return str(result)
            if run.mode != "repeat":
                return str(result)
        run.reset_match()
