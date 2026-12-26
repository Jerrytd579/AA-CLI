"""Ritual wheel selection on the 800x600 Roblox client."""
import re

import numpy as np

# Left to right on Shibuya. Prefer the attack / anti-air adaptation.
WHEELS = (("Divine Wings", 183), ("Heavenly Force", 260), ("Adapted Slash", 337))


def choice(frame, reader):
    if frame.size != (800, 600):
        return None
    # Ignore the permanent DEF/ATK wheel and wait for a clear dialog.
    # A tower panel overlaps the title and the first two buttons.
    edge = np.asarray(frame.crop((133, 309, 137, 389)).convert("RGB"))
    if ((edge[:,:,0] > 200) & (edge[:,:,1] > 175)).sum() < 65:
        return None
    title = reader.line(frame, (146,305,381,336), .75)
    if re.sub("[^a-z]", "", title.lower()) != "chooseanadaptation":
        return None
    for name, x in WHEELS:
        wheel = np.asarray(frame.crop((x-21,336,x+22,382)).convert("RGB"))
        bright = wheel.min(axis=2) > 200
        if bright[:16].sum() > 28 and bright[-16:].sum() > 28:
            return name, (x / 800, 359 / 600)


def adapt(run, frame):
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
