"""Find the desktop player and read its visible image.

An HWND is the number Windows uses to identify a window. A PID identifies
the process behind it. WindowsCapture checks these before a one-off snapshot.
The live driver also uses ClientPixels to copy just the current play area.
"""

import ctypes
import os
from ctypes import wintypes as w
from dataclasses import dataclass
from pathlib import PureWindowsPath

from PIL import Image, ImageGrab, ImageStat


@dataclass(frozen=True)
class Window:
    """Identity of one player window. Windows can reuse a window handle after a process exits."""

    hwnd: int
    pid: int
    exe: str


class ClientPixels:
    """Copy just the visible player rectangle, including signed monitor origins.

    Pillow on Windows reads the entire virtual desktop before applying a
    bounding box. A top-down DIB keeps the transfer proportional to the game.
    """

    def __init__(self, user):
        """Describe the Windows drawing functions so Python passes full-size handles and
        pointers.
        """
        self.user = user
        self.gdi = gdi = ctypes.WinDLL("gdi32", use_last_error=True)
        for lib, name, args, result in (
            (user, "GetDC", [w.HWND], w.HDC),
            (user, "ReleaseDC", [w.HWND, w.HDC], ctypes.c_int),
            (gdi, "CreateCompatibleDC", [w.HDC], w.HDC),
            (
                gdi,
                "CreateDIBSection",
                [w.HDC, w.LPVOID, w.UINT, ctypes.POINTER(w.LPVOID), w.HANDLE, w.DWORD],
                w.HANDLE,
            ),
            (gdi, "SelectObject", [w.HDC, w.HANDLE], w.HANDLE),
            (gdi, "BitBlt", [w.HDC, w.INT, w.INT, w.INT, w.INT, w.HDC, w.INT, w.INT, w.DWORD], w.BOOL),
            (gdi, "GdiFlush", [], w.BOOL),
            (gdi, "DeleteObject", [w.HANDLE], w.BOOL),
            (gdi, "DeleteDC", [w.HDC], w.BOOL),
        ):
            fn = getattr(lib, name)
            fn.argtypes, fn.restype = args, result

    def grab(self, box):
        """Copy a physical rectangle into a Python-owned RGB image and release the Windows
        buffers.
        """
        from struct import pack

        x, y, width, height = box
        # BITMAPINFOHEADER, 32-bit BGRA, uncompressed, top row first.
        info = pack("<IiiHHIIiiII", 40, width, -height, 1, 32, 0, 0, 0, 0, 0, 0)
        bits = w.LPVOID()
        gdi = self.gdi
        source = self.user.GetDC(None)
        memory = bitmap = previous = None
        try:
            if source:
                memory = gdi.CreateCompatibleDC(source)
            if memory:
                bitmap = gdi.CreateDIBSection(source, info, 0, ctypes.byref(bits), None, 0)
            if bitmap and bits:
                previous = gdi.SelectObject(memory, bitmap)
            if not (
                previous
                and gdi.BitBlt(memory, 0, 0, width, height, source, x, y, 0x00CC0020)
                and gdi.GdiFlush()
            ):
                raise ctypes.WinError(ctypes.get_last_error())
            # Windows stores blue, green, red and a spare byte per pixel. Copy before
            # cleanup so later readers can keep using the image.
            return Image.frombytes(
                "RGB", (width, height), ctypes.string_at(bits, width * height * 4), "raw", "BGRX"
            )
        finally:
            if previous:
                gdi.SelectObject(memory, previous)
            if bitmap:
                gdi.DeleteObject(bitmap)
            if memory:
                gdi.DeleteDC(memory)
            if source:
                self.user.ReleaseDC(None, source)


class WindowsCapture:
    """Find visible players and provide a read-only snapshot of the one in front."""

    def __init__(self):
        """Load Windows functions for window discovery and process name checks on demand."""
        if os.name != "nt":
            raise OSError("Roblox capture requires Windows. The demo and PNG analysis work offline.")
        self.user = ctypes.WinDLL("user32", use_last_error=True)
        self.kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        self.callback = ctypes.WINFUNCTYPE(w.BOOL, w.HWND, w.LPARAM)
        for lib, name, args, ret in [
            (self.user, "EnumWindows", [self.callback, w.LPARAM], w.BOOL),
            (self.user, "IsWindowVisible", [w.HWND], w.BOOL),
            (self.user, "IsIconic", [w.HWND], w.BOOL),
            (self.user, "GetWindowThreadProcessId", [w.HWND, ctypes.POINTER(w.DWORD)], w.DWORD),
            (self.user, "GetWindowTextW", [w.HWND, w.LPWSTR, ctypes.c_int], ctypes.c_int),
            (self.user, "GetForegroundWindow", [], w.HWND),
            (self.kernel, "OpenProcess", [w.DWORD, w.BOOL, w.DWORD], w.HANDLE),
            (
                self.kernel,
                "QueryFullProcessImageNameW",
                [w.HANDLE, w.DWORD, w.LPWSTR, ctypes.POINTER(w.DWORD)],
                w.BOOL,
            ),
            (self.kernel, "CloseHandle", [w.HANDLE], w.BOOL),
        ]:
            fn = getattr(lib, name)
            fn.argtypes, fn.restype = args, ret

    def window_pid(self, hwnd):
        """Look up the process currently responsible for this window handle."""
        pid = w.DWORD()
        if not hwnd or not self.user.GetWindowThreadProcessId(hwnd, ctypes.byref(pid)):
            return None
        return pid.value or None

    def identify(self, hwnd):
        """Require both the expected title and executable name before accepting a visible
        window.
        """
        if not hwnd or not self.user.IsWindowVisible(hwnd) or self.user.IsIconic(hwnd):
            return None
        title = ctypes.create_unicode_buffer(256)
        self.user.GetWindowTextW(hwnd, title, len(title))
        if title.value.strip().casefold() != "roblox":
            return None
        pid = self.window_pid(hwnd)
        if not pid:
            return None
        handle = self.kernel.OpenProcess(0x1000, False, pid)  # query limited information only
        if not handle:
            return None
        try:
            buf = ctypes.create_unicode_buffer(32768)
            size = w.DWORD(len(buf))
            if not self.kernel.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size)):
                return None
            exe = PureWindowsPath(buf.value).name
            if exe.casefold() == "robloxplayerbeta.exe":
                return Window(hwnd, pid, exe)
        finally:
            self.kernel.CloseHandle(handle)
        return None

    def windows(self):
        """Enumerate all matches so callers can decline an ambiguous choice."""
        matches = []

        @self.callback
        def visit(hwnd, _):
            """Collect a matching window and return True to keep Windows enumerating."""
            window = self.identify(hwnd)
            if window:
                matches.append(window)
            return True

        if not self.user.EnumWindows(visit, 0):
            raise ctypes.WinError(ctypes.get_last_error())
        return matches

    def capture(self):
        """Discard a screenshot if focus changed during capture or the image looks blank."""
        window = self.identify(self.user.GetForegroundWindow())
        if window is None:
            raise OSError(
                "Focus the desktop Roblox player (window title Roblox) and leave it visible during capture."
            )
        frame = ImageGrab.grab(window=window.hwnd).convert("RGB")
        if self.identify(self.user.GetForegroundWindow()) != window:
            raise OSError("Foreground window changed during capture; frame discarded")
        # The spread of brightness in each color channel is close to zero for a solid blank
        # frame. A small preview makes this check cheap.
        if min(frame.size) < 64 or max(ImageStat.Stat(frame.resize((64, 64))).stddev) < 3:
            raise OSError("Blank or undersized window capture; try windowed mode")
        return frame
