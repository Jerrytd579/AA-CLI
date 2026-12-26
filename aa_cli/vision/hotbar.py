"""Map numbered hotbar slots to rectangular portrait crops.

The hotbar is the row of unit cards along the bottom of the game. Each box
stores its left, top, right and bottom edges in the original image. Only
a small portrait inside each card is compared, leaving changing prices out.
"""

from aa_cli.storage.files import read_json, write_json

from .templates import Candidate, load_templates, teach


def layout(path, frame, count, first, last):
    """Fill in portrait boxes between the two end slots and save the calibration."""
    if not 2 <= count <= 6:
        raise ValueError("Use between 2 and 6 slots")
    if first[2] - first[0] != last[2] - last[0] or first[3] - first[1] != last[3] - last[1]:
        raise ValueError("First and last portrait crops must have matching dimensions")
    if (
        first[2] > last[0]
        or first[1] != last[1]
        or (last[0] - first[0]) / (count - 1) < first[2] - first[0]
    ):
        raise ValueError("Select equally spaced nonoverlapping portraits in one row")
    boxes = []
    for i in range(count):
        # Interpolate all four edges together. At i = 0 this gives first, and at i = count
        # - 1 it gives last.
        box = [round(a + (b - a) * i / (count - 1)) for a, b in zip(first, last)]
        l, t, r, b = box
        if not (0 <= l <= r - 8 and r <= frame.width and 0 <= t <= b - 8 and b <= frame.height):
            raise ValueError("Each crop must fit inside the image and be at least 8 pixels across and high")
        boxes.append(box)
    write_json(path, {"size": frame.size, "boxes": boxes})


def geometry(root):
    """Validate saved boxes against the screenshot size used to teach them."""
    path = root / "hotbar.json"
    if not path.is_file():
        return None
    d = read_json(path)
    try:
        w, h = d["size"]
        boxes = d["boxes"]
        if not (type(w) is int and type(h) is int and w > 0 and h > 0 and 2 <= len(boxes) <= 6):
            raise ValueError
        for l, t, r, b in boxes:
            if not (0 <= l <= r - 8 and r <= w and 0 <= t <= b - 8 and b <= h):
                raise ValueError
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError("Invalid hotbar layout; run hotbar again") from exc
    return (w, h), boxes


def add_portrait(root, frame, slot, label):
    """Save a labeled example from a one-based slot in a calibrated screenshot."""
    geom = geometry(root)
    if geom is None:
        raise ValueError("Calibrate the hotbar first")
    size, boxes = geom
    if size != frame.size or not 1 <= slot <= len(boxes):
        raise ValueError("Use a screenshot at the calibration size and a configured slot number")
    teach(root / "portraits", "portrait", label, frame, tuple(boxes[slot - 1]))


def portrait_templates(root):
    """Try every known portrait in every slot, even if the team order changed."""
    geom = geometry(root)
    if geom is None:
        return []
    size, boxes = geom
    return [
        Candidate(f"slot{i}", ref.label, size, tuple(box), ref.patch)
        for ref in load_templates(root / "portraits")
        for i, box in enumerate(boxes, 1)
    ]
