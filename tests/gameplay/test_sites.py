"""Check how candidate points are ranked before the worker selects a card."""

import unittest
from threading import Event

from PIL import Image

from aa_cli.config.fixed import normalized
from aa_cli.gameplay.commander import CommanderChain, WindsongChain, fits_cluster
from aa_cli.gameplay.live import Run
from aa_cli.gameplay.sites import closest_group, extend_around, near_towers, preview_sites, spaced_points
from aa_cli.gameplay.squad import Tower, Unit
from aa_cli.vision.board import LaneCoverage


class SiteSelection(unittest.TestCase):
    def test_fourth_support_scans_inside_the_overlap_before_retrying_bad_points(self):
        """Three confirmed positions and six repeated misses from Walled City."""
        for name in ("Windsong", "Commander", "Elfy (Sylph)"):
            run = Run(None, "Walled City Infinite", Event())
            run.visual_mode = True
            run.units = {4: Unit(name)}
            run.sites = []
            run.frame = Image.new("RGB", (800, 600), "gray")
            group = [normalized(p) for p in ((142.31, 257.69), (159, 366), (169.31, 304.46))]
            for site in group:
                run.record_tower(4, site)
            run.sites = [
                normalized(p)
                for p in ((189, 285), (228, 284), (170, 274), (140, 300), (210, 297), (231, 309))
            ]
            for site in run.sites:
                run.unresolved_click = (4, site, (3, 6))
                run.defer_site(4, site)
                run.reconcile_click(4, (3, 6))
            self.assertEqual(len(run.site_misses[4]), 6)
            site = run._starting_site(4)
            self.assertIn(site, run.extra_sites[4])
            self.assertNotIn(site, run.unverified[4])
            self.assertTrue(all(fits_cluster(p, q) for p in run.extra_sites[4] for q in group))
            self.assertEqual(run.placed[4], 3)
            run.record_tower(4, site)
            self.assertNotIn(4, run.site_misses)
            self.assertEqual(run.placed[4], 4)

    def test_exhausted_locations_get_another_turn_without_claiming_a_cap(self):
        """A spot with fewer failures gets a turn before the same crowded spot."""
        run = Run(None, "Summer Hunt", Event())
        run.visual_mode = True
        run.units = {1: Unit("C.E.O.")}
        a, b = run.sites = [normalized(p) for p in ((240, 345), (316, 345))]
        run.crowded_sites.update(run.sites)
        run.site_misses[1].update({a: 3, b: 1})
        self.assertEqual(run.next_site(1), b)
        self.assertEqual(run.next_site(1, {b}), a)
        self.assertNotIn(1, run.capped)
        run.reset_match()
        self.assertFalse(run.site_misses)

    def test_farms_occupy_ground_without_defending_a_lane(self):
        run = Run(None, "Summer Hunt", Event())
        run.visual_mode = True
        run.units = {1: Unit("C.E.O."), 2: Unit("Bulby"), 3: Unit("Zombie"), 4: Unit()}
        points = run.sites = [normalized((x, 300)) for x in (220, 260, 430, 470)]
        run.coverage = LaneCoverage({(x, 39) for x in range(26, 75)}, (104, 78), points)
        run.record_tower(1, points[0])
        run.record_tower(2, points[1])
        self.assertEqual(run.used, set(points[:2]))
        self.assertFalse(run.coverage.covered)
        run.record_tower(3, points[2])
        run.record_tower(4, points[3])
        self.assertGreater(len(run.coverage.covered), len(run.coverage.reach[points[2]]))
        run.remember_unit(4, Unit("Commander"))
        self.assertEqual(run.coverage.covered, run.coverage.reach[points[2]])
        self.assertEqual(run.used, set(points))
        # An occupied red ring can offer two equally clear locations.
        # Keep the next defender on the unprotected side of the road.
        left, right = normalized((300, 325)), normalized((450, 325))
        self.assertEqual(preview_sites(run, 3, [right, left])[0], left)

    def test_both_supports_start_near_damage_with_a_feasible_four_copy_cluster(self):
        for name in ("Windsong", "Commander"):
            with self.subTest(name=name):
                run = Run(None, "Summer Hunt", Event())
                run.visual_mode = True
                run.units = {1: Unit("CEO"), 2: Unit("Elyssia"), 3: Unit(name)}
                run.record_tower(1, normalized((190, 345)))
                run.record_tower(2, normalized((500, 345)))
                near_farm = [normalized((x, 345)) for x in (225, 255, 285, 315)]
                near_damage = [normalized((x, y)) for x in (468, 532) for y in (315, 375)]
                run.sites = [*near_farm, *near_damage]
                first = run.next_site(3)
                self.assertIn(first, near_damage)
                run.record_tower(3, first)
                for _ in range(3):
                    run.record_tower(3, run.next_site(3))
                points = [t.point for t in run.manager.towers if t.slot == 3]
                self.assertEqual(len(set(points)), 4)
                self.assertTrue(all(fits_cluster(a, b) for a in points for b in points if a != b))

    def test_ring_candidates_follow_lane_and_leave_room_for_the_buff_group(self):
        run = Run(None, "Summer Hunt", Event())
        run.visual_mode = True
        run.units = {1: Unit("Zombie"), 2: Unit("Windsong"), 3: Unit("C.E.O.")}
        anchor, near, distant = [normalized((x, 345)) for x in (400, 435, 550)]
        run.sites = [anchor, near, distant]
        run.record_tower(2, anchor)
        run.coverage = LaneCoverage({(52, y) for y in range(20, 60)}, (104, 78), [])
        self.assertEqual(preview_sites(run, 1, [distant, near]), [near])
        self.assertEqual(preview_sites(run, 3, [distant, near]), [distant, near])
        other = [normalized((x, 345)) for x in (470, 504)]
        self.assertEqual(preview_sites(run, 2, [distant, *other, near])[0], near)
        self.assertEqual(preview_sites(run, 2, [distant]), [])

    def test_exact_distances_survive_the_trip_to_relative_coordinates(self):
        # These particular positions pick up a fraction of a pixel of
        # floating-point noise when converted to fractions and back.
        anchor = normalized((204, 300))
        self.assertTrue(fits_cluster(anchor, normalized((226, 300))))
        self.assertFalse(fits_cluster(anchor, normalized((225.999, 300))))
        income = normalized((251, 300))
        self.assertEqual(spaced_points([income], [normalized((213, 300))], 38), [income])

    def test_candidate_and_schedule_agree_at_the_support_range_limit(self):
        for name, chain in (("Commander", CommanderChain), ("Windsong", WindsongChain)):
            for end, fits in ((311, True), (311.001, False)):
                with self.subTest(name=name, end=end):
                    towers = [Tower(2, normalized((x, 300))) for x in (201, 236, 275, end)]
                    self.assertEqual(fits_cluster(towers[0].point, towers[-1].point), fits)
                    schedule = chain()
                    schedule.register(towers, {2: Unit(name)})
                    self.assertEqual(bool(schedule.group), fits)

    def test_income_units_use_the_same_spacing_with_and_without_punctuation(self):
        # Both points are on the same stretch of lane. A damage unit clusters
        # close, while an income unit leaves room to click individual copies.
        anchor = normalized((400, 300))
        near = normalized((428, 300))
        wider = normalized((461, 300))
        for name in ("CEO", "C.E.O.", "Bulby", "Zombie"):
            with self.subTest(name=name):
                run = Run(None, "Snowy Town Infinite", Event())
                run.visual_mode = True
                run.units = {1: Unit("Elyssia", "ground"), 2: Unit(name, "ground")}
                run.sites = [near, wider]
                run.manager.towers.append(Tower(1, anchor))
                run.used.add(anchor)
                run.coverage = LaneCoverage({(x, 39) for x in range(48, 68)}, (104, 78), run.sites)
                self.assertEqual(run.next_site(2), near if name == "Zombie" else wider)
                # Wide spacing is a preference. A blocked site is a hard exclusion.
                self.assertEqual(run.next_site(2, {wider}), near)
                self.assertIsNone(run.next_site(2, {near, wider}))

    def test_first_neighbor_tie_keeps_lane_options_within_fourteen_pixels(self):
        tower = Tower(3, normalized((400, 300)))
        points = [normalized((x, 300)) for x in (444.001, 444, 430)]
        self.assertEqual(near_towers(points, [tower], 3), [points[2], points[1]])

    def test_support_position_minimizes_the_worst_gap_first(self):
        allies = [normalized((x, 300)) for x in (300, 315, 400)]
        point_near_two = normalized((310, 300))
        middle = normalized((350, 300))
        self.assertEqual(closest_group([point_near_two, middle], allies), middle)

    def test_rings_add_new_points_once_without_crossing_the_field_edge(self):
        center = normalized((171, 300))
        points = [center]
        added = extend_around(points, center, radii=(38,), angle_step=90, gap=18)
        self.assertEqual(len(added), 3)
        self.assertEqual(points, [center, *added])
        self.assertEqual(extend_around(points, center, radii=(38,), angle_step=90, gap=18), [])
