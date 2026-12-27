"""Track the Windows mouse messages produced by the driver without moving a real pointer."""

import ctypes
import unittest
from unittest.mock import MagicMock

from PIL import Image, ImageDraw

from aa_cli.desktop.driver import ABSOLUTE, MOVE, Desktop, Input
from aa_cli.desktop.windows import Window


class CursorCase(unittest.TestCase):
    """Common test setup for the real pointer calculations with a simulated desktop."""

    def setUp(self):
        """Connect a negative-origin player window to a fake Windows mouse."""
        # A negative origin exercises mapping on a display left of the primary.
        self.d = object.__new__(Desktop)
        self.d.window = Window(123, 1, "RobloxPlayerBeta.exe")
        self.d.box = (-1200, 100, 800, 600)
        self.d.bounds = lambda: self.d.box
        self.d.identify = lambda hwnd: self.d.window
        self.d.cancel = MagicMock()
        self.d.cancel.is_set.return_value = False
        self.d.cancel.wait.return_value = False
        self.d.last_lobby_click = None
        self.position = (40, 40)
        self.moves, self.buttons = [], []
        self.d.user = MagicMock()
        # The normal operator is hands-off. Tests for a drag can set the
        # high bit to model Windows reporting a held mouse button.
        self.d.user.GetAsyncKeyState.return_value = 0
        self.d.user.GetForegroundWindow.return_value = self.d.window.hwnd
        self.d.user.IsIconic.return_value = False
        self.d.window_pid = lambda hwnd: self.d.window.pid
        self.d.user.GetAncestor.return_value = self.d.window.hwnd
        self.d.user.GetSystemMetrics.side_effect = {76: -1440, 77: -100, 78: 3360, 79: 1180}.get
        self.d.user.GetCursorPos.side_effect = self.read_cursor
        self.d.user.SendInput.side_effect = self.send
        self.d.capture = self.capture

    def read_cursor(self, pointer):
        """Write the tracked position to the pointer structure supplied by the driver."""
        pointer._obj.x, pointer._obj.y = self.position
        return True

    def send(self, count, event, size):
        """Decode relative or absolute movement and log the location of each button event."""
        self.assertEqual(count, 1)
        self.assertEqual(size, 40 if ctypes.sizeof(ctypes.c_void_p) == 8 else 28)
        self.assertEqual(size, ctypes.sizeof(Input))
        mouse = event._obj.mi
        if mouse.dwFlags & MOVE:
            if mouse.dwFlags & ABSOLUTE:
                self.position = (mouse.dx * 3360 // 65536 - 1440, mouse.dy * 1180 // 65536 - 100)
            else:
                self.position = (self.position[0] + mouse.dx, self.position[1] + mouse.dy)
            self.moves.append(self.position)
        else:
            self.buttons.append((mouse.dwFlags, self.position))
        return 1

    def capture(self):
        """Show the Play hover effect only if the simulated pointer reached its button."""
        image = Image.new("RGB", (800, 600), "#303840")
        if self.position == (-1114, 397):
            ImageDraw.Draw(image).rectangle((65, 287, 105, 307), fill="white")
        return image

    def move_cursor(self, x, y):
        """Set a new physical position without sending input to Windows."""
        self.position = x, y
        return True
