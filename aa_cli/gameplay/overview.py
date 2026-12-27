"""Read the scrollable Unit Overview and manage its own controls.

The main visual route upgrades by clicking saved map positions. Its final
audit uses this drawer as an independent view. The older price-based path
also uses it for team upgrades. Auto Upgrades in this drawer and the Auto
ability switch on a selected unit change different game settings.
"""

import re
import time
from collections import Counter
from dataclasses import dataclass

import numpy as np
from PIL import Image, ImageChops, ImageDraw, ImageOps, ImageStat

from aa_cli.config.fixed import SIZE, hotbar_center, normalized
from aa_cli.desktop.control import active_time
from aa_cli.vision.field import MatchOver, amount
from aa_cli.vision.match_hud import outlined_price
from aa_cli.vision.reading import Word, is_reference_frame, read_key, supports_lines
from aa_cli.vision.signals import FIELD, field_tab, field_visible
from aa_cli.vision.text import key

from .squad import currency_slots

TITLE = (550, 49, 774, 88)
# Roblox draws its own cursor over hovered text. Keep its tip on the
# lower right padding, inside the control but away from state and price.
AUTO = normalized((614, 463))
LIST = normalized((664, 308))
UPGRADE_INTERVAL = 0.18


def arrow(frame, opened):
    """The yellow F tab moves left when the right drawer opens."""
    if not is_reference_frame(frame):
        return None
    x = 493 if opened else 775
    a = np.asarray(frame.crop((x - 20, 275, x + 20, 325)).convert("RGB"))
    r, g, b = np.moveaxis(a, 2, 0)
    yellow = (r > 150) & (g > 154) & (b < 124)
    if not 27 <= (a[12:38, 8:30].min(axis=2) > 180).sum() <= 175:
        return None
    # Lit windows on Walled City introduce unrelated yellow pixels around
    # the tab. Measure only the connected triangle surrounding the white F.
    mask = Image.fromarray(yellow.astype(np.uint8)).copy()
    parts = []
    for seed in ((10, 25), (28, 25), (20, 14), (20, 35)):
        if mask.getpixel(seed) != 1:
            continue
        ImageDraw.floodfill(mask, seed, 2)
        y, u = np.nonzero(np.asarray(mask) == 2)
        # Hover tints the F blue and separates the yellow triangle into
        # two pieces. Retain only substantial pieces inside the tab.
        if len(y) >= 45 and u.min() >= 3 and u.max() <= 36 and y.min() >= 3 and y.max() <= 46:
            parts.append((y, u))
            y, u = (np.concatenate(axis) for axis in zip(*parts))
        if (
            225 <= len(y) <= 530
            and 20 <= np.ptp(u) <= 31
            and 28 <= np.ptp(y) <= 42
            and abs((int(u.min()) + int(u.max())) / 2 - 20) <= 5
            and abs((int(y.min()) + int(y.max())) / 2 - 25) <= 4
        ):
            return normalized((x, 300))
        ImageDraw.floodfill(mask, seed, 0)
    return None


def drawer_header(frame):
    """Check for the wide gold heading on the black strip above the card list.

    Effects behind the F tab can join the edges of its yellow triangle.
    Sample the header sparsely first to avoid text recognition during
    ordinary gameplay. The header alone never authorizes a click.
    """
    if not is_reference_frame(frame):
        return False
    sample = np.asarray(frame.crop(TITLE).convert("RGB"))[::3, ::3]
    red, green, blue = np.moveaxis(sample, 2, 0)
    gold = (red > 182) & (green > 107) & (blue < 105)
    return bool(gold.any(axis=0).sum() >= 38 and (sample.max(axis=2) < 75).mean() > 0.48)


def overview_visible(frame, reader):
    """Verify the title and either the F icon or the two-column unit layout."""
    if not supports_lines(reader) or not (
        arrow(frame, True) or (drawer_header(frame) and _card_rows(frame))
    ):
        return False
    return any(
        read_key(reader, frame, box, 0.84) == "unitoverview"
        for box in (TITLE, (553, 52, 767, 86), (555, 48, 765, 90))
    )


def auto_state(frame, reader):
    """Use whole labels. 'Inactive' must never pass an 'active' suffix test."""
    if not overview_visible(frame, reader):
        return None
    readings = []
    for box in ((544, 449, 623, 465), (544, 450, 623, 464), (542, 448, 625, 467)):
        readings.append(read_key(reader, frame, box, 0.76))
    crop = frame.crop((544, 448, 623, 466)).getchannel("G")
    zoom = ImageOps.autocontrast(crop.resize((316, 72), Image.Resampling.BICUBIC)).convert("RGB")
    readings.append(read_key(reader, zoom, (0, 0, 316, 72), 0.76))

    def parse(text):
        """Interpret a readable Auto Upgrades label, leaving uncertain fragments unresolved."""
        match = re.fullmatch(r"auto(?:upgrade|upg)s?(.*)", text)
        if not match:
            return None
        value = match[1]
        if re.fullmatch("pa[cr]tiv[ean]", value):
            # The final s in "Upgs" can read as p. Accept this only
            # alongside a second consistent reading of the whole label.
            value = value[1:]
        # In the compact font a final e often reads as a or n. Require
        # agreement across separate crops and reject ambiguous state changes.
        if value in ("on", "enabled") or re.fullmatch("a[cr]tiv[ean]", value):
            return True
        elif value in ("off", "paused", "disabled", "pause") or re.fullmatch("ina[cr]tiv[ean]", value):
            return False
        return None

    states = [value for text in readings if (value := parse(text)) is not None]
    if len(states) < 2:
        # On a scaled client, the very small label can blur during shrinking.
        # Read enlarged full-color crops before giving up. Opposing readings
        # always cancel the action, even if one side has a majority.
        for rect in ((544, 449, 623, 465), (544, 450, 623, 464)):
            zoom = frame.crop(rect).resize((316, 72), Image.Resampling.LANCZOS)
            value = parse(read_key(reader, zoom, (0, 0, 316, 72), 0.76))
            if value is not None:
                states.append(value)
    return states[0] if len(states) >= 2 and len(set(states)) == 1 else None


def portrait(frame, x, y, radius):
    """Turn a face crop into a brightness-adjusted vector for comparing portraits."""
    tile = frame.crop((x - radius, y - radius, x + radius, y + radius)).resize(
        (16, 16), Image.Resampling.BOX
    )
    values = np.asarray(tile.convert("RGB"), dtype=float)[4:12, 1:15].ravel()
    # Center and scale the array so a brighter copy of the same face still looks similar.
    # The dot product of two such vectors measures how closely their color patterns align.
    values -= values.mean()
    return values / max(np.linalg.norm(values), 1)


@dataclass(frozen=True)
class Row:
    """One visible overview tile with a button center, identity and optional cost."""

    x: int
    y: int
    slot: int
    price: int | None  # Zero is an explicitly read Max.

    @property
    def button(self):
        """Aim on the padding beside the text so hovering leaves the label readable."""
        return normalized((self.x + 21, self.y + 6))


def rows(frame):
    """Find whole cards, including after scrolling. Red Xs are landmarks only."""
    if not arrow(frame, True) and not drawer_header(frame):
        return []
    return _card_rows(frame)


def _card_rows(frame):
    """Find pairs of red remove icons and cyan targeting buttons at fixed column offsets."""
    a = np.asarray(frame.convert("RGB"))
    result = []
    for x in (544, 674):
        strip = a[92:436, x - 11 : x + 12]
        red = (strip[:, :, 0] > 162) & (strip[:, :, 1] < 120) & (strip[:, :, 2] < 120)
        ys = np.flatnonzero(red.sum(axis=1) > 7) + 92
        for group in np.split(ys, np.flatnonzero(np.diff(ys) > 3) + 1):
            # At the bottom stop only the lower half of the top X remains.
            # Its portrait, targeting control and upgrade label are intact.
            clipped = 8 <= len(group) <= 12 and group[0] <= 95
            if not clipped and not 13 <= len(group) <= 24:
                continue
            y = int(group[-1]) - 8 if clipped else round(float(np.mean(group)) + 0.01)
            if y + 60 > 438:
                continue
            if (a[max(94, y - 7) : y + 8, x - 8 : x + 9].min(axis=2) > 166).sum() < (8 if clipped else 15):
                continue
            # The cyan targeting control below the green or gray Upg button.
            block = a[y + 34 : y + 53, x + 74 : x + 106]
            if ((block[:, :, 0] < 144) & (block[:, :, 1] > 164) & (block[:, :, 2] > 155)).sum() < 100:
                continue
            result.append((x + 80, y + 20))
    return sorted(result, key=lambda p: (p[1], p[0]))


def same_page(before, after):
    """Compare scroll geometry independently of combat effects behind the drawer."""
    a, b = rows(before), rows(after)
    if not a or len(a) != len(b):
        return False
    return all(x == u and abs(y - v) <= 3 for (x, y), (u, v) in zip(sorted(a), sorted(b)))


def green_button(frame, x, y):
    """Check how much of the action button has the enabled green fill."""
    region = np.asarray(frame.crop((x - 24, y - 9, x + 24, y + 9)).convert("RGB"))
    r, g, b = np.moveaxis(region, 2, 0)
    return ((g > 158) & (r < 129) & (b < 143)).mean() > 0.25


def progress_width(frame, row):
    """Filled upgrade segments remain visible even on a clipped bottom row."""
    x, y = row.x, row.y
    band = frame.crop((x - 82, y + 40, x + 29, min(437, y + 49)))
    r, g, b = np.moveaxis(np.asarray(band.convert("RGB")), 2, 0)
    return int(((r < 50) & (g > 218) & (b < 60)).sum(axis=1).max(initial=0))


def upgrade_cost(frame, reader, x, y):
    """Return zero for explicit Max, a measured cost when known, or None on ambiguity."""
    green = green_button(frame, x, y)
    if green and (price := outlined_price(frame, x, y)):
        return price
    values = []
    for dx, dy in ((27, 10), (26, 8), (25, 9)):
        text = reader.line(frame, (x - dx, y - dy, x + dx, y + dy), 0.73)
        if not green and key(text) in ("max", "maxed"):
            values.append(0)
        elif green:
            hit = re.fullmatch(r"upg(?:rade)?\s*:?\s*[¥￥$]?([0-9,]+)\s*[¥￥$vyx%]?", text, re.IGNORECASE)
            if hit and (price := amount(hit[1])):
                values.append(price)
        if values and values.count(values[-1]) >= 2:
            return values[-1]
    return None


class DrawerUnavailable(ValueError):
    """A guarded F click did not produce an open unit list."""


class Overview:
    """Control the scrollable team list separately from the left-hand tower panel."""

    def __init__(self, run):
        """Start a match with no cached portraits or completed upgrade passes."""
        self.run = run
        self.refs = {}
        self.status = ""
        self.farm_upgrades = Counter()
        self.last_result_check = None
        self.team_upgrades = Counter()
        self.last_press = 0.0
        self.economy_done = False
        self.direction = -1

    def remember(self, frame):
        """Save a small image of each hotbar face before opening the overview."""
        if frame.size == SIZE:
            self.refs = {i: portrait(frame, *hotbar_center(i), 28) for i in self.run.units}

    def identify(self, frame, x, y):
        """Match an overview tile to a known slot by name or portrait similarity."""
        # Compare with all six possible hotbar positions. Never equate
        # Overview row order with hotbar order or assume the first two tiles.
        px, py = x - 56, y + 11

        def exact(text):
            """Accept a text label only when it points to one known unit."""
            label = key(text)
            matches = [i for i, u in self.run.units.items() if len(label) >= 3 and label == key(u.name)]
            return matches[0] if len(matches) == 1 else None

        reader = self.run.reader
        match = exact(reader.line(frame, (px - 21, py + 13, px + 23, py + 23), 0.82))
        if match is not None or not self.refs:
            return match
        # The colored border scales differently from the portrait itself.
        # Test both sizes, keeping the same absolute and runner-up margins.
        variants = [
            portrait(frame, px + dx, py + dy, radius)
            for radius in (21, 23)
            for dx in (-2, 0, 2)
            for dy in (-2, 0, 2)
        ]
        scores = sorted(
            ((max(float(a @ b) for b in variants), slot) for slot, a in self.refs.items()), reverse=True
        )
        if scores[0][0] >= 0.68 and (len(scores) == 1 or scores[0][0] - scores[1][0] >= 0.10):
            return scores[0][1]
        income = currency_slots(self.run.units)
        # After all farms reach Max the name is only used for team attribution.
        # Small labels are often garbled. Require a distinct portrait winner.
        if (
            self.economy_done
            and len(scores) > 1
            and scores[0][0] >= 0.50
            and scores[0][0] - scores[1][0] >= 0.20
            and scores[0][1] not in income
        ):
            return scores[0][1]
        if scores[0][0] >= 0.60 and scores[0][1] in income:
            for inset in (8, 12):
                text = reader.line(frame, (px - inset, py + 12, px + 24, py + 24), 0.76)
                if exact(text) == scores[0][1]:
                    return scores[0][1]
        # Small white names can merge with the outer frame. Read the full
        # strip at a larger scale and require an exact, unique roster name.
        strip = frame.crop((px - 22, py + 11, px + 22, py + 26)).resize((176, 60), Image.Resampling.LANCZOS)
        strong_portrait = scores[0][0] >= 0.60 and (len(scores) == 1 or scores[0][0] - scores[1][0] >= 0.20)
        # A less certain label also needs a unique agreeing portrait.
        match = exact(reader.line(strip, (0, 0, 176, 60), 0.72 if strong_portrait else 0.82))
        if not strong_portrait or match == scores[0][1]:
            return match
        return None

    def targets(self, frame, needed):
        """Collect the visible tiles that belong to the requested slots."""
        result = []
        for x, y in rows(frame):
            slot = self.identify(frame, x, y)
            if slot in needed:
                # The live path uses button state only. Legacy numerical
                # sessions still expose the measured price on Row.
                if self.run.visual_mode and green_button(frame, x, y):
                    result.append(Row(x, y, slot, None))
                else:
                    result.append(Row(x, y, slot, upgrade_cost(frame, self.run.reader, x, y)))
        return result

    def note(self, message):
        """Keep drawer status and the general session message synchronized."""
        self.status = message
        self.run.note(message)

    def tab(self, frame, opened, *, inset=8):
        """Hover and click the correctly oriented tab to change drawer visibility."""
        r = self.run
        if not opened and (r.phase != "overview" or not r.deployed()):
            raise ValueError("Unit Overview requires a confirmed cap for each occupied slot.")
        if not opened and not arrow(frame, False):
            raise ValueError("Could not verify the yellow Unit Overview tab.")
        # close() already checked the title and card layout. The fresh
        # hover check below is the last word before pressing either tab.
        point = normalized((493 if opened else 775, 300))
        # The in-game cursor covers the lower half of the F when centered.
        # Hover just inside its right edge to preserve the triangle landmark.
        point = (point[0] + inset / 800, point[1])

        def still(fresh):
            """Check the icon again while allowing the cursor to cover some of its pixels."""
            if opened:
                # A delayed close must never reopen the drawer. The
                # cursor may cover F but cannot cover the title or rows.
                return overview_visible(fresh, r.reader)
            if arrow(fresh, False):
                return True
            # The hover tint and cursor can mask the F. The unoccluded
            # left half must retain the already verified triangle outline.
            x = 775
            box = (x - 12, 286, x + 4, 314)
            a, b = (np.asarray(f.crop(box).convert("L")) for f in (frame, fresh))
            return bool((a < 55).sum() >= 45 and ((a < 55) == (b < 55)).mean() > 0.84)

        sent = r.desktop.confirmed_click(point, still, settle=0.09)
        if getattr(r, "final_audit", False) is True:
            r.desktop.aim((0.57, 0.30))
            r.desktop.nudge()
        if sent:
            r.wait(0.38)

    def read(self):
        """The open drawer covers slots 5 and 6. Read its own controls, not the hotbar."""
        r = self.run

        def scan(f):
            """Recognize drawer landmarks quickly and defer unusual frames to the full reader."""
            if arrow(f, False) and not arrow(f, True):
                return [FIELD]
            if overview_visible(f, r.reader):
                # The drawer can remain visible when results appear behind it.
                now = time.monotonic()
                center = np.asarray(f.crop((190, 170, 490, 410)).convert("RGB"))[::6, ::6]
                obscured = (center.max(axis=2) < 64).mean() > 0.48
                if self.last_result_check is None or obscured or now - self.last_result_check >= 20:
                    self.last_result_check = now
                    return None
                return [Word("Unit Overview", 0.823, 0.116)]
            return None

        previous = self.last_result_check
        words = r.read(scan=scan)
        if self.last_result_check != previous:
            # Full OCR can itself take longer than the polling interval.
            self.last_result_check = time.monotonic()
        result = next(
            (
                w.text
                for w in words
                if 0.15 < w.x < 0.85
                and key(w.text) in ("victory", "defeat", "matchresults", "replay", "playagain")
            ),
            None,
        )
        if result:
            raise MatchOver(result)
        if any(
            0.15 < w.x < 0.85
            and re.search(r"\b(?:purchase|buy robux|leave game|settings|choose a card)\b", w.text, re.I)
            for w in words
        ):
            raise ValueError("A menu is covering Unit Overview.")
        return r.frame

    def drawer(self, opened):
        """Open or close the drawer and wait until the expected layout appears."""
        if not opened:
            return self.close()
        r = self.run
        for attempt in range(8):
            f = self.read()
            if overview_visible(f, r.reader):
                return f
            if attempt in (0, 4) and arrow(f, False):
                self.tab(f, False)
            else:
                r.wait(0.10)
        raise DrawerUnavailable("Unit Overview did not finish opening.")

    def close(self, frame=None):
        """Recover an open drawer, including one left over after the final audit.

        Callers can be inside Run.read, so use direct captures here. Results
        and votes can interrupt recovery. Never resume world clicks simply
        because the title became unreadable during an animation.
        """
        r = self.run
        attempts = clear = 0
        for poll in range(24):
            if frame is None:
                frame = r.desktop.capture()
            r.frame = frame
            r.check_match_end(frame)
            if r.level == "Summer Hunt":
                from aa_cli.modes.summer import vote

                if vote(r, frame):
                    frame = None
                    clear = 0
                    continue
            if overview_visible(frame, r.reader):
                clear = 0
                if poll % 3 == 0:
                    if not attempts:
                        r.note("Closing Unit Overview")
                    self.tab(frame, True, inset=8 if attempts % 2 == 0 else 0)
                    attempts += 1
            elif not drawer_header(frame) and not arrow(frame, True):
                if arrow(frame, False):
                    return frame
                # Two clear field views can confirm the returned tab
                # even if a reward briefly spoils its exact outline.
                clear = clear + 1 if field_tab(frame) and field_visible(frame) else 0
                if clear >= 2:
                    return frame
            else:
                clear = 0
            frame = None
            r.wait(0.13)
        raise DrawerUnavailable("Unit Overview is still moving. Rechecking the field.")

    def set_auto(self, enabled):
        """Verify the current switch state, request a change once and check the result."""
        r = self.run
        if r.phase != "overview" or not r.deployed():
            raise ValueError("Auto Upg requires a confirmed cap for every slot.")
        sent = False
        remaining = 5
        while remaining:
            remaining -= 1
            frame = self.read()
            current = auto_state(frame, r.reader)
            if current is enabled:
                self.note(
                    "Team auto-upgrade active" if enabled else "Team upgrades paused for currency units"
                )
                return
            if current is not None and not sent:
                sent = r.desktop.confirmed_click(
                    AUTO, lambda f, state=current: auto_state(f, r.reader) is state, settle=0.08
                )
                if hasattr(type(r.desktop), "nudge"):
                    # Return the animated label to its resting size before OCR.
                    r.desktop.aim(LIST)
                    r.desktop.nudge()
                if sent:
                    # "All Auto Upgrades paused!" briefly covers the A in
                    # "Auto Upgs Paused". Wait for the actual switch.
                    r.wait(2.2)
                    remaining = 5
                    continue
            r.wait(0.35 if sent else 0.18)
        raise ValueError(
            "Could not confirm the Auto Upg state in Unit Overview. Stopped without another toggle."
        )

    def cash(self, frame):
        """Read the balance from the small rectangle used while the drawer is open."""
        text = self.run.reader.line(frame, (359, 484, 452, 512), 0.82)
        return amount(re.sub(r"(?<=\d)[Yy]$", "", text))

    def buy(self, row):
        """One green button at a time. A missed click gets one guarded retry."""
        r = self.run
        if (
            r.phase != "overview"
            or not r.deployed()
            or not row.price
            or row.slot not in currency_slots(r.units)
        ):
            return False
        before = None

        def same_card(f):
            """Verify that a scroll or animation has not replaced the selected tile."""
            return (
                overview_visible(f, r.reader)
                and (row.x, row.y) in rows(f)
                and self.identify(f, row.x, row.y) == row.slot
            )

        def valid(f):
            """Check the tile and spending conditions on the last frame before purchase."""
            nonlocal before
            if not same_card(f) or auto_state(f, r.reader) is not False:
                return False
            if upgrade_cost(f, r.reader, row.x, row.y) != row.price:
                return False
            cash = self.cash(f)
            if cash is None or cash < row.price or (before is not None and cash != before):
                return False
            before = cash
            return True

        for attempt in range(2):
            if not r.desktop.confirmed_click(row.button, valid, settle=0.075 if not attempt else 0.16):
                # A stale first hover spent nothing. Once a click has been
                # sent, an ambiguous receipt cannot authorize a new purchase.
                if attempt:
                    break
                return False
            unchanged = True
            for delay in (0.09, 0.12, 0.16, 0.23, 0.36, 0.48):
                r.wait(delay)
                f = self.read()
                if not same_card(f):
                    unchanged = False
                    continue
                price = upgrade_cost(f, r.reader, row.x, row.y)
                balance = self.cash(f)
                paid = before is not None and balance is not None and before - balance == row.price
                if price is not None and (price != row.price or paid):
                    self.farm_upgrades[row.slot] += 1
                    return True
                if price != row.price or balance is None or balance != before:
                    unchanged = False
            if not unchanged or attempt:
                break
            self.note(f"Slot {row.slot} stayed unchanged. Rechecking the same green button once")
        raise ValueError(f"Slot {row.slot} upgrade was not confirmed. Stopped before another purchase.")

    def burst(self, row, source, *, team=False):
        """Repeat only on a verified green Upg control. No price or balance OCR."""
        r = self.run
        income = row.slot in currency_slots(r.units)
        if (
            r.phase != "overview"
            or not r.deployed()
            or row.slot not in r.capped
            or income == team
            or (team and not self.economy_done)
            or auto_state(source, r.reader) is not team
        ):
            return False
        x, y = row.x, row.y
        if (x, y) not in rows(source) or not green_button(source, x, y):
            return False
        if self.identify(source, x, y) != row.slot:
            return False
        switch = (545, 450, 622, 465)
        title = (558, 55, 764, 84)
        # Save the panel controls as well as the portrait. If the panel closes or the list
        # scrolls, the same screen point can belong to a different unit.
        baseline = [source.crop(box).convert("RGB") for box in (switch, title)]
        face = portrait(source, x - 56, y + 11, 22)

        def matches(f):
            """Compare the current face to the target or verify the same slot again."""
            if team and float(face @ portrait(f, x - 56, y + 11, 22)) >= 0.84:
                return True
            return self.identify(f, x, y) == row.slot

        def valid(f):
            """Require the same visible row, unit and enabled button for every purchase."""
            if not any(cx == x and abs(cy - y) <= 3 for cx, cy in rows(f)):
                return False
            for box, ref in zip((switch, title), baseline):
                delta = ImageChops.difference(ref, f.crop(box).convert("RGB"))
                if max(ImageStat.Stat(delta).mean) > 9:
                    return False
            return bool(green_button(f, x, y) and matches(f))

        point = normalized((x + 12, y + 3))
        start = width = progress_width(source, row)
        misses = sent = 0
        for _ in range(10):
            delay = self.last_press + UPGRADE_INTERVAL - time.monotonic()
            if delay > 0:
                r.wait(delay)
            if not r.desktop.confirmed_click(point, valid, settle=0.035):
                break
            sent += 1
            self.last_press = time.monotonic()
            r.wait(0.07)
            fresh = r.desktop.capture()
            if not valid(fresh):
                break
            level = progress_width(fresh, row)
            # The colored part of the bar grows with each upgrade. Ignore small changes at
            # the edge and stop after two presses with no clear progress.
            misses = 0 if level >= width + 6 else misses + 1
            width = max(width, level)
            if misses >= 2:
                break
        r.desktop.aim(LIST)
        r.desktop.nudge()
        r.wait(0.14)
        after = self.read()
        if not sent:
            return False
        for attempt in range(3):
            if (
                overview_visible(after, r.reader)
                and any(cx == x and abs(cy - y) <= 3 for cx, cy in rows(after))
                and matches(after)
            ):
                break
            r.wait(0.10)
            after = self.read()
        else:
            return False
        end = progress_width(after, row)
        maxed = not green_button(after, x, y) and upgrade_cost(after, r.reader, x, y) == 0
        advanced = maxed or end >= start + 6
        if advanced:
            counts = self.team_upgrades if team else self.farm_upgrades
            counts[row.slot] += 1
        result = "Max" if maxed else ("advanced" if advanced else "waiting for income")
        self.note(f"Slot {row.slot} | {sent} upgrade clicks | {result}")
        if r.recording is not None:
            r.recording.remember(
                f"upgrade-{row.slot}", after, slot=row.slot, clicks=sent, progress=[start, end], maxed=maxed
            )
        return advanced

    def team_pass(self):
        """Sweep the visible team after farms, leaving Auto Upgs active."""
        r = self.run
        if not self.economy_done or not r.deployed() or r.phase != "overview":
            return
        team = set(r.units) - currency_slots(r.units)
        deadline = active_time(r, time.monotonic()) + 25
        for _ in range(6):
            frame = self.read()
            if not overview_visible(frame, r.reader):
                return
            for x, y in rows(frame):
                if active_time(r, time.monotonic()) >= deadline:
                    return
                if not green_button(frame, x, y):
                    continue
                slot = self.identify(frame, x, y)
                if slot not in team:
                    continue
                if not self.burst(Row(x, y, slot, None), frame, team=True):
                    return
                frame = r.frame
            if not r.desktop.confirmed_menu_tick(
                LIST, self.direction, lambda f: overview_visible(f, r.reader)
            ):
                return
            r.wait(0.24)
            if same_page(frame, self.read()):
                self.direction *= -1
                return

    def farms(self, needed):
        """Work through the expected income copies, stopping on incomplete evidence."""
        r = self.run
        maxed = Counter()
        scrolls = stalls = 0
        direction = -1
        missing = 0
        paused = False
        last = active_time(r, time.monotonic())
        while any(maxed[s] < n for s, n in needed.items()):
            f = self.read()
            if not overview_visible(f, r.reader):
                missing += 1
                if missing >= 4:
                    raise ValueError("Unit Overview disappeared during currency upgrades.")
                r.wait(0.12)
                continue
            missing = 0
            page = self.targets(f, needed)
            if r.recording is not None:
                r.recording.remember(
                    "currency-upgrades", f, cards=[(row.slot, row.x, row.y, row.price) for row in page]
                )
            # Use the largest count seen together, never double-count the
            # same card on overlapping pages or after an income wait.
            seen = Counter(row.slot for row in page if row.price == 0)
            maxed |= seen
            if all(maxed[s] >= n for s, n in needed.items()):
                return
            # Find an actionable income row before pausing the team.
            pending = next(
                (
                    row
                    for row in page
                    if maxed[row.slot] < needed[row.slot]
                    and (green_button(f, row.x, row.y) if r.visual_mode else row.price)
                ),
                None,
            )
            if active_time(r, time.monotonic()) - last > 480:
                raise ValueError("No currency upgrade confirmed for eight minutes.")
            if pending:
                if not paused:
                    self.set_auto(False)
                    paused = True
                    continue
                if r.visual_mode:
                    if self.burst(pending, f):
                        last = active_time(r, time.monotonic())
                    else:
                        r.wait(0.65)
                    continue
                cash = self.cash(f)
                if cash is None or cash < pending.price:
                    r.wait(0.42)
                elif self.buy(pending):
                    last = active_time(r, time.monotonic())
                else:
                    r.wait(0.18)
                continue
            if any(row.price is None and maxed[row.slot] < needed[row.slot] for row in page):
                self.note("Waiting for an affordable green currency upgrade or a readable Max")
                r.wait(0.48)
                continue
            if stalls >= 2 and direction == -1:
                # A drawer can reopen partway down the list. Check back up
                # once, retaining the count of distinct Max tiles per page.
                self.note("Rechecking earlier currency rows")
                direction = 1
                stalls = 0
            if scrolls >= 26 or stalls >= 2:
                raise ValueError(
                    f"Could not verify every currency unit at Max in Unit Overview. Expected {dict(needed)}, confirmed {dict(maxed)}."
                )
            r.desktop.confirmed_menu_tick(LIST, direction, lambda image: overview_visible(image, r.reader))
            r.wait(0.2)
            stalls = stalls + 1 if same_page(f, self.read()) else 0
            scrolls += 1

    def upgrade(self):
        """Run the overview-based workflow only after every placement is complete."""
        r = self.run
        if r.phase != "overview" or not r.deployed():
            raise ValueError("Cannot upgrade before every occupied hotbar slot reaches its limit.")
        needed = {
            s: r.reported_limits.get(s, max(1, r.placed[s]))
            for s in sorted(currency_slots(r.units))
            if s in r.capped
        }
        self.note("All slots capped. Opening Unit Overview")
        self.drawer(True)
        if needed and r.plan.economy_first:
            self.farms(needed)
            r.mark_setup("Currency Max")
        self.economy_done = True
        self.set_auto(True)
        if r.visual_mode:
            self.team_pass()
        self.drawer(False)
