"""Regression checks for the crowded Summer Hunt CEO placement."""

import unittest
from threading import Event
from unittest.mock import MagicMock, patch

from aa_cli.config.fixed import reference_distance as distance
from aa_cli.gameplay import direct
from aa_cli.gameplay.live import Run
from aa_cli.gameplay.squad import Unit
from aa_cli.vision.field import Card, Hud, MatchOver
from aa_cli.vision.preview import blocked_sites, neighboring_sites, placement_rings
from tests.support.files import FIXTURES, gameplay_image
from tests.support.screens import game


def capture(label):
    with gameplay_image(FIXTURES / f"ceo-{label}.png") as image:
        return image.convert("RGB")


class CrowdedPlacement(unittest.TestCase):
    def test_walled_city_rings_match_tower_receipts(self):
        before, preview = capture("before"), capture("preview")
        circles = placement_rings(before, preview)
        self.assertFalse(placement_rings(before, before))
        # Positions confirmed by hotbar counters in the saved Walled City run.
        for x, y in [(340, 380), (452, 348), (412, 364), (444, 204)]:
            self.assertTrue(any(abs(cx - x) <= 3 and abs(cy - y) <= 3 for cx, cy, _ in circles))
        sites = neighboring_sites(before, preview, [], 5, set(), (0.50, 0.67))
        self.assertTrue(sites)
        self.assertFalse(blocked_sites(before, preview, sites))
        for p in sites:
            self.assertTrue(all(distance(p, (x / 800, y / 600)) >= r + 5 for x, y, r in circles))
            self.assertTrue(any(distance(p, (x / 800, y / 600)) <= r + 12 for x, y, r in circles))

    def setUp(self):
        r = self.run_state = Run(None, "Summer Hunt", Event())
        r.visual_mode = True
        r.phase = "placing"
        r.desktop = MagicMock()
        r.wait = MagicMock()
        r.clock = MagicMock(return_value=100)
        r.reader = MagicMock()
        # Retry order, spending and counter receipts use the two recorded
        # positions below. Only tests that read terrain or results need the
        # private screenshots, so load those at the point of use.
        r.frame = game()
        r.initial = [Card(0.3, 0.9, None, 1), Card(0.62, 0.9, None, 5)]
        r.units = {1: Unit("Zombie", "ground"), 5: Unit("C.E.O.", "ground")}
        r.capped.add(1)
        r.sites = [(0.23, 0.42), (0.37, 0.51), (0.72, 0.46)]
        r.observe = MagicMock(return_value=Hud(None, r.initial, "", False, False))
        r.record_tower(1, (0.575, 460 / 600))
        r.record_tower(5, (316 / 800, 460 / 600))
        r.attempts[5] = 14
        r.placement_stalls[5] = 8

    def test_otherworldly_plane_prioritizes_ground_near_first_ceo(self):
        r = self.run_state
        # The end of the failed search spread to the edges of the display.
        first = r.manager.towers[-1].point
        sites = neighboring_sites(r.frame, r.frame, r.manager.towers, 5, set(), (0.5, 0.5))
        self.assertGreater(len(sites), 2)
        self.assertTrue(all(27 <= distance(p, first) <= 48 for p in sites[:3]))
        avoid = set(sites[:3])
        fresh = neighboring_sites(r.frame, r.frame, r.manager.towers, 5, avoid, (0.5, 0.5))
        self.assertTrue(fresh)
        self.assertTrue(all(distance(fresh[0], q) >= 15 for q in avoid))

    def test_retry_does_not_fabricate_limit_or_lose_pending_click(self):
        r = self.run_state
        outstanding = (5, (0.39, 0.71), (1, 3))
        r.unresolved_click = outstanding
        r.place()
        self.assertFalse(r.deployed())
        self.assertTrue(r.placement_pass_done())
        self.assertNotIn(5, r.capped)
        self.assertNotIn(5, r.reported_limits)
        self.assertIsNone(r.unresolved_click)
        self.assertFalse(r.retry_placement())
        r.phase = "abilities"
        r.clock.return_value = 113
        with patch.object(r.manager.schedule, "upcoming", return_value=True):
            self.assertFalse(r.retry_placement())

        def late_receipt(*, rounds):
            self.assertEqual(rounds, 2)
            self.assertEqual(r.unresolved_click, outstanding)
            self.assertEqual(r.phase, "placing")
            r.reconcile_click(5, (2, 3))

        r.place = late_receipt
        self.assertTrue(r.retry_placement())
        self.assertEqual(r.phase, "abilities")
        self.assertEqual(r.placed[5], 2)
        self.assertEqual(r.manager.towers[-1].point, outstanding[1])
        self.assertIn(5, r.placement_retries)
        self.assertFalse(r.held_clicks)
        r.reset_match()
        self.assertFalse(r.placement_retries)

    def test_resume_after_max_without_restarting_finished_towers(self):
        r = self.run_state
        r.place()
        visits = []

        def upgrade(run, tower):
            visits.append(tower.slot)
            tower.maxed = True

        def place(*, rounds):
            r.record_tower(5, (0.36, 0.71))
            r.record_tower(5, (0.435, 0.73))
            r.refusal(5, None, "cap", counter_limit=3)

        def advance(seconds):
            r.clock.return_value += seconds
            if r.clock.return_value > 135:
                self.fail("retry never serviced")

        r.place = place
        r.wait.side_effect = advance
        r.manager.tick = MagicMock()
        with (
            patch("aa_cli.gameplay.direct.upgrade", side_effect=upgrade),
            patch("aa_cli.gameplay.direct.close_selected"),
            patch("aa_cli.gameplay.audit.verify", return_value=True) as audit,
        ):

            def end_on_audit(run):
                self.assertTrue(run.deployed())
                self.assertTrue(all(t.maxed for t in run.manager.towers))
                raise MatchOver("results")

            audit.side_effect = end_on_audit
            with self.assertRaises(MatchOver):
                direct.manage(r)
        self.assertEqual(visits, [5, 1, 5, 5])
        audit.assert_called_once()

    def test_empty_field_keeps_retrying_without_upgrades(self):
        r = self.run_state
        r.manager.towers.clear()
        r.used.clear()
        r.placed.clear()
        r.place(rounds=2)
        self.assertIn(5, r.placement_retries)
        self.assertFalse(r.placement_pass_done())
        self.assertFalse(r.deployed())
        r.desktop.click.assert_not_called()

    def test_continuous_retries_rotate_without_resetting_the_search_after_max(self):
        r = self.run_state
        r.initial.append(Card(0.58, 0.9, None, 4))
        r.units[4] = Unit("Windsong", "ground")
        for tower in r.manager.towers:
            tower.maxed = True
        for slot in (4, 5):
            r.postpone_placement(slot)
        turns = []

        def crowded(*, rounds):
            (slot,) = r.remaining_slots()
            turns.append(slot)
            r.placement_stalls[slot] += rounds

        r.place = crowded
        for _ in range(6):
            self.assertTrue(r.retry_placement(continuous=True))
        self.assertEqual(turns, [4, 5] * 3)
        self.assertEqual(r.placement_stalls[4], 6)
        self.assertFalse(r.deployed())
        self.assertEqual(set(r.placement_retries), {4, 5})
        r.manager.towers[0].maxed = False
        r.postpone_placement(4)
        r.postpone_placement(5)
        self.assertFalse(r.retry_placement())

    def test_result_screens_interrupt_hotbar_retry_and_final_hover(self):
        from aa_cli.vision.reading import Reader

        reader = Reader()
        for name, level in [
            ("victory", "Dungeon"),
            ("defeat", "Summer Hunt"),
            ("next", "Heaven's Stadium Climb"),
        ]:
            for hover in (1, 2):
                with self.subTest(name=name, hover=hover):
                    r = self.run_state
                    r.level = level
                    r.reader = reader
                    r.phase = "abilities"
                    r.frame = capture("before")
                    r.postpone_placement(5, 0)
                    r.aim_preview = MagicMock(return_value=(r.sites[0], r.observe.return_value))
                    r.check_counter = MagicMock(return_value=False)
                    hit = capture(name)

                    class Desktop:
                        def __init__(self):
                            self.presses = []

                        def confirmed_click(self, point, verify, **kwargs):
                            visible = hit if len(self.presses) + 1 == hover else r.frame
                            if verify(visible):
                                self.presses.append(point)
                                return True
                            return False

                    r.desktop = Desktop()
                    with patch("aa_cli.gameplay.placement.selection_count", return_value=(1, 3)):
                        with self.assertRaises(MatchOver):
                            r.retry_placement()
                    self.assertIs(r.frame, hit)
                    self.assertEqual(len(r.desktop.presses), hover - 1)
                    self.assertEqual(r.placed[5], 1)

    def test_summer_result_routes_once_and_repeat(self):
        from aa_cli.modes import summer
        from aa_cli.vision.reading import Reader

        reader = Reader()
        for mode in ("play", "repeat"):
            r = self.run_state
            r.reader = reader
            r.mode = mode
            r.desktop.capture.return_value = capture("before")
            r.placement_retries[5] = 1

            def ended():
                r.phase = "placing"
                r.check_match_end(capture("defeat"))

            r.play_field = MagicMock(side_effect=ended)

            def replay(run):
                self.assertEqual(run.phase, "replay")
                run.check_match_end(capture("defeat"))
                if run.mode == "repeat":
                    self.assertFalse(run.placement_retries)
                    run.play_field.side_effect = None
                    run.play_field.return_value = "next match"

            with (
                patch("aa_cli.modes.summer.enter"),
                patch("aa_cli.navigation.results.replay_match", side_effect=replay) as end,
            ):
                summer.farm(r)
            self.assertEqual(r.play_field.call_count, 2 if mode == "repeat" else 1)
            end.assert_called_once()
            r.desktop.click.assert_not_called()
