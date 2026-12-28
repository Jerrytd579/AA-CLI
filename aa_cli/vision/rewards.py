"""Read signed currency gains only inside an independently recognized result sheet."""

import re
from collections import defaultdict
from math import dist

from .results import result_sheet

# Reference pixels between the Victory/Defeat heading and Next button.
# Exclude the outer HUD, chat, XP progress, hotbar and replay buttons.
PAYOUT = (148, 218, 506, 377)
AMOUNT = r"\+\s*([1-9][0-9]{0,5}|[1-9][0-9]{0,2},[0-9]{3})"
LABEL = r"(gems?|gold)"


def labeled_gain(text):
    """Require a whole positive amount and a currency label, in either order."""
    text = text.strip().casefold()
    if match := re.fullmatch(AMOUNT + r"\s*" + LABEL, text):
        amount, name = match.groups()
    elif match := re.fullmatch(LABEL + r"\s*:?\s*" + AMOUNT, text):
        name, amount = match.groups()
    else:
        return None
    return ("gems" if name in ("gem", "gems") else "gold", int(amount.replace(",", "")))


def sheet_gains(frame, reader):
    """Find unique labeled lines, retaining their centers as fractions of the payout crop."""
    title = result_sheet(frame, reader)
    if not title:
        return None, {}
    words = sorted(reader(frame.crop(PAYOUT)), key=lambda word: word.x)
    seen = defaultdict(list)
    consumed = set()
    for i, word in enumerate(words):
        if i in consumed:
            continue
        # Some OCR runs separate the plus sign, number and label. Join
        # only adjacent boxes on the same baseline, never different rows.
        line = word.text
        right = word.bounds[2] if word.bounds else None
        for j, other in enumerate(words[i + 1 :], i + 1):
            if j in consumed or not other.bounds or right is None or abs(other.y - word.y) > 0.045:
                continue
            if other.bounds[0] - right > 0.065:
                break
            line += " " + other.text
            consumed.add(j)
            right = other.bounds[2]
        if gain := labeled_gain(line):
            name, amount = gain
            seen[name].append((amount, (word.x, word.y)))
    return title, {key: values[0] for key, values in seen.items() if len(values) == 1}


def agreed_gains(first, second):
    """Require the same sheet, currency, amount and line position on two captures."""
    title, before = first
    other, after = second
    if not title or title != other:
        return {}
    return {
        key: amount
        for key, (amount, point) in before.items()
        if key in after and after[key][0] == amount and dist(point, after[key][1]) < 0.045
    }
