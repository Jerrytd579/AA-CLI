"""Follow a consumed Shadow Sorcerer copy through a verified replacement."""

import threading
import unittest
from unittest.mock import Mock, patch

from aa_cli.desktop.driver import WindowChanged
from aa_cli.gameplay import direct
from aa_cli.gameplay.direct import replace_ritual, ritual_ready
from aa_cli.gameplay.live import Run
from aa_cli.gameplay.squad import Unit
from aa_cli.vision.field import Card, Hud, MatchOver
from tests.support.overview import Drawer
from tests.support.screens import game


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

    def prepare_audit(self):
        """Keep a maxed Elyssia in play so a missing replacement could go unnoticed."""
        r = self.run
        r.phase = "abilities"
        r.ritual_sent = False
        r.units[2] = Unit("Elyssia", "ground")
        r.initial.append(Card(0.4, 0.9, None, 2))
        r.record_tower(2, (0.55, 0.48))
        r.capped.add(2)
        r.manager.towers[-1].maxed = True
        r.card_counts = {1: (1, 1), 2: (1, 1)}
        r.observe = Mock(return_value=Hud(None, r.initial, "", False, False))
        r.desktop.capture.return_value = game()
        drawer = Drawer(False)
        drawer.prices, drawer.opened = [0], True
        r.reader = drawer
        r.overview.drawer = Mock(side_effect=lambda opened: drawer.capture())
        r.overview.read = drawer.capture
        return drawer

    @patch("aa_cli.gameplay.direct.panel", return_value=False)
    @patch("aa_cli.vision.signals.selection_count", return_value=(0, 1))
    def test_interrupted_replacement_reconciles_the_only_press_before_real_final_audit(self, count, panel):
        r = self.run
        drawer = self.prepare_audit()
        point = (0.46, 0.48)
        presses = []

        def place():
            self.assertTrue(direct.placement_pending(r))
            r.overview.drawer.assert_not_called()
            if not presses:
                presses.append(point)
                r._remember_press(1, point, (0, 1))
                raise WindowChanged("focus", "after world press and before the counter settles")
            self.assertIn(1, r.retry_receipts)
            r.reconcile_click(1, (1, 1))
            r.capped.add(1)

        def upgrade(run, tower):
            tower.maxed = True
            if tower is self.tower:
                direct.activate_ritual(run, tower)
            else:
                self.assertEqual((tower.slot, tower.point), (1, point))
                drawer.prices.append(0)

        r.place = Mock(side_effect=place)
        with (
            patch.object(direct, "upgrade", side_effect=upgrade),
            patch.object(direct, "close_selected"),
            patch.object(direct, "watch_match", return_value="watching"),
        ):
            self.assertEqual(direct.manage(r), "watching")
        self.assertEqual(r.place.call_count, 2)
        self.assertEqual(presses, [point])
        self.assertEqual(count.call_count, 2)
        r.desktop.confirmed_click.assert_called_once()
        self.assertTrue(r.deployed())
        self.assertEqual(r.audited_max, {1: 1, 2: 1})
        self.assertEqual(r.overview.drawer.call_count, 2)  # Open once, close once.
        self.assertIn("All 2 towers at Max", r.message)

    @patch("aa_cli.gameplay.direct.panel", return_value=False)
    @patch("aa_cli.vision.signals.selection_count", return_value=(0, 1))
    def test_interruption_after_vacancy_before_first_placement_keeps_slot_open(self, count, panel):
        r = self.run
        self.prepare_audit()
        self.tower.maxed = True

        def place():
            self.assertEqual(r.remaining_slots(), [1])
            r.record_tower(1, (0.45, 0.45))
            r.capped.add(1)

        r.place = Mock(side_effect=place)

        def interrupt(delay):
            if r.ritual_site and delay == 0.2:
                raise WindowChanged("focus", "during the pause before replacement")

        r.wait = interrupt
        with self.assertRaises(WindowChanged):
            direct.activate_ritual(r, self.tower)
        self.assertIsNone(r.pending_ritual)
        self.assertTrue(direct.placement_pending(r))
        r.wait = Mock()
        with patch.object(direct, "direct_cycle", return_value="resumed"):
            self.assertEqual(direct.manage(r), "resumed")
        self.assertTrue(r.deployed())
        self.assertFalse(r.manager.towers[-1].maxed)
        r.desktop.confirmed_click.assert_called_once()
        r.place.assert_called_once()
        self.assertEqual(count.call_count, 2)

    def test_focus_before_button_down_preserves_another_verified_visit(self):
        r = self.run
        r.ritual_sent = False
        self.tower.maxed = True
        r.desktop.confirmed_click.side_effect = WindowChanged("focus", "before press")
        with self.assertRaises(WindowChanged):
            direct.activate_ritual(r, self.tower)
        self.assertFalse(r.ritual_sent)
        self.assertFalse(self.tower.maxed)
        self.assertIsNone(r.pending_ritual)

    @patch("aa_cli.gameplay.direct.panel", return_value=False)
    def test_result_during_counter_read_yields_without_any_cleanup_click(self, panel):
        r = self.run
        r.check_match_end = Mock(side_effect=MatchOver("Defeat"))
        with self.assertRaises(MatchOver):
            replace_ritual(r, self.tower)
        r.desktop.deselect.assert_not_called()
        self.assertEqual(r.manager.towers, [self.tower])
        r.reset_match()
        self.assertIsNone(r.pending_ritual)

    @patch("aa_cli.gameplay.direct.panel", return_value=False)
    @patch("aa_cli.vision.signals.selection_count", return_value=(0, 1))
    def test_interrupted_summon_release_rechecks_counter_without_another_cast(self, count, panel):
        r = self.run
        self.prepare_audit()
        interrupted = WindowChanged("focus", "after button down")
        interrupted.press_sent = True
        r.desktop.confirmed_click.side_effect = interrupted
        self.tower.maxed = True
        with self.assertRaises(WindowChanged):
            direct.activate_ritual(r, self.tower)
        self.assertTrue(r.ritual_sent)
        self.assertIs(r.pending_ritual, self.tower)

        def place():
            r.record_tower(1, (0.45, 0.45))
            r.capped.add(1)

        r.place = place
        with patch.object(direct, "direct_cycle", return_value="resumed"):
            self.assertEqual(direct.manage(r), "resumed")
        r.desktop.confirmed_click.assert_called_once()
        self.assertIsNone(r.pending_ritual)
        self.assertNotIn(self.tower, r.manager.towers)

    @patch("aa_cli.gameplay.direct.panel", return_value=False)
    @patch("aa_cli.vision.signals.selection_count", side_effect=[(0, 2)] * 8 + [(0, 1)] * 2)
    def test_delayed_counter_must_match_prior_capacity_and_cannot_finish_upgrades(self, count, panel):
        r = self.run
        self.prepare_audit()
        self.tower.maxed = True
        r.clock = Mock(return_value=20)
        direct.activate_ritual(r, self.tower)
        self.assertIs(r.pending_ritual, self.tower)
        self.assertFalse(direct.ritual_due(r))
        with patch.object(direct, "watch_match", return_value="waiting"):
            self.assertEqual(direct.manage(r), "waiting")
        r.overview.drawer.assert_not_called()
        r.clock.return_value = 31
        self.assertTrue(direct.ritual_due(r))
        r.place = Mock(side_effect=MatchOver("Victory"))
        with self.assertRaises(MatchOver):
            direct.manage(r)
        r.desktop.confirmed_click.assert_called_once()
        self.assertEqual(count.call_count, 10)
        self.assertIsNone(r.pending_ritual)
        r.reset_match()
        self.assertFalse(r.ritual_sent)
        self.assertFalse(direct.ritual_due(r))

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
