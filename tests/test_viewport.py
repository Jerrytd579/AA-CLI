"""Exercise client scaling and physical cursor coordinates without OS input."""

import unittest
from types import SimpleNamespace
from unittest.mock import patch

import test_lobby_input
from PIL import Image, ImageDraw
from test_compact_hud import compact
from test_match_start import Lines, action_rows, prompt
from test_order import Drawer
from test_window_recovery import Machine

from aa_cli.vision.ballot import ballot
from aa_cli.desktop.driver import DockLink, LEFT_DOWN, LEFT_UP, WHEEL, WindowChanged
from aa_cli.vision.field import Word
from aa_cli.config.fixed import PLAY, REGULAR, SIZE, normalized
from aa_cli.gameplay.live import Run
from aa_cli.vision.match_hud import CompactHUD
from aa_cli.gameplay.overview import auto_state, rows
from aa_cli.navigation.spawn import fast_panel, spawn_button
from aa_cli.desktop.viewport import analysis_frame, choose_size, describe, pixels, screen_point


def sized(frame, size):
    return frame.resize(size, Image.Resampling.LANCZOS)


class Laptop(unittest.TestCase):
    def setUp(self):
        self.m = m = Machine()
        self.d = m.d
        m.on_frame = lambda: sized(m.frame, m.box[2:])
        self.enterContext(patch("aa_cli.desktop.driver.ImageGrab.grab", side_effect=m.capture))
        for module in ('gameplay.live', 'desktop.driver'):
            self.enterContext(patch(f"aa_cli.{module}.time", SimpleNamespace(monotonic=lambda: m.time)))

    def start(self, size, origin=(40, 70)):
        self.m.box = self.d.box = origin + size

    def link(self):
        self.start((800,600))
        self.d.dock = link = DockLink(123)
        link.target = self.d.window, self.m.box
        return link

    def test_docked_handoff_during_gameplay(self):
        link = self.link()
        m = self.m
        m.run.navigating = False
        m.foreground = link.host
        m.box = (-1875,-230,1204,903)
        def settle():
            self.assertFalse(self.m.grabs)
            self.assertFalse(link.lock.locked())
            if m.time > .1:
                link.target = self.d.window, m.box
                link.pending = False
                m.foreground = self.d.window.hwnd
        m.on_tick = settle
        self.assertEqual(self.d.capture().size, SIZE)
        self.assertEqual(m.grabs, [(-1875,-230,-671,673)])
        self.assertEqual(self.d.box, m.box)
        self.d.fit()
        m.ui.SetWindowPos.assert_not_called()
        m.ui.SetForegroundWindow.assert_not_called()
        m.ui.SendInput.assert_not_called()

    def test_docked_capture_rejects_pixels_from_mid_frame_resize(self):
        link = self.link()
        m = self.m
        def resize():
            self.assertTrue(link.lock.locked())
            m.box = (2800,200,800,600)
            m.on_frame = lambda: sized(m.frame,m.box[2:])
            return Image.new("RGB",SIZE,"red")
        def update():
            link.target = self.d.window, m.box
            link.pending = False
        m.on_frame, m.on_tick = resize, update
        self.assertEqual(self.d.capture().getpixel((20,20)), m.frame.getpixel((20,20)))
        self.assertEqual(m.grabs, [(40,70,840,670), (2800,200,3600,800)])
        m.ui.SendInput.assert_not_called()

    def test_docked_foreign_focus_and_f8(self):
        link = self.link()
        self.m.foreground = 55
        with self.assertRaises(WindowChanged):
            self.d.capture()
        self.m.foreground = link.host
        self.m.on_tick = self.m.set
        with self.assertRaises(InterruptedError):
            self.d.capture()
        self.assertLess(self.m.time,.1)
        self.assertFalse(self.m.grabs)
        self.m.ui.SetForegroundWindow.assert_not_called()

    def test_fast_capture_and_driver_fallback(self):
        from unittest.mock import Mock
        self.link()
        self.d.client_pixels = fast = Mock()
        fast.grab.side_effect = [self.m.frame,OSError("display changed")]
        self.assertEqual(self.d.capture().size,SIZE)
        self.assertFalse(self.m.grabs)
        self.d.capture()
        self.assertIsNone(self.d.client_pixels)
        self.assertEqual(self.m.grabs,[(40,70,840,670)])

    def clamp(self, minimum):
        m = self.m

        def pos(hwnd, other, x, y, w, h, flags):
            return m.position(hwnd, other, x, y, max(w, minimum[0] + 16), max(h, minimum[1] + 39), flags)

        m.ui.SetWindowPos.side_effect = pos

    def work(self, left, top, right, bottom):
        def monitor(handle, info):
            area = info._obj.work
            area.left, area.top, area.right, area.bottom = left, top, right, bottom
            return True

        self.m.ui.GetMonitorInfoW.side_effect = monitor

    def test_native_and_larger_clients_do_not_resize(self):
        for size in (SIZE, (960, 720), (1000, 750), (1024, 768), (1148, 861), (1200, 900), (1280, 960)):
            with self.subTest(size=size):
                self.start(size)
                self.d.fit()
                self.assertEqual(self.d.box[2:], size)
                self.assertEqual(self.d.capture().size, SIZE)
                self.assertEqual(self.m.grabs[-1], (40, 70, 40 + size[0], 70 + size[1]))
        self.m.ui.SetWindowPos.assert_not_called()

    def test_starts_wide_and_preserves_height(self):
        self.start((1280, 720))
        self.d.fit()
        self.assertEqual(self.d.box, (40, 70, 960, 720))
        self.assertEqual(self.d.capture().size, SIZE)

    def test_actual_minimum_on_one_axis_changes_other_axis(self):
        for minimum, want in [
            ((1000, 600), (1000, 750)),
            ((800, 768), (1024, 768)),
            ((1001, 644), (1004, 753)),
            ((1200, 900), (1200, 900)),
        ]:
            with self.subTest(minimum=minimum):
                self.d.fitted_size = None
                self.start((1240, 690))
                self.clamp(minimum)
                self.d.fit()
                self.assertEqual(self.d.box[2:], want)
                self.d.guard()
                self.assertEqual(self.d.capture().size, SIZE)
                self.assertLessEqual(self.m.time, 2.5)

    def test_window_ignores_setwindowpos(self):
        self.start((1038, 700))
        self.m.ui.SetWindowPos.side_effect = None
        self.m.ui.SetWindowPos.return_value = True
        self.d.fit()
        self.assertEqual(self.d.box, (40, 70, 1038, 700))
        self.assertEqual(self.m.ui.SetWindowPos.call_count, 2)
        self.assertEqual(self.d.capture().size, SIZE)

    def test_no_fallback_for_obscured_client(self):
        self.start((1038, 700), origin=(1200, 75))
        self.m.ui.SetWindowPos.side_effect = None
        self.m.ui.SetWindowPos.return_value = True
        with self.assertRaisesRegex(ValueError, "windowed mode"):
            self.d.fit()
        self.m.ui.SendInput.assert_not_called()

    def test_short_laptop_clamped_width(self):
        self.work(0, 0, 1366, 728)
        self.start((1100, 669), origin=(250, 50))
        self.clamp((1024, 654))
        self.d.fit()
        x, y, w, h = self.d.box
        self.assertEqual((w, h), (1024, 687))
        self.assertLessEqual(x + w, 1366)
        self.assertLessEqual(y + h, 728)
        self.assertEqual(self.d.capture().size, SIZE)
        self.assertIn("alternate aspect", describe(self.d.box))

    def test_monitor_to_left_keeps_physical_origin(self):
        self.work(-1600, -90, 0, 910)
        self.start((1200, 900), (-1100, 90))
        self.d.fit()
        left, top, w, h = self.d.box
        self.assertLessEqual(left + w, 0)
        self.assertLessEqual(top + h, 910)
        self.assertEqual((w, h), (1200, 900))
        self.assertEqual(screen_point(normalized(REGULAR), self.d.box), (left + 795, top + 488))
        self.d.guard()

    def test_cannot_fit_minimum_never_clicks_or_walks(self):
        self.work(0, 0, 1366, 728)
        self.start((1130, 750))
        self.clamp((1000, 750))
        with self.assertRaisesRegex(ValueError, "1000 × 750.*1350 × 689"):
            self.d.fit()
        self.m.ui.SendInput.assert_not_called()
        self.assertLess(self.m.time, 1)

    def test_f8_during_fit(self):
        self.start((1250, 690))
        self.m.on_tick = self.m.set
        with self.assertRaises(InterruptedError):
            self.d.fit()
        self.m.ui.SendInput.assert_not_called()
        self.m.ui.SetWindowPos.assert_called_once()

    def test_capture_rejects_partial_images(self):
        self.start((1000, 750))
        self.m.on_frame = lambda: self.m.frame
        with self.assertRaisesRegex(WindowChanged, "capture"):
            self.d.capture()

    def test_after_teleport_recover_preferred_size_and_refresh_twice(self):
        self.start((1000, 750))
        self.d.fit()
        self.m.box = (20, 60, 1280, 719)
        self.m.run.read()
        self.assertEqual(self.d.box, (20, 60, 1000, 750))
        self.assertEqual(self.m.run.frame.size, SIZE)
        self.assertEqual(self.m.run.window_resumes, 1)
        self.assertEqual(self.m.grabs, [(20, 60, 1020, 810)] * 2)
        self.assertIn("1000 × 750", self.m.run.window_description())

    def test_after_teleport_new_minimum_and_fade(self):
        self.start((1000, 750))
        self.d.fit()
        self.m.box = (40, 70, 1200, 812)
        self.clamp((1200, 800))
        m = self.m
        m.on_frame = lambda: Image.new("RGB", m.box[2:]) if len(m.grabs) <= 2 else sized(m.frame, m.box[2:])
        m.run.read()
        self.assertEqual(self.d.box[2:], (1200, 900))
        self.assertEqual(m.run.frame.size, SIZE)
        self.assertEqual(m.run.transitions, 1)
        self.assertEqual(len(m.grabs), 4)
        self.assertEqual(m.run.window_events[-1]["recovered_box"], self.d.box)
        m.ui.SendInput.assert_not_called()

    def test_scaled_walk_releases_keys_on_change(self):
        self.start((1024, 768))
        self.d.fit()

        def move():
            if self.m.time >= 0.36:
                self.m.box = (40, 70, 1100, 790)

        self.m.on_tick = move
        frames = []
        with self.assertRaises(WindowChanged):
            self.d.walk("WD", 1.2, lead=0.3, stop_when=lambda f: frames.append(f.size))
        self.assertFalse(self.m.held)
        self.assertEqual(frames, [SIZE])

    def test_resizing_midwave_rejects_stale_site(self):
        self.start((1000, 750))
        self.d.fit()
        self.m.run.navigating = False
        self.m.box = (20, 60, 1100, 825)
        with self.assertRaises(WindowChanged):
            self.m.run.read()
        self.m.ui.SendInput.assert_not_called()
        self.m.ui.SetWindowPos.assert_not_called()


class ScaledClicks(unittest.TestCase):
    def setUp(self):
        # Keep the low-level simulated Windows cursor from the input tests.
        self.os = machine = test_lobby_input.LobbyInput()
        machine.setUp()
        self.d = d = machine.d
        d.box = (-1320, 60, 1200, 900)
        d.user.SetCursorPos.side_effect = machine.move_cursor

        def capture():
            f = Image.new("RGB", SIZE, "#374661")
            if machine.position == (-1191, 506):
                ImageDraw.Draw(f).rectangle((64, 281, 108, 313), fill="white")
            return f

        d.capture = capture

    def test_play_and_regular_target_physical_pixels(self):
        for point, target in [(PLAY, (-1191, 506)), (REGULAR, (-525, 548))]:
            self.d.lobby_click(normalized(point), "Play" if point == PLAY else "Regular Stages")
            self.assertEqual(self.os.buttons[-2:], [(LEFT_DOWN, target), (LEFT_UP, target)])
            trace = self.d.last_lobby_click
            self.assertEqual(trace["screen_target"], target)
            self.assertEqual(trace["analysis_target"], point)
            self.assertEqual(trace["client_target"], (target[0] + 1320, target[1] - 60))
            if point == PLAY:
                self.assertGreater(trace["hover_changed_percent"], 40)

    def test_report_draws_target_in_reference_space(self):
        self.d.lobby_click(normalized(PLAY), "Play")
        r = Run(None, "test", self.d.cancel)
        r.desktop = self.d
        r.frame = self.d.capture()
        with patch("aa_cli.gameplay.live.diagnostic", return_value="ok") as save:
            r.click_report("check")
        canvas = save.call_args.args[1]
        self.assertEqual(canvas.size, (2400, 632))
        self.assertEqual(canvas.getpixel((86 - 35, 32 + 297 - 18)), (255, 255, 0))
        self.assertEqual(save.call_args.args[3]["client_target"], (129, 446))

    def test_menu_wheel_and_hover_guard(self):
        self.d.menu_tick(normalized((668, 342)), -1)
        self.assertEqual(self.os.buttons[-1], (WHEEL, (-318, 573)))
        last = len(self.os.buttons)
        self.assertFalse(self.d.confirmed_click(normalized((624, 217)), lambda _: False))
        self.assertEqual(len(self.os.buttons), last)
        self.assertTrue(self.d.confirmed_click(normalized((624, 217)), lambda f: f.size == SIZE))
        self.assertEqual(self.os.buttons[-1], (LEFT_UP, (-384, 386)))
        restored = self.d.anchor()
        self.assertEqual(self.d.aim(restored), (-384, 386))

    def test_recovery_from_real_cursor_uses_the_scaling_in_both_directions(self):
        # A skip vote briefly takes the cursor away from the placement preview.
        for size in [(1000, 750), (1024, 768), (1200, 900), (1060, 682)]:
            with self.subTest(size=size):
                self.d.box = (-1320, 60, *size)
                self.os.position = (-693, 599)
                previous = self.d.anchor()
                self.d.aim(normalized((353, 104)))
                self.d.aim(previous)
                self.assertEqual(self.os.position, (-693, 599))

    def test_out_of_range_never_moves(self):
        with self.assertRaises(ValueError):
            self.d.aim((1.1, 0.4))
        self.assertFalse(self.os.moves)
        self.assertEqual(pixels((1, 1), (1280, 960)), (1279, 959))


class LargerReaders(unittest.TestCase):
    def test_scaled_votes_settings_and_prices(self):
        reader = Lines()
        costs = [2000, 1400, 1000, 800, 550]
        for size in [(1000, 750), (1024, 768), (1200, 900), (1280, 960)]:
            with self.subTest(size=size):

                def read(f, size=size):
                    return analysis_frame(sized(f, size))

                start = ballot(read(prompt()), reader)
                self.assertEqual(start[0], "start")
                panel = read(action_rows())
                spawn = spawn_button(fast_panel(panel, reader), panel)
                self.assertAlmostEqual(spawn[0], 0.655, delta=0.003)
                money, slots = CompactHUD().read(read(compact(costs)), [Word("7650Y", 0.51, 0.83)], reader)
                self.assertEqual(money, 7650)
                self.assertEqual([c.cost for c in slots], costs)
                drawer = Drawer(False)
                drawer.opened = True
                self.assertEqual(len(rows(read(drawer.capture()))), 4)

    def test_enlarged_label_still_requires_consistent_state(self):
        drawer = Drawer(False)
        drawer.opened = True
        f = drawer.capture()

        # overview_visible requires a reader with a real line method
        class Reader:
            def __init__(self, answers):
                self.answers = iter(answers)

            def line(self, f, box, threshold):
                return "Unit Overview" if box[0] == 550 else next(self.answers)

        def run(answers):
            return auto_state(f, Reader(answers))

        on, off = "Auto Upg Active", "Auto Upg Inactive"
        self.assertTrue(run(["", on, "", "", on, on]))
        self.assertIsNone(run(["", on, "", "", off, on]))
        self.assertIsNone(run(["", on, "", "", "", ""]))

    def test_sizing_honors_bounds(self):
        self.assertEqual(choose_size((901, 680), (1300, 730), minimum=(901, 680)), (908, 681))
        self.assertEqual(choose_size((1920, 1080), (1550, 950)), (1200, 900))
        self.assertEqual(choose_size((1280, 960), (1350, 970)), (1280, 960))
        with self.assertRaisesRegex(ValueError, "client pixels"):
            choose_size((1600, 900), (1180, 580))
