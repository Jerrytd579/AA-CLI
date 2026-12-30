"""Read the world and act selector, then verify the requested combination.

A Target contains the requested world and chapter. Try the known list
position first. When the list scrolls or animates, use the visible labels
and scrollbar to choose the next move. A row click only requests a change.
The selected title and act provide the evidence needed before launch.
"""

import re
from unicodedata import normalize

import numpy as np
from PIL import Image, ImageChops, ImageStat

from aa_cli.config.fixed import LEGEND_ACTS, LEGEND_TAB, MAP_ROWS, STORY_ACTS, normalized
from aa_cli.config.levels import STORY
from aa_cli.config.levels import Target as Target
from aa_cli.desktop.driver import WindowChanged
from aa_cli.vision.ballot import pair, purpose
from aa_cli.vision.field import blackout, loading_text
from aa_cli.vision.reading import Word, is_reference_frame, read_key, region_words, supports_lines
from aa_cli.vision.ryn import first_page_point, locate
from aa_cli.vision.signals import central_notice, invitation
from aa_cli.vision.text import letters

# The Legend list adds subtitles on some rows. Limit the extra spellings to
# observed name/subtitle pairs so a Story choice cannot match a Legend row.
LEGEND_TITLES = {
    "Magic Hills": "Magic Hills (Elf Invasion)",
    "Fabled Kingdom": "Fabled Kingdom (Generals)",
    "Ruined City": "Ruined City (Midnight)",
    "Virtual Dungeon": "Virtual Dungeon (Bosses)",
}


def world_labels(name, mode):
    """Translate one catalog name into the exact titles Roblox can show."""
    if mode == "Legend" and name in LEGEND_TITLES:
        return name, LEGEND_TITLES[name]
    return (name,)


# Build the lookup once. A list scan reads up to five captions per frame.
WORLD_NAMES = {
    mode: {title.casefold().replace(" ", ""): name for name in names for title in world_labels(name, mode)}
    for mode, names in MAP_ROWS.items()
}


def label(words, *names):
    """Return one unambiguous label, allowing the reader to split or join spaces."""
    names = {"".join(n.casefold().split()) for n in names}
    matches = [w for w in words if "".join(normalize("NFKC", w.text).casefold().split()) in names]
    return matches[0] if len(matches) == 1 else None


def controls_in_menu(words):
    """Ignore sidebars and the top bar when reading a central menu."""
    return [w for w in words if 0.16 < w.x < 0.86 and 0.16 < w.y < 0.96]


def regular_button(words):
    """Find the Regular Stages card, including artwork with a two-line title."""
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


def act_row(words, act, mode=None):
    """Find a single matching chapter row, allowing a mode prefix and subtitle."""
    pattern = re.escape(act).replace(r"\ ", r"\s*")
    if mode == "Legend" and re.fullmatch(r"Act [1-6]", act):
        pattern = rf"(?:{pattern}|legend\s*stage\s*{act[-1]})"
    found = [
        w
        for w in words
        if re.match(
            r"^(?:(?:raid|legend|story)\s*:\s*)?" + pattern + r"(?:\s*[-:–].*)?$",
            normalize("NFKC", w.text).strip(),
            re.IGNORECASE,
        )
    ]
    return found[0] if len(found) == 1 else None


def require_clear(words):
    """Stop before mistaken input on a locked stage, result or purchase prompt."""
    text = " ".join(w.text.lower() for w in words if 0.15 < w.x < 0.85)
    if re.search(
        r"\b(victory|defeat|purchase|buy\s*robux|insufficient\s*tickets|complete previous raid stages|stage\s*is\s*locked|stage\s*locked)\b",
        text,
    ):
        raise ValueError("Unexpected result, locked stage or purchase screen during navigation.")


def vote_button(words, frame):
    """Locate the affirmative control for starting or skipping a wave."""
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


def world_heading(words, name, mode=None):
    """Look for the selected world on the details side of the menu."""
    # The right-hand list always contains world names, even for other selections.
    pattern = "|".join(re.escape(text).replace(r"\ ", r"\s*") for text in world_labels(name, mode))
    return any(
        0.08 < w.x < 0.58
        and 0.08 < w.y < 0.74
        and re.fullmatch(
            r"(?:world\s*:\s*)?(?:" + pattern + r")(?:\s*(?:\(unit\s*level|\[).*)?",
            normalize("NFKC", w.text).strip(),
            re.IGNORECASE,
        )
        for w in words
    )


def world_confirmed(run, words, target):
    """Retry the details region alone if the first text pass missed the title."""
    return world_heading(words, target.name, target.mode) or world_heading(
        run.read_region((0.08, 0.12, 0.58, 0.55)), target.name, target.mode
    )


def act_coords(target):
    """Return a reference position and scroll count for a known chapter."""
    if target.act == "Infinite":
        return 288, 239, 0
    rows = STORY_ACTS if target.mode == "Story" else LEGEND_ACTS
    return rows[int(target.act.split()[-1]) - 1]


def legend_details(frame, reader, target, *, launch=False):
    """Check the chosen world on the left, independently of the right-hand list.

    Before the act click, read the requested row. Afterwards only the
    selected title beside that row can authorize the green Select control.
    A moving or locked panel gets the normal full read.
    """
    if not supports_lines(reader) or list_mode(frame, reader) != "Legend":
        return None
    title = reader.line(frame, (232, 174, 568, 201), 0.72)
    heading = Word(title, 0.45, 0.31)
    if not world_heading([heading], target.name, target.mode):
        return None
    if not launch:
        x, y, ticks = act_coords(target)
        if ticks:
            return None
        # The text sits just left of center inside a bright gold border.
        # Excluding the border keeps the chapter number legible.
        text = reader.line(frame, (x - 43, y - 9, x + 36, y + 10), 0.75)
        row = Word(text, *normalized((x, y)))
        return [heading, row] if act_row([row], target.act, target.mode) else None
    mode = Word(reader.line(frame, (388, 215, 519, 246), 0.75), 0.56, 0.38)
    if selected_act([mode]) != target.act or not select_enabled(frame, reader):
        return None
    return [heading, mode, Word("Select", 0.5, 0.73), Word("Main Stages", *normalized(LEGEND_TAB))]


def select_enabled(frame, reader, *, caption_known=False):
    """Require the Select caption and green fill, away from the label and checkbox."""
    r, g, b = frame.getpixel((350, 437))[:3]
    return (
        g > 145
        and max(r, b) < 135
        and (caption_known or read_key(reader, frame, (358, 420, 443, 456), 0.75) == "select")
    )


def selector_scan(frame, reader, *, lists=False):
    """Read the room. Limit the small row scan to callers looking for a list.

    A wheel check on the left or a decision about the selected stage
    needs the detail pane, which the right-hand list cannot confirm.
    """
    if is_reference_frame(frame) and supports_lines(reader):
        if lists:
            mode = list_mode(frame, reader)
            if mode:
                rows = world_rows(frame, reader, mode)
                if rows:
                    tab = "Main Stages" if mode == "Legend" else "Legend Stages"
                    return [Word("Select World", 0.875, 0.312), Word(tab, *normalized(LEGEND_TAB)), *rows]
        words = region_words(frame, reader, (87, 65, 788, 547))
        if words and (selector_title(words) or room_menu(words, frame) or chooser(words)):
            return words
    return None


def wrong_list(words, target):
    """The top button names the list the player can switch to, not the open one."""
    switch = {"Legend": "Legend Stages", "Story": "Main Stages"}.get(target.mode)
    return bool(switch and label(words, switch))


def selector_view(run, target, require_world=False, *, before_switch=False):
    """A wheel event or a room animation can hide the selector temporarily."""
    for attempt in range(12):
        words = run.read(scan=lambda f: selector_scan(f, run.reader, lists=not require_world))
        require_clear(words)
        # A late frame from before the click can have a perfectly
        # readable world with the same name as the requested one.
        old_list = not before_switch and wrong_list(words, target)
        if not old_list and not chooser(words):
            if require_world and world_confirmed(run, words, target):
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
        """Collect the visible names and their positions for the list being searched."""
        inner = [w for w in source if box[0] < w.x < box[2] and box[1] < w.y < box[3]]
        matches = {}
        for name in names:
            row = (
                label(inner, *world_labels(name, target.mode))
                if world
                else act_row(inner, name, target.mode)
            )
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
    """Compare rows in the scrolled list independently of the moving background."""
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
        """Shrink the list to a small grayscale image for a cheap comparison."""
        return frame.crop(box).convert("L").resize((64, 60), Image.Resampling.BOX)

    return patch_change(patch(before), patch(after)) > 13


def scroll_selector(run, point, direction, *, rows=None, world=True, target=None):
    """Verify the same visible list *after* moving and settling the pointer."""

    def still_open(frame):
        """Verify that the cursor is still over the intended list before scrolling."""
        if blackout(frame):
            return False
        words = selector_scan(frame, run.reader, lists=world) or run.reader(frame)
        require_clear(words)
        if loading_text(words) or chooser(words):
            return False
        anchored = room_menu(words, frame)
        if target is None:
            return bool(
                anchored and any(abs(w.x - point[0]) < 0.18 and abs(w.y - point[1]) < 0.15 for w in words)
            )
        if wrong_list(words, target):
            return False
        if not world:
            anchored = world_heading(words, target.name, target.mode)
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
    """Find the top of the bright scrollbar handle relative to its vertical track."""
    if not is_reference_frame(frame):
        return None
    # Roblox rounds the three-pixel scrollbar left or right by a pixel.
    # Count contiguous bright pixels instead of averaging in the dark rail.
    pixels = np.asarray(frame.crop((784, 203, 790, 455)).convert("L"))
    light = pixels >= 108
    bright = np.flatnonzero((light[:, :-2] & light[:, 1:-1] & light[:, 2:]).any(axis=1))
    if 28 <= len(bright) <= 175 and np.ptp(bright) <= len(bright) + 2:
        return int(bright[0])
    return None


def selector_covered(frame):
    """Check for notices or the party dialog over an otherwise readable world list."""
    if invitation(frame) or central_notice(frame):
        return True
    if not is_reference_frame(frame):
        return False
    # Join Matchmaking leaves the entire sidebar and the green Select
    # visible. Check for its large red-and-white close control at the
    # top right of the dialog, in the reference view.
    close = np.asarray(frame.crop((567, 185, 615, 225)).convert("RGB"))
    r, g, b = close.transpose(2, 0, 1)
    return ((r > 160) & (g < 105) & (b < 115)).mean() > 0.38 and (close.min(axis=2) > 180).mean() > 0.13


def list_mode(frame, reader, *, thumb=None):
    """Identify the open list from its scrollbar, heading and opposite-mode button."""
    if thumb is None and world_thumb(frame) is None:
        return None
    if selector_covered(frame):
        return None
    if read_key(reader, frame, (610, 172, 783, 202), 0.75) != "selectworld":
        return None
    switch = read_key(reader, frame, (655, 128, 749, 153), 0.72)
    if switch in ("mainstages", "legendstages"):
        return "Legend" if switch == "mainstages" else "Story"
    # The mouse stays over 'Stages' after switching tabs. Require both
    # the unobscured first word and the matching background color in
    # the upper-left corner of the button, in 800 x 600 reference pixels.
    r, g, b = frame.getpixel((657, 130))[:3]
    if b > 180 and g > 155 and r < 95 and read_key(reader, frame, (655, 128, 698, 153), 0.75) == "main":
        return "Legend"
    if r > 180 and g > 120 and b < 90 and read_key(reader, frame, (657, 130, 700, 151), 0.75) == "legend":
        return "Story"
    return None


def world_rows(frame, reader, mode):
    """Read the blue name in each visible row, skipping its stats and artwork."""
    rgb = np.asarray(frame.crop((622, 202, 738, 454)).convert("RGB"))
    r, g, b = rgb.transpose(2, 0, 1)
    # Cyan letters have much more green and blue than red. Count matching pixels on each
    # horizontal line and group neighboring lines into candidate text rows.
    ys = np.flatnonzero(((g > 170) & (b > 170) & (r < 125)).sum(axis=1) > 12) + 202
    matches = []
    for group in np.split(ys, np.flatnonzero(np.diff(ys) > 2) + 1):
        if not 5 <= len(group) <= 20:
            continue
        y = round(float(group.mean()))
        # Artwork at the right of a row can read as extra letters.
        # Retry with a tighter crop, still requiring an exact world name.
        # Legend subtitles extend to the edge of the row. Cutting one
        # off can turn a different label into a plausible world name.
        for height, right in ((10, 768), (8, 777 if mode == "Legend" else 722)):
            text = reader.line(frame, (621, y - height, right, y + height), 0.70)
            key = normalize("NFKC", text).casefold().replace(" ", "").strip(".,")
            name = WORLD_NAMES[mode].get(key)
            if name:
                matches.append(Word(name, 0.85, y / 600))
                break
    return matches


def quick_world(frame, reader, target, *, all_rows=False):
    """Read the requested list without confusing identically named Story and Legend worlds."""
    if list_mode(frame, reader) != target.mode:
        return None
    rows = world_rows(frame, reader, target.mode)
    if all_rows:
        return rows
    matches = [row for row in rows if row.text == target.name]
    return matches if len(matches) == 1 else None


def fast_seek(run, target, names, rows):
    """Estimate a scroll from known list order, then verify the menu again."""
    if not hasattr(type(run.desktop), "continue_list") or len(rows) < 2 or not supports_lines(run.reader):
        return None
    # Visible labels tell us where we are even after a previous run left the menu scrolled.
    # A positive gap is the number of rows beyond the visible range.
    indices = [names.index(n) for n in rows]
    goal = names.index(target.name)
    gap = max(goal - max(indices), min(indices) - goal)
    if gap < 1 or target.mode not in ("Story", "Legend"):
        return None
    direction = -1 if goal > max(indices) else 1
    # One wheel notch moves roughly two rows. Use the measured table
    # from the top, and visible labels when resuming a scrolled list.
    ticks = min(11, (gap + 1) // 2)
    point = normalized((670, 335))
    thumb = world_thumb(run.frame)
    if thumb is None:
        return None
    if target.mode == "Story":
        if thumb <= 3 and direction == -1:
            ticks = max(1, MAP_ROWS["Story"][target.name][2])
        if goal == len(names) - 1:
            ticks = 11

    def verified(frame):
        """Require a recognizable selector during the scroll."""
        nonlocal thumb
        position = world_thumb(frame)
        if position is None or list_mode(frame, run.reader, thumb=position) != target.mode:
            return False
        if (position - thumb) * direction > 1:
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
        if i and abs(thumb - prior) < 2:
            break
    # The list continues moving after the last wheel tick.
    run.wait(0.38)
    words = run.read(scan=lambda f: selector_scan(f, run.reader, lists=True))
    require_clear(words)
    if wrong_list(words, target) or not room_menu(words, run.frame):
        return selector_view(run, target)
    match = label([w for w in words if w.x > 0.58], *world_labels(target.name, target.mode))
    if match:
        return [match]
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
    if (
        world
        and len(rows) < 2
        and name not in rows
        and hasattr(type(run.desktop), "continue_list")
        and supports_lines(run.reader)
    ):
        for delay in (0.18, 0.16, 0.22):
            run.wait(delay)
            frame = run.desktop.capture()
            visible = quick_world(frame, run.reader, target, all_rows=True)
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
            advanced = fast_seek(run, target, names, rows)
            if advanced is not None:
                names, rows = _visible_rows(run, advanced, target, world)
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
        if world and supports_lines(run.reader) and hasattr(type(run.desktop), "continue_list"):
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
    """Choose the desired world and check what loaded in its details pane."""
    run.note("Select " + target.name + " from the world list")
    point = seek_row(run, target, True, words)
    # The right-side tournament invitation overlaps the Walled City row.
    if hasattr(type(run.desktop), "confirmed_click"):
        if not run.desktop.confirmed_click(point, lambda f: not blackout(f) and not selector_covered(f)):
            raise ValueError("World list was covered before selection.")
    else:
        run.desktop.click(point)
    run.wait(0.12)
    if target.mode == "Legend" and is_reference_frame(run.frame) and supports_lines(run.reader):
        # Let the detail panel finish sliding up before picking a row.
        run.wait(0.22)
        frame = run.desktop.capture()
        detail = legend_details(frame, run.reader, target)
        if detail:
            run.frame = frame
            return detail
    if (
        target.mode == "Story"
        and target.act == "Infinite"
        and is_reference_frame(run.frame)
        and supports_lines(run.reader)
        and hasattr(type(run.desktop), "continue_list")
    ):
        # Try the tight crops early, then once more at the original
        # animation deadline before invoking the slower selector scan.
        for delay in (0.21, 0.09):
            run.wait(delay)
            frame = run.desktop.capture()
            title = run.reader.line(frame, (232, 174, 568, 201), 0.72).split("(")[0].strip()
            act = run.reader.line(frame, (388, 215, 519, 246), 0.75)
            if (
                title.casefold() == target.name.casefold()
                and act.lower().replace(" ", "") == "infinitemode"
                and world_thumb(frame) is not None
            ):
                run.frame = frame
                return [Word(title, 0.45, 0.31), Word(act, 0.56, 0.38)]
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
        words = selector_view(run, target, before_switch=True)
    run.ryn_selector = target.mode == "Story" and bool(locate(run.frame, "ModeCancel"))
    # Re-entering a room can leave the Legend list open. On older
    # layouts without a switch label the initial list is Story.
    tab = None
    if wrong_list(words, target):
        tab = label(words, "Legend Stages", "Main Stages")
    elif not label(words, "Legend Stages", "Main Stages"):
        tab = label(controls_in_menu(words), target.mode, target.mode + " stages", target.mode + " mode")
        if target.mode == "Legend" and not tab:
            tab = Word("Legend", *normalized(LEGEND_TAB))
    if tab:
        run.note("Open " + target.mode + " stage list")
        run.desktop.click((tab.x, tab.y))
        run.wait(0.22)
        words = selector_view(run, target)
    if not world_heading(words, target.name, target.mode):
        words = choose_world(run, target, words)
        if (
            target.act == "Infinite"
            and selected_act(words) == "Infinite"
            and world_heading(words, target.name, target.mode)
        ):
            run.note(f"Verified {target.name}. Infinite already selected")
            return
    # The detail pane slides up by a whole act row after the world click.
    # Never use the first moving frame for a coordinate or scroll decision.
    if target.mode == "Story" and is_reference_frame(run.frame) and supports_lines(run.reader):
        run.wait(0.18)
        words = selector_view(run, target, require_world=True)
        if selected_act(words) == target.act:
            run.note(f"Verified {target.name}. {target.act} already selected")
            return
    run.note(f"Verified {target.name}. Selecting {target.act}")
    point = seek_row(run, target, False, words)
    run.desktop.click(point)
    run.wait(0.36)


def selected_act(words, *, detail_only=False):
    """Read a chapter title. A host summary is only useful after selection."""
    for w in words:
        detail = 0.49 < w.x < 0.65 and 0.34 < w.y < 0.47
        host = 0.03 < w.x < 0.22 and 0.42 < w.y < 0.48
        if not detail and (detail_only or not host):
            continue
        key = re.sub(r"\s+", "", normalize("NFKC", w.text).casefold())
        if key in ("infinite", "infinity", "infinitemode", "infinitymode"):
            return "Infinite"
        if re.fullmatch(r"(?:act|legendstage)[1-6]", key):
            return "Act " + key[-1]
    return None


def check_selection(words, target):
    """Reject a conflicting selected world or act before pressing Start."""
    if wrong_list(words, target):
        raise ValueError(f"The {target.mode} list is no longer open. Launch withheld.")
    if target.mode in ("Story", "Legend") and (selector_title(words) or label(words, "Start", "Select")):
        actual = selected_act(words)
        if actual and actual != target.act:
            raise ValueError(f"Selected {actual} instead of {target.act}. Launch withheld.")
    if not world_heading(words, target.name, target.mode) and any(
        name != target.name and world_heading(words, name, target.mode) for name in MAP_ROWS[target.mode]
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


def chooser(words):
    """Identify the lobby destination picker, which precedes the stage selector."""
    menu = controls_in_menu(words)
    if regular_button(menu):
        return True
    text = " ".join(w.text.casefold() for w in menu if w.y < 0.65)
    compact = letters(text)
    return (
        "pickteleport" in compact
        or "wheredoyouwanttoplay" in compact
        or ("summerevent" in compact and "mistyvillage" in compact)
    )


def selector_title(words):
    """Identify the text heading of a world or act list."""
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


def cancel_control(words):
    """Find one Cancel near the bottom of the room dialog, away from the side menus."""
    return label([w for w in words if 0.26 < w.x < 0.74 and w.y > 0.74], "cancel")


def room_menu(words, frame):
    """Recognize a room by related selector controls or its distinctive Cancel image."""
    if chooser(words):
        return False
    if selector_title(words):
        return True
    cancel = cancel_control(words)
    world_row = any(w.x > 0.58 and label([w], *STORY, *MAP_ROWS["Legend"]) for w in words)
    act = any(0.15 < w.x < 0.58 and re.match(r"^act\s*[1-6]\b", w.text, re.IGNORECASE) for w in words)
    return bool((cancel and (world_row or act)) or (world_row and act) or locate(frame, "ModeCancel"))


# A bare fraction needs a plausible room capacity. "0/100" can be a
# mission objective in the middle of the screen. An explicit Empty sign
# already identifies the doorway even if the game changes its capacity.
_EMPTY_ROOM = re.compile(
    r"empty(?: room)?(?:\s*\(?0\s*/\s*\d+\)?)?"
    r"|(?:players?\s*:?\s*)?0\s*/\s*[1-6](?: players?)?",
    re.IGNORECASE,
)


def empty_room(words):
    """Return the valid doorway closest to the center of the supplied search area."""
    signs = (w for w in words if _EMPTY_ROOM.fullmatch(w.text.strip()))
    return min(signs, key=lambda w: abs(w.x - 0.5), default=None)


def room_count(words):
    """Check the visible hall for any empty room sign, excluding sidebars and the hotbar."""
    visible = (w for w in words if 0.08 < w.x < 0.92 and 0.12 < w.y < 0.86)
    return empty_room(visible) is not None


def patch_change(before, after):
    """Measure mean brightness change between two corresponding grayscale regions."""
    if before is None or after is None:
        return 0
    return ImageStat.Stat(ImageChops.difference(before, after)).mean[0]
