import ctypes
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from PIL import Image, ImageDraw

from aa_cli.desktop.driver import ABSOLUTE, LEFT_DOWN, LEFT_UP, MOVE, Desktop, Input
from aa_cli.vision.field import Word
from aa_cli.config.fixed import PLAY, REGULAR, normalized
from aa_cli.gameplay.live import Run
from aa_cli.desktop.windows import Window


class LobbyInput(unittest.TestCase):
    def setUp(self):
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
        self.d.user.GetForegroundWindow.return_value = self.d.window.hwnd
        self.d.user.IsIconic.return_value = False
        self.d.window_pid = lambda hwnd: self.d.window.pid
        self.d.user.GetAncestor.return_value = self.d.window.hwnd
        self.d.user.GetSystemMetrics.side_effect = {76: -1440, 77: -100, 78: 3360, 79: 1180}.get
        self.d.user.GetCursorPos.side_effect = self.read_cursor
        self.d.user.SendInput.side_effect = self.send
        self.d.capture = self.capture

    def read_cursor(self, pointer):
        pointer._obj.x, pointer._obj.y = self.position
        return True

    def send(self, count, event, size):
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
        image = Image.new("RGB", (800, 600), "#303840")
        if self.position == (-1114, 397):
            ImageDraw.Draw(image).rectangle((65, 287, 105, 307), fill="white")
        return image

    def test_confirmed_click_rechecks_hover_before_press(self):
        self.d.user.SetCursorPos.side_effect = lambda x, y: self.move_cursor(x, y)
        self.assertFalse(self.d.confirmed_click((0.45, 0.18), lambda _: False))
        self.assertFalse(self.buttons)
        self.assertTrue(self.d.confirmed_click((0.45, 0.18), lambda _: True))
        self.assertEqual([f for f, _ in self.buttons], [LEFT_DOWN, LEFT_UP])

    def move_cursor(self, x, y):
        self.position = x, y
        return True

    def test_pitch_only_between_zoom_sweeps(self):
        self.d.user.SetCursorPos.side_effect = self.move_cursor
        self.d.top_down()
        messages = [c.args[1]._obj.mi for c in self.d.user.SendInput.call_args_list]
        events = [
            (m.dwFlags, ctypes.c_int32(m.mouseData).value, m.dx, m.dy)
            for m in messages
            if m.dwFlags != MOVE | 0x2000 or m.dy
        ]
        self.assertEqual(
            events,
            [(0x800, 120, 0, 0)] * 20
            + [(8, 0, 0, 0)]
            + [(MOVE | 0x2000, 0, 0, 56)] * 10
            + [(16, 0, 0, 0)]
            + [(0x800, -120, 0, 0)] * 26,
        )
        self.d.user.mouse_event.assert_not_called()

    def test_field_zoom_out_uses_only_guarded_negative_wheel_steps(self):
        self.d.user.SetCursorPos.side_effect = self.move_cursor
        self.d.zoom_out()
        messages = [c.args[1]._obj.mi for c in self.d.user.SendInput.call_args_list]
        wheel = [ctypes.c_int32(m.mouseData).value for m in messages if m.dwFlags == 0x800]
        self.assertEqual(wheel, [-120] * 16)
        self.assertFalse(any(m.dwFlags & (8 | 16) for m in messages))
        self.d.user.mouse_event.assert_not_called()

    def test_camera_cancel_and_focus_loss_release_right_button(self):
        self.d.user.SetCursorPos.side_effect = self.move_cursor
        for lose_focus in (False, True):
            self.buttons.clear()
            self.d.user.GetForegroundWindow.return_value = self.d.window.hwnd

            def stop(seconds, lose_focus=lose_focus):
                if self.buttons and self.buttons[-1][0] == 8:
                    if lose_focus:
                        self.d.user.GetForegroundWindow.return_value = 77
                    return not lose_focus
                return False

            self.d.cancel.wait.side_effect = stop
            with self.assertRaises(ValueError if lose_focus else InterruptedError):
                self.d.top_down()
            self.assertEqual([f for f, _ in self.buttons][-2:], [8, 16])

    def test_single_wheel_packet_after_hover_and_nudge(self):
        for sign in (-1, 1):
            self.d.menu_tick(normalized((668, 342)), sign)
            self.assertEqual(self.moves[-3:], [(-532, 442), (-531, 442), (-532, 442)])
            self.d.cancel.wait.assert_called_with(0.18)
            self.assertEqual(self.buttons[-1], (0x0800, (-532, 442)))
            data = self.d.user.SendInput.call_args.args[1]._obj.mi.mouseData
            self.assertEqual(ctypes.c_int32(data).value, sign * 120)
            self.d.user.mouse_event.assert_not_called()
        self.assertRaises(ValueError, self.d.menu_tick, normalized((668, 342)), 24)

    def test_no_wheel_on_cursor_drift_or_focus_change(self):
        def drift(seconds):
            if seconds == 0.18:
                self.position = (120, 400)
            return False

        self.d.cancel.wait.side_effect = drift
        with self.assertRaisesRegex(ValueError, "Cursor moved"):
            self.d.menu_tick(normalized((288, 330)), 1)
        self.assertFalse(self.buttons)
        self.d.user.GetForegroundWindow.return_value = 222
        with self.assertRaisesRegex(ValueError, "lost focus"):
            self.d.menu_tick(normalized((288, 330)), 1)
        self.assertFalse(self.buttons)

    def test_cursor_approaches_target_and_reenters_when_already_there(self):
        for name, point in (("Play", PLAY), ("Regular Stages", REGULAR)):
            target = (self.d.box[0] + point[0], self.d.box[1] + point[1])
            self.position = target
            self.d.lobby_click(normalized(point), name)
            self.assertEqual(self.moves[-3:], [target, (target[0] + 1, target[1]), target])
            self.assertEqual(self.buttons[-2:], [(LEFT_DOWN, target), (LEFT_UP, target)])
            self.assertTrue(self.d.last_lobby_click["clicked"])
            self.d.cancel.wait.assert_any_call(0.16)

    def test_drift_while_capturing_hover_cancels_press(self):
        def drift():
            image = self.capture()
            self.position = (0, 0)
            return image

        self.d.capture = drift
        with self.assertRaisesRegex(ValueError, "Cursor moved"):
            self.d.lobby_click(normalized(PLAY), "Play")
        self.assertEqual(self.d.last_lobby_click["screen_actual"], (0, 0))
        self.assertFalse(self.buttons)

    def test_overlay_stops_before_mouse_down(self):
        self.d.user.GetAncestor.return_value = 999
        with self.assertRaisesRegex(ValueError, "Another window"):
            self.d.lobby_click(normalized(PLAY), "Play")
        self.assertFalse(self.buttons)

    def test_stop_while_held_always_releases(self):
        self.d.cancel.wait.side_effect = lambda seconds: bool(self.buttons)
        with self.assertRaises(InterruptedError):
            self.d.lobby_click(normalized(PLAY), "Play")
        self.assertEqual([flags for flags, _ in self.buttons], [LEFT_DOWN, LEFT_UP])

    def test_windows_input_error_never_counts_as_click(self):
        self.d.user.SendInput.side_effect = None
        self.d.user.SendInput.return_value = 0
        with (
            patch("ctypes.get_last_error", return_value=5, create=True),
            self.assertRaisesRegex(OSError, "Windows rejected"),
        ):
            self.d.lobby_click(normalized(PLAY), "Play")
        self.assertFalse(self.d.last_lobby_click["clicked"])

    def test_click_uses_relative_movement_on_other_buttons(self):
        def move(x, y):
            self.position = (x, y)
            return True

        self.d.user.SetCursorPos.side_effect = move
        self.d.click((0.5, 0.5))
        self.assertEqual(self.moves, [(-799, 400), (-800, 400)])
        self.assertEqual(self.buttons, [(LEFT_DOWN, (-800, 400)), (LEFT_UP, (-800, 400))])

    def test_hover_change_alone_cannot_confirm_play(self):
        self.d.fit = MagicMock()
        self.d.walk = MagicMock()
        with tempfile.TemporaryDirectory() as folder:
            run = Run(SimpleNamespace(root=Path(folder)), "Magic Town", self.d.cancel)
            reader = MagicMock(return_value=[Word("Play", 0.1, 0.49)])
            with (
                patch("aa_cli.gameplay.live.Desktop", return_value=self.d),
                patch("aa_cli.gameplay.live.Reader", return_value=reader),
                self.assertLogs(level="ERROR"),
            ):
                run.worker()
            self.assertIn("stage chooser could not be confirmed", run.message)
            self.assertEqual(self.buttons, [(LEFT_DOWN, (-1114, 397)), (LEFT_UP, (-1114, 397))] * 3)
            self.d.walk.assert_not_called()
            (report,) = (Path(folder) / "captures").glob("*.json")
            self.assertGreater(json.loads(report.read_text())["hover_changed_percent"], 0)

    def test_checkplay_makes_one_click_reports_the_observed_transition(self):
        self.d.fit = MagicMock()
        self.d.walk = MagicMock()
        with tempfile.TemporaryDirectory() as folder:
            run = Run(SimpleNamespace(root=Path(folder)), "Play button", self.d.cancel, "checkplay")
            reader = MagicMock(
                side_effect=[[Word("Play", 0.1, 0.49)], [Word("Regular Stages", 0.67, 0.54)]]
            )
            with (
                patch("aa_cli.gameplay.live.Desktop", return_value=self.d),
                patch("aa_cli.gameplay.live.Reader", return_value=reader),
            ):
                run.worker()
            self.assertIn("Stage chooser detected", run.message)
            self.assertEqual(len(self.buttons), 2)
            self.d.walk.assert_not_called()
            self.d.fit.assert_called_once()
            (report,) = (Path(folder) / "captures").glob("*.json")
            data = json.loads(report.read_text())
            self.assertEqual(data["screen_actual"], [-1114, 397])
            self.assertGreater(data["hover_changed_percent"], 0)
            with Image.open(report.with_suffix(".png")) as image:
                self.assertEqual(image.size, (2400, 632))
