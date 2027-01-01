"""Synthetic minimaps and playfields. All input is mocked."""

import math
import threading
import unittest
from unittest.mock import MagicMock, patch

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

from aa_cli.desktop.viewport import analysis_frame
from aa_cli.gameplay.live import Run
from aa_cli.vision.board import detect_board
from aa_cli.vision.field import HudPending
from aa_cli.vision.minimap import approach, green_route, opening_approach, read_route, route_lane
from aa_cli.vision.reading import Word
from tests.support.screens import WAVE, game, panel
from tests.support.terrain import POS, arrow, covered_heart, field, project

SIZE = (104, 78)
BOUNDS = (16, 15, 88, 58)


def lane_for(f, early=None):
    small = f.resize(SIZE, Image.Resampling.BOX).filter(ImageFilter.MedianFilter(3))
    return route_lane(read_route(f, early), small, BOUNDS)


class Minimap(unittest.TestCase):
    def test_spawn_over_heart_borrows_the_road_but_never_an_old_heading(self):
        before = field(turns=2)
        current = field(chevron=False)
        current.paste("#182e4b", (764, 495, 777, 510))
        draw = ImageDraw.Draw(current)
        arrow(draw, (770, 502), 0)
        step = opening_approach([current, current], before_spawn=before, goal=0.37)
        self.assertAlmostEqual(step.progress, 0, delta=0.02)
        self.assertEqual(step.goal, 0.37)
        self.assertLess(step.target[0], 0.5)
        self.assertIsNone(opening_approach([current, current]))
        self.assertIsNone(opening_approach([current, field(chevron=False)], before_spawn=before))
        different = before.transpose(Image.Transpose.FLIP_TOP_BOTTOM)
        self.assertIsNone(opening_approach([current, current], before_spawn=different))

    def test_two_matching_lobes_can_orient_a_custom_goal_without_reusing_heading(self):
        earlier = covered_heart(turns=2)
        current = covered_heart()
        step = opening_approach([current.copy(), current], before_spawn=earlier, goal=0.80)
        self.assertIsNotNone(step)
        self.assertAlmostEqual(step.progress, 0, delta=0.02)
        self.assertEqual(step.goal, 0.80)
        self.assertLess(step.target[0], 0.5)
        self.assertIsNone(step.trace.heart)
        self.assertIsNone(approach(current, goal=0.80))

    def test_a_stationary_heart_fragment_does_not_stop_the_walk(self):
        # One lobe can resemble a weak chevron. After the player has left
        # the base, only the established route can explain that extra mark.
        opening = covered_heart()
        moving = opening.copy()
        moving.paste("#182e4b", (766, 504, 776, 511))
        arrow(ImageDraw.Draw(moving), (738, 503), 0)
        self.assertIsNone(approach(moving))
        for earlier in (field(), None):
            start = opening_approach([opening.copy(), opening], before_spawn=earlier, goal=0.8)
            step = approach(moving, reference=start)
            self.assertIsNotNone(step)
            self.assertGreater(step.progress, start.progress)
            self.assertLess(step.target[0], 0.5)
            self.assertEqual(step.goal, 0.8)
        # The same white marks well away from the base cannot be ignored.
        other = moving.copy()
        other.paste("#182e4b", (766, 498, 775, 503))
        other.paste(moving.crop((766, 498, 775, 503)), (687, 549))
        self.assertIsNone(approach(other, reference=start))
        arrow(ImageDraw.Draw(moving), (723, 527), 1)
        self.assertIsNone(approach(moving, reference=start))

    def test_dots_moving_lobes_or_extra_arrows_cannot_supply_a_heart(self):
        first = covered_heart()
        dots = first.copy()
        dots.paste("#182e4b", (770, 499, 771, 501))
        self.assertIsNone(opening_approach([dots, dots.copy()], goal=0.80))
        self.assertIsNone(opening_approach([covered_heart(shift=1), first], goal=0.80))
        extra = first.copy()
        arrow(ImageDraw.Draw(extra), (723, 527), 1)
        self.assertIsNone(opening_approach([first, extra], goal=0.80))
        branch = first.copy()
        ImageDraw.Draw(branch).line((750, 503, 750, 564), fill="#28ef15", width=3)
        self.assertIsNone(opening_approach([branch, branch.copy()], goal=0.80))

    def test_partial_heart_only_supplies_a_midpoint_on_a_complete_lane(self):
        current = field(chevron=False)
        current.paste("#182e4b", (764, 495, 777, 510))
        draw = ImageDraw.Draw(current)
        arrow(draw, (770, 502), 0)
        draw.ellipse((775, 498, 778, 504), fill="white")
        step = opening_approach([current, current])
        self.assertLess(step.target[0], 0.5)
        self.assertIsNone(opening_approach([current, current], goal=0.37))
        # A long second arm beyond the apparent endpoint means the line
        # starts in the middle. Reject it even though the icon looks valid.
        draw.line((750, 503, 750, 564), fill="#28ef15", width=3)
        self.assertIsNone(opening_approach([current, current]))

    def test_approach_needs_a_current_arrow_and_stops_from_either_side(self):
        def view(x, y):
            f = field(chevron=False)
            arrow(ImageDraw.Draw(f), (x, y), 0)
            return f

        for start in (view(749, 503), view(703, 530)):
            origin = opening_approach([start, start])
            self.assertIsNotNone(origin.target)
            self.assertIsNone(approach(field(chevron=False), reference=origin))
            self.assertIsNone(approach(field(chevron=False, terrain=False), reference=origin))
            self.assertTrue(approach(view(721, 526), reference=origin).centered)
        self.assertIsNone(opening_approach([view(749, 503), view(703, 530)]))

    def test_diagonal_distance_and_bends_determine_the_waypoint(self):
        from aa_cli.vision.lane_trace import LaneTrace

        road = np.zeros((100, 125), dtype=bool)
        np.fill_diagonal(road[:51, :51], True)
        road[50, 50:121] = True
        trace = LaneTrace.from_mask(road, np.zeros_like(road), (0, 0))
        # Fifty diagonal steps and seventy horizontal ones have almost
        # equal lengths, so the bend itself is the halfway point.
        self.assertLess(math.dist(trace.points[len(trace.points) // 2], (50, 50)), 2)
        self.assertLess(math.dist(trace.waypoint(0, 0), (13, 13)), 1)
        # Stop exactly at the end samples even when the next stride is longer.
        for goal, index, tip in ((0, 3, 0), (1, len(trace.points) - 4, -1)):
            np.testing.assert_equal(trace.waypoint(index, 1, goal), trace.points[tip])

    def test_walk_uses_selected_goal_across_turns_and_checks_distance_to_lane(self):
        def view(x, y):
            frame = field(chevron=False)
            arrow(ImageDraw.Draw(frame), (x, y), 0)
            return frame

        first, middle = view(749, 503), view(721, 526)
        for goal in (0.0, 0.25, 0.75, 1.0):
            with self.subTest(goal=goal):
                origin = opening_approach([first, first], goal=goal)
                current = approach(middle, reference=origin)
                self.assertIs(current.trace, origin.trace)
                self.assertEqual(current.goal, goal)
                self.assertIsNotNone(current.target)
                self.assertFalse(current.centered)
        self.assertTrue(approach(middle).centered)

    def test_player_marker_can_cover_a_connected_road_but_empty_space_cannot(self):
        f = field(chevron=False)
        draw = ImageDraw.Draw(f)
        arrow(draw, (774, 513), 0)
        baseline = approach(f)
        self.assertLess(baseline.progress, 0.1)
        self.assertIsNotNone(baseline.target)
        draw.rectangle((738, 499, 746, 507), fill="#182e4b")
        self.assertIsNone(approach(f))
        draw.ellipse((739, 500, 745, 506), fill="#4882ce")
        recovered = approach(f)
        self.assertIsNotNone(recovered)
        self.assertAlmostEqual(recovered.progress, baseline.progress, delta=0.04)
        # Repairing the hidden section may shift the fitted line by a fraction of a pixel.
        self.assertLess(math.dist(recovered.target, baseline.target), 1 / 800)

    def test_only_a_round_marker_can_explain_a_wide_break(self):
        frame = field(chevron=False)
        draw = ImageDraw.Draw(frame)
        arrow(draw, (774, 513), 0)
        original = approach(frame)
        disk = (733, 493, 753, 513)
        draw.ellipse(disk, fill="#182e4b")
        self.assertIsNone(approach(frame))
        draw.ellipse(disk, fill="#b45715")
        restored = approach(frame)
        self.assertAlmostEqual(restored.progress, original.progress, delta=0.02)
        self.assertLess(math.dist(restored.target, original.target), 2 / 800)

    def test_middle_progress_still_requires_proximity_to_the_road(self):
        f = field(chevron=False)
        draw = ImageDraw.Draw(f)
        arrow(draw, (704, 514), 0)
        step = approach(f)
        self.assertTrue(0.3 < step.progress < 0.7)
        self.assertGreater(step.distance, 8)
        self.assertGreater(step.target[1], 0.5)
        self.assertIsNotNone(approach(field()).target)
        centered = field(chevron=False)
        arrow(ImageDraw.Draw(centered), (721, 525), 0)
        self.assertTrue(approach(centered).centered)
        self.assertIsNone(approach(centered).target)

    def test_turns_and_scale(self):
        for turn in range(4):
            for scale in (8, 10, 12):
                with self.subTest(turn=turn, scale=scale):
                    frame = field(turn, scale=scale)
                    r = read_route(frame)
                    self.assertIsNotNone(r)
                    self.assertAlmostEqual(r.heading, turn * math.pi / 2, places=2)
                    self.assertLess(math.dist((r.x, r.y), POS), 1)
                    report = {}
                    with patch(
                        "aa_cli.vision.board.terrain_lane", side_effect=AssertionError("slow fallback")
                    ):
                        ground, hills, lane, size = detect_board([frame] * 2, report=report)
                    self.assertEqual(report["source"], "Minimap + terrain")
                    self.assertTrue(ground and hills)
                    for point in [(709, 530), (719, 530), (722, 519)]:
                        x, y = project(point, turn, scale)
                        if not BOUNDS[1] <= int(y * size[1] / 600) < BOUNDS[3]:
                            continue
                        self.assertIn((int(x * size[0] / 800), int(y * size[1] / 600)), lane)
                    for x, y in ground + hills:
                        self.assertNotIn((int(x * size[0]), int(y * size[1])), lane)
                        self.assertTrue(0.15 < x < 0.85 and 0.19 < y < 0.74)

    def test_normalized_large_windows(self):
        for size in [(960, 720), (1024, 768), (1600, 1200)]:
            im = analysis_frame(field().resize(size, Image.Resampling.LANCZOS))
            self.assertTrue(lane_for(im))

    def test_require_marker_and_reject_two_arrows_or_solid_dot(self):
        f = field(chevron=False)
        self.assertIsNone(read_route(f))
        d = ImageDraw.Draw(f)
        d.ellipse((706, 519, 711, 524), fill="white")
        self.assertIsNone(read_route(f))
        f = field()
        arrow(ImageDraw.Draw(f), (745, 545), 2)
        self.assertIsNone(read_route(f))

    def test_green_line_without_minimap_border_uses_terrain(self):
        f = field()
        ImageDraw.Draw(f).rectangle((645, 441, 794, 450), fill="black")
        self.assertIsNone(green_route(f))
        info = {}
        self.assertTrue(detect_board([f] * 2, report=info)[0])
        self.assertEqual(info["source"], "Terrain")

    def test_nothing_on_ground_or_wrong_position(self):
        f = field(terrain=False)
        self.assertFalse(lane_for(f))
        ImageDraw.Draw(f).line((130, 145, 660, 145), fill="white", width=25)
        self.assertFalse(lane_for(f))
        with self.assertRaises(ValueError):
            detect_board([field(terrain=False)] * 2)

    def test_icons_obscure_the_route_but_not_the_live_heading(self):
        early = green_route(field())
        f = field(1)
        d = ImageDraw.Draw(f)
        for x, y in [(701, 530), (708, 530), (722, 519), (722, 512)]:
            d.ellipse((x - 4, y - 4, x + 4, y + 4), fill="#ec404c")
        r = read_route(f, early)
        self.assertTrue(r.used_early)
        self.assertEqual(r.heading, math.pi / 2)
        self.assertTrue(lane_for(f, early))
        self.assertTrue(lane_for(f))
        self.assertFalse(read_route(f, np.roll(early, 18, axis=0)).used_early)
        self.assertIsNone(read_route(field(chevron=False), early))

    def test_missing_or_flooded_map(self):
        self.assertIsNone(read_route(None))
        self.assertIsNone(read_route(game()))
        for color in ("lime", "black", "white"):
            f = field()
            ImageDraw.Draw(f).rectangle((654, 454, 786, 584), fill=color)
            self.assertIsNone(read_route(f))


class MappingFlow(unittest.TestCase):
    def setUp(self):
        r = self.r = Run(None, "Planet Greenie Infinite", threading.Event())
        r.desktop = MagicMock()
        r.desktop.capture.return_value = field()
        r.reader = MagicMock(return_value=[WAVE])
        r.phase = "opening"
        r.entering = False
        r.read_hud = MagicMock()
        r.wait = MagicMock()

    def test_fresh_zoom_before_mapping_without_spawn(self):
        r = self.r
        first = field(1)
        second = field()
        r.desktop.capture.side_effect = [first, second, second]
        r.words = [Word("Wave 5", 0.24, 0.11)]
        r.frame = first
        r.prepare_view()
        with patch("aa_cli.gameplay.positioning.detect_board", wraps=detect_board) as detect:
            r.board()
        r.desktop.zoom_out.assert_not_called()
        r.desktop.top_down.assert_called_once()
        r.desktop.orbit.assert_not_called()
        self.assertEqual(r.desktop.capture.call_count, 3)
        self.assertEqual([id(f) for f in detect.call_args.args[0]], [id(second)] * 2)
        self.assertIn("Minimap + terrain", r.path_status())
        self.assertIn("1 view", r.path_status())
        self.assertEqual(r.path_info["heading"], 0)

    def test_one_tilt_only_then_stop(self):
        r = self.r
        with patch(
            "aa_cli.gameplay.positioning.detect_board", side_effect=ValueError("ambiguous lane")
        ) as detect:
            with self.assertRaisesRegex(ValueError, "ambiguous"):
                r.board()
        self.assertEqual(detect.call_count, 2)
        r.desktop.top_down.assert_called_once()
        r.desktop.orbit.assert_called_once_with(0, 145)
        r.desktop.scroll.assert_not_called()
        r.desktop.click.assert_not_called()
        self.assertEqual(r.path_info["views"], 2)

    def test_preview_uses_no_input_even_when_uncertain(self):
        r = self.r
        r.mode = "preview"
        r.board()
        r.desktop.capture.return_value = field(terrain=False)
        with self.assertRaises(ValueError):
            r.board()
        r.desktop.zoom_out.assert_not_called()
        r.desktop.top_down.assert_not_called()
        r.desktop.orbit.assert_not_called()
        r.desktop.click.assert_not_called()

    def test_opening_cache_and_replay_reset(self):
        r = self.r
        r.zoom_tried = True
        r.reader.side_effect = [[Word("Starts in: 3", 0.5, 0.22)], [WAVE]]
        r.board()
        self.assertTrue(r.path_info["early"])
        self.assertIn("opening route", r.path_status())
        r.reset_match()
        self.assertFalse(r.path_status())
        self.assertIsNone(r.early_route)
        self.assertFalse(r.zoom_tried)

    def test_no_double_zoom_after_overhead_view(self):
        r = self.r
        r.words = [WAVE]
        r.frame = field()
        with patch("aa_cli.gameplay.positioning.position_at_spawn", return_value=True):
            r.prepare_view()
        r.board()
        r.desktop.zoom_out.assert_not_called()
        r.desktop.top_down.assert_called_once()
        self.assertEqual(r.desktop.capture.call_count, 2)

    def test_defer_zoom_on_covered_or_unknown_screen(self):
        r = self.r
        r.words = [WAVE]
        for r.frame in (panel(), Image.new("RGB", (800, 600)), None):
            self.assertFalse(r.widen_view())
        r.frame = field()
        for r.words in ([], [Word("Loading", 0.5, 0.5)], [WAVE, Word("Settings", 0.4, 0.23)]):
            self.assertFalse(r.widen_view())
        r.desktop.zoom_out.assert_not_called()

    def test_hud_wait_is_not_a_view_retry(self):
        r = self.r
        r.zoom_tried = True
        r.read_hud.side_effect = [
            HudPending("Waiting for slot 3"),
            HudPending("Waiting for balance"),
            object(),
        ]
        with patch.object(r, "note", wraps=r.note) as note:
            r.board()
        self.assertEqual(
            [c.args[0] for c in note.call_args_list[:2]], ["Waiting for slot 3", "Waiting for balance"]
        )
        self.assertEqual(r.path_info["views"], 1)
        r.desktop.orbit.assert_not_called()

    def test_unstable_camera_is_bounded(self):
        r = self.r
        r.zoom_tried = True
        with (
            patch("aa_cli.gameplay.positioning.moved", return_value=True),
            patch("aa_cli.gameplay.positioning.detect_board") as detect,
        ):
            with self.assertRaisesRegex(ValueError, "still moving"):
                r.board()
        self.assertEqual(r.desktop.capture.call_count, 12)
        detect.assert_not_called()
        r.desktop.orbit.assert_not_called()
