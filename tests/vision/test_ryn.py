"""Locate bundled reference markers and use them to recover a hidden stage or vote."""

import unittest
from pathlib import Path
from unittest.mock import MagicMock

from PIL import Image

from aa_cli.navigation.journey import enter_match
from aa_cli.navigation.lobby import doorway
from aa_cli.navigation.results import replay_match
from aa_cli.navigation.selector import Target
from aa_cli.vision import ryn
from aa_cli.vision.board import LaneCoverage
from aa_cli.vision.reading import Word


def word(text, x=0.5, y=0.5):
    return Word(text, x, y)


class RynNavigation(unittest.TestCase):
    def test_marker_localization(self):
        assets = Path(ryn.__file__).with_name("ryn_assets")
        for name, (_, box, _) in ryn.MARKERS.items():
            frame = Image.new("L", (800, 600), 192)
            self.assertIsNone(ryn.locate(frame, name))
            with Image.open(assets / (name + ".png")) as patch:
                x, y = round(box[0] * 800) + 8, round(box[1] * 600) + 7
                frame.paste(patch, (x, y))
                found = ryn.locate(frame, name)
                self.assertAlmostEqual(found.x * 800, x + patch.width / 2, delta=1)
                self.assertAlmostEqual(found.y * 600, y + patch.height / 2, delta=1)
                frame.paste(patch, (x, y + patch.height + 3))
                self.assertIsNone(ryn.locate(frame, name))

    def test_route_recovers_when_room_label_is_hidden(self):
        run = MagicMock()
        run.level = "Magic Town Act 2"
        run.read.side_effect = [
            [word("Play", 0.1)],
            [word("Regular Stages")],
            [word("0/4")],
            [word("0/4")],  # still in the hall after the movement unlock delay
            [word("Cancel", 0.5, 0.9), word("Magic Town", 0.76)],
            [word("Select World"), word("Magic Town", 0.76)],
            [word("Select World"), word("Magic Town", 0.76)],
            [word("Magic Town", 0.31), word("Act 2", 0.32)],
            [word("Magic Town", 0.31), word("Act 2", 0.32)],
            [word("Play Here")],
            [word("Start")],
            [word("Wave 1", 0.5, 0.1)],
        ]
        enter_match(run)
        run.desktop.walk.assert_called_once_with("WD", 4.8, stop_when=doorway, lead=0.3)
        self.assertEqual(run.desktop.click.call_count + run.desktop.lobby_click.call_count, 6)
        self.assertEqual(ryn.menu_scroll_hint(Target.parse(run.level), "world"), 2)

    def test_replay_hands_vote_to_setup(self):
        run = MagicMock()
        run.mode = "repeat"
        run.read.side_effect = [
            [word("Victory"), word("Wave 20", 0.5, 0.1)],
            [word("Replay", 0.4), word("Next", 0.8)],
            [],
            [word("Vote Start"), word("Yes", 0.3)],
            [word("Wave 1", 0.5, 0.1)],
        ]
        replay_match(run)
        self.assertEqual([c.args for c in run.desktop.click.call_args_list], [((0.4, 0.5),)])

    def test_second_defender_can_cover_a_new_segment(self):
        points = [(0.20, 0.55), (0.23, 0.55), (0.75, 0.55)]
        planner = LaneCoverage({(x, 30) for x in range(9, 90)}, (100, 60), points)
        first = planner.best(points)
        planner.confirm(first)
        second = planner.best([p for p in points if p != first])
        self.assertGreater(abs(first[0] - second[0]), 0.40)

    def test_missed_play_click_never_turns_camera_or_walks(self):
        run = MagicMock()
        run.level = "Magic Town"
        run.read.return_value = [word("Play", 0.08), word("Areas", 0.9)]
        run.read_region.return_value = []
        run.frame = Image.new("L", (800, 600), 90)
        with self.assertRaisesRegex(ValueError, "No movement"):
            enter_match(run)
        self.assertEqual(
            [c.args[0] for c in run.desktop.lobby_click.call_args_list], [(86 / 800, 297 / 600)] * 3
        )
        run.desktop.orbit.assert_not_called()
        run.desktop.approach.assert_not_called()
        run.desktop.walk.assert_not_called()

    def test_stable_chooser_title_suffices_for_fixed_clicks(self):
        from aa_cli.navigation.lobby import fixed_hall

        run = MagicMock()
        run.read_region.return_value = []
        run.read.side_effect = [[word("Where do you want to play?")]] * 3 + [
            [word("Players: 0/4")],
            [word("Players: 0/4")],
            [word("Select World")],
        ]
        fixed_hall(run, [])
        self.assertEqual(
            [c.args[0] for c in run.desktop.lobby_click.call_args_list],
            [(86 / 800, 297 / 600), (530 / 800, 325 / 600)],
        )
        run.desktop.walk.assert_called_once_with("WD", 4.8, stop_when=doorway, lead=0.3)
        run.desktop.orbit.assert_not_called()

    def test_fit_measures_client_and_accounts_for_scaled_borders(self):
        import threading

        from aa_cli.desktop.driver import Desktop
        from aa_cli.desktop.windows import Window

        d = object.__new__(Desktop)
        d.cancel = threading.Event()
        d.window = Window(3, 1, "RobloxPlayerBeta.exe")
        d.identify = MagicMock(return_value=d.window)
        d.box = (58, 90, 1024, 700)
        d.bounds = MagicMock(side_effect=[d.box, d.box, (58, 90, 800, 600)])
        d.user = MagicMock()
        d.user.GetForegroundWindow.return_value = d.window.hwnd
        d.user.IsIconic.return_value = False
        d.window_pid = lambda hwnd: d.window.pid
        d.user.IsZoomed.return_value = False

        def monitor(_, ptr):
            ptr._obj.work.right = 1920
            ptr._obj.work.bottom = 1040
            return True

        def rect(_, ptr):
            ptr._obj.left, ptr._obj.top = 46, 42
            ptr._obj.right, ptr._obj.bottom = 1094, 802
            return True

        d.user.GetMonitorInfoW.side_effect = monitor
        d.user.GetWindowRect.side_effect = rect
        d.fit()
        d.user.SetWindowPos.assert_called_once_with(3, None, 46, 42, 824, 660, 0x14)
        self.assertEqual(d.box, (58, 90, 800, 600))
