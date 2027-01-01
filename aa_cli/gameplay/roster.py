"""Translate card titles into initial hints about the equipped units.

A unit is a type of character. Each slot can create one or more towers
of that type. Tiny text can be misread, so discovering a name here does
not confirm a placement or authorize a special ability.
"""

import re

import numpy as np

from aa_cli.config.fixed import hotbar_center
from aa_cli.config.unit_rules import find_rule
from aa_cli.vision.reading import is_reference_frame, supports_lines
from aa_cli.vision.text import key, letters

from .squad import Unit, identify, is_income_unit, is_sylph, known_terrain

# Names provide initial hints only. Actual price and placement feedback
# always come from the current match.
PRINTED_UNITS = {
    "elfy": "Elfy",
    "elfy(sylph)": "Elfy (Sylph)",
    "windsong": "Windsong",
    # Compact hotbar lettering on the Shibuya portal. Panel titles are
    # still verified independently before switching Auto.
    "windrong": "Windsong",
    "windseng": "Windsong",
    "windieng": "Windsong",
    "windiong": "Windsong",
    "windreng": "Windsong",
    "commander": "Commander",
    "erwin": "Erwin",
    "commander(erwin)": "Commander",
    "erwin(commander)": "Erwin",
    "elyssia": "Elyssia",
    "zombie": "Zombie",
    "idol(star)": "Idol (Star)",
    "shadowsorcerer(ritual)": "Shadow Sorcerer (Ritual)",
    "bulby": "Bulby",
    "ceo": "C.E.O.",
    "watergoddess": "Water Goddess",
    "watergoddess(holy)": "Water Goddess (Holy)",
    "explosionmage": "Explosion Mage",
    "explosionmage(archdemon)": "Explosion Mage (Archdemon)",
}


def ritual_card(frame, reader, slot):
    """Require both lines of the small Ritual card, even when unaffordable."""
    x, _ = hotbar_center(slot)
    title = reader.line(frame, (x - 15, 558, x + 30, 566), 0.45)
    if not letters(title).startswith(("shad", "shod", "shot", "shat")):
        return False
    form = reader.line(frame, (x, 564, x + 29, 573), 0.45)
    return letters(form).startswith("ritua")


def printed_unit(name):
    """Interpret a likely card name, preserving uncertainty when its spelling is implausible."""
    if is_sylph(name):
        return Unit("Elfy (Sylph)", "hybrid")
    if re.sub(r"\s+", "", name.casefold()) == "cerret(ultra)":
        return Unit("Carrot (Ultra)", "hill")
    if not re.fullmatch(r"[A-Za-z][A-Za-z .’'()0-9-]{1,42}", name):
        return Unit()
    known = PRINTED_UNITS.get(re.sub(r"[.\s]+", "", name.casefold()))
    if known:
        terrain = known_terrain(known)
        if terrain == "unknown":
            terrain = "hybrid" if known == "Windsong" else "ground"
        return Unit(known, terrain)
    return identify([], name)


def hovered_unit(frame, reader, slot, current, rules=()):
    """Read the dark tooltip directly above this slot, before trying any ground.

    The tiny hotbar mixes the price with a name only a few pixels high.
    Hovering reveals a much larger title and a colored terrain badge.
    Coordinates below are in the 800 by 600 reference image, relative to
    the card center. Ignore a neighboring tooltip or the moving battlefield.
    """
    if not is_reference_frame(frame) or not supports_lines(reader):
        return None
    x, _ = hotbar_center(slot)
    detail = np.asarray(frame.crop((x - 50, 405, x + 50, 503)).convert("RGB"), dtype=np.int16)
    if np.mean(detail.max(axis=2) < 40) < 0.55:
        return None
    # HILL is green, GRND is blue. Count a solid bar on several rows,
    # allowing its vertical position to vary with stats and other badges.
    red, green, blue = np.moveaxis(detail[:47, 66:97], 2, 0)
    lime = (green > 135) & (green > red + 60) & (green > blue + 65)
    hill = np.count_nonzero(lime.sum(axis=1) >= 14) >= 7

    title = reader.line(frame, (x - 49, 401, x + 50, 416), 0.60)
    # The two-line forms matter for name-based limits and for selecting
    # the right Mage later. Never assign an evolution from a partial name.
    names = {
        "watergoddess": ("holy", "Water Goddess (Holy)"),
        "explosionmage": ("archdemon", "Explosion Mage (Archdemon)"),
    }
    if pair := names.get(key(title)):
        form = reader.line(frame, (x - 49, 414, x + 50, 427), 0.60)
        if key(form) == pair[0]:
            return printed_unit(pair[1])
        # A second crop might see only the first line. Do not let it
        # grant a base copy limit to an unreadable evolution.
        return Unit(current.name, "hill") if hill else None
    # Other units can have a single line at different heights. Only
    # accept a whole saved title, never a substring of another unit.
    if rules:
        for top in (408, 394):
            label = reader.line(frame, (x - 49, top, x + 50, top + 15), 0.78)
            if rule := find_rule(rules, label):
                return Unit(rule.name, "hill" if hill else known_terrain(rule.name))
    return Unit(current.name, "hill") if hill else None


def name_left(slot):
    """The name strip starts 25 reference pixels left of the hotbar click point."""
    return hotbar_center(slot)[0] - 25


# Verified tiny-card spellings from Summer, Legend and Dungeon captures.
# Only use these when an independent wide panel repeatedly supplied the
# full title. They never authorize an ability or a first panel purchase.
_CARD_READINGS = {
    "elyssiaabyssal": {"dlyssiaabysal", "elyssiaabysal"},
    "zombierisen": {
        "lombiorison",
        "zombigrison",
        "zombiorisep",
        "zombiarison",
        "zombiorison",
        "zombiorisan",
    },
}


def short_card_name(frame, reader, left, original, *, inner=None):
    """Check for a stray lowercase letter before a short, capitalized name.

    On Walled City, pixels beside Fishi turned the wide reading into
    "yFishi". Two smaller rectangles inside the same 800 × 600 card must
    both show the entire remaining name. Reuse the first reading when
    checking a card at match start. Never shorten a name by guesswork.
    """
    if not re.fullmatch(r"[a-z][A-Z][a-z]{3,9}", original):
        return None
    expected = original[1:]
    if inner is None:
        inner = reader.line(frame, (left + 6, 559, left + 55, 572), 0.80)
    if inner != expected or reader.line(frame, (left + 2, 560, left + 54, 571), 0.83) != expected:
        return None
    return expected if Unit(expected).covers_lane else None


def corroborated_title(run, slot, frame, title):
    """Check an ordinary unit's own card before correcting a repeated panel disagreement."""
    from difflib import SequenceMatcher

    unit = run.units[slot]
    candidate, original = key(title), key(unit.name)
    # Never turn a different support, farm, summon or evolution into a
    # correction. Keep a title already confirmed by successful input.
    if (
        unit.panel_name
        or not unit.covers_lane
        or not Unit(title).covers_lane
        or not is_reference_frame(frame)
        or not supports_lines(run.reader)
        or any(
            part in word
            for word in (candidate, original)
            for part in ("ritual", "shadowsorcerer", "elfy", "abyssaleel", "abyssaljelly")
        )
    ):
        return False
    accepted = {candidate, *_CARD_READINGS.get(candidate, ())}
    if any(
        other != slot and (key(u.name) in accepted or key(u.display_name) in accepted)
        for other, u in run.units.items()
    ):
        return False
    left = name_left(slot)
    # A one-letter error is too large to fuzzy-match a short title. The
    # panel and both inner card readings must agree before a later retry.
    if min(len(candidate), len(original)) < 8:
        return short_card_name(frame, run.reader, left, unit.name) == title.strip()
    if original not in accepted and SequenceMatcher(None, original, candidate).ratio() < 0.80:
        return False
    # A panel can be opened by a neighbor. Require a new reading from
    # inside the requested slot. For an unfamiliar typo only the full,
    # exact panel name on that card counts as independent evidence.
    for inset, top in ((0, 559), (2, 560), (1, 558)):
        label = run.reader.line(frame, (left + inset, top, left + 55, 571), 0.80)
        if key(label) in accepted:
            return True
    return False


def card_unit(frame, reader, left, name):
    """Read both lines only when a crop showed one half of Elfy's name.

    Adjacent cards may belong to other units. Keep both reads inside
    this slot and require the complete title before starting a rotation.
    """
    if letters(name) in {"elfy", "sylph"}:
        first = reader.line(frame, (left, 558, left + 55, 566), 0.65)
        second = reader.line(frame, (left, 564, left + 55, 573), 0.65)
        if is_sylph(first + second):
            return printed_unit("Elfy (Sylph)")
    return printed_unit(name)


def opening_unit(frame, reader, slot, portrait):
    """Use a known portrait first, then try the name strip and narrower text crops."""
    if portrait and portrait != "unknown":
        return card_unit(frame, reader, name_left(slot), portrait)
    left = name_left(slot)
    name = reader.line(frame, (left, 559, left + 55, 571), 0.83)
    if not name:
        name = reader.line(frame, (left + 2, 560, left + 54, 571), 0.83)
    guess = card_unit(frame, reader, left, name)
    if guess.support or guess.name in PRINTED_UNITS.values():
        return guess
    if ritual_card(frame, reader, slot):
        name = "Shadow Sorcerer (Ritual)"
    # Icons can cover the left edge of a short name. A narrower crop can
    # recover a known title, but a partial unknown name cannot replace it.
    for inset, top in ((6, 559), (20, 558), (14, 559), (11, 558), (17, 558)):
        tight = reader.line(frame, (left + inset, top, left + 55, 572), 0.80)
        if re.sub(r"[.\s]", "", tight.lower()) in PRINTED_UNITS or is_sylph(tight):
            return card_unit(frame, reader, left, tight)
        if inset == 6 and (clean := short_card_name(frame, reader, left, name, inner=tight)):
            return printed_unit(clean)
    return printed_unit(name)


def priority_unit(frame, reader, slot, *, allow_ritual):
    """Return a high-priority identity after the opening animation, or None if uncertain."""
    if allow_ritual and ritual_card(frame, reader, slot):
        return printed_unit("Shadow Sorcerer (Ritual)")
    left = name_left(slot)
    for inset, y, bottom in (
        (0, 559, 571),
        (20, 558, 572),
        (14, 559, 572),
        (1, 558, 572),
        (0, 557, 572),
        (0, 560, 572),
    ):
        name = reader.line(frame, (left + inset, y, left + 55, bottom), 0.78)
        unit = card_unit(frame, reader, left, name)
        if unit.rotation or is_income_unit(unit.name):
            return unit
    return None
