"""Locate Ryn's grayscale UI markers inside the current Roblox client."""

from functools import lru_cache
from pathlib import Path

import numpy as np
from PIL import Image

try:
    import cv2  # Installed with the Windows OCR engine.
except ImportError:
    cv2 = None

from aa_cli.vision.reading import Word

# Converted from Lib/Image.ahk in itsRynsRoblox/anime-adventures-multi-use.
# The original license accompanies the masks in ryn_assets.
MARKERS = {
    "UpgradeText": (89, (0.19, 0.29, 0.43, 0.71), "Upgrade"),
    "UpgradeText2": (135, (0.19, 0.29, 0.43, 0.71), "Upgrade"),
    "MaxText": (86, (0.25, 0.55, 0.39, 0.72), "Max"),
    "MaxText2": (91, (0.29, 0.30, 0.40, 0.46), "Max"),
    "AutoOff": (80, (0.42, 0.345, 0.51, 0.49), "Auto Off"),
    "ElyssiaSummons": (127, (0.01, 0.29, 0.19, 0.46), "Elyssia summon"),
    "Spawn": (113, (0.26, 0.27, 0.745, 0.78), "Spawn"),
    "AreaText": (109, (0.77, 0.67, 1.0, 0.97), "Areas"),
    "ModeCancel": (134, (0.26, 0.74, 0.74, 1.0), "Cancel"),
    "StartStoryButton": (121, (0.31, 0.66, 0.69, 0.94), "Start"),
    "VoteStart": (96, (0.355, 0.08, 0.65, 0.265), "Vote Start"),
    "VoteStartLaptop": (98, (0.355, 0.08, 0.65, 0.265), "Vote Start"),
}

# Port of StoryMovement and OppositeStoryMovement in Lib/GameMango.ahk.
# The current lobby has an extra Regular Stages step before these holds.
STORY_WALKS = ((("W", 0.3), ("WD", 4.5)), (("S", 0.3), ("SD", 4.5)))


# GameMango.ahk, GetMapData. These first-page rows never need a
# wheel tick on the default Story menu. The current/alternate menu can
# move a row, so a clearly visible different location takes precedence.
STORY_FIRST_PAGE = {
    "Planet Greenie": (630, 250),
    "Walled City": (630, 300),
    "Snowy Town": (630, 350),
    "Sand Village": (630, 400),
}
ACT_FIRST_PAGE = {
    "Infinite": (285, 235),
    "Act 1": (285, 270),
    "Act 2": (285, 305),
    "Act 3": (285, 340),
    "Act 4": (285, 385),
}
STORY_CONFIRM = (400, 435)
STORY_PLAY_HERE = (330, 325)


def first_page_point(target, world, rows, marker):
    """Return a corroborated Ryn row, never a guess on a scrolled list."""
    if target.mode != "Story":
        return None
    table = STORY_FIRST_PAGE if world else ACT_FIRST_PAGE
    wanted = target.name if world else target.act
    xy = table.get(wanted)
    if not xy:
        return None
    aligned = 0
    for name, row in rows.items():
        if name != wanted and abs(row.y * 600 - xy[1]) < 17:
            return None
        if name in table:
            if abs(row.y * 600 - table[name][1]) > 14:
                return None
            aligned += 1
    if wanted in rows:
        return xy if marker else None
    # A missed top-row label is common. Neighbouring rows at known
    # positions or an empty first page with Cancel anchor the fallback.
    if aligned and (marker or wanted in ("Planet Greenie", "Infinite")):
        return xy
    if marker and not rows and world:
        return xy
    return None


@lru_cache(maxsize=32)
def mask_at_size(name, scale):
    """Load and resize a small grayscale reference image for the expected UI scale."""
    with Image.open(Path(__file__).with_name("ryn_assets") / (name + ".png")) as image:
        size = tuple(max(1, round(n * scale)) for n in image.size)
        return np.asarray(image.convert("L").resize(size, Image.Resampling.NEAREST)) < 128


def locate(frame, name):
    """Search only the expected part of the frame for a sufficiently similar control."""
    if not isinstance(frame, Image.Image):
        return None
    threshold, region, title = MARKERS[name]
    # Roblox UI can follow viewport scale or keep a fixed pixel size.
    scale = min(frame.width / 800, frame.height / 600)
    crop_box = tuple(round(k * n) for k, n in zip(region, frame.size * 2))
    crop = frame.crop(crop_box).convert("L")
    # Bound both the search cost and the working resolution on large displays.
    divisor = max(1.0, scale)
    crop = crop.resize(tuple(max(1, round(n / divisor)) for n in crop.size), Image.Resampling.BILINEAR)
    pixels = np.asarray(crop) <= threshold
    sums = np.pad(pixels.astype(np.int32).cumsum(0).cumsum(1), ((1, 0), (1, 0)))
    centers = []
    for factor in sorted({round(s / divisor, 2) for s in (1, scale, 0.85 * scale, 1.15 * scale)}):
        mask = mask_at_size(name, factor)
        h, w = mask.shape
        if h > pixels.shape[0] or w > pixels.shape[1] or h < 5:
            continue
        if cv2 is not None:
            hits = cv2.matchTemplate(pixels.astype(np.uint8), mask.astype(np.uint8), cv2.TM_CCORR).round()
        else:
            shape = (pixels.shape[0] + h - 1, pixels.shape[1] + w - 1)
            corr = np.fft.rfft2(pixels, s=shape, axes=(0, 1)) * np.fft.rfft2(
                mask[::-1, ::-1], s=shape, axes=(0, 1)
            )
            hits = np.fft.irfft2(corr, s=shape, axes=(0, 1))[
                h - 1 : pixels.shape[0], w - 1 : pixels.shape[1]
            ].round()
        dark = sums[h:, w:] - sums[:-h, w:] - sums[h:, :-w] + sums[:-h, :-w]
        ink = mask.sum()
        # Require agreement on both the glyphs and their background.
        errors = np.maximum((ink - hits) / max(1, ink), (dark - hits) / max(1, mask.size - ink))
        ys, xs = np.where(errors < 0.13)
        if len(xs):
            if xs.max() - xs.min() > w / 2 or ys.max() - ys.min() > h / 2:
                return None
            index = errors[ys, xs].argmin()
            centers.append(
                (errors[ys[index], xs[index]], (xs[index] + w / 2) * divisor, (ys[index] + h / 2) * divisor)
            )
    if not centers:
        return None
    _, x, y = min(centers)
    if any(abs(x - a) > 14 * divisor or abs(y - b) > 10 * divisor for _, a, b in centers):
        return None
    return Word(title, (crop_box[0] + x) / frame.width, (crop_box[1] + y) / frame.height)


# Menu wheel offsets from Ryn's GetMapData. A hint never confirms a selection.
SCROLLS = {
    "Story": {
        "Navy Bay": 1,
        "Fiend City": 1,
        "Spirit World": 1,
        "Ant Kingdom": 2,
        "Magic Town": 2,
        "Haunted Academy": 3,
        "Magic Hills": 3,
        "Space Center": 4,
        "Alien Spaceship": 4,
        "Fabled Kingdom": 4,
        "Puppet Island": 5,
        "Virtual Dungeon": 5,
        "Snowy Kingdom": 6,
        "Dungeon Throne": 6,
        "Mountain Temple": 6,
        "Rain Village": 7,
        "Shibuya District": 7,
    },
    "Legend": {
        "Virtual Dungeon": 1,
        "Dungeon Throne": 1,
        "Rain Village": 1,
    },
    "Raid": {
        "Cursed Festival": 1,
    },
}


def menu_scroll_hint(target, kind):
    """Return the estimated wheel steps for the requested list and target."""
    if kind == "act":
        return int(target.mode == "Story" and target.act in ("Act 5", "Act 6"))
    return SCROLLS.get(target.mode, {}).get(target.name, 0)
