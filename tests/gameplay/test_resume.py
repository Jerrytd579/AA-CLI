"""Drive recovery through the live worker with a fake Windows player and clock."""

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, call, patch

from aa_cli.config.commands import RunOptions
from aa_cli.config.levels import Levels
from aa_cli.config.plan import Plan
from aa_cli.config.settings import Settings
from aa_cli.config.tasks import Task
from aa_cli.desktop.driver import LEFT_DOWN, LEFT_UP, PressRejected
from aa_cli.gameplay.checkpoints import QueueCheckpoint
from aa_cli.gameplay.errors import (
    CameraMismatch,
    LobbyReturn,
    NoPlacementSite,
    PlacementBlocked,
    ReplayReturn,
)
from aa_cli.gameplay.idle import JUMP_INTERVAL, PROBE_INTERVAL, STALL_LIMIT
from aa_cli.gameplay.recovery import complete_match
from aa_cli.gameplay.resume import (
    MAX_RETRIES,
    allowed_views,
    enter_with_recovery,
    read_view,
    recover_field,
    replay_eligible,
    replay_interrupted,
    wait_for_view,
)
from aa_cli.gameplay.session import Live
from aa_cli.gameplay.squad import Tower, Unit
from aa_cli.navigation.journey import enter_match
from aa_cli.navigation.lobby import LobbyScan, fixed_hall
from aa_cli.navigation.movement import WalkBlocked, checked_walk
from aa_cli.navigation.results import replay_match
from aa_cli.vision.field import Card, Hud, MatchOver
from aa_cli.vision.ryn import STORY_WALKS
from aa_cli.vision.scene import scene
from tests.support.clock import navigation_clock
from tests.support.screens import Lines, game, panel, prompt, word
from tests.support.terrain import battle
from tests.support.windows import Machine


class Resume(unittest.TestCase):
    def setUp(self):
        self.m = m = Machine()
        self.run = run = m.run
        self.field = m.frame = run.frame = battle(1)
        run.reader = Lines()
        run.visual_mode = True
        run.phase = "placing"
        run.initial = [Card.from_slot(1)]
        run.units = {1: Unit("Fighter", "ground")}
        run.map_frame = self.field
        run.reference = scene(self.field)
        run.blocked_report = Mock(side_effect=lambda error: f"Blocked | {error}")
        m.d.control = run.control
        self.enterContext(navigation_clock(lambda: m.time))
        self.enterContext(patch("aa_cli.desktop.driver.ImageGrab.grab", side_effect=m.capture))
        run.control.watch_input(STALL_LIMIT)
        m.on_tick = lambda: m.set() if m.time >= 90 else None

    def worker(self):
        """Use the ordinary Play/Repeat dispatch and result accounting without any real input."""
        run = self.run
        self.live = Live(None)
        self.live.session = run
        self.enterContext(patch("aa_cli.gameplay.live.Desktop", return_value=self.m.d))
        self.enterContext(patch("aa_cli.gameplay.live.Reader", return_value=run.reader))
        self.enterContext(patch.object(self.m.d, "fit"))
        self.entry = self.enterContext(patch("aa_cli.gameplay.live.enter_match"))
        self.replay = self.enterContext(patch("aa_cli.gameplay.live.replay_match"))
        self.saved = self.enterContext(patch("aa_cli.storage.history.save_match"))
        self.alerts = self.enterContext(patch("aa_cli.gameplay.alerts.AlertChannel.open")).return_value
        run.launched_match = True
        run.prepare_view = Mock()
        run.identify_team = Mock()
        run.board = Mock(return_value=Hud(None, run.initial, "", False))
        run.lane_overlay = set(), (104, 78)

    def lobby(self):
        """Place both cyan lobby icons and their matching labels on a new game view."""
        frame = game()
        frame.paste("#18faff", (62, 274, 110, 321))
        frame.paste("#18faff", (738, 455, 790, 499))
        self.run.reader.full.return_value = [word("Play", 0.1, 0.5)]
        self.run.reader.line = lambda f, box, score: "Areas" if box[0] == 741 else ""
        return frame

    def jumps(self, count):
        """Check the real Space key-down and key-up records and exclude any mouse action."""
        events = [c.args[1]._obj.ki for c in self.m.ui.SendInput.call_args_list]
        self.assertEqual([(e.wScan, e.dwFlags) for e in events], [(0x39, 8), (0x39, 10)] * count)
        self.m.ui.SetForegroundWindow.assert_not_called()
        self.m.ui.SetCursorPos.assert_not_called()
        self.assertFalse(self.m.held)

    def test_event_recovery_reads_each_lobby_picture_once_and_rechecks_the_next(self):
        frame = self.lobby()
        for level in ("Misty Village", "Heaven's Stadium Climb", "Summer Hunt"):
            with self.subTest(level=level):
                run = self.run
                run.level = level
                run.reader.full.reset_mock()
                allowed = allowed_views(run, 0, entry=True, selector=False)
                self.assertEqual(read_view(run, frame, allowed), ("lobby", None))
                run.reader.full.assert_called_once_with(frame)
                other = frame.copy()
                run.reader.full.return_value = [word("Purchase", 0.45, 0.4)]
                with self.assertRaisesRegex(ValueError, "purchase"):
                    read_view(run, other, allowed)
                self.assertEqual(run.reader.full.call_count, 2)
                frame = self.lobby()

    def test_frozen_view_skips_matching_but_a_result_or_disconnect_still_wins(self):
        from aa_cli.gameplay.watchdog import fingerprint

        run = self.run
        run.field_watch.frozen = True
        run.field_watch.picture = fingerprint(self.field)
        run.used.add((0.4, 0.5))
        run.field_shift = Mock()
        self.assertIsNone(read_view(run, self.field, {"result", "field"}))
        run.reader.full.assert_not_called()
        run.field_shift.assert_not_called()
        self.disconnect()
        self.assertEqual(read_view(run, self.field, {"field", "reconnect"}), ("reconnect", (0.62, 0.64)))
        run.check_match_end = Mock(side_effect=MatchOver("Victory"))
        self.assertEqual(read_view(run, self.field, {"result", "field"}), ("result", "Victory"))
        run.field_shift.assert_not_called()

    def test_scenery_features_belong_to_one_map_and_measurements_to_one_capture(self):
        from aa_cli.gameplay.observation import terrain_pair

        run = self.run
        with (
            patch("aa_cli.vision.pose._features") as features,
            patch("aa_cli.vision.pose._fit", return_value=None) as fit,
            patch("aa_cli.vision.pose.stable_patches", return_value=False),
            patch("aa_cli.vision.pose.fixed_edges", return_value=False),
            patch("aa_cli.vision.pose.field_offset", side_effect=[None, (0, 0), (8, 4)]) as offset,
        ):
            first = terrain_pair(run, self.field)
            self.assertFalse(first.close())
            self.assertIsNone(terrain_pair(run, self.field).offset)
            self.assertIsNone(first.pose)
            self.assertEqual((features.call_count, fit.call_count, offset.call_count), (2, 1, 1))
            other = self.field.copy()
            self.assertTrue(terrain_pair(run, other).close())
            self.assertEqual(features.call_count, 3)
            run.map_frame = self.field.copy()
            self.assertFalse(terrain_pair(run, other).close())
            self.assertEqual((features.call_count, fit.call_count, offset.call_count), (5, 3, 3))
        run.reset_match()
        self.assertIsNone(run.terrain_pair)
        self.jumps(0)

    def test_three_empty_passes_rebuild_from_new_field_and_finish_same_task(self):
        self.worker()
        m, run = self.m, self.run
        run.mode = "repeat"
        run.progress.options = RunOptions(runs=1)
        run.observe = Mock(return_value=Hud(None, run.initial, "", False))
        run._starting_site = Mock(side_effect=NoPlacementSite("no sites"))
        run._extend_ground = Mock()
        run.sites = []
        run.rejected[1].add((0.4, 0.4))
        run._yield_placement = Mock(return_value=False)
        original = run.place
        bounds = []

        def deploy():
            if not run.field_retries:
                try:
                    return original()
                except PlacementBlocked:
                    bounds.append(m.time)
                    raise
            self.assertFalse(run.rejected[1])
            self.assertFalse(run.placement_retries)
            self.assertEqual(run.control.stall_limit, STALL_LIMIT)
            self.assertFalse(run.recovering)
            bounds.append(m.time)
            run.record_tower(1, (0.42, 0.48))
            run.capped.add(1)

        run.place = Mock(side_effect=deploy)
        m.on_frame = lambda: game() if m.time < 30 else self.field
        with patch("aa_cli.gameplay.direct.manage", side_effect=MatchOver("Victory")) as manage:
            self.live._worker()
        self.assertEqual(run._starting_site.call_count, 3)
        self.assertEqual(run.board.call_count, 2)
        self.entry.assert_called_once_with(run)
        run.prepare_view.assert_called_once()
        manage.assert_called_once_with(run)
        self.replay.assert_called_once_with(run)
        self.saved.assert_called_once()
        self.assertEqual((run.completed, run.progress.wins, run.placed[1]), (1, 1, 1))
        stats = run.recovery_stats.total
        self.assertEqual((stats.incidents, stats.retries, stats.rate), (1, 1, "100.0%"))
        self.assertEqual(stats.causes["Placement"], 1)
        self.assertEqual(len(bounds), 2)
        self.assertAlmostEqual(stats.seconds, bounds[1] - bounds[0], delta=0.051)
        self.assertGreater(stats.seconds, PROBE_INTERVAL)
        self.assertTrue(run.task_complete)
        self.alerts.ended.assert_called_once_with(run, True)
        self.assertEqual(
            self.alerts.send.call_args_list,
            [call(run, "Waiting for recovery", problem=True), call(run, "Recovery confirmed")],
        )
        self.jumps(0)

    def test_short_interruption_uses_two_fresh_reads_before_rebuilding(self):
        run = self.run
        run.walk_distance = 160
        run.early_route = "old arrows"
        run.preview_base = self.field
        self.assertFalse(recover_field(run, WalkBlocked("interrupted stride"), mapped=False))
        self.assertEqual(len(self.m.grabs), 2)
        self.assertTrue(run.walk_checked and run.opening_scan_done)
        self.assertIsNone(run.early_route)
        self.assertIsNone(run.walk_distance)
        self.assertIsNone(run.preview_base)
        self.assertTrue(run.recheck_preview)
        run.blocked_report.assert_not_called()
        self.jumps(0)

    def test_failed_lane_walk_can_reach_original_start_prompt_without_clicking(self):
        self.run.phase = "opening"
        self.m.frame = prompt()
        self.assertFalse(recover_field(self.run, WalkBlocked("obstruction"), mapped=False))
        self.assertEqual(len(self.m.grabs), 2)
        self.assertTrue(self.run.walk_checked)
        self.assertFalse(self.run.saw_start)
        self.jumps(0)

    def test_wait_for_matching_camera_and_hotbar_keep_positions_and_schedules(self):
        run, m = self.run, self.m
        tower = Tower(1, (0.35, 0.4))
        run.manager.towers.append(tower)
        run.used.add(tower.point)
        run.placed[1] = 1
        run.phase = "abilities"
        schedule = run.manager.schedule
        m.on_frame = Mock(
            side_effect=[
                battle(1, turns=1),
                game(),
                battle(2),
                self.field,
                panel(True),
                self.field,
                self.field,
            ]
        )
        self.assertTrue(recover_field(run, CameraMismatch("camera drift"), mapped=True))
        self.assertGreater(m.time, 3 * PROBE_INTERVAL)
        self.assertEqual(run.phase, "abilities")
        self.assertIs(run.manager.towers[0], tower)
        self.assertIs(run.manager.schedule, schedule)
        self.assertEqual((run.placed[1], run.used), (1, {tower.point}))
        self.assertIsNone(run.next_idle_jump)
        self.jumps(0)

    def test_stalled_reader_can_resume_without_repeating_setup(self):
        self.worker()
        run, m = self.run, self.m
        m.on_tick = lambda: m.set() if m.time > STALL_LIMIT + 40 else None
        turns = []

        def place():
            turns.append(m.time)
            if len(turns) == 1:
                run.wait(STALL_LIMIT)
            raise MatchOver("Victory")

        run.place = place
        self.live._worker()
        self.assertEqual(len(turns), 2)
        run.prepare_view.assert_called_once()
        self.assertEqual(run.completed, 1)
        self.jumps(0)

    def test_repeat_resumes_after_ten_stationary_minutes_and_reaches_existing_goal(self):
        self.worker()
        run, m = self.run, self.m
        run.mode = "repeat"
        run.progress.options = RunOptions(runs=2)
        run.place = Mock(
            side_effect=[PlacementBlocked("unavailable"), MatchOver("Defeat"), MatchOver("Victory")]
        )
        m.on_tick = lambda: m.set() if m.time > JUMP_INTERVAL + 65 else None
        m.on_frame = lambda: game() if m.time < JUMP_INTERVAL + 10 else self.field
        self.live._worker()
        self.jumps(0)
        self.assertGreater(m.time, JUMP_INTERVAL)
        self.assertEqual((run.completed, run.progress.wins, run.progress.losses), (2, 1, 1))
        self.assertEqual(run.recovery_stats.total.outcomes, {"Result": 1})
        self.assertEqual(run.recovery_stats.total.rate, "—")
        self.assertEqual(run.progress.reason, "Run limit reached (2)")
        self.assertEqual(self.saved.call_count, 2)
        self.assertEqual(self.replay.call_count, 2)
        self.entry.assert_called_once_with(run)
        self.assertEqual(run.field_retries, 0)

    def test_failed_hall_walk_waits_for_original_lobby_then_takes_new_route(self):
        run, m = self.run, self.m
        run.phase = "entry"
        run.visual_mode = False
        run.initial = []
        lobby = self.lobby()
        m.on_frame = lambda: game() if m.time < 10 else lobby
        failed = WalkBlocked("No movement")
        with patch("aa_cli.navigation.journey.StageEntry.enter", side_effect=[failed, "arrived"]) as trip:
            self.assertEqual(enter_match(run), "arrived")
        self.assertEqual(trip.call_count, 2)
        self.assertGreater(m.time, PROBE_INTERVAL)
        self.assertTrue(run.navigating)
        self.assertEqual(run.lobby_scan.walk_retry, 1)
        self.assertFalse(run.recovering)
        self.assertEqual(run.completed, 0)
        run.blocked_report.assert_called_once_with(failed)
        self.jumps(0)

    def test_late_selector_returns_to_selection_without_another_walk(self):
        run, m = self.run, self.m
        run.phase = "entry"
        m.frame = game()
        run.reader.full.return_value = [word("Select a World", 0.5, 0.2)]
        trip = Mock(side_effect=[WalkBlocked("stuck"), "selector"])
        self.assertEqual(enter_with_recovery(run, trip, selector=True), "selector")
        self.assertEqual(len(m.grabs), 2)
        self.jumps(0)

    def test_partial_hall_walk_resets_via_play_before_alternate_route(self):
        run = self.run
        run.lobby_scan = LobbyScan(walk_retry=1)
        hall = [word("Empty", 0.4, 0.3)]
        menu = [word("Select a World", 0.5, 0.2)]
        with (
            patch("aa_cli.navigation.lobby.click_play", return_value=([], True)) as play,
            patch("aa_cli.navigation.lobby.enter_hall", return_value=hall) as enter,
            patch("aa_cli.navigation.lobby.walk_to_room", return_value=menu) as walk,
        ):
            fixed_hall(run, hall)
        play.assert_called_once_with(run, allow_direct=False)
        enter.assert_called_once_with(run)
        self.assertEqual(walk.call_args.args[1], STORY_WALKS[1])
        self.jumps(0)

    def test_failed_opening_walk_does_not_repeat_spawn_or_solo_check(self):
        self.worker()
        run = self.run
        first = run.board.return_value
        run.board.side_effect = [WalkBlocked("interrupted turn"), first]
        run.place = Mock(side_effect=MatchOver("Victory"))
        self.live._worker()
        self.assertEqual(run.board.call_count, 2)
        run.prepare_view.assert_called_once()
        run.place.assert_called_once()
        self.assertTrue(run.walk_checked)
        self.assertEqual(run.completed, 1)
        self.jumps(0)

    def test_movement_error_preserves_cancellation_and_releases_keys(self):
        m, run = self.m, self.run
        m.ui.SendInput.side_effect = [0]
        with self.assertRaisesRegex(WalkBlocked, "W press"):
            checked_walk(run, "W", 1)
        self.assertFalse(m.held)
        m.ui.SendInput.side_effect = m.keyboard
        m.on_tick = m.set
        with self.assertRaises(InterruptedError):
            checked_walk(run, "W", 1)
        self.assertFalse(m.held)

    def test_only_an_explicitly_rejected_button_down_can_retry_placement(self):
        run, m = self.run, self.m
        m.ui.SendInput.side_effect = [0, 0]
        with self.assertRaises(PressRejected) as rejected:
            m.d.send_mouse(LEFT_DOWN)
        with self.assertRaises(OSError) as ambiguous:
            m.d.send_mouse(LEFT_UP)
        self.assertNotIsInstance(ambiguous.exception, PressRejected)
        previous = (1, (0.5, 0.6), 0)
        run.pending_attempt = (1, (0.4, 0.3), 1)
        with (
            patch.object(m.d, "confirmed_click", side_effect=rejected.exception),
            self.assertRaises(PlacementBlocked),
        ):
            run._commit_preview(1, run.initial[0], (0.4, 0.3), self.field, None, previous)
        self.assertEqual(run.pending_attempt, previous)
        self.assertIsNone(run.unresolved_click)

    def test_waiting_for_result_after_retry_ceiling_records_one_result(self):
        self.worker()
        run, m = self.run, self.m
        run.place = Mock(side_effect=PlacementBlocked("still blocked"))

        def result(frame):
            if m.time > 43:
                raise MatchOver("Defeat")

        run.check_match_end = result
        self.live._worker()
        self.assertEqual(run.place.call_count, 1 + MAX_RETRIES)
        self.assertEqual(run.field_retries, MAX_RETRIES)
        self.assertEqual((run.completed, run.progress.losses), (1, 1))
        self.saved.assert_called_once()
        self.replay.assert_called_once_with(run)
        self.assertFalse(run.recovering)
        run.reset_match()
        self.assertEqual(run.field_retries, 0)
        self.jumps(0)

    def test_lobby_is_a_transition_only_for_eligible_repeat_routes(self):
        run, m = self.run, self.m
        run.mode = "repeat"
        m.frame = self.lobby()
        run.placed[1] = 1
        with self.assertRaises(LobbyReturn):
            recover_field(run, CameraMismatch("no map"), mapped=True)
        self.assertEqual(run.placed[1], 1)
        self.assertEqual(run.completed, 0)
        run.mode = "play"
        m.on_tick = lambda: m.set() if m.time > 20 else None
        with self.assertRaises(InterruptedError):
            recover_field(run, CameraMismatch("no map"), mapped=True)
        self.assertFalse(run.recovering)
        self.jumps(0)

    def test_legend_can_leave_stationary_wait_for_a_verified_lobby_without_counting_a_win(self):
        run, m = self.run, self.m
        run.level = "Magic Hills (Legend) Act 2"
        run.mode = "repeat"
        run.progress.options = RunOptions(wins=1)
        lobby = self.lobby()
        m.on_frame = lambda: game() if m.time < 8 else lobby
        with self.assertRaises(LobbyReturn):
            recover_field(run, CameraMismatch("changed view"), mapped=True)
        self.assertGreater(m.time, PROBE_INTERVAL)
        self.assertEqual((run.completed, run.progress.wins), (0, 0))
        self.assertFalse(run.recovering)
        self.jumps(0)

    def test_recovered_queue_advances_only_after_a_real_result(self):
        self.worker()
        run, m = self.run, self.m
        root = Path(self.enterContext(TemporaryDirectory()))
        self.live.settings = run.settings = Settings.load(root)
        tasks = [
            Task.parse(line, Levels(root), Plan())
            for line in ("infinite Planet Greenie", "daily challenge")
        ]
        run.queue_position = (1, 2)
        run.checkpoint = QueueCheckpoint(root, tasks)
        run.place = Mock(side_effect=[PlacementBlocked("stuck"), MatchOver("Victory")])
        self.alerts.options.events = "issues"
        positions = []

        def view():
            positions.append(run.checkpoint.read().task)
            return game() if m.time < 5 else self.field

        def second(task):
            self.assertEqual(task.checkpoint.read().task, 2)
            self.assertIs(task.desktop, m.d)
            self.assertEqual(run.completed, 1)
            self.assertEqual(task.field_retries, 0)
            return str(complete_match(task, MatchOver("Victory")))

        m.on_frame = view
        with (
            patch("aa_cli.gameplay.handoff.return_lobby") as leave,
            patch("aa_cli.gameplay.handoff.clear_lobby", return_value=True),
            patch("aa_cli.modes.challenge.challenges", side_effect=second) as next_task,
        ):
            self.live._worker(tasks)
        self.assertEqual(set(positions), {1})
        self.assertEqual(self.live.session.queue_position, (2, 2))
        self.assertIs(self.live.session.recovery_stats, run.recovery_stats)
        self.assertEqual(run.recovery_stats.total.incidents, 1)
        self.assertFalse(run.checkpoint.path.exists())
        leave.assert_called_once_with(run, dismiss=None)
        next_task.assert_called_once()
        self.alerts.send.assert_called_once_with(run, "Waiting for recovery", problem=True)
        self.alerts.ended.assert_called_once_with(self.live.session, True)
        self.jumps(0)

    def test_goals_recording_and_unsafe_actions_cannot_open_a_retry_loop(self):
        run = self.run
        for error in (ValueError("launch unconfirmed"), RuntimeError("reader broke"), InterruptedError()):
            trip = Mock(side_effect=error)
            with self.assertRaises(type(error)):
                enter_with_recovery(run, trip)
            trip.assert_called_once()
        for owner, key in (
            (run, "task_complete"),
            (run.progress, "reason"),
            (run.progress, "finish_requested"),
        ):
            with patch.object(owner, key, True), self.assertRaises(PlacementBlocked):
                recover_field(run, PlacementBlocked("unavailable"), mapped=True)
        run.control.watch_input(None)
        with self.assertRaises(WalkBlocked):
            enter_with_recovery(run, Mock(side_effect=WalkBlocked("offline")))
        self.assertFalse(self.m.grabs)
        self.jumps(0)

    def test_pause_between_samples_requires_two_new_views_after_resume(self):
        run, m = self.run, self.m
        times = []
        m.on_frame = lambda: times.append(m.time) or self.field

        def tick():
            run.control.pause(1.2 < m.time < 8)
            if m.time > 35:
                m.set()

        m.on_tick = tick
        recover_field(run, PlacementBlocked("interrupted"), mapped=True)
        self.assertGreaterEqual(times[-2], 8 + PROBE_INTERVAL)
        self.assertGreaterEqual(times[-1] - times[-2], 0.39)
        self.jumps(0)

    def test_changed_player_ends_recovery_without_rebinding(self):
        m, run = self.m, self.run
        m.frame = game()

        def tick():
            if m.time >= 5:
                m.pid[44] = 910

        m.on_tick = tick
        with self.assertRaisesRegex(InterruptedError, "Original Roblox player"):
            recover_field(run, CameraMismatch("shifted"), mapped=True)
        self.assertFalse(run.recovering)
        self.assertEqual(run.field_retries, 0)
        self.assertEqual(m.d.window.pid, 900)
        self.jumps(0)

    def test_unchanged_wide_client_can_resume_without_a_refit(self):
        m, run = self.m, self.run
        m.box = m.d.box = (40, 50, 1024, 720)
        m.frame = self.field.resize(m.box[2:])
        recover_field(run, PlacementBlocked("covered"), mapped=True)
        self.assertEqual(run.field_retries, 1)
        self.assertEqual(len(m.grabs), 2)
        m.ui.SetWindowPos.assert_not_called()
        self.jumps(0)

    def test_new_aspect_ratio_waits_for_a_compatible_size(self):
        m, run = self.m, self.run
        m.box = (20, 30, 1024, 720)

        def tick():
            if m.time > 25:
                m.box = (20, 30, 960, 720)
            if m.time > 60:
                m.set()

        m.on_tick = tick
        m.on_frame = lambda: self.field.resize(m.box[2:])
        recover_field(run, PlacementBlocked("changed"), mapped=True)
        self.assertGreater(m.time, 25)
        self.assertEqual(m.d.box[2:], (960, 720))
        self.assertEqual(run.field_retries, 1)
        m.ui.SetWindowPos.assert_not_called()
        self.jumps(0)

    def test_held_keys_focus_loss_and_unreadable_frames_delay_recovery(self):
        m, run = self.m, self.run
        m.held.add("W")
        times = []

        def tick():
            if m.time >= 10:
                m.held.discard("W")
            m.foreground = 55 if 10 <= m.time < 21 else 44
            if m.time > 65:
                m.set()

        def read():
            times.append(m.time)
            if 29 <= m.time <= 35:
                raise OSError("temporary capture failure")
            return self.field

        m.on_frame, m.on_tick = read, tick
        recover_field(run, PlacementBlocked("hotbar"), mapped=True)
        self.assertGreater(times[-2], 40)
        self.assertEqual(run.field_retries, 1)
        self.jumps(0)

    def test_stop_during_second_probe_does_not_resume_or_trigger_another_fallback(self):
        self.worker()
        run, m = self.run, self.m
        run.place = Mock(side_effect=PlacementBlocked("hotbar"))
        m.on_frame = lambda: game() if m.time < 5 else self.field
        self.live.thread = Mock()
        m.on_tick = lambda: self.live.finish() if m.time > 16.2 else None
        self.live._worker()
        self.assertTrue(m.is_set())
        self.assertFalse(run.recovering)
        self.assertEqual(run.completed, 0)
        self.assertIsNone(run.control.stall_limit)
        run.place.assert_called_once()
        self.replay.assert_not_called()
        self.jumps(0)

    def test_unreadable_placement_counter_only_allows_results(self):
        run, m = self.run, self.m
        point = (0.4, 0.5)
        run._remember_press(1, point, None)
        run.check_match_end = Mock(side_effect=[None, None, MatchOver("Victory"), MatchOver("Victory")])
        with self.assertRaisesRegex(MatchOver, "Victory"):
            recover_field(run, PlacementBlocked("interrupted result"), mapped=True)
        self.assertEqual(run.field_retries, 0)
        self.assertEqual(run.pending_attempt[:2], (1, point))
        self.assertEqual(run.placed[1], 0)
        self.assertGreater(m.time, PROBE_INTERVAL)
        self.jumps(0)

    def test_postponement_does_not_erase_an_uncounted_press(self):
        run, m = self.run, self.m
        run._remember_press(1, (0.4, 0.5), None)
        run.postpone_placement(1)
        m.on_tick = lambda: m.set() if m.time > 20 else None
        with self.assertRaises(InterruptedError):
            recover_field(run, PlacementBlocked("unknown count"), mapped=True)
        self.assertEqual(run.uncounted_slots, {1})
        self.assertIn(1, run.placement_retries)
        self.assertEqual(run.field_retries, 0)
        self.jumps(0)

    def disconnect(self):
        """Give the player a central modal, with the usual Leave and Reconnect controls."""
        modal = game()
        modal.paste("#343434", (226, 205, 575, 400))
        modal.paste("white", (311, 297, 386, 306))
        self.run.reader.full.return_value = [
            word("Disconnected", 0.5, 0.35),
            word("Leave", 0.38, 0.64),
            word("Reconnect", 0.62, 0.64),
        ]
        return modal

    def test_disconnect_during_stationary_wait_requests_once_and_verifies_lobby(self):
        run, m = self.run, self.m
        run.mode = "repeat"
        run.field_retries = MAX_RETRIES
        modal = self.disconnect()
        m.on_frame = lambda: modal if m.time > 12 else game()
        with (
            patch.object(m.d, "confirmed_click", side_effect=lambda point, verify: verify(modal)) as click,
            patch(
                "aa_cli.gameplay.recovery.confirmed_lobby", side_effect=[True, False, True, True]
            ) as check,
            self.assertRaises(LobbyReturn),
        ):
            recover_field(run, PlacementBlocked("lost lane"), mapped=True)
        self.assertEqual(click.call_count, 1)
        self.assertEqual(click.call_args.args[0], (0.62, 0.64))
        self.assertEqual(check.call_count, 4)
        self.assertEqual((run.completed, run.field_retries), (0, MAX_RETRIES))
        self.assertEqual(run.phase, "placing")
        self.jumps(0)

    def test_transient_or_incomplete_disconnect_cannot_press(self):
        run, m = self.run, self.m
        run.mode = "repeat"
        m.frame = self.disconnect()
        run.reader.full.return_value.pop()
        with patch.object(m.d, "confirmed_click") as click, self.assertRaises(InterruptedError):
            recover_field(run, PlacementBlocked("interruption"), mapped=True)
        click.assert_not_called()
        self.jumps(0)

    def test_dialog_changed_on_hover_waits_for_safe_field(self):
        run, m = self.run, self.m
        run.mode = "repeat"
        m.frame = self.disconnect()

        def hover(point, verify):
            m.frame = self.field
            run.reader.full.return_value = []
            self.assertFalse(verify(self.field))
            return False

        with patch.object(m.d, "confirmed_click", side_effect=hover) as click:
            self.assertFalse(recover_field(run, PlacementBlocked("interruption"), mapped=True))
        self.assertEqual(click.call_count, 1)
        self.assertEqual(run.lobby_retries, 0)
        self.jumps(0)

    def test_repeat_returns_to_same_stage_after_lobby_between_two_results(self):
        self.worker()
        run, m = self.run, self.m
        run.mode = "repeat"
        run.progress.options = RunOptions(runs=2)
        run.play_field = Mock(side_effect=[MatchOver("Defeat"), MatchOver("Victory")])
        m.frame = self.lobby()
        run.read = Mock(return_value=[word("Play", 0.1, 0.5)])

        def result(worker):
            if worker.mode == "repeat":
                worker.frame = m.frame
                replay_match(worker)

        self.replay.side_effect = result
        self.live._worker()
        self.assertEqual(run.progress.reason, "Run limit reached (2)")
        self.assertEqual((run.completed, run.progress.losses, run.progress.wins), (2, 1, 1))
        self.assertEqual(self.entry.call_count, 2)
        self.assertEqual(self.saved.call_count, 2)
        self.assertEqual(run.recovery_stats.total.retries, 1)
        self.jumps(0)

    def test_lobby_during_replay_rejects_transient_frame_and_open_selectors(self):
        run, m = self.run, self.m
        run.mode, run.phase, run.completed = "repeat", "replay", 1
        lobby = self.lobby()
        m.on_frame = Mock(side_effect=[lobby, game()])
        self.assertTrue(replay_interrupted(run, lobby))
        run.reader.full.return_value = [word("Select a World", 0.5, 0.2)]
        m.on_frame = lambda: lobby
        self.assertTrue(replay_interrupted(run, lobby))
        self.assertEqual(run.lobby_retries, 0)
        self.jumps(0)

    def test_public_wait_and_unverified_or_protected_replays_never_restart_from_lobby(self):
        run = self.run
        run.mode, run.phase, run.completed = "repeat", "replay", 1
        lobby = self.lobby()
        run.multiplayer = True
        self.assertFalse(replay_interrupted(run, lobby))
        run.multiplayer = False
        for key, value in (
            ("mode", "play"),
            ("phase", "entry"),
            ("completed", 0),
            ("recording", Mock()),
            ("level", "Dungeon"),
            ("level", "Puppet Portal"),
            ("level", "My Infinite"),
            ("lobby_retries", 2),
        ):
            with self.subTest(key=key), patch.object(run, key, value):
                self.assertFalse(replay_eligible(run))
                self.assertFalse(replay_interrupted(run, lobby))
        run.progress.finish_requested = True
        self.assertFalse(replay_eligible(run))
        self.jumps(0)

    def test_replay_disconnect_checks_two_dialogs_hover_and_lobby_before_return(self):
        run, m = self.run, self.m
        run.mode, run.phase, run.completed = "repeat", "replay", 1
        modal = m.frame = self.disconnect()
        with (
            patch.object(m.d, "confirmed_click", side_effect=lambda point, verify: verify(modal)) as click,
            patch(
                "aa_cli.gameplay.recovery.confirmed_lobby", side_effect=[True, False, True, True]
            ) as check,
            self.assertRaises(ReplayReturn),
        ):
            replay_interrupted(run, modal)
        self.assertEqual(click.call_count, 1)
        self.assertEqual(check.call_count, 4)
        self.assertEqual(run.completed, 1)
        run.reader.full.return_value.pop()
        with patch.object(m.d, "confirmed_click") as click:
            self.assertTrue(replay_interrupted(run, modal))
            click.assert_not_called()

    def test_submitted_replay_can_wait_out_blackout_without_another_press(self):
        run, m = self.run, self.m
        run.mode, run.phase, run.completed = "repeat", "replay", 1
        run.read = Mock(side_effect=[[], PlacementBlocked("Still loading")])
        m.on_frame = lambda: prompt() if m.time > 9 else game()
        with (
            patch.object(m.d, "confirmed_click", return_value=True) as click,
            patch.object(m.d, "aim"),
            patch("aa_cli.navigation.results.replay_strip", return_value=True),
        ):
            replay_match(run)
        click.assert_called_once()
        self.assertTrue(run.prestart and run.launched_match)
        self.assertEqual(run.completed, 1)
        self.assertEqual(run.phase, "replay")
        self.jumps(0)

    def test_late_replay_cannot_inherit_an_old_wave_or_launch_without_a_press(self):
        run = self.run
        run.mode, run.phase, run.completed = "repeat", "replay", 1
        error = PlacementBlocked("Still loading")
        run.read = Mock(side_effect=error)
        with self.assertRaises(PlacementBlocked):
            replay_match(run)
        with self.assertRaises(InterruptedError):
            wait_for_view(run, error, 0, replay=True)
        self.assertFalse(run.launched_match)
        self.assertFalse(run.prestart)
        self.assertEqual(run.completed, 1)

    def test_finish_at_replay_hover_withholds_new_match(self):
        run, m = self.run, self.m
        run.mode, run.phase, run.completed = "repeat", "replay", 1
        run.read = Mock(return_value=[])

        def hover(point, verify):
            run.progress.finish_requested = True
            self.assertFalse(verify(run.frame))
            return False

        with (
            patch.object(m.d, "confirmed_click", side_effect=hover) as click,
            patch("aa_cli.navigation.results.replay_strip", return_value=True),
            self.assertRaises(InterruptedError),
        ):
            replay_match(run)
        click.assert_called_once()
        self.assertEqual(run.completed, 1)
        self.jumps(0)

    def test_entry_play_and_exhausted_budget_never_reconnect(self):
        def options(entry=False):
            return allowed_views(self.run, 0, entry=entry, selector=False)

        self.assertNotIn("reconnect", options())
        self.run.mode = "repeat"
        self.assertNotIn("reconnect", options(True))
        self.assertIn("reconnect", options())
        self.run.lobby_retries = 2
        self.assertNotIn("reconnect", options())

    def rehearse_receipt(self, readings):
        """Supply new hotbar fractions and fail on any attempt to click the game world."""
        run = self.run
        card = run.initial[0]

        def click(point, verify):
            self.assertEqual(point, (card.x, card.y))
            return verify(self.m.frame)

        self.card_click = self.enterContext(patch.object(run.desktop, "confirmed_click", side_effect=click))
        self.cancel_preview = self.enterContext(patch.object(run.desktop, "deselect"))
        self.enterContext(patch("aa_cli.gameplay.resume.selection_count", side_effect=readings))

    def test_audited_card_recovers_postponed_placement_without_a_map_click(self):
        run = self.run
        site = (0.42, 0.4)
        run.card_counts[1] = (0, 3)
        run._remember_press(1, site, None)
        run.postpone_placement(1)
        self.rehearse_receipt([(1, 3), (1, 3)])
        self.assertTrue(recover_field(run, PlacementBlocked("lost count"), mapped=True))
        self.assertEqual((run.placed[1], run.used, run.card_counts[1]), (1, {site}, (1, 3)))
        self.assertFalse(run.uncounted_slots or run.uncounted_sites or run.placement_retries)
        self.assertEqual([tower.point for tower in run.manager.towers], [site])
        self.card_click.assert_called_once()
        self.cancel_preview.assert_called_once()
        self.jumps(0)

    def test_first_copy_needs_persistent_change_and_two_fraction_readings(self):
        run = self.run
        run.launched_match = True
        run._remember_press(1, (0.5, 0.5), None, self.field)
        self.rehearse_receipt([(1, 4), (1, 4)])
        with patch("aa_cli.gameplay.resume.persistent_unit", side_effect=[False, True]) as proof:
            self.assertTrue(recover_field(run, PlacementBlocked("no count"), mapped=True))
        self.assertEqual(proof.call_count, 2)
        self.assertEqual(run.placed[1], 1)
        self.card_click.assert_called_once()
        self.jumps(0)

    def test_ambiguous_counter_limits_rechecks_and_preserves_evidence(self):
        run = self.run
        run.card_counts[1] = (0, 3)
        run._remember_press(1, (0.42, 0.4), None)
        self.rehearse_receipt([(1, 3), (0, 3), (1, 4), (2, 3)])
        with self.assertRaises(InterruptedError):
            recover_field(run, PlacementBlocked("lost count"), mapped=True)
        self.assertEqual(self.card_click.call_count, MAX_RETRIES)
        self.assertEqual(self.cancel_preview.call_count, MAX_RETRIES)
        self.assertEqual(run.placed[1], 0)
        self.assertEqual(run.uncounted_slots, {1})
        self.jumps(0)

    def test_two_uncounted_presses_cannot_own_one_late_increase(self):
        run = self.run
        run.card_counts[1] = (0, 3)
        run._remember_press(1, (0.42, 0.4), None)
        run._remember_press(1, (0.52, 0.4), None)
        self.assertNotIn("field", allowed_views(run, 0, entry=False, selector=False))
        self.assertFalse(run.uncounted_sites)
        self.assertTrue(run.uncounted_slots)
        run.reset_match()
        self.assertFalse(run.uncounted_slots)

    def test_late_counter_during_fresh_hover_credits_old_site_without_second_press(self):
        run = self.run
        old, new = (0.42, 0.4), (0.61, 0.48)
        run._remember_press(1, old, (0, 3))
        run.postpone_placement(1)
        self.assertTrue(recover_field(run, PlacementBlocked("lost preview"), mapped=True))
        self.assertEqual(run.held_clicks[1], (1, old, (0, 3)))
        run.reopen_slot(1)
        sent = []

        def click(point, verify):
            if verify(self.field):
                sent.append(point)
                return True
            return False

        with (
            patch.object(run.desktop, "confirmed_click", side_effect=click),
            patch.object(run.desktop, "deselect"),
            patch("aa_cli.gameplay.placement.selection_count", side_effect=[None, (1, 3)]) as count,
        ):
            for _ in range(2):
                run._commit_preview(
                    1, run.initial[0], new, self.field, Hud(None, run.initial, "", False, True), None
                )
        self.assertEqual(count.call_count, 2)
        self.assertEqual(sent, [])
        self.assertEqual(run.used, {old})
        self.assertEqual(run.placed[1], 1)
        self.assertIsNone(run.unresolved_click)
        self.assertFalse(run.retry_receipts)
        self.jumps(0)
