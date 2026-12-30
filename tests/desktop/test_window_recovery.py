"""Exercise the real foreground guard with a simulated Windows desktop and clock."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from PIL import Image

from aa_cli.cli import Shell
from aa_cli.config.fixed import PLAY, PLAY_HERE, REGULAR, SELECT, START, normalized
from aa_cli.config.settings import Settings
from aa_cli.desktop.driver import LEFT_DOWN, LEFT_UP, WindowChanged
from aa_cli.desktop.windows import Window
from aa_cli.gameplay.direct import watch_match
from aa_cli.gameplay.recovery import resume_field_window
from aa_cli.gameplay.squad import Tower
from aa_cli.navigation.journey import enter_match
from aa_cli.navigation.lobby import mansion_close, signed_direction, walk_to_room
from aa_cli.vision.ryn import STORY_WALKS
from tests.support.clock import navigation_clock
from tests.support.screens import word
from tests.support.windows import HALL, Machine

PROMPT = [
    word("Don'tMissOut!", 0.85, 0.385),
    word("Infinity Mansion this", 0.85, 0.44),
    word("Accept", 0.85, 0.517),
]


class WindowRecovery(unittest.TestCase):
    def setUp(self):
        self.m = m = Machine()
        self.enterContext(navigation_clock(lambda: m.time))
        self.enterContext(patch("aa_cli.desktop.driver.ImageGrab.grab", side_effect=m.capture))

    def test_bound_client_survives_a_title_change(self):
        m = self.m
        m.ui.GetWindowTextW.return_value = 0
        self.assertEqual(m.run.read(), HALL)
        m.ui.GetWindowTextW.assert_not_called()
        m.ui.GetWindowThreadProcessId.assert_called()
        self.assertEqual(m.run.window_resumes, 0)

    def test_window_move_during_grab_discards_old_pixels(self):
        m = self.m

        def move():
            m.box = (121, 70, 800, 600)
            return m.frame

        m.on_frame = move
        self.assertEqual(m.run.read(), HALL)
        self.assertEqual(m.grabs, [(120, 70, 920, 670), (121, 70, 921, 670), (121, 70, 921, 670)])
        self.assertEqual(m.run.reader.call_count, 2)
        self.assertEqual(m.run.window_events[-1]["cause"], "moved")
        self.assertEqual(m.run.window_resumes, 1)
        m.ui.SetWindowPos.assert_not_called()

    @patch("aa_cli.navigation.party.ballot")
    def test_solo_map_title_then_window_move_before_the_opening_ballot(self, ballot):
        # The recorded Act 2 start showed the map title first. The window
        # moved just before the next capture, while the vote was loading.
        m = self.m
        m.run.frame = m.frame.copy()
        m.on_tick = lambda: setattr(m, "box", (827, 411, 800, 600))
        ballot.side_effect = [None, ("start", None)]
        m.run.reader.line.return_value = "0/1"
        m.run.confirm_solo_opening()
        self.assertEqual(m.run.window_resumes, 1)
        self.assertEqual(m.grabs, [(827, 411, 1627, 1011)])
        self.assertTrue(m.run.prestart and m.run.launched_match)
        m.ui.SendInput.assert_not_called()

    @patch("aa_cli.navigation.party.ballot", return_value=("start", None))
    def test_solo_rechecks_a_vote_that_moved_during_the_count_read(self, ballot):
        m = self.m
        m.run.frame = m.frame

        def count(*args):
            if not m.grabs:
                m.box = (320, 140, 800, 600)
                return "0/1"
            return "0/2"

        m.run.reader.line.side_effect = count
        with self.assertRaisesRegex(ValueError, "0/1 opening vote"):
            m.run.confirm_solo_opening()
        self.assertEqual(m.run.window_resumes, 1)
        self.assertEqual(len(m.grabs), 20)
        self.assertFalse(m.run.prestart)
        m.ui.SendInput.assert_not_called()

    def test_resize_refits_before_observation(self):
        m = self.m
        m.box = (140, 110, 1024, 700)
        m.run.read()
        self.assertEqual(m.run.window_events[0]["cause"], "resized")
        self.assertEqual(m.d.box, (140, 110, 800, 600))
        m.ui.SetWindowPos.assert_called_once()
        self.assertEqual(m.grabs, [(140, 110, 940, 710)] * 2)
        m.ui.keybd_event.assert_not_called()

    def test_genuine_app_switch_is_a_pause_and_drops_stale_ocr(self):
        m = self.m

        def read(frame):
            if len(m.grabs) == 1:
                m.foreground = 55
                return [word("Play Here")]
            return HALL

        m.run.reader = read

        def tick():
            if m.time >= 1:
                m.foreground = 44

        m.on_tick = tick
        self.assertEqual(m.run.read(), HALL)
        self.assertEqual(m.run.window_resumes, 1)
        self.assertEqual(len(m.grabs), 3)
        self.assertEqual(m.run.transitions, 0)
        m.ui.SetForegroundWindow.assert_not_called()
        m.ui.SendInput.assert_not_called()
        m.ui.keybd_event.assert_not_called()

    def test_no_foreground_allows_one_activation_attempt(self):
        m = self.m
        m.foreground = None
        m.ui.SetForegroundWindow.side_effect = lambda hwnd: setattr(m, "foreground", hwnd)
        self.assertEqual(m.run.read(), HALL)
        m.ui.SetForegroundWindow.assert_called_once_with(44)

    def test_only_verified_same_process_can_replace_destroyed_window(self):
        m = self.m
        m.foreground = 66
        m.pid[66] = 900
        m.d.identify = MagicMock(return_value=Window(66, 900, m.d.window.exe))
        with self.assertRaises(WindowChanged):
            m.d.recovery_sample()
        m.d.identify.assert_not_called()
        del m.pid[44]
        self.assertEqual(m.run.read(), HALL)
        self.assertEqual(m.d.window.hwnd, 66)
        m.d.identify.assert_called_once_with(66)

    def test_reused_handle_with_another_pid_times_out_without_input(self):
        m = self.m
        m.pid[44] = 911
        with self.assertRaisesRegex(ValueError, "original Roblox process"):
            m.run.read()
        self.assertAlmostEqual(m.time, 90, delta=0.2)
        self.assertFalse(m.grabs)
        m.ui.keybd_event.assert_not_called()
        m.ui.SendInput.assert_not_called()
        m.ui.SetForegroundWindow.assert_not_called()

    def test_f8_cancels_when_another_window_has_focus(self):
        m = self.m
        m.foreground = 55
        m.on_tick = lambda: setattr(m, "cancelled", True)
        self.assertRaises(InterruptedError, m.run.read)
        self.assertLess(m.time, 0.3)
        self.assertFalse(m.grabs)

    def test_no_reattachment_after_placement_starts(self):
        m = self.m
        m.run.navigating = False
        m.foreground = 55
        self.assertRaises(WindowChanged, m.run.read)
        self.assertEqual(m.time, 0)
        m.ui.SendInput.assert_not_called()

    def field(self):
        """Attach the scripted client to an active match with a recorded tower."""
        m = self.m
        m.run.navigating = m.run.entering = False
        m.run.visual_mode = True
        m.run.phase = "abilities"
        m.d.fitted_size = (800, 600)
        m.run.manager.towers.append(Tower(2, (0.45, 0.48), maxed=True, automatic=True))
        m.run.preview_count = (1, (0, 1))
        m.run.words = [word("Old selection")]
        return m

    def test_mountain_temple_resize_while_watching_after_max(self):
        """Reproduce the two client rectangles recorded at the end of the live test."""
        m = self.field()
        m.d.box = (910, 267, 800, 600)
        m.box = (0, 23, 2560, 1369)
        m.run.level = "Summer Hunt"
        m.run.unresolved_click = (1, (0.48, 0.44), (0, 1))
        m.run.reader.return_value = [word("Wave 38")]
        m.frame = Image.new("RGB", (800, 600), "gray")

        def observe():
            """Stop once the actual reader sees two fresh frames inside the fitted client."""
            self.assertEqual(m.run.read(), [word("Wave 38")])
            raise InterruptedError

        m.run.observe = observe
        with self.assertRaises(InterruptedError):
            watch_match(m.run, False)
        self.assertEqual(m.run.window_resumes, 1)
        self.assertEqual(m.run.window_events[-1]["observed_box"], (0, 23, 2560, 1369))
        self.assertEqual(m.d.box[2:], (800, 600))
        self.assertEqual(len(m.grabs), 2)
        self.assertEqual(m.grabs[0], m.grabs[1])
        self.assertIsNone(m.run.preview_count)
        self.assertEqual(m.run.unresolved_click, (1, (0.48, 0.44), (0, 1)))
        self.assertEqual(m.run.manager.towers, [Tower(2, (0.45, 0.48), maxed=True, automatic=True)])
        m.ui.SendInput.assert_not_called()
        m.ui.SetForegroundWindow.assert_not_called()

    def test_move_after_app_switch_remeasures_without_stealing_focus(self):
        m = self.field()
        m.foreground = 55

        def tick():
            if m.time >= 0.4:
                m.foreground = 44
                m.box = (126 if m.time < 0.8 else 170, 84, 800, 600)

        m.on_tick = tick
        resume_field_window(m.run, WindowChanged("focus", "another app"))
        self.assertEqual(m.d.box, (170, 84, 800, 600))
        self.assertTrue(m.run.rescan)
        self.assertEqual(m.run.words, [])
        m.ui.SetWindowPos.assert_not_called()
        m.ui.SetForegroundWindow.assert_not_called()
        m.ui.SendInput.assert_not_called()

    def test_live_map_never_follows_a_replacement_client(self):
        m = self.field()
        m.foreground = 66
        m.pid[66] = m.pid.pop(44)
        m.d.identify = MagicMock(return_value=Window(66, 900, m.d.window.exe))
        m.on_tick = lambda: setattr(m, "cancelled", True)
        with self.assertRaises(InterruptedError):
            resume_field_window(m.run, WindowChanged("resized", "test"))
        self.assertEqual(m.d.window.hwnd, 44)
        m.d.identify.assert_not_called()
        m.ui.SendInput.assert_not_called()

    def test_reused_active_handle_rejects_field_recovery(self):
        m = self.field()
        m.pid[44] = 901
        with self.assertRaisesRegex(WindowChanged, "original Roblox process"):
            resume_field_window(m.run, WindowChanged("moved", "test"))
        self.assertEqual(m.run.window_resumes, 0)
        m.ui.SetWindowPos.assert_not_called()

    def test_window_moves_while_world_button_is_down(self):
        m = self.field()
        m.run.phase = "placing"
        site = (0.46, 0.44)
        m.d.confirm_pointer = MagicMock()
        m.d.send_mouse = MagicMock()
        m.on_tick = lambda: setattr(m, "box", (165, 83, 800, 600))
        m.d.confirmed_click = lambda point, verify: m.d.press(point)
        with self.assertRaises(WindowChanged) as error:
            m.run._commit_preview(1, None, site, m.frame, None, None)
        resume_field_window(m.run, error.exception)
        self.assertEqual([c.args[0] for c in m.d.send_mouse.call_args_list], [LEFT_DOWN, LEFT_UP])
        self.assertEqual(m.run.unresolved_click, (1, site, (0, 1)))
        self.assertEqual(m.run.placed[1], 0)
        self.assertFalse(m.run.preview_count)

    def test_move_during_hover_keeps_only_the_previous_attempt(self):
        m = self.field()
        prior = (2, (0.44, 0.42), 6.2)
        m.run.pending_attempt = (1, (0.46, 0.44), 7.0)
        m.run.placement_stalls[1] = 1
        m.d.confirmed_click = MagicMock(side_effect=WindowChanged("moved", "during hover"))
        with self.assertRaises(WindowChanged):
            m.run._commit_preview(1, None, (0.46, 0.44), m.frame, None, prior)
        self.assertEqual(m.run.pending_attempt, prior)
        self.assertIsNone(m.run.unresolved_click)
        self.assertEqual(m.run.placement_stalls[1], 0)
        m.ui.SendInput.assert_not_called()

    def test_lost_focus_while_holding_wd_releases_and_checks_menu(self):
        m = self.m
        m.frame = Image.new("RGB", (800, 600), "gray")
        slipped = False

        def tick():
            nonlocal slipped
            if m.held == {"W", "D"} and not slipped:
                slipped = True
                m.foreground = 55
            elif m.foreground == 55:
                self.assertFalse(m.held)
                m.foreground = 44
                m.run.reader.return_value = [word("Select World")]

        m.on_tick = tick
        words = walk_to_room(m.run, STORY_WALKS[0], 1)
        self.assertEqual(words, [word("Select World")])
        self.assertEqual(m.run.window_resumes, 1)
        self.assertEqual([c.args[1]._obj.ki.dwFlags for c in m.ui.SendInput.call_args_list], [8, 8, 10, 10])
        self.assertFalse(m.held)

    def test_invitation_requires_both_exact_text_and_a_close_control(self):
        m = self.m
        self.assertEqual(mansion_close(PROMPT, m.frame), (0.95, 0.36))
        self.assertIsNone(mansion_close([word("Accept", 0.85, 0.517)], m.frame))
        self.assertIsNone(mansion_close(PROMPT, Image.new("RGB", (800, 600), "red")))
        self.assertEqual(signed_direction(HALL), "WD")
        self.assertEqual(signed_direction([word("Empty", 0.23, 0.3)]), "WA")
        self.assertEqual(signed_direction([word("Empty", 0.5, 0.3)]), "W")
        self.assertIsNone(signed_direction([word("Currently Unavailable", 0.325, 0.3)]))

    def test_start_from_hall_skips_play_and_does_not_accept_invitation(self):
        m = self.m
        words = [HALL + PROMPT, HALL, HALL, [word("Select World")]]
        m.run.reader.side_effect = words
        m.d.lobby_click = MagicMock()
        m.d.click = MagicMock()
        m.d.walk = MagicMock(return_value=False)
        from aa_cli.navigation.lobby import fixed_hall

        fixed_hall(m.run, HALL + PROMPT)
        m.d.lobby_click.assert_not_called()
        m.d.click.assert_called_once_with((0.95, 0.36))
        self.assertEqual([c.args[0] for c in m.d.walk.call_args_list], ["WD"])

    def test_regular_stages_window_change_to_planet_greenie_infinite(self):
        m = self.m
        phase = "lobby"
        sent = []
        first = True
        black = Image.new("RGB", (800, 600), "black")

        def tick():
            if m.foreground == 55:
                m.foreground = 44
                m.box = (130, 72, 1040, 710)

        def grab():
            nonlocal first
            if phase == "hall" and first:
                first = False
                return black
            return m.frame

        def read(image):
            return {
                "lobby": [word("Play", 0.1)],
                "chooser": [word("Regular Stages")],
                "hall": HALL + PROMPT,
                "walking": HALL,
                "room": [word("Select World"), word("Planet Greenie", 0.87, 0.415)],
                "acts": [word("Planet Greenie", 0.32, 0.25), word("Infinity", 0.36, 0.4)],
                "select": [word("Select Act")],
                "here": [word("Play Here")],
                "start": [word("Start")],
                "vote": [word("Vote Start")],
                "match": [word("Wave 1", 0.5, 0.1)],
            }[phase]

        def click(point, name=None):
            nonlocal phase
            m.d.guard()
            sent.append(point)
            phase = {
                "lobby": "chooser",
                "chooser": "hall",
                "hall": "walking",
                "room": "acts",
                "acts": "select",
                "select": "here",
                "here": "start",
                "start": "vote",
                "vote": "match",
            }[phase]
            if phase == "hall":
                m.foreground = 55
                # A focus change detected upon releasing the terminal click.
                m.d.guard()

        def key(*args):
            nonlocal phase
            m.keyboard(*args)
            if m.held == {"W", "D"}:
                phase = "room"
            return 1

        m.run.reader = read
        m.d.click = m.d.lobby_click = click

        def confirmed(point, check, **kwargs):
            if not check(m.run.frame):
                return False
            click(point)
            return True

        m.d.confirmed_click = confirmed
        m.d.scroll = MagicMock()
        m.on_tick = tick
        m.on_frame = grab
        m.ui.SendInput.side_effect = key
        enter_match(m.run)
        self.assertEqual(phase, "vote")
        self.assertTrue(m.run.prestart)
        self.assertFalse(m.held)
        self.assertEqual(m.run.window_resumes, 1)
        self.assertEqual(m.run.transitions, 1)
        self.assertEqual(
            sent,
            [
                normalized(p)
                for p in [
                    PLAY,
                    REGULAR,
                    (760, 216),
                    (696, 249),
                    (288, 239),
                    SELECT,
                    PLAY_HERE,
                    START,
                ]
            ],
        )
        self.assertEqual(m.d.box, (130, 72, 800, 600))

    def test_status_and_diagnostics_separate_live_from_idle_simulator(self):
        m = self.m
        with tempfile.TemporaryDirectory() as folder:
            m.run.settings = Settings.load(folder)
            shell = Shell(m.run.settings)
            try:
                shell.live.session = m.run
                m.run.read()
                m.box = (121, 70, 800, 600)
                m.run.read()
                reason = m.run.click_report("Stage selector unreadable")
                (path,) = (Path(folder) / "captures").glob("*_navigation-blocked_*.json")
                event = json.loads(path.read_text())["window_events"][-1]
                self.assertEqual(event["cause"], "moved")
                self.assertEqual(event["recovered_box"], list(m.box))
                self.assertIn("navigation-blocked", reason)
                status = shell.execute(["status"])
                self.assertIn("Planet Greenie Infinite", status)
                self.assertNotIn("Simulation", status)
                self.assertIn("Window recoveries | 1", status)
            finally:
                shell.close()
