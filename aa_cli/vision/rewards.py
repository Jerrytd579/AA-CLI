"""Read signed gains on a confirmed result panel or its row of continuation buttons."""

import re
from collections import defaultdict
from math import dist

import numpy as np

from .reading import read_letters
from .results import mansion_controls, replay_strip, result_sheet

# Reference pixels between the Victory/Defeat heading and Next button.
# Exclude the outer HUD, chat, XP progress, hotbar and replay buttons.
PAYOUT = (148, 218, 506, 377)
AMOUNT = r"\+\s*([1-9][0-9]{0,5}|[1-9][0-9]{0,2},[0-9]{3})"
LABEL = r"(gems?|gold)"


def signed_amount(text):
    """Accept a whole positive gain with its printed plus sign and optional thousands comma."""
    match = re.fullmatch(AMOUNT, text.strip())
    return int(match[1].replace(",", "")) if match else None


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


def labeled_lines(frame, reader):
    """Group labeled lines by currency, retaining duplicates to reject ambiguous payouts."""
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
    return seen


def gem_amount(frame, reader):
    """Read the signed gain beside the gem, only after independently verifying results.

    In the 800 × 600 reference view the icon sits immediately below Wave.
    Its top rim is white, the left face cyan and the right face magenta.
    The lower edge can be covered by Replay. A Summer pearl has pink ink
    in the same area, but lacks the cyan face.
    """
    red, green, blue = np.asarray(frame.crop((198, 83, 222, 98)).convert("RGB")).transpose(2, 0, 1)
    white = (red > 200) & (green > 190) & (blue > 190)
    cyan = (red < 150) & (green > 194) & (blue > 203)
    pink = (red > 170) & (green < 145) & (blue > 179)
    if white[:8].sum() < 24 or cyan[:, :11].sum() < 16 or pink[:, 11:].sum() < 15:
        return None
    # Retry a clipped value in a wider box. A tighter final crop avoids
    # confetti on the left. Never crop away a readable word or a minus sign.
    for left in (135, 106, 149):
        text = reader.line(frame, (left, 80, 197, 99), 0.78)
        if amount := signed_amount(text):
            return amount
        if re.search(r"[a-zA-Z]{2}|^[-−]\s*\d", text.strip()):
            return None
    return None


def sheet_gains(frame, reader, *, mansion=False):
    """Keep one gain per currency and identify which results the reader actually saw."""
    title = result_sheet(frame, reader)
    if title:
        seen = labeled_lines(frame, reader)
    else:
        # The icon is visible during combat too. Never let it turn a wave,
        # an ordinary wallet balance or a lobby into a completed match.
        if mansion:
            title = mansion_controls(frame, reader)
        elif replay_strip(frame, reader) and read_letters(reader, frame, (142, 104, 307, 137), 0.65) in (
            "returntolobby",
            "backtolobby",
        ):
            title = "replay"
        if not title:
            return None, {}
        seen = {}
    if amount := gem_amount(frame, reader):
        wave = reader.line(frame, (149, 52, 258, 81), 0.68)
        if found := re.fullmatch(r"wave\s*[:#-]?\s*([1-9][0-9]{0,4})", wave.strip(), re.I):
            # A total shown twice is still one gain. Keep a matching printed
            # line or reject disagreement. The icon has a fixed position,
            # so use the wave as its identity across consecutive frames.
            if "gems" not in seen:
                seen["gems"] = [(amount, ("wave", int(found[1])))]
            elif any(value != amount for value, _ in seen["gems"]):
                del seen["gems"]
    return title, {key: values[0] for key, values in seen.items() if len(values) == 1}


def same_location(first, second):
    """Compare fixed icon readings by wave and printed labels by their crop positions."""
    if first[0] == "wave" or second[0] == "wave":
        return first == second
    return dist(first, second) < 0.045


def agreed_gains(first, second):
    """Require the same sheet, currency, amount and line position on two captures."""
    title, before = first
    other, after = second
    if not title or title != other:
        return {}
    return {
        key: amount
        for key, (amount, point) in before.items()
        if key in after and after[key][0] == amount and same_location(point, after[key][1])
    }
