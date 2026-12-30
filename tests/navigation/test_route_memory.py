"""Check hall preferences and bounded keyboard detours using screen and input doubles."""

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from unittest.mock import Mock, patch

from PIL import Image

from aa_cli.cli import Shell
from aa_cli.config.settings import Settings
from aa_cli.gameplay.live import Run
from aa_cli.navigation.lobby import LobbyScan, fixed_hall, measured_walk
from aa_cli.navigation.movement import WalkBlocked
from aa_cli.storage.route_memory import HISTORY, ROUTES, RouteMemory
from aa_cli.vision.minimap import Approach
from aa_cli.vision.ryn import STORY_WALKS
from tests.support.screens import word

HALL = [word("Empty", 0.4, 0.3)]
MENU = [word("Select a World", 0.5, 0.2)]


class HallHistory(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.run = Run(Settings.load(self.root), "Snowy Town Infinite", Event(), mode="repeat")
        self.run.route_memory = self.memory = RouteMemory.load(self.root)
        self.run.desktop = Mock()
        self.run.frame = Image.new("RGB", (800, 600), "gray")
        self.run.words = HALL

    def test_failed_walk_reenters_hall_and_success_guides_next_session(self):
        def walk(run, route, index):
            reached = index == 2
            run.walk_monitor.events.append(
                dict(outcome="selector" if reached else "changed", all_down=True)
            )
            return MENU if reached else HALL

        with (
            patch("aa_cli.navigation.lobby.walk_to_room", side_effect=walk) as walking,
            patch("aa_cli.navigation.lobby.click_play", return_value=([], True)) as play,
            patch("aa_cli.navigation.lobby.enter_hall", return_value=HALL) as enter,
        ):
            fixed_hall(self.run, HALL)
            self.assertEqual(self.memory.history, [[1, False], [2, True]])
            self.run.route_memory = RouteMemory.load(self.root)
            fixed_hall(self.run, HALL)
        self.assertEqual([c.args[1] for c in walking.call_args_list], [*STORY_WALKS, STORY_WALKS[1]])
        play.assert_called_once_with(self.run, allow_direct=False)
        enter.assert_called_once()

    def test_retry_avoids_last_attempt_even_when_previously_reliable(self):
        for _ in range(6):
            self.memory.observe(2, True)

        def blocked(*args):
            self.run.walk_monitor.events.append(dict(outcome="still", all_down=True))
            raise WalkBlocked("No movement")

        with (
            patch("aa_cli.navigation.lobby.walk_to_room", side_effect=blocked),
            self.assertRaises(WalkBlocked),
        ):
            fixed_hall(self.run, HALL)
        self.assertEqual(self.memory.history[-1], [2, False])
        self.run.lobby_scan = LobbyScan(walk_retry=1)
        with (
            patch("aa_cli.navigation.lobby.walk_to_room", return_value=MENU) as walking,
            patch("aa_cli.navigation.lobby.click_play", return_value=([], True)) as play,
            patch("aa_cli.navigation.lobby.enter_hall", return_value=HALL),
        ):
            fixed_hall(self.run, HALL)
        play.assert_called_once_with(self.run, allow_direct=False)
        self.assertEqual(walking.call_args.args[2], 3)

    def test_open_menu_stale_traces_interruptions_and_errors_never_train(self):
        events = self.run.walk_monitor.events
        events.append(dict(outcome="selector", all_down=True))
        fixed_hall(self.run, MENU)
        for outcome, down, resumed, words in (
            (None, True, False, MENU),
            ("selector", False, False, MENU),
            ("selector", True, True, MENU),
            ("unknown", True, False, HALL),
            ("error", True, False, HALL),
            ("changed", True, False, []),
        ):

            def walk(*args):
                if outcome:
                    events.append(dict(outcome=outcome, all_down=down))
                    del events[:-12]
                if resumed:
                    self.run.window_resumes += 1
                if outcome == "error":
                    raise WalkBlocked("Rejected")
                return words

            with patch("aa_cli.navigation.lobby.walk_to_room", side_effect=walk):
                if outcome == "error":
                    with self.assertRaises(WalkBlocked):
                        measured_walk(self.run, STORY_WALKS[0], 1, self.memory)
                else:
                    measured_walk(self.run, STORY_WALKS[0], 1, self.memory)
        self.assertFalse(self.memory.path.exists())
        self.assertEqual(self.memory.history, [])

    def test_partial_hold_or_rejected_second_leg_cannot_train_a_failure(self):
        def interrupted(*args):
            self.run.walk_monitor.events.append(
                dict(outcome="changed", all_down=True, hold_ms=450, requested_ms=1600)
            )
            return HALL

        def rejected(*args):
            self.run.walk_monitor.events.append(dict(outcome="changed", all_down=True))
            raise WalkBlocked("Second leg failed") from OSError("No input")

        with patch("aa_cli.navigation.lobby.walk_to_room", side_effect=interrupted):
            measured_walk(self.run, STORY_WALKS[0], 1, self.memory)
        with (
            patch("aa_cli.navigation.lobby.walk_to_room", side_effect=rejected),
            self.assertRaises(WalkBlocked),
        ):
            measured_walk(self.run, STORY_WALKS[0], 1, self.memory)
        self.assertFalse(self.memory.history)

    def test_limits_controls_and_bad_files(self):
        for _ in range(HISTORY + 2):
            self.memory.observe(1, False)
        shell = Shell(self.run.settings)
        self.addCleanup(shell.close)
        self.assertIn(f"0/{HISTORY}", shell.execute(["routes"]))
        self.assertIn("off", shell.execute(["routes", "off"]))
        off = RouteMemory.load(self.root)
        off.observe(1, True)
        self.assertEqual(off.order(), ROUTES)
        self.assertEqual(off.order(1), (2, 3, 1))
        self.assertIn("2, 3, 1", shell.execute(["routes", "on"]))
        self.assertIn("0/0", shell.execute(["routes", "clear"]))
        with self.assertRaises(ValueError):
            shell.execute(["routes", "delete"])
        path = self.memory.path
        bad = '{"version":1,"enabled":true,"history":[["W",true]]}'
        path.write_text(bad)
        with self.assertLogs("aa_cli.storage.route_memory", level="WARNING"):
            data = RouteMemory.load(self.root)
            data.observe(2, True)
            with patch.object(self.memory, "save", side_effect=OSError):
                self.memory.observe(3, True)
        self.assertEqual(data.order(), ROUTES)
        self.assertEqual(path.read_text(), bad)

    def test_first_stride_pace_stays_local_to_this_session_and_track(self):
        """An unrelated layout or disabled route memory must use the normal first stride."""
        from aa_cli.gameplay.positioning import _initial_speed

        trace = Mock()
        step = Approach(0, (0.66, 0.52), (12, 9), trace=trace)
        self.assertEqual(_initial_speed(self.memory, step), 12)
        self.memory.last_lane = trace, 14.5
        trace.agrees.return_value = True
        self.assertEqual(_initial_speed(self.memory, step), 14.5)
        trace.agrees.return_value = False
        self.assertEqual(_initial_speed(self.memory, step), 12)
        self.memory.save()
        self.assertIsNone(RouteMemory.load(self.root).last_lane)
        self.memory.enabled = False
        trace.agrees.return_value = True
        self.assertEqual(_initial_speed(self.memory, step), 12)


class KeyboardDetour(unittest.TestCase):
    def setUp(self):
        self.frame = Image.new("RGB", (800, 600), "gray")
        self.run = run = Mock(early_route=None, settings=None)
        run.route_memory = RouteMemory(Path("."))
        run.plan.click_to_move = False
        run.clock.return_value = 0
        run.covered_view.return_value = False
        run.desktop.capture.return_value = self.frame
        self.start = Approach(0, (0.5, 0.26), (133, 75), 8.5, 15)
        self.vote = self.enterContext(patch("aa_cli.gameplay.positioning.pair", return_value=True))
        self.arrow = self.enterContext(patch("aa_cli.gameplay.positioning.map_approach"))
        self.enterContext(patch("aa_cli.gameplay.positioning.missed_walk"))

    def walk(self):
        Run.follow_minimap(self.run, self.frame, self.start)
        self.run.walk_to_road.assert_not_called()
        return [c.args[0] for c in self.run.desktop.walk.call_args_list]

    def test_fresh_marker_after_one_sidestep_changes_next_direction(self):
        after = Approach(0.37, (0.35, 0.5), (128, 76), 3, 14)
        end = Approach(0.50, None, (85, 76), 2)
        self.arrow.side_effect = [self.start, self.start, after, end]
        self.assertEqual(self.walk(), ["W", "W", "D", "A"])
        self.assertLessEqual(self.run.desktop.walk.call_args_list[2].args[1], 0.32)
        self.run.desktop.jump.assert_not_called()
        self.assertIs(self.run.lane_reading, end)

    def test_no_second_sidestep_when_wall_remains(self):
        self.arrow.return_value = self.start
        self.assertEqual(self.walk(), ["W", "W", "D"])

    def test_disabled_route_memory_keeps_original_behavior(self):
        self.run.route_memory.enabled = False
        self.arrow.return_value = self.start
        self.assertEqual(self.walk(), ["W", "W"])

    def test_closed_vote_stops_before_detour(self):
        self.vote.side_effect = [True, True, True, False]
        self.arrow.return_value = self.start
        self.assertEqual(self.walk(), ["W", "W"])

    def test_missing_arrow_stops_before_detour(self):
        self.arrow.side_effect = [self.start, None, None, None, None]
        self.assertEqual(self.walk(), ["W", "W"])
