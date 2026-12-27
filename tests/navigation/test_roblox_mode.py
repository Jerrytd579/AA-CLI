"""Keep an optional walk from ending the match or clicking a different setting."""

from threading import Event
from unittest import TestCase
from unittest.mock import Mock, patch

from aa_cli.gameplay.live import Run
from aa_cli.navigation import roblox_mode as movement
from tests.support.screens import game, prompt


class MovementTests(TestCase):
    def setUp(self):
        self.run_aa = Run(None, "Summer Hunt", Event())
        self.run_aa.desktop = Mock()
        self.run_aa.reader = Mock()
        self.run_aa.note = Mock()
        self.run_aa.wait = Mock()

    def test_clipped_label_and_one_stale_frame_on_the_way_back(self):
        run = self.run_aa
        run.keyboard_pending = True
        run.desktop.capture.side_effect = ["lickomov", "lickomov", "Keyboard + Mouse", "Default Keyboard"]
        run.reader.line.side_effect = lambda frame, box, threshold: (
            "Movement Mode" if box[0] == 15 else frame
        )
        movement._select_mode(run, 307, False)
        self.assertEqual(run.desktop.confirmed_click.call_count, 2)
        self.assertFalse(run.keyboard_pending)

    def test_row_must_still_show_the_same_setting_at_click_time(self):
        run = self.run_aa
        run.desktop.capture.return_value = "Movement Mode"
        run.reader.line.side_effect = lambda frame, box, threshold: (
            frame if box[0] == 15 else "Keyboard + Mouse"
        )
        run.desktop.confirmed_click.side_effect = lambda point, verify: verify("Camera Mode")
        with self.assertRaises(movement.MovementUnavailable):
            movement._select_mode(run, 307, True)
        self.assertFalse(run.keyboard_pending)

    def test_unreadable_mode_reopens_once_and_withholds_movement(self):
        run = self.run_aa
        run.desktop.capture.return_value = prompt()
        error = movement.MovementUnavailable("Movement Mode row not found")
        with patch.object(movement, "movement_mode", side_effect=error) as switch:
            run.walk_to_road(prompt(), (0.68, 0.35), 180)
        self.assertEqual([c.args[1] for c in switch.call_args_list], [True, False, False])
        run.desktop.walk.assert_not_called()
        run.desktop.walk_to.assert_not_called()
        run.reset_match()
        self.assertTrue(run.keyboard_pending)

    def test_ballot_disappears_while_settings_are_open(self):
        run = self.run_aa
        run.desktop.capture.return_value = game()
        run.check_match_end = Mock()

        def switch(worker, click):
            worker.keyboard_pending = click

        with patch.object(movement, "movement_mode", side_effect=switch) as menu:
            run.walk_to_road(prompt(), (0.68, 0.35), 180)
        self.assertEqual(menu.call_count, 2)
        run.desktop.walk_to.assert_not_called()
        run.desktop.walk.assert_not_called()
        self.assertFalse(run.keyboard_pending)

    def test_stop_and_window_errors_are_not_swallowed(self):
        run = self.run_aa
        with patch.object(movement, "movement_mode", side_effect=InterruptedError):
            with self.assertRaises(InterruptedError):
                movement.restore_keyboard(run)
        run.cancel.set()
        with patch.object(movement, "movement_mode") as menu:
            self.assertFalse(movement.restore_keyboard(run))
            menu.assert_not_called()
