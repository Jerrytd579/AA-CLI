"""Regression checks from Walled City Infinite with HDR disabled."""

import unittest

from PIL import Image

from aa_cli.gameplay.roster import ritual_card
from aa_cli.navigation.spawn import fast_panel, settings_step, spawn_button
from aa_cli.vision.board import LaneCoverage, detect_board
from aa_cli.vision.reading import Reader
from aa_cli.vision.signals import selection_count, visible_cards
from tests.support.files import REPORTS, gameplay_image


class Placement(unittest.TestCase):
    def test_prefer_near_even_if_distant_sites_rank_first(self):
        near = (0.5, 0.48)
        sites = [(0.2, 0.4)] * 9 + [near]
        coverage = LaneCoverage({(50, i) for i in range(35, 44)}, (104, 78), [])
        self.assertEqual(coverage.best(sites), near)
        self.assertEqual(coverage.best(sites[:1]), sites[0])

    def test_settings_targets_differ(self):
        panel = Image.new("RGB", (800, 600))
        panel.paste("gray", (567, 225, 570, 258))
        self.assertEqual(settings_step(panel), 1)
        self.assertEqual(settings_step(panel, target=48), -1)


@unittest.skipUnless((REPORTS / "w3-team.png").exists(), "Local Walled City captures unavailable")
class Captures(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.reader = Reader()

    def frame(self, name):
        with gameplay_image(REPORTS / f"{name}.png") as image:
            return image.convert("RGB")

    def test_replay_scrolls_up_and_excludes_lobby(self):
        replay = self.frame("w3-settings1")
        self.assertEqual(settings_step(replay), 1)
        self.assertIsNone(spawn_button(fast_panel(replay, self.reader), replay))
        f = self.frame("wc-settings3")
        self.assertEqual(spawn_button(fast_panel(f, self.reader), f), (524 / 800, 315 / 600))

    def test_opening(self):
        frame = self.frame("w3-team")
        self.assertEqual([c.slot for c in visible_cards(frame)], list(range(1, 7)))
        self.assertEqual([i for i in range(1, 7) if ritual_card(frame, self.reader, i)], [4])
        report = {}
        arrows = [self.frame(f"w3-arrow{i}") for i in range(8)]
        detect_board([frame, frame], report=report, arrows=arrows)
        self.assertTrue(report["source"].startswith("Opening arrows"))

    def test_single_placement(self):
        for slot in (4, 6):
            for count in (0, 1):
                f = self.frame(f"w2-{slot}-({count}, 1)")
                self.assertEqual(selection_count(f, self.reader, slot), (count, 1))

    def test_sdr_panel_landmarks(self):
        from aa_cli.vision.signals import tower_close_visible

        for name in ("w2-panel6", "w3-panel6", "w3-panel4"):
            self.assertTrue(tower_close_visible(self.frame(name)))
        self.assertFalse(tower_close_visible(self.frame("w3-team")))

    def test_real_ant_spawn_hover(self):
        from aa_cli.navigation.spawn import same_spawn_action

        before = self.frame("spawn-before")
        hover = self.frame("spawn-hover")
        point = spawn_button(fast_panel(before, self.reader), before)
        y = round(point[1] * 600)
        self.assertTrue(same_spawn_action(before, hover, y, self.reader))
        self.assertFalse(same_spawn_action(before, self.frame("w3-settings1"), y, self.reader))
