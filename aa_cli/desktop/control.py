"""Let the operator borrow the pointer without throwing away the match.

Only the live worker waits here, outside the dock lock and with all inputs
released. Retrying the outer action makes the driver remeasure the window,
aim again and repeat any screen checks before sending a press.
"""

import logging
import threading
import time

logger = logging.getLogger(__name__)


def buttons_up(user):
    """Read Windows' left, right and middle button states without sending input."""
    return not any(user.GetAsyncKeyState(key) & 0x8000 for key in (1, 2, 4))


def active_time(run, now=None):
    """Return seconds the worker could use for a local timeout.

    The game keeps running during F7 and mouse handoffs. Keep ability
    deadlines, match duration and user-defined stop times on the real
    monotonic clock. Only local searches should get their waiting time back.
    """
    control = getattr(run, "control", None)
    return (run.clock() if now is None else now) - (
        control.idle if isinstance(control, InputControl) else 0.0
    )


class PointerMoved(ValueError):
    """The operator moved the mouse before the driver sent a click or wheel event."""


class InputStalled(RuntimeError):
    """A live worker has spent its entire input budget observing the game."""


class MovementHeld(ValueError):
    """A movement key is already down and must be released by its owner."""


class PauseBeforeInput(Exception):
    """Unwind the hover so the worker can release the dock lock before waiting."""


class InputControl:
    """Keep interruptions separate from the worker's current gameplay step."""

    def __init__(self, cancel):
        """Share the same stop signal as the session so F8 always wins."""
        self.cancel = cancel
        self._lock = threading.Lock()
        self.paused = False
        self.generation = 0
        self.waiting = ""
        self.recoveries = 0
        self.idle = 0.0
        # A live game can watch for a loop that only reads frames. Count
        # actual presses, excluding time handed back to the operator.
        self.stall_limit = None
        self.last_press = 0.0
        # Only the worker writes this. A change between two actions
        # belongs to the operator, even before the next hover begins.
        self.pointer = None

    def watch_input(self, seconds):
        """Start the no-input timer for this game, or disable it with None at worker exit."""
        self.stall_limit = seconds
        self.record_press()

    def record_press(self):
        """Start a fresh interval after a delivered key, mouse button or wheel tick."""
        self.last_press = time.monotonic() - self.idle

    def check_stall(self):
        """Unwind a read-only loop between actions, never while an input is held."""
        if self.stall_limit and time.monotonic() - self.idle - self.last_press >= self.stall_limit:
            raise InputStalled(f"No gameplay input for {self.stall_limit // 60} minutes.")

    def pause(self, value=None):
        """Set, clear or toggle pause from either interface without touching Windows input."""
        with self._lock:
            if self.cancel.is_set():
                return "Stopping"
            desired = not self.paused if value is None else value
            if desired != self.paused:
                self.paused = desired
                if desired:
                    self.generation += 1
                logger.info("Live input %s", "paused" if desired else "resumed")
            return "Paused | F7 to resume" if self.paused else "Resuming"

    def checkpoint(self):
        """Block just the worker, between actions. F8 wakes this wait immediately."""
        if not self.paused:
            return
        started = time.monotonic()
        try:
            while self.paused:
                if self.cancel.wait(0.05):
                    raise InterruptedError("Stopped")
        finally:
            self.idle += time.monotonic() - started

    def wait_for_pointer(self, desktop, *, drift=True):
        """Require a quiet quarter second with mouse buttons up before resuming.

        The first movement can be part of a long drag. Restart the quiet
        interval on every change. Never force the pointer back while the
        operator is using it or while another application has focus.
        """
        started = time.monotonic()
        settling = "Waiting for mouse movement to finish"
        self.waiting = settling
        logger.info(self.waiting)
        try:
            previous = desktop.cursor()
            quiet = 0
            while quiet < 6:
                if self.cancel.wait(0.04):
                    raise InterruptedError("Stopped")
                current = desktop.cursor()
                user = desktop.user
                focused = user.GetForegroundWindow() == desktop.window.hwnd
                released = buttons_up(user)
                quiet = quiet + 1 if not self.paused and current == previous and released and focused else 0
                previous = current
                self.waiting = settling if focused else "Bring Roblox to the front to resume"
                if not focused:
                    # A closed player cannot return. Let the normal window
                    # checks decide whether the same process can be recovered.
                    if desktop.window_pid(desktop.window.hwnd) != desktop.window.pid:
                        return
            if drift:
                self.recoveries += 1
            self.pointer = previous
            logger.info("Mouse settled. Rechecking the pending action")
        finally:
            self.idle += time.monotonic() - started
            self.waiting = ""
