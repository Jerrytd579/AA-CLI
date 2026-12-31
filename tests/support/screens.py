"""Small images with known landmarks for exercising the same readers as a live run.

Each function returns a fresh picture so a test can draw an extra button
without affecting a later test. Lines supplies predictable text only where
a test cares about the decision following recognition.
"""

from pathlib import Path
from unittest.mock import MagicMock

from PIL import Image, ImageDraw

from aa_cli.vision import ryn
from aa_cli.vision.reading import Word

WAVE = Word("Wave1", 0.24, 0.11)


def game():
    """Draw just the settings gear on a fresh playfield."""
    frame = Image.new("RGB", (800, 600), "#213045")
    d = ImageDraw.Draw(frame)
    d.rectangle((12, 558, 43, 589), fill="black", outline="white", width=2)
    d.ellipse((18, 564, 37, 583), fill="white")
    d.ellipse((24, 570, 31, 577), fill="black")
    return frame


def hotbar(frame, slots):
    """Draw the two bright text rows of occupied cards at the standard 800 × 600 positions."""
    for slot in slots:
        left = 206 + 64 * (slot - 1)
        frame.paste("white", (left + 10, 520, left + 30, 523))
        frame.paste("white", (left + 12, 564, left + 52, 567))
    return frame


def ability_panel(state, *, offset=0):
    """Put the Auto slider on a tower card. Stadium's extra Move row lifts it 30 pixels."""
    frame = Image.new("RGB", (800, 600))
    d = ImageDraw.Draw(frame)
    d.rectangle((264, 214, 293, 240), fill="red")
    d.rectangle((80, 379, 135, 400), fill="red")
    d.rectangle((16, 379, 75, 400), fill="cyan")
    if state:
        d.rectangle((290, 256 + offset, 348, 282 + offset), fill=(0, 74, 38))
        x = 303 if state == "off" else 336
        d.ellipse((x - 11, 258 + offset, x + 11, 280 + offset), fill=(53, 53, 53))
        x = 330 if state == "off" else 307
        d.rectangle((x - 5, 267 + offset, x + 5, 271 + offset), fill="white")
    return frame


def dungeon_tile(x=322, heart=None, *, checkpoint=False):
    """Draw an unlocked tile and optionally its leftmost filled heart in reference pixels."""
    frame = game()
    rim, face = ("#009900", "#0a4010") if checkpoint else ("#838ca2", "#1e1f2c")
    frame.paste(rim, (x - 31, 317, x + 31, 322))
    frame.paste(face, (x - 32, 329, x + 32, 391))
    if heart:
        frame.paste(heart, (x - 29, 395, x - 22, 402))
    return frame


def boss_tile(*, preview=False):
    """Draw the two-row Shop, Boss and Open card in 800 × 600 reference pixels."""
    frame = game()
    frame.paste("#290000", (360, 319, 440, 400))
    # Cover most of the top row, where the old reader expected blank red.
    frame.paste("gray", (370, 329, 395, 358))
    frame.paste("white", (405, 329, 430, 358))
    frame.paste("green", (370, 370, 395, 391))
    if preview:
        frame.paste("lime", (372, 307, 428, 316))
        frame.paste("lime", (471, 394, 608, 424))
    return frame


def panel(close=False):
    """Place an optional close button on a dark settings panel."""
    frame = game()
    d = ImageDraw.Draw(frame)
    d.rectangle((211, 120, 600, 471), fill="#222222")
    if close:
        d.rectangle((572, 136, 594, 158), fill="red")
        d.line((577, 141, 589, 153), fill="white", width=4)
        d.line((589, 141, 577, 153), fill="white", width=4)
    return frame


def search_settings_panel(*, arrows=False):
    """Draw the new Settings header over the original action rows or a list of switches.

    The near-black edges of the search bar occupy two of the seven sampled
    rows. The title and placeholder also interrupt the gray background.
    """
    frame = action_rows() if arrows else panel(close=True)
    draw = ImageDraw.Draw(frame)
    draw.rectangle((224, 135, 554, 178), fill="#0a0a0a")
    draw.rectangle((224, 137, 554, 167), fill="#121212")
    draw.text((234, 141), "Settings", fill="white", font_size=19, stroke_width=2, stroke_fill="black")
    draw.rounded_rectangle((381, 139, 544, 165), radius=7, fill="#303030", outline="#060606", width=2)
    draw.ellipse((394, 147, 403, 156), outline="#b0b0b0", width=2)
    draw.line((394, 156, 391, 159), fill="#b0b0b0", width=2)
    draw.text((410, 143), "Search (Ctrl+F)", fill="#b0b0b0", font_size=16)
    return frame


def prompt():
    """Draw the start vote so yes and no are separate visual targets."""
    im = game()
    draw = ImageDraw.Draw(im)
    draw.rectangle((298, 30, 501, 125), fill="#202020")
    draw.rectangle((310, 94, 395, 113), fill="lime")
    draw.rectangle((404, 94, 489, 113), fill="red")
    draw.text((355, 47), "Vote start:", fill="yellow")
    draw.text((340, 98), "Yes", fill="white")
    draw.text((436, 98), "No", fill="white")
    return im


def action_rows(offset=0):
    """Draw three teleport-style controls, optionally shifting them to simulate a scroll."""
    im = panel(close=True)
    draw = ImageDraw.Draw(im)
    for y in (320 + offset, 372 + offset, 424 + offset):
        draw.rounded_rectangle(
            (492, y - 15, 556, y + 15), radius=15, fill="#1c1c1c", outline="#727272", width=3
        )
        draw.line([(527, y + 7), (527, y - 2), (516, y - 2)], fill="#777777", width=5)
        draw.polygon([(516, y - 2), (523, y - 8), (523, y + 4)], fill="#777777")
    return im


class Lines:
    """Stand in for the reader that normally extracts words from an image."""

    def __init__(self):
        """Provide editable answers for the vote, wave and full-frame reads."""
        self.full = MagicMock(return_value=[Word("Wave1", 0.24, 0.11)])
        self.title = "Vote start:"
        self.yes = "Yes"
        self.wave = "Wave 1"

    def __call__(self, frame):
        """Return the scripted words when the controller asks to read the whole screen."""
        return self.full(frame)

    def line(self, frame, box, score):
        """Use the requested crop location to choose an answer without running text
        recognition.
        """
        left, top, _, _ = box
        if left == 225:
            return "Settings"
        if left == 233:
            return {305: "Teleportback toSpawn", 357: "Return to Lobby", 409: "Vote to Lose"}.get(top, "")
        if left in (302, 348):
            return self.title
        if 308 < left < 339:
            return self.yes
        if left in (150, 153):
            return self.wave
        if left == 350:
            return "Starts in: 3"
        if left == 359:
            return "7650Y"
        return {214: "Elyssia", 278: "Zombie", 342: "Idol(Star)", 406: "Bulby", 470: "CE.O."}.get(left, "")


# Small synthetic numbers with independent raster variations. No player image.
DIGITS = {
    "0": ["0443", "4434", "4304", "4434", "0443"],
    "1": ["044", "444", "044", "044", "044"],
    "2": ["2444", "4444", "2244", "3443", "4444"],
    "4": ["1414", "4414", "4444", "0124", "0014"],
    "5": ["4444", "4442", "3444", "4444", "3440"],
    "8": ["3444", "4444", "4444", "4444", "1442"],
    "¥": ["44044", "14441", "14441", "01410", "14441"],
}


def compact(costs, shifts=(0, 0)):
    """Render tiny prices. None is an empty slot and a question mark is a filled but
    unreadable one.
    """
    frame = Image.new("RGB", (800, 600), "#103561")
    draw = ImageDraw.Draw(frame)
    for slot, cost in enumerate(costs):
        if cost is None:
            continue
        x, y = 260 + 64 * slot + shifts[0], 552 + shifts[1]
        draw.rectangle((x - 39, 520, x - 26, 525), fill="white")
        draw.rectangle((x - 26, 562, x, 567), fill="white")
        draw.rectangle((x - 32, y - 1, x + 6, y + 5), fill="#272422")
        if cost == "?":
            continue
        for ch in "¥" + str(cost)[::-1]:
            if ch != "¥":
                x -= len(DIGITS[ch][0])
            for j, row in enumerate(DIGITS[ch]):
                for i, val in enumerate(row):
                    light = 85 + int(val) * 40
                    draw.point((x + i, y + j), (light, light, 15))
            if ch == "¥":
                x -= 2
    return frame


def word(text, x=0.5, y=0.5):
    """Position a recognized label using fractions of the image width and height."""
    return Word(text, x, y)


def hall_scene():
    """Draw a lobby panel with a dismiss button and no identifying player information."""
    # Synthetic, no player names, item portraits or private captures are needed.
    frame = Image.new("RGB", (800, 600), "#532858")
    d = ImageDraw.Draw(frame)
    d.rectangle((588, 210, 775, 329), fill="#212121")
    d.rectangle((749, 205, 771, 227), fill="red")
    d.line((754, 210, 766, 222), fill="white", width=4)
    d.line((766, 210, 754, 222), fill="white", width=4)
    return frame


def marker(name):
    """Paste a bundled reference marker at a predictable position in a fresh frame."""
    image = Image.new("RGB", (800, 600), "#bbbbaa")
    origin = (365, 541) if name == "ModeCancel" else (350, 90)
    with Image.open(Path(ryn.__file__).with_name("ryn_assets") / (name + ".png")) as patch_image:
        image.paste(patch_image, origin)
    return image
