"""Save a screenshot with the observation that prompted the capture.

Both the simulator and the live worker supply their own image. This writer
never captures the desktop, so the image and metadata describe the same step.
"""

from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from PIL import Image

from .files import write_json, write_png


def _latest(settings, filename, image):
    """Replace a single local crop. A full disk must not block a vote, replay or stop."""
    root = getattr(settings, "root", None)
    if not isinstance(root, Path):
        return
    try:
        folder = root / "captures"
        folder.mkdir(exist_ok=True)
        write_png(folder / filename, image)
    except OSError:
        pass


def missed_pearls(settings, frame):
    """Keep only the last unreadable reward under Wave, in reference pixels."""
    if getattr(frame, "size", None) == (800, 600):
        _latest(settings, "last-unreadable-pearls.png", frame.crop((103, 80, 225, 105)))


def missed_walk(settings, before, current):
    """Keep a single pair of local minimaps for diagnosing a missed opening.

    The 800 x 600 reference frames contain much more than the road. Keep
    only the corner before and after setup or movement, replacing the last
    failure. A full or read-only disk must never hold up the Start vote.
    """
    if getattr(current, "size", None) != (800, 600):
        return
    pair = Image.new("RGB", (320, 160))
    for x, view in ((0, before), (160, current)):
        if view is not None and view.size == (800, 600):
            pair.paste(view.crop((640, 440, 800, 600)), (x, 0))
    _latest(settings, "last-missed-walk.png", pair)


def diagnostic(settings, frame, label, info):
    """Return the PNG path. The JSON file beside it has the same unique stem."""
    folder = settings.root / "captures"
    folder.mkdir(exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S_%fZ")
    path = folder / f"{stamp}_{label}_{uuid4().hex[:6]}.png"
    write_png(path, frame)
    data = {"label": label, "utc": stamp, "size": frame.size, **info}
    write_json(path.with_suffix(".json"), data)
    return path
