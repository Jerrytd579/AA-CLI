"""Save a screenshot with the observation that prompted the capture.

Both the simulator and the live worker supply their own image. This writer
never captures the desktop, so the image and metadata describe the same step.
"""

from datetime import datetime, timezone
from uuid import uuid4

from .files import write_json, write_png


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
