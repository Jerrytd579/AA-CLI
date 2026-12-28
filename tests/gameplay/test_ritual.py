"""Follow a consumed Shadow Sorcerer copy through a verified replacement."""

import threading
import unittest
from unittest.mock import Mock, patch

from aa_cli.gameplay.direct import replace_ritual, ritual_ready
from aa_cli.gameplay.live import Run
from aa_cli.gameplay.squad import Unit
from aa_cli.vision.field import Card


class Ritual(unittest.TestCase):
    def setUp(self):
        r = self.run = Run(None, "Shibuya District Infinite", threading.Event())
        r.visual_mode = True
        r.units = {1: Unit("Shadow Sorcerer (Ritual)", "ground")}
        r.initial = [Card(0.30, 0.9, None, 1)]
        r.record_tower(1, (0.5, 0.5))
        r.capped.add(1)
        r.neutral = (0.7, 0.3)
        r.wait = r.observe = Mock()
        r.desktop = r.reader = Mock()
        r.ritual_sent = True
        self.tower = r.manager.towers[0]

    @patch("aa_cli.gameplay.direct.panel", return_value=False)
    @patch("aa_cli.vision.signals.selection_count", side_effect=[(0, 1), (1, 1)])
    def test_unstable_counter_does_not_erase_position(self, count, panel):
        replace_ritual(self.run, self.tower)
        self.assertEqual(self.run.manager.towers, [self.tower])
        self.assertTrue(self.run.deployed())
        self.assertIsNone(self.run.ritual_site)

    @patch("aa_cli.gameplay.direct.panel", return_value=False)
    @patch("aa_cli.vision.signals.selection_count", return_value=(0, 1))
    def test_prior_spot_is_one_candidate_even_after_field_translation(self, count, panel):
        from PIL import Image

        from aa_cli.vision.board import LaneCoverage

        r = self.run
        r.sites = [(0.35, 0.48), (0.39, 0.50)]
        r.hills = []
        r.lane_overlay = ({(x, 39) for x in range(30, 70)}, (104, 78))
        r.coverage = LaneCoverage(*r.lane_overlay, r.sites)
        r.coverage.confirm(self.tower.point)
        self.assertTrue(r.coverage.covered)

        def place():
            # This was a red-ring gap found after the original map scan.
            # The old caster no longer contributes coverage or occupies it.
            self.assertFalse(r.coverage.covered)
            self.assertNotIn(self.tower.point, r.used)
            self.assertEqual(r._starting_site(1), self.tower.point)
            self.assertIn(r.next_site(1, {self.tower.point}), r.sites)
            self.assertTrue(r.translate_field(Image.new("RGB", (800, 600)), (16, -6)))
            moved = (0.52, 0.49)
            self.assertEqual(r.next_site(1), moved)
            r._remember_press(1, moved, (0, 1))
            self.assertIsNone(r.ritual_site)
            self.assertNotIn(moved, r.used)
            r.defer_site(1, moved)
            r.reconcile_click(1, (0, 1))
            self.assertIn(r._starting_site(1), r.sites)
            self.assertIn(moved, r.crowded_sites)
            r.record_tower(1, r.sites[0])
            r.capped.add(1)

        r.place = place
        replace_ritual(r, self.tower)
        self.assertEqual(r.placed[1], 1)
        self.assertTrue(r.coverage.covered)

    @patch("aa_cli.gameplay.direct.panel", return_value=False)
    @patch("aa_cli.vision.signals.selection_count", return_value=(0, 1))
    def test_reopens_only_one_placement(self, count, panel):
        r = self.run

        def place():
            self.assertEqual(r.remaining_slots(), [1])
            r.record_tower(1, (0.55, 0.5))
            r.capped.add(1)

        r.place = place
        replace_ritual(r, self.tower)
        self.assertEqual(r.placed[1], 1)
        self.assertNotIn(self.tower, r.manager.towers)
        self.assertFalse(r.manager.towers[0].maxed)
        self.assertTrue(r.ritual_sent)
        r.reset_match()
        self.assertFalse(r.ritual_sent)

    @patch("aa_cli.gameplay.direct.panel", return_value=True)
    @patch("aa_cli.gameplay.direct.maximum", return_value=True)
    def test_title_and_button_required(self, maximum, panel):
        self.run.reader.line.side_effect = [
            "Shadow Sorcerer (Incident)",
            "Shadow Sorcerer (Ritual)",
            "Other",
            "Shadow Sorcerer (Ritual)",
            "Ritual",
        ]
        self.assertFalse(ritual_ready(None, self.run.reader))
        self.assertFalse(ritual_ready(None, self.run.reader))
        self.assertTrue(ritual_ready(None, self.run.reader))

    @patch("aa_cli.gameplay.direct.panel", return_value=False)
    @patch("aa_cli.vision.signals.selection_count", side_effect=[None, None, (0, 1), (0, 1)])
    def test_animation_hides_first_fraction(self, count, panel):
        r = self.run

        def place():
            r.record_tower(1, (0.57, 0.5))
            r.capped.add(1)

        r.place = place
        replace_ritual(r, self.tower)
        self.assertEqual(r.desktop.click.call_count, 2)
        self.assertEqual(len(r.manager.towers), 1)
        self.assertNotIn(self.tower, r.manager.towers)
