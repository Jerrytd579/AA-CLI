"""Fake Windows monitor and keyboard for testing the real desktop guards."""

from unittest.mock import MagicMock

from aa_cli.desktop.driver import Desktop
from aa_cli.desktop.windows import Window
from aa_cli.gameplay.live import Run
from tests.support.screens import hall_scene, word

HALL = [word("Play", 0.11, 0.52), word("Empty", 642 / 800, 186 / 600)]


class Machine:
    """Only raw OS calls are mocked. All desktop guards and waits are real."""

    def __init__(self):
        """Provide the device with a process list, editable window bounds and a keyboard."""
        self.time = 0.0
        self.cancelled = False
        self.foreground = 44
        self.box = (120, 70, 800, 600)
        self.pid = {44: 900, 55: 800}
        self.held = set()
        self.on_tick = lambda: None
        self.on_frame = lambda: self.frame
        self.frame = hall_scene()
        self.ui = MagicMock()
        self.ui.GetForegroundWindow.side_effect = lambda: self.foreground
        self.ui.GetWindowThreadProcessId.side_effect = self.get_pid
        self.ui.IsIconic.return_value = False
        self.ui.IsZoomed.return_value = False
        self.ui.IsWindowVisible.return_value = True
        self.ui.GetMonitorInfoW.side_effect = self.monitor
        self.ui.GetWindowRect.side_effect = self.rect
        self.ui.SetWindowPos.side_effect = self.position
        self.ui.GetClientRect.side_effect = self.client
        self.ui.ClientToScreen.side_effect = self.origin
        self.ui.keybd_event.side_effect = self.key
        self.ui.SendInput.side_effect = self.keyboard
        self.ui.MapVirtualKeyW.side_effect = self.map_key
        self.ui.GetAsyncKeyState.side_effect = lambda vk: -32768 if chr(vk) in self.held else 0
        self.d = object.__new__(Desktop)
        self.d.window = Window(44, 900, "RobloxPlayerBeta.exe")
        self.d.box = self.box
        self.d.last_lobby_click = None
        self.d.user = self.ui
        self.d.cancel = self
        self.run = Run(None, "Planet Greenie Infinite", self)
        self.run.desktop = self.d
        self.run.reader = MagicMock(return_value=HALL)
        self.grabs = []

    def get_pid(self, hwnd, pid):
        """Simulate Windows filling the caller's process ID field for a known window."""
        if hwnd not in self.pid:
            return 0
        pid._obj.value = self.pid[hwnd]
        return 1

    def monitor(self, handle, info):
        """Supply a fixed working area for placement checks."""
        info._obj.work.right, info._obj.work.bottom = 1920, 1080
        return True

    def rect(self, hwnd, rect):
        """Return the client surrounded by a title bar and resize border."""
        rect._obj.left, rect._obj.top = self.box[0] - 8, self.box[1] - 31
        rect._obj.right = rect._obj.left + self.box[2] + 16
        rect._obj.bottom = rect._obj.top + self.box[3] + 39
        return True

    def client(self, hwnd, rect):
        """Report only the part of the window where the game can draw."""
        rect._obj.right, rect._obj.bottom = self.box[2:]
        return True

    def origin(self, hwnd, point):
        """Locate that drawable area on the simulated desktop."""
        point._obj.x, point._obj.y = self.box[:2]
        return True

    def position(self, hwnd, _, x, y, width, height, flags):
        """Convert a move request for the outer window back to the new client coordinates."""
        assert self.foreground == hwnd and not self.held
        self.box = (x + 8, y + 31, width - 16, height - 39)
        return True

    def map_key(self, key, kind):
        """Translate between a physical movement key number and its letter."""
        codes = {0x11: ord("W"), 0x1E: ord("A"), 0x1F: ord("S"), 0x20: ord("D"), 0x39: ord(" ")}
        if kind == 3:
            return codes[key]
        return {v: k for k, v in codes.items()}[key]

    def keyboard(self, count, ptr, size):
        """Decode the Windows keyboard record into a simulated press or release."""
        assert count == 1 and ptr._obj.type == 1
        event = ptr._obj.ki
        vk = self.map_key(event.wScan, 3) if event.dwFlags & 8 else event.wVk
        self.key(vk, event.wScan, event.dwFlags & 2, 0)
        return 1

    def key(self, key, scan, flags, extra):
        """Track which movement keys need releasing even if focus changes."""
        if flags == 2:
            self.held.discard(chr(key))
        else:
            assert self.foreground == self.d.window.hwnd
            self.held.add(chr(key))

    def capture(self, bbox, all_screens):
        """Assert the device is reading the expected player and return the next scripted
        image.
        """
        assert self.foreground == self.d.window.hwnd
        assert self.pid[self.foreground] == 900 and self.box == self.d.box
        self.grabs.append(bbox)
        return self.on_frame()

    def set(self):
        """Request cancellation in the same way as the real stop key."""
        self.cancelled = True

    def is_set(self):
        """Let the controller check whether a stop was requested."""
        return self.cancelled

    def wait(self, seconds):
        """Advance the clock and give the test a chance to move or hide the window."""
        self.time += seconds
        self.on_tick()
        return self.cancelled
