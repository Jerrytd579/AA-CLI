"""Keep movement and placement targets near a usable lane and clear of interface buttons."""

from unittest import TestCase

from aa_cli.vision.board import walk_target
from tests.support.files import FIXTURES, REPORTS, gameplay_image


def minimap_view(name):
    """Place a small saved gameplay crop in the usual bottom right corner."""
    from PIL import Image

    frame = Image.new("RGB", (800, 600))
    with gameplay_image(FIXTURES / f"lane-{name}.png") as crop:
        frame.paste(crop, (640, 440))
    return frame


class LaneWalkTests(TestCase):
    def test_mountain_temple_walk_uses_the_same_track_before_and_after(self):
        from aa_cli.vision.minimap import approach, opening_approach

        with (
            gameplay_image(REPORTS / "route49-temple-start.png") as start,
            gameplay_image(REPORTS / "route49-temple-finish.png") as finish,
        ):
            origin = opening_approach([start, start])
            arrival = approach(finish, reference=origin)
            self.assertAlmostEqual(origin.progress, 0.175, delta=0.01)
            self.assertGreater(origin.distance, 20)
            self.assertAlmostEqual(arrival.progress, 0.485, delta=0.01)
            self.assertLess(arrival.distance, 4)
            self.assertTrue(arrival.centered)
            self.assertTrue(approach(finish).centered)

    def test_magic_town_marker_and_heart_overlap(self):
        from aa_cli.vision.minimap import opening_approach

        # This match was already crowded when the failure was reported.
        # Take only the observed icon pair and use the clear road from a
        # saved opening on the same map. No camera or map name lookup.
        clear = minimap_view("magic-party")
        current = clear.copy()
        with gameplay_image(REPORTS / "route49-magic.png") as window:
            field = window.crop((1, 31, 801, 631))
            current.paste(field.crop((651, 483, 667, 510)), (651, 483))
        for reference in (None, clear):
            step = opening_approach([current, current], before_spawn=reference)
            self.assertEqual(step.progress, 0.0)
            self.assertGreater(step.target[0], 0.65)
            self.assertAlmostEqual(step.marker[0], 4, delta=1)

    def test_shibuya_larger_marker(self):
        from aa_cli.vision.minimap import opening_approach

        with gameplay_image(REPORTS / "shibuya-arrival.png") as frame:
            step = opening_approach([frame, frame])
            self.assertAlmostEqual(step.progress, 0.617, delta=0.02)
            self.assertIsNotNone(step.target)

    def test_opening_with_two_lane_gaps_under_orange_circles(self):
        from aa_cli.vision.minimap import green_route, opening_approach

        frame = minimap_view("inferno")
        step = opening_approach([frame, frame])
        road = step.trace.points
        # On the saved map, the heart is on the right, halfway is on
        # the upper left and the entrance is below the second circle.
        self.assertIsNotNone(step.target)
        self.assertLess(road[len(road) // 2, 0] + 15, 46)
        self.assertGreater(road[-1, 1] + 15, 120)
        visible = green_route(frame)
        # Keep every green pixel so only the evidence for the gap changes.
        for x in range(666, 695):
            for y in range(456, 483):
                if not visible[y - 455, x - 655]:
                    frame.putpixel((x, y), (0, 0, 0))
        self.assertIsNone(opening_approach([frame, frame]))

    def test_navy_bay_stable_route_across_a_break_near_the_entrance(self):
        from aa_cli.vision.minimap import approach

        start = approach(minimap_view("navy-open"))
        previous_stop = minimap_view("navy-stop")
        live = approach(previous_stop, reference=start)
        self.assertIs(live.trace, start.trace)
        self.assertAlmostEqual(start.progress, 0.87, delta=0.025)
        self.assertAlmostEqual(live.progress, 0.59, delta=0.02)
        self.assertAlmostEqual(live.progress, approach(previous_stop).progress, delta=0.015)
        self.assertIsNotNone(live.target)
        self.assertLess(live.target[0], 0.5)

    def test_navy_bay_live_marker_can_stop_or_reverse_for_a_custom_target(self):
        from aa_cli.vision.minimap import approach, opening_approach

        # The later recording is at 59.3% of the lane. The same two frames
        # must yield different decisions when the destination changes.
        start, stop = minimap_view("navy-open"), minimap_view("navy-stop")
        for goal in (0.0, 0.5, 0.6, 0.75, 1.0):
            with self.subTest(goal=goal):
                origin = opening_approach([start, start], goal=goal)
                live = approach(stop, reference=origin)
                self.assertEqual(live.goal, goal)
                self.assertEqual(live.centered, goal == 0.6)
                if live.centered:
                    self.assertIsNone(live.target)
                else:
                    self.assertEqual(live.target[0] > 0.5, goal > 0.6)

    def test_saved_openings_choose_the_middle_of_the_route(self):
        from aa_cli.vision.minimap import approach

        # The labels are reference points read from the 160 × 160 crops.
        # Only these tests know map names. The walker sees just the pixels.
        for name, middle in (
            ("magic-party", (93, 96)),
            ("sand", (76, 72)),
            ("shibuya", (60, 62)),
            ("hills", (76, 66)),
            ("walled", (81, 72)),
        ):
            with self.subTest(name=name):
                step = approach(minimap_view(name))
                road = step.trace.points
                x, y = road[len(road) // 2] + 15
                self.assertAlmostEqual(x, middle[0], delta=4)
                self.assertAlmostEqual(y, middle[1], delta=4)
                self.assertEqual(step.centered, name == "walled")

    def test_vertical_steps_avoid_hud(self):
        for row in (5, 72):
            x, y = walk_target({(52, row)}, (104, 78))
            self.assertTrue(0.2 < y < 0.75)
            self.assertEqual(y < 0.5, row < 39)

    def test_short_first_walk_gets_one_correction_before_placement(self):
        from threading import Event
        from unittest.mock import Mock, patch

        from aa_cli.gameplay.live import Run
        from tests.support.screens import game, prompt

        run = Run(None, "Summer Hunt", Event())
        run.walk_steps = 1
        run.walk_checked = True
        run.walk_distance = 176
        run.wait = Mock()
        run.desktop = Mock()
        run.desktop.capture.return_value = prompt()
        run.walk_to_road = Mock(return_value=game())
        road = ([], [], {(73, y) for y in range(25, 53)}, (104, 78))
        with patch("aa_cli.gameplay.positioning.pair", side_effect=[True, False]):
            self.assertTrue(run.approach_lane(road, before_vote=True))
        self.assertEqual(run.walk_steps, 2)
        self.assertFalse(run.approach_lane(road, before_vote=True))
        run.walk_steps = 1
        run.placed[1] = 1
        self.assertFalse(run.approach_lane(road, before_vote=True))
        run.walk_to_road.assert_called_once()

    def test_stays_near_lane(self):
        self.assertIsNone(walk_target({(52, 39), (88, 22)}, (104, 78)))
        self.assertIsNone(walk_target(set(), (104, 78)))

    def test_nearest_edge_and_standoff(self):
        x, y = walk_target({(72, 39), (85, 30)}, (104, 78))
        self.assertAlmostEqual(x * 800, 72.5 * 800 / 104 - 44, delta=1)
        self.assertAlmostEqual(y * 600, 300, delta=5)

    def test_isolated_speck_does_not_hide_distant_lane(self):
        lane = {(84, y) for y in range(33, 45)}
        self.assertEqual(walk_target(lane | {(52, 39)}, (104, 78)), walk_target(lane, (104, 78)))

    def test_movement_mode_clipped_by_settings(self):
        from aa_cli.navigation.roblox_mode import read_mode

        for name in ("ClickToMov", "Click to Move", "licktomove", "lickomov"):
            self.assertEqual(read_mode(name), "clicktomove")
        self.assertNotEqual(read_mode("click"), "clicktomove")
        self.assertNotEqual(read_mode("keyboard"), "defaultkeyboard")
        self.assertEqual(read_mode("efault keyboar"), "defaultkeyboard")
        self.assertEqual(read_mode("Keyboard + Mous"), "keyboardmouse")

    def test_spawn_at_end_walks_inward(self):
        lane = {(x, 39) for x in range(52, 83)}
        x, y = walk_target(lane, (104, 78))
        self.assertTrue(0.62 < x < 0.72)
        self.assertAlmostEqual(y, 0.5, delta=0.02)
        self.assertIsNone(walk_target(lane | {(x, 39) for x in range(23, 52)}, (104, 78)))

    def test_minimap_base_needs_a_walk_even_when_on_the_road(self):
        from aa_cli.vision.minimap import approach

        for name in ("ant", "snow"):
            frame = minimap_view(name)
            step = approach(frame)
            self.assertLess(step.progress, 0.05)
            x, y = step.target
            self.assertEqual(x < 0.5, name == "ant")
            self.assertEqual(y > 0.5, name == "ant")
            frame.paste("black", (660, 443, 780, 451))
            self.assertIsNone(approach(frame))

    def test_walk_past_heart_without_reusing_position(self):
        from aa_cli.vision.minimap import approach

        start, crossing = minimap_view("ant"), minimap_view("crossing")
        self.assertIsNone(approach(crossing))
        live = approach(crossing, reference=start)
        self.assertNotEqual(live.marker, approach(start).marker)
        self.assertIsNotNone(live.target)
        self.assertIsNone(approach(crossing, reference=minimap_view("snow")))
        bend = approach(minimap_view("bend"), reference=start)
        self.assertAlmostEqual(bend.progress, 0.31, delta=0.02)
        self.assertIsNotNone(bend.target)
        self.assertFalse(bend.centered)

    def test_ant_kingdom_overlap_needs_a_matching_independent_base(self):
        from aa_cli.vision.minimap import approach, opening_approach

        # These are two different shapes in the same opening. One leaves
        # a heart sliver resembling a second arrow, the other merges them.
        with (
            gameplay_image(REPORTS / "Ant-Kingdom-spawn.png") as base,
            gameplay_image(REPORTS / "trial-Sand-Village.png") as other,
        ):
            for stamp, y in ((1798256708311906500, 46.5), (1798256899706689200, 51.5)):
                with gameplay_image(REPORTS / f"ant47-{stamp}.png") as frame:
                    self.assertIsNone(approach(frame))
                    self.assertIsNone(approach(frame, reference=other))
                    self.assertIsNone(opening_approach([frame, frame]))
                    current = opening_approach([frame, frame], goal=0.65, before_spawn=base)
                    self.assertEqual(current.marker, (133.5, y))
                    self.assertEqual(current.goal, 0.65)
                    self.assertEqual(current.progress, 0)
                    self.assertLess(current.target[0], 0.5)
                    self.assertGreater(current.target[1], 0.5)

    def test_ant_kingdom_dark_battle_does_not_trigger_camera_stop(self):
        from types import SimpleNamespace

        from PIL import ImageChops

        from aa_cli.gameplay.live import Run

        root = FIXTURES
        with (
            gameplay_image(root / "ant-opening.png") as opening,
            gameplay_image(root / "ant-battle.png") as battle,
        ):
            run = SimpleNamespace(visual_mode=True, level="Ant Kingdom Infinite", map_frame=opening)
            self.assertFalse(Run.field_shift(run, battle))
            self.assertTrue(Run.field_shift(run, ImageChops.offset(battle, 12, 0)))

    def test_two_navy_bay_markers_steer_one_hold_until_the_vote_disappears(self):
        from threading import Event
        from unittest.mock import Mock, patch

        from aa_cli.gameplay.live import Run
        from aa_cli.vision.minimap import approach
        from tests.support.screens import game, prompt

        def waypoint(name, frame):
            # Keep the original 160 x 160 minimap pixels. The center needs
            # a visible edge so it doesn't look like the inside of a tree.
            frame.paste(minimap_view(name).crop((640, 440, 800, 600)), (640, 440))
            frame.paste("white", (360, 260, 405, 281))
            return frame

        opening = waypoint("navy-open", prompt())
        next_point = waypoint("navy-stop", prompt())
        playing = waypoint("navy-stop", game())
        run = Run(None, "Summer Hunt", Event())
        run.desktop = Mock()
        run.wait = Mock()
        run.desktop.capture.return_value = playing

        def walk(*args, stop_when, next_leg, **kwargs):
            self.assertFalse(stop_when(opening))
            self.assertTrue(stop_when(next_point))
            self.assertIn("A", next_leg(next_point, 1.25)[0])
            self.assertAlmostEqual(run.lane_reading.progress, 0.59, delta=0.02)
            run.wait.assert_not_called()
            self.assertTrue(stop_when(playing))
            self.assertIsNone(next_leg(playing, 0.2))

        run.desktop.walk.side_effect = walk
        with patch("aa_cli.gameplay.positioning.missed_walk"):
            self.assertIs(run.follow_minimap(opening, approach(opening)), playing)
        run.desktop.walk.assert_called_once()
        run.wait.assert_called_once_with(0.18)
        run.desktop.jump.assert_not_called()

    def test_keys_release_on_two_misses_then_recheck_while_stationary(self):
        from threading import Event
        from unittest.mock import Mock, patch

        from aa_cli.gameplay.live import Run
        from aa_cli.vision.minimap import Approach
        from tests.support.screens import prompt

        run = Run(None, "Summer Hunt", Event())
        run.desktop = Mock()
        run.covered_view = Mock(return_value=False)
        run.note = run.wait = Mock()
        frame = prompt()
        run.desktop.capture.return_value = frame
        start = Approach(0.38, (0.35, 0.5), (85, 76), 3, 14)
        arrived = Approach(0.51, None, (72, 76), 2)

        def walk(*args, stop_when, **kwargs):
            # A fresh reading in the middle cancels the first miss.
            self.assertEqual([stop_when(frame) for _ in range(4)], [False, False, False, True])
            self.assertIsNone(kwargs["next_leg"](frame, 0.8))

        run.desktop.walk.side_effect = walk
        with patch(
            "aa_cli.gameplay.positioning.map_approach",
            side_effect=[None, start, None, None, None, None, None, arrived],
        ):
            run.follow_minimap(frame, start)
        run.desktop.walk.assert_called_once()
        self.assertIs(run.lane_reading, arrived)
        self.assertEqual(run.desktop.capture.call_count, 4)
        # A distant screen edge in a zoomed preview is weaker evidence.
        run.walk_checked = True
        run.walk_steps = 1
        run.walk_distance = 150
        road = ([], [], {(73, y) for y in range(25, 53)}, (104, 78))
        self.assertFalse(run.approach_lane(road, before_vote=True))
        self.assertEqual(run.desktop.capture.call_count, 4)

    def test_missing_arrow_does_not_extend_walk_after_ballot_closes(self):
        from unittest.mock import Mock, patch

        from aa_cli.gameplay.positioning import _read_marker
        from tests.support.screens import game, prompt

        run = Mock()
        run.covered_view.return_value = False
        closed = game()
        run.desktop.capture.return_value = closed
        with patch("aa_cli.gameplay.positioning.map_approach", return_value=None):
            frame, step = _read_marker(run, prompt(), None)
        self.assertIs(frame, closed)
        self.assertIsNone(step)
        run.desktop.capture.assert_called_once()
        run.desktop.walk.assert_not_called()

    def test_stationary_marker_uses_click_to_move_once_without_jumping(self):
        from unittest.mock import Mock, patch

        from PIL import Image

        from aa_cli.gameplay.live import Run
        from aa_cli.vision.minimap import Approach

        clear = Image.new("RGB", (800, 600), "gray")
        run = Mock(early_route=None, keyboard_pending=False)
        run.clock.return_value = 0
        run.covered_view.return_value = False
        run.desktop.capture.return_value = clear
        run.walk_to_road.return_value = clear
        start = Approach(0, (0.5, 0.2667), (133, 75), 8.5, 15)
        after_detour = Approach(0.37, (0.35, 0.5), (99, 76), 3, 14)
        end = Approach(0.50, None, (85, 76), 2)
        with (
            patch("aa_cli.gameplay.positioning.pair", return_value=True),
            patch(
                "aa_cli.gameplay.positioning.map_approach", side_effect=[start, start, after_detour, end]
            ),
        ):
            self.assertIs(Run.follow_minimap(run, clear, start), clear)
        run.desktop.jump.assert_not_called()
        run.walk_to_road.assert_called_once_with(clear, start.target, None)
        self.assertEqual(run.desktop.walk.call_args.args[0], "A")
        self.assertIn("50.0%", run.lane_summary)

    def test_back_out_of_tree_before_vote(self):
        from unittest.mock import Mock, patch

        from PIL import Image

        from aa_cli.gameplay.live import Run
        from aa_cli.vision.minimap import Approach

        def center(name):
            frame = Image.new("RGB", (800, 600), "gray")
            with gameplay_image(FIXTURES / f"ant-{name}.png") as crop:
                frame.paste(crop, (345, 245))
            return frame

        clear, tree = center("clear"), center("tree")
        run = Mock(covered_view=Run.covered_view, early_route=None)
        run.clock.return_value = 0
        run.desktop.capture.side_effect = [tree, tree, clear]
        step = Approach(0.28, (0.30, 0.50), (100, 85), stride=4.8)
        with patch("aa_cli.gameplay.positioning.pair", return_value=True):
            self.assertIs(Run.follow_minimap(run, clear, step), clear)
        self.assertEqual([c.args for c in run.desktop.walk.call_args_list], [("A", 0.4), ("D", 0.4)])

    def test_cross_short_canopy_with_live_route(self):
        from unittest.mock import Mock, patch

        from PIL import Image

        from aa_cli.gameplay.live import Run
        from aa_cli.vision.minimap import approach

        def view(name, detail):
            frame = Image.new("RGB", (800, 600), "gray")
            root = FIXTURES
            with gameplay_image(root / f"lane-{name}.png") as crop:
                frame.paste(crop, (640, 440))
            with gameplay_image(root / f"ant-{detail}.png") as crop:
                frame.paste(crop, (345, 245))
            return frame

        start, tree, end = view("ant", "clear"), view("canopy", "tree"), view("bend", "clear")
        run = Mock(covered_view=Run.covered_view, early_route=None)
        run.clock.return_value = 0
        second = view("canopy2", "tree")
        # The last recorded clear view was only 31% along the path. There
        # must be a fourth forward command unless the ballot disappears.
        expired = end.copy()
        run.desktop.capture.side_effect = [tree, tree, second, second, end, expired]
        with patch("aa_cli.gameplay.positioning.pair", side_effect=lambda f: f is not expired):
            self.assertIs(Run.follow_minimap(run, start, approach(start)), expired)
        self.assertEqual(len(run.desktop.walk.call_args_list), 4)
        for call in run.desktop.walk.call_args_list:
            self.assertEqual(set(call.args[0]), {"A", "S"})
        self.assertIn("target 50% not reached", run.lane_summary)

    def test_fixed_edges_survive_summons_but_reject_camera_motion(self):
        from PIL import ImageChops

        from aa_cli.vision.pose import fixed_edges

        root = FIXTURES
        with (
            gameplay_image(root / "ant-flank0.png") as before,
            gameplay_image(root / "ant-flank1.png") as after,
        ):
            self.assertTrue(fixed_edges(before, after))
            self.assertFalse(fixed_edges(before, ImageChops.offset(after, 8, 0)))
            self.assertFalse(fixed_edges(before, ImageChops.offset(after, 0, 15)))
            after.paste("black", (500, 0, 800, 600))
            self.assertFalse(fixed_edges(before, after))

    def test_saved_terrain_drift_and_shared_hud(self):
        from PIL import ImageChops

        from aa_cli.vision.pose import aligned, close_view, terrain_pose

        root = REPORTS
        paths = [root / name for name in ("trial-Snowy-Town1.jpg", "trial-Shibuya-District1.jpg")]
        if not all(p.exists() for p in paths):
            self.skipTest("Local opening captures unavailable")
        with gameplay_image(paths[0]) as f, gameplay_image(paths[1]) as other:
            self.assertFalse(aligned(terrain_pose(f, other)))
            for dx, expected in [(6, True), (18, False)]:
                shifted = ImageChops.offset(f, dx, 0)
                self.assertEqual(close_view(f, shifted, terrain_pose(f, shifted)), expected)
