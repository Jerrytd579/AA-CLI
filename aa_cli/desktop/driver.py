"""Convert decisions about the game into checked Windows input.

The worker calls capture() to get a picture. Other modules choose a point
as fractions of the game window and pass it back here. aim() translates
that point to desktop pixels. A confirmed click takes another picture after
the pointer arrives, so a disappearing button can cancel the press.

When docked, the GUI and worker share a lock. A window move can happen
between two actions. Each action holds the lock through its final release.
"""

import ctypes
import logging
import threading
import time
from contextlib import nullcontext
from ctypes import wintypes as w
from functools import wraps

from PIL import ImageChops, ImageGrab

from aa_cli.config.fixed import SIZE as CLIENT_SIZE
from aa_cli.vision.field import blackout
from aa_cli.vision.signals import lobby_surface

from .control import MovementHeld, PauseBeforeInput, PointerMoved, buttons_up
from .viewport import (
    analysis_frame,
    choose_size,
    large_enough,
    pixels,
    proportional,
    screen_point,
)
from .windows import ClientPixels, WindowsCapture

MOVE = 0x0001
LEFT_DOWN = 0x0002
LEFT_UP = 0x0004
RIGHT_DOWN = 0x0008
RIGHT_UP = 0x0010
WHEEL = 0x0800
NO_COALESCE = 0x2000
VIRTUAL_DESKTOP = 0x4000
ABSOLUTE = 0x8000
INPUT_KEYBOARD = 1
KEYEVENTF_KEYUP = 0x0002
KEYEVENTF_SCANCODE = 0x0008
# Windows scan set 1, non-extended keys. Use physical positions for movement.
WALK_SCANS = {"W": 0x11, "A": 0x1E, "S": 0x1F, "D": 0x20}


class PressRejected(OSError):
    """Windows rejected a mouse button down. No press was delivered to the game."""


class WindowChanged(ValueError):
    """Stop the current input immediately. A navigation step can wait and rescan."""

    def __init__(self, kind, message, observed=None):
        """Keep the failure category and any new bounds so recovery can decide what to
        recheck.
        """
        super().__init__(message)
        self.kind = kind
        self.observed = observed
        # A guard can trip between button down and button up. The field
        # must check for a receipt before considering another placement.
        self.press_sent = False


class DockLink:
    """The only data shared between the GUI and the gameplay thread."""

    def __init__(self, host):
        """Start without a usable target until the GUI finishes its first alignment."""
        self.host = host
        self.lock = threading.Lock()
        self.target = None  # (verified player, physical client rectangle)
        self.pending = False


def docked_action(action):
    """Move only between complete inputs. Never wait here with a key held."""

    @wraps(action)
    def wrapped(self, *args, **kwargs):
        """Hold one lock across a complete action, including nested calls to capture or guard."""
        link = self.dock
        control = self.control
        if self._inside_action or (link is None and control is None):
            return action(self, *args, **kwargs)
        started = time.monotonic()
        retry = False
        while True:
            if control and (control.paused or self._generation != control.generation):
                # The user may be working in another app. Reclaim input only
                # when the original player is active and buttons are up.
                control.checkpoint()
                self._generation = control.generation
                control.wait_for_pointer(self, drift=False)
                started = time.monotonic()
                retry = True
            with link.lock if link else nullcontext():
                if self.cancel.is_set():
                    raise InterruptedError("Stopped")
                if control:
                    control.check_stall()
                if link is None or self._aligned(link):
                    self._inside_action = True
                    self._input_sent = False
                    self._retrying = retry
                    retry = False
                    try:
                        return action(self, *args, **kwargs)
                    except PauseBeforeInput:
                        # No press has gone out. Drop the stale hover and
                        # let the outer loop wait without locking the GUI.
                        continue
                    except PointerMoved:
                        # A move during the hover is reversible. Never
                        # replay a click or a scroll that already went out.
                        if control is None or self._input_sent:
                            raise
                        retry = True
                    except WindowChanged as change:
                        # Never repeat an input after a button down or wheel
                        # event. The action's finally block releases held keys.
                        if (
                            link is None
                            or self._input_sent
                            or change.kind not in ("moved", "resized", "focus", "bounds")
                        ):
                            raise
                        if change.kind == "focus" and self.user.GetForegroundWindow() != link.host:
                            raise
                    finally:
                        if self._input_sent and control:
                            control.record_press()
                        self._inside_action = False
                if not retry:
                    link.pending = True
            if retry:
                control.wait_for_pointer(self)
                started = time.monotonic()
                continue
            if time.monotonic() - started >= 90:
                raise WindowChanged("dock", "Restore the docked Roblox window and check the display size.")
            if self.cancel.wait(0.045):
                raise InterruptedError("Stopped")

    return wrapped


# ctypes describes the byte layout expected by the Windows API. Field order and widths have
# to match Windows even for values we never inspect.
class MonitorInfo(ctypes.Structure):
    """Mirror the Windows monitor record for full bounds and the region available to apps."""

    _fields_ = [("size", w.DWORD), ("monitor", w.RECT), ("work", w.RECT), ("flags", w.DWORD)]


class MouseInput(ctypes.Structure):
    """Lay out one Windows mouse event, including wheel distance or movement."""

    _fields_ = [
        ("dx", ctypes.c_int32),
        ("dy", ctypes.c_int32),
        ("mouseData", ctypes.c_uint32),
        ("dwFlags", ctypes.c_uint32),
        ("time", ctypes.c_uint32),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


class KeyboardInput(ctypes.Structure):
    """Lay out a key event using either a key name code or a physical key position."""

    _fields_ = [
        ("wVk", ctypes.c_uint16),
        ("wScan", ctypes.c_uint16),
        ("dwFlags", ctypes.c_uint32),
        ("time", ctypes.c_uint32),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


class InputPayload(ctypes.Union):
    """Reserve space for either event in the same bytes, as expected by Windows."""

    _fields_ = [("mi", MouseInput), ("ki", KeyboardInput)]


class Input(ctypes.Structure):
    """Pair the event data with a tag that tells Windows which layout to read."""

    # SendInput requires sizeof(INPUT), including the larger mouse union member.
    _anonymous_ = ("payload",)
    _fields_ = [("type", ctypes.c_uint32), ("payload", InputPayload)]


class Desktop(WindowsCapture):
    """Connect one worker to the foreground player and keep all input tied to its measured
    rectangle.
    """

    # Live runs supply a phase-aware final check. A driver used on its own
    # still rejects dark frames and the lobby sidebar.
    camera_check = None
    # During a match the map and all tower receipts belong to one window.
    # Navigation can follow a game client recreated by the original process.
    navigating = None
    control = None
    _generation = 0
    _retrying = False
    dock = None
    client_pixels = None
    _inside_action = False

    def _aligned(self, link):
        """Adopt only a client measured by the dock and verified independently."""
        foreground = self.user.GetForegroundWindow()
        if foreground == link.host:
            return False
        if link.target is not None:
            window, box = link.target
            if window != self.window:
                if (
                    (self.navigating is not None and not self.navigating())
                    or window.pid != self.window.pid
                    or window.exe != self.window.exe
                    or self.window_pid(self.window.hwnd) == self.window.pid
                    or window.hwnd != foreground
                    or self.identify(foreground) != window
                ):
                    raise WindowChanged("process", "Docked Roblox player changed.")
                self.window = window
        self.check_focus()
        if link.pending or link.target is None:
            return False
        try:
            actual = self.bounds()
        except WindowChanged:
            return False
        if actual != box or not proportional(box[2:]):
            return False
        if self.box != box:
            logging.getLogger(__name__).info("Docked Roblox moved from %s to %s", self.box, box)
            self.box = box
            self.fitted_size = box[2:]
        return True

    def __init__(self, cancel):
        """Bind the Windows calls, identify the player and remember its initial client area."""
        super().__init__()
        self.cancel = cancel
        self.last_lobby_click = None
        self.last_walk = None
        self.fitted_size = None
        u = self.user
        for name, args, ret in (
            ("SetThreadDpiAwarenessContext", [w.HANDLE], w.HANDLE),
            ("SetForegroundWindow", [w.HWND], w.BOOL),
            ("GetWindowRect", [w.HWND, ctypes.POINTER(w.RECT)], w.BOOL),
            ("IsZoomed", [w.HWND], w.BOOL),
            ("ShowWindow", [w.HWND, ctypes.c_int], w.BOOL),
            ("MonitorFromWindow", [w.HWND, w.DWORD], w.HANDLE),
            ("GetMonitorInfoW", [w.HANDLE, ctypes.POINTER(MonitorInfo)], w.BOOL),
            (
                "SetWindowPos",
                [w.HWND, w.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, w.UINT],
                w.BOOL,
            ),
            ("SendInput", [w.UINT, ctypes.POINTER(Input), ctypes.c_int], w.UINT),
            ("GetAsyncKeyState", [ctypes.c_int], ctypes.c_int16),
            ("MapVirtualKeyW", [w.UINT, w.UINT], w.UINT),
            ("GetSystemMetrics", [ctypes.c_int], ctypes.c_int),
            ("GetClientRect", [w.HWND, ctypes.POINTER(w.RECT)], w.BOOL),
            ("ClientToScreen", [w.HWND, ctypes.POINTER(w.POINT)], w.BOOL),
            ("GetCursorPos", [ctypes.POINTER(w.POINT)], w.BOOL),
            ("WindowFromPoint", [w.POINT], w.HWND),
            ("GetAncestor", [w.HWND, w.UINT], w.HWND),
            ("SetCursorPos", [ctypes.c_int, ctypes.c_int], w.BOOL),
        ):
            fn = getattr(u, name)
            fn.argtypes, fn.restype = args, ret
        if not u.SetThreadDpiAwarenessContext(-4):
            raise OSError("Physical pixel coordinates require Windows 10 or 11.")
        self.client_pixels = ClientPixels(u)
        self.window = self.identify(u.GetForegroundWindow())
        if not self.window:
            matches = self.windows()
            if len(matches) == 1:
                u.SetForegroundWindow(matches[0].hwnd)
            for _ in range(50):
                if self.cancel.wait(0.1):
                    raise InterruptedError("Stopped")
                self.window = self.identify(u.GetForegroundWindow())
                if self.window:
                    break
        if not self.window:
            raise ValueError("Windows did not focus Roblox. Switch to the game when starting play.")
        self.box = self.bounds()

    @docked_action
    def fit(self):
        """Fit a visible game client. Learn any larger minimum from the resulting size."""
        hwnd = self.window.hwnd
        self.guard()
        if self.dock is not None:
            # The GUI is the sole owner of a docked player's geometry.
            self.fitted_size = self.box[2:]
            return
        info = MonitorInfo()
        info.size = ctypes.sizeof(info)
        monitor = self.user.MonitorFromWindow(hwnd, 2)
        if not self.user.GetMonitorInfoW(monitor, ctypes.byref(info)):
            raise OSError("Could not read the monitor work area.")
        self.check_focus()
        if self.user.IsZoomed(hwnd):
            self.user.ShowWindow(hwnd, 9)  # SW_RESTORE
            self.cancel.wait(0.25)
        elif self.box == (
            info.monitor.left,
            info.monitor.top,
            info.monitor.right - info.monitor.left,
            info.monitor.bottom - info.monitor.top,
        ):
            self.check_focus()
            self.user.keybd_event(0x7A, 0, 0, 0)  # F11 leaves Roblox fullscreen.
            self.user.keybd_event(0x7A, 0, 2, 0)
            self.cancel.wait(0.4)
        work = info.work
        preferred = getattr(self, "fitted_size", None)
        requested = None
        minimum = None
        last_observed = None
        for attempt in range(6):
            self.check_focus()
            client = self.bounds()
            x, y, cw, ch = client
            current = (cw, ch)
            inside = x >= work.left and y >= work.top and x + cw <= work.right and y + ch <= work.bottom
            # Some clients hold a stable size even after SetWindowPos succeeds.
            # Use it only after requesting a fit twice and verifying full visibility.
            unchanged = attempt >= 2 and client == last_observed
            if (
                inside
                and large_enough(current)
                and (proportional(current) or current == requested or current == preferred or unchanged)
            ):
                self.box = client
                self.fitted_size = current
                return

            last_observed = client
            outer = w.RECT()
            if not self.user.GetWindowRect(hwnd, ctypes.byref(outer)):
                raise OSError("Could not measure the Roblox window borders.")
            border_w = outer.right - outer.left - cw
            border_h = outer.bottom - outer.top - ch
            available = (work.right - work.left - border_w, work.bottom - work.top - border_h)
            if requested and (cw > requested[0] or ch > requested[1]):
                # The app may clamp only the width or only the height. Check
                # that the layout has settled before learning either limit.
                if self.cancel.wait(0.06):
                    raise InterruptedError("Stopped")
                self.check_focus()
                if self.bounds() != client:
                    continue
                minimum = tuple(max(c, r) for c, r in zip(current, requested, strict=True))
            requested = choose_size(current, available, preferred, minimum)
            ow, oh = requested[0] + border_w, requested[1] + border_h
            left = min(max(work.left, outer.left), work.right - ow)
            top = min(max(work.top, outer.top), work.bottom - oh)
            self.check_focus()
            if not self.user.SetWindowPos(hwnd, None, left, top, ow, oh, 0x14):
                raise OSError("Windows could not fit the Roblox client.")
            if self.cancel.wait(0.16):
                raise InterruptedError("Stopped")
        raise ValueError(f"Roblox kept changing size near {cw} × {ch}. Check windowed mode.")

    def bounds(self):
        """Read the current client origin on the desktop and the drawable pixel dimensions."""
        rc, origin = w.RECT(), w.POINT(0, 0)
        if not self.user.GetClientRect(self.window.hwnd, ctypes.byref(rc)) or not self.user.ClientToScreen(
            self.window.hwnd, ctypes.byref(origin)
        ):
            raise WindowChanged("bounds", "Windows could not read the Roblox client area.")
        if rc.right <= 0 or rc.bottom <= 0:
            raise WindowChanged("bounds", "The Roblox client area is temporarily empty.")
        return origin.x, origin.y, rc.right, rc.bottom

    def check_focus(self):
        """The process and window were verified on attachment. Captions can change."""
        if self.cancel.is_set():
            raise InterruptedError("Stopped")
        if self._inside_action and not self._input_sent and self.pause_pending:
            raise PauseBeforeInput
        hwnd = self.user.GetForegroundWindow()
        if not hwnd:
            raise WindowChanged("inactive", "Windows has no active window.")
        if hwnd != self.window.hwnd:
            raise WindowChanged("focus", "Roblox lost focus. Bring the original game window to the front.")
        if self.window_pid(hwnd) != self.window.pid:
            raise WindowChanged("process", "Windows could not verify the original Roblox process.")
        if self.user.IsIconic(hwnd) or not self.user.IsWindowVisible(hwnd):
            raise WindowChanged("hidden", "The Roblox window is minimized or hidden.")

    @docked_action
    def guard(self):
        """Interrupt the current action if its original screen coordinates are no longer
        valid.
        """
        # Never sleep in this guard. Callers may be holding down a key or button.
        self.check_focus()
        actual = self.bounds()
        if actual != self.box:
            kind = "resized" if actual[2:] != self.box[2:] else "moved"
            raise WindowChanged(kind, f"Roblox {kind} from {self.box} to {actual}.", actual)

    @property
    def pause_pending(self):
        """Notice even a quick pause and resume during one expensive image check."""
        return self.control is not None and self._generation != self.control.generation

    def companion_focused(self):
        """The Pause button takes focus as soon as the user presses the mouse."""
        return self.dock is not None and self.user.GetForegroundWindow() == self.dock.host

    def restore_if_inactive(self):
        """A single activation attempt is safe when Windows has no foreground app."""
        hwnd = self.window.hwnd
        if (
            not self.cancel.is_set()
            and self.window_pid(hwnd) == self.window.pid
            and self.user.IsWindowVisible(hwnd)
            and not self.user.IsIconic(hwnd)
            and not self.user.GetForegroundWindow()
        ):
            self.user.SetForegroundWindow(hwnd)

    def recovery_sample(self, *, allow_replacement=True):
        """Navigation can follow a replacement. A live map belongs to one client only."""
        if self.cancel.is_set():
            raise InterruptedError("Stopped")
        hwnd = self.user.GetForegroundWindow()
        # Do not follow an auxiliary window while the original still exists.
        if (
            allow_replacement
            and hwnd
            and hwnd != self.window.hwnd
            and self.window_pid(hwnd) == self.window.pid
            and self.window_pid(self.window.hwnd) != self.window.pid
        ):
            replacement = self.identify(hwnd)
            if (
                replacement
                and replacement.pid == self.window.pid
                and replacement.exe.casefold() == self.window.exe.casefold()
            ):
                self.window = replacement
        self.check_focus()
        box = self.bounds()
        self.check_focus()
        return self.window, box

    def refit(self, box):
        """Recalculate coordinates only between actions, with nothing held down."""
        self.check_focus()
        self.box = box
        self.fit()
        self.guard()

    @docked_action
    def capture(self):
        """Read just the game rectangle, check it stayed put, then resize for the screen
        readers.
        """
        self.guard()
        x, y, width, height = self.box
        frame = None
        if self.client_pixels is not None:
            try:
                frame = self.client_pixels.grab(self.box)
            except OSError:
                logging.getLogger(__name__).warning("Client copy unavailable. Using Pillow for this run.")
                self.client_pixels = None
        if frame is None:
            self.guard()
            frame = ImageGrab.grab(bbox=(x, y, x + width, y + height), all_screens=True).convert("RGB")
        self.guard()
        if frame.size != (width, height):
            raise WindowChanged(
                "capture",
                f"Expected a {width} × {height} Roblox capture. Got {frame.width} × {frame.height}.",
                self.box,
            )
        frame = analysis_frame(frame)
        self.guard()
        return frame

    @docked_action
    def anchor(self):
        """Convert the live desktop cursor position back to fractions of the client width and
        height.
        """
        px, py = self.cursor()
        x, y, width, height = self.box
        return ((px - x) / width, (py - y) / height)

    @docked_action
    def aim(self, point):
        """Move to a fractional point and return the physical coordinates for a later pointer
        check.
        """
        self.guard()
        p = w.POINT(*screen_point(point, self.box))

        def check_target():
            """Check which window would actually receive a press at the destination."""
            if self.user.GetAncestor(self.user.WindowFromPoint(p), 2) != self.window.hwnd:
                raise ValueError("An overlay covers the intended click.")

        check_target()
        self.prepare_pointer((p.x, p.y))
        if not self.user.SetCursorPos(p.x, p.y):
            raise OSError("Unable to move the pointer.")
        self.guard()
        check_target()
        return p.x, p.y

    def cursor(self):
        """Read the physical mouse position, including offsets for other monitors."""
        pos = w.POINT()
        if not self.user.GetCursorPos(ctypes.byref(pos)):
            raise OSError("Windows could not read the cursor position.")
        return pos.x, pos.y

    def send_mouse(self, flags, dx=0, dy=0, data=0):
        """Ask Windows to deliver one event and remember when an action may have changed the
        game.
        """
        event = Input(type=0, mi=MouseInput(dx, dy, data, flags, 0, 0))
        if self.user.SendInput(1, ctypes.byref(event), ctypes.sizeof(event)) != 1:
            error = PressRejected if flags & (LEFT_DOWN | RIGHT_DOWN) else OSError
            raise error(
                f"Windows rejected mouse input (flags {flags:#x}, error {ctypes.get_last_error()})."
            )

        if flags & (LEFT_DOWN | RIGHT_DOWN | WHEEL):
            self._input_sent = True

    def wait_input(self, delay, *, releasing=False):
        """Wait for the game to process an input, waking early on a stop request."""
        if self.cancel.wait(delay):
            raise InterruptedError("Stopped")
        # Clicking Pause transfers focus to the companion. A press that
        # already went out must be released exactly once. The next action
        # checks both the pause state and player focus before any input.
        if releasing and self.companion_focused():
            return
        self.guard()

    def expect_pointer(self, target, trace=None):
        """Check mouse ownership before a move or press, including a stationary drag."""
        if self.control is not None and not buttons_up(self.user):
            raise PointerMoved("Waiting for the operator to release the mouse.")
        if target is None:
            return
        actual = self.cursor()
        if trace is not None:
            trace["screen_actual"] = actual
        if max(abs(a - b) for a, b in zip(actual, target)) > 1:
            raise PointerMoved(
                f"Cursor moved before the click. Expected screen pixel {target}, observed {actual}."
            )
        return actual

    def prepare_pointer(self, target):
        """Let a user's movement finish before moving the mouse to a new destination."""
        if self.control is not None:
            # A camera drag intentionally locks the pointer to the center.
            # Never replay that gesture after sending its first event.
            if not self._input_sent:
                self.expect_pointer(self.control.pointer)
            self.control.pointer = target

    def confirm_pointer(self, target, trace=None):
        """Refuse a press if the mouse drifted or something now covers the player."""
        self.guard()
        actual = self.expect_pointer(target, trace)
        owner = self.user.GetAncestor(self.user.WindowFromPoint(w.POINT(*actual)), 2)
        if owner != self.window.hwnd:
            raise ValueError("Another window covers the actual cursor position.")

    @docked_action
    def nudge(self):
        """Move a pixel each way so the game has time to notice the hover before a click."""
        # Like Ryn's FixClick, send movement relative to the pointer at the
        # destination. Allow a frame for the game to process each movement.
        for dx in (1, -1):
            self.guard()
            self.send_mouse(MOVE | NO_COALESCE, dx)
            self.wait_input(0.024)

    def press(self, target, trace=None):
        """Verify the target and pair the left button press with a release even if
        interrupted.
        """
        self.confirm_pointer(target, trace)
        self.send_mouse(LEFT_DOWN)
        try:
            self.wait_input(0.075, releasing=True)
        except WindowChanged as change:
            change.press_sent = True
            raise
        finally:
            self.send_mouse(LEFT_UP)

    @docked_action
    def walk_to(self, point):
        """Roblox Movement Mode > Click to Move uses a stationary right press."""
        target = self.aim(point)
        self.nudge()
        self.confirm_pointer(target)
        self.send_mouse(RIGHT_DOWN)
        try:
            self.wait_input(0.09, releasing=True)
        finally:
            self.send_mouse(RIGHT_UP)

    @docked_action
    def click(self, point):
        """Aim, let the game register a hover and press at one client-relative point."""
        target = self.aim(point)
        self.nudge()
        self.press(target)

    @docked_action
    def confirmed_click(self, point, still_visible, *, settle=0.035, before_capture=None):
        """Stop if the hovered action disappeared or scrolled before the press."""
        target = self.aim(point)
        self.nudge()
        self.wait_input(settle)
        if before_capture:
            before_capture()
        # A change of hover during a slow read can hide a tooltip. Confirm
        # the pointer even on a negative result before trusting the image.
        visible = still_visible(self.capture())
        if not visible:
            self.confirm_pointer(target)
            return False
        self.press(target)
        return True

    def glide(self, target, offsets, delay=0.022):
        """Approach the destination through a series of horizontal offsets in physical pixels."""
        ox, oy, sw, sh = (self.user.GetSystemMetrics(i) for i in (76, 77, 78, 79))
        if sw < 2 or sh < 2:
            raise ValueError("Windows returned an invalid virtual desktop size.")

        def move_to(x, y):
            """Map a physical point to the integer range Windows uses across all monitors."""
            self.guard()
            # Point at the center of a physical pixel in the virtual desktop.
            dx = ((x - ox) * 65536 + 32768) // sw
            dy = ((y - oy) * 65536 + 32768) // sh
            if not (0 <= dx <= 65535 and 0 <= dy <= 65535):
                raise ValueError("The target lies outside the visible desktop.")
            self.prepare_pointer((x, y))
            self.send_mouse(MOVE | NO_COALESCE | VIRTUAL_DESKTOP | ABSOLUTE, dx, dy)

        for dx in offsets:
            move_to(target[0] + dx, target[1])
            self.wait_input(delay)

    def confirmed_menu_tick(self, point, direction, verify):
        """Give callers a scroll operation that requires a fresh menu check before the wheel
        event.
        """
        return self.menu_tick(point, direction, verify=verify)

    @docked_action
    def continue_list(self, point, direction, verify):
        """Keep the pointer stationary between verified world-list ticks."""
        if self._retrying:
            # The last tick no longer owns the cursor. Re-enter the list
            # exactly as on the first tick, including its menu check.
            return self.menu_tick(point, direction, verify=verify)
        if direction not in (-1, 1):
            raise ValueError("Expected a single wheel tick")
        self.wait_input(0.105)
        self.guard()
        target = screen_point(point, self.box)
        self.confirm_pointer(target)
        if not verify(self.capture()):
            return False
        self.confirm_pointer(target)
        self.send_mouse(WHEEL, data=direction * 120)
        return True

    @docked_action
    def menu_tick(self, point, direction, *, verify=None):
        """Enter the list with physical motion and send exactly one wheel event."""
        if direction not in (-1, 1):
            raise ValueError("Menu scrolling requires a single wheel tick.")
        self.guard()
        target = screen_point(point, self.box)
        self.glide(target, (18, 12, 6, 2, 0))
        self.nudge()
        self.wait_input(0.18)
        self.confirm_pointer(target)
        frame = self.capture()
        if blackout(frame) or (not verify(frame) if verify else lobby_surface(frame)):
            return False
        self.confirm_pointer(target)
        self.send_mouse(WHEEL, data=direction * 120)
        return True

    @docked_action
    def lobby_click(self, point, name):
        """Move through nearby pixels, observe the settled hover, then click once."""
        self.guard()
        target = screen_point(point, self.box)
        native = pixels(point, self.box[2:])
        cx, cy = pixels(point, CLIENT_SIZE)
        trace = {
            "button": name,
            "client_target": native,
            "analysis_target": (cx, cy),
            "screen_target": target,
            "client_box": self.box,
            "clicked": False,
        }
        self.last_lobby_click = trace
        # Start outside the button even on retries. Capture a baseline only after
        # the previous highlight has had time to clear.
        self.glide(target, (round(84 * self.box[2] / CLIENT_SIZE[0]),), delay=0.045)
        trace["before"] = self.capture()
        self.glide(target, (54, 32, 16, 6, 2, 0), delay=0.016)

        self.nudge()
        self.wait_input(0.16)
        self.confirm_pointer(target, trace)
        trace["hover"] = self.capture()
        if blackout(trace["hover"]):
            # The next route observation waits through this transition.
            return False
        # Animation is evidence for diagnosis. Only the menu confirms success.
        region = (cx - 34, cy - 17, cx + 34, cy + 17)
        delta = ImageChops.difference(trace["before"].crop(region), trace["hover"].crop(region))
        histogram = delta.convert("L").histogram()
        trace["hover_changed_percent"] = round(100 * sum(histogram[24:]) / sum(histogram), 1)
        self.press(target, trace)
        trace["clicked"] = True

    @docked_action
    def portal_search(self, query):
        """Replace the focused inventory filter without using the clipboard or Enter."""
        if not query.isascii() or not query.isalpha():
            raise ValueError("Expected a portal search word")

        def tap(letter):
            """Type a single key with time between press and release for the focused text
            field.
            """
            self.guard()
            self.send_walk_key(letter, 0, release=False, mode="virtual")
            try:
                self.wait_input(0.035)
            finally:
                self.send_walk_key(letter, 0, release=True, mode="virtual")
            self.wait_input(0.025)

        self.guard()
        self.send_walk_key(chr(17), 0, release=False, mode="virtual")
        try:
            tap("A")
        finally:
            self.send_walk_key(chr(17), 0, release=True, mode="virtual")
        for letter in query.upper():
            tap(letter)

    @docked_action
    def deselect(self):
        """Tap Q to cancel a placement preview."""
        self.guard()
        self.send_walk_key("Q", 0x10, release=False, mode="scan")
        try:
            self.wait_input(0.065, releasing=True)
        finally:
            self.send_walk_key("Q", 0x10, release=True, mode="scan")

    def controls_released(self):
        """Wait for the operator to release movement, shortcuts and mouse buttons before recovery."""
        keys = (0x10, 0x11, 0x12, 0x20, 0x5B, 0x5C, *map(ord, "WASD"))
        return buttons_up(self.user) and not any(self.user.GetAsyncKeyState(k) & 0x8000 for k in keys)

    @docked_action
    def jump(self, *, verify=None):
        """Tap Space in the focused player, optionally checking the view under the action lock."""
        if verify is not None:
            if not verify(self.capture()):
                return False
            # Do not turn a fallback jump into a Windows shortcut, release
            # the operator's Space key or interrupt a drag.
            if not self.controls_released():
                return False
        self.guard()
        self.send_walk_key(" ", 0x39, release=False, mode="scan")
        try:
            self.wait_input(0.075, releasing=True)
        except WindowChanged as change:
            change.press_sent = True
            raise
        finally:
            self.release_walk_key(" ", 0x39, "scan")
        return True

    @docked_action
    def scroll(self, point, ticks):
        """Send wheel ticks at a specific client location. Windows uses 120 units per notch."""
        target = self.aim(point)
        self.confirm_pointer(target)
        self.send_mouse(WHEEL, data=ticks * 120)

    def _zoom_steps(self, sign, count):
        """Send individual wheel steps with a stop and focus check between them."""
        for _ in range(count):
            if self.pause_pending:
                return False
            self.guard()
            self.send_mouse(WHEEL, data=120 * sign)
            self.wait_input(0.018 if sign < 0 else 0.022)
        return True

    def _prepare_zoom(self, point):
        """Recheck the image after hovering so a menu or loading screen can cancel camera
        movement.
        """
        target = self.aim(point)
        self.nudge()
        self.confirm_pointer(target)
        frame = self.capture()
        self.last_camera_frame = frame
        if blackout(frame) or lobby_surface(frame):
            return False
        if self.camera_check is not None and not self.camera_check(frame):
            return False
        self.confirm_pointer(target)
        return True

    @docked_action
    def zoom_out(self):
        """Widen an existing playfield without dragging or changing the heading."""
        if not self._prepare_zoom((0.5, 0.46)):
            return False
        if not self._zoom_steps(-1, 16):
            return False
        self.wait_input(0.12)

    @docked_action
    def top_down(self):
        """Pitch the camera down between two bounded zoom sweeps."""
        point = (0.5, 0.46)
        if not self._prepare_zoom(point):
            return False
        # Reach first person from a wide starting view, then give Roblox
        # time to capture relative movement before starting the pitch.
        if not self._zoom_steps(1, 20):
            return False
        self.wait_input(0.10)
        if self.pause_pending:
            return False
        self.guard()
        self.send_mouse(RIGHT_DOWN)
        try:
            self.wait_input(0.075)
            for _ in range(10):
                if self.pause_pending:
                    return False
                self.guard()
                self.send_mouse(MOVE | NO_COALESCE, 0, 56)
                self.wait_input(0.024)
        finally:
            self.send_mouse(RIGHT_UP)
        self.wait_input(0.035)
        # First person may lock the pointer to the center until zoomed out.
        if not self._zoom_steps(-1, 26):
            return False
        self.wait_input(0.12)
        self.aim(point)

    @docked_action
    def orbit(self, horizontal, vertical):
        """Split a right-button drag into six small camera movements and always release the
        button.
        """
        self.aim((0.52, 0.45))
        self.user.mouse_event(8, 0, 0, 0, 0)
        self._input_sent = True
        try:
            for i in range(6):
                if self.pause_pending:
                    break
                self.guard()
                # Round the cumulative endpoints before subtracting. This keeps six small
                # moves equal to the requested total, even for a one-pixel drag.
                dx = round(horizontal * (i + 1) / 6) - round(horizontal * i / 6)
                dy = round(vertical * (i + 1) / 6) - round(vertical * i / 6)
                self.user.mouse_event(1, dx, dy, 0, 0)
                self.cancel.wait(0.018)
        finally:
            self.user.mouse_event(16, 0, 0, 0, 0)

    @docked_action
    def interact(self):
        """Tap the NPC interaction key in the focused game window."""
        self.guard()
        self.send_walk_key("E", 0x12, release=False, mode="scan")
        try:
            self.wait_input(0.14, releasing=True)
        finally:
            self.send_walk_key("E", 0x12, release=True, mode="scan")

    def approach(self, target_x):
        """Take a short sideways step toward an off-center door or walk forward if aligned."""
        # Reacquire the door after a short lateral correction.
        if abs(target_x - 0.5) > 0.08:
            self.walk("A" if target_x < 0.5 else "D", 0.32)
            return
        self.walk("W", 0.39)

    def send_walk_key(self, key, scan, *, release, mode):
        """Send one key transition and report if Windows rejects it."""
        if mode == "scan":
            vk, flags = 0, KEYEVENTF_SCANCODE
        else:
            vk, flags = ord(key), 0
        if release:
            flags |= KEYEVENTF_KEYUP
        event = Input(type=INPUT_KEYBOARD, ki=KeyboardInput(vk, scan, flags, 0, 0))
        if self.user.SendInput(1, ctypes.byref(event), ctypes.sizeof(Input)) != 1:
            error = ctypes.get_last_error()
            action = "release" if release else "press"
            raise OSError(
                f"Windows did not accept the {key} {action} (SendInput error {error}). "
                "Open both Roblox and AA CLI normally at the same permission level."
            )

        if not release:
            self._input_sent = True

    def release_walk_key(self, key, scan, mode):
        """Retry a rejected key release once, even if a walk or jump was cancelled."""
        try:
            self.send_walk_key(key, scan, release=True, mode=mode)
        except OSError:
            self.send_walk_key(key, scan, release=True, mode=mode)

    @docked_action
    def walk(self, keys, seconds, stop_when=None, mode="scan", lead=0.0):
        """Hold the first key throughout, optionally adding a second after lead seconds."""
        if lead and (len(keys) != 2 or not 0 < lead < seconds):
            raise ValueError("Invalid diagonal lead time.")
        if not keys or any(k not in WALK_SCANS for k in keys) or len(set(keys)) != len(keys):
            raise ValueError("Invalid movement combination.")
        if mode not in ("scan", "virtual"):
            raise ValueError("Unknown movement input mode.")
        held = []
        scans = {
            k: WALK_SCANS[k] if mode == "scan" else (self.user.MapVirtualKeyW(ord(k), 0) or WALK_SCANS[k])
            for k in keys
        }
        state_keys = {
            k: (self.user.MapVirtualKeyW(scans[k], 3) or ord(k)) if mode == "scan" else ord(k) for k in keys
        }
        trace = self.last_walk = {
            "keys": keys,
            "mode": mode,
            "scans": scans,
            "requested_ms": round(seconds * 1000),
            "lead_ms": round(lead * 1000),
            "pressed": [],
            "released": [],
            "state_samples": 0,
            "seen_down": [],
            "all_down": False,
            "hold_ms": 0,
        }
        self.guard()
        if any(self.user.GetAsyncKeyState(vk) & 0x8000 for vk in state_keys.values()):
            raise MovementHeld(f"Release {keys} before the macro starts moving.")

        def press_key(key):
            """Keep track of accepted presses so cleanup releases each held key."""
            self.guard()
            self.send_walk_key(key, scans[key], release=False, mode=mode)
            held.append(key)
            trace["pressed"].append(key)

        start = None
        try:
            for key in keys[:1] if lead else keys:
                press_key(key)
            start = time.monotonic()
            end = start + seconds
            next_check = start + 0.20
            while True:
                if self.pause_pending or self.companion_focused():
                    break
                self.guard()
                now = time.monotonic()
                if now >= end:
                    break
                if lead and len(held) == 1 and now >= start + lead:
                    if self.user.GetAsyncKeyState(state_keys[keys[1]]) & 0x8000:
                        raise MovementHeld(f"Release {keys[1]} before the turn.")
                    press_key(keys[1])
                    trace["turn_ms"] = round((now - start) * 1000)
                if now - start >= 0.035 and not trace["all_down"]:
                    down = [k for k, vk in state_keys.items() if self.user.GetAsyncKeyState(vk) & 0x8000]
                    trace["state_samples"] += 1
                    trace["seen_down"] = sorted(set(trace["seen_down"]).union(down))
                    trace["all_down"] = len(down) == len(keys)
                if stop_when is not None and now >= next_check:
                    if stop_when(self.capture()):
                        return True
                    next_check = time.monotonic() + 0.20
                    continue
                wake = start + lead if lead and len(held) == 1 else end
                if self.cancel.wait(min(0.05, wake - now)):
                    raise InterruptedError("Stopped")
        finally:
            if start is not None:
                trace["hold_ms"] = round((time.monotonic() - start) * 1000)
            # Even if one release fails, still release the other key in a diagonal.
            failures = []
            for key in reversed(held):
                try:
                    self.release_walk_key(key, scans[key], mode)
                except OSError as exc:
                    failures.append(exc)
                else:
                    trace["released"].append(key)
            if failures:
                raise failures[0]

    @docked_action
    def upgrade(self):
        """Tap the R shortcut for the currently selected unit."""
        self.guard()
        self.user.keybd_event(ord("R"), 0, 0, 0)
        self._input_sent = True
        self.user.keybd_event(ord("R"), 0, 2, 0)
