"""Verify field recovery without touching the player's desktop or sending online input."""

import threading
from unittest import TestCase
from unittest.mock import Mock, patch

from PIL import ImageDraw

from aa_cli.config.commands import RunOptions
from aa_cli.gameplay.errors import LobbyReturn, PreviewInterrupted
from aa_cli.gameplay.live import Run
from aa_cli.gameplay.recovery import complete_match, handle_disconnect, repeat_route
from aa_cli.gameplay.squad import Tower
from aa_cli.navigation.spawn import close_point, has_settings, settings_words
from aa_cli.vision.field import Hud, MatchOver
from aa_cli.vision.reading import Reader
from aa_cli.vision.signals import FIELD, central_notice
from tests.support.files import REPORTS, gameplay_image
from tests.support.screens import Lines, game, panel, word


def active_field(level="Planet Greenie Infinite", mode="repeat"):
    """Use the normal controller and message reader with all device input replaced."""
    run = Run(None, level, threading.Event(), mode)
    run.desktop = Mock(box=(100, 70, 800, 600))
    run.desktop.capture.return_value = game()
    run.wait = Mock()
    run.reader = Lines()
    run.visual_mode = run.launched_match = True
    run.entering = run.navigating = False
    run.phase = "abilities"
    return run


class FieldMenus(TestCase):
    def check_settings_close(self, run, opened, closed):
        """Approve the verified close location, then reveal the unobstructed field."""
        run.desktop.capture.side_effect = [opened, *closed, closed[-1]]
        run.desktop.confirmed_click.side_effect = lambda point, verify, **kw: verify(opened)
        run.read(scan=run.placement_scan)
        self.assertEqual(run.desktop.confirmed_click.call_count, 1)
        self.assertEqual(run.desktop.confirmed_click.call_args.args[0], close_point(opened))
        self.assertIs(run.frame, closed[-1])
        self.assertEqual(run.desktop.capture.call_count, 4)
        run.desktop.click.assert_not_called()

    def test_unexpected_settings_closes_before_upgrades(self):
        self.check_settings_close(active_field(), panel(True), [game(), game()])

    def test_saved_settings_closes_and_returns_to_actual_field(self):
        run = active_field()
        run.reader = Reader()
        frames = []
        for number in (2, 7, 8):
            with gameplay_image(REPORTS / f"w3-settings{number}.png") as saved:
                frames.append(saved.convert("RGB"))
        self.check_settings_close(run, frames[0], frames[1:])

    def test_intentional_settings_read_for_vote_to_lose_is_untouched(self):
        run = active_field()
        run.wave_goal = 50
        run.desktop.capture.return_value = panel(True)
        self.assertTrue(has_settings(settings_words(run)))
        run.desktop.confirmed_click.assert_not_called()
        self.assertEqual(run.desktop.capture.call_count, 1)

    def test_unknown_dark_panel_does_not_authorize_a_close(self):
        run = active_field()
        run.reader.line = lambda *args: "Inventory"
        run.desktop.capture.return_value = panel(True)
        run.read()
        run.desktop.confirmed_click.assert_not_called()
        run.desktop.click.assert_not_called()

    def test_preview_interrupted_by_settings_keeps_receipt(self):
        run = active_field()
        run.phase = "placing"
        run.preview_base = game()
        run.unresolved_click = (2, (0.44, 0.49), (1, 3))
        opened = panel(True)
        run.desktop.capture.side_effect = [opened, game(), game()]
        run.desktop.confirmed_click.side_effect = lambda point, verify, **kw: verify(opened)
        with self.assertRaises(PreviewInterrupted):
            run.read(scan=run.placement_scan)
        self.assertTrue(run.recheck_preview)
        self.assertEqual(run.unresolved_click, (2, (0.44, 0.49), (1, 3)))
        run.desktop.click.assert_not_called()

    def test_cancel_only_a_visible_leftover_preview_then_read_again(self):
        run = active_field()
        run.recheck_preview = True
        run.read = Mock()
        run.read_hud = Mock(side_effect=[Hud(None, [], "", False, True), Hud(None, [], "", False, False)])
        run.field_shift = Mock(return_value=False)
        run.check_progress = Mock()
        self.assertFalse(run.observe().placement_hint)
        self.assertEqual(run.read.call_count, 2)
        run.desktop.deselect.assert_called_once_with()
        run.desktop.click.assert_not_called()


class Reentry(TestCase):
    dialog = [word("Disconnected", 0.5, 0.35), word("Leave", 0.38, 0.64), word("Reconnect", 0.62, 0.64)]

    def test_dialog_over_visible_field_needs_one_press_and_two_consecutive_lobbies(self):
        run = active_field("Summer Hunt")
        modal = game()
        draw = ImageDraw.Draw(modal)
        draw.rectangle((226, 205, 575, 400), fill="#343434")
        draw.text((311, 297), "Connection interrupted", fill="white")
        self.assertTrue(central_notice(modal))
        self.assertFalse(central_notice(game()))
        run.desktop.capture.side_effect = [modal, game(), game(), game(), game()]
        run.reader.full.return_value = self.dialog
        run.desktop.confirmed_click.side_effect = lambda point, verify: verify(modal)
        with (
            patch("aa_cli.gameplay.observation.field_visible", return_value=True),
            patch(
                "aa_cli.gameplay.recovery.confirmed_lobby", side_effect=[True, False, True, True]
            ) as lobby,
            self.assertRaisesRegex(LobbyReturn, "Reconnected"),
        ):
            run.read(scan=run.placement_scan)
        self.assertEqual(lobby.call_count, 4)
        self.assertEqual(run.desktop.confirmed_click.call_count, 1)
        self.assertEqual(run.desktop.confirmed_click.call_args.args[0], (0.62, 0.64))

    def test_disconnect_rejects_chat_changed_controls_and_unsupported_commands(self):
        run = active_field()
        handle_disconnect(run, [word("Disconnected", 0.09, 0.35)])
        run.desktop.confirmed_click.assert_not_called()
        run.reader.full.return_value = self.dialog[:-1]
        run.desktop.confirmed_click.side_effect = lambda point, verify: verify(game())
        with self.assertRaisesRegex(ValueError, "changed"):
            handle_disconnect(run, self.dialog)
        for level, mode in (("Summer Hunt", "play"), ("Eclipse Portal", "repeat"), ("Dungeon", "play")):
            with self.subTest(level=level, mode=mode):
                run = active_field(level, mode)
                with self.assertRaisesRegex(ValueError, "does not automatically"):
                    handle_disconnect(run, self.dialog)
                run.desktop.confirmed_click.assert_not_called()

    def test_summer_lobby_requires_two_readings_and_preserves_one_shot_play(self):
        for mode in ("play", "repeat"):
            run = active_field("Summer Hunt", mode)
            with (
                patch("aa_cli.gameplay.observation.confirmed_lobby", return_value=True) as lobby,
                patch("aa_cli.modes.summer.vote", return_value=False),
            ):
                if mode == "repeat":
                    with self.assertRaises(LobbyReturn):
                        run.read(scan=lambda frame: [FIELD])
                    self.assertEqual(lobby.call_count, 2)
                else:
                    run.read(scan=lambda frame: [FIELD])
                    lobby.assert_not_called()
                run.desktop.confirmed_click.assert_not_called()

    def test_reentry_restarts_selected_route_and_forgets_the_old_field(self):
        cases = (
            ("Summer Hunt", "aa_cli.modes.summer.enter"),
            ("Misty Village Day Stage", "aa_cli.modes.misty.enter"),
            ("Challenge", "aa_cli.modes.challenge.enter"),
            ("Daily Challenge", "aa_cli.modes.challenge.enter"),
            ("Magic Town Infinite", "aa_cli.gameplay.live.enter_match"),
        )
        for level, path in cases:
            with self.subTest(level=level):
                run = Run(None, level, threading.Event(), "repeat", options=RunOptions(multiplayer=True))
                device = Mock(box=(10, 40, 800, 600))
                device.capture.return_value = game()
                run.wait = Mock()
                run.play_field = Mock(side_effect=[LobbyReturn("back in lobby"), "second opening"])
                run.manager.towers.append(Tower(3, (0.54, 0.55), maxed=True))
                run.solo = True
                with patch(path) as enter:
                    self.assertEqual(run.run(offline=device, reader=Lines()), "second opening")
                self.assertEqual(enter.call_count, 2)
                self.assertEqual(run.lobby_retries, 1)
                self.assertEqual(run.completed, 0)
                self.assertEqual(run.manager.towers, [])
                self.assertTrue(run.multiplayer)
                self.assertFalse(run.solo)
                device.click.assert_not_called()

    def test_reentry_budget_requires_an_actual_result_to_reset(self):
        run = active_field("Summer Hunt")
        route = Mock(side_effect=LobbyReturn("lobby"))
        with self.assertRaises(LobbyReturn):
            repeat_route(run, route)
        self.assertEqual(route.call_count, 3)
        self.assertEqual(run.completed, 0)
        self.assertEqual(run.lobby_retries, 2)
        run.phase = "placing"
        run.visual_mode = True
        with self.assertRaisesRegex(ValueError, "limit reached"):
            handle_disconnect(run, self.dialog)
        run.desktop.confirmed_click.assert_not_called()
        complete_match(run, MatchOver("Victory"))
        self.assertEqual((run.completed, run.lobby_retries), (1, 0))

    def test_play_never_restarts_an_event_on_lobby_return(self):
        run = active_field("Misty Village Day Stage", "play")
        route = Mock(side_effect=LobbyReturn("lobby"))
        with self.assertRaises(LobbyReturn):
            repeat_route(run, route)
        route.assert_called_once_with(run)
        self.assertEqual(run.lobby_retries, 0)
