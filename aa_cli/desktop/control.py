"""Let the operator borrow the pointer without throwing away the match.

Only the live worker waits here, outside the dock lock and with all inputs
released. Retrying the outer action makes the driver remeasure the window,
aim again and repeat any screen checks before sending a press.
"""

import logging
import time

logger = logging.getLogger(__name__)


class PointerMoved(ValueError):
    """The operator moved the mouse before the driver sent a click or wheel event."""


class InputControl:
    """Keep interruptions separate from the worker's current gameplay step."""

    def __init__(self, cancel):
        """Share the same stop signal as the session so F8 always wins."""
        self.cancel = cancel
        self.waiting = ""
        self.recoveries = 0
        self.idle = 0.0

    def wait_for_pointer(self, desktop):
        """Require a quiet quarter second with mouse buttons up before resuming.

        The first movement can be part of a long drag. Restart the quiet
        interval on every change. Never force the pointer back while the
        operator is using it or while another application has focus.
        """
        started = time.monotonic()
        self.waiting = "Waiting for mouse movement to finish"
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
                released = not any(user.GetAsyncKeyState(key) & 0x8000 for key in (1, 2, 4))
                quiet = quiet + 1 if current == previous and released and focused else 0
                previous = current
                if not focused:
                    self.waiting = "Bring Roblox to the front to resume"
                    # A closed player cannot return. Let the normal window
                    # checks decide whether the same process can be recovered.
                    if desktop.window_pid(desktop.window.hwnd) != desktop.window.pid:
                        break
            self.recoveries += 1
            logger.info("Mouse settled. Rechecking the pending action")
        finally:
            self.idle += time.monotonic() - started
            self.waiting = ""
