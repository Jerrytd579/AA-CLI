"""Keep a blocked live session active using only the original player's jump action."""

from aa_cli.config.levels import MISTY_ROUTES
from aa_cli.desktop.driver import WindowChanged
from aa_cli.navigation.spawn import gear_visible, panel_visible
from aa_cli.vision.field import blackout
from aa_cli.vision.signals import central_notice, field_visible, lobby_sidebar

JUMP_INTERVAL = 10 * 60
PROBE_INTERVAL = 15
# Give normal jumps time to yield to a placement receipt or scheduled ability.
STALL_LIMIT = JUMP_INTERVAL + 2 * 60


def misty_entry(run):
    """Space can move the player off the event pad even with the stage menu open."""
    return run.level in MISTY_ROUTES.values() and run.phase == "entry"


def can_jump(frame):
    """Look for the game in a fresh frame without relying on the failed route or text reader."""
    if blackout(frame) or panel_visible(frame) or central_notice(frame):
        return False
    # The gear appears both on the field and in the lobby. Either is fine
    # for Space, even if the minimap or stage name could not be read.
    return gear_visible(frame) or lobby_sidebar(frame) or field_visible(frame)


def keep_alive(run, *, probe=None):
    """Tap Space now and every ten minutes until stopped or a fresh probe succeeds.

    A recoverable task supplies a guarded screen check. A terminal failure
    only jumps. Both use the original worker and player, with no focus changes.
    """
    blocked = run.message
    desktop = run.desktop
    original = desktop.window
    stationary = misty_entry(run)
    if stationary and not probe:
        return
    run.navigating = False
    run.phase = "recovering" if probe else "jump only"
    interval = 3 if stationary else PROBE_INTERVAL
    label = f"Anti-AFK | Checking every {interval}s" if probe else "Jump only"
    if stationary:
        label = f"Misty Village | Rechecking entry every {interval}s without moving"
    run.note(f"{label} | F8 stops | {blocked}")
    status = ""
    end = "Jump fallback stopped"
    due = float("inf") if stationary else max(run.clock(), run.next_recovery_jump)
    check = run.clock() + interval if probe else float("inf")
    while not run.cancel.is_set() and not run.progress.finish_requested:
        delay = 5
        try:
            run.control.checkpoint()
            if desktop.window != original or desktop.window_pid(original.hwnd) != original.pid:
                end = "Original Roblox player closed"
                break
            now = run.clock()
            remaining = min(due, check) - now
            if remaining > 0:
                # Notice a closed player promptly without holding the dock lock.
                if run.cancel.wait(min(remaining, 5)):
                    break
                continue
            if now >= check and now < due:
                # A failed read must never push the next jump into the future.
                resume = probe()
                if resume is not None:
                    return resume
                check = run.clock() + interval
                continue
            if desktop.jump(verify=can_jump):
                delay = JUMP_INTERVAL
                step = f"Tapped Space. Next jump in {JUMP_INTERVAL // 60} min"
            else:
                step = "Waiting for a clear game view and released keys"
        except InterruptedError:
            break
        except WindowChanged as change:
            if change.kind == "process":
                end = "Original Roblox player changed"
                break
            if change.kind in ("moved", "resized") and change.observed:
                # Space needs no saved coordinates. A recovery probe still
                # checks the original dimensions and terrain before resuming.
                desktop.box = change.observed
            if change.press_sent:
                delay = JUMP_INTERVAL
                step = "Window changed after Space. Waiting for the next jump"
            else:
                step = "Waiting for the original Roblox window in front"
        except OSError as exc:
            delay = 30
            step = f"Retrying in 30s | {exc}"
        if step != status or delay == JUMP_INTERVAL:
            status = step
            run.note(f"{label} | F8 stops | {step} | {blocked}")
        if stationary:
            check = run.clock() + interval
            continue
        due = run.clock() + delay
        if delay == JUMP_INTERVAL:
            run.next_recovery_jump = due
            check = max(check, run.clock() + 2)  # Let the avatar land before checking the map.
    run.note(f"{blocked} | {end}")
