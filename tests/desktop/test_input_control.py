"""Drive real input decisions using the simulated Windows pointer on a left-hand monitor."""

from unittest.mock import Mock, patch

from aa_cli.config.fixed import PLAY, normalized
from aa_cli.desktop.control import InputControl
from aa_cli.desktop.driver import LEFT_DOWN, LEFT_UP, RIGHT_DOWN, RIGHT_UP, WHEEL, DockLink
from tests.support.pointer import CursorCase


class MouseHandoff(CursorCase):
    def setUp(self):
        super().setUp()
        self.d.control = InputControl(self.d.cancel)
        self.d.user.SetCursorPos.side_effect = self.move_cursor
        self.point = (0.5, 0.5)

    def test_mouse_wait_preserves_search_time_but_not_game_time(self):
        from aa_cli.desktop.control import active_time

        run = Mock(control=self.d.control)
        run.clock.return_value = 125.0
        self.d.control.idle = 110.0
        self.assertEqual(active_time(run), 15)
        self.assertEqual(active_time(run, 132.0), 22)
        self.assertEqual(run.clock(), 125)

    def test_f7_quick_tap_and_hold_toggle_only_once(self):
        from aa_cli.desktop.hotkey import press

        held = False
        toggles = []
        for tick, state in enumerate([0x8001, 0x8000, 0x8001, 0, 1, 0]):
            if press(state, held):
                toggles.append(tick)
            held = bool(state & 0x8000)
        self.assertEqual(toggles, [0, 4])

    def test_pause_during_hover_releases_dock_and_checks_again_before_press(self):
        control = self.d.control
        link = self.d.dock = DockLink(21)
        link.target = self.d.window, self.d.box
        seen = []

        def check(image):
            seen.append(image)
            if len(seen) == 1:
                control.pause()
                return True
            return False

        def resume(delay):
            if delay == 0.05:
                self.assertFalse(link.lock.locked())
                self.assertFalse(self.buttons)
                self.position = (-840, 455)
                control.pause()
            return False

        self.d.cancel.wait.side_effect = resume
        self.assertFalse(self.d.confirmed_click(self.point, check))
        self.assertEqual(len(seen), 2)
        self.assertFalse(self.buttons)
        self.assertEqual(self.d.control.recoveries, 0)

    def test_pause_during_camera_releases_right_button(self):
        def pause(delay):
            if self.buttons and self.buttons[-1][0] == RIGHT_DOWN:
                self.d.control.pause(True)
            return False

        self.d.cancel.wait.side_effect = pause
        self.assertFalse(self.d.top_down())
        self.assertEqual([flag for flag, _ in self.buttons[-2:]], [RIGHT_DOWN, RIGHT_UP])
        self.assertTrue(self.d.control.paused)

    def test_diagonal_walk_releases_keys_when_paused(self):
        from tests.support.windows import Machine

        m = Machine()
        m.d.control = m.run.control
        m.on_tick = lambda: m.run.control.pause(True)
        with patch("aa_cli.desktop.driver.time.monotonic", side_effect=lambda: m.time):
            m.d.walk("WD", 3)
        self.assertFalse(m.held)
        self.assertTrue(m.run.control.paused)
        self.assertLess(m.time, 0.1)

    def test_f8_while_paused_cancels_without_recapturing(self):
        self.d.control.pause()
        self.d.cancel.wait.return_value = True
        with self.assertRaises(InterruptedError):
            self.d.click(self.point)
        self.assertFalse(self.buttons)
        self.d.user.SetCursorPos.assert_not_called()

    def test_foreign_foreground_after_pause_waits_without_stealing_focus(self):
        control = self.d.control
        control.pause()
        samples = 0

        def change(delay):
            nonlocal samples
            if delay == 0.05:
                control.pause()
                self.d.user.GetForegroundWindow.return_value = 73
            elif delay == 0.04:
                samples += 1
                self.assertFalse(self.buttons)
                if samples >= 8:
                    self.d.user.GetForegroundWindow.return_value = self.d.window.hwnd
            return False

        self.d.cancel.wait.side_effect = change
        self.d.click(self.point)
        self.assertGreaterEqual(samples, 13)
        self.d.user.SetForegroundWindow.assert_not_called()
        self.assertEqual(len(self.buttons), 2)

    def drift_once(self, delay):
        # Reproduce the 43 by 32 pixel displacement recorded while selecting
        # a Summer Hunt unit. The bad destination must never get a press.
        if delay == 0.024 and not self.d.control.recoveries:
            self.position = (-757, 432)
        return False

    def test_resume_once_at_original_point_for_each_button(self):
        for name, flags in [("click", [LEFT_DOWN, LEFT_UP]), ("walk_to", [RIGHT_DOWN, RIGHT_UP])]:
            with self.subTest(name=name):
                self.buttons.clear()
                self.d.control = InputControl(self.d.cancel)
                self.d.cancel.wait.side_effect = self.drift_once
                getattr(self.d, name)(self.point)
                self.assertEqual(self.buttons, [(flag, (-800, 400)) for flag in flags])
                self.assertEqual(self.d.control.recoveries, 1)

    def test_right_click_requires_a_fresh_verified_target(self):
        self.assertFalse(self.d.confirmed_click(self.point, lambda frame: False, right=True))
        self.assertFalse(self.buttons)
        self.assertTrue(self.d.confirmed_click(self.point, lambda frame: True, right=True))
        self.assertEqual(self.buttons, [(RIGHT_DOWN, (-800, 400)), (RIGHT_UP, (-800, 400))])

    def test_drift_during_read_checks_the_new_hover_and_withholds_a_vanished_target(self):
        seen = []

        def vote(frame):
            seen.append(self.position)
            if len(seen) == 1:
                self.position = (-757, 432)
                return True
            return False

        self.assertFalse(self.d.confirmed_click(self.point, vote))
        self.assertEqual(seen, [(-800, 400)] * 2)
        self.assertFalse(self.buttons)

    def test_releases_dock_waits_out_drag_then_recomputes_after_display_move(self):
        link = self.d.dock = DockLink(21)
        link.target = self.d.window, self.d.box
        samples = 0

        def drag(delay):
            nonlocal samples
            if delay == 0.04:
                self.assertFalse(link.lock.locked())
                self.assertFalse(self.buttons)
                samples += 1
                if samples < 7:
                    self.position = (samples * 20, 185)
                self.d.user.GetAsyncKeyState.return_value = 0x8000 if samples < 10 else 0
                self.d.box = (120, 100, 800, 600)
                link.target = self.d.window, self.d.box
            return self.drift_once(delay)

        self.d.cancel.wait.side_effect = drag
        self.d.click(self.point)
        self.assertGreaterEqual(samples, 15)
        self.assertEqual(self.buttons, [(LEFT_DOWN, (520, 400)), (LEFT_UP, (520, 400))])

    def test_stop_during_pointer_use_sends_nothing(self):
        self.d.cancel.wait.side_effect = lambda dt: dt == 0.04 or self.drift_once(dt)
        with self.assertRaises(InterruptedError):
            self.d.click(self.point)
        self.assertFalse(self.buttons)
        self.assertEqual(self.d.control.waiting, "")

    def test_wheel_resumes_at_the_list_and_verifies_once_quiet(self):
        verify = Mock(return_value=True)
        self.assertTrue(self.d.continue_list(self.point, 1, verify))
        verify.assert_called_once()
        self.assertEqual(self.buttons, [(WHEEL, (-800, 400))])

    def test_repeated_drift_repeats_hover_but_not_the_press(self):
        def disturb(delay):
            if delay == 0.16 and self.d.control.recoveries < 4:
                self.position = (33, 44)
            return False

        self.d.cancel.wait.side_effect = disturb
        self.d.lobby_click(normalized(PLAY), "Play")
        self.assertEqual(self.d.control.recoveries, 4)
        self.assertEqual(self.buttons, [(LEFT_DOWN, (-1114, 397)), (LEFT_UP, (-1114, 397))])

    def test_drift_after_press_is_never_an_excuse_for_a_duplicate(self):
        def released_elsewhere(delay):
            if delay == 0.075:
                self.position = (0, 0)
            return False

        self.d.cancel.wait.side_effect = released_elsewhere
        self.d.click(self.point)
        self.assertEqual([button for button, _ in self.buttons], [LEFT_DOWN, LEFT_UP])
        self.assertFalse(self.d.control.recoveries)

    def test_drag_between_actions_never_gets_moved_to_the_next_tower(self):
        self.d.click(self.point)
        self.buttons.clear()
        self.d.user.SetCursorPos.reset_mock()
        self.position = (-766, 505)
        self.d.user.GetAsyncKeyState.return_value = 0x8000
        samples = 0

        def release(delay):
            nonlocal samples
            if delay == 0.04:
                self.assertFalse(self.buttons)
                self.d.user.SetCursorPos.assert_not_called()
                samples += 1
                if samples == 3:
                    self.d.user.GetAsyncKeyState.return_value = 0
            return False

        self.d.cancel.wait.side_effect = release
        self.d.click((0.25, 0.25))
        self.assertGreaterEqual(samples, 8)
        self.assertEqual(self.buttons, [(LEFT_DOWN, (-1000, 250)), (LEFT_UP, (-1000, 250))])
        self.assertEqual(self.d.control.recoveries, 1)

    def test_movement_between_hovers_yields_once_without_extra_presses(self):
        self.d.aim(self.point)
        self.position = (-770, 420)
        self.d.click((0.3, 0.7))
        self.d.click(self.point)
        self.assertEqual(self.d.control.recoveries, 1)
        self.assertEqual([event for event, _ in self.buttons], [LEFT_DOWN, LEFT_UP] * 2)

    def test_gui_pause_during_press_finishes_the_release_only(self):
        link = self.d.dock = DockLink(21)
        link.target = self.d.window, self.d.box

        def pause(delay):
            if delay == 0.075:
                self.d.user.GetForegroundWindow.return_value = link.host
                self.d.control.pause(True)
            return False

        self.d.cancel.wait.side_effect = pause
        self.assertTrue(self.d.confirmed_click(self.point, lambda f: True))
        self.assertTrue(self.d.control.paused)
        self.assertFalse(link.lock.locked())
        self.assertEqual([event for event, _ in self.buttons], [LEFT_DOWN, LEFT_UP])
        self.d.user.SetForegroundWindow.assert_not_called()
