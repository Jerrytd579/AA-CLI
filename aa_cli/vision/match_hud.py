"""Read the compact six-card HUD at the fitted Roblox client size."""

import re
from functools import lru_cache

import numpy as np
from PIL import Image

from aa_cli.config.fixed import hotbar_center
from aa_cli.vision.reading import is_reference_frame, supports_lines

from .field import Card, HudPending, amount

# Five scanlines, 0 (outline) to 4 (bright ink). At this size some glyphs
# rasterize a pixel wider depending on their subpixel position in the label.
# Match single characters, not a table of unit names or complete prices.
_STROKES = {
    "0": (
        "03440/14344/24034/14344/03440",
        "0443/4434/4314/4434/0443",
        "04440/24342/44344/24342/04440",
        "1444/4444/4324/4434/0443",
    ),
    "1": ("044/444/144/144/134",),
    "2": ("2443/4444/2244/2443/4444",),
    "3": ("4442/1244/1443/1244/4442",),
    "4": ("1414/4414/4444/0124/0014",),
    "5": ("4444/4442/3444/4344/3440",),
    "6": ("1443/4411/4443/4244/2443",),
    "7": ("4444/1244/0342/1430/2430",),
    "8": ("3444/4444/4444/4444/1442",),
    "9": ("3442/4424/3444/1144/3442",),
}


def _matrix(mask):
    """Turn a compact row-by-row description of a character into a pixel array."""
    return np.array([list(row) for row in mask.split("/")], dtype=np.float32)


GLYPHS = [(digit, _matrix(g)) for digit, masks in _STROKES.items() for g in masks]
YEN = _matrix("44044/14441/14441/01410/14441")


# Seven-bit columns (top pixel in bit 0) of the compact outlined font.
# Adjacent characters can touch. Keep separate observed subpixel shapes
# and reject unrecognized digits instead of inferring a cost from a unit.
_UPGRADE_INK = {
    "0": ((62, 127, 99, 127, 62), (62, 127, 99, 127, 28), (62, 99, 99, 62)),
    "1": ((6, 127, 127),),
    "2": ((102, 119, 123, 127, 110),),
    "4": ((24, 31, 27, 24, 127), (30, 31, 24, 127)),
    "5": ((40, 111, 111, 127, 59), (40, 111, 111, 123, 57), (40, 111, 111, 123, 16)),
    "7": ((3, 99, 123, 31, 7),),
    "9": ((78, 111, 127, 63, 30), (78, 111, 111, 63, 30), (70, 111, 127, 63)),
}
_UPGRADE_SUFFIX = ((7, 62, 124, 124, 63, 3), (3, 63, 124, 124, 63, 3), (7, 62, 124, 62, 7))


def outlined_price(frame, x, y):
    """Isolate the ink inside the black outline on green Unit Overview buttons."""
    from PIL import ImageDraw

    def read(threshold):
        """Check the shapes of the bright price digits against a brightness cutoff."""
        tile = frame.crop((x - 26, y - 9, x + 26, y + 10)).getchannel("G")
        mask = tile.point(lambda v: 255 if v > threshold else 0)
        if mask.getpixel((24, 0)) != 255:
            return None
        # Erase the bright button background by following connected pixels from the top
        # edge. The black outline keeps the bright ink inside each letter separate.
        ImageDraw.floodfill(mask, (24, 0), 0)
        a = np.asarray(mask) > 0
        ys = np.flatnonzero(a[:, 23:].any(axis=1))
        if not len(ys) or not 4 <= ys[0] <= 8 or ys[-1] - ys[0] != 6:
            return None
        # Encode each seven-pixel vertical slice as one number. Each lit pixel contributes
        # a different power of two, preserving the shape of the whole column.
        cols = tuple(map(int, (2 ** np.arange(7)) @ a[ys[0] : ys[0] + 7]))
        # The U and colon must be present to the left of the digits.
        if 108 not in cols[19:24] or not any(cols[i : i + 4] == (31, 63, 96, 96) for i in range(1, 7)):
            return None
        end = max(i for i, val in enumerate(cols) if val) + 1
        suffix = next((s for s in _UPGRADE_SUFFIX if cols[end - len(s) : end] == s), None)
        if not suffix:
            return None
        end -= len(suffix)
        start = cols.index(108, 19, 24) + 1
        while start < end and cols[start] in (0, 16, 68, 108):
            start += 1
        digits = ""
        while start < end:
            if not cols[start]:
                start += 1
                continue
            matches = [
                (
                    # XOR leaves a bit set wherever two pixels differ. Count those bits
                    # across the shape to score this candidate digit.
                    sum((left ^ right).bit_count() for left, right in zip(cols[start:], glyph)),
                    digit,
                    len(glyph),
                )
                for digit, shapes in _UPGRADE_INK.items()
                for glyph in shapes
                if start + len(glyph) <= end
            ]
            if not matches:
                return None
            errors, digit, width = min(matches)
            # A tie between digits could make an unaffordable upgrade look cheap. Report an
            # unknown price when another digit also fits.
            if errors > 1 or any(e <= 1 and d != digit for e, d, _ in matches):
                return None
            digits += digit
            start += width
        return int(digits) if 3 <= len(digits) <= 6 and digits[0] != "0" else None

    price = read(190)
    return price if price and read(185) == price else None


def _decode(pixels):
    """Align the whole run. A poor fit or conflicting second reading is unsafe."""

    # Many different first digits can lead to the same remaining columns. Cache each suffix
    # so the search solves it once.
    @lru_cache(None)
    def paths(start):
        """Try digit widths from this column and keep the cheapest complete readings."""
        if start == pixels.shape[1]:
            return [(0.0, "")]
        matches = []
        for digit, mask in GLYPHS:
            stop = start + mask.shape[1]
            if stop > pixels.shape[1] or (not start and digit == "0"):
                continue
            loss = float(np.square(pixels[:, start:stop] - mask).mean())
            if loss > 0.94:
                continue
            for score, suffix in paths(stop):
                matches.append((loss + score, digit + suffix))
        return sorted(matches)[:4]

    candidates = {}
    for loss, text in paths(0):
        if 2 <= len(text) <= 6:
            candidates.setdefault(text, loss / len(text))
    ranked = sorted((score, text) for text, score in candidates.items())
    if not ranked or ranked[0][0] > 0.55 or (len(ranked) > 1 and ranked[1][0] - ranked[0][0] < 0.055):
        return None
    return int(ranked[0][1])


def _local_amount(text):
    """Strip a trailing currency symbol read as Y before parsing the amount."""
    # The yen sign sometimes looks like a Latin Y to OCR. Only accept that
    # spelling in the verified currency strip, never on the general UI.
    return amount(re.sub(r"(?<=\d)\s*[Yy]$", "", text.strip()))


class BalanceProbe:
    """Share one optional yen reading across towers waiting for an income increase."""

    def __init__(self):
        """Retain only a small strip above the cards, in 800 by 600 reference pixels."""
        self.pixels = self.value = None
        self.next_read = 0

    def read(self, frame, reader, now, *, baseline=False):
        """Read changed digits at most twice per second while watching the field.

        A freshly disabled panel needs its own baseline. A blurred or too
        recent change returns None so it can never authorize an upgrade.
        """
        if not is_reference_frame(frame) or not supports_lines(reader):
            return None
        box = (364, 486, 441, 510)
        pixels = frame.crop(box).tobytes()
        if pixels == self.pixels:
            return self.value
        if not baseline and now < self.next_read:
            return None
        self.pixels = pixels
        self.value = _local_amount(reader.line(frame, box, 0.80))
        self.next_read = now + 0.5
        return self.value


def _cash(words, frame, reader):
    """Prefer an unambiguous balance near the expected center of the hotbar."""

    def values(items):
        """Collect plausible balances from the expected area of this group of words."""
        results = set()
        for word in items:
            value = _local_amount(word.text)
            if value is not None:
                results.add(value)
        return results

    found = values(w for w in words if 0.40 < w.x < 0.60 and 0.807 <= w.y <= 0.85)
    if not found:
        large = frame.crop((315, 480, 489, 513)).resize((696, 132), Image.Resampling.LANCZOS)
        found = values(w for w in reader(large) if 0.18 <= w.x <= 0.82)
    if len(found) != 1:
        raise HudPending("Waiting for a clear cash balance above the hotbar.")
    return found.pop()


def _ocr_price(frame, rect, reader):
    """Ask for repeated agreement on an enlarged crop when digit matching is unclear."""
    card = frame.crop(rect)
    values = []
    for scale in (6, 10, 8):
        crop = card.resize((card.width * scale, card.height * 8), Image.Resampling.BICUBIC)
        for word in reader(crop):
            value = _local_amount(word.text)
            if value is not None and 10 <= value < 1000000:
                values.append(value)
    return values[0] if len(values) >= 2 and len(set(values)) == 1 else None


# A yen sign can move a couple of pixels with the number of digits.
# Start each search 21 pixels to the right of the same hotbar center
# used by portrait reading and input. Keep the real slot even across gaps.
_PRICE_COLUMNS = tuple(hotbar_center(slot)[0] + 21 for slot in range(1, 7))


class CompactHUD:
    """Read the balance and numbered cards from the compact bottom bar."""

    def __init__(self):
        """Start with an empty price cache for this match."""
        self.previous = {}

    def read(self, frame, words, reader):
        """Return cash and cards, decline a different layout, or raise HudPending on ambiguous
        prices.
        """
        if not is_reference_frame(frame):
            return None
        strip = np.asarray(frame.crop((0, 512, 800, 576)).convert("RGB"), dtype=np.float32)
        light = strip[:, :, :2].mean(axis=2)
        # Match brightness to the local HUD ink without depending on scene
        # exposure. Preserve contrast between each price and its outline.
        white = np.percentile(light[38:47, 215:585], 99)
        if white < 170:
            return None
        # Unaffordable prices are individually dimmed. Measure ink near
        # each price instead of brightening the entire bar by one factor.
        for right in _PRICE_COLUMNS:
            local_white = np.percentile(light[39:46, right - 11 : right + 5], 95)
            gain = 250 / white
            if 140 <= local_white < 216:
                gain = min(1.77, 310 / local_white)
            light[:, right - 33 : right + 9] *= gain
        ink = np.clip((light - 85) / 40, 0, 4)
        slots = []
        for slot, right in enumerate(_PRICE_COLUMNS, 1):
            # Find the currency mark first. Ignore names, levels, XP and the
            # speed control, even if the whole-screen reader calls them numbers.
            best = min(
                (float(np.square(ink[y : y + 5, x : x + 5] - YEN).mean()), x, y)
                for x in range(right - 2, right + 3)
                for y in range(38, 43)
            )
            error, x, y = best
            text = strip[6:17, right - 45 : right - 20]
            name = strip[48:58, right - 40 : right + 4]
            occupied = (text.min(axis=2) > 193).sum() >= 10 and (name.min(axis=2) > 185).sum() >= 15
            if error > 0.85:
                slots.append((slot, None, occupied))
            else:
                slots.append((slot, (x, y), True))
        if not any(pos for _, pos, _ in slots):
            return None
        cash = _cash(words, frame, reader)
        cards = []
        for slot, pos, occupied in slots:
            if not occupied:
                continue
            cost = self.card_cost(frame, reader, light, ink, slot, pos)
            cards.append(Card.from_slot(slot, cost))
        return cash, cards

    def card_cost(self, frame, reader, light, ink, slot, pos):
        """Read the digits left of one currency mark, or ask for a clearer frame.

        The light array keeps brightness differences for finding the outer
        border. The ink array reduces each pixel to a small stroke intensity
        for comparing the digits with saved character shapes.
        """
        problem = f"Waiting for a clear price on hotbar slot {slot}."
        if not pos:
            raise HudPending(problem)
        x, y = pos
        row = light[y : y + 5, x - 30 : x - 1]
        border = light[[y - 1, y + 5], x - 30 : x - 1].mean(axis=0)
        # Cut at the dark outer stroke. Holes between digits can be
        # one pixel wide but the next stroke stays inside the outline.
        contrast = row.mean(axis=0) - border
        active = (contrast >= 34) & (row.max(axis=0) >= 121)
        idx = np.flatnonzero(active)
        if not idx.size or idx[-1] < 26:
            raise HudPending(problem)
        # Ignore a halo on the outside of the final digit.
        end = idx[-1] + 1
        if row[:, end - 1].max() < 180:
            end -= 1
        start = end - 1
        while start > 0 and active[start - 1]:
            start -= 1
        if start >= 2 and active[start - 2] and border[start - 1] < 105 and row[:, start - 1].max() >= 175:
            start -= 2
            while start > 0 and active[start - 1]:
                start -= 1
        if row[:, start].max() < 174:
            start += 1
        if end - start < 6:
            raise HudPending(problem)
        left, stop = x - 30 + start, x - 30 + end
        # A glyph is the image of a printed character. Reuse an earlier amount only
        # when both the dimensions and pixel values of its digits still match.
        glyphs = ink[y : y + 5, left:stop]
        prev = self.previous.get(slot)
        if prev and glyphs.shape == prev[0].shape and np.abs(glyphs - prev[0]).mean() < 0.12:
            cost = prev[1]
        else:
            cost = _decode(glyphs)
            if cost is None and start and row[1, start - 1] > 177:
                # The top-left serif of a narrow 1 can be the only
                # illuminated pixel in its leading column.
                wider = _decode(ink[y : y + 5, left - 1 : stop])
                if wider is not None and str(wider).startswith("1"):
                    cost = wider
            if cost is None:
                cost = _ocr_price(frame, (left - 1, y + 511, stop + 1, y + 518), reader)
            if cost is None:
                raise HudPending(problem)
            self.previous[slot] = glyphs.copy(), cost
        return cost
