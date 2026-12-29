"""Check how the Misty Village route distinguishes the Day stage before launch."""

from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

from PIL import Image

from aa_cli.modes import misty
from aa_cli.vision.field import MatchOver
from aa_cli.vision.reading import Reader
from tests.support.files import REPORTS


class MistyTests(TestCase):
    def test_day_route_captures(self):
        root = REPORTS
        r = Reader()
        for name, detector, expected in (
            ("event", lambda f, _: misty.event_direction(f), "WD"),
            ("stages", misty.stage_menu, True),
            ("day", misty.selector, "daystage"),
            ("mode", misty.mode_dialog, True),
            ("mode", misty.village_prompt, True),
            ("open", misty.portal_mode, "daystage"),
            ("host", misty.host_mode, "daystage"),
        ):
            path = root / f"misty-{name}.png"
            if not path.exists():
                self.skipTest("Local Day route captures unavailable")
            with Image.open(path) as frame:
                self.assertEqual(detector(frame, r), expected, name)
        with Image.open(root / "misty-field.png") as frame:
            run = SimpleNamespace(reader=r, level="Misty Village Night Stage")
            self.assertFalse(misty.in_stage(run, frame, []))
            run.level = "Misty Village Day Stage"
            self.assertTrue(misty.in_stage(run, frame, []))

    def test_default_heading_walk_only(self):
        from unittest.mock import ANY, call

        root = REPORTS
        if not all((root / f"misty-{name}.png").exists() for name in ("base", "stages")):
            self.skipTest("Local Misty teleport frames unavailable")
        run = Mock()
        run.reader = Reader()
        with Image.open(root / "misty-base.png") as spawn, Image.open(root / "misty-stages.png") as menu:
            run.desktop.capture.side_effect = [spawn, spawn, menu]
            misty.approach_event(run)
            self.assertEqual(
                run.desktop.method_calls,
                [
                    call.capture(),
                    call.walk("SD", 1.8, stop_when=ANY, next_leg=ANY),
                    call.capture(),
                    call.walk("D", 0.95, stop_when=ANY, next_leg=None),
                    call.capture(),
                ],
            )
            run.desktop.reset_mock()
            run.desktop.capture.side_effect = [spawn, menu]
            misty.approach_event(run)
            run.desktop.walk.assert_called_once_with("SD", 1.8, stop_when=ANY, next_leg=ANY)
            # The same decisions on a driver which can turn without releasing.
            # Both saved frames come from the actual Misty event entrance.
            options = run.desktop.walk.call_args.kwargs
            self.assertFalse(options["stop_when"](spawn))
            self.assertTrue(options["stop_when"](menu))
            self.assertIsNone(options["next_leg"](menu, 1.8))
            self.assertEqual(options["next_leg"](spawn, 1.8), ("D", 0.95, 0))
            self.assertIsNone(options["next_leg"](spawn, 0.95))

    def test_wrong_stage_never_launches(self):
        run = Mock(level="Misty Village Day Stage")
        with self.assertRaises(ValueError):
            misty.launch(run, "nightstage")
        run.desktop.confirmed_click.assert_not_called()

    def test_repeat_only(self):
        for mode, expected in (("play", 1), ("repeat", 2)):
            run = Mock(mode=mode, completed=0, recording=None)
            run.play_field.side_effect = [MatchOver("Victory"), "stop"]
            with (
                patch("aa_cli.modes.misty.enter") as enter,
                patch("aa_cli.navigation.results.return_lobby") as lobby,
            ):
                misty.farm(run)
                self.assertEqual(enter.call_count, expected)
                lobby.assert_called_once()
                self.assertEqual(run.reset_match.call_count, expected - 1)
