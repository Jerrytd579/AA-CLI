"""Separate stationary recovery from the ten-minute idle timer.

Only a finished deployment or a completed free-key scan can arm the timer.
Watching a blocked selector is recovery work. It must never send Space.
"""

from aa_cli.config.levels import MISTY_ROUTES
from aa_cli.desktop.control import active_time
from aa_cli.desktop.driver import WindowChanged
from aa_cli.navigation.spawn import gear_visible, panel_visible
from aa_cli.vision.ballot import pair
from aa_cli.vision.field import blackout
from aa_cli.vision.signals import central_notice, field_visible, invitation, tower_close_visible

JUMP_INTERVAL = 10 * 60
PROBE_INTERVAL = 15
STALL_LIMIT = JUMP_INTERVAL + 2 * 60


def can_jump(frame):
    """Require a live field, with no ballot, settings, unit panel or invitation in the way."""
    return (
        field_visible(frame, gear=gear_visible(frame))
        and not blackout(frame)
        and not panel_visible(frame)
        and not central_notice(frame)
        and not invitation(frame)
        and not pair(frame)
        and not tower_close_visible(frame)
    )


def idle_jump(run, verify):
    """Wait ten active minutes from completion or the most recent delivered input.

    The driver timestamps presses, scrolls and key holds. F7 and time given
    back to the operator do not count. A fresh check inside the desktop lock
    protects against a dialog opening between the timer and the actual press.
    """
    if not run.standard_play or run.control.stall_limit is None or run.recovering:
        return False
    now = active_time(run)
    if run.next_idle_jump is None:
        run.next_idle_jump = now + JUMP_INTERVAL
    if now < max(run.next_idle_jump, run.control.last_press + JUMP_INTERVAL):
        return False
    if (
        run.cancel.is_set()
        or run.control.paused
        or run.task_complete
        or run.progress.reason
        or run.progress.finish_requested
    ):
        return False
    if not run.desktop.jump(verify=verify):
        return False
    run.next_idle_jump = active_time(run) + JUMP_INTERVAL
    run.note("Idle prevention | ten quiet minutes after tasks finished")
    run.wait(1.5)
    return True


def wait_for_recovery(run, *, probe):
    """Check the original player periodically without moving it off a stage pad."""
    original = run.desktop.window
    blocked = run.message
    interval = 3 if run.phase == "entry" and run.level in MISTY_ROUTES.values() else PROBE_INTERVAL
    run.navigating = False
    run.phase = "recovering"
    run.note(f"Recovery | Checking every {interval}s without moving | F8 stops | {blocked}")
    check = active_time(run) + interval
    while not run.cancel.is_set() and not run.progress.finish_requested:
        run.control.checkpoint()
        if run.desktop.window != original or run.desktop.window_pid(original.hwnd) != original.pid:
            run.note(f"{blocked} | Original Roblox player closed")
            return None
        remaining = check - active_time(run)
        if remaining > 0:
            if run.cancel.wait(min(remaining, 5)):
                break
            continue
        try:
            view = probe()
        except InterruptedError:
            raise
        except WindowChanged as change:
            if change.kind == "process":
                raise InterruptedError("Original Roblox player changed") from change
            view = None
        except OSError:
            view = None
        if view is not None:
            return view
        check = active_time(run) + interval
    return None
