"""Drive real input decisions using the simulated Windows pointer on a left-hand monitor."""

from unittest.mock import Mock

from aa_cli.config.fixed import PLAY, normalized
from aa_cli.desktop.control import InputControl
from aa_cli.desktop.driver import LEFT_DOWN, LEFT_UP, RIGHT_DOWN, RIGHT_UP, WHEEL, DockLink
from tests.support.pointer import CursorCase


class MouseHandoff(CursorCase):
    def setUp(self):
        super().setUp()
        self.d.control = InputControl(self.d.cancel)
        self.d.user.GetAsyncKeyState.return_value = 0
        self.d.user.SetCursorPos.side_effect = self.move_cursor
        self.point = (0.5, 0.5)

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
