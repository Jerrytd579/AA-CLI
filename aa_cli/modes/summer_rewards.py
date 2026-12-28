"""Count the pink Summer reward once per new result, before choosing a replay."""

import logging
import re
from contextlib import contextmanager
from dataclasses import dataclass

import numpy as np

from aa_cli.gameplay.checkpoints import save_progress
from aa_cli.storage.history import append_match
from aa_cli.vision.reading import is_reference_frame, supports_lines


@dataclass
class Receipt:
    """Bridge the result sheet, where tower data is available, and the later reward strip."""

    row: dict | None = None
    checked: bool = False


@contextmanager
def collecting(run):
    """Only a newly completed match opens a receipt. Never credit an old result on launch."""
    receipt = run.summer_result = Receipt()
    try:
        yield
    finally:
        run.summer_result = None
        if receipt.row is not None:
            try:
                append_match(run.settings.root, receipt.row)
            except (OSError, TypeError, ValueError):
                logging.getLogger(__name__).warning("Could not save Summer history", exc_info=True)


def pearl_value(frame, reader):
    """Read only the pink +amount left of the pearl under Wave in an 800 × 600 result.

    The result buttons can cover the very bottom of the digits. The pearl
    icon and the number sit in separate boxes, above both button layouts.
    Require pink ink in both to exclude the white wave and yellow cash.
    """
    if not is_reference_frame(frame) or not supports_lines(reader):
        return None
    r, g, b = np.asarray(frame.crop((103, 81, 225, 99)).convert("RGB"), dtype=int).transpose(2, 0, 1)
    pink = (r > 185) & (b > 185) & (g > 110) & (r - g > 32) & (b - g > 25)
    if pink[:, :94].sum() < 34 or pink[:, 97:].sum() < 20:
        return None
    text = reader.line(frame, (107, 80, 197, 99), 0.78)
    match = re.fullmatch(r"\+\s*([1-9][0-9]{0,5}|[1-9][0-9]{0,2},[0-9]{3})", text.strip())
    return int(match[1].replace(",", "")) if match else None


def check_reward(run, point):
    """Return True to stay on this result instead of requesting another Summer match."""
    from .summer import replay_point

    receipt = getattr(run, "summer_result", None)
    if not isinstance(receipt, Receipt) or receipt.checked:
        return False
    receipt.checked = True
    # None means a verified lobby appeared before the result strip.
    # Never search the lobby for something resembling a payout.
    amount = pearl_value(run.frame, run.reader) if point is not None else None
    # A counter that is still animating or belongs to a changing result is
    # unknown. Reading twice adds no per-frame work during an actual match.
    if amount is not None:
        run.wait(0.15)
        fresh = run.desktop.capture()
        if replay_point(fresh, run.reader) != point or pearl_value(fresh, run.reader) != amount:
            amount = None
    if receipt.row is not None:
        receipt.row["pearls"] = amount
    progress = run.progress
    progress.reward(amount)
    save_progress(run)
    if amount is None:
        run.note("Summer | unreadable pearl reward. No credit added")
    else:
        run.note(f"Summer | +{amount:,} pearls | {progress.pearls:,} confirmed this task")
    if progress.reason:
        if run.mode == "repeat":
            run.task_complete = progress.missing_rewards < 3
            run.mode = "play"
        return True
    if getattr(run, "alerts", None):
        run.alerts.match(run)
    return False
