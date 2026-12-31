"""Synthetic UI regression tests. No user captures are distributed."""

import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from PIL import ImageDraw

from aa_cli.gameplay.live import Run
from aa_cli.gameplay.squad import Unit
from aa_cli.navigation.journey import enter_match
from aa_cli.navigation.selector import vote_button
from aa_cli.navigation.spawn import (
    GEAR,
    close_point,
    close_settings,
    fast_panel,
    gray_actions,
    panel_visible,
    position_at_spawn,
    spawn_button,
)
from aa_cli.vision.ballot import ballot, purpose, unchanged_ballot
from aa_cli.vision.field import Card, Hud
from aa_cli.vision.reading import Word
from tests.support.screens import Lines, action_rows, game, prompt, search_settings_panel


class Start(unittest.TestCase):
    def setUp(self):
        root = self.enterContext(tempfile.TemporaryDirectory())
        r = self.r = Run(SimpleNamespace(root=Path(root)), "Planet Greenie Infinite", threading.Event())
        r.wait = MagicMock()
        r.reader = Lines()
        r.desktop = MagicMock()
        r.frame = game()
        r.words = [Word("Wave 1", 0.24, 0.11)]

    def test_summer_wave_samples_never_enable_the_infinite_timeout(self):
        r = self.r
        r.phase, r.visual_mode, r.level = "abilities", True, "Summer Hunt"
        r.last_hud = SimpleNamespace(panel=False)
        r.manager.schedule.upcoming = MagicMock(return_value=False)
        r.clock = MagicMock(return_value=500)
        r.last_wave_number = 32
        r.last_wave_change, r.last_wave_read = 1, 499
        r.reader.wave = "Wave 32"
        r.check_progress()
        self.assertEqual(r.wave_probe_at, 506)
        r.reader.wave = "Wave 33"
        r.check_progress()
        self.assertEqual(r.last_wave_number, 32)
        r.clock.return_value = 507
        r.manager.schedule.upcoming.return_value = True
        r.check_progress()
        self.assertEqual(r.last_wave_number, 32)
        r.manager.schedule.upcoming.return_value = False
        r.check_progress()
        self.assertEqual(r.last_wave_number, 33)
        r.reset_match()
        self.assertIsNone(r.last_wave_number)

    def test_punctuated_vote_and_correct_side(self):
        r = self.r
        im = prompt()
        kind, target = ballot(im, r.reader)
        self.assertEqual(kind, "start")
        self.assertAlmostEqual(target.x * 800, 353, delta=2)
        self.assertAlmostEqual(target.y * 600, 104, delta=2)
        self.assertEqual(vote_button([Word("Vote start:", 0.5, 0.08)], im), target)
        self.assertTrue(unchanged_ballot(im, im.copy()))
        self.assertFalse(unchanged_ballot(im, game()))
        changed = im.copy()
        ImageDraw.Draw(changed).rectangle((300, 40, 500, 65), fill="white")
        self.assertFalse(unchanged_ballot(im, changed))

    def test_fast_vote_waits_for_setup_and_does_not_need_full_ocr(self):
        r = self.r
        r.reader.wave = ""
        r.desktop.confirmed_click.side_effect = lambda point, check: check(prompt())
        r.desktop.capture.side_effect = [prompt(), game()]
        enter_match(r)
        self.assertTrue(r.launched_match)
        self.assertFalse(r.saw_start)
        self.assertTrue(r.prestart)
        self.assertEqual(r.words[0].text, "Starts in: 3")
        r.reader.full.assert_not_called()
        r.desktop.confirmed_click.assert_not_called()
        r.desktop.click.assert_not_called()

    def test_active_skip_recognized_but_no_start_during_placement(self):
        r = self.r
        r.entering = False
        self.assertFalse(r.handle_ballot(prompt()))
        r.reader.title = "Vote skip wave:"
        r.desktop.confirmed_click.side_effect = lambda point, check: check(prompt())
        r.desktop.capture.side_effect = [prompt(), game()]
        self.assertEqual(r.read()[0].text, "Wave1")
        r.desktop.confirmed_click.assert_called_once()
        self.assertFalse(r.saw_start)

    def test_no_click_for_other_confirmations_or_preview(self):
        r = self.r
        for name in (
            "Vote to Lose",
            "Return to Lobby",
            "Skip Card Votes",
            "Confirm",
            "Leave game",
            "Vote restart",
        ):
            r.reader.title = name
            self.assertIsNone(purpose(name))
            self.assertFalse(r.handle_ballot(prompt()))
        r.reader.title = "Vote start:"
        r.reader.yes = "No"
        self.assertFalse(r.handle_ballot(prompt()))
        r.reader.yes = "Yes"
        r.mode = "preview"
        self.assertFalse(r.handle_ballot(prompt()))
        r.desktop.confirmed_click.assert_not_called()

    def test_persistent_ballot_retries_once_then_rearms_after_disappearance(self):
        r = self.r
        r.entering = False
        r.phase = "opening"
        r.setup_times = {"Camera": 1}
        r.desktop.confirmed_click.return_value = True
        with patch(
            "aa_cli.gameplay.live.time",
            SimpleNamespace(monotonic=MagicMock(side_effect=[0.0, 0.2, 0.7, 1.0, 2.0, 3.0])),
        ):
            for _ in range(5):
                r.handle_ballot(prompt())
            self.assertEqual(r.desktop.confirmed_click.call_count, 2)
            self.assertFalse(r.handle_ballot(game()))
            r.handle_ballot(prompt())
            self.assertEqual(r.desktop.confirmed_click.call_count, 3)

    def test_public_ready_waits_for_wave_even_after_prompt_disappears(self):
        r = self.r
        r.multiplayer = True
        r.entering = False
        r.phase = "opening"
        r.setup_times = {"Camera": 1}
        r.desktop.confirmed_click.return_value = True
        self.assertTrue(r.handle_ballot(prompt()))
        self.assertIsNotNone(r.ready_since)
        r.reader.wave = "Wave 0"
        self.assertTrue(r.waiting_for_players(game()))
        r.reader.wave = "Wave 1"
        r.desktop.capture.side_effect = [prompt(), prompt(), game()]
        r.read(scan=lambda f: [Word("Wave 1", 0.24, 0.11)])
        self.assertIsNone(r.ready_since)
        self.assertEqual(r.desktop.capture.call_count, 3)
        r.desktop.confirmed_click.assert_called_once()
        r.desktop.click.assert_not_called()

    def test_manual_ready_wait_is_interruptible(self):
        r = self.r
        r.multiplayer = r.prestart = True
        r.ready_since = r.clock()
        r.reader.wave = ""
        self.assertTrue(r.waiting_for_players(game()))
        self.assertFalse(r.waiting_for_players(prompt()))
        self.assertIsNone(r.ready_since)
        r.ready_since = r.clock()
        r.cancel.set()
        r.wait = Run.wait.__get__(r)
        with self.assertRaises(InterruptedError):
            r.waiting_for_players(game())

    def test_gray_arrow_matches_row_and_excludes_adjacent_lobby(self):
        frame = action_rows()
        self.assertEqual(gray_actions(frame), [320, 372, 424])
        words = fast_panel(frame, self.r.reader)
        self.assertEqual(spawn_button(words, frame), (524 / 800, 320 / 600))
        self.assertIsNone(spawn_button([words[0], *words[2:]], frame))
        self.assertIsNone(spawn_button([words[0], Word("Teleport to Spawn", 0.43, 0.58)], frame))
        self.assertIsNone(spawn_button(words, action_rows(-22)))
        self.r.reader.full.assert_not_called()

    def test_spawn_rechecks_label_before_click_and_closes_menu(self):
        r = self.r
        r.desktop.capture.side_effect = [action_rows(), action_rows(), game(), game()]
        r.desktop.confirmed_click.side_effect = lambda point, check, **kwargs: check(action_rows())
        self.assertTrue(position_at_spawn(r))
        self.assertEqual(
            [c.args[0] for c in r.desktop.confirmed_click.call_args_list],
            [(524 / 800, 320 / 600), (583 / 800, 147 / 600)],
        )
        r.desktop.click.assert_called_once_with(GEAR)
        r.desktop.menu_tick.assert_not_called()
        r.reader.full.assert_not_called()

    def test_scrolling_or_expired_spawn_action_does_not_authorize_teleport(self):
        r = self.r
        r.desktop.capture.side_effect = [action_rows(), game()]

        def moved(point, check):
            im = action_rows()
            ImageDraw.Draw(im).rectangle((233, 305, 467, 326), fill="white")
            self.assertFalse(check(im))
            self.assertFalse(check(game()))
            return False

        r.desktop.confirmed_click.side_effect = moved
        self.assertFalse(position_at_spawn(r))
        r.desktop.click.assert_called_once_with(GEAR)

    def test_camera_only_after_spawn_and_before_mapping(self):
        r = self.r
        order = []
        r.desktop.top_down.side_effect = lambda: order.append("camera")
        r.board = MagicMock(side_effect=InterruptedError("end test"))
        with patch("aa_cli.gameplay.positioning.position_at_spawn", return_value=True):
            self.assertRaises(InterruptedError, r.play_field)
        self.assertEqual(order, ["camera"])
        self.assertIn("Camera", r.setup_times)
        with patch("aa_cli.gameplay.positioning.position_at_spawn", return_value=False):
            self.assertRaises(InterruptedError, r.play_field)
        r.desktop.top_down.assert_called_once()

    def test_read_cards_and_save_for_first_slot(self):
        r = self.r
        costs = [2000, 1400, 1000, 800, 550]
        r.initial = [Card((239 + 64 * i) / 800, 0.905, cost, i + 1) for i, cost in enumerate(costs)]
        r.identify_team()
        r.desktop.aim.assert_not_called()
        r.reader.full.assert_not_called()
        self.assertFalse(r.deferred)
        self.assertEqual(r.units[2], Unit("Zombie", "ground"))
        self.assertEqual(r.units[5], Unit("C.E.O.", "ground"))
        r.sites = [(0.55, 0.45)]
        r.desktop.click.side_effect = InterruptedError("end test")
        r.observe = MagicMock(return_value=Hud(600, r.initial, "", False))
        self.assertIn("waiting", r.place())
        r.desktop.click.assert_not_called()
        for balance, index in ((7650, 0), (2000, 0)):
            r.observe = MagicMock(return_value=Hud(balance, r.initial, "", False))
            self.assertRaises(InterruptedError, r.place)
            r.desktop.click.assert_called_with((r.initial[index].x, 0.905))

    def test_unfamiliar_loadout_defers_tooltip_and_keeps_hint(self):
        r = self.r
        card = Card(0.3, 0.905, 500, 1)
        r.initial = [card]
        r.reader.line = MagicMock(return_value="Falcon")
        r.identify_team()
        self.assertEqual(r.deferred, {1})
        self.assertEqual(r.units[1], Unit("Falcon"))
        r.neutral = (0.5, 0.5)
        tooltip = game()
        ImageDraw.Draw(tooltip).rectangle((200, 300, 400, 485), fill="white")
        r.desktop.capture.return_value = tooltip
        r.reader.full.return_value = [Word("Hill", 0.4, 0.6)]
        r.inspect_card(1, card)
        self.assertEqual(r.units[1], Unit("Falcon", "hill"))
        self.assertFalse(r.deferred)

    def test_focus_pause_resumes_visible_settings_without_reopening(self):
        from aa_cli.desktop.driver import WindowChanged

        r = self.r
        r.recover_window = MagicMock()
        r.desktop.click.side_effect = [WindowChanged("focus", "paused"), None]
        r.desktop.capture.side_effect = [action_rows(), action_rows(), game(), game()]
        r.desktop.confirmed_click.side_effect = lambda point, check, **kwargs: check(action_rows())
        r.prepare_view()
        r.recover_window.assert_called_once()
        r.desktop.click.assert_called_once_with(GEAR)
        self.assertEqual(
            [c.args[0] for c in r.desktop.confirmed_click.call_args_list],
            [(524 / 800, 320 / 600), (583 / 800, 147 / 600)],
        )
        r.desktop.top_down.assert_called_once()

    def test_lost_focus_during_teleport_never_sends_it_twice(self):
        from aa_cli.desktop.driver import WindowChanged

        r = self.r
        r.recover_window = MagicMock()
        r.desktop.capture.side_effect = [action_rows(), action_rows(), game(), game()]
        r.desktop.confirmed_click.side_effect = [WindowChanged("focus", "paused"), True]
        r.prepare_view()
        r.recover_window.assert_called_once()
        self.assertEqual(
            [c.args[0] for c in r.desktop.confirmed_click.call_args_list],
            [(524 / 800, 320 / 600), (583 / 800, 147 / 600)],
        )
        r.desktop.top_down.assert_not_called()

    def test_timing_markers_once_and_cleared_on_replay(self):
        r = self.r
        r.setup_start = 1.0
        with patch(
            "aa_cli.gameplay.live.time", SimpleNamespace(monotonic=MagicMock(side_effect=[2.2, 3.3]))
        ):
            r.mark_setup("First card")
            r.mark_setup("First card")
            r.mark_setup("First placement")
        self.assertEqual(r.setup_times, {"First card": 1.2, "First placement": 2.3})
        r.reset_match()
        self.assertFalse(r.setup_times)
        self.assertFalse(r.spawn_sent)


class DismissSettings(unittest.TestCase):
    X = (583 / 800, 147 / 600)
    SPAWN = (524 / 800, 320 / 600)

    def setUp(self):
        r = self.r = Run(None, "Planet Greenie Infinite", threading.Event())
        r.desktop = MagicMock()
        r.wait = MagicMock()
        r.reader = Lines()
        r.frame = game()
        r.words = [Word("Wave 1", 0.24, 0.11)]
        self.panel = action_rows()
        self.pressed = []

        def press(point, check, **kwargs):
            if check(r.frame):
                self.pressed.append(point)
                return True
            return False

        r.desktop.confirmed_click.side_effect = press

    def test_search_header_allows_one_verified_close_then_two_clear_frames(self):
        r = self.r
        r.level = "Summer Hunt"
        r.frame = search_settings_panel()
        r.words = [Word("Settings", 0.34, 0.255)]
        r.desktop.capture.side_effect = [game(), game()]
        close_settings(r, r.words)
        self.assertEqual(self.pressed, [self.X])
        self.assertEqual(r.desktop.capture.call_count, 2)
        r.desktop.click.assert_not_called()

    def test_search_header_never_reopens_the_gear_after_a_delayed_close(self):
        r = self.r
        r.frame = opened = search_settings_panel()
        r.words = [Word("Settings", 0.34, 0.255)]
        r.desktop.capture.side_effect = [opened, opened, game(), game()]

        def hover(point, check, **kwargs):
            # The cursor hides the X on both checks. The panel vanishes
            # as the macro moves back to the gear. No click should land.
            hidden = opened.copy()
            hidden.paste("#222222", (545, 106, 620, 188))
            self.assertFalse(check(game() if point == GEAR else hidden))
            return False

        r.desktop.confirmed_click.side_effect = hover
        close_settings(r, r.words)
        calls = r.desktop.confirmed_click.call_args_list
        self.assertEqual([call.args[0] for call in calls], [self.X, self.X, GEAR])
        r.desktop.click.assert_not_called()

    def test_search_header_keeps_spawn_separate_from_lobby_and_vote(self):
        frame = search_settings_panel(arrows=True)
        words = fast_panel(frame, self.r.reader)
        self.assertTrue(words)
        self.assertEqual(spawn_button(words, frame), self.SPAWN)
        self.r.reader.line = lambda *args: "Inventory"
        self.assertIsNone(fast_panel(frame, self.r.reader))

    def test_search_alone_or_a_bright_banner_cannot_identify_settings(self):
        frame = search_settings_panel()
        field = game()
        field.paste(frame.crop((211, 120, 600, 178)), (211, 120))
        self.assertFalse(panel_visible(field))
        frame.paste("#bababa", (382, 140, 545, 166))
        self.assertFalse(panel_visible(frame))
        frame.paste("#090909", (382, 140, 545, 166))
        self.assertFalse(panel_visible(frame))

    def test_red_health_bar_does_not_hide_or_create_x(self):
        f = self.panel.copy()
        draw = ImageDraw.Draw(f)
        draw.rectangle((540, 108, 624, 117), fill="red")
        self.assertEqual(close_point(f), self.X)
        draw.rectangle((567, 128, 599, 162), fill="red")
        draw.rectangle((570, 136, 593, 155), fill="white")
        self.assertIsNone(close_point(f))
        self.assertTrue(panel_visible(f))
        self.assertFalse(panel_visible(game()))

    def test_missed_x_retries_then_two_clear_frames_before_camera(self):
        r = self.r
        r.desktop.capture.side_effect = [self.panel] * 7 + [game(), game()]
        r.prepare_view()
        self.assertEqual(self.pressed, [self.SPAWN, self.X, self.X])
        r.desktop.click.assert_called_once_with(GEAR)
        first, second = r.desktop.confirmed_click.call_args_list[-2:]
        self.assertGreater(second.kwargs["settle"], first.kwargs["settle"])
        self.assertEqual(r.desktop.capture.call_count, 9)
        r.desktop.top_down.assert_called_once()
        r.reader.full.assert_not_called()

    def test_temporary_clear_frame_during_close_does_not_trigger_camera_or_reclick(self):
        r = self.r
        r.desktop.capture.side_effect = [self.panel, self.panel, game(), self.panel, game(), game()]
        r.prepare_view()
        self.assertEqual(self.pressed, [self.SPAWN, self.X])
        self.assertEqual(r.desktop.capture.call_count, 6)
        r.desktop.top_down.assert_called_once()

    def test_gear_fallback_after_two_missed_presses(self):
        r = self.r
        r.desktop.capture.side_effect = [self.panel] * 12 + [game(), game()]
        r.prepare_view()
        self.assertEqual(self.pressed, [self.SPAWN, self.X, self.X, GEAR])
        r.desktop.top_down.assert_called_once()

    def test_unreadable_heading_and_missing_x_do_not_expose_wave(self):
        r = self.r
        hidden = self.panel.copy()
        ImageDraw.Draw(hidden).rectangle((545, 105, 620, 189), fill="#222222")
        line = r.reader.line
        r.reader.line = lambda im, box, score: (
            "" if im is hidden and box[0] == 225 else line(im, box, score)
        )
        r.desktop.capture.side_effect = [self.panel] + [hidden] * 3 + [game(), game()]
        r.prepare_view()
        self.assertEqual(self.pressed, [self.SPAWN, GEAR])
        r.desktop.top_down.assert_called_once()
        r.reader.full.assert_not_called()

    def test_delayed_close_under_cursor_cancels_gear_toggle(self):
        r = self.r
        r.frame = self.panel
        r.desktop.capture.side_effect = [self.panel] * 10 + [game(), game()]

        def hover(point, check, **kwargs):
            if check(game() if point == GEAR else self.panel):
                self.pressed.append(point)
                return True
            return False

        r.desktop.confirmed_click.side_effect = hover
        close_settings(r, r.words)
        self.assertEqual(r.desktop.confirmed_click.call_args_list[-1].args[0], GEAR)
        self.assertEqual(self.pressed, [self.X, self.X])

    def test_permanent_menu_never_reaches_mapping_or_camera(self):
        r = self.r
        r.desktop.capture.return_value = self.panel
        r.board = MagicMock()
        with self.assertRaisesRegex(ValueError, "verify that Settings closed"):
            r.play_field()
        self.assertEqual(self.pressed, [self.SPAWN, self.X, self.X, GEAR])
        r.board.assert_not_called()
        r.desktop.top_down.assert_not_called()

    def test_late_panel_during_mapping_discards_old_frames(self):
        r = self.r
        r.settings_requested = True
        r.entering = False
        fresh = game()
        r.desktop.capture.side_effect = [game(), self.panel, game(), game(), fresh, fresh, fresh]
        r.read_hud = MagicMock()
        lane = {(x, 40) for x in range(20, 70)}
        with patch(
            "aa_cli.gameplay.positioning.detect_board", return_value=([(0.4, 0.3)], [], lane, (100, 80))
        ) as detect:
            r.board()
        self.assertEqual(self.pressed, [self.X])
        self.assertTrue(all(f is fresh for f in detect.call_args.args[0]))
        r.desktop.top_down.assert_not_called()
        r.desktop.orbit.assert_not_called()

    def test_preview_does_not_toggle_menu(self):
        r = self.r
        r.mode = "preview"
        r.desktop.capture.return_value = self.panel
        with self.assertRaisesRegex(ValueError, "covering the playfield"):
            r.board()
        r.desktop.confirmed_click.assert_not_called()
        r.desktop.click.assert_not_called()

    def test_x_changes_on_hover_and_fallback_is_still_available(self):
        r = self.r
        r.frame = self.panel
        hidden = self.panel.copy()
        ImageDraw.Draw(hidden).rectangle((545, 106, 620, 188), fill="#222222")
        r.desktop.capture.side_effect = [self.panel, self.panel, game(), game()]

        def hover(point, check, **kwargs):
            if check(hidden if point == self.X else self.panel):
                self.pressed.append(point)
                return True
            return False

        r.desktop.confirmed_click.side_effect = hover
        close_settings(r, r.words)
        self.assertEqual(self.pressed, [GEAR])
        self.assertEqual(r.desktop.confirmed_click.call_count, 3)
