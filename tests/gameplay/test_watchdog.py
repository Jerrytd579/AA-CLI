"""Exercise the real field timers and recovery path without waiting or generating live input."""

from unittest import TestCase
from unittest.mock import Mock, patch

from aa_cli.desktop.control import InputStalled
from aa_cli.gameplay.idle import JUMP_INTERVAL, STALL_LIMIT
from aa_cli.gameplay.resume import recover_field
from aa_cli.gameplay.squad import Tower
from aa_cli.gameplay.watchdog import FROZEN_SECONDS, SAMPLE_SECONDS, UPGRADE_SECONDS
from aa_cli.vision.field import Card, Hud
from tests.support.clock import navigation_clock
from tests.support.screens import Lines
from tests.support.terrain import battle
from tests.support.windows import Machine


class FieldTimers(TestCase):
    def setUp(self):
        self.machine = m = Machine()
        self.enterContext(navigation_clock(lambda: m.time))
        self.enterContext(patch("aa_cli.desktop.driver.ImageGrab.grab", side_effect=m.capture))
        self.run = run = m.run
        m.frame = run.frame = battle(1)
        run.reader = Lines()
        run.phase, run.visual_mode, run.mode = "placing", True, "repeat"
        run.initial = [Card.from_slot(1)]
        run.last_hud = Hud(None, run.initial, "", False)
        m.d.control = run.control
        run.control.watch_input(STALL_LIMIT)
        run.blocked_report = Mock(return_value="Waiting")
        self.watch = run.field_watch

    def tick(self, seconds, *, moving=False):
        """Give the monitor an existing field sample. Only the central scene changes."""
        self.machine.time = seconds
        if moving:
            self.run.frame.paste((seconds % 253, 25, 70), (276, 243, 375, 330))
        self.watch.observe(self.run)

    def test_repeated_clicks_do_not_mask_unfinished_work_or_cause_idle_jumps(self):
        run = self.run
        run.next_idle_jump = JUMP_INTERVAL
        for seconds in range(0, STALL_LIMIT, SAMPLE_SECONDS):
            run.control.record_press()
            self.tick(seconds, moving=True)
            run.jump_due(run.last_hud)
        self.assertEqual(self.machine.ui.SendInput.call_count, 0)
        run.control.check_stall()
        with self.assertRaisesRegex(InputStalled, "No new wave"):
            self.tick(STALL_LIMIT, moving=True)

    def test_frozen_picture_waits_for_two_changed_views_then_resumes_same_match(self):
        run, m = self.run, self.machine
        run.phase = "abilities"
        tower = Tower(1, (0.4, 0.45), maxed=True)
        run.manager.towers = [tower]
        run.map_frame = m.frame
        run.field_shift = Mock(return_value=False)
        for t in range(0, FROZEN_SECONDS, SAMPLE_SECONDS):
            self.tick(t)
        with self.assertRaisesRegex(InputStalled, "unchanged") as stalled:
            self.tick(FROZEN_SECONDS)
        changed = m.frame.copy()
        changed.paste("gold", (370, 491, 392, 505))
        m.on_frame = lambda: changed if m.time >= FROZEN_SECONDS + 10 else m.frame
        m.on_tick = lambda: m.set() if m.time > FROZEN_SECONDS + 45 else None
        self.assertTrue(recover_field(run, stalled.exception, mapped=True))
        self.assertGreater(m.time, FROZEN_SECONDS + 10)
        self.assertEqual(run.field_retries, 1)
        self.assertEqual(run.completed, 0)
        self.assertIs(run.manager.towers[0], tower)
        self.assertFalse(self.watch.frozen)
        self.assertEqual(run.recovery_stats.pending.kind, "Stall")
        self.tick(FROZEN_SECONDS + 60)
        self.assertIsNotNone(run.recovery_stats.pending)
        run.last_wave_number = 6
        self.tick(FROZEN_SECONDS + 80)
        self.assertEqual(run.recovery_stats.total.outcomes, {"Resumed": 1})
        m.ui.SetCursorPos.assert_not_called()

    def test_changing_boss_after_max_and_clean_wave_advance_are_not_stalls(self):
        self.run.phase = "abilities"
        self.run.level = "Summer Hunt"
        self.run.manager.towers = [Tower(1, (0.4, 0.45), maxed=True)]
        for t in range(0, 2 * STALL_LIMIT, SAMPLE_SECONDS):
            self.tick(t, moving=True)
        self.run.reset_match()
        self.assertIsNot(self.run.field_watch, self.watch)
        self.assertIsNone(self.run.field_watch.best)

    def test_confirmed_counts_reset_budget_but_a_repeated_old_wave_does_not(self):
        run = self.run
        run.last_wave_number = 2
        for t in range(0, STALL_LIMIT * 2, SAMPLE_SECONDS):
            if t == 600:
                run.placed[1] = 1
            if t == 1200:
                run.last_wave_number = 3
            self.tick(t, moving=True)
        with self.assertRaises(InputStalled):
            for t in range(1440, 1921, SAMPLE_SECONDS):
                run.last_wave_number = 3 if t % 2 else 2
                self.tick(t, moving=True)

    def test_pause_handoff_and_interrupted_sampling_do_not_establish_a_freeze(self):
        self.tick(0)
        self.run.control.idle = 4000
        self.tick(4001)
        self.tick(4300)
        self.assertEqual(self.watch.still_since, 300)
        self.run.last_hud = Hud(None, [], "", True)
        self.tick(4320)
        self.assertIsNone(self.watch.picture)

    def test_no_watch_in_replay_preview_record_or_after_stop(self):
        run = self.run
        for key, value in (
            ("recording", Mock()),
            ("mode", "preview"),
            ("recovering", True),
            ("placements_only", True),
            ("positions_from", "old.zip"),
            ("phase", "entry"),
            ("loss_sent", True),
            ("result_confirmed", True),
        ):
            with self.subTest(key=key), patch.object(run, key, value):
                self.tick(30)
                self.assertIsNone(self.watch.best)
        run.control.watch_input(None)
        self.tick(45)
        self.assertIsNone(self.watch.best)
        run.control.watch_input(STALL_LIMIT)
        run.cancel.set()
        self.tick(60)
        self.assertIsNone(self.watch.best)

    def test_unanswered_upgrade_bursts_ignore_click_count_and_allow_income_waits(self):
        run = self.run
        run.phase = "abilities"
        tower = Tower(1, (0.4, 0.45))
        for t in range(0, 2 * UPGRADE_SECONDS, 10):
            self.machine.time = t
            tower.income_wait = (t + 5, run.frame) if t % 100 == 0 else None
            self.watch.upgrade_visit(run, tower, None)
        tower.income_wait = None
        with self.assertRaisesRegex(InputStalled, "upgrade visits"):
            for t in range(240, 400, 10):
                self.machine.time = t
                tower.upgrades += 10
                self.watch.upgrade_visit(run, tower, None)

    def test_existing_infinite_timeout_can_recover_and_excludes_pauses(self):
        run, m = self.run, self.machine
        run.reader.wave = "Wave 19"
        for t in range(0, 480, 30):
            run.control.idle = 500 if t >= 150 else 0
            m.time = t + run.control.idle
            run.check_progress()
        m.time = 980
        with self.assertRaisesRegex(InputStalled, "Wave 19"):
            run.check_progress()
        self.assertTrue(self.watch.awaiting)

    def test_other_modes_share_wave_reader_and_respect_ability_deadlines(self):
        run = self.run
        run.level = "Misty Village Night Stage"
        run.reader.wave = "Wave 11"
        with patch.object(run.manager.schedule, "upcoming", return_value=True):
            run.check_progress()
        self.assertIsNone(run.last_wave_number)
        run.check_progress()
        self.assertEqual(run.last_wave_number, 11)
