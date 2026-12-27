"""Read the small top-center Start and wave-skip prompts independently of the HUD."""

import re

import numpy as np
from PIL import ImageChops, ImageStat

from aa_cli.config.fixed import VOTE_YES, normalized
from aa_cli.vision.reading import Word, is_reference_frame

START = {"votestart", "votetostart", "startwave", "votetostartwave"}
SKIP = {
    "voteskip",
    "voteskipwave",
    "votetoskip",
    "votetoskipwave",
    "skipwave",
    "skipthiswave",
    "skiptonextwave",
    "votetoskipthiswave",
}


def purpose(text):
    """Classify the wording as a start vote, a skip vote or an unrelated question."""
    # Only allow explicit actions. "Vote to Lose", card votes and unrelated
    # confirmations may have the exact same green and red buttons.
    key = re.sub(r"[\s:?!：]+", "", text.casefold())
    return "start" if key in START else "skip" if key in SKIP else None


def button_padding(frame, sides, y):
    """Check green on both sides of the left label and red around the right one.

    Callers must identify the specific prompt first. Other actions can
    share these colors. The pointer can cover the words between samples.
    """
    for x in sides:
        r, g, b = frame.getpixel((x, y))[:3]
        if x < 400:
            if not (g > 156 and r < 115 and b < 130):
                return False
        elif not (r > 151 and g < 110 and b < 118):
            return False
    return True


def pair(frame):
    """Locate the two solid buttons, excluding the small text cutouts."""
    if not is_reference_frame(frame):
        return None

    # The settled prompt has colored padding on both sides of both
    # labels. Check the edges too, so a sliding prompt uses the fallback.
    def settled(y):
        """Check both sides of the green and red buttons at a given height."""
        return button_padding(frame, (317, 383, 416, 478), y)

    if settled(98) and settled(110) and not settled(90) and not settled(118):
        return VOTE_YES
    region = np.asarray(frame.crop((290, 68, 510, 160)).convert("RGB"))
    red, green, blue = np.moveaxis(region, 2, 0)
    yes = (green > 156) & (red < 115) & (blue < 130)
    no = (red > 151) & (green < 110) & (blue < 118)
    rows = np.flatnonzero((yes[:, :110].sum(1) >= 44) & (no[:, 110:].sum(1) >= 44))
    if not 11 <= len(rows) <= 31 or np.ptp(rows) > 31:
        return None
    left = np.flatnonzero(yes[rows, :110].mean(axis=0) > 0.45)
    right = np.flatnonzero(no[rows, 110:].mean(axis=0) > 0.45)
    if not left.size or not right.size or not 59 < np.ptp(left) < 105 or not 59 < np.ptp(right) < 105:
        return None
    x, y = 290 + round((int(left[0]) + int(left[-1])) / 2), 68 + round(float(np.median(rows)))
    return x, y


def ballot(frame, reader):
    """Read the question above the button pair and return the action and Yes location."""
    center = pair(frame)
    if not center:
        return None
    x, y = center
    # The first crop is tight on the short countdown title. Longer Skip
    # variants can occupy the whole title bar.
    title = reader.line(frame, (348, y - 63, 454, y - 39), 0.84)
    action = purpose(title)
    if not action:
        action = purpose(reader.line(frame, (302, y - 65, 498, y - 39), 0.84))
    if not action or reader.line(frame, (x - 35, y - 9, x + 36, y + 10), 0.78).casefold() != "yes":
        return None
    return action, Word("Yes", *normalized((x, y)))


def unchanged_ballot(before, after):
    """Reject clicks if the question or position changed during hover."""
    center = pair(before)
    current = pair(after)
    if not center or not current or max(abs(a - b) for a, b in zip(current, center)) > 3:
        return False
    y = center[1]
    title = (300, y - 65, 500, y - 39)
    delta = ImageChops.difference(before.crop(title), after.crop(title)).convert("L")
    return ImageStat.Stat(delta).mean[0] < 9
