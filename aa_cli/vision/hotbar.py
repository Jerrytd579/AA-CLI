"""Share one labeled portrait across equally spaced hotbar slots."""
import json
import os
import tempfile
from .templates import Candidate, load_templates, teach


def layout(path, frame, count, first, last):
    if not 2 <= count <= 6:
        raise ValueError("Use between 2 and 6 slots")
    if first[2]-first[0] != last[2]-last[0] or first[3]-first[1] != last[3]-last[1]:
        raise ValueError("First and last portrait crops must have matching dimensions")
    if first[2] > last[0] or first[1] != last[1] or (last[0]-first[0])/(count-1) < first[2]-first[0]:
        raise ValueError("Select equally spaced nonoverlapping portraits in one row")
    boxes = []
    for i in range(count):
        box = [round(a + (b-a)*i/(count-1)) for a,b in zip(first, last)]
        l,t,r,b = box
        if not (0 <= l <= r-8 and r <= frame.width and 0 <= t <= b-8 and b <= frame.height):
            raise ValueError("Each crop must fit inside the image and be at least 8 pixels across and high")
        boxes.append(box)
    payload = json.dumps({"size": frame.size, "boxes": boxes})
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as f:
        f.write(payload)
    os.replace(f.name, path)


def geometry(root):
    path = root / "hotbar.json"
    if not path.is_file():
        return None
    d = json.loads(path.read_text(encoding="utf-8"))
    try:
        w,h = d["size"]
        boxes = d["boxes"]
        if not (type(w) is int and type(h) is int and w > 0 and h > 0 and 2 <= len(boxes) <= 6):
            raise ValueError
        for l,t,r,b in boxes:
            if not (0 <= l <= r-8 and r <= w and 0 <= t <= b-8 and b <= h):
                raise ValueError
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError("Invalid hotbar layout; run hotbar again") from exc
    return (w,h), boxes


def add_portrait(root, frame, slot, label):
    geom = geometry(root)
    if geom is None:
        raise ValueError("Calibrate the hotbar first")
    size, boxes = geom
    if size != frame.size or not 1 <= slot <= len(boxes):
        raise ValueError("Use a screenshot at the calibration size and a configured slot number")
    teach(root / "portraits", "portrait", label, frame, tuple(boxes[slot-1]))


def portrait_templates(root):
    geom = geometry(root)
    if geom is None:
        return []
    size, boxes = geom
    return [Candidate(f"slot{i}", ref.label, size, tuple(box), ref.patch)
            for ref in load_templates(root / "portraits") for i, box in enumerate(boxes, 1)]
