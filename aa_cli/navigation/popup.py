"""Number entry popup that can follow Find Match."""

import re

import numpy as np
from PIL import Image


def _bars(mask):
    """Boxes of wide, solid, button-shaped blobs in a half-size mask."""
    todo = set(zip(*(a.tolist() for a in np.nonzero(mask))))
    found = []
    while todo:
        stack = [todo.pop()]
        ys, xs = [], []
        while stack:
            y, x = stack.pop()
            ys.append(y)
            xs.append(x)
            for p in ((y + 1, x), (y - 1, x), (y, x + 1), (y, x - 1)):
                if p in todo:
                    todo.remove(p)
                    stack.append(p)
        width, height = max(xs) - min(xs) + 1, max(ys) - min(ys) + 1
        if width >= 25 and 3 < width / height < 7 and len(xs) > 0.55 * width * height:
            found.append((min(xs) * 2, min(ys) * 2, width * 2, height * 2))
    return found


def locate_popup(frame):
    """Return (number crop, input point, submit point) from the two buttons, or None."""
    if not isinstance(frame, Image.Image):
        return None
    rgb = np.asarray(frame.convert("RGB"))[::2, ::2].astype(int)
    r, g, b = rgb[..., 0], rgb[..., 1], rgb[..., 2]
    greens = _bars((g > 130) & (g - r > 40) & (g - b > 40))
    reds = _bars((r > 120) & (r - g > 70) & (r - b > 70))
    for gx, gy, gw, gh in greens:
        for rx, ry, rw, rh in reds:
            left, right, y = gx + gw / 2, rx + rw / 2, gy + gh / 2
            gap = right - left
            if not (
                abs(gw - rw) < 0.15 * gw and abs(y - (ry + rh / 2)) < 0.25 * gh and 0.95 < gap / gw < 1.3
            ):
                continue
            mid = (left + right) / 2
            number = (
                round(mid - 0.9 * gap),
                round(y - 0.65 * gap),
                round(mid + 0.9 * gap),
                round(y - 0.39 * gap),
            )
            return number, (mid, y - 0.25 * gap), (left, y)


def read_number(frame, box, reader):
    """Return a reading for the supplied region or leave an uncertain result unresolved."""
    rgb = np.asarray(frame.crop(box).convert("RGB")).astype(int)
    r, g, b = rgb[..., 0], rgb[..., 1], rgb[..., 2]
    text = (g > 170) & (g - r > 50) & (g - b > 50)
    if not text.any():
        return ""
    # Trim to the digits: empty margins can be misread as an extra symbol.
    ys, xs = np.nonzero(text)
    pixels = np.where(text, 0, 255).astype(np.uint8)
    clean = Image.fromarray(
        pixels[max(ys.min() - 4, 0) : ys.max() + 5, max(xs.min() - 8, 0) : xs.max() + 9]
    )
    value = reader.line(clean.convert("RGB"), (0, 0, *clean.size), 0.80).replace(" ", "")
    return value if re.fullmatch(r"\d{4,10}", value) else ""


def _type(desktop, key):
    """Pair each key press with a release on the existing desktop input device."""
    desktop.guard()
    desktop.send_walk_key(key, 0, release=False, mode="virtual")
    try:
        desktop.wait_input(0.035)
    finally:
        desktop.send_walk_key(key, 0, release=True, mode="virtual")
    desktop.wait_input(0.035)


def solve_popup(run, frame):
    """Handle one visible popup. False means nothing was submitted."""
    found = locate_popup(frame)
    if not found:
        return False
    number_box, entry, submit = found
    number = read_number(frame, number_box, run.reader)
    run.wait(0.25)
    fresh = run.desktop.capture()
    if not number or locate_popup(fresh) != found or read_number(fresh, number_box, run.reader) != number:
        return False

    def point(p):
        """Express a location relative to the current image dimensions."""
        return p[0] / frame.width, p[1] / frame.height

    def same(f):
        """Reject stale input when the expected dialog has changed."""
        return locate_popup(f) is not None

    desktop = run.desktop
    if not desktop.confirmed_click(point(entry), same):
        return False
    desktop.wait_input(0.2)
    # Clear anything left from an earlier attempt.
    desktop.guard()
    desktop.send_walk_key(chr(17), 0, release=False, mode="virtual")
    try:
        _type(desktop, "A")
    finally:
        desktop.send_walk_key(chr(17), 0, release=True, mode="virtual")
    _type(desktop, chr(8))
    for digit in number:
        _type(desktop, digit)
    desktop.wait_input(0.2)
    if not desktop.confirmed_click(point(submit), same):
        return False
    run.note(f"Entered popup number {number}")
    return True
