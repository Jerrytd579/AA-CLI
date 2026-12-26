"""Navigate only from recognizable lobby, selector, and match screens."""

import re
import time
import numpy as np
from dataclasses import dataclass

from PIL import Image, ImageChops, ImageStat

from aa_cli.vision.ballot import ballot, pair, purpose
from aa_cli.desktop.driver import WindowChanged
from aa_cli.vision.field import Word, blackout, loading_text
from aa_cli.config.fixed import (
    AREA_TILES, LEGEND_TAB,
    LEGEND_ACTS,
    MAP_ROWS,
    PLAY,
    PLAY_HERE,
    REGULAR,
    SELECT,
    START,
    STORY_ACTS,
    normalized,
)
from aa_cli.config.levels import STORY, PORTALS
from .movement import WalkBlocked
from .popup import locate_popup, solve_popup
from aa_cli.vision.ryn import (
    STORY_CONFIRM,
    STORY_PLAY_HERE,
    STORY_WALKS,
    first_page_point,
    locate,
    menu_scroll_hint,
)
from aa_cli.vision.signals import (
    FIELD,
    compact,
    field_visible,
    invitation,
    lobby_icons,
    lobby_surface,
    region_words,
)
from .spawn import countdown, field_wave, gear_visible


def label(words, *names):
    names = {"".join(n.casefold().split()) for n in names}
    matches = [w for w in words if "".join(w.text.casefold().split()) in names]
    return matches[0] if len(matches) == 1 else None


def controls_in_menu(words):
    return [w for w in words if 0.16 < w.x < 0.86 and 0.16 < w.y < 0.96]


def regular_button(words):
    direct = label(words, "regular stages", "regular stage")
    if direct:
        return direct
    # Some cards render their two-word titles on separate lines.
    for a in words:
        if a.text.strip().casefold() != "regular":
            continue
        for b in words:
            if (
                b.text.strip().casefold() in ("stage", "stages")
                and abs(a.x - b.x) < 0.07
                and 0 <= b.y - a.y < 0.09
            ):
                return Word("Regular Stages", (a.x + b.x) / 2, (a.y + b.y) / 2)
    return None


def act_row(words, act):
    found = [
        w
        for w in words
        if re.match(
            r"^(?:(?:raid|legend|story)\s*:\s*)?"
            + re.escape(act).replace(r"\ ", r"\s*")
            + r"(?:\s*[-:–].*)?$",
            w.text.strip(),
            re.IGNORECASE,
        )
    ]
    return found[0] if len(found) == 1 else None


@dataclass
class Target:
    name: str
    mode: str
    act: str

    @classmethod
    def parse(cls, text):
        raw = re.sub(r" (?:Act [1-6]|Infinite)$", "", text)
        act = text[len(raw) :].strip() or "Act 1"
        for mode in ("Raid", "Legend"):
            if raw.endswith(f" ({mode})"):
                return cls(raw[: -(len(mode) + 3)], mode, act)
        return cls(raw, "Story" if raw in STORY else raw, act)


def require_clear(words):
    text = " ".join(w.text.lower() for w in words if 0.15 < w.x < 0.85)
    if re.search(
        r"\b(victory|defeat|purchase|buy\s*robux|insufficient\s*tickets|complete previous raid stages|stage\s*is\s*locked|stage\s*locked)\b",
        text,
    ):
        raise ValueError("Unexpected result, locked stage or purchase screen during navigation.")


def vote_button(words, frame):
    # Handle "Vote start:" as well as the previous title spelling. A generic
    # Yes or an unrelated prompt cannot authorize a click.
    titles = [w for w in words if 0.26 < w.x < 0.74 and w.y < 0.56 and purpose(w.text)]
    if any("lose" in w.text.casefold() for w in words if 0.24 < w.x < 0.76 and w.y < 0.36):
        return None
    if len(titles) == 1 or locate(frame, "VoteStart") or locate(frame, "VoteStartLaptop"):
        yes = label([w for w in words if 0.2 < w.x < 0.8 and w.y < 0.58], "yes")
        center = pair(frame)
        if center:
            return Word("Yes", *normalized(center))
        if titles and purpose(titles[0].text) == "skip":
            return None
        return yes or Word("Yes", *normalized((350, 100)))
    return None


def world_heading(words, name):
    # The right-hand list always contains world names, even for other selections.
    pattern = re.escape(name).replace(r"\ ", r"\s*")
    return any(
        0.08 < w.x < 0.58
        and 0.08 < w.y < 0.74
        and re.fullmatch(
            r"(?:world\s*:\s*)?" + pattern + r"(?:\s*(?:\(unit level|\[).*)?",
            w.text.strip(),
            re.IGNORECASE,
        )
        for w in words
    )


def world_confirmed(run, words, name):
    return world_heading(words, name) or world_heading(run.read_region((0.08, 0.12, 0.58, 0.55)), name)


def act_coords(target):
    if target.act == "Infinite":
        return 288, 239, 0
    rows = STORY_ACTS if target.mode == "Story" else LEGEND_ACTS
    return rows[int(target.act.split()[-1]) - 1]


def selector_scan(frame, reader):
    if compact(frame) and hasattr(type(reader), "line"):
        words = region_words(frame, reader, (87, 65, 788, 547))
        if words and (selector_title(words) or room_menu(words, frame) or chooser(words)):
            return words
    return None


def selector_view(run, target, require_world=False):
    """A wheel event or a room animation can hide the selector temporarily."""
    for attempt in range(12):
        words = run.read(scan=lambda f: selector_scan(f, run.reader))
        require_clear(words)
        if not chooser(words):
            if require_world and world_confirmed(run, words, target.name):
                return words
            if not require_world and room_menu(words, run.frame):
                return words
        if attempt == 0:
            run.note(
                "Waiting for "
                + (target.name + " in the selected world heading" if require_world else "the room menu")
            )
        run.wait(0.12 if attempt < 5 else 0.25)
    if require_world:
        raise ValueError(f"Cannot verify {target.name} as the selected world. No act selected.")
    raise ValueError("The stage selector did not finish opening.")


def _visible_rows(run, words, target, world, *, enlarge=True):
    """Read each list separately. The heading and side panel can repeat names."""
    box = (0.58, 0.28, 0.98, 0.78) if world else (0.15, 0.30, 0.48, 0.73)
    names = tuple(MAP_ROWS[target.mode]) if world else ("Infinite", *(f"Act {i}" for i in range(1, 7)))
    wanted = target.name if world else target.act

    def rows(source):
        inner = [w for w in source if box[0] < w.x < box[2] and box[1] < w.y < box[3]]
        matches = {}
        for name in names:
            row = label(inner, name) if world else act_row(inner, name)
            if name == "Infinite":
                row = row or label(inner, "Infinity", "Infinite Mode", "Infinity Mode")
            if row:
                matches[name] = row
        return matches

    matches = rows(words)
    if enlarge and wanted not in matches:
        matches.update(rows(run.read_region(box)))
    return names, matches


def _list_changed(before, after, old, new, world):
    # The Roblox viewport can zoom behind a stationary menu. A changed scene
    # alone must never authorize further scrolling.
    shared = old.keys() & new.keys()
    if any(abs(old[name].y - new[name].y) > 0.025 for name in shared):
        return True
    if old and new and not shared:
        return True
    if shared:
        return False
    box = (587, 226, 745, 434) if world else (193, 230, 387, 388)

    def patch(frame):
        return frame.crop(box).convert("L").resize((64, 60), Image.Resampling.BOX)

    return patch_change(patch(before), patch(after)) > 13


def scroll_selector(run, point, direction, *, rows=None, world=True, target=None):
    """Verify the same visible list *after* moving and settling the pointer."""

    def still_open(frame):
        if blackout(frame):
            return False
        words = selector_scan(frame, run.reader) or run.reader(frame)
        require_clear(words)
        if loading_text(words) or chooser(words):
            return False
        anchored = room_menu(words, frame)
        if target is None:
            return bool(
                anchored and any(abs(w.x - point[0]) < 0.18 and abs(w.y - point[1]) < 0.15 for w in words)
            )
        if not world:
            anchored = world_heading(words, target.name)
        if not anchored:
            return False
        _, now = _visible_rows(run, words, target, world, enlarge=False)
        return any(
            name in rows
            and abs(row.y - rows[name].y) < 0.035
            and abs(row.y - point[1]) < 0.20
            and abs(row.x - point[0]) < 0.19
            for name, row in now.items()
        )

    if hasattr(type(run.desktop), "confirmed_menu_tick"):
        if not run.desktop.confirmed_menu_tick(point, direction, still_open):
            raise ValueError("The stage list changed under the pointer. No wheel input sent.")
    else:
        run.desktop.menu_tick(point, direction)


def world_thumb(frame):
    if not compact(frame):
        return None
    # Roblox rounds the three-pixel scrollbar left or right by a pixel.
    # Count contiguous bright pixels instead of averaging in the dark rail.
    pixels = np.asarray(frame.crop((784,203,790,455)).convert("L"))
    light = pixels >= 108
    bright = np.flatnonzero((light[:, :-2] & light[:, 1:-1] & light[:, 2:]).any(axis=1))
    if 28 <= len(bright) <= 175 and np.ptp(bright) <= len(bright)+2:
        return int(bright[0])
    return None


def quick_world(frame, reader, target, *, all_rows=False):
    if target.mode != "Story" or world_thumb(frame) is None:
        return None
    if reader.line(frame,(610,172,783,202),.75).replace(" ","").lower() != "selectworld":
        return None
    rgb = np.asarray(frame.crop((622,202,738,454)).convert("RGB"))
    r,g,b = rgb.transpose(2,0,1)
    ys = np.flatnonzero(((g>170)&(b>170)&(r<125)).sum(axis=1)>12)+202
    matches = []
    for group in np.split(ys,np.flatnonzero(np.diff(ys)>2)+1):
        if not 5 <= len(group) <= 20:
            continue
        y = round(float(group.mean()))
        # Artwork at the right of a row can read as extra letters.
        # Retry with a tighter crop, still requiring an exact world name.
        for height, right in ((10, 768), (8, 722)):
            text = reader.line(frame,(621,y-height,right,y+height),.70)
            key = text.lower().replace(" ","").strip(".,")
            name = next((n for n in (STORY if all_rows else (target.name,))
                         if key == n.lower().replace(" ","")), None)
            if name:
                matches.append(Word(name,.85,y/600))
                break
    if all_rows:
        return matches
    return matches if len(matches)==1 else None


def fast_seek(run, target, names, rows):
    if (not hasattr(type(run.desktop), "continue_list") or len(rows) < 2
            or not hasattr(type(run.reader), "line")):
        return None
    indices = [names.index(n) for n in rows]
    goal = names.index(target.name)
    gap = max(goal - max(indices), min(indices) - goal)
    if gap < 1 or target.mode != "Story":
        return None
    direction = -1 if goal > max(indices) else 1
    # One wheel notch moves roughly two rows. Use the measured table
    # from the top, and visible labels when resuming a scrolled list.
    ticks = min(11, (gap + 1) // 2)
    point = normalized((670,335))
    thumb = world_thumb(run.frame)
    if thumb is None:
        return None
    if thumb <= 3 and direction == -1:
        ticks = max(1, MAP_ROWS["Story"][target.name][2])
    if goal == len(names) - 1:
        ticks = 11
    def verified(frame):
        nonlocal thumb
        position = world_thumb(frame)
        if (position is None or invitation(frame) or
                run.reader.line(frame,(610,172,783,202),.75).replace(" ","").lower() != "selectworld"):
            return False
        if (position-thumb)*direction > 1:
            return False
        thumb = position
        return True
    if not verified(run.frame):
        return None
    run.note(f"Fast world search | {target.name} | up to {ticks} ticks")
    for i in range(ticks):
        prior = thumb
        send = run.desktop.continue_list if i else run.desktop.confirmed_menu_tick
        if not send(point, direction, verified):
            break
        if i and abs(thumb-prior) < 2:
            break
    # The list continues moving after the last wheel tick.
    run.wait(.38)
    words = run.read(scan=lambda f: quick_world(f, run.reader, target) or selector_scan(f,run.reader))
    require_clear(words)
    if not label(words,target.name) and not room_menu(words,run.frame):
        return selector_view(run,target)
    return words


def seek_row(run, target, world, words=None):
    """Use the scrollbar for long jumps, then verify the requested label."""
    row = MAP_ROWS[target.mode][target.name] if world else act_coords(target)
    name = target.name if world else target.act
    point = normalized(row[:2])
    # The title and Cancel marker can appear a few frames before the
    # scrolling rows. Never use their first appearance as a wheel target.
    if words is None:
        words = selector_view(run, target, require_world=not world)
    names, rows = _visible_rows(run, words, target, world, enlarge=False)
    if (world and len(rows)<2 and name not in rows and hasattr(type(run.desktop),"continue_list")
            and hasattr(type(run.reader),"line")):
        for delay in (.18, .16, .22):
            run.wait(delay)
            frame = run.desktop.capture()
            visible = quick_world(frame,run.reader,target,all_rows=True)
            if visible:
                run.frame = frame
                names, rows = _visible_rows(run, visible, target, True, enlarge=False)
                if name in rows or len(rows) >= 2:
                    break
    advanced = None
    if world and name not in rows:
        advanced = fast_seek(run, target, names, rows)
        if advanced is not None:
            words = advanced
            names, rows = _visible_rows(run, words, target, world, enlarge=False)
    if name not in rows:
        if world and advanced is None:
            # Fallback needs a stable reference before comparing list motion.
            words = selector_view(run, target)
        run.wait(0.075)
        words = selector_view(run, target, require_world=not world)
        names, rows = _visible_rows(run, words, target, world)
        if world and name not in rows and advanced is None:
            advanced = fast_seek(run,target,names,rows)
            if advanced is not None:
                names,rows = _visible_rows(run,advanced,target,world)
    # Ryn's ModeCancel is an independent checkpoint. Keep the extra
    # Regular Stages chooser needed by the newer lobby.
    marker = bool(locate(run.frame, "ModeCancel"))
    anchor = first_page_point(target, world, rows, marker)
    if anchor is not None:
        run.note(f"Story selector | {name} on the first page")
        return normalized(anchor)
    previous = None
    stalled = 0
    reversals = 0
    for step in range(15 if world else 5):
        if name in rows:
            found = rows[name]
            if abs(found.y - point[1]) > (0.035 if world else 0.022) or step:
                return found.x, found.y
            return point
        # Preserve the first-page world fallback. The selected heading must
        # still independently confirm the name before choosing an act.
        if world and not rows and step == 0 and row[2] == 0:
            return point
        if not world and target.act != "Infinite" and not rows and step == 0 and row[2] == 0:
            return point
        if not rows:
            raise ValueError(
                f"No readable rows in the {'world' if world else 'act'} list. No wheel input sent."
            )
        order = [names.index(key) for key in rows]
        goal = names.index(name)
        if order and min(order) < goal < max(order):
            raise ValueError(f"Cannot read {name} between the visible rows. No row clicked.")
        direction = (1 if goal < min(order) else -1) if order else (previous or (-1 if row[2] else 1))
        if previous and direction != previous:
            reversals += 1
            if reversals > 1:
                break
        previous = direction
        if world:
            pointer = (631, 312) if stalled else (667, 343)
        else:
            pointer = (313, 293) if stalled else (288, 330)
        if rows and not stalled:
            # Hover inside the row closest to the center of the scroll area.
            visible = min(rows.values(), key=lambda w: abs(w.y - 0.54))
            x_min, x_max = (608, 702) if world else (226, 345)
            pointer = (
                max(x_min, min(x_max, round(800 * visible.x))),
                max(250, min(392, round(600 * visible.y))),
            )
        before = run.frame
        run.note(f"Scrolling the {'world' if world else 'act'} list for {name} | tick {step + 1}")
        scroll_selector(run, normalized(pointer), direction, rows=rows, world=world, target=target)
        run.wait(0.32)
        if world and hasattr(type(run.reader), "line") and hasattr(type(run.desktop), "continue_list"):
            frame = run.desktop.capture()
            match = quick_world(frame, run.reader, target)
            if match and not invitation(frame):
                run.frame = frame
                return match[0].x, match[0].y
        words = selector_view(run, target, require_world=not world)
        _, fresh = _visible_rows(run, words, target, world)
        if name in fresh:
            return fresh[name].x, fresh[name].y
        changed = _list_changed(before, run.frame, rows, fresh, world)
        if not changed:
            stalled += 1
            # Stop at the first sign of camera movement behind a still menu.
            outer = (120, 86, 430, 180)
            background = patch_change(before.crop(outer).convert("L"), run.frame.crop(outer).convert("L"))
            if background > 22 or stalled >= 2:
                raise ValueError(
                    f"The {'world' if world else 'act'} list did not move for {name}. "
                    "Stopped scrolling to avoid camera zoom."
                )
        else:
            stalled = 0
        rows = fresh
    raise ValueError(f"Could not locate {name} in the open list. No row clicked.")


def choose_world(run, target, words=None):
    run.note("Select " + target.name + " from the world list")
    point = seek_row(run, target, True, words)
    # The right-side tournament invitation overlaps the Walled City row.
    if hasattr(type(run.desktop), "confirmed_click"):
        if not run.desktop.confirmed_click(point, lambda f: not blackout(f) and not invitation(f)):
            raise ValueError("World list was covered before selection.")
    else:
        run.desktop.click(point)
    run.wait(0.12)
    if (target.mode == "Story" and target.act == "Infinite" and compact(run.frame)
            and hasattr(type(run.reader),"line") and hasattr(type(run.desktop),"continue_list")):
        # Try the tight crops early, then once more at the original
        # animation deadline before invoking the slower selector scan.
        for delay in (.21, .09):
            run.wait(delay)
            frame = run.desktop.capture()
            title = run.reader.line(frame,(232,174,568,201),.72).split("(")[0].strip()
            act = run.reader.line(frame,(388,215,519,246),.75)
            if (title.casefold() == target.name.casefold() and
                    act.lower().replace(" ","") == "infinitemode" and world_thumb(frame) is not None):
                run.frame = frame
                return [Word(title,.45,.31),Word(act,.56,.38)]
    return selector_view(run, target, require_world=True)


def select_fixed(run, target):
    """Recheck the selector before retrying any interrupted row selection."""
    for attempt in range(3):
        try:
            return select_rows(run, target)
        except WindowChanged as exc:
            if attempt == 2:
                raise
            run.recover_window(exc)


def select_rows(run, target):
    """World and act clicks use fresh menu frames after each scroll."""
    run.note("Room reached. Waiting for the world list")
    words = run.words
    if not selector_title(words) or chooser(words) or not room_menu(words, run.frame):
        run.wait(0.06)
        words = selector_view(run, target)
    run.ryn_selector = target.mode == "Story" and bool(locate(run.frame, "ModeCancel"))
    tab = label(controls_in_menu(words), target.mode, target.mode + " stages", target.mode + " mode")
    if target.mode == "Legend" and (not tab or (
            compact(run.frame) and abs(tab.x*800-701) < 50 and abs(tab.y*600-140) < 18)):
        tab = Word("Legend", *normalized(LEGEND_TAB))
    if tab:
        run.note("Open " + target.mode + " stage list")
        run.desktop.click((tab.x, tab.y))
        run.wait(0.22)
        words = selector_view(run, target)
    if not world_heading(words, target.name):
        words = choose_world(run, target, words)
        if target.act == "Infinite" and selected_act(words) == "Infinite" and world_heading(words,target.name):
            run.note(f"Verified {target.name}. Infinite already selected")
            return
    # The detail pane slides up by a whole act row after the world click.
    # Never use the first moving frame for a coordinate or scroll decision.
    if target.mode == "Story" and compact(run.frame) and hasattr(type(run.reader), "line"):
        run.wait(0.18)
        words = selector_view(run, target, require_world=True)
        if selected_act(words) == target.act:
            run.note(f"Verified {target.name}. {target.act} already selected")
            return
    run.note(f"Verified {target.name}. Selecting {target.act}")
    point = seek_row(run, target, False, words)
    run.desktop.click(point)
    run.wait(0.36)


def selected_act(words):
    """Read the detail title or host summary, never the scrollable list."""
    for w in words:
        if not (0.49 < w.x < 0.65 and 0.34 < w.y < 0.47
                or 0.03 < w.x < 0.22 and 0.42 < w.y < 0.48):
            continue
        key = re.sub(r"\s+", "", w.text.casefold())
        if key in ("infinite", "infinity", "infinitemode", "infinitymode"):
            return "Infinite"
        if re.fullmatch(r"act[1-6]", key):
            return "Act " + key[-1]
    return None


def check_selection(words, target):
    if target.mode == "Story" and (selector_title(words) or label(words, "Start", "Select")):
        actual = selected_act(words)
        if actual and actual != target.act:
            raise ValueError(f"Selected {actual} instead of {target.act}. Launch withheld.")
    if not world_heading(words, target.name) and any(
        name != target.name and world_heading(words, name) for name in MAP_ROWS[target.mode]
    ):
        raise ValueError(f"The selected world changed before launching {target.name}.")
    for w in words:
        if not (0.15 < w.x < 0.85):
            continue
        match = re.fullmatch(
            r"(?:selected\s+(?:act\s*:?\s*)?|act\s*:\s*)(?:act\s*)?(\d+|infinite)",
            w.text.strip(),
            re.IGNORECASE,
        )
        if match and match[1].casefold() != target.act.split()[-1].casefold():
            raise ValueError(f"The selected act differs from {target.act}.")


def friends_only(frame, reader):
    if not compact(frame) or reader.line(frame,(484,426,565,451),.72).lower().replace(" ","") != "friendsonly":
        return None
    box = np.asarray(frame.crop((466,429,484,447)).convert("RGB"))
    red = (box[:,:,0]>180).sum()
    white = (box.min(2)>170).sum()
    check = box.min(2) > 170
    tick = check[7:14,3:9].sum() >= 5 and check[2:9,9:16].sum() >= 5
    if (red > 200 and white > 12) or (red >= 135 and white >= 20 and tick):
        return True
    # Current Walled City selector uses a dim red outline while unchecked.
    outline = (box[:,:,0] > 75) & (box[:,:,1] < 45) & (box[:,:,2] < 45)
    dark_center = box[4:14,4:14].max(2) < 60
    if white < 6 and (20 < red < 130 or (outline.sum() >= 30 and dark_center.all())):
        return False
    return None


def restrict_room(run, private=True):
    d = run.desktop
    state = friends_only(d.capture(),run.reader)
    if state is not None and state is not private:
        # Hover covers the small checkmark. Recheck the adjacent label
        # here and verify the box after moving the cursor away.
        if d.confirmed_click(normalized((475,438)),lambda f:
                run.reader.line(f,(487,426,565,451),.64).lower().replace(" ","") == "friendsonly"):
            d.aim((.51,.52))
            d.nudge()
            for delay in (.24, .16):
                run.wait(delay)
                state = friends_only(d.capture(),run.reader)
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
    if not compact(frame) or not hasattr(type(reader), "line"):
        return False
    return reader.line(frame, (14,37,157,68), .65).lower().startswith(("travelling", "traveling"))


def solo_host(frame,reader):
    if not compact(frame):
        return False
    count = reader.line(frame,(167,303,196,324),.8).replace(" ","")
    host = reader.line(frame,(59,339,149,362),.75).lower().replace(" ","")
    return count == "1/4" and host == "you(host)"


def solo_vote(frame,reader):
    vote = ballot(frame,reader)
    return bool(vote and vote[0] == "start" and
                reader.line(frame,(375,64,425,88),.75).replace(" ","") == "0/1")


def solo_replay(frame,reader):
    # Settings can stay behind the strip and bleed into the wider crop.
    for box in ((263,151,539,182), (252,148,550,185)):
        text = reader.line(frame, box, .75).lower().replace(" ", "")
        if re.fullmatch(r"waitingforplayers:?\d+/\d+", text):
            return bool(
                re.fullmatch(r"waitingforplayers:?0/1", text))
    return False


def fixed_start(frame, reader):
    """The green host Start and red Cancel buttons share a stable layout."""
    if not compact(frame) or not hasattr(type(reader), "line"):
        return False
    r,g,b = frame.getpixel((333,458))[:3]
    if g < 160 or r > 125 or b > 130:
        return False
    return (reader.line(frame,(343,445,458,485),.70).strip().lower() == "start"
            and reader.line(frame,(344,506,456,545),.70).strip().lower() == "cancel")


def play_here_visible(frame, reader):
    for y in (356,326):
        text = reader.line(frame,(278,y-17,396,y+17),.70)
        if re.sub("[^a-z]", "", text.lower()) == "playhere":
            return True
    return False



def public(run):
    return getattr(run, "multiplayer", False) is True


def find_match(frame, reader):
    """Return the Find Match click point only when Play Here is visible beside it."""
    def text(left, top, right, bottom):
        return re.sub("[^a-z]", "", reader.line(frame, (left, top, right, bottom), .70).lower())

    names = ("findmatch", "findamatch")
    for y in (356, 326):
        if text(278, y-17, 396, y+17) == "playhere" and text(405, y-17, 528, y+17) in names:
            return (465, y)
    # Misty Village: Play Here, Find Match, Auto. Find Match is in the middle.
    if text(236, 343, 337, 377) == "playhere" and text(350, 343, 450, 377) in names:
        return (400, 326)


def join_public(run):
    """Click a visible Find Match and wait for the match. False without a prompt."""
    point = find_match(run.desktop.capture(), run.reader)
    if not point:
        return False
    if not run.desktop.confirmed_click(normalized(point),
            lambda f: find_match(f, run.reader) == point):
        raise ValueError("Find Match prompt changed. No local launch sent.")
    wait_for_public_match(run)
    return True


NO_FIND_MATCH = "No Find Match button found. Nothing was started locally."


def await_public(run):
    for _ in range(25):
        run.wait(.4)
        if join_public(run):
            return
    raise ValueError(NO_FIND_MATCH)


def wait_for_public_match(run):
    """Handle the number popup. Otherwise only observe until a match is visible."""
    deadline = time.monotonic() + 600
    run.note("Find Match clicked. Waiting for match controls")
    attempts = 0
    while time.monotonic() < deadline:
        run.wait(.4)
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


def launch_control(run, words):
    """Follow Select → Play Here → Start, including clients that skip a step."""
    menu = controls_in_menu(words)
    if public(run):
        point = find_match(run.frame, run.reader)
        if point:
            return 2, point, "Find Match"
        if label(menu, "play here", "find match", "find a match", "start"):
            return None
    play_here = label(menu, "play here")
    if play_here:
        return 2, STORY_PLAY_HERE if getattr(run, "ryn_selector", False) is True else PLAY_HERE, "Play Here"
    # launch_scan emits the exact host position after checking Start and Cancel.
    button = label(menu, "start", "start game", "start match")
    if button and compact(run.frame) and abs(button.x*800-400) < 45 and abs(button.y*600-465) < 18:
        return 3, START, "Start the selected match"
    start = locate(run.frame, "StartStoryButton")
    if start:
        # Our masks already report client coordinates, without window chrome.
        return 3, (round(start.x * 800), round(start.y * 600)), "Start the selected match"
    if button:
        return 3, START, "Start the selected match"
    if room_menu(words, run.frame) or label(menu, "confirm", "select", "select stage"):
        return (
            1,
            STORY_CONFIRM if getattr(run, "ryn_selector", False) is True else SELECT,
            "Confirm selected stage",
        )
    return None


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


def launch_scan(run, frame, step, poll):
    """Small action labels while the launch dialog advances. No guessed clicks."""
    reader = run.reader
    if not compact(frame) or not hasattr(type(reader), "line"):
        return None
    if step == 0 and isinstance(getattr(run, "level", None), str) and run.level.endswith(" Infinite"):
        # Read the selected detail pane only when its title, act, enabled
        # Select control, and side list independently agree.
        target = Target.parse(run.level)
        if world_thumb(frame) is not None and not invitation(frame):
            title = reader.line(frame,(232,174,568,201),.78).split("(")[0].strip()
            mode = reader.line(frame,(388,215,519,246),.75)
            button = reader.line(frame,(358,420,443,456),.75)
            r,g,b = frame.getpixel((350,437))[:3]
            if (title.casefold() == target.name.casefold()
                    and mode.lower().replace(" ","") == "infinitemode"
                    and button.casefold() == "select" and g > 145 and max(r,b) < 135):
                return [Word(title,.45,.31), Word(mode,.56,.38), Word("Select",.5,.73)]
    if step == 1 and reader.line(frame,(278,339,396,373),.75).lower().replace(" ","") == "playhere":
        return [Word("Play Here", .42, .54)]
    if step == 2 and (fixed_start(frame, reader) or locate(frame, "StartStoryButton")):
        return [Word("Start", .50, .775)]
    if lobby_surface(frame) or locate(frame, "ModeCancel"):
        return None
    field = field_wave(frame, reader)
    if field:
        return field
    if pair(frame) and (locate(frame, "VoteStart") or locate(frame, "VoteStartLaptop")):
        return [Word("Vote start", 0.5, 0.09)]
    if step >= 3:
        if locate(frame, "StartStoryButton"):
            return [Word("Start", 0.50, 0.775)]
        # A missing HUD is common during server transfer. Don't run a full
        # detector on every animated frame. Periodically check for errors.
        if poll % 7:
            return [Word("Awaiting match", 0.5, 0.5)]
        return None
    if step:
        if locate(frame, "StartStoryButton"):
            return [Word("Start", 0.5, 0.775)]
        if step == 1 and play_here_visible(frame,reader):
            return [Word("Play Here", 0.42, 0.54)]
    # The first confirmation still checks the chosen world, act and lock.
    return None


# Preserve legacy recording names while matching the live Areas labels.
SPECIAL_AREAS = {"Infinity Castle": "Infinity Mansion", "Raid": "Raids"}


def enter_match(run):
    if run.level == "Infinity Castle":
        from aa_cli.modes.mansion import enter
        return enter(run)
    if run.level == "Heaven's Stadium Climb":
        from aa_cli.modes.stadium import climb
        return climb(run)
    target = Target.parse(run.level)
    desktop = run.desktop
    multiplayer = public(run)
    if (multiplayer and run.level not in PORTALS and target.name not in MAP_ROWS.get(target.mode, {})
            and not (target.mode == "Raid" and compact(desktop.capture()))):
        raise ValueError(NO_FIND_MATCH)
    if target.mode == "Raid" and compact(desktop.capture()):
        from aa_cli.modes.raids import approach, choose
        approach(run)
        return choose(run,target)
    deadline = time.monotonic() + 210
    mapped = acted = launched = False
    world_verified = False
    mode_chosen = False
    visited = False
    repeats = {}
    scrolls = {"world": 0, "act": 0}
    last = None
    still = 0
    sweeps = 0
    fixed = target.name in MAP_ROWS.get(target.mode, {})
    approach_count = 0
    launch_step = 0
    launch_poll = 0
    last_launch = 0.0
    clock = getattr(run, "clock", time.monotonic)

    def click(control, step, delay=0.65):
        repeats[step] = repeats.get(step, 0) + 1
        if repeats[step] > 4:
            raise ValueError(f"Lobby did not advance after {step}")
        run.note(step)
        navigation_press(run, (control.x, control.y))
        run.wait(delay)

    while time.monotonic() < deadline:
        if fixed and acted:
            launch_poll += 1
            words = run.read(
                scan=lambda f, step=launch_step, poll=launch_poll: launch_scan(run, f, step, poll)
            )
        else:
            words = lobby_read(run) if fixed else run.read()
        require_clear(words)
        lobby = lobby_surface(run.frame, words)
        if lobby and run.level in PORTALS and not acted:
            if getattr(run, "positions_from", None):
                raise ValueError("Cannot resume a portal from the lobby")
            from aa_cli.modes.portal import open_portal
            open_portal(run, run.level)
            if multiplayer:
                return
            acted = visited = launched = True
            run.wait(.8)
            continue
        may_enter = not lobby and (launched or not visited or (fixed and acted))
        if FIELD in words and may_enter:
            run.launched_match = bool(visited or launched or pair(run.frame))
            run.prestart = bool(pair(run.frame))
            mark_route(run, "Match HUD")
            run.note("Match detected from the visible game controls")
            return
        # Arrival at the initial ballot is the handoff to field setup.
        # Never answer it here, including on the legacy OCR and mask paths.
        if may_enter and ((countdown(words) and gear_visible(run.frame)) or vote_button(words, run.frame)):
            run.launched_match = True
            run.prestart = True
            return
        if not lobby and any(
            w.y < 0.34 and 0.15 < w.x < 0.85 and re.search(r"\bwave\s*[:#-]?\s*\d+", w.text, re.IGNORECASE)
            for w in words
        ):
            if visited and not (launched or (fixed and acted)):
                raise ValueError("Entered a match before the requested selection could be confirmed.")
            run.launched_match = visited or launched
            return
        if fixed and not (acted or launched):
            fixed_hall(run, words)
            mark_route(run, "Room")
            run.desktop.last_lobby_click = None
            select_fixed(run, target)
            visited = acted = True
            deadline = time.monotonic() + 210
            continue
        if fixed and acted:
            check_selection(words, target)
            control = None if label(words, "Awaiting match") else launch_control(run, words)
            if control and (
                control[0] > launch_step or (control[0] == launch_step and clock() - last_launch > 0.85)
            ):
                launch_step, point, name = control
                if (target.mode == "Story" and target.act == "Infinite" and launch_step == 1
                        and compact(run.frame) and hasattr(type(run.reader), "line")):
                    title = run.reader.line(run.frame, (388, 215, 519, 246), 0.70)
                    if (selected_act(words) or selected_act([Word(title, 0.56, 0.38)])) != "Infinite":
                        raise ValueError("Cannot verify Infinite Mode in the detail pane. Launch withheld.")
                if multiplayer:
                    if launch_step == 1:
                        restrict_room(run, private=False)
                    elif launch_step == 2 and join_public(run):
                        return
                    else:
                        raise ValueError(NO_FIND_MATCH)
                if getattr(run,"solo",False) is True and launch_step == 1:
                    restrict_room(run)
                if getattr(run,"solo",False) is True and launch_step == 3:
                    for retry in range(3):
                        if solo_host(desktop.capture(),run.reader):
                            break
                        run.wait(.22)
                    if not desktop.confirmed_click(normalized(point), lambda f: solo_host(f,run.reader)):
                        fresh = desktop.capture()
                        if travelling(fresh, run.reader):
                            run.note("Automatic transfer detected. Waiting for solo opening vote")
                            launched = True
                            last_launch = clock()
                            continue
                        if locate(fresh,"StartStoryButton") and run.reader.line(
                                fresh,(345,506,456,545),.75).lower()=="cancel":
                            desktop.confirmed_click(normalized((400,526)),lambda f:
                                bool(locate(f,"StartStoryButton")) and
                                run.reader.line(f,(345,506,456,545),.75).lower()=="cancel")
                        raise ValueError("Solo requires You (Host) and 1/4. Start withheld.")
                    run.note("Solo host verified. Starting match")
                    run.wait(.14)
                else:
                    click(Word(name, *normalized(point)), name, {1: 0.39, 2: 0.27, 3: 0.12}[launch_step])
                last_launch = clock()
                mark_route(run, name)
                launched = True
                if launch_step == 3:
                    run.note("Waiting for match controls or a start vote")
            else:
                run.wait(0.09 if launch_step >= 3 else 0.13)
            continue
        if launched:
            start = (
                label(words, "play here")
                or label(controls_in_menu(words), "start", "start game", "start match")
                or locate(run.frame, "StartStoryButton")
            )
            if start:
                click(start, "Start the selected match")
            else:
                run.wait(0.8)
            continue
        menu = controls_in_menu(words)
        cancel = label([w for w in words if 0.26 < w.x < 0.74 and w.y > 0.74], "cancel")
        heading = world_heading(words, target.name)
        if mapped and heading:
            world_verified = True
        select = selector_title(words)
        if not select and not cancel and last in ("travel", "selector"):
            cancel = locate(run.frame, "ModeCancel")
        if (
            select
            or cancel
            or (
                mapped
                and (heading or act_row(words, target.act) or label(words, "play here", "confirm", "start"))
            )
        ):
            visited = True
            last = "selector"
            if not mode_chosen and target.mode in ("Legend", "Story", "Raid"):
                tab = label(menu, target.mode, target.mode + " stages", target.mode + " mode")
                if target.mode == "Legend" and not tab and not mapped:
                    tab = Word("Legend", *normalized((701, 140)))
                if tab and not mapped:
                    click(tab, "Open " + target.mode + " stage list")
                    mode_chosen = True
                    continue
            if not mapped:
                if heading and act_row(words, target.act):
                    mapped = world_verified = True
                    continue
                row = label([w for w in words if w.x >= 0.58], target.name) or label(words, target.name)
                if row:
                    click(row, "Select " + target.name)
                    mapped = True
                    continue
                kind = "world"
                point = (0.76, 0.54)
            elif not acted:
                row = act_row(words, target.act)
                if target.act == "Infinite":
                    row = row or label(words, "Infinity", "Infinite Mode")
                if row and world_verified:
                    click(row, "Select " + target.act)
                    acted = True
                    continue
                if row and not world_verified:
                    # A stale act list can belong to the previously selected world.
                    raise ValueError(f"Cannot verify {target.name} as the selected world.")
                kind = "act"
                point = (0.35, 0.55)
            else:
                start = label(words, "play here") or label(
                    controls_in_menu(words), "start", "play", "confirm", "start game"
                )
                start = start or locate(run.frame, "StartStoryButton")
                if start:
                    click(start, "Confirm selected stage")
                    launched = True
                else:
                    run.wait(0.5)
                continue
            n = scrolls[kind]
            if n >= 21:
                raise ValueError(f"Could not find {target.name} {target.act} in the open menu.")
            # Nonstandard selectors also get a settled hover and single ticks.
            ticks = -1 if n < max(2, menu_scroll_hint(target, kind)) or n >= 6 else 1
            scroll_selector(run, point, ticks)
            scrolls[kind] += 1
            run.wait(0.35)
            continue
        if acted:
            start = label(words, "play here") or label(
                controls_in_menu(words), "start", "start game", "play", "confirm"
            )
            start = start or locate(run.frame, "StartStoryButton")
            if start:
                click(start, "Start selected stage")
                launched = True
            else:
                run.wait(0.4)
            continue
        destination = SPECIAL_AREAS.get(target.mode)
        if (destination and last is None and lobby and compact(run.frame)
                and confirmed_lobby(run.frame, run.reader)):
            travel_area(run, destination)
            visited = True
            last = "travel"
            run.wait(.48)

            continue
        visited |= bool(label(words, "areas", "area", "play"))
        controls = [w for w in words if 0.09 < w.x < 0.91 and 0.12 < w.y < 0.88]
        room = next(
            (
                w
                for w in sorted(controls, key=lambda w: abs(w.x - 0.5))
                if re.fullmatch(
                    r"(?:empty(?: room)?(?:\s*\(?0\s*/\s*\d+\)?)?|(?:players?\s*:?\s*)?0\s*/\s*\d+(?: players?)?)",
                    w.text.strip(),
                    re.IGNORECASE,
                )
            ),
            None,
        )
        if room and last in (None, "play", "travel"):
            visited = True
            last = "travel"
            approach_count += 1
            if approach_count > 45:
                raise ValueError("The visible room never opened after approaching it.")
            # If an obstruction keeps the same doorway in view, sidestep and reacquire.
            if approach_count % 8 == 0:
                desktop.walk("D" if approach_count % 16 else "A", 0.35)
                continue
            run.note("Approaching an empty door")
            desktop.approach(room.x)
            run.wait(0.35)
            continue
        mode = label(controls, target.mode, target.mode + " Mode", target.mode + "s")
        if mode and not (destination and last == "travel") and (visited or label(words, "teleport", "areas")):
            visited = True
            click(mode, "Travel to " + target.mode)
            last = "travel"
            continue
        if last in (None, "areas") and (not last or still % 4 == 0):
            button = label(words, "areas", "area") or locate(run.frame, "AreaText")
            if button:
                visited = True
                click(button, "Open " + button.text)
                last = "areas"
                still += 1
                continue
        still += 1
        if last == "travel" and still % 2 == 0 and sweeps < 12:
            desktop.walk("A" if sweeps % 4 in (0,3) else "D", .28)
            sweeps += 1
        if still >= 44:
            raise ValueError("Could not locate a queue entrance or a recognized travel control.")
        run.wait(0.5)
    raise ValueError("Timed out waiting for the lobby or match to advance.")


def replay_colors(frame):
    if getattr(frame, "size", None) != (800, 600):
        return False
    left, middle, right = [frame.getpixel((x, 107))[:3] for x in (160, 340, 510)]
    return (left[1] > 170 and left[2] < 110 and middle[0] > 160
            and middle[1] > 150 and middle[2] < 110
            and right[0] < 110 and min(right[1:]) > 160)


def replay_strip(frame, reader):
    if getattr(frame, "size", None) != (800, 600) or not hasattr(type(reader), "line"):
        return False
    r, g, b = frame.getpixel((340, 119))[:3]
    if r < 180 or g < 170 or b > 100:
        return False
    return reader.line(frame, (349, 101, 450, 139), .6).strip().lower() == "replay"


def reward_prompt(frame, reader):
    if getattr(frame, "size", None) != (800,600) or not hasattr(type(reader), "line"):
        return False
    for box in ((300,494,501,517),(295,492,506,522),(295,482,508,514),(285,474,515,526),(301,486,501,507)):
        text = reader.line(frame, box, .60)
        if re.sub("[^a-z]", "", text.casefold()) == "clickanywheretocontinue":
            return True
    return False


def results_controls(frame, reader):
    if replay_colors(frame) or replay_strip(frame, reader):
        return True
    if not compact(frame) or not hasattr(type(reader), "line"):
        return False
    from aa_cli.modes.portal import portal_strip
    if portal_strip(frame, reader):
        return True
    for box in ((140,100,310,141), (230,103,395,141), (430,100,550,141)):
        label = re.sub("[^a-z]", "", reader.line(frame, box, .60).lower())
        if label in ("pickanotherportal", "chooseanotherportal", "selectanotherportal", "nextportal", "returntolobby", "backtolobby", "retry", "nextfloor", "nextroom", "replay"):
            return True
    return False


def confirmed_lobby(frame, reader):
    # Planet Greenie's blue terrain can satisfy both cyan icon masks.
    if not lobby_icons(frame):
        return False
    for box, expected in (((741,478,792,501), "areas"), ((65,300,108,323), "play")):
        if re.sub("[^a-z]", "", reader.line(frame, box, .6).casefold()) == expected:
            return True
    return False


def claim_items(run):
    """Claim a stack after Next. Never select a result action here."""
    from aa_cli.gameplay.live import result_sheet
    def clear(frame):
        return (compact(frame) and not blackout(frame) and not confirmed_lobby(frame, run.reader)
                and not results_controls(frame, run.reader)
                and not pair(frame) and not result_sheet(frame, run.reader) and not portal_finished(frame))

    run.note("Claiming rewards until results controls appear")
    portal = getattr(run, "level", None) in PORTALS
    def portal_finished(frame):
        if not portal:
            return False
        from aa_cli.modes.portal import result_button
        return bool(result_button(run.reader(frame)))
    for _ in range(100):
        run.wait(.09)
        run.frame = frame = run.desktop.capture()
        if results_controls(frame, run.reader) or confirmed_lobby(frame, run.reader) or pair(frame) or portal_finished(frame):
            return
        if not blackout(frame) and not result_sheet(frame, run.reader):
            run.desktop.confirmed_click((.33,.825), clear)


def replay_match(run):
    """Collect drops in both modes. Only Repeat can send a Replay click."""
    repeat = getattr(run, "mode", None) == "repeat"
    portal = getattr(run, 'level', None) in PORTALS
    stadium = getattr(run,"level",None) == "Heaven's Stadium Climb"
    deadline = time.monotonic() + (120 if repeat else 30)
    clicks = 0
    rewards = 0
    popups = 0
    while time.monotonic() < deadline:
        words = run.read(scan=lambda f: [FIELD]) if stadium else run.read()
        if getattr(run,"level",None) == "Infinity Castle":
            from aa_cli.modes.mansion import result as mansion_result, advance
            if mansion_result(run.frame,run.reader):
                return advance(run)
        if portal:
            from aa_cli.modes.portal import portal_strip, result_button, repeat_portal
            button = portal_strip(run.frame, run.reader) or result_button(run.reader(run.frame))
            if button:
                if repeat:
                    repeat_portal(run, button)
                return
        if (not clicks and reward_prompt(run.frame, getattr(run,"reader",None))
                and not results_controls(run.frame, run.reader)):
            if rewards >= 24:
                raise ValueError("Reward prompt persisted. Stopped before further clicks.")
            if run.desktop.confirmed_click(normalized((262,495)), lambda f:
                    not results_controls(f, run.reader) and reward_prompt(f,run.reader)):
                rewards += 1
                deadline = max(deadline, time.monotonic()+15)
                run.note(f"Dismissed item reward {rewards}")
            run.wait(.6)
            continue
        if pair(run.frame) and hasattr(type(getattr(run, "reader", None)), "line"):
            prompt = ballot(run.frame, run.reader)
            if prompt and prompt[0] == "start":
                run.words = [Word("Vote start", .5, .09)]
                run.prestart = True
                return
        if getattr(run,"level",None)=="Summer Hunt":
            from aa_cli.modes.summer import replay_point, find_point
            point=replay_point(run.frame,run.reader)
            if repeat and public(run):
                if clicks and locate_popup(run.frame):
                    if popups >= 3:
                        raise ValueError("Number popup still open after 3 attempts.")
                    popups += solve_popup(run, run.frame)
                    continue
                if not clicks and point:
                    target=find_point(run.frame,run.reader)
                    if target and run.desktop.confirmed_click(normalized(target),
                            lambda f: find_point(f,run.reader)==target):
                        clicks=1
                        # Matchmaking can take as long as a first join.
                        deadline = time.monotonic() + 600
                        run.note("Summer | Find Match selected. Waiting for the start vote")
                        run.desktop.aim((.51,.32))
                if clicks or point:
                    run.wait(.4)
                    continue
            if point:
                if not repeat:
                    return
                if clicks < 4 and solo_replay(run.frame,run.reader) and run.desktop.confirmed_click(
                        normalized(point), lambda f: replay_point(f,run.reader)==point and solo_replay(f,run.reader)):
                    clicks+=1
                    run.note(f"Summer | requested solo replay ({clicks}/4)")
                    run.desktop.aim((.51,.32))
                    run.wait(2)
                else:
                    run.wait(.4)
                continue
        elif not portal and not stadium and replay_strip(run.frame, getattr(run, "reader", None)):
            if not repeat:
                return
            solo = getattr(run,"solo",False) is True or (not public(run) and "(Raid)" in str(getattr(run,"level","")))
            if solo and not solo_replay(run.frame,run.reader):
                raise ValueError("Solo replay requires a verified 0/1 player count.")
            if clicks < 4 and run.desktop.confirmed_click(
                    normalized((456, 120)), lambda f: (replay_colors(f) or replay_strip(f, run.reader))
                    and (not solo or solo_replay(f,run.reader))):
                clicks += 1
                run.note(f"Replay selected, awaiting new match ({clicks}/4)")
                run.desktop.aim((.51, .32))
            run.wait(2)
            continue
        if stadium:
            from aa_cli.modes.stadium import result_action, continue_climb
            action = result_action(run.frame,run.reader)
            if action:
                if repeat:
                    continue_climb(run,action)
                return
            # Stadium must never fall through to generic text-only retry.
            if label(words,"retry","replay","play again"):
                raise ValueError("Unverified Stadium result. No retry sent.")
        if clicks and replay_colors(run.frame):
            # The previous wave remains visible behind the replay controls.
            run.wait(.4)
            continue
        center = [w for w in words if 0.12 < w.x < 0.88]
        replay = None if portal else label(center, "replay", "retry", "play again", "replay stage")
        if replay and not repeat:
            return
        result = label(center, "victory", "defeat", "match results", "results")
        if not replay and getattr(run, "phase", "") == "replay":
            from aa_cli.gameplay.live import result_sheet
            if result_sheet(run.frame, run.reader):
                def next_ready(f):
                    return bool(result_sheet(f, run.reader)) and any(
                        run.reader.line(f,(left,377,375,414),.75).strip().lower()=="next"
                        for left in (268,289))
                if not run.result_advanced and next_ready(run.frame):
                    run.result_advanced = run.desktop.confirmed_click(normalized((362,395)),next_ready)
                    if run.result_advanced:
                        claim_items(run)
                        deadline = max(deadline, time.monotonic()+15)
                run.wait(.5)
                continue
        if clicks and not (replay or result or lobby_surface(run.frame, words)):
            if FIELD in words:
                run.prestart = bool(pair(run.frame))
                return
            if (countdown(words) and gear_visible(run.frame)) or vote_button(center, run.frame):
                run.prestart = True
                return
            if any(
                w.y < 0.34 and re.search(r"\bwave\s*[:#-]?\s*\d+", w.text, re.IGNORECASE) for w in center
            ):
                return
        elif repeat and replay and clicks < 4:
            if getattr(run, "level", None) == "Summer Hunt":
                run.wait(.3)
                continue
            if getattr(run,"solo",False) is True or (not public(run) and "(Raid)" in str(getattr(run,"level",""))):
                run.wait(.3)
                continue
            navigation_press(run, (replay.x, replay.y))
            clicks += 1
        run.wait(0.22 if clicks else 0.60)
    if repeat:
        raise ValueError("Replay did not reach a fresh wave.")
    run.note("Match ended. Reward dismissal unconfirmed. Replay withheld.")


def chooser(words):
    menu = controls_in_menu(words)
    if regular_button(menu):
        return True
    text = " ".join(w.text.casefold() for w in menu if w.y < 0.65)
    compact = re.sub(r"[^a-z]", "", text)
    return "pickteleport" in compact or "wheredoyouwanttoplay" in compact or (
        "summerevent" in compact and "mistyvillage" in compact
    )


class LobbyScan:
    """Read the menu and hall without repeatedly decoding the chat and hotbar.

    A result is specific to the current 800 x 600 HUD. Returning None requests
    the ordinary full read in Run.read, including on other layouts or a fade.
    """

    def __init__(self):
        self.previous = None
        self.center = []
        self.started = None
        self.times = {}
        self.expect = "lobby"

    def read(self, frame, reader):
        if not isinstance(frame, Image.Image) or frame.size != (800, 600):
            return None

        def line(rect):
            x0, y0, x1, y1 = rect
            return Word(reader.line(frame, rect, 0.80), (x0 + x1) / 1600, (y0 + y1) / 1200)

        # Look inside the two controls that matter. The lobby remains
        # animated, so caching an entire background rarely saves any OCR.
        # Pick Teleport expands during the first few frames. Its lower
        # right tile lies below the old chooser, including on hall retries.
        if lobby_icons(frame) or self.expect in ("chooser", "hall"):
            for rect in ((420, 402, 605, 440), (410, 365, 539, 394)):
                w = line(rect)
                if regular_button([w]):
                    return [w]
        if self.expect in ("chooser", "hall"):
            for rect in ((453, 304, 605, 335), (452, 323, 610, 350), (456, 281, 606, 308)):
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
            self.center = [
                Word(w.text, (left + w.x * crop.width) / 800, (top + w.y * crop.height) / 600)
                for w in reader(crop)
            ]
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
    scan = getattr(run, "lobby_scan", None)
    if not isinstance(scan, LobbyScan):
        return
    if scan.started is None:
        scan.started = time.monotonic()
    if step:
        scan.times.setdefault(step, round(time.monotonic() - scan.started, 2))


def center_modal(frame):
    # A dark neutral body over the playfield, including purchase dialogs.
    import numpy as np

    a = np.asarray(frame.crop((226, 166, 574, 419)).convert("RGB"))[::5, ::5]
    hi, lo = a.max(axis=2), a.min(axis=2)
    return ((hi < 103) & (hi - lo < 29)).mean() > 0.39


def expect(run, stage):
    if isinstance(getattr(run, "lobby_scan", None), LobbyScan):
        run.lobby_scan.expect = stage


def fixed_area(frame, reader, destination):
    tile = AREA_TILES.get(destination)
    if not tile or not compact(frame):
        return None
    # The scrollbar dims when the mouse leaves the grid. Verify both
    # ends of the rail as well as the requested label.
    rail = np.asarray(frame.crop((594,186,600,438)).convert("L"))
    if (rail[:12].max(axis=1) > 105).sum() < 8 or (rail[-12:].max(axis=1) > 105).sum() > 3:
        return None
    box, point = tile
    title = reader.line(frame, box, .65)
    if re.sub("[^a-z]", "", title.casefold()) == destination.casefold().replace(" ", ""):
        return normalized(point)


def travel_area(run, destination=None):
    """Select a named lobby teleport."""
    desktop = run.desktop
    destination = destination or run.level

    def key(text):
        return re.sub("[^a-z]", "", text.casefold())

    def menu(frame):
        return compact(frame) and key(run.reader.line(
            frame, (195,132,574,176), .75)) == "areasclicktoteleport"

    def card(frame):
        words = region_words(frame, run.reader, (204,184,594,440))
        hits = [w for w in words if key(w.text) == key(destination) and 195 < w.y*600 < 431]
        return hits[0] if len(hits) == 1 else None

    lobby_read(run)
    if not menu(run.frame):
        if not desktop.confirmed_click(normalized((764,475)), lambda f:
                compact(f) and lobby_icons(f) and not invitation(f)):
            raise ValueError("Open the lobby before selecting an area.")
        # The Areas grid bounces vertically at 460 ms on the live client.
        run.wait(.56)
    for step in range(6):
        frame = desktop.capture()
        opened = menu(frame)
        fixed = fixed_area(frame, run.reader, destination) if opened else None
        if not step and (not opened or (destination in AREA_TILES and not fixed)):
            run.wait(.09)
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
                if not menu(f):
                    return False
                if fixed:
                    return fixed_area(f, run.reader, destination) == fixed
                fresh = card(f)
                return bool(fresh and abs(fresh.x-target.x)<.055 and abs(fresh.y-target.y)<.035)

            point = fixed or (target.x, min(.716, target.y+.036))
            if not desktop.confirmed_click(point, same_card):
                raise ValueError("Area changed before selection. No teleport sent.")
            run.wait(.56)
            if menu(desktop.capture()):
                run.wait(.24)
                if menu(desktop.capture()):
                    raise ValueError("Areas menu stayed open. Teleport unconfirmed.")
            return f"Selected {destination}. Stopped before starting a match."
        if step == 5:
            break
        # Areas retains its scroll position across teleports. The first
        # three destinations are all visible at the top, Stadium at the bottom.
        direction = -1 if destination in ("Heaven's Stadium","Misty Village") else 1
        edge = 434 if direction < 0 else 187
        if min(frame.getpixel((596,edge))[:3]) > 200:
            break
        if not desktop.confirmed_menu_tick(normalized((400,315)), direction, menu):
            break
        run.wait(.42)
    raise ValueError(f"Could not verify {destination} in Areas. No destination clicked.")


def lobby_read(run):
    mark_route(run)
    if isinstance(getattr(run, "lobby_scan", None), LobbyScan) and hasattr(type(run.reader), "line"):

        def scan(frame):
            if travelling(frame, run.reader):
                return [Word("Loading", .5, .5)]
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
    for delay in (0.08, 0.12, 0.2, 0.3, 0.35, 0.4, 0.45, 0.5):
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


def selector_title(words):
    titles = (
        "select world",
        "select stage",
        "select act",
        "select level",
        "select a world",
        "select a stage",
        "select an act",
        "select a level",
    )
    return next((w for w in words if label([w], *titles)), None)


def room_menu(words, frame):
    if chooser(words):
        return False
    if selector_title(words):
        return True
    cancel = label([w for w in words if 0.26 < w.x < 0.74 and w.y > 0.74], "cancel")
    world_row = any(w.x > 0.58 and label([w], *STORY, *MAP_ROWS["Legend"]) for w in words)
    act = any(0.15 < w.x < 0.58 and re.match(r"^act\s*[1-6]\b", w.text, re.IGNORECASE) for w in words)
    return bool((cancel and (world_row or act)) or (world_row and act) or locate(frame, "ModeCancel"))


def room_count(words):
    # A generic quest counter such as 0/100 is not a room.
    return any(
        0.08 < w.x < 0.92
        and 0.12 < w.y < 0.86
        and re.fullmatch(
            r"(?:empty(?: room)?(?:\s*\(?0\s*/\s*\d+\)?)?|(?:players?\s*:?\s*)?0\s*/\s*[1-6](?: players?)?)",
            w.text.strip(),
            re.IGNORECASE,
        )
        for w in words
    )


def chooser_patch(frame):
    if isinstance(frame, Image.Image):
        return frame.crop((215, 226, 585, 346)).convert("L").resize((74, 24))
    return None


def patch_change(before, after):
    if before is None or after is None:
        return 0
    return ImageStat.Stat(ImageChops.difference(before, after)).mean[0]


def rendered_hall(words, frame, faded, opened=None):
    current = chooser_patch(frame)
    hud = label(words, "areas", "area") or label(words, "play") or locate(frame, "AreaText")
    scene = current is not None and ImageStat.Stat(current).stddev[0] >= 10
    return bool((faded and (hud or scene)) or (hud and patch_change(opened, current) >= 16))


def enter_hall(run):
    """Retry only a still-open chooser. A fade does not send us back to Play."""
    expect(run, "hall")
    opened = chooser_patch(run.frame)
    for attempt in range(3):
        tile = regular_button(controls_in_menu(getattr(run, "words", []) or []))
        if attempt == 0 and not tile and compact(run.frame) and hasattr(type(getattr(run,"reader",None)), "line"):
            # Pick Teleport may show its header before the lower tile settles.
            run.wait(.15)
            fresh = run.desktop.capture()
            for rect in ((420,402,605,440),(410,365,539,394)):
                if regular_button([Word(run.reader.line(fresh,rect,.75),.62,.68)]):
                    tile = Word("Regular Stages",.62,.68)
                    break
        point = (495, 373) if tile and 0.52 < tile.x < 0.78 and 0.60 < tile.y < 0.77 else REGULAR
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
    # Keep OCR out of the key hold. The desktop releases every key before
    # a potentially long wait for an animation to end.
    return blackout(frame) or locate(frame, "ModeCancel") is not None


def mansion_close(words, frame):
    """Only the red X in the specific 800 x 600 Infinity Mansion invitation."""
    if not isinstance(frame, Image.Image) or frame.size != (800, 600):
        return None
    panel = [w for w in words if 0.73 < w.x < 0.98 and 0.34 < w.y < 0.55]
    compact = re.sub("[^a-z]", "", "".join(w.text.casefold() for w in panel))
    if "dontmissout" not in compact or "infinitymansion" not in compact or not label(panel, "accept"):
        return None
    return normalized((760, 216)) if invite_cross(frame) else None


def invite_cross(frame):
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
    mode = run.walk_monitor.mode
    kwargs = {"stop_when": doorway} if seconds > 0.5 else {}
    if lead:
        kwargs["lead"] = lead
    if mode == "virtual":
        kwargs["mode"] = "virtual"
    try:
        return run.desktop.walk(keys, seconds, **kwargs)
    except InterruptedError:
        raise
    except OSError as exc:
        run.walk_monitor.record(run.desktop.last_walk, run.frame, None, error=exc)
        raise WalkBlocked(str(exc)) from exc


def observe_walk(run, before, transitions, resumes, *, interrupted=False):
    words = run.read(scan=lambda f: selector_scan(f, run.reader))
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
    # The stage menu sometimes animates in after movement stops.
    words = wait_for_selector(run)
    if room_menu(words, run.frame):
        return words
    raise WalkBlocked(run.walk_monitor.summary() + ". Check for an open chat box or game menu.")


def walk_to_room(run, route, index):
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
            started = time.monotonic()
            interrupted = reached = False
            try:
                reached = send_walk(run, keys, remaining, lead)
                remaining = 0
            except WindowChanged as exc:
                # Never include time spent waiting for focus in movement time.
                elapsed = time.monotonic() - started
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
    run.note("Waiting for the stage selector to open")
    started = time.monotonic()
    for attempt in range(12):
        run.wait(0.09 if attempt < 4 else 0.25)
        words = lobby_read(run) if attempt < 2 else run.read(scan=lambda f: selector_scan(f, run.reader))
        require_clear(words)
        if room_menu(words, run.frame) or chooser(words):
            break
        if attempt >= 2 and time.monotonic()-started > 3 and lobby_surface(run.frame,words):
            break
    return words


def fixed_hall(run, first_words):
    """Port Ryn's two room walks, with the previous right/forward route as backup."""
    words = first_words
    routes = (*STORY_WALKS, (("D", 1.65), ("W", 2.94)))
    for index, route in enumerate(routes, 1):
        require_clear(words)
        if room_menu(words, run.frame):
            return
        # Re-enter through Play to reset position before each alternate route.
        if index > 1 or not room_count(words):
            opened = chooser(words)
            if not opened:
                for attempt in range(3):
                    run.note(f"Click Play at (86, 297), attempt {attempt + 1}")
                    before = run.transitions
                    words, opened = click_play(run, allow_direct=index == 1)
                    if opened or room_menu(words, run.frame) or (index == 1 and room_count(words)):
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
        words = walk_to_room(run, route, index)
        if room_menu(words, run.frame):
            return
    raise ValueError("The scripted room routes did not reach the stage selector.")
