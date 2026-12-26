"""Ritual wheel selection on the 800x600 Roblox client."""

import numpy as np

from aa_cli.config.fixed import SIZE, normalized
from aa_cli.vision.text import letters

# Left to right on Shibuya. Prefer the attack / anti-air adaptation.
WHEELS = (("Divine Wings", 183), ("Heavenly Force", 260), ("Adapted Slash", 337))


def choice(frame, reader):
    """Return the first available adaptation and its relative click point or None."""
    if frame.size != SIZE:
        return None
    # Ignore the permanent DEF/ATK wheel and wait for a clear dialog.
    # A tower panel overlaps the title and the first two buttons.
    edge = np.asarray(frame.crop((133, 309, 137, 389)).convert("RGB"))
    if ((edge[:, :, 0] > 200) & (edge[:, :, 1] > 175)).sum() < 65:
        return None
    title = reader.line(frame, (146, 305, 381, 336), 0.75)
    if letters(title) != "chooseanadaptation":
        return None
    for name, x in WHEELS:
        wheel = np.asarray(frame.crop((x - 21, 336, x + 22, 382)).convert("RGB"))
        # The minimum color channel is high only for near-white pixels. Require the white
        # wheel rim above and below its center to exclude isolated text.
        bright = wheel.min(axis=2) > 200
        if bright[:16].sum() > 28 and bright[-16:].sum() > 28:
            return name, normalized((x, 359))


def adapt(run, frame):
    """Recheck the exact choice after moving the mouse, then report whether the click was
    sent.
    """
    selected = choice(frame, run.reader)
    if not selected:
        return False
    name, point = selected
    if run.recording is not None:
        run.recording.remember("ritual-adaptation", frame, point=point, label=name)
    if run.desktop.confirmed_click(point, lambda fresh: choice(fresh, run.reader) == selected):
        run.note(f"Ritual | clicked {name} at {point}")
        return True
    return False
