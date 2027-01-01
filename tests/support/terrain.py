"""Draw one road at two scales and rotate it to match a synthetic player arrow."""

from PIL import ImageDraw

from tests.support.screens import game

POS = (709, 522)
PATH = [(689, 563), (689, 530), (722, 530), (722, 503), (770, 503)]


def arrow(draw, center, turns):
    """Rotate the small player icon in quarter turns around its center."""
    x, y = center
    for j, row in enumerate(("...#...", "..###..", ".#####.", "###.###", "##...##")):
        for i, ch in enumerate(row):
            if ch == "#":
                a, b = i - 3, j - 2
                for _ in range(turns):
                    a, b = -b, a
                draw.point((x + a, y + b), fill="white")


def project(point, turns, scale=9):
    """Convert a minimap offset from the player to its location on the full playfield."""
    dx, dy = point[0] - POS[0], point[1] - POS[1]
    for _ in range(turns):
        dx, dy = dy, -dx
    return 400 + dx * scale, 300 + dy * scale


def field(turns=0, *, terrain=True, chevron=True, scale=9):
    """Draw a minimap, optionally hiding the player marker or the matching full-size road."""
    f = game()
    d = ImageDraw.Draw(f)
    if terrain:
        d.line([project(p, turns, scale) for p in PATH], fill="#bca58d", width=26)
    d.rectangle((646, 445, 793, 591), fill="#182e4b", outline="#43d3db", width=2)
    d.line(PATH, fill="#28ef15", width=3)
    d.ellipse((766, 497, 774, 505), fill="white")
    if chevron:
        arrow(d, POS, turns)
    return f


def covered_heart(*, shift=0, turns=0):
    """Draw two heart lobes above a player marker, away from the recording's map edge."""
    frame = field(chevron=False)
    frame.paste("#182e4b", (763, 495, 781, 513))
    draw = ImageDraw.Draw(frame)
    # Two bright lobes meet along a dim seam above the obscured tip.
    for j, row in enumerate((".##...##.", "####+####", "####+####", "###....##", "#.......#")):
        for i, ch in enumerate(row):
            if ch != ".":
                draw.point((766 + shift + i, 498 + j), "white" if ch == "#" else "#919191")
    arrow(draw, (770, 507), turns)
    return frame


def battle(*slots, turns=0):
    """Add a health bar and selected portrait labels in 800 × 600 reference pixels."""
    frame = field(turns)
    draw = ImageDraw.Draw(frame)
    draw.rectangle((220, 42, 550, 50), fill="lime")
    for slot in slots:
        offset = (slot - 1) * 64
        draw.rectangle((215 + offset, 518, 239 + offset, 525), fill="white")
        draw.rectangle((218 + offset, 562, 250 + offset, 569), fill="white")
    return frame
