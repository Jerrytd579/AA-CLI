"""Small visual checks on one frame, with no desktop input.

A mask is an array of True or False values, one per pixel. For example,
(r < 113) & (g > 154) & (b > 165) marks blue-green pixels. Summing that
mask counts how much of a region has that color. A color can suggest a
button. A position, a label or a second feature helps distinguish it from
similar colors in the world. NumPy arrays index rows before columns.
"""

import re
from functools import cache
from math import dist

import numpy as np
from PIL import Image

from aa_cli.config.fixed import hotbar_center, normalized, reference_pixel
from aa_cli.vision.reading import Word, is_reference_frame, read_key, read_letters, supports_lines

from .field import Card, placement_feedback

FIELD = Word("Match HUD", 0.905, 0.865)


def red_cross(frame, box):
    """Find a white X with a red surround in a box of reference pixels. Return a relative point."""
    if not is_reference_frame(frame):
        return None
    crop = np.asarray(frame.crop(box).convert("RGB"))
    r, g, b = np.moveaxis(crop, 2, 0)
    red = (r > 162) & (g < 125) & (b < 135)
    if red.sum() < 100:
        return None
    white = crop.min(axis=2) > 175
    y, x = np.nonzero(white[11:-11, 11:-11])
    if not len(x):
        return None
    x, y = x + 11, y + 11
    # Test each possible center independently. A red health bar elsewhere
    # in the search box must neither move the target nor hide the button.
    arms = np.array(
        [
            sum(white[y + dy * d, x + dx * d].astype(int) for d in (3, 4, 5, 6))
            for dx, dy in ((1, 1), (1, -1), (-1, 1), (-1, -1))
        ]
    )
    surround = sum(
        red[y + dy * d, x + dx * d].astype(int)
        for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1))
        for d in (9, 10, 11)
    )
    valid = (arms.min(axis=0) >= 2) & (arms.sum(axis=0) >= 13) & (surround >= 7)
    if not valid.any() or np.ptp(x[valid]) > 9 or np.ptp(y[valid]) > 9:
        return None
    return normalized(
        (
            box[0] + round(float(np.median(x[valid]))),
            box[1] + round(float(np.median(y[valid]))),
        )
    )


def visible_cards(frame):
    """Use the level strip, name strip and portrait. Ignore the amount shown."""
    if not is_reference_frame(frame):
        return []
    row = np.asarray(frame.crop((206, 512, 590, 574)).convert("RGB"))
    cards = []
    for i in range(6):
        tile = row[:, i * 64 : (i + 1) * 64]
        white = tile.min(axis=2)
        level = (white[5:18, 7:37] >= 174).sum()
        name = (white[47:60, 9:60] >= 168).sum()
        portrait = tile[16:47, 9:56].max(axis=2)
        detail = portrait.std() > 25 and (portrait > 165).sum() > 60
        # Unaffordable units dim to half brightness. Look for gray ink in
        # BOTH text rows, a dark tile, and a colored portrait between them.
        dim = False
        if level < 8 or name < 12:
            ink = (white > 75) & (np.ptp(tile, axis=2) < 28)
            dim = (
                ink[5:18, 7:37].sum() >= 18
                and ink[47:60, 9:60].sum() >= 36
                and np.ptp(tile[16:47, 9:56], axis=2).mean() > 13
                and np.median(white[5:18, 7:37]) < 65
            )
        if dim or (level >= 8 and name >= 12) or (detail and name >= 24 and level >= 3):
            cards.append(Card.from_slot(i + 1))
    return cards


def lobby_sidebar(frame):
    """The left Play and Servers tiles are absent once a level loads."""
    if not is_reference_frame(frame):
        return False
    patch = np.asarray(frame.crop((62, 274, 111, 429)).convert("RGB"))
    r, g, b = np.moveaxis(patch[:48], 2, 0)
    if ((r < 125) & (g > 148) & (b > 153)).sum() < 165:
        return False

    def label_ink(tile):
        """Count the distinctive lettering inside a sidebar tile."""
        return (tile.min(axis=2) > 165).sum() >= 36 and (tile.max(axis=2) < 117).sum() >= 28

    if not (label_ink(patch[28:47]) and label_ink(patch[132:155])):
        return False
    # Future City buildings match both lobby tile colors. The minimap
    # outline and gold field tab together identify the actual battle HUD.
    return not (minimap_frame(frame) and field_tab(frame))


def lobby_surface(frame, words=()):
    """A lobby or stage picker overrides inferred wave and minimap cues."""
    for w in words:
        title = "".join(w.text.casefold().split()).strip("?:")
        if (title == "play" and w.x < 0.2) or (title in {"area", "areas"} and w.x > 0.8):
            return True
        if title in {
            "regularstages",
            "pickteleport",
            "regularstage",
            "wheredoyouwanttoplay",
            "playhere",
            "selectworld",
            "selectstage",
            "selectact",
            "selectaworld",
            "selectalevel",
            "selectastage",
            "selectanact",
            "selectlevel",
        }:
            return True
    return lobby_sidebar(frame)


def minimap_frame(frame):
    """The minimap has thin straight edges. Broad blue scenery is not a rim."""
    if not is_reference_frame(frame):
        return False
    a = np.asarray(frame.crop((640, 440, 800, 598)).convert("RGB"), dtype=np.int16)
    r, g, b = np.moveaxis(a, 2, 0)
    cyan = (g > 138) & (b > 138) & (g - r > 32) & (b - r > 32)

    def edge(band):
        """Test a narrow band for the border around the corner map."""
        # Each row here runs along an edge. Check the falloff inwards, too.
        counts = band.mean(axis=1)
        return counts.max() >= 0.64 and (counts >= 0.58).sum() <= 6 and counts.min() < 0.34

    top = edge(cyan[:13, 22:138])
    bottom = edge(cyan[-14:, 22:138])
    left = edge(cyan[22:136, :15].T)
    right = edge(cyan[22:136, -14:].T)
    return bool(top and bottom and (left or right))


def field_tab(frame):
    """Look for the gold and white markings on the match information tab."""
    r, g, b = np.moveaxis(np.asarray(frame.crop((753, 275, 796, 325)).convert("RGB")), 2, 0)
    gold = (r > 159) & (g > 146) & (b < 130)
    return 145 <= gold.sum() <= 650 and (np.min(np.stack([r, g, b]), axis=0) > 178).sum() >= 20


def central_notice(frame):
    """Decide whether to read the full text despite a visible health bar.

    A client dialog can cover just the middle of an 800 x 600 image.
    A broad, flat gray background with light text warrants another read.
    Only actual words in the expected layout can authorize an action.
    """
    if not is_reference_frame(frame):
        return False
    patch = frame.crop((264, 262, 536, 338)).convert("L")
    tones = patch.histogram()
    return max(tones[15:121]) > 0.70 * patch.width * patch.height and sum(tones[190:]) >= 24


def field_visible(frame, gear=False):
    """A match needs independent HUD landmarks, even when the balance is zero."""
    if not is_reference_frame(frame) or lobby_sidebar(frame):
        return False
    rim = minimap_frame(frame)
    tab = field_tab(frame)
    if not (rim or tab):
        return False
    r, g, b = np.moveaxis(np.asarray(frame.crop((210, 38, 591, 60)).convert("RGB"), dtype=np.int16), 2, 0)
    green = ((g > 138) & (g - r > 50) & (g - b > 42)).sum(axis=1)
    bar = green.max() >= 126 and (green >= 126).sum() <= 14
    if rim and (tab or bar):
        return True
    # Gear and portraits are shared by the lobby and field. They can only
    # supplement two unique controls or a map with a visible path.
    if not gear or not visible_cards(frame):
        return False
    if tab and bar:
        return True
    if rim:
        from .minimap import green_route

        return green_route(frame) is not None
    return False


def groups(indices, gap=1):
    """Split sorted pixel positions at gaps to separate neighboring shapes."""
    if indices.size:
        yield from np.split(indices, np.flatnonzero(np.diff(indices) > gap) + 1)


def player_profile(frame, reader, *, hovered=False):
    """Return the close point for a confirmed profile in the lobby or on the field."""
    if not is_reference_frame(frame) or not supports_lines(reader):
        return False
    for offset in (0, -36):
        if profile_at(frame, reader, offset, hovered):
            return normalized((718, 212 + offset))
    return False


def profile_at(frame, reader, offset, hovered):
    """The lobby card is 36 reference pixels higher. Verify both tabs at that offset."""
    badge = np.asarray(frame.crop((704, 200 + offset, 733, 225 + offset)).convert("RGB"))
    r, g, b = np.moveaxis(badge, 2, 0)
    if ((r > 160) & (g < 115) & (b < 145)).sum() < (90 if hovered else 190):
        return False
    if not hovered and (badge.min(axis=2) > 200).sum() < 28:
        return False
    for x, expected in ((554, "units"), (618, "titles")):
        tab = np.asarray(frame.crop((x - 29, 287 + offset, x + 29, 304 + offset)).convert("RGB"))
        if ((tab[:, :, 1] > 165) & (tab[:, :, 0] < 140) & (tab[:, :, 2] < 145)).sum() < 160:
            return False
        if not any(
            reader.line(frame, (x - w, 288 + offset, x + w, 304 + offset), 0.70).strip().lower() == expected
            for w in (25, 29, 22)
        ):
            return False
    return True


def compact_invitation(frame, x, y, *, hovering=False):
    """Recognize one small lobby offer by its X, heading, body and Accept button.

    At 800 x 600 reference size up to three offers stack above the Units
    filters. The X is smaller than the original tournament dialog's X.
    Only the X is an action target. Green Accept is a visual landmark.
    """
    badge = np.asarray(frame.crop((x - 10, y - 8, x + 10, y + 8)).convert("RGB"))
    r, g, b = np.moveaxis(badge, 2, 0)
    if ((r > 158) & (g < 108) & (b < 130)).sum() < (55 if hovering else 93):
        return False
    if not hovering and (badge[2:14, 4:16].min(axis=2) > 162).sum() < 13:
        return False
    body = np.asarray(frame.crop((x - 111, y + 3, x - 12, y + 71)).convert("RGB"))
    r, g, b = np.moveaxis(body, 2, 0)
    title = (r[:16] > 166) & (g[:16] > 125) & (b[:16] < 122)
    accept = (r[49:] < 135) & (g[49:] > 136) & (b[49:] < 120)
    return bool(title.sum() > 60 and accept.sum() > 400 and (body[17:48].max(axis=2) < 98).mean() > 0.56)


def invitation(frame):
    """Find the event ad by its specific panel layout, including shifted copies.

    Look for the red close badge, both white diagonal strokes, a dark body,
    yellow heading and green CTA below. Never return the CTA itself.
    """
    if not is_reference_frame(frame):
        return None
    left, top = 470, 84
    for y in (254, 170, 87):
        if compact_invitation(frame, 734, y):
            return normalized((734, y))
    crop = np.asarray(frame.crop((left, top, 800, 412)).convert("RGB"))
    r, g, b = np.moveaxis(crop, 2, 0)
    red = (r > 163) & (g < 112) & (b < 130)

    # Check the original badge area independently. A red floor or player
    # effect anywhere else in the same row must not hide the X.
    def candidates():
        """Propose centers for the close button from connected bands of red."""
        fixed = red[203 - top : 230 - top, 746 - left : 776 - left]
        if fixed.sum() >= 148 and (fixed.sum(axis=1) >= 8).sum() >= 12:
            # Scaling can divide the red fill into two islands at the white X.
            # Test the known center itself before considering other locations.
            yield 760, 216
        for ys in groups(np.flatnonzero(red.sum(axis=1) >= 10), 2):
            if not 12 <= len(ys) <= 68:
                continue
            for xs in groups(np.flatnonzero(red[ys].sum(axis=0) >= 7), 4):
                if not 14 <= len(xs) <= 43:
                    continue
                used = ys[red[ys][:, xs].sum(axis=1) >= 8]
                if len(used) >= 12:
                    yield left + int((xs[0] + xs[-1]) / 2), top + int((used[0] + used[-1]) / 2)

    for x, y in candidates():
        if x > 790 or y < 98:
            continue
        patch = np.asarray(frame.crop((x - 12, y - 12, x + 13, y + 13)).convert("RGB"))
        light = patch.min(axis=2) > 170
        if not any(
            all(
                sum(bool(light[cy + j * k, cx + i * k]) for k in range(2, 8)) >= 3
                for i, j in ((-1, -1), (-1, 1), (1, -1), (1, 1))
            )
            for cx in range(10, 15)
            for cy in range(10, 15)
        ):
            continue
        body = np.asarray(frame.crop((x - 160, y + 5, x - 7, y + 110)).convert("RGB"))
        rr, gg, bb = np.moveaxis(body, 2, 0)
        yellow = ((rr[:26] > 174) & (gg[:26] > 142) & (bb[:26] < 115)).sum()
        accept = ((gg[71:] > 147) & (rr[71:] < 116) & (bb[71:] < 128)).sum()
        dark = (body.max(axis=2) < 94).mean()
        if dark > 0.33 and yellow > 75 and accept > 700:
            return normalized((x, y))
    return None


def invitation_hover(before, fresh, point):
    """Only accept a cursor-obscured X on the same previously identified ad."""
    if not is_reference_frame(fresh) or invitation(before) != point:
        return False
    x, y = reference_pixel(point)
    if x == 734 and y in (254, 170, 87) and compact_invitation(before, x, y):
        return compact_invitation(fresh, x, y, hovering=True)
    body = (x - 160, y + 32, x - 25, y + 113)
    delta = np.asarray(before.crop(body).convert("RGB"), dtype=int) - np.asarray(
        fresh.crop(body).convert("RGB")
    )
    if np.abs(delta).mean() > 6:
        return False
    badge = np.asarray(fresh.crop((x - 12, y - 12, x + 13, y + 13)).convert("RGB"), dtype=int)
    r, g, b = np.moveaxis(badge, 2, 0)
    return bool(
        ((r > 140) & (r > g + 55) & (r > b + 25)).sum() >= 160 and (badge.min(axis=2) > 150).sum() >= 30
    )


def lower_notice(frame, reader):
    """Read the centered red toast just above the balance, below the map view."""
    region = np.asarray(frame.crop((155, 444, 645, 486)).convert("RGB"), dtype=np.int16)
    r, g, b = np.moveaxis(region, 2, 0)
    red = (r > 163) & (r - g > 54) & (r - b > 44)
    # Restrict OCR to a line of lettering, excluding isolated health bars,
    # hotbar outlines and large red overlays during placement.
    # Effects left and right of the toast can obscure its horizontal bounds.
    # Only read the newest row. Old low-funds notices move up on wave payout.
    center = red[8:32, 135:355]
    if all(85 < part.sum() < 1000 for part in np.array_split(center, 3, axis=1)):
        text = reader.line(frame, (280, 448, 520, 482), 0.68)
        if placement_feedback(text) == "funds":
            return Word(text, 0.5, 464 / 600)
    for band in groups(np.flatnonzero(red[:, 160:330].sum(axis=1) >= 9), 2):
        if not 8 <= len(band) <= 27:
            continue
        xs = np.flatnonzero(red[band].sum(axis=0) >= 2)
        if len(xs) < 65 or abs(int(xs[0]) + int(xs[-1]) - 490) > 80:
            continue
        a, b = int(band[0]), int(band[-1])
        line = (150 + int(xs[0]), 440 + a, 161 + int(xs[-1]), 449 + b)
        text = reader.line(frame, line, 0.64)
        if placement_feedback(text):
            return Word(text, 0.5, (444 + (a + b) / 2) / 600)
    return None


def cursor_controls(frame, reader, slot, site):
    """A faint ghost can still show the three placement commands at the cursor."""
    if not is_reference_frame(frame) or not supports_lines(reader) or red_counter(frame, slot):
        return False
    x, y = reference_pixel(site)
    if x + 113 >= 800 or y + 91 >= 513:
        return False
    matches = 0
    for dy, expected in ((29, "place"), (50, "rotate"), (72, "cancel")):
        text = reader.line(frame, (x + 29, y + dy, x + 113, y + dy + 19), 0.72)
        matches += text.strip().casefold() == expected
    if matches < 2:
        return False
    count = selection_count(frame, reader, slot)
    return bool(count and count[0] < count[1])


def selection_count(frame, reader, slot):
    """Read the selected card's fraction above its level, never the price."""
    if not is_reference_frame(frame) or not supports_lines(reader):
        return None
    x, _ = hotbar_center(slot)
    readings = []
    red = red_counter(frame, slot)
    for dx, top, bottom in ((18, 506, 524), (16, 505, 524), (22, 505, 524), (20, 504, 525), (19, 507, 523)):
        value = reader.line(frame, (x - dx, top, x + dx + 1, bottom), 0.78)
        # Parts of the selected border read as trailing punctuation on e.g.
        # "6/6-". Never reconstruct a missing slash or guess a digit.
        if red:
            value = value.rstrip(" :-")
        match = re.fullmatch(r"(\d{1,2})\s*/\s*([1-9]\d?)", value)
        if match:
            used, limit = map(int, match.groups())
            if used <= limit:
                readings.append((used, limit))
        if len(readings) == 2:
            return readings[0] if readings[0] == readings[1] else None
    # The glowing border on a narrow 1/1 can add dashes on both sides.
    # Require an intact full-width reading before tightening the crop.
    if readings == [(1, 1)]:
        for dx, top, bottom in ((14, 506, 523), (15, 507, 522)):
            value = reader.line(frame, (x - dx, top, x + dx + 1, bottom), 0.78)
            if re.fullmatch(r"1\s*/\s*1", value):
                return (1, 1)
    return None


def full_counter(frame, slot, count):
    """The selected fraction changes from white to red at the limit."""
    return bool(count and count[0] == count[1] and red_counter(frame, slot))


def red_counter(frame, slot):
    """Cheap candidate test only. Always verify the printed fraction too."""
    if not is_reference_frame(frame):
        return False
    x, _ = hotbar_center(slot)
    a = np.asarray(frame.crop((x - 17, 508, x + 18, 521)).convert("RGB"))
    red = (a[:, :, 0] > 185) & (a[:, :, 1] < 130) & (a[:, :, 2] < 155)
    return bool(red.sum() >= 100 and red[:, :12].sum() >= 25 and red[:, -12:].sum() >= 25)


@cache
def _selection_outline():
    """Draw a tiny reference V once, with a light center and a dark rim.

    The game marks a selected tower with a downward chevron. Half-pixel
    coordinates keep the two arms symmetric on an even-width pixel grid.
    """
    import cv2

    shape = np.zeros((13, 18), dtype=np.float32)
    corners = np.array([[6, 6], [17, 17], [28, 6]], dtype=np.int32)
    cv2.polylines(shape, [corners], False, -1.0, 9, shift=1)
    cv2.polylines(shape, [corners], False, 1.0, 4, shift=1)
    return shape


def selected_neighbor(frame, point, peers):
    """Reject a clear selection marker over another copy, never infer Max from it.

    The marker floats about 20 reference pixels above the saved location.
    Search only the nearby 800 x 600 field region. A weak fit, two similar
    shapes or an icon between towers leave the ordinary panel checks in charge.
    """
    if not is_reference_frame(frame):
        return False
    import cv2

    x, y = reference_pixel(point)
    area = frame.crop((x - 68, y - 70, x + 69, y + 40)).convert("RGB")
    scores = cv2.matchTemplate(
        np.asarray(area.convert("L"), dtype=np.float32), _selection_outline(), cv2.TM_CCOEFF_NORMED
    )
    _, best, _, (u, v) = cv2.minMaxLoc(scores)
    if best < 0.70:
        return False
    scores[max(v - 7, 0) : v + 8, max(u - 10, 0) : u + 11] = 0
    # The center falls between two columns. Look at both arms of the
    # pale blue V so a one-pixel difference in scale is harmless.
    core = area.crop((u + 7, v + 6, u + 11, v + 9))
    red, green, blue = np.moveaxis(np.asarray(core), 2, 0)
    pale = (red > 100) & (red < green) & (green < blue)
    if scores.max() > best - 0.09 or pale.sum() < 3:
        return False
    base = (x - 68 + u + 9, y - 70 + v + 6 + 20)
    return dist(base, (x, y)) > 20 and any(dist(base, reference_pixel(p)) < 10 for p in peers)


def tower_footer(frame):
    """Identify the red Sell or Unsellable button beside the cyan target selector."""
    row = np.asarray(frame.crop((16, 379, 135, 400)).convert("RGB"))
    r, g, b = np.moveaxis(row[:, 64:], 2, 0)
    if ((r > 166) & (g < 130) & (b < 138)).sum() < 150:
        return False
    r, g, b = np.moveaxis(row[:, :59], 2, 0)
    return bool(((r < 130) & (g > 155) & (b > 155)).sum() > 170)


def tower_close_visible(frame):
    """Locate the left panel even when a hand or targeting arrow hides its X.

    Only use this extra evidence for closing or avoiding a panel. Spending
    and ability actions still require their original controls to be visible.
    """
    if not is_reference_frame(frame):
        return False
    a = np.asarray(frame.crop((140, 215, 293, 340)).convert("RGB"))
    badge = a[:25, 125:]
    r, g, b = np.moveaxis(badge, 2, 0)
    white = badge.min(axis=2) > 175
    # SDR preserves the long gold rule but its green channel can fall
    # below 120. Keep the brighter legacy rule for washed-out captures.
    gold = a[11:20, :115].astype(np.int16)
    gr, gg, gb = np.moveaxis(gold, 2, 0)
    border = ((gr > 170) & (gg > 170)) | ((gr > 145) & (gg > 95) & (gg > gb + 55))
    if border.any(axis=0).sum() <= 65 or (a[35:115, 8:118].max(axis=2) < 105).mean() <= 0.55:
        return False
    # A dark card in a Summer vote can have a gold edge too. Require
    # either the four arms on a red X or both independent footer buttons.
    cross = ((r > 165) & (g < 105) & (b < 125)).sum() >= 145 and all(
        sum(bool(white[12 + i * k, 12 + j * k]) for k in range(2, 8)) >= 3 for i in (-1, 1) for j in (-1, 1)
    )
    return bool(cross or tower_footer(frame))


def horizon_visible(frame):
    """Detect a persistently sky-heavy opening like the supplied Greenie view."""
    if not is_reference_frame(frame):
        return False
    a = np.asarray(frame.crop((120, 76, 665, 390)).resize((120, 72), Image.Resampling.BOX), dtype=np.int16)
    r, g, b = np.moveaxis(a, 2, 0)
    sky = (b > 202) & (g > 161) & (r > 87) & (b - r > 16) & (b >= g)
    return bool(
        sky[:24].mean() > 0.58
        and sky[50:].mean() < 0.23
        and sky[:24, :37].mean() > 0.38
        and sky[:24, -37:].mean() > 0.38
    )


def feedback_lines(frame, reader, before=None):
    """Try short, centered colored messages before invoking the text detector."""
    notice = lower_notice(frame, reader)
    if notice:
        return [notice]
    a = np.asarray(frame.crop((174, 77, 626, 461)).convert("RGB"))
    r, g, b = np.moveaxis(a, 2, 0)
    ink = (r > 179) & (g < 181) & (b < 152) & (r.astype(np.int16) - g > 42)
    # White and gold messages need to be new. Static bright path markers,
    # floating names and objects in the scene are poor OCR candidates.
    if is_reference_frame(before):
        old = np.asarray(before.crop((174, 77, 626, 461)).convert("RGB"))
        bright = (r > 200) & (g > 181) & ((b < 129) | (b > 192))
        added = bright & ((old[:, :, 0] < 160) | (old[:, :, 1] < 145))
        if added[:, 166:286].sum() >= 88:
            for lines in groups(np.flatnonzero(added[:, 166:286].sum(axis=1) >= 9), 2):
                if not 7 <= len(lines) <= 25:
                    continue
                y0, y1 = int(lines[0]), int(lines[-1] + 1)
                xs = np.flatnonzero(added[y0:y1].sum(axis=0) >= 2)
                if len(xs) < 70 or abs(int(xs[0]) + int(xs[-1]) - 452) > 55:
                    continue
                text = reader.line(frame, (171 + int(xs[0]), 74 + y0, 178 + int(xs[-1]), 81 + y1), 0.64)
                if placement_feedback(text):
                    return [Word(text, 0.5, (77 + (y0 + y1) / 2) / 600)]
                break
    # A banner must cross the center. Reject thin red enemy health bars.
    for lines in list(groups(np.flatnonzero(ink[:, 166:286].sum(axis=1) >= 5), 2))[:5]:
        if not 7 <= len(lines) <= 27:
            continue
        y0, y1 = int(lines[0]), int(lines[-1] + 1)
        xs = np.flatnonzero(ink[y0:y1].any(axis=0))
        if len(xs) < 58 or abs(int(xs[0]) + int(xs[-1]) - 452) > 100:
            continue
        text = reader.line(frame, (171 + int(xs[0]), 74 + y0, 178 + int(xs[-1]), 80 + y1), 0.65)
        if placement_feedback(text) or re.search(r"victory|defeat|purchase|select a card", text, re.I):
            return [Word(text, 0.5, (77 + (y0 + y1) / 2) / 600)]
    return []


def persistent_unit(before, first, second, site):
    """A new, localized visible object must outlast cancellation of the preview."""
    x, y = reference_pixel(site)
    box = (x - 32, y - 50, x + 32, y + 24)
    a, b, c = [np.asarray(f.crop(box).convert("RGB"), dtype=np.int16) for f in (before, first, second)]
    changed = (np.max(abs(a - b), axis=2) > 50) & (np.max(abs(a - c), axis=2) > 50)
    stable = changed & (np.max(abs(b - c), axis=2) < 32)
    core = stable[15:58, 17:47]
    return (
        core.sum() >= 90
        and (core.sum(axis=1) >= 4).sum() >= 10
        and (core.sum(axis=0) >= 4).sum() >= 7
        and core[21:].sum() >= 24
        and core.mean() > stable[:, :8].mean() + 0.03
        and core.mean() > stable[:, -8:].mean() + 0.03
    )


def lobby_icons(frame):
    """Look for blue-green icon backgrounds at both sides of the lobby."""
    if not is_reference_frame(frame):
        return False

    def cyan(box):
        """Check that a rectangle contains enough pixels in the expected color range."""
        r, g, b = np.moveaxis(np.asarray(frame.crop(box).convert("RGB")), 2, 0)
        return ((r < 113) & (g > 154) & (b > 165)).sum() > 135

    return cyan((58, 270, 114, 325)) and cyan((735, 446, 793, 504))


def confirmed_lobby(frame, reader):
    """Require a matching label as well as icon colors to exclude blue maps."""
    # Planet Greenie's blue terrain can satisfy both cyan icon masks.
    if not lobby_icons(frame):
        return False
    for box, expected in (((741, 478, 792, 501), "areas"), ((65, 300, 108, 323), "play")):
        if read_letters(reader, frame, box, 0.6) == expected:
            return True
    return False


def mode_dialog(f, r, *, panel=None):
    """Recognize the shared event selector by its heading and local play option."""

    def matches(box, threshold, name):
        """Event screens may supply an already detected set of smaller labels."""
        if panel is not None:
            return bool(panel.label(box, threshold, name))
        return read_key(r, f, box, threshold) == name

    return matches((278, 211, 536, 265), 0.58, "selectmode") and matches(
        (236, 344, 337, 377), 0.55, "playhere"
    )
