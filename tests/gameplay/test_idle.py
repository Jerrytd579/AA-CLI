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
from aa_cli.gameplay.idle import JUMP_INTERVAL, STALL_LIMIT, can_jump, keep_alive
from aa_cli.gameplay.live import Run
from aa_cli.gameplay.session import Live
from aa_cli.navigation.movement import WalkBlocked
from aa_cli.vision.field import Card, Hud, MatchOver
from tests.support.clock import navigation_clock
from tests.support.screens import game, panel
from tests.support.windows import Machine


class JumpFallback(unittest.TestCase):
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

    def test_failed_play_placement_saves_and_alerts_before_first_jump(self):
        m, run = self.m, self.m.run
        run.initial = [Card.from_slot(2)]
        run.frame = m.frame
        run.visual_mode = True
        run.phase = "placing"
        run.observe = Mock(return_value=Hud(100, [], "", False))
        run.play_field = run.place
        run.click_report = Mock(return_value="Blocked | Hotbar readings changed | test diagnostic")
        run.save_match = Mock()
        times = []

        def active_window():
            run.save_match.assert_called_once()
            self.alerts.ended.assert_called_once_with(run, False)
            times.append(m.time)
            return m.frame

        m.on_frame = active_window
        with self.assertLogs(level="ERROR"):
            self.live._worker()
        self.assertAlmostEqual(times[0], 0.05)
        self.assertAlmostEqual(times[1] - times[0], 600.075)
        self.assert_jumps(2)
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
        self.assertEqual(keep_alive(run, probe=probe), resumed)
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
        self.assertFalse(run.jump_fallback)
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
        self.assertGreaterEqual(stats.seconds, 2 * JUMP_INTERVAL)
        self.entry.assert_called_once()
        self.assertIsNone(run.next_idle_jump)
        self.assert_jumps(2)

    def test_no_confirmed_positions_is_a_blocked_run(self):
        run = self.m.run
        run.play_field = lambda: manage(run)
        with self.assertLogs(level="ERROR"):
            self.live._worker()
        self.assertIn("No confirmed map positions", run.message)
        self.assert_jumps(2)

    def test_unexpected_error_and_failed_diagnostic_do_not_repeat_the_route(self):
        run = self.m.run
        run.frame = self.m.frame
        run.click_report = Mock(side_effect=ValueError("unwritable evidence"))
        self.entry.side_effect = RuntimeError("reader broke")
        with self.assertLogs(level="ERROR"):
            self.live._worker()
        self.entry.assert_called_once()
        self.assertIn("reader broke", run.message)
        self.assert_jumps(2)

    def test_observation_only_loop_reaches_fallback(self):
        def stuck(run):
            for _ in range(4):
                run.desktop.capture()
                run.wait(STALL_LIMIT / 3)

        self.entry.side_effect = stuck
        with self.assertLogs(level="ERROR"):
            self.live._worker()
        self.assertIn("No gameplay input", self.m.run.message)
        self.assert_jumps(1)

    def test_capture_loop_without_wait_releases_dock_before_fallback(self):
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
        self.assert_jumps(1)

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
        self.assert_jumps(2)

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

    def test_guard_waits_out_focus_resize_and_held_modifiers(self):
        m = self.m
        m.foreground = 55

        def tick():
            if m.time >= 20:
                m.set()
            elif m.time >= 15:
                m.held.discard(chr(0x12))
            elif m.time >= 5:
                m.foreground = 44
                m.box = (32, 48, 800, 600)
                m.held.add(chr(0x12))

        m.on_tick = tick
        keep_alive(m.run)
        self.assertEqual(m.box, m.d.box)
        self.assert_jumps(1)

    def test_original_process_gone_ends_wait_even_with_another_app_in_front(self):
        m = self.m
        m.foreground = 55
        m.pid[44] = 300
        keep_alive(m.run)
        self.assertEqual(m.time, 0)
        self.assert_jumps(0)
        self.assertIn("closed", m.run.message)

    def test_window_lost_during_key_down_never_repeats_a_delivered_press(self):
        m = self.m

        def tick():
            m.foreground = 55 if m.held else 44
            if m.time > 20:
                m.set()

        m.on_tick = tick
        keep_alive(m.run)
        self.assert_jumps(1)

    def test_pause_across_due_time_resumes_with_one_fresh_jump(self):
        m = self.m
        times = []
        m.on_frame = lambda: times.append(m.time) or m.frame

        def tick():
            m.run.control.pause(590 <= m.time < 630)
            if m.time > 645:
                m.set()

        m.on_tick = tick
        keep_alive(m.run)
        self.assert_jumps(2)
        self.assertEqual(times[0], 0)
        self.assertGreaterEqual(times[1], 630)
        self.assertLess(times[1], 631)

    def test_capture_error_retries_after_a_delay(self):
        m = self.m
        m.on_frame = Mock(side_effect=[OSError("temporary capture failure"), m.frame])
        m.on_tick = lambda: m.set() if m.time > 32 else None
        keep_alive(m.run)
        self.assertEqual(m.on_frame.call_count, 2)
        self.assert_jumps(1)

    def test_stop_while_paused_never_sends_input(self):
        m = self.m
        m.run.control.pause(True)
        m.on_tick = self.live.stop
        keep_alive(m.run)
        self.assert_jumps(0)
        self.assertLess(m.time, 0.1)

    def test_stop_during_key_down_releases_space(self):
        self.m.on_tick = self.live.stop
        keep_alive(self.m.run)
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
        keep_alive(m.run)
        self.assertEqual(attempts, [8, 10, 10])
        self.assertFalse(m.held)

    def test_live_thread_stops_promptly_between_jumps_even_while_paused(self):
        m = self.m
        released = threading.Event()

        def desktop(cancel):
            m.d.cancel = cancel
            return m.d

        def send(count, ptr, size):
            result = m.keyboard(count, ptr, size)
            if not m.held:
                released.set()
            return result

        m.ui.SendInput.side_effect = send
        self.entry.side_effect = WalkBlocked("No motion")
        with patch("aa_cli.gameplay.live.Desktop", side_effect=desktop), self.assertLogs(level="ERROR"):
            self.live.start(m.run.level, "repeat")
            self.addCleanup(self.live.stop)
            self.assertTrue(released.wait(2))
            self.assertTrue(self.live.active)
            self.assertIn("Jump only", self.live.message)
            self.live.pause(True)
            self.assertIn("Paused", self.live.message)
            self.live.stop()
            self.live.thread.join(2)
            self.assertFalse(self.live.active)
        self.assert_jumps(1)

    def test_finish_during_fallback_does_not_wait_for_a_result(self):
        self.live.thread = Mock()
        self.m.run.jump_fallback = True
        self.live.finish()
        self.assertTrue(self.m.is_set())

    def test_unsafe_views_are_rechecked_without_a_click(self):
        notice = game()
        draw = ImageDraw.Draw(notice)
        draw.rectangle((230, 213, 567, 403), fill="#343434")
        draw.text((300, 290), "Disconnected", fill="white")
        frames = [Image.new("RGB", (800, 600)), panel(True), notice, game()]
        self.assertEqual([can_jump(frame) for frame in frames], [False, False, False, True])
        self.m.on_frame = lambda: frames.pop(0)
        self.m.on_tick = lambda: self.m.set() if self.m.time > 40 else None
        keep_alive(self.m.run)
        self.assertFalse(frames)
        self.assert_jumps(1)

    def test_success_interrupt_and_explicit_limits_never_arm_jump_only_mode(self):
        self.m.run.save_match = Mock()
        with patch("aa_cli.gameplay.session.keep_alive") as fallback:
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
        with patch("aa_cli.gameplay.session.keep_alive") as fallback, self.assertLogs(level="ERROR"):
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
