"""Keyboard packet layout, movement decisions and the one-key hall diagnostic."""

import ctypes
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image, ImageChops, ImageDraw
from prompt_toolkit.document import Document

from aa_cli.cli import Shell
from aa_cli.config.settings import Settings
from aa_cli.desktop.control import MovementHeld
from aa_cli.desktop.driver import Input, KeyboardInput
from aa_cli.navigation.lobby import check_walk, fixed_hall, walk_approach, walk_to_room
from aa_cli.navigation.movement import WalkBlocked, WalkMonitor, scene_changes
from aa_cli.terminal import Menu
from aa_cli.vision.ryn import STORY_WALKS
from tests.support.clock import navigation_clock
from tests.support.screens import word
from tests.support.windows import HALL, Machine


def scenery():
    image = Image.new("RGB", (800, 600), "#385269")
    draw = ImageDraw.Draw(image)
    for x in range(65, 740, 35):
        draw.rectangle((x, 88, x + 11, 460), fill="#ddb078")
    return image


class Walking(unittest.TestCase):
    def setUp(self):
        self.m = m = Machine()
        self.tmp = self.enterContext(tempfile.TemporaryDirectory())
        m.run.settings = Settings.load(self.tmp)
        self.enterContext(navigation_clock(lambda: m.time))
        self.enterContext(patch("aa_cli.desktop.driver.ImageGrab.grab", side_effect=m.capture))
        self.enterContext(patch("ctypes.get_last_error", return_value=5, create=True))
        m.frame = scenery()

    def test_one_forward_hold_adds_d_without_stopping_for_scans(self):
        m = self.m
        samples, packets = [], []

        def send(count, ptr, size):
            m.keyboard(count, ptr, size)
            packets.append((round(m.time, 2), set(m.held)))
            return 1

        def inspect(frame):
            samples.append(set(m.held))
            return m.time >= 1.55

        m.ui.SendInput.side_effect = send
        self.assertTrue(m.d.walk("WD", 4.8, lead=0.3, stop_when=inspect))
        self.assertEqual([state for _, state in packets], [{"W"}, {"W", "D"}, {"W"}, set()])
        self.assertEqual(packets[1][0], 0.30)
        self.assertGreater(len(samples), 5)
        self.assertEqual(samples[0], {"W"})
        self.assertTrue(all(s == {"W", "D"} for s in samples[1:]))
        self.assertLess(m.time, 1.85)
        self.assertFalse(m.held)

    def test_cancel_and_early_door_during_lead_never_press_d(self):
        m = self.m
        self.assertTrue(m.d.walk("WD", 4.8, lead=0.3, stop_when=lambda _: True))
        self.assertEqual(m.d.last_walk["released"], ["W"])
        m.on_tick = lambda: setattr(m, "cancelled", True)
        with self.assertRaises(InterruptedError):
            m.d.walk("WD", 4.8, lead=0.3)
        self.assertEqual(m.d.last_walk["pressed"], ["W"])
        self.assertFalse(m.held)

    def test_continuous_turns_do_not_lift_the_shared_key_or_restart_it(self):
        m = self.m
        packets, turns = [], []
        route = iter([("D", 0.35, 0), ("DW", 0.45, 0.15), None])

        def send(count, ptr, size):
            m.keyboard(count, ptr, size)
            packets.append(set(m.held))
            return 1

        def next_leg(frame, elapsed):
            turns.append((elapsed, set(m.held)))
            return next(route)

        m.ui.SendInput.side_effect = send
        m.d.walk("SD", 0.4, next_leg=next_leg)
        self.assertEqual(turns, [(0.4, {"S", "D"}), (0.35, {"D"}), (0.45, {"D", "W"})])
        self.assertEqual(packets, [{"S"}, {"S", "D"}, {"D"}, {"D", "W"}, {"D"}, set()])
        self.assertEqual(m.d.last_walk["pressed"], list("SDW"))
        self.assertEqual(m.d.last_walk["released"], list("SWD"))
        self.assertEqual(m.d.last_walk["hold_ms"], 1200)

    def test_event_interruption_preserves_only_unfinished_time_on_the_last_turn(self):
        """A popup after a turn leaves only the untraveled part of that direction."""
        from tests.support.events import lobby, screen

        m = self.m
        landing, panel = lobby(), screen()
        m.on_frame = lambda: landing if m.time < 0.55 else panel
        steps = [("SD", 0.4), ("D", 0.95)]
        used = walk_approach(m.run, steps, 0, landing, landmark=lambda f: True)
        self.assertFalse(m.held)
        self.assertEqual(m.d.last_walk["last_leg_ms"], 200)
        self.assertEqual((used, steps[used]), (1, ("D", 0.75)))
        m.on_frame = lambda: landing
        self.assertEqual(walk_approach(m.run, steps, used, landing, landmark=lambda f: True), 2)
        self.assertEqual(m.d.last_walk["pressed"], ["D"])
        self.assertEqual(m.d.last_walk["hold_ms"], 750)
        self.assertFalse(m.held)

    def test_right_side_room_selector_stops_the_approach_before_another_turn(self):
        from tests.support.events import lobby, screen

        m = self.m
        landing, selector = lobby(), screen()
        m.on_frame = lambda: landing if m.time < 0.45 else selector
        steps = (("W", 0.4), ("WA", 0.75), ("W", 0.4))
        used = walk_approach(m.run, steps, 0, landing)
        self.assertEqual(used, 2)
        self.assertLess(m.time, 0.8)
        self.assertEqual(m.d.last_walk["pressed"], ["W", "A"])
        self.assertFalse(m.held)

    def test_turn_stops_when_player_owns_next_key_or_frame_check_fails(self):
        m = self.m

        def turn(frame, elapsed):
            m.held.add("A")
            return ("WA", 0.4, 0)

        with self.assertRaises(MovementHeld):
            m.d.walk("W", 0.3, next_leg=turn)
        self.assertEqual(m.held, {"A"})
        self.assertEqual(m.d.last_walk["released"], ["W"])
        m.held.clear()

        def failed(frame, elapsed):
            raise ValueError("Marker disappeared")

        with self.assertRaisesRegex(ValueError, "Marker disappeared"):
            m.d.walk("SD", 0.3, next_leg=failed)
        self.assertFalse(m.held)

    def test_stopping_while_reading_a_turn_sends_no_new_key(self):
        m = self.m

        def turn(frame, elapsed):
            m.cancelled = True
            return ("A", 0.4, 0)

        with self.assertRaises(InterruptedError):
            m.d.walk("D", 0.4, next_leg=turn)
        self.assertEqual(m.d.last_walk["pressed"], ["D"])
        self.assertFalse(m.held)

    def test_abi_and_both_down_together(self):
        m = self.m
        wide = ctypes.sizeof(ctypes.c_void_p) == 8
        self.assertEqual(ctypes.sizeof(Input), 40 if wide else 28)
        self.assertEqual(ctypes.sizeof(KeyboardInput), 24 if wide else 16)
        self.assertEqual(Input.mi.offset, Input.ki.offset)
        self.assertEqual(Input.ki.offset, 8 if wide else 4)
        m.d.walk("WD", 0.75)
        packets = [c.args[1]._obj.ki for c in m.ui.SendInput.call_args_list]
        self.assertEqual(
            [(k.wVk, k.wScan, k.dwFlags) for k in packets],
            [(0, 17, 8), (0, 32, 8), (0, 32, 10), (0, 17, 10)],
        )
        self.assertTrue(m.d.last_walk["all_down"])
        self.assertEqual(m.d.last_walk["hold_ms"], 750)
        self.assertEqual(m.d.last_walk["released"], ["D", "W"])
        self.assertFalse(m.held)
        m.ui.keybd_event.assert_not_called()

    def test_virtual_mapping_includes_scan_code(self):
        m = self.m
        m.d.walk("SA", 0.3, mode="virtual")
        packets = [c.args[1]._obj.ki for c in m.ui.SendInput.call_args_list]
        self.assertEqual(
            [(k.wVk, k.wScan, k.dwFlags) for k in packets],
            [(83, 31, 0), (65, 30, 0), (65, 30, 2), (83, 31, 2)],
        )
        self.assertTrue(m.d.last_walk["all_down"])
        self.assertFalse(m.held)

    def test_partial_diagonal_failure_releases_only_accepted_key(self):
        m = self.m

        def fail_second(count, ptr, size):
            if ptr._obj.ki.wScan == 32:
                return 0
            return m.keyboard(count, ptr, size)

        m.ui.SendInput.side_effect = fail_second
        with self.assertRaisesRegex(OSError, "D press"):
            m.d.walk("WD", 0.75)
        self.assertEqual(m.d.last_walk["pressed"], ["W"])
        self.assertEqual(m.d.last_walk["released"], ["W"])
        self.assertFalse(m.held)

    def test_release_error_still_releases_other_key(self):
        m = self.m

        def fail_release(count, ptr, size):
            if ptr._obj.ki.wScan == 32 and ptr._obj.ki.dwFlags == 10:
                return 0
            return m.keyboard(count, ptr, size)

        m.ui.SendInput.side_effect = fail_release
        with self.assertRaisesRegex(OSError, "D release"):
            m.d.walk("WD", 0.75)
        self.assertEqual(m.ui.SendInput.call_count, 5)
        self.assertEqual(m.held, {"D"})
        self.assertEqual(m.d.last_walk["released"], ["W"])

    def test_preexisting_user_hold_is_not_released(self):
        m = self.m
        m.held.add("W")
        self.assertRaisesRegex(ValueError, "Release", m.d.walk, "WD", 0.4)
        self.assertEqual(m.held, {"W"})
        m.ui.SendInput.assert_not_called()

    def test_logged_key_state_alone_is_not_a_movement_receipt(self):
        m = self.m
        m.run.mode = "checkwalk"
        result = check_walk(m.run)
        self.assertIn("Windows saw the keys down", result)
        self.assertIn("No hall movement detected", result)
        self.assertEqual(m.ui.SendInput.call_count, 2)
        (report,) = Path(self.tmp).glob("captures/*_walk-check_*.json")
        data = json.loads(report.read_text())
        self.assertEqual(data["walks"][0]["scans"], {"W": 17})
        self.assertEqual(data["walks"][0]["outcome"], "still")
        with Image.open(report.with_suffix(".png")) as im:
            self.assertEqual(im.size, (1600, 662))

    def test_key_state_not_visible_does_not_claim_success(self):
        m = self.m
        m.ui.GetAsyncKeyState.return_value = 0
        m.ui.GetAsyncKeyState.side_effect = None
        result = check_walk(m.run)
        self.assertIn("Key hold unconfirmed", result)
        self.assertIn("No hall movement", result)

    def test_stalled_walk_retries_once_in_place_with_other_encoding(self):
        m = self.m
        with self.assertRaisesRegex(WalkBlocked, "No hall movement detected"):
            fixed_hall(m.run, HALL)
        events = m.run.walk_monitor.events
        self.assertEqual([(e["keys"], e["mode"]) for e in events], [("WD", "scan"), ("WD", "virtual")])
        self.assertTrue(all(e["outcome"] == "still" for e in events))
        self.assertFalse(m.held)
        m.ui.SetCursorPos.assert_not_called()

    def test_motion_seen_on_retry_continues_to_room(self):
        m = self.m
        count = 0
        original = m.frame

        def next_action(c, ptr, n):
            nonlocal count
            k = ptr._obj.ki
            m.keyboard(c, ptr, n)
            if k.wVk == ord("D") and k.dwFlags == 2:
                count += 1
                if count == 1:
                    m.frame = ImageChops.offset(original, 17, 0)
                    m.run.reader.side_effect = [HALL, [word("Select World")]]
            return 1

        m.ui.SendInput.side_effect = next_action
        self.assertEqual(walk_to_room(m.run, STORY_WALKS[0], 1), [word("Select World")])
        self.assertEqual([e["outcome"] for e in m.run.walk_monitor.events], ["still", "changed"])
        self.assertFalse(m.held)

    def test_delayed_menu_wins_before_retry(self):
        m = self.m
        m.run.reader.side_effect = [HALL, HALL, [word("Select World")]]
        words = walk_to_room(m.run, STORY_WALKS[0], 1)
        self.assertEqual(words, [word("Select World")])
        self.assertEqual(len(m.run.walk_monitor.events), 1)
        self.assertEqual(m.ui.SendInput.call_count, 4)

    def test_center_and_hud_animation_are_excluded(self):
        before = self.m.frame
        after = before.copy()
        d = ImageDraw.Draw(after)
        d.rectangle((309, 179, 490, 475), fill="orange")
        d.rectangle((0, 0, 800, 79), fill="red")
        d.rectangle((0, 490, 800, 599), fill="white")
        d.rectangle((590, 215, 773, 325), fill="lime")
        self.assertEqual(max(scene_changes(before, after)), 0)
        d.rectangle((149, 100, 291, 185), fill="yellow")
        self.assertEqual(WalkMonitor().record({}, before, after), "still")

    def test_worker_keeps_keyboard_rejection_and_diagnostic(self):
        m = self.m
        m.run.mode = "checkwalk"
        m.ui.SendInput.side_effect = None
        m.ui.SendInput.return_value = 0
        with (
            patch("aa_cli.gameplay.live.Desktop", return_value=m.d),
            patch("aa_cli.gameplay.live.Reader", return_value=m.run.reader),
            self.assertLogs(level="ERROR"),
        ):
            m.run.worker()
        self.assertIn("Windows did not accept the W press", m.run.message)
        self.assertIn("walk-check", m.run.message)
        self.assertFalse(m.held)
        self.assertEqual(m.ui.SendInput.call_count, 1)

    def test_checkwalk_requires_hall_and_menu_closed(self):
        m = self.m
        for words in ([word("Play")], [*HALL, word("Select World")], [*HALL, word("Wave 1", 0.5, 0.1)]):
            m.run.reader.return_value = words
            self.assertIn("No keys sent", check_walk(m.run))
        m.ui.SendInput.assert_not_called()

    def test_terminal_and_checkwalk(self):
        shell = Shell(self.m.run.settings)
        self.addCleanup(shell.close)
        suggestions = [c.text for c in Menu(shell.levels).get_completions(Document("checkw"), None)]
        self.assertEqual(suggestions, ["checkwalk"])
        with self.assertRaisesRegex(ValueError, "no level name"):
            shell.execute(["checkwalk", "Planet", "Greenie"])
        self.assertIn("checkwalk", shell.execute(["help"]))
