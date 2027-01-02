"""Count the pink Summer reward once per new result, before choosing a replay."""

import logging
from contextlib import contextmanager
from dataclasses import dataclass

import numpy as np

from aa_cli.gameplay.checkpoints import save_progress
from aa_cli.storage.diagnostics import missed_pearls
from aa_cli.storage.history import append_match
from aa_cli.vision.reading import is_reference_frame, supports_lines
from aa_cli.vision.results import result_sheet
from aa_cli.vision.rewards import signed_amount


@dataclass
class Receipt:
    """Bridge the result sheet, where tower data is available, and the later reward strip."""

    row: dict | None = None
    checked: bool = False


@contextmanager
def collecting(run):
    """Only a newly completed match opens a receipt. Never credit an old result on launch."""
    receipt = run.summer_result = Receipt()
    before = run.completed
    try:
        yield
        # Finish run can leave without seeing the replay row. Report a
        # missing receipt once, even when no new match is being requested.
        if not receipt.checked and run.completed > before:
            check_reward(run, None)
    finally:
        run.summer_result = None
        if receipt.row is not None:
            try:
                append_match(run.settings.root, receipt.row)
            except (OSError, TypeError, ValueError):
                logging.getLogger(__name__).warning("Could not save Summer history", exc_info=True)


def _pink_amount(frame, reader, box, end):
    """Read the signed pink number before a pearl. All edges use 800 × 600 reference pixels."""
    if not is_reference_frame(frame) or not supports_lines(reader):
        return None
    left, top, _, bottom = box
    r, g, b = np.asarray(frame.crop(box).convert("RGB"), dtype=np.int16).transpose(2, 0, 1)
    pink = (r > 185) & (b > 185) & (g > 110) & (r - g > 32) & (b - g > 25)
    digits = pink[:, : end - left]
    icon = slice(end - left + 3, None)
    # A gem also has a pink edge but a large cyan center. Do not count
    # a gem reward if a different mode happens to show a similar strip.
    pearl = pink[:, icon].sum()
    cyan = (r < 140) & (g > 175) & (b > 200) & (g - r > 60)
    if digits.sum() < 34 or pearl < 20 or cyan[:, icon].sum() >= pearl:
        return None
    # The number ends beside the icon, but its left edge moves with the
    # digit count. Padding just the pink ink keeps a bright tower or wall
    # from turning "+4947" into "1+4947". Never strip an unexpected sign.
    columns = np.flatnonzero(digits.sum(axis=0) >= 2)
    if not columns.size:
        return None
    start = left + max(0, int(columns[0]) - 4)
    return signed_amount(reader.line(frame, (start, top, end, bottom), 0.78))


def pearl_value(frame, reader):
    """Stay above the bottom of the digits where the replay buttons cover them."""
    return _pink_amount(frame, reader, (103, 80, 225, 99), 197)


def check_summary(run):
    """Count matching amounts under Wave and beside XP before Next hides the result."""
    from .summer import summary_heading

    receipt = getattr(run, "summer_result", None)
    frame = run.frame
    if not isinstance(receipt, Receipt) or receipt.checked or not result_sheet(frame, run.reader):
        return
    if not summary_heading(frame, run.reader):
        return
    # The summary leaves the full height of the top digits visible.
    # An obscured row is still eligible for the later replay check.
    amount = _pink_amount(frame, run.reader, (103, 80, 225, 106), 197)
    if amount and _pink_amount(frame, run.reader, (313, 337, 446, 370), 410) == amount:
        _credit(run, receipt, amount, "summary")


def _strip_amount(run, point):
    """Allow two missed reads, but never combine conflicting values or different layouts."""
    from aa_cli.navigation.results import capture

    from .summer import replay_point

    frame = run.frame
    previous = None
    for attempt in range(4):
        if attempt:
            run.wait(0.15)
            frame = capture(run)
            if replay_point(frame, run.reader) != point:
                return None
        amount = pearl_value(frame, run.reader)
        if amount is None:
            continue
        if previous is not None:
            return amount if amount == previous else None
        previous = amount
    return None


def check_reward(run, point):
    """Return True to stay on this result instead of requesting another Summer match."""
    receipt = getattr(run, "summer_result", None)
    if not isinstance(receipt, Receipt) or receipt.checked:
        return False
    # No verified result strip means a lobby or timeout. Never look for
    # a payout in an unrelated screen or use an existing wallet balance.
    amount = _strip_amount(run, point) if point is not None else None
    if amount is None and point is not None and receipt.row is not None:
        missed_pearls(run.settings, run.frame)
    return _credit(run, receipt, amount, "replay row" if point is not None else "no replay row")


def _credit(run, receipt, amount, source):
    """Apply one match to the local history, task limit and queue checkpoint together."""
    receipt.checked = True
    if receipt.row is not None:
        receipt.row["pearls"] = amount
    progress = run.progress
    progress.reward(amount)
    save_progress(run)
    if amount is None:
        run.note(
            f"Summer | unreadable pearl reward. No credit added ({source}, {progress.missed_payouts} missed)"
        )
    else:
        run.note(f"Summer | +{amount:,} pearls | {progress.pearls:,} confirmed this task ({source})")
    if progress.reason:
        if run.mode == "repeat":
            run.task_complete = progress.missing_rewards < 3
            run.mode = "play"
        return True
    if getattr(run, "alerts", None):
        run.alerts.match(run)
    return False
