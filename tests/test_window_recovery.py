"""Exercise the real foreground guard with a simulated Windows desktop and clock."""

import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from PIL import Image, ImageDraw

from aa_cli.cli import Shell
from aa_cli.desktop.driver import Desktop, WindowChanged
from aa_cli.vision.field import Word
from aa_cli.config.fixed import PLAY, PLAY_HERE, REGULAR, SELECT, START, normalized
from aa_cli.navigation.journey import enter_match
from aa_cli.navigation.lobby import mansion_close, signed_direction, walk_to_room
from aa_cli.gameplay.live import Run
from aa_cli.vision.ryn import STORY_WALKS
from aa_cli.config.settings import Settings
from aa_cli.desktop.windows import Window


def word(text, x=0.5, y=0.5):
    return Word(text, x, y)


def hall_scene():
    # Synthetic, no player names, item portraits or private captures are needed.
    frame = Image.new("RGB", (800, 600), "#532858")
    d = ImageDraw.Draw(frame)
    d.rectangle((588, 210, 775, 329), fill="#212121")
    d.rectangle((749, 205, 771, 227), fill="red")
    d.line((754, 210, 766, 222), fill="white", width=4)
    d.line((766, 210, 754, 222), fill="white", width=4)
    return frame


PROMPT = [
    word("Don'tMissOut!", 0.85, 0.385),
    word("Infinity Mansion this", 0.85, 0.44),
    word("Accept", 0.85, 0.517),
]
HALL = [word("Play", 0.11, 0.52), word("Empty", 642 / 800, 186 / 600)]


class Machine:
    """Only raw OS calls are mocked. All desktop guards and waits are real."""

    def __init__(self):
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
        if hwnd not in self.pid:
            return 0
        pid._obj.value = self.pid[hwnd]
        return 1

    def monitor(self, handle, info):
        info._obj.work.right, info._obj.work.bottom = 1920, 1080
        return True

    def rect(self, hwnd, rect):
        rect._obj.left, rect._obj.top = self.box[0] - 8, self.box[1] - 31
        rect._obj.right = rect._obj.left + self.box[2] + 16
        rect._obj.bottom = rect._obj.top + self.box[3] + 39
        return True

    def client(self, hwnd, rect):
        rect._obj.right, rect._obj.bottom = self.box[2:]
        return True

    def origin(self, hwnd, point):
        point._obj.x, point._obj.y = self.box[:2]
        return True

    def position(self, hwnd, _, x, y, width, height, flags):
        assert self.foreground == hwnd and not self.held
        self.box = (x + 8, y + 31, width - 16, height - 39)
        return True

    def map_key(self, key, kind):
        codes = {0x11: ord("W"), 0x1E: ord("A"), 0x1F: ord("S"), 0x20: ord("D")}
        if kind == 3:
            return codes[key]
        return {v: k for k, v in codes.items()}[key]

    def keyboard(self, count, ptr, size):
        assert count == 1 and ptr._obj.type == 1
        event = ptr._obj.ki
        vk = self.map_key(event.wScan, 3) if event.dwFlags & 8 else event.wVk
        self.key(vk, event.wScan, event.dwFlags & 2, 0)
        return 1

    def key(self, key, scan, flags, extra):
        if flags == 2:
            self.held.discard(chr(key))
        else:
            assert self.foreground == self.d.window.hwnd
            self.held.add(chr(key))

    def capture(self, bbox, all_screens):
        assert self.foreground == self.d.window.hwnd
        assert self.pid[self.foreground] == 900 and self.box == self.d.box
        self.grabs.append(bbox)
        return self.on_frame()

    def set(self):
        self.cancelled = True

    def is_set(self):
        return self.cancelled

    def wait(self, seconds):
        self.time += seconds
        self.on_tick()
        return self.cancelled


class WindowRecovery(unittest.TestCase):
    def setUp(self):
        self.m = m = Machine()
        clock = SimpleNamespace(monotonic=lambda: m.time)
        for module in ('gameplay.live', 'navigation.journey', 'navigation.lobby', 'desktop.driver'):
            self.enterContext(patch(f"aa_cli.{module}.time", clock))
        self.enterContext(patch("aa_cli.desktop.driver.ImageGrab.grab", side_effect=m.capture))

    def test_bound_client_survives_a_title_change(self):
        m = self.m
        m.ui.GetWindowTextW.return_value = 0
        self.assertEqual(m.run.read(), HALL)
        m.ui.GetWindowTextW.assert_not_called()
        m.ui.GetWindowThreadProcessId.assert_called()
        self.assertEqual(m.run.window_resumes, 0)

    def test_window_move_during_grab_discards_old_pixels(self):
        m = self.m

        def move():
            m.box = (121, 70, 800, 600)
            return m.frame

        m.on_frame = move
        self.assertEqual(m.run.read(), HALL)
        self.assertEqual(m.grabs, [(120, 70, 920, 670), (121, 70, 921, 670), (121, 70, 921, 670)])
        self.assertEqual(m.run.reader.call_count, 2)
        self.assertEqual(m.run.window_events[-1]["cause"], "moved")
        self.assertEqual(m.run.window_resumes, 1)
        m.ui.SetWindowPos.assert_not_called()

    def test_resize_refits_before_observation(self):
        m = self.m
        m.box = (140, 110, 1024, 700)
        m.run.read()
        self.assertEqual(m.run.window_events[0]["cause"], "resized")
        self.assertEqual(m.d.box, (140, 110, 800, 600))
        m.ui.SetWindowPos.assert_called_once()
        self.assertEqual(m.grabs, [(140, 110, 940, 710)] * 2)
        m.ui.keybd_event.assert_not_called()

    def test_genuine_app_switch_is_a_pause_and_drops_stale_ocr(self):
        m = self.m

        def read(frame):
            if len(m.grabs) == 1:
                m.foreground = 55
                return [word("Play Here")]
            return HALL

        m.run.reader = read

        def tick():
            if m.time >= 1:
                m.foreground = 44

        m.on_tick = tick
        self.assertEqual(m.run.read(), HALL)
        self.assertEqual(m.run.window_resumes, 1)
        self.assertEqual(len(m.grabs), 3)
        self.assertEqual(m.run.transitions, 0)
        m.ui.SetForegroundWindow.assert_not_called()
        m.ui.SendInput.assert_not_called()
        m.ui.keybd_event.assert_not_called()

    def test_no_foreground_allows_one_activation_attempt(self):
        m = self.m
        m.foreground = None
        m.ui.SetForegroundWindow.side_effect = lambda hwnd: setattr(m, "foreground", hwnd)
        self.assertEqual(m.run.read(), HALL)
        m.ui.SetForegroundWindow.assert_called_once_with(44)

    def test_only_verified_same_process_can_replace_destroyed_window(self):
        m = self.m
        m.foreground = 66
        m.pid[66] = 900
        m.d.identify = MagicMock(return_value=Window(66, 900, m.d.window.exe))
        with self.assertRaises(WindowChanged):
            m.d.recovery_sample()
        m.d.identify.assert_not_called()
        del m.pid[44]
        self.assertEqual(m.run.read(), HALL)
        self.assertEqual(m.d.window.hwnd, 66)
        m.d.identify.assert_called_once_with(66)

    def test_reused_handle_with_another_pid_times_out_without_input(self):
        m = self.m
        m.pid[44] = 911
        with self.assertRaisesRegex(ValueError, "original Roblox process"):
            m.run.read()
        self.assertAlmostEqual(m.time, 90, delta=0.2)
        self.assertFalse(m.grabs)
        m.ui.keybd_event.assert_not_called()
        m.ui.SendInput.assert_not_called()
        m.ui.SetForegroundWindow.assert_not_called()

    def test_f8_cancels_when_another_window_has_focus(self):
        m = self.m
        m.foreground = 55
        m.on_tick = lambda: setattr(m, "cancelled", True)
        self.assertRaises(InterruptedError, m.run.read)
        self.assertLess(m.time, 0.3)
        self.assertFalse(m.grabs)

    def test_no_reattachment_after_placement_starts(self):
        m = self.m
        m.run.navigating = False
        m.foreground = 55
        self.assertRaises(WindowChanged, m.run.read)
        self.assertEqual(m.time, 0)
        m.ui.SendInput.assert_not_called()

    def test_lost_focus_while_holding_wd_releases_and_checks_menu(self):
        m = self.m
        m.frame = Image.new("RGB", (800, 600), "gray")
        slipped = False

        def tick():
            nonlocal slipped
            if m.held == {"W", "D"} and not slipped:
                slipped = True
                m.foreground = 55
            elif m.foreground == 55:
                self.assertFalse(m.held)
                m.foreground = 44
                m.run.reader.return_value = [word("Select World")]

        m.on_tick = tick
        words = walk_to_room(m.run, STORY_WALKS[0], 1)
        self.assertEqual(words, [word("Select World")])
        self.assertEqual(m.run.window_resumes, 1)
        self.assertEqual(
            [c.args[1]._obj.ki.dwFlags for c in m.ui.SendInput.call_args_list], [8, 8, 10, 10]
        )
        self.assertFalse(m.held)

    def test_invitation_requires_both_exact_text_and_a_close_control(self):
        m = self.m
        self.assertEqual(mansion_close(PROMPT, m.frame), (0.95, 0.36))
        self.assertIsNone(mansion_close([word("Accept", 0.85, 0.517)], m.frame))
        self.assertIsNone(mansion_close(PROMPT, Image.new("RGB", (800, 600), "red")))
        self.assertEqual(signed_direction(HALL), "WD")
        self.assertEqual(signed_direction([word("Empty", 0.23, 0.3)]), "WA")
        self.assertEqual(signed_direction([word("Empty", 0.5, 0.3)]), "W")
        self.assertIsNone(signed_direction([word("Currently Unavailable", 0.325, 0.3)]))

    def test_start_from_hall_skips_play_and_does_not_accept_invitation(self):
        m = self.m
        words = [HALL + PROMPT, HALL, HALL, [word("Select World")]]
        m.run.reader.side_effect = words
        m.d.lobby_click = MagicMock()
        m.d.click = MagicMock()
        m.d.walk = MagicMock(return_value=False)
        from aa_cli.navigation.lobby import fixed_hall

        fixed_hall(m.run, HALL + PROMPT)
        m.d.lobby_click.assert_not_called()
        m.d.click.assert_called_once_with((0.95, 0.36))
        self.assertEqual([c.args[0] for c in m.d.walk.call_args_list], ["WD"])

    def test_regular_stages_window_change_to_planet_greenie_infinite(self):
        m = self.m
        phase = "lobby"
        sent = []
        first = True
        black = Image.new("RGB", (800, 600), "black")

        def tick():
            if m.foreground == 55:
                m.foreground = 44
                m.box = (130, 72, 1040, 710)

        def grab():
            nonlocal first
            if phase == "hall" and first:
                first = False
                return black
            return m.frame

        def read(image):
            return {
                "lobby": [word("Play", 0.1)],
                "chooser": [word("Regular Stages")],
                "hall": HALL + PROMPT,
                "walking": HALL,
                "room": [word("Select World"), word("Planet Greenie", 0.87, 0.415)],
                "acts": [word("Planet Greenie", 0.32, 0.25), word("Infinity", 0.36, 0.4)],
                "select": [word("Select Act")],
                "here": [word("Play Here")],
                "start": [word("Start")],
                "vote": [word("Vote Start")],
                "match": [word("Wave 1", 0.5, 0.1)],
            }[phase]

        def click(point, name=None):
            nonlocal phase
            m.d.guard()
            sent.append(point)
            phase = {
                "lobby": "chooser",
                "chooser": "hall",
                "hall": "walking",
                "room": "acts",
                "acts": "select",
                "select": "here",
                "here": "start",
                "start": "vote",
                "vote": "match",
            }[phase]
            if phase == "hall":
                m.foreground = 55
                # A focus change detected upon releasing the terminal click.
                m.d.guard()

        def key(*args):
            nonlocal phase
            m.keyboard(*args)
            if m.held == {"W", "D"}:
                phase = "room"
            return 1

        m.run.reader = read
        m.d.click = m.d.lobby_click = click
        def confirmed(point, check, **kwargs):
            if not check(m.run.frame):
                return False
            click(point)
            return True
        m.d.confirmed_click = confirmed
        m.d.scroll = MagicMock()
        m.on_tick = tick
        m.on_frame = grab
        m.ui.SendInput.side_effect = key
        enter_match(m.run)
        self.assertEqual(phase, "vote")
        self.assertTrue(m.run.prestart)
        self.assertFalse(m.held)
        self.assertEqual(m.run.window_resumes, 1)
        self.assertEqual(m.run.transitions, 1)
        self.assertEqual(
            sent,
            [
                normalized(p)
                for p in [
                    PLAY,
                    REGULAR,
                    (760, 216),
                    (696, 249),
                    (288, 239),
                    SELECT,
                    PLAY_HERE,
                    START,
                ]
            ],
        )
        self.assertEqual(m.d.box, (130, 72, 800, 600))

    def test_status_and_diagnostics_separate_live_from_idle_simulator(self):
        m = self.m
        with tempfile.TemporaryDirectory() as folder:
            m.run.settings = Settings.load(folder)
            shell = Shell(m.run.settings)
            try:
                shell.live.session = m.run
                m.run.read()
                m.box = (121, 70, 800, 600)
                m.run.read()
                reason = m.run.click_report("Stage selector unreadable")
                (path,) = (Path(folder) / "captures").glob("*_navigation-blocked_*.json")
                event = json.loads(path.read_text())["window_events"][-1]
                self.assertEqual(event["cause"], "moved")
                self.assertEqual(event["recovered_box"], list(m.box))
                self.assertIn("navigation-blocked", reason)
                status = shell.execute(["status"])
                self.assertIn("Planet Greenie Infinite", status)
                self.assertNotIn("Simulation", status)
                self.assertIn("Window recoveries | 1", status)
            finally:
                shell.close()
