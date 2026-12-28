"""Keep a blocked live session active using only the original player's jump action."""

from aa_cli.desktop.driver import WindowChanged
from aa_cli.navigation.spawn import gear_visible, panel_visible
from aa_cli.vision.field import blackout
from aa_cli.vision.signals import central_notice, field_visible, lobby_sidebar

JUMP_INTERVAL = 10 * 60
# Give normal jumps time to yield to a placement receipt or scheduled ability.
STALL_LIMIT = JUMP_INTERVAL + 2 * 60


def can_jump(frame):
    """Look for the game in a fresh frame without relying on the failed route or text reader."""
    if blackout(frame) or panel_visible(frame) or central_notice(frame):
        return False
    # The gear appears both on the field and in the lobby. Either is fine
    # for Space, even if the minimap or stage name could not be read.
    return gear_visible(frame) or lobby_sidebar(frame) or field_visible(frame)


def keep_alive(run):
    """After reporting a failure, tap Space now and every ten minutes until stopped.

    The original worker still owns input. It never replays a failed action,
    refocuses a window, starts another task or borrows a different player.
    """
    blocked = run.message
    desktop = run.desktop
    original = desktop.window
    run.navigating = False
    run.phase = "jump only"
    run.note(f"Jump only | F8 stops | {blocked}")
    status = ""
    end = "Jump fallback stopped"
    due = run.clock()
    while not run.cancel.is_set() and not run.progress.finish_requested:
        delay = 5
        try:
            run.control.checkpoint()
            if desktop.window != original or desktop.window_pid(original.hwnd) != original.pid:
                end = "Original Roblox player closed"
                break
            remaining = due - run.clock()
            if remaining > 0:
                # Notice a closed player promptly, without taking any more
                # screenshots or holding the dock lock between jumps.
                if run.cancel.wait(min(remaining, 5)):
                    break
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
                # No field targets survive here. Check these bounds again
                # on the next attempt without moving the detached window.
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
            run.note(f"Jump only | F8 stops | {step} | {blocked}")
        due = run.clock() + delay
    run.note(f"{blocked} | {end}")
