"""Compare scenery around the avatar and report the keyboard and visual evidence."""

import logging

import numpy as np
from PIL import Image, ImageDraw

from aa_cli.desktop.control import MovementHeld
from aa_cli.storage.diagnostics import diagnostic
from aa_cli.vision.reading import is_reference_frame

logger = logging.getLogger(__name__)


class WalkBlocked(ValueError):
    """Movement failed before launching a stage or placing a tower."""


def checked_walk(run, keys, seconds, **options):
    """Route keyboard holds through the same failure handling as short approaches."""
    return checked_movement(run, run.desktop.walk, keys, seconds, **options)


def checked_movement(run, action, *args, **options):
    """Classify only failed movement input. A stop or window change keeps its usual meaning."""
    previous = getattr(run.desktop, "last_walk", None)
    try:
        return action(*args, **options)
    except InterruptedError:
        raise
    except (MovementHeld, OSError) as exc:
        trace = getattr(run.desktop, "last_walk", None)
        if isinstance(trace, dict) and trace is not previous:
            run.walk_monitor.record(trace, run.frame, None, error=exc)
        raise WalkBlocked(str(exc)) from exc


# Fixed 800 × 600 hall layout. Exclude the character and pet, sidebar buttons,
# top bar, hotbar, party panel, and the optional invitation on the right.
SCENERY = (
    (124, 90, 300, 190),
    (124, 198, 280, 306),
    (130, 320, 268, 430),
    (306, 94, 480, 166),
    (496, 96, 600, 194),
    (508, 202, 580, 328),
    (542, 346, 704, 445),
)


def scene_changes(before, after):
    """Require change across separate parts of the hall, away from idle animation."""
    if not all(is_reference_frame(f) for f in (before, after)):
        return []
    scores = []
    for box in SCENERY:
        a, b = (
            np.asarray(f.crop(box).convert("RGB").resize((24, 16), Image.Resampling.BOX), dtype=np.int16)
            for f in (before, after)
        )
        delta = b - a
        # Reduce sensitivity to a uniform change in lighting.
        delta = delta - np.median(delta, axis=(0, 1))
        scores.append(round(float(np.mean(np.max(np.abs(delta), axis=2) >= 25)) * 100, 1))
    return scores


class WalkMonitor:
    """Compare what the keyboard driver sent with what changed on screen."""

    def __init__(self):
        """Keep a short event history and the most recent pair of pictures."""
        self.events = []
        self.before = self.after = None
        self.mode = "scan"

    def record(self, trace, before, after, *, selector=False, changed_window=False, error=None):
        """Classify a walk as changed, still, interrupted, rejected or at the selector."""
        if not isinstance(trace, dict):
            return "unknown"
        self.before, self.after = before, after
        scores = []
        if error:
            outcome = "error"
        elif selector:
            outcome = "selector"
        # A different window origin changes what we see even when the avatar did not move.
        # Do not use that comparison to decide whether the key worked.
        elif changed_window:
            outcome = "unknown"
        else:
            scores = scene_changes(before, after)
            outcome = (
                "unknown" if not scores else ("changed" if sum(s >= 12 for s in scores) >= 2 else "still")
            )
        event = dict(trace, scene_change_percent=scores, outcome=outcome)
        if error:
            event["error"] = str(error)
        self.events.append(event)
        del self.events[:-12]
        logger.info("Room movement | %s", event)
        return outcome

    def summary(self):
        """Describe the latest input and visible outcome in the run status."""
        if not self.events:
            return ""
        e = self.events[-1]
        if e["outcome"] == "error":
            return e["error"]
        keyboard = "Windows saw the keys down" if e["all_down"] else "Key hold unconfirmed"
        visual = {
            "selector": "Room menu opened",
            "changed": "Hall view changed",
            "still": "No hall movement detected",
            "unknown": "Hall movement unclear",
        }[e["outcome"]]
        return f"{e['keys']} | {keyboard} | {visual}"

    def report(self, run, reason):
        """Save a side-by-side record of the walk when the route cannot progress."""
        before = self.before if self.before is not None else run.frame
        after = self.after
        w, h = before.size
        image = Image.new("RGB", (2 * w, h + 62), "#17212a")
        draw = ImageDraw.Draw(image)
        for i, (title, frame) in enumerate((("Before movement", before), ("After release", after))):
            draw.text(
                (w * i + 12, 8),
                title if frame is not None else "No verified after frame",
                fill="white",
                font_size=16,
            )
            if frame is not None:
                image.paste(frame, (w * i, 32))
        draw.text((12, h + 37), self.summary(), fill="white", font_size=15)
        payload = {
            "source": "windows-live",
            "level": run.level,
            "step": run.message,
            "reason": reason,
            "walks": self.events,
            "sample_regions": SCENERY,
            "window_events": run.window_events,
            "transitions": run.transitions,
        }
        path = diagnostic(run.settings, image, "walk-check", payload)
        return f"{reason} | {path}"
