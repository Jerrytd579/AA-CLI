"""Make a separate Roblox window appear inside the GUI.

The GUI leaves a transparent opening. Windows still owns both windows, so the
game keeps its normal input and drawing behavior. Dock.sync checks the fit,
then shares the verified window and client rectangle through DockLink. The
driver uses that rectangle to translate a game point into a desktop click.
"""

import ctypes as ct
import logging
from ctypes import wintypes as w

from aa_cli.config.fixed import SIZE

from .driver import DockLink, MonitorInfo
from .viewport import large_enough, proportional
from .windows import WindowsCapture

# Windows always measures these in physical pixels on our per-monitor-aware UI thread.
NOACTIVATE = 0x10
NOZORDER = 0x04
NOMOVE = 0x02
NOSIZE = 0x01
NOOWNERZORDER = 0x200
GA_ROOT = 2
EXTENDED_FRAME_BOUNDS = 9
TRANSPARENT = "#010203"
TASKBAR_ID = "Jerrytd579.AACLI.Companion"
GWL_EXSTYLE = -20
WS_EX_TOOLWINDOW = 0x80
WS_EX_APPWINDOW = 0x40000


def set_taskbar_identity():
    """Give Windows a stable group for AA-CLI before Tk creates its first window."""
    # The executable for a Python GUI is normally pythonw.exe, shared by
    # many unrelated applications. This identity belongs to this process
    # only, and stays the same when the theme or version changes.
    try:
        identify = ct.WinDLL("shell32").SetCurrentProcessExplicitAppUserModelID
        identify.argtypes, identify.restype = [w.LPCWSTR], ct.c_long
        if identify(TASKBAR_ID) < 0:
            logging.warning("Windows declined the AA-CLI taskbar identity.")
    except (AttributeError, OSError):
        logging.warning("Could not set the AA-CLI taskbar identity.", exc_info=True)


class Placement(ct.Structure):
    """Windows' saved window position and state, used to put the player back on detach."""

    _fields_ = [
        ("length", w.UINT),
        ("flags", w.UINT),
        ("showCmd", w.UINT),
        ("minimum", w.POINT),
        ("maximum", w.POINT),
        ("normal", w.RECT),
    ]


def coords(rect):
    """Convert Windows' two corners to the origin, width and height used by the rest of the
    app.
    """
    return rect.left, rect.top, rect.right - rect.left, rect.bottom - rect.top


def on_display(work, size, origin=None):
    """Position a native window in signed virtual desktop coordinates."""
    x, y, width, height = work
    w, h = size
    if origin is None:
        origin = x + (width - w) // 2, y + (height - h) // 2
    return (max(x, min(origin[0], x + width - w)), max(y, min(origin[1], y + height - h)), w, h)


def panel_widths(stage, gap, available=0):
    """Return the host width and optional left column, in desktop pixels.

    Reserve the measured player and the 358-pixel command pane first. When
    the extra column cannot fit, its controls share the existing tab space.
    """
    width = stage + 358 + (3 if stage else 2) * gap
    settings = 252
    if stage and width + gap + settings <= available:
        return width + gap + settings, settings
    return width, 0


def layout(available, required):
    """Try progressively smaller margins and headers while preserving space for the controls
    and player.
    """
    # Leave room for the control panel and actual Windows borders.
    w, h = available
    rw, rh = required
    for gap, head, foot, sw, sh in (
        (16, 66, 72, 818, 654),
        (8, 36, 0, 808, 636),
        (8, 0, 0, 808, 636),
        (2, 0, 0, 800, 626),
        (0, 0, 0, 800, 626),
    ):
        sw, sh = max(sw, rw), max(sh, rh)
        if panel_widths(sw, gap)[0] <= w and head + sh + gap + foot <= h:
            return gap, head, foot, sw, sh
    return None


def fit_rect(area, outer, visible, client, size=SIZE):
    """Center the *visible frame*, compensating for invisible resize margins."""
    x, y, width, height = area
    dx, dy = size[0] - client[0], size[1] - client[1]
    vw, vh = visible[2] + dx, visible[3] + dy
    if vw > width or vh > height:
        raise ValueError("Window borders exceed the dock. Use Detach or reduce display scaling.")
    left, top = (width - vw) // 2, (height - vh) // 2
    return (
        (x + left + outer[0] - visible[0], y + top + outer[1] - visible[1], outer[2] + dx, outer[3] + dy),
        (left, top, vw, vh),
    )


class Native(WindowsCapture):
    """Translate between Windows window measurements and the four-number boxes used by Dock."""

    def __init__(self):
        """Bind the monitor, window placement and frame measurement functions."""
        super().__init__()
        self.dwm = ct.WinDLL("dwmapi")
        for name, args, ret in (
            ("SetThreadDpiAwarenessContext", [w.HANDLE], w.HANDLE),
            ("GetDpiForWindow", [w.HWND], w.UINT),
            ("GetAncestor", [w.HWND, w.UINT], w.HWND),
            ("GetWindowRect", [w.HWND, ct.POINTER(w.RECT)], w.BOOL),
            ("GetClientRect", [w.HWND, ct.POINTER(w.RECT)], w.BOOL),
            ("ClientToScreen", [w.HWND, ct.POINTER(w.POINT)], w.BOOL),
            ("GetAsyncKeyState", [ct.c_int], ct.c_short),
            ("GetWindowPlacement", [w.HWND, ct.POINTER(Placement)], w.BOOL),
            ("SetWindowPlacement", [w.HWND, ct.POINTER(Placement)], w.BOOL),
            ("SetWindowPos", [w.HWND, w.HWND, ct.c_int, ct.c_int, ct.c_int, ct.c_int, w.UINT], w.BOOL),
            ("ShowWindow", [w.HWND, ct.c_int], w.BOOL),
            ("IsZoomed", [w.HWND], w.BOOL),
            ("SetForegroundWindow", [w.HWND], w.BOOL),
            ("MonitorFromWindow", [w.HWND, w.DWORD], w.HANDLE),
            ("GetMonitorInfoW", [w.HANDLE, ct.POINTER(MonitorInfo)], w.BOOL),
            ("GetWindow", [w.HWND, w.UINT], w.HWND),
            ("GetWindowLongW", [w.HWND, ct.c_int], w.LONG),
            ("SetWindowLongW", [w.HWND, ct.c_int, w.LONG], w.LONG),
        ):
            fn = getattr(self.user, name)
            fn.argtypes, fn.restype = args, ret
        self.dwm.DwmGetWindowAttribute.argtypes = [w.HWND, w.DWORD, w.LPVOID, w.DWORD]
        self.dwm.DwmSetWindowAttribute.argtypes = [w.HWND, w.DWORD, w.LPVOID, w.DWORD]
        if not self.user.SetThreadDpiAwarenessContext(-4):
            raise OSError("Window docking needs Windows 10 or newer.")

    def work(self, hwnd):
        """Return the usable region without the taskbar and the entire display containing this
        window.
        """
        info = MonitorInfo()
        info.size = ct.sizeof(info)
        if not self.user.GetMonitorInfoW(self.user.MonitorFromWindow(hwnd, 2), ct.byref(info)):
            raise OSError("Cannot read the monitor bounds.")
        return coords(info.work), coords(info.monitor)

    def rects(self, hwnd):
        """Measure the outer resize border, visible window and game drawing size separately."""
        outer, client, visible = w.RECT(), w.RECT(), w.RECT()
        if not (
            self.user.GetWindowRect(hwnd, ct.byref(outer))
            and self.user.GetClientRect(hwnd, ct.byref(client))
        ):
            raise OSError("Cannot measure player window.")
        if (
            self.dwm.DwmGetWindowAttribute(
                hwnd, EXTENDED_FRAME_BOUNDS, ct.byref(visible), ct.sizeof(visible)
            )
            != 0
        ):
            visible = outer
        return coords(outer), coords(visible), coords(client)[2:]

    def client_box(self, hwnd):
        """Locate the top left of the game on the desktop and report its drawable width and
        height.
        """
        client, origin = w.RECT(), w.POINT()
        if not (
            self.user.GetClientRect(hwnd, ct.byref(client))
            and self.user.ClientToScreen(hwnd, ct.byref(origin))
        ):
            raise OSError("Cannot read the physical client position.")
        return origin.x, origin.y, client.right, client.bottom

    def place(self, hwnd, rect):
        """Move or resize a window without activating it or changing its stacking order."""
        if not self.user.SetWindowPos(hwnd, None, *rect, NOZORDER | NOACTIVATE | NOOWNERZORDER):
            raise OSError("Windows could not move the player.")

    def beside(self, front, back):
        """Keep the paired window immediately behind the active one when possible."""
        # Never bring either app above an unrelated foreground window.
        if self.user.GetForegroundWindow() == front and self.user.GetWindow(front, 2) != back:
            self.user.SetWindowPos(back, front, 0, 0, 0, 0, NOACTIVATE | NOMOVE | NOSIZE | NOOWNERZORDER)


class Dock:
    """Keep a fixed-size transparent opening over a normal top-level game window."""

    def __init__(self, root, stage, native):
        """Set up the transparent opening, remember the host and share a lock with the input
        driver.
        """
        import tkinter as tk

        self.root, self.stage, self.api = root, stage, native
        self.host = native.user.GetAncestor(root.winfo_id(), GA_ROOT)
        self.link = DockLink(self.host)
        self.bound_pid = None
        self.return_focus = False
        self.last_layout = None
        self.hole = tk.Frame(stage, bg=TRANSPARENT, bd=0, highlightthickness=0)
        self.window = self.saved = self.opening = None
        self.iconified = False
        self.enabled = True
        self.reflow = None
        self.minimum = SIZE
        self.display = None
        self.adjusting = False
        self.message = "Looking for Roblox"
        root.attributes("-transparentcolor", TRANSPARENT)
        native.dwm.DwmSetWindowAttribute(self.host, 20, ct.byref(w.BOOL(1)), 4)

    def change_frame(self, borderless):
        """Keep a taskbar button when a short display needs a borderless companion."""
        # Tk replaces its outer Windows handle and marks a borderless
        # window as a tool palette. Windows hides palettes from the taskbar.
        # Set the new style before showing the companion again. Do not
        # change the Roblox handle, its window style or its icon.
        restore = borderless and self.root.state() == "normal"
        if restore:
            self.root.withdraw()
        try:
            self.root.overrideredirect(borderless)
            self.root.update_idletasks()
            user = self.api.user
            self.host = self.link.host = user.GetAncestor(self.root.winfo_id(), GA_ROOT)
            if borderless:
                flags = user.GetWindowLongW(self.host, GWL_EXSTYLE)
                user.SetWindowLongW(self.host, GWL_EXSTYLE, (flags & ~WS_EX_TOOLWINDOW) | WS_EX_APPWINDOW)
            return self.host
        finally:
            if restore:
                self.root.deiconify()
                self.root.update_idletasks()

    def valid(self):
        """Check that the stored window handle still belongs to the player we attached to."""
        return self.window and self.api.window_pid(self.window.hwnd) == self.window.pid

    def detach(self):
        """Restore the original player placement and withdraw the shared click target."""
        if self.valid() and self.saved:
            if not self.api.user.SetWindowPlacement(self.window.hwnd, ct.byref(self.saved)):
                raise OSError("Could not restore the original window position.")
        self.window = self.saved = self.opening = None
        self.link.target = None
        self.last_layout = None
        self.iconified = False
        self.hole.place_forget()
        self.message = "Detached"

    def attach(self, live=False):
        """Save one windowed player, keeping the existing process identity during a run."""
        matches = self.api.windows()
        if live:
            matches = [win for win in matches if win.pid == self.bound_pid]
        if len(matches) != 1:
            self.message = "Waiting for Roblox" if not matches else "Keep one player visible"
            return
        window, u = matches[0], self.api.user
        h = window.hwnd
        outer, _, client = self.api.rects(h)
        if outer == self.api.work(h)[1] and client == outer[2:]:
            self.message = "Press F11 for windowed mode"
            return
        original = Placement()
        original.length = ct.sizeof(original)
        if not u.GetWindowPlacement(h, ct.byref(original)):
            raise OSError("Could not save the player window position.")
        self.minimum = SIZE
        self.window, self.saved = window, original
        self.bound_pid = window.pid
        if u.IsZoomed(h):
            u.ShowWindow(h, 9)

    def align(self):
        """Ignore recursive resize notifications while fitting the player to the opening."""
        if not self.valid() or self.api.user.IsIconic(self.window.hwnd):
            return
        h = self.window.hwnd
        if self.adjusting:
            return
        self.adjusting = True
        try:
            self.fit(h)
        finally:
            self.adjusting = False

    def fit(self, h):
        """Move, remeasure and publish an opening only when the window size has settled."""
        # Re-measure on the destination monitor. Windows can change both
        # decorations and client dimensions during the first move.
        for attempt in range(6):
            outer, visible, client = self.api.rects(h)
            work, monitor = self.api.work(self.host)
            display = (
                work,
                monitor,
                self.api.user.GetDpiForWindow(self.host),
                self.api.user.GetDpiForWindow(h),
            )
            if self.display != display:
                self.minimum = SIZE
                self.display = display
            elif attempt == 0 and client == SIZE:
                # A new match can drop a previous per-monitor minimum.
                self.minimum = SIZE
            if self.api.work(h)[1] != monitor and attempt == 0:
                # Cross the DPI boundary before deciding that the old title
                # bar is too tall for the laptop. Measure again after WM_DPICHANGED.
                width = self.minimum[0] + outer[2] - client[0]
                height = self.minimum[1] + outer[3] - client[1]
                self.api.place(h, on_display(work, (width, height)))
                continue
            required = tuple(visible[i + 2] - client[i] + self.minimum[i] for i in range(2))
            if self.reflow and not self.reflow(work, required):
                self.hole.place_forget()
                self.opening = None
                self.message = "More space needed for docking"
                return
            area = (
                self.stage.winfo_rootx(),
                self.stage.winfo_rooty(),
                self.stage.winfo_width(),
                self.stage.winfo_height(),
            )
            target, opening = fit_rect(area, outer, visible, client, self.minimum)
            if target == outer:
                break
            self.api.place(h, target)
            new_outer, new_visible, new_client = self.api.rects(h)
            if new_client == self.minimum and new_visible == (
                area[0] + opening[0],
                area[1] + opening[1],
                *opening[2:],
            ):
                break
            if (
                attempt >= 1
                and new_client == client
                and large_enough(client)
                and any(c > requested for c, requested in zip(client, self.minimum))
            ):
                # Windows can also adjust the window origin on the same
                # request. Learn a clamped size independently of that origin.
                scale = max((client[0] + 3) // 4, (client[1] + 2) // 3)
                self.minimum = (4 * scale, 3 * scale)
        else:
            self.opening = None
            self.hole.place_forget()
            self.message = "Waiting for window size to settle"
            return
        if opening != self.opening:
            left, top, width, height = opening
            self.hole.place(x=left, y=top, width=width, height=height)
            self.hole.lift()
            self.opening = opening
        self.message = "Roblox docked"

    def sync(self, live=False, moving=False):
        """Try to align between input actions and let the GUI try again if the mouse is busy."""
        if not self.enabled or self.adjusting:
            return
        # A camera drag, hover check or movement key may still be active.
        # Let it finish before touching the player. Never block Tk or F8.
        if not self.link.lock.acquire(blocking=False):
            return
        try:
            self.link.target = None
            self._sync(live, moving)
        finally:
            self.link.lock.release()

    def _sync(self, live, moving):
        """Follow visibility, size and focus changes, then give the worker a verified client
        box.
        """
        u = self.api.user
        if self.window and not self.valid():
            self.detach()
        if self.window and not u.IsWindowVisible(self.window.hwnd):
            if live:
                self.message = "Waiting for Roblox"
                return
            self.detach()
        if u.IsIconic(self.host) or not self.root.winfo_viewable():
            if not live and self.valid() and not u.IsIconic(self.window.hwnd):
                self.iconified = True
                u.ShowWindow(self.window.hwnd, 7)  # SW_SHOWMINNOACTIVE
            return
        if not self.window:
            self.attach(live)
        if not self.window:
            return
        h = self.window.hwnd
        if self.iconified:
            self.iconified = False
            u.ShowWindow(h, 4)  # SW_SHOWNOACTIVATE
        if u.IsIconic(h):
            self.hole.place_forget()
            self.opening = None
            self.message = "Restore Roblox"
            return
        self.align()
        foreground = u.GetForegroundWindow()
        if foreground == self.host:
            self.api.beside(self.host, h)
        elif foreground == h:
            self.api.beside(h, self.host)
        if not self.opening or moving:
            return
        box = self.api.client_box(h)
        left, top, width, height = self.opening
        area = (self.stage.winfo_rootx() + left, self.stage.winfo_rooty() + top, width, height)
        if (
            not proportional(box[2:])
            or self.api.rects(h)[1] != area
            or self.api.work(h)[1] != self.display[1]
        ):
            self.message = "Waiting for window size to settle"
            self.link.pending = True
            return
        snapshot = self.display, area, box
        if snapshot != self.last_layout:
            logging.getLogger(__name__).info("Dock aligned | display %s | frame %s | client %s", *snapshot)
            self.last_layout = snapshot
        if live and self.return_focus and foreground == self.host:
            if u.GetAsyncKeyState(1) & 0x8000:
                return
            u.SetForegroundWindow(h)
        self.return_focus = False
        # The worker may use this box for both capture and input. Publish only after the
        # visible border fits the opening on the same monitor.
        self.link.target = self.window, box
        self.link.pending = False

    def focus(self):
        """Bring the player forward only after the dock has a usable input target."""
        if self.enabled:
            self.sync()
            if not self.valid() or not self.opening or self.link.target is None:
                raise ValueError(self.message + ". Open one windowed Roblox player.")
            self.api.user.SetForegroundWindow(self.window.hwnd)
