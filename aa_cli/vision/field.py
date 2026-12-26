"""Turn screenshots into observations without pressing any controls.

The heads-up display (HUD) is the information drawn over the game world.
Reader turns pixels into positioned words. hud() combines those words with
optional hotbar readings. The caller can then wait for a clearer frame,
handle a result, or use a Hud to decide what to do next. A price or position
seen here is evidence from one frame, never proof that a click succeeded.
"""

import re
from collections import deque
from dataclasses import dataclass
from itertools import pairwise
from math import dist

from PIL import Image, ImageFilter
from .text import key as text_key


def blackout(frame):
    """Recognize a fade even when a loading icon or the top bar stays visible."""
    small = frame.resize((48, 36), Image.Resampling.BOX).convert("L")
    pixels = small.crop((1, 3, 47, 35)).histogram()
    return sum(pixels[:22]) >= 0.90 * sum(pixels)


def loading_text(words):
    """Check the middle of the picture for a loading message, away from player chat."""
    return any(
        0.18 < word.x < 0.82
        and re.match(
            r"^(?:teleporting|loading|joining (?:a )?server|waiting for (?:the )?server)\b",
            word.text.strip(),
            re.IGNORECASE,
        )
        for word in words
    )


@dataclass(frozen=True)
class Word:
    """A text reading with its center and optional bounding rectangle in fractions of the
    image.
    """
    text: str
    x: float
    y: float
    bounds: tuple | None = None


class Reader:
    """Convert images to text using optical character recognition (OCR). Use line() for a
    known location and reader(frame) to locate unknown text.
    """
    def __init__(self):
        """Load the recognition model once per reader and limit its worker threads."""
        from rapidocr_onnxruntime import RapidOCR

        self.ocr = RapidOCR(intra_op_num_threads=2, inter_op_num_threads=1)

    def line(self, frame, rect, threshold=0.82):
        """Recognize an already localized text line without running a detector."""
        import numpy as np

        # Pillow gives red, green, blue. The OCR model expects blue, green, red, so reverse
        # just the channel axis and give the model contiguous memory.
        image = np.asarray(frame.crop(rect).convert("RGB"))[:, :, ::-1].copy()
        items, _ = self.ocr(image, use_det=False, use_cls=False)
        if not items or len(items) != 1 or float(items[0][1]) < threshold:
            return ""
        return items[0][0].strip()

    def __call__(self, frame):
        """Detect text regions, discard weak readings and convert corners to Word objects."""
        import numpy as np

        # Average the four pixel corners for the text center and divide by the image
        # dimensions so 0.5 always means halfway across.
        result, _ = self.ocr(np.asarray(frame)[:, :, ::-1].copy(), use_cls=False)
        return [
            Word(
                text,
                sum(p[0] for p in box) / (4 * frame.width),
                sum(p[1] for p in box) / (4 * frame.height),
                (
                    min(p[0] for p in box) / frame.width,
                    min(p[1] for p in box) / frame.height,
                    max(p[0] for p in box) / frame.width,
                    max(p[1] for p in box) / frame.height,
                ),
            )
            for box, text, score in result or ()
            if float(score) >= 0.72
        ]


def amount(text):
    """Parse a complete currency label. None means unreadable, since zero is a real balance."""
    match = re.fullmatch(r"[¥￥$]?\s*(\d{1,3}(?:,\d{3})+|\d{1,7})\s*[¥￥$]?", text.strip())
    return int(match[1].replace(",", "")) if match else None


@dataclass(frozen=True)
class Card:
    """A unit button with a relative center, optional price and optional slot number."""
    x: float
    y: float
    cost: int | None
    slot: int | None = None


@dataclass
class Hud:
    """What one frame shows about the balance, hotbar, selected unit and placement attempt."""
    cash: int | None
    cards: list
    feedback: str
    panel: bool
    placement_hint: bool = False


class MatchOver(Exception):
    """Signal results immediately, even inside a placement or upgrade."""
    pass


class HudPending(ValueError):
    """A wave or its hotbar has not finished rendering."""


# The in-game red banner can present a count between "more than" and
# "of this unit". Keep the number for the overview without inventing sites.
NUMBERED_CAP = re.compile(
    r"(?:cannot|cant|unableto)place(?:down)?(?:any)?morethan"
    r"([1-9][0-9]?)(?:copies)?of(?:this|these|the)(?:unit|tower|character)"
)


def placement_feedback(text):
    """Read short-lived English placement messages, including joined OCR words."""
    key = text_key(text)
    if re.search(
        r"notenough(?:money|yen|cash|funds|currency)|^notenough$|insufficient(?:funds|money|yen|cash)|(?:dont|donot)haveenough(?:money|yen|cash)",
        key,
    ):
        return "funds"
    if re.search(
        r"invalid(?:placement|location|terrain|position)|(?:cannot|cant)place(?:here|there|on|at)|tooclose(?:to|from)|(?:must|canonly)(?:beplaced|place)on|(?:only|must)(?:be)?placed?(?:on)?(?:the)?(?:hill|ground)|alreadyoccupied|notavalid(?:placement|position)",
        key,
    ):
        return "terrain"
    if NUMBERED_CAP.search(key) or re.search(
        r"max(?:imum)?(?:numberof|amountof)?(?:thisunit|placements|unitsofthistype|unitsplaced|placementlimit|unitplacements)"
        r"|(?:placement|unit)limit(?:reached|forthisunit)"
        r"|max(?:imum)?placement(?:s)?(?:reached|forthisunit)"
        r"|reached(?:the|your)?limitfor(?:this|these)(?:unit|tower|character)"
        r"|(?:reached|attained)(?:the|your)?(?:maximum|max)?(?:placement|unit)limit"
        r"|(?:can(?:not|t)|unableto)place(?:down)?(?:any)?more(?:of)?(?:this|these)(?:unit|tower)"
        r"|(?:can)?onlyplace(?:down)?[0-9]+(?:copies)?(?:of)?(?:this|these|the)(?:unit|tower|character)"
        r"|(?:can)?onlyplace(?:down)?[0-9]+(?:units|towers)(?:ofthistype)?"
        r"|(?:thisunit|thistower)(?:canonlybeplaced|hasaplacementlimitof)[0-9]+"
        r"|(?:alreadyplaced|alreadyhave)(?:the)?max(?:imum)?(?:amount|number)?(?:of)?(?:thisunit|theseunits|unitsofthistype)"
        r"|(?:maxedout|reachedthemax)(?:the)?placements",
        key,
    ):
        return "cap"
    return ""


def reported_limit(words):
    """Only use explicit placement counts from the current rejection."""
    for word in words:
        if not (0.19 < word.x < 0.81 and 0.06 < word.y < 0.80) or placement_feedback(word.text) != "cap":
            continue
        key = text_key(word.text)
        match = NUMBERED_CAP.search(key) or re.search(
            r"(?:onlyplace(?:down)?|canonlybeplaced|placementlimitof)([1-9][0-9]?)(?![0-9])", key
        )
        if match:
            return int(match[1])
    return None


def hud(words, compact=None, *, visual_cards=None):
    """Combine readings from the same frame, rejecting menus before interpreting prices."""
    # Ignore chat and the player list when looking for match feedback.
    center = " ".join(w.text.casefold() for w in words if 0.19 < w.x < 0.81 and 0.06 < w.y < 0.80)
    top = " ".join(w.text.casefold() for w in words if 0.2 < w.x < 0.8 and w.y < 0.34)
    if re.search(r"\b(victory|defeat|play again|match results)\b", center):
        raise MatchOver(
            "Victory" if "victory" in center else "Defeat" if "defeat" in center else "Match results"
        )
    if re.search(
        r"\b(purchase|buy robux|inventory|teleport|leave game|settings|select a card|choose a card|vote start|select world|summon shop)\b",
        center,
    ):
        raise ValueError("A menu is covering the match.")
    # Portraits can identify slots before prices have rendered. Keep the balance unknown on
    # that path.
    if visual_cards is not None:
        if not visual_cards:
            raise HudPending("Waiting for the hotbar portraits.")
        balance, cards = None, visual_cards
    else:
        if not re.search(r"\bwave\s*[:#-]?\s*\d+", top):
            raise HudPending("Wave number unreadable. Start a wave and close menus.")
        prices = compact() if compact is not None else None
        balance, cards = prices if prices is not None else _ocr_prices(words)
    feedback = placement_feedback(center)
    # Auto Upg status and overview tiles on the right are not unit details.
    panel = any(
        0.025 < w.x < 0.57
        and 0.12 < w.y < 0.85
        and re.search(r"\bupgrade", w.text, re.IGNORECASE)
        and not re.search(r"auto\s*upg", w.text, re.IGNORECASE)
        for w in words
    )
    hint = any(
        re.search(r"\b(rotate|cancel placement)\b", w.text, re.IGNORECASE) for w in words if w.y > 0.45
    )
    return Hud(balance, cards, feedback, panel, hint)


def _ocr_prices(words):
    """Group numbers by row and require one plausible pairing of prices with a nearby balance."""
    numbers = [(w, amount(w.text)) for w in words if 0.13 < w.x < 0.87 and w.y > 0.67]
    numbers = [(w, n) for w, n in numbers if n is not None]
    rows = []
    for w, n in sorted(numbers, key=lambda pair: pair[0].y):
        if not rows or w.y - rows[-1][0][0].y > 0.022:
            rows.append([])
        rows[-1].append((w, n))
    possibilities = []
    for row in rows:
        if any(n < 10 for _, n in row) or len(row) > 6:
            continue
        cards = sorted((Card(w.x, w.y, n) for w, n in row), key=lambda c: c.x)
        if any(not 0.027 < b.x - a.x < 0.28 for a, b in pairwise(cards)):
            continue
        # Balance is a separate centered line adjacent to the card-price row.
        cash = [
            (w, n)
            for r in rows
            if r is not row and len(r) == 1
            for w, n in r
            if abs(w.x - 0.5) < 0.095 and 0.023 < abs(w.y - cards[0].y) < 0.22
        ]
        if len(cash) == 1 and (len(cards) > 1 or abs(cards[0].x - 0.5) > abs(cash[0][0].x - 0.5) + 0.025):
            possibilities.append((cash[0][1], cards))
    if len(possibilities) != 1:
        raise HudPending(
            "Could not distinguish the balance and hotbar prices. Keep the full English HUD visible."
        )
    return possibilities[0]


def ranked_sites(frame, anchor):
    """Flood-fill the lane color, then favor adjacent spots covering more lane cells."""
    # Shrink the frame to a coarse grid. A median filter replaces isolated specks with a
    # typical nearby value, reducing gaps caused by effects.
    cols = 104
    rows = max(24, round(cols * frame.height / frame.width))
    small = (
        frame.convert("RGB").resize((cols, rows), Image.Resampling.BOX).filter(ImageFilter.MedianFilter(3))
    )
    sx, sy = int(anchor[0] * cols), int(anchor[1] * rows)
    if not (0.20 < anchor[0] < 0.80 and 0.22 < anchor[1] < 0.70):
        raise ValueError("Point at the enemy path in the central playfield and keep the camera still.")
    pixels = small.load()
    color = pixels[sx, sy]
    # Flood fill grows from a road point through connected cells of similar color. Compare
    # to the original cell to avoid drifting into the grass.
    todo, lane = deque([(sx, sy)]), {(sx, sy)}
    while todo:
        x, y = todo.popleft()
        for a, b in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
            if not (cols * 0.13 < a < cols * 0.87 and rows * 0.17 < b < rows * 0.76) or (a, b) in lane:
                continue
            if max(abs(c - d) for c, d in zip(pixels[a, b], color)) <= 36:
                lane.add((a, b))
                todo.append((a, b))
    # A tiny patch could be a decoration. A huge one could be the surrounding ground.
    # Neither gives a trustworthy road edge.
    if not 10 <= len(lane) <= cols * rows * 0.27:
        raise ValueError(
            "The path edge was unclear. Aim at an unobstructed section of the lane with contrasting terrain."
        )
    # Prefer sites just off the lane with many road cells nearby. This favors bends where a
    # tower could reach enemies for longer. Distances below are squared grid distances.
    scores = []
    for y in range(max(int(rows * 0.22), sy - 15), min(int(rows * 0.72), sy + 16), 2):
        for x in range(max(int(cols * 0.19), sx - 15), min(int(cols * 0.81), sx + 16), 2):
            if (x, y) in lane:
                continue
            nearby = [(a - x) ** 2 + (b - y) ** 2 for a, b in lane if abs(a - x) <= 9 and abs(b - y) <= 9]
            if nearby and 4 <= min(nearby) <= 36:
                coverage = sum(max(0, 81 - d) for d in nearby)
                scores.append((coverage / (1 + 0.015 * dist((sx, sy), (x, y))), x, y))
    sites = []
    # Spread candidates apart to avoid retrying the same footprint. Return the center of
    # each cell in relative coordinates.
    for _, x, y in sorted(scores, reverse=True):
        if all(dist((x, y), p) >= 4 for p in sites):
            sites.append((x, y))
    if not sites:
        raise ValueError("No points beside the lane found. Zoom out slightly and try another bend.")
    return [((x + 0.5) / cols, (y + 0.5) / rows) for x, y in sites]


def menu_target(words, level):
    """Return a single world row only when the world selection menu is visible."""
    if not any(w.text.strip().casefold() == "select world" for w in words):
        raise ValueError("Open the Select World menu and scroll the desired world into view.")
    name = re.sub(r"(?: (?:Act [1-6]|Infinite|\(Legend\)|\(Raid\)))+$", "", level).casefold()
    locations = [w for w in words if w.text.strip().casefold() == name]
    if len(locations) != 1:
        raise ValueError("Could not identify one visible row for this world. Scroll it into view.")
    return locations[0].x, locations[0].y
