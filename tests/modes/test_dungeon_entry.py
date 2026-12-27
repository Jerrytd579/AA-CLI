"""Exercise the Dungeon worker from the first picture after a restart."""

from threading import Event
from unittest import TestCase
from unittest.mock import Mock, patch

from aa_cli.config.commands import RunOptions
from aa_cli.config.fixed import normalized
from aa_cli.gameplay.live import Run
from aa_cli.modes.dungeon import run as dungeon
from aa_cli.vision.reading import Reader, Word
from tests.support.files import REPORTS, gameplay_image
from tests.support.screens import game


class DungeonEntry(TestCase):
    def setUp(self):
        self.run_aa = Run(None, "Dungeon", Event(), "repeat", options=RunOptions(key_limit=0))
        self.run_aa.desktop = Mock()
        self.run_aa.reader = Mock()
        self.run_aa.wait = Mock()
        self.run_aa.note = Mock()

    def test_menu_wins_over_wave_and_key_limit_still_applies(self):
        run = self.run_aa
        frame = game()
        frame.paste("lime", (330, 372, 471, 403))
        run.desktop.capture.side_effect = [frame, frame]
        run.reader.line.side_effect = lambda image, box, score: {
            (84, 122, 378, 184): "Dungeon Run",
            (313, 370, 489, 406): "Enter Dungeon",
        }.get(box, "")
        run.reader.return_value = [Word("Dungeon Room (Depth 20)", 0.5, 0.05)]
        with (
            patch.object(dungeon, "field_wave", return_value=True),
            self.assertRaisesRegex(ValueError, "key limit"),
        ):
            dungeon.enter_room(run, False)
        self.assertEqual(run.dungeon_keys_used, 0)
        run.desktop.confirmed_click.assert_not_called()

    def test_uninterrupted_field_can_still_attach_after_a_transient_frame(self):
        run = self.run_aa
        first, moving, clear = game(), game(), game()
        run.desktop.capture.side_effect = [first, moving, clear, clear]
        run.reader.line.side_effect = lambda f, box, score: (
            "Open Chests" if f is moving and box == (84, 122, 378, 184) else ""
        )
        run.reader.return_value = [Word("Dungeon Room (Depth 6)", 0.5, 0.05)]
        with patch.object(dungeon, "field_wave", return_value=True):
            dungeon.enter_room(run, False)
        self.assertIs(run.frame, clear)
        self.assertEqual(run.desktop.capture.call_count, 4)
        run.desktop.confirmed_click.assert_not_called()

    def test_leave_prompt_without_verified_counts_must_cancel(self):
        run = self.run_aa
        frame = game()
        frame.paste("lime", (249, 326, 394, 362))
        run.desktop.capture.side_effect = [frame]
        run.reader.line.side_effect = lambda image, box, score: {
            (84, 122, 378, 184): "Dungeon Run",
            (272, 237, 521, 279): "Leave Dungeon?",
            (265, 326, 375, 361): "Finish",
            (155, 15, 650, 50): "Dungeon Room (Depth 20)",
        }.get(box, "")
        run.desktop.confirmed_click.side_effect = InterruptedError
        with self.assertRaises(InterruptedError):
            dungeon.enter_room(run, False)
        point, verify = run.desktop.confirmed_click.call_args.args
        self.assertEqual(point, normalized((480, 344)))
        self.assertTrue(verify(frame))
        self.assertFalse(verify(game()))

    def test_saved_transitions_keep_the_old_wave_behind_the_dialog(self):
        run = self.run_aa
        run.reader = Reader()
        # The archived full frames include the old hotbar and Wave 15.
        # Stop at the first verified action so no live desktop is needed.
        for stamp, point in (
            ("1797989516224038200", (336, 450)),  # money drop
            ("1797989518207232300", (336, 450)),  # large rare chest drop
            ("1797992032333757100", (553, 407)),  # depth 10, preserve
            ("1797995268851072300", (583, 335)),  # shop
            ("1797995711857837500", (464, 411)),  # shrine
            ("1797999283054346200", (583, 319)),  # two rare, seven regular
            ("1797999360910518700", (553, 407)),  # zero of both
            ("1797999435949479200", (480, 344)),  # cancel unverified Finish
        ):
            with self.subTest(stamp=stamp), gameplay_image(REPORTS / f"d38-{stamp}.png") as frame:
                run.desktop.capture.side_effect = [frame, frame]
                run.desktop.confirmed_click.side_effect = InterruptedError
                with self.assertRaises(InterruptedError):
                    dungeon.enter_room(run, False)
                target, verify = run.desktop.confirmed_click.call_args.args
                self.assertEqual(target, normalized(point))
                self.assertTrue(verify(frame))
        self.assertEqual(run.dungeon_keys_used, 0)
