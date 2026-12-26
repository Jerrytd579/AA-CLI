"""Conservative region matching for PNGs. Regions use reference-frame coordinates."""

import hashlib
import json
import re
from dataclasses import dataclass

from PIL import Image, ImageChops, ImageStat

from aa_cli.storage.files import read_json, write_bytes


@dataclass(frozen=True)
class Candidate:
    """One expected image patch, its label, and the region of the original screenshot it came
    from.
    """

    region: str
    label: str
    size: tuple
    box: tuple
    patch: Image.Image


def candidate(region, label, frame, box):
    """Turn a detailed crop into a common 32 by 32 grid of red, green and blue values."""
    if not re.fullmatch(r"[a-z][a-z0-9_-]{0,31}", region):
        raise ValueError("Region names use lowercase letters, digits, hyphens or underscores")
    if not label.strip() or label.lower() == "unknown":
        raise ValueError("Choose a distinctive label")
    x, y, right, bottom = box
    if not (
        0 <= x <= right - 8 and 0 <= y <= bottom - 8 and right <= frame.width and bottom <= frame.height
    ):
        raise ValueError("Region must fit the frame and be at least 8 by 8 pixels")
    patch = frame.crop(box).convert("RGB").resize((32, 32), Image.Resampling.BILINEAR)
    # Standard deviation describes how much the pixel values vary. A nearly solid color
    # would match unrelated patches of empty background.
    if max(ImageStat.Stat(patch).stddev) < 12:
        raise ValueError("Region has too little detail; include the icon or lettering")
    return Candidate(region, label.strip(), frame.size, tuple(box), patch)


def teach(directory, region, label, frame, box):
    """Store one labeled image example, reusing the same filename for identical input."""
    c = candidate(region, label, frame, box)
    # These precise JSON bytes determine the filename. Changing whitespace
    # would create a second copy of a portrait taught by an older version.
    record = dict(region=c.region, label=c.label, size=c.size, box=c.box, pixels=c.patch.tobytes().hex())
    payload = json.dumps(record).encode()
    key = hashlib.sha256(payload).hexdigest()
    directory.mkdir(exist_ok=True, parents=True)
    write_bytes(directory / f"{key}.json", payload)


def load_templates(directory):
    """Restore each patch from its saved bytes and check that its box fits the reference
    frame.
    """
    result = []
    for path in sorted(directory.glob("*.json")):
        try:
            d = read_json(path)
            patch = Image.frombytes("RGB", (32, 32), bytes.fromhex(d["pixels"]))
            width, height = d["size"]
            left, top, right, bottom = d["box"]
            if not (0 <= left < right <= width and 0 <= top < bottom <= height):
                raise ValueError("invalid template bounds")
            result.append(Candidate(d["region"], d["label"], (width, height), tuple(d["box"]), patch))
        except (ValueError, KeyError, TypeError, OSError) as exc:
            raise ValueError(f"Invalid template {path.name}: {exc}") from exc
    return result


def recognize(frame, templates, threshold=0.93, margin=0.04):
    """Scores are normalized pixel similarity, not probabilities."""
    scores = {}
    for c in templates:
        labels = scores.setdefault(c.region, {})
        w, h = c.size
        # Scale the saved box for a larger or smaller image of the same shape. A change in
        # aspect ratio may shift the interface, so skip that example.
        if abs((frame.width / frame.height) / (w / h) - 1) > 0.015:
            continue
        box = tuple(
            round(v * (frame.height / h if i % 2 else frame.width / w)) for i, v in enumerate(c.box)
        )
        if box[2] <= box[0] or box[3] <= box[1]:
            continue
        patch = frame.crop(box).convert("RGB").resize((32, 32), Image.Resampling.BILINEAR)
        if max(ImageStat.Stat(patch).stddev) < 12:
            continue
        # A difference of zero means identical pixels. Divide by three color channels and
        # their maximum value of 255 to put the similarity on a 0 to 1 scale.
        diff = ImageStat.Stat(ImageChops.difference(c.patch, patch)).mean
        score = 1 - sum(diff) / (3 * 255)
        labels[c.label] = max(labels.get(c.label, 0), score)
    matches = {}
    for region, labels in scores.items():
        # Multiple pictures can represent a single label. Compare the best score for each
        # distinct label so duplicates cannot defeat the margin test.
        ranked = sorted(labels.items(), key=lambda item: item[1], reverse=True)
        label, score = ranked[0] if ranked else ("unknown", 0)
        runner_up = ranked[1][1] if len(ranked) > 1 else 0
        accepted = score >= threshold and score - runner_up >= margin
        matches[region] = {"label": label if accepted else "unknown", "score": round(score, 4)}
    return matches
