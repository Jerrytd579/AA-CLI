"""Check how candidate points are ranked before the worker selects a card."""

import unittest
from threading import Event

from aa_cli.config.fixed import normalized
from aa_cli.gameplay.commander import CommanderChain, WindsongChain, fits_cluster
from aa_cli.gameplay.live import Run
from aa_cli.gameplay.sites import closest_group, extend_around, near_towers, spaced_points
from aa_cli.gameplay.squad import Tower, Unit
from aa_cli.vision.board import LaneCoverage


class SiteSelection(unittest.TestCase):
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
