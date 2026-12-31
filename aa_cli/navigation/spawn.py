"""Optional positioning before mapping a fresh visible match."""

import itertools
import re

import numpy as np
from PIL import ImageChops, ImageStat

from aa_cli.config.fixed import SIZE, normalized, reference_pixel
from aa_cli.vision.ballot import ballot
from aa_cli.vision.reading import Word, is_reference_frame, supports_lines
from aa_cli.vision.ryn import locate
from aa_cli.vision.signals import FIELD, field_visible, lobby_surface, red_cross
from aa_cli.vision.text import letters

GEAR = normalized((28, 574))
SETTINGS = (0.245, 0.17, 0.77, 0.78)
SPAWN_ACTIONS = {"teleportbacktospawn", "teleporttospawn", "returntospawn"}


def wave_number(words):
    """Parse the current wave from the matching line or return None while it loads."""
    for w in words:
        if 0.15 < w.x < 0.85 and w.y < 0.34:
            found = re.search(r"\bwave\s*[:#-]?\s*(\d+)", w.text, re.IGNORECASE)
            if found:
                return int(found[1])
    return None


def countdown(words):
    """Recognize the short Starts In message near the top of the field."""
    return any(
        0.38 < w.x < 0.62
        and 0.13 < w.y < 0.34
        and re.fullmatch(r"starts\s*in\s*:?\s*\d{1,2}", w.text.strip(), re.IGNORECASE)
        for w in words
    )


GEAR_WINDOWS = ((2, 4, 32), (2, 2, 34), (3, 2, 34), (2, 3, 34), (3, 3, 34)) + tuple(
    (x, y + 2, 32) for y in (2, 1, 3, 0, 4) for x in (2, 1, 3, 0, 4) if (x, y) != (2, 2)
)


def gear_visible(frame):
    """Test for the game settings icon in the lower corner of the normalized screen."""
    if not is_reference_frame(frame):
        return False
    # A white square rim and a cog with a dark gap. Allow small changes in
    # subpixel placement when the window is refitted after teleport.
    patch = np.asarray(frame.crop((10, 554, 49, 593)).convert("L"))
    # The normalized 1204 x 903 client has a 34-pixel rim. Translating a
    # 32-pixel square alone cannot see its left and right edges together.
    for x, y, size in GEAR_WINDOWS:
        tile = patch[y : y + size, x : x + size]
        sides = (tile[:3, 4:-4], tile[-3:, 4:-4], tile[4:-4, :3].T, tile[4:-4, -3:].T)
        if not all((side.max(axis=0) > 145).mean() >= 0.74 for side in sides):
            continue
        gap = np.concatenate((tile[3, 4:-4], tile[-4, 4:-4], tile[4:-4, 3], tile[4:-4, -4]))
        if (gap < 115).mean() > 0.70 and 0.34 < (tile[6:-6, 6:-6] > 155).mean() < 0.86:
            return True
    return False


def has_settings(words):
    """Require a settings title inside the expected menu area."""
    return any(
        0.25 < w.x < 0.75
        and 0.14 < w.y < 0.42
        and letters(w.text) in {"settings", "gamesettings", "options", "settingsx"}
        for w in words
    )


def settings_step(frame, *, target=30):
    """Roblox retains the scroll offset across Settings visits."""
    if frame.size == SIZE:
        track = np.asarray(frame.crop((567, 180, 570, 429)).convert("L"))
        thumb = np.flatnonzero(track.mean(axis=1) > 95)
        if 20 <= len(thumb) <= 50 and thumb[-1] - thumb[0] < 52 and thumb[0] > target + 6:
            return 1
    return -1


def gray_actions(frame):
    """Find the gray pill outlines with a mark inside. Never infer a label here."""
    if frame.size != SIZE:
        return []
    strip = np.asarray(frame.crop((490, 160, 558, 453)).convert("L"), dtype=float)
    rim = strip[:, 15:55].mean(axis=1)
    # SDR outlines are near 60 on a 10-gray button. Verify the paired
    # edges, dark interior and contrasting arrow below for either exposure.
    return sorted(set(_action_rows(strip, rim, 81) + _action_rows(strip, rim, 48)))


def _action_rows(strip, rim, threshold):
    """Find action rows from runs of pixels at the edges of their gray buttons."""
    borders = np.flatnonzero((rim > threshold) & (rim < 180))
    if not borders.size:
        return []
    groups = np.split(borders, np.flatnonzero(np.diff(borders) > 1) + 1)
    edges = [round(float(np.mean(g))) for g in groups if 1 <= len(g) <= 6]
    found = []
    for top, bottom in itertools.pairwise(edges):
        if not 25 <= bottom - top <= 34:
            continue
        y = (bottom + top) // 2
        inner = strip[y - 6 : y + 6]
        dark = max(inner[:, 10:20].mean(), inner[:, 49:59].mean())
        if dark < 57 and min(rim[top], rim[bottom]) > dark + 24 and inner[:, 23:45].mean() > dark + 12:
            found.append(y + 160)
    return found


def action_label(frame, center, reader):
    """Read a Settings row in reference pixels, trimming empty space for small text."""
    label = reader.line(frame, (233, center - 15, 467, center + 5), 0.81)
    name = letters(label)
    if name in SPAWN_ACTIONS or (name and not name.endswith("spawn")):
        return label
    # After scaling, a short title in a wide crop can lose whole words.
    # Include all the lettering on this line and keep the same confidence.
    area = (229, center - 16, 467, center + 6)
    text = np.asarray(frame.crop(area).convert("L"))
    columns = np.flatnonzero((text > 145).sum(axis=0) >= 2)
    if len(columns) < 18:
        return label
    right = min(area[2], area[0] + int(columns[-1]) + 8)
    return reader.line(frame, (area[0], area[1], right, area[3]), 0.81) or label


def same_spawn_action(before, fresh, y, reader):
    """Check that the pointer is still inside the measured Spawn action.

    Coordinates are 800 × 600 reference pixels. A 25–34 pixel button can
    move a little as the list settles. Align its label independently of
    the cursor, then require the matching action at that height.
    """
    if not panel_body(fresh) or y not in gray_actions(before):
        return False
    original = before.crop((233, y - 15, 467, y + 6))

    def difference(center):
        """Compare the same label area after allowing a small vertical menu animation."""
        current = fresh.crop((233, center - 15, 467, center + 6))
        return ImageStat.Stat(ImageChops.difference(original, current).convert("L")).mean[0]

    rows = [row for row in gray_actions(fresh) if abs(row - y) <= 7]
    # A hovered arrow can turn blue and disappear from the gray row list.
    # Prefer the original position when several offsets look identical.
    delta, _, center = min((difference(row), abs(row - y), row) for row in rows or range(y - 7, y + 8))
    stable = bool(rows) and abs(center - y) <= 2 and delta < 16
    if not supports_lines(reader):
        return stable
    if not stable and (delta >= 8 or not close_point(fresh)):
        return False
    if not rows and not hovered_arrow(fresh, center):
        return False
    # Lobby uses the same arrow as Spawn. Even a gray button can have a
    # different name once the next row has scrolled under the pointer.
    return letters(action_label(fresh, center, reader)) in SPAWN_ACTIONS


def hovered_arrow(fresh, center):
    """Check both rims of the Settings button around a dark or blue hover fill."""
    icon = np.asarray(fresh.crop((488, center - 17, 553, center + 18)).convert("RGB"), dtype=float)
    interior = icon[9:25, 6:16].mean(axis=(0, 1))
    red, green, blue = interior
    if interior.max() > 130 and not (blue > green and blue > red + 40):
        return False
    for edge in (icon[:6], icon[-6:]):
        contrast = edge[:, 15:50].mean(axis=1) - interior
        if contrast.max() < 22:
            return False
    return True


def close_point(frame):
    """Look for the Settings X in its upper right corner, in reference pixels."""
    return red_cross(frame, (545, 106, 620, 188))


def panel_body(frame):
    """Check the dark, neutral header and list independently of the visible wave HUD."""
    if not is_reference_frame(frame):
        return False
    sample = np.asarray(frame.crop((224, 140, 556, 436)).convert("RGB"))[::5, ::5]
    hi, lo = sample.max(axis=2), sample.min(axis=2)
    dark = (hi < 111) & (hi > 10) & (hi - lo < 31)
    if dark[9:].mean() <= 0.59:
        return False
    if dark[:7].mean() > 0.64:
        return True

    # The search box adds pale lettering and a black outline to two of
    # the seven header rows. Check the gap after the title (x 324–374)
    # and the gray fill and lettering inside Search (x 394–529, y 145–160).
    # These are reference pixels sampled every five pixels from (224, 140).
    # The caller still checks the X or action rows before using the panel.
    search = hi[1:5, 34:62]
    return (
        dark[1:5, 20:31].mean() > 0.85
        and (dark[1:5, 34:62] & (search > 32)).mean() > 0.50
        and (search > 120).mean() > 0.06
    )


def panel_visible(frame):
    """Require the panel background plus a close button or recognizable rows."""
    if not panel_body(frame):
        return False
    return close_point(frame) is not None or len(gray_actions(frame)) >= 2


def fast_panel(frame, reader, *, closing=False):
    """Read the title and actual arrow rows without OCR of the world behind them."""
    if not panel_visible(frame):
        return None
    heading = reader.line(frame, (225, 146, 326, 172), 0.80)
    words = [Word(heading, 0.34, 0.265)]
    if closing:
        return words  # No need to re-read the action rows while closing.
    if not has_settings(words):
        return None
    for center in gray_actions(frame):
        text = action_label(frame, center, reader)
        if text:
            words.append(Word(text, 0.436, (center - 5) / 600))
    return words


def field_wave(frame, reader):
    """Prefer independent match landmarks, with localized labels as a fallback."""
    if lobby_surface(frame):
        return None
    gear = gear_visible(frame)
    if close_point(frame) or panel_visible(frame):
        return None
    if field_visible(frame, gear):
        return [FIELD]
    if not gear:
        return None
    text = reader.line(frame, (153, 55, 232, 81), 0.83)
    if not re.fullmatch(r"wave\s*[:#-]?\s*\d{1,4}", text, re.IGNORECASE):
        text = reader.line(frame, (150, 52, 252, 80), 0.80)
    if re.fullmatch(r"wave\s*[:#-]?\s*\d{1,4}", text, re.IGNORECASE):
        return [Word(text, 0.242, 0.112)]
    clock = reader.line(frame, (350, 125, 450, 148), 0.84)
    words = [Word(clock, 0.5, 0.227)]
    if countdown(words):
        return words
    proposal = ballot(frame, reader)
    if proposal and proposal[0] == "start":
        return [Word("Vote start", 0.5, 0.09), proposal[1]]
    return None


def ready_view(words):
    """Look for the first wave, countdown, start vote or an established match display."""
    return (
        FIELD in words
        or wave_number(words) is not None
        or countdown(words)
        or any(
            letters(w.text) in {"votestart", "votetostart"} and 0.32 < w.x < 0.68 and w.y < 0.24
            for w in words
        )
    )


def settings_words(run, *, closing=False):
    """Read the settings panel, falling back to wider text detection when needed."""
    if supports_lines(getattr(run, "reader", None)):

        def scan(frame):
            """Use the small panel reader before asking the caller for more detail."""
            return fast_panel(frame, run.reader, closing=closing) or field_wave(frame, run.reader)

        words = run.read(scan=scan, expect_settings=True)
    else:
        # Text-only readers do not inspect field overlays or auto-close panels.
        words = run.read()
    if has_settings(words) or (closing and panel_visible(run.frame)):
        return words
    if not panel_visible(run.frame) and ready_view(words):
        return words
    detail = run.read_region(SETTINGS)
    return detail if has_settings(detail) else words


def row_button(frame, center_y):
    """Return the center of an unambiguous action on the named settings row."""
    # A coloured action button has a broad solid fill just above and below
    # its text. A small switch or a label on the left cannot qualify.
    strip = np.asarray(frame.crop((435, center_y - 11, 583, center_y + 12)).convert("RGB"), dtype=float)
    r, g, b = np.moveaxis(strip, 2, 0)
    colour = ((g > 135) & (g > r + 42)) | ((b > 160) & (b > r + 48))
    span = np.flatnonzero(colour.mean(axis=0) > 0.50)
    if not len(span):
        return None
    controls = [
        a for a in np.split(span, np.flatnonzero(np.diff(span) > 6) + 1) if 44 <= a[-1] - a[0] <= 135
    ]
    if len(controls) != 1:
        return None
    return normalized((435 + round(float(np.median(controls[0]))), center_y))


def spawn_button(words, frame):
    """Find a unique spawn row and its action. A nearby Lobby row is never a target."""
    if not has_settings(words):
        return None
    body = [w for w in words if 0.265 < w.x < 0.74 and 0.29 < w.y < 0.755]
    anchors = [
        w
        for w in body
        if letters(w.text)
        in {
            "spawn",
            "tospawn",
            *SPAWN_ACTIONS,
            "backtospawn",
            "teleporttospawnteleport",
            "teleportbacktospawnteleport",
        }
    ]
    if not anchors:
        marker = locate(frame, "Spawn")
        if marker and 0.29 < marker.y < 0.755:
            anchors = [marker]
    if not anchors or max(w.y for w in anchors) - min(w.y for w in anchors) > 0.02:
        return None
    anchor = anchors[0]
    same_row = [w for w in body if abs(w.y - anchor.y) < 0.024]
    if any(
        re.search(r"lobby|leave|quit|shop|buy|robux|respawn|toggle|enabled|disabled", letters(w.text))
        or letters(w.text) in ("on", "off")
        for w in same_row
    ):
        return None
    actions = [
        w
        for w in same_row
        if w.x > 0.535
        and w.x > anchor.x + 0.02
        and letters(w.text) in {"teleport", "go", "tp", "return", "warp"}
    ]
    if len(actions) == 1:
        return actions[0].x, actions[0].y
    if actions:
        return None
    # Spawn and Return to Lobby use the same gray arrow. The label and
    # the measured center must be on the same row. Never use a row number.
    arrows = gray_actions(frame)
    if arrows:
        matches = [y for y in arrows if abs(y - anchor.y * 600) <= 12]
        if len(matches) == 1:
            return normalized((524, matches[0]))
        return None
    # The old UI has a Spawn label and an icon-only action to its right.
    # Use the measured button on this row rather than a fixed click offset.
    return row_button(frame, round(anchor.y * 600))


def settings_hover(before, fresh, target):
    """The Roblox cursor masks the lower-right arm of a verified Settings X."""
    if close_point(before) != target or not panel_body(fresh):
        return False
    header = (230, 145, 535, 171)
    delta = ImageChops.difference(before.crop(header), fresh.crop(header)).convert("L")
    if ImageStat.Stat(delta).mean[0] >= 10:
        return False
    x, y = reference_pixel(target)
    a = np.asarray(fresh.crop((x - 16, y - 16, x + 17, y + 17)).convert("RGB"), dtype=int)
    r, g, b = np.moveaxis(a, 2, 0)
    if ((r > 145) & (r > g + 55) & (r > b + 15)).sum() < 400:
        return False
    light = a.min(axis=2) > 135
    return all(
        sum(light[16 + dy * k, 16 + dx * k] for k in range(2, 9)) >= 4
        for dx, dy in ((-1, 1), (-1, -1), (1, -1))
    )


def close_settings(run, words):
    """Leave only after two clear views. Never press the gear on a vanished menu."""
    clear = x_attempts = 0
    next_press = 0
    gear_used = False
    run.note("Closing Settings and checking the playfield")
    for sample in range(20):
        if sample:
            run.wait(0.075)
            words = settings_words(run, closing=True)
        if not has_settings(words) and not panel_visible(run.frame):
            if ready_view(words):
                clear += 1
                if clear == 2:
                    return
            else:
                clear = 0
            continue
        clear = 0
        if gear_used or sample < next_press:
            continue

        # Prefer the X, with extra hover time on a missed press. Allow the
        # close animation to finish before another click can be sent.
        point = close_point(run.frame) if x_attempts < 2 else None
        if point is None:
            if sample < 2 or not gear_visible(run.frame):
                continue
            point = GEAR

        def still_open(fresh, target=point):
            """Check that the settings panel survived the hover before closing it."""
            if not panel_body(fresh):
                return False
            if target == GEAR:
                # The gear toggles both ways. Recheck the specific panel
                # under the cursor before permitting this last fallback.
                if not gear_visible(fresh) or (panel_visible(run.frame) and not panel_visible(fresh)):
                    return False
                header = (230, 145, 535, 171)
                delta = ImageChops.difference(run.frame.crop(header), fresh.crop(header)).convert("L")
                return ImageStat.Stat(delta).mean[0] < 10
            current = close_point(fresh)
            if not current:
                return settings_hover(run.frame, fresh, target)
            return bool(
                current
                and abs(current[0] - target[0]) * 800 <= 6
                and abs(current[1] - target[1]) * 600 <= 6
            )

        if point == GEAR:
            run.note("Closing the still-visible Settings panel with the gear")
        elif x_attempts:
            run.note("Retrying the Settings X")
        settle = 0.15 if x_attempts or point == GEAR else 0.085
        if point != GEAR:
            # A hover animation can make the X unreadable on every attempt.
            # Count those attempts too so the gear fallback stays reachable.
            x_attempts += 1
        if run.desktop.confirmed_click(point, still_open, settle=settle):
            gear_used = point == GEAR
            next_press = sample + 5
    raise ValueError("Could not verify that Settings closed. Stopped before using the covered playfield.")


def position_at_spawn(run):
    """One attempt on entry or replay, before any placement coordinates exist."""
    if run.mode not in ("play", "repeat") or run.spawn_checked or lobby_surface(run.frame, run.words):
        return
    run.spawn_checked = True
    wave = wave_number(run.words)
    before_wave = run.launched_match and (
        run.prestart
        or countdown(run.words)
        or FIELD in run.words
        or (gear_visible(run.frame) and field_visible(run.frame, True))
    )
    if (
        (wave is None and not before_wave)
        or (wave and wave > 1 and not run.launched_match)
        or not gear_visible(run.frame)
    ):
        return
    if any(
        letters(w.text) in {"victory", "defeat", "results", "settings", "purchase"}
        for w in run.words
        if 0.2 < w.x < 0.8
    ):
        return
    run.note("Looking for Teleport to Spawn in match settings")
    run.settings_requested = True
    run.desktop.click(GEAR)
    # At 340 ms the title is still sliding and can trigger a full OCR pass.
    run.wait(0.48)
    words = settings_words(run)
    if not has_settings(words):
        run.wait(0.14)
        words = settings_words(run)
    if not has_settings(words):
        if panel_visible(run.frame):
            close_settings(run, words)
        run.note("Settings unconfirmed. Keeping the current view")
        return
    return search_settings(run, words)


def search_settings(run, words):
    """Continue inside an already verified panel, including after a focus pause."""
    previous = None
    # A clipped Spawn row can leave only Lobby and Vote to Lose visible.
    # These are below Spawn even when the scrollbar is faint or hidden.
    direction = settings_step(run.frame)
    below_spawn = any(letters(w.text) in {"returntolobby", "teleporttolobby", "votetolose"} for w in words)
    if below_spawn:
        direction = 1
    scans = 18
    reversed_once = False
    hover_misses = 0
    in_list = False
    for tick in range(scans):
        if not has_settings(words):
            if panel_visible(run.frame):
                close_settings(run, words)
            return
        point = spawn_button(words, run.frame)
        if (
            point is None
            and (gray_actions(run.frame) or not close_point(run.frame))
            and not any("lobby" in letters(w.text) or "votetolose" in letters(w.text) for w in words)
        ):
            # A magnified second pass helps when the title is clear but the
            # list was too small for full-frame recognition.
            detail = run.read_region(SETTINGS)
            if detail:
                heading = [w for w in words if has_settings([w])]
                point = spawn_button([*heading, *detail], run.frame)
        if point:
            run.note(f"Checking Teleport to Spawn at row {round(point[1] * 600)}")
            # Reject scroll inertia or a panel that disappeared while reading.
            if gray_actions(run.frame):
                before = run.frame
                y = round(point[1] * 600)

                def still_spawn(fresh, y=y, before=before):
                    """Verify the observed row is still the teleport action before clicking
                    it.
                    """
                    return same_spawn_action(before, fresh, y, run.reader)

                # A focus change during mouse-down can leave the outcome
                # unknown. Never resend an action after that interruption.
                run.spawn_sent = True
                if not run.desktop.confirmed_click(point, still_spawn):
                    run.spawn_sent = False
                    hover_misses += 1
                    run.note("Spawn row changed while aiming. Click withheld")
                    if hover_misses >= 2:
                        break
                    run.desktop.aim(normalized((400, 273)))
                    run.wait(0.24)
                    words = settings_words(run)
                    continue
            else:
                run.spawn_sent = True
                run.desktop.click(point)
            run.note("Sent Teleport to Spawn click before mapping")
            run.wait(0.17)
            close_settings(run, settings_words(run, closing=True))
            return True
        # We already found Spawn. If it disappeared on the stationary
        # recheck, scrolling farther would carry us past it toward Lobby.
        if hover_misses:
            break
        panel = run.frame.crop((240, 178, 558, 420)).convert("L").resize((96, 74))
        if tick == scans - 1:
            break
        if previous is not None and ImageStat.Stat(ImageChops.difference(previous, panel)).mean[0] < 3:
            if reversed_once or below_spawn:
                break
            direction = -direction
            reversed_once = True
        previous = panel
        point = normalized((400, 273))
        if hasattr(type(run.desktop), "confirmed_menu_tick"):

            def settings_visible(fresh):
                """Require the menu to remain visible while scrolling."""
                return bool(
                    not lobby_surface(fresh)
                    and panel_visible(fresh)
                    and has_settings(fast_panel(fresh, run.reader, closing=True) or [])
                )

            # After the first tick the pointer is already inside the list.
            # Keep both the position check and menu check on every tick.
            send = run.desktop.confirmed_menu_tick
            if in_list and hasattr(type(run.desktop), "continue_list"):
                send = run.desktop.continue_list
            if not send(point, direction, settings_visible):
                words = settings_words(run)
                break
            in_list = True
        else:
            run.desktop.menu_tick(point, direction)
        # Wait for scroll easing before locating the action row.
        run.wait(0.32)
        words = settings_words(run)
    if has_settings(words) or panel_visible(run.frame):
        close_settings(run, words)
    run.note("No verified Teleport to Spawn button. Keeping the current position")
