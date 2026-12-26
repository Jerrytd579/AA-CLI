"""Translate card titles into initial hints about the equipped units.

A unit is a type of character. Each slot can create one or more towers
of that type. Tiny text can be misread, so discovering a name here does
not confirm a placement or authorize a special ability.
"""

import re

from aa_cli.config.fixed import hotbar_center
from aa_cli.vision.text import letters

from .squad import Unit, identify

# Names provide initial hints only. Actual price and placement feedback
# always come from the current match.
PRINTED_UNITS = {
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
    if re.sub(r"\s+", "", name.casefold()) == "cerret(ultra)":
        return Unit("Carrot (Ultra)", "hill")
    if not re.fullmatch(r"[A-Za-z][A-Za-z .’'()0-9-]{1,42}", name):
        return Unit()
    known = PRINTED_UNITS.get(re.sub(r"[.\s]+", "", name.casefold()))
    if known:
        return Unit(known, "hybrid" if known == "Windsong" else "ground")
    return identify([], name)
