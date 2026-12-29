"""Run the live worker against a simulated clock and Windows keyboard."""

import threading
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from PIL import Image, ImageDraw

from aa_cli.config.levels import MISTY_ROUTES, Levels
from aa_cli.config.plan import Plan
from aa_cli.config.settings import Settings
from aa_cli.config.tasks import Task
from aa_cli.desktop.driver import DockLink
from aa_cli.gameplay.direct import manage
from aa_cli.gameplay.idle import JUMP_INTERVAL, STALL_LIMIT, can_jump, idle_jump, wait_for_recovery
from aa_cli.gameplay.live import Run
from aa_cli.gameplay.session import Live
from aa_cli.navigation.movement import WalkBlocked
from aa_cli.vision.field import Card, Hud, MatchOver
from tests.support.clock import navigation_clock
from tests.support.screens import game, panel
from tests.support.terrain import battle
from tests.support.windows import Machine


class Inactivity(unittest.TestCase):
    def setUp(self):
        self.m = m = Machine()
        m.frame = game()
        m.d.control = m.run.control
        self.live = Live(None)
        self.live.session = m.run
        self.enterContext(navigation_clock(lambda: m.time))
        self.enterContext(patch("aa_cli.desktop.driver.ImageGrab.grab", side_effect=m.capture))
        self.enterContext(patch("aa_cli.gameplay.live.Desktop", return_value=m.d))
        self.enterContext(patch("aa_cli.gameplay.live.Reader", return_value=m.run.reader))
        self.enterContext(patch.object(m.d, "fit"))
        self.entry = self.enterContext(patch("aa_cli.gameplay.live.enter_match"))
        self.alerts = self.enterContext(patch("aa_cli.gameplay.alerts.AlertChannel.open")).return_value
        # Bound every simulated wait, including regressions that never jump.
        m.on_tick = lambda: m.set() if m.time >= 2 * JUMP_INTERVAL else None

    def assert_jumps(self, count):
        """Only paired Space scans may reach the simulated keyboard."""
        packets = [c.args[1]._obj.ki for c in self.m.ui.SendInput.call_args_list]
        self.assertEqual([(p.wScan, p.dwFlags) for p in packets], [(0x39, 8), (0x39, 10)] * count)
        self.assertFalse(self.m.held)
        self.m.ui.SetForegroundWindow.assert_not_called()
        self.m.ui.SetCursorPos.assert_not_called()

    def test_failed_play_placement_saves_and_alerts_then_stops(self):
        m, run = self.m, self.m.run
        run.initial = [Card.from_slot(2)]
        run.frame = m.frame
        run.visual_mode = True
        run.phase = "placing"
        run.observe = Mock(return_value=Hud(100, [], "", False))
        run.play_field = run.place
        run.click_report = Mock(return_value="Blocked | Hotbar readings changed | test diagnostic")
        run.save_match = Mock()
        with self.assertLogs(level="ERROR"):
            self.live._worker()
        run.save_match.assert_called_once()
        self.alerts.ended.assert_called_once_with(run, False)
        self.assertLess(m.time, 1)
        self.assert_jumps(0)
        run.observe.assert_called_once()
        self.assertIn("Hotbar readings changed", run.click_report.call_args.args[0])
        self.assertIn("test diagnostic", run.message)
        self.assertEqual(run.completed, 0)

    def test_misty_pad_recovers_without_a_jump_even_after_a_bad_capture(self):
        run = self.m.run
        run.level = MISTY_ROUTES["misty day"]
        run.message = "Waiting for the selector"
        run.desktop = self.m.d
        resumed = ("misty", ("selector", "daystage"))
        probe = Mock(side_effect=[OSError("Temporary capture failure"), None, resumed])
        self.assertEqual(wait_for_recovery(run, probe=probe), resumed)
        self.assertEqual(probe.call_count, 3)
        self.assert_jumps(0)

    def test_misty_stage_mismatch_stops_on_the_pad(self):
        run = self.m.run
        run.level = MISTY_ROUTES["misty"]
        run.mode = "repeat"
        run.frame = self.m.frame
        with (
            patch("aa_cli.modes.misty.farm", side_effect=ValueError("Stage changed")),
            self.assertLogs(level="ERROR"),
        ):
            self.live._worker()
        self.assertIn("Stage changed", run.message)
        self.assertFalse(run.recovering)
        self.assert_jumps(0)

    def test_repeat_walk_failure_before_first_board_uses_walk_report(self):
        run = self.m.run
        run.mode = "repeat"
        run.frame = self.m.frame
        run.walk_monitor.report = Mock(return_value="Blocked | Hall walk failed")
        self.entry.side_effect = WalkBlocked("No motion")
        with self.assertLogs(level="ERROR"):
            self.live._worker()
        run.walk_monitor.report.assert_called_once_with(run, "Blocked | No motion")
        stats = run.recovery_stats.total
        self.assertEqual(stats.outcomes, {"Blocked": 1})
        self.assertEqual(stats.causes, {"Movement": 1})
        self.assertEqual(stats.retries, 0)
        self.assertLess(stats.seconds, 1)
        self.entry.assert_called_once()
        self.assertIsNone(run.next_idle_jump)
        self.assert_jumps(0)

    def test_no_confirmed_positions_is_a_blocked_run(self):
        run = self.m.run
        run.play_field = lambda: manage(run)
        with self.assertLogs(level="ERROR"):
            self.live._worker()
        self.assertIn("No confirmed map positions", run.message)
        self.assert_jumps(0)

    def test_unexpected_error_and_failed_diagnostic_do_not_repeat_the_route(self):
        run = self.m.run
        run.frame = self.m.frame
        run.click_report = Mock(side_effect=ValueError("unwritable evidence"))
        self.entry.side_effect = RuntimeError("reader broke")
        with self.assertLogs(level="ERROR"):
            self.live._worker()
        self.entry.assert_called_once()
        self.assertIn("reader broke", run.message)
        self.assert_jumps(0)

    def test_observation_only_loop_stops_without_jumping(self):
        def stuck(run):
            for _ in range(4):
                run.desktop.capture()
                run.wait(STALL_LIMIT / 3)

        self.entry.side_effect = stuck
        with self.assertLogs(level="ERROR"):
            self.live._worker()
        self.assertIn("No gameplay input", self.m.run.message)
        self.assert_jumps(0)

    def test_capture_loop_without_wait_releases_dock_on_stop(self):
        m = self.m
        link = m.run.dock_link = DockLink(101)
        link.target = (m.d.window, m.d.box)

        def busy(run):
            run.desktop.capture()
            m.time += STALL_LIMIT + 1
            run.desktop.capture()
            self.fail("Stalled input was not detected.")

        self.entry.side_effect = busy
        with self.assertLogs(level="ERROR"):
            self.live._worker()
        self.assertIn("No gameplay input", m.run.message)
        self.assertFalse(link.lock.locked())
        self.assert_jumps(0)

    def test_queue_failure_preserves_task_and_sends_one_issue_alert(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        self.live.settings = Settings.load(root)
        tasks = [
            Task.parse(line, Levels(root), Plan())
            for line in ("infinite Snowy Town --solo", "daily challenge")
        ]
        with patch("aa_cli.gameplay.session.threading.Thread.start"):
            self.live.start_queue(tasks)
        run = self.live.session
        run.cancel = run.control.cancel = self.m
        self.entry.side_effect = WalkBlocked("No motion")
        with self.assertLogs(level="ERROR"), patch("aa_cli.gameplay.handoff.return_lobby") as leave:
            self.live._worker(tasks)
        self.assertIs(self.live.session, run)
        self.assertEqual(run.checkpoint.read().task, 1)
        self.entry.assert_called_once()
        leave.assert_not_called()
        self.alerts.ended.assert_called_once_with(run, None)
        self.assert_jumps(0)

    def test_actions_and_time_given_to_operator_do_not_count_as_stalls(self):
        m = self.m
        m.run.control.watch_input(STALL_LIMIT)
        m.time = STALL_LIMIT - 1
        m.d.jump()
        m.run.wait(10)
        m.run.control.pause(True)
        m.on_tick = lambda: m.run.control.pause(False) if m.time > 2 * STALL_LIMIT else None
        m.run.wait(0)
        self.assertGreater(m.run.control.idle, STALL_LIMIT - 10)
        m.run.wait(10)
        self.assert_jumps(1)

    def idle_field(self):
        """Start a verified, quiet field on the simulated clock."""
        m = self.m
        m.frame = battle(1)
        m.run.control.watch_input(STALL_LIMIT)
        m.run.phase = "abilities"
        self.assertFalse(idle_jump(m.run, can_jump))
        return m

    def test_recent_input_and_pause_extend_the_first_ten_minutes(self):
        m = self.idle_field()
        m.time = 590
        m.run.control.record_press()
        m.time = 601
        self.assertFalse(idle_jump(m.run, can_jump))
        m.run.control.pause(True)
        m.on_tick = lambda: m.run.control.pause(False) if m.time >= 641 else None
        m.run.control.checkpoint()
        m.time = 1229
        self.assertFalse(idle_jump(m.run, can_jump))
        self.assert_jumps(0)
        m.time = 1231
        self.assertTrue(idle_jump(m.run, can_jump))
        self.assertFalse(idle_jump(m.run, can_jump))
        self.assert_jumps(1)
        m.time += JUMP_INTERVAL
        self.assertTrue(idle_jump(m.run, can_jump))
        self.assert_jumps(2)

    def test_operator_activity_restarts_ten_minutes_even_when_the_input_tick_wraps(self):
        stamp = 0xFFFFFFFE

        def last_input(ptr):
            ptr._obj.tick = stamp
            return 1

        self.m.ui.GetLastInputInfo.side_effect = last_input
        m = self.idle_field()
        stamp = 8
        m.time = 599
        self.assertFalse(idle_jump(m.run, can_jump))
        m.time = 1198
        m.run.control.check_stall()
        self.assertFalse(idle_jump(m.run, can_jump))
        self.assert_jumps(0)
        m.on_tick = lambda: None
        m.time = 1199
        self.assertTrue(idle_jump(m.run, can_jump))
        self.assert_jumps(1)

    def test_operator_input_during_final_frame_check_cancels_space(self):
        m = self.idle_field()
        m.time = JUMP_INTERVAL

        def activity(frame):
            m.d.input_stamp = Mock(return_value=17)
            return True

        self.assertFalse(idle_jump(m.run, activity))
        self.assertFalse(idle_jump(m.run, can_jump))
        self.assert_jumps(0)

    def test_summer_card_or_result_arriving_during_the_final_check_blocks_space(self):
        from tests.support.events import summer_ballot

        m = self.idle_field()
        m.time = JUMP_INTERVAL
        m.frame = summer_ballot(battle(1))
        self.assertFalse(idle_jump(m.run, can_jump))
        m.frame = battle(1)
        for x, color in ((160, (0, 255, 0)), (340, (255, 255, 0)), (510, (0, 255, 255))):
            m.frame.putpixel((x, 107), color)
        self.assertFalse(idle_jump(m.run, can_jump))
        self.assert_jumps(0)

    def test_operator_controls_and_pending_work_prevent_space(self):
        m = self.idle_field()
        m.time = JUMP_INTERVAL
        m.held.add(chr(0x12))
        self.assertFalse(idle_jump(m.run, can_jump))
        m.held.clear()
        m.run.recovering = True
        self.assertFalse(idle_jump(m.run, can_jump))
        m.run.recovering = False
        m.run.control.pause(True)
        self.assertFalse(idle_jump(m.run, can_jump))
        m.run.control.pause(False)
        m.set()
        self.assertFalse(idle_jump(m.run, can_jump))
        self.assert_jumps(0)

    def test_dungeon_key_scans_cannot_jump_at_five_minutes(self):
        from aa_cli.modes.dungeon import keys
        from tests.support.events import lobby

        m = self.m
        m.run.level = "Dungeon Keys"
        m.run.mode = "repeat"
        m.frame = lobby()
        m.run.control.watch_input(STALL_LIMIT)
        attempts = []

        def scan(run):
            attempts.append(m.time)
            if len(attempts) == 4:
                raise InterruptedError
            if m.time <= JUMP_INTERVAL:
                self.assert_jumps(0)
            return 0

        with (
            patch.object(keys, "scan", side_effect=scan),
            patch.object(keys, "confirmed_lobby", return_value=True),
            self.assertRaises(InterruptedError),
        ):
            keys.collect(m.run)
        self.assertEqual(attempts[:3], [0, 300, 600])
        self.assert_jumps(1)

    def test_finished_field_disarms_when_new_work_arrives(self):
        m = self.idle_field()
        run = m.run
        run.phase = "abilities"
        run.deployed = Mock(return_value=True)
        obs = Hud(400, [], "", False)
        m.time = JUMP_INTERVAL
        for key, value in (
            ("phase", "entry"),
            ("phase", "placing"),
            ("pending_attempt", (1, (0.5, 0.5))),
            ("uncounted_slots", {2}),
            ("pending_ritual", object()),
            ("loss_sent", True),
            ("result_confirmed", True),
        ):
            run.next_idle_jump = m.time
            with self.subTest(key=key), patch.object(run, key, value):
                self.assertFalse(run.jump_due(obs))
                self.assertIsNone(run.next_idle_jump)
        self.assertFalse(run.jump_due(obs))
        self.assert_jumps(0)

    def test_deferred_elfy_switch_requires_a_full_interval_after_completion(self):
        from aa_cli.gameplay.squad import Tower

        m = self.idle_field()
        run = m.run
        run.deployed = Mock(return_value=True)
        chain = run.manager.elfy
        chain.group = tuple(Tower(1, (x, 0.45), maxed=True) for x in (0.40, 0.44, 0.48, 0.52))
        chain.index, chain.started, chain.cycles = 1, 10, 11
        m.time = 600
        obs = Hud(400, [], "", False)
        self.assertFalse(run.manager.schedule.upcoming(run, 3))
        self.assertFalse(run.jump_due(obs))
        self.assertIsNone(run.next_idle_jump)
        chain.index = 4
        self.assertFalse(run.jump_due(obs))
        self.assertEqual(run.next_idle_jump, 1200)
        self.assert_jumps(0)

    def test_original_process_gone_ends_wait_even_with_another_app_in_front(self):
        m = self.m
        m.foreground = 55
        m.pid[44] = 300
        wait_for_recovery(m.run, probe=Mock())
        self.assertEqual(m.time, 0)
        self.assert_jumps(0)
        self.assertIn("closed", m.run.message)

    def test_stop_while_paused_never_sends_input(self):
        m = self.m
        m.run.control.pause(True)
        m.on_tick = self.live.stop
        with self.assertRaises(InterruptedError):
            wait_for_recovery(m.run, probe=Mock())
        self.assert_jumps(0)
        self.assertLess(m.time, 0.1)

    def test_stop_during_key_down_releases_space(self):
        self.m.on_tick = self.live.stop
        with self.assertRaises(InterruptedError):
            self.m.d.jump(verify=lambda f: True)
        self.assert_jumps(1)
        self.assertAlmostEqual(self.m.time, 0.075)

    def test_rejected_release_retries_only_key_up(self):
        m = self.m
        attempts = []

        def send(count, ptr, size):
            attempts.append(ptr._obj.ki.dwFlags)
            if len(attempts) == 2:
                raise OSError("transient key release failure")
            return m.keyboard(count, ptr, size)

        m.ui.SendInput.side_effect = send
        m.on_tick = self.live.stop
        with self.assertRaises(InterruptedError):
            m.d.jump(verify=lambda f: True)
        self.assertEqual(attempts, [8, 10, 10])
        self.assertFalse(m.held)

    def test_legend_selector_error_stops_at_the_original_menu(self):
        run = self.m.run
        run.level = "Virtual Dungeon (Legend) Act 1"
        run.mode = "repeat"
        self.entry.side_effect = ValueError("Cannot read Virtual Dungeon")
        with self.assertLogs(level="ERROR"):
            self.live._worker()
        self.assertIn("Cannot read Virtual Dungeon", run.message)
        self.assertLess(self.m.time, 1)
        self.assert_jumps(0)

    def test_finish_during_recovery_does_not_wait_for_a_result(self):
        self.live.thread = Mock()
        self.m.run.recovering = True
        self.live.finish()
        self.assertTrue(self.m.is_set())

    def test_unsafe_views_are_rechecked_without_a_click(self):
        notice = game()
        draw = ImageDraw.Draw(notice)
        draw.rectangle((230, 213, 567, 403), fill="#343434")
        draw.text((300, 290), "Disconnected", fill="white")
        m = self.idle_field()
        m.time = JUMP_INTERVAL
        for f in (Image.new("RGB", (800, 600)), panel(True), notice, game()):
            m.frame = f
            self.assertFalse(idle_jump(m.run, can_jump))
        self.assert_jumps(0)
        m.frame = battle(1)
        self.assertTrue(idle_jump(m.run, can_jump))
        self.assert_jumps(1)

    def test_success_interrupt_and_explicit_limits_never_enter_recovery(self):
        self.m.run.save_match = Mock()
        with patch("aa_cli.gameplay.resume.wait_for_recovery") as fallback:
            for result in ("Done", MatchOver("Victory"), InterruptedError("Stopped")):
                self.m.run.play_field = Mock(side_effect=[result])
                self.live._worker()
            for option in ("reason", "finish_requested"):
                self.m.run.task_complete = False
                self.m.run.progress.reason = ""
                setattr(self.m.run.progress, option, True)
                self.entry.side_effect = ValueError("cleanup")
                with self.assertLogs(level="ERROR"):
                    self.live._worker()
            fallback.assert_not_called()
        self.assert_jumps(0)

    def test_failed_preflight_and_recordings_exit(self):
        with patch("aa_cli.gameplay.resume.wait_for_recovery") as fallback, self.assertLogs(level="ERROR"):
            with patch.object(self.m.d, "fit", side_effect=ValueError("No usable player")):
                self.live._worker()
            self.entry.side_effect = RuntimeError("test failure")
            for option in ("recording", "placements_only", "positions_from"):
                run = self.live.session = Run(None, self.m.run.level, threading.Event())
                setattr(run, option, Mock())
                self.live._worker()
                if option == "recording":
                    run.recording.save.assert_called_once()
            fallback.assert_not_called()
        self.assert_jumps(0)
