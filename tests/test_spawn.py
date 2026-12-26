"""Match-start positioning, separate from selecting a stage or placing units."""

import threading
import unittest
from pathlib import Path
from unittest.mock import MagicMock, call

from PIL import Image, ImageDraw

from aa_cli.vision import ryn
from aa_cli.vision.field import Word
from aa_cli.gameplay.live import Run
from aa_cli.navigation.spawn import GEAR, gear_visible, position_at_spawn, spawn_button

TITLE = Word("Settings", 0.5, 0.23)
SPAWN = Word("Teleport back to Spawn", 0.42, 0.52)
TELEPORT = Word("Teleport", 0.64, 0.52)
LOBBY = Word("Teleport to Lobby", 0.42, 0.64)
OTHER = Word("Teleport", 0.64, 0.64)
WAVE = Word("Wave1", 0.24, 0.11)


def game():
    frame = Image.new("RGB", (800, 600), "#213045")
    d = ImageDraw.Draw(frame)
    d.rectangle((12, 558, 43, 589), fill="black", outline="white", width=2)
    d.ellipse((18, 564, 37, 583), fill="white")
    d.ellipse((24, 570, 31, 577), fill="black")
    return frame


def panel(close=False):
    frame = game()
    d = ImageDraw.Draw(frame)
    d.rectangle((211, 120, 600, 471), fill="#222222")
    if close:
        d.rectangle((572, 136, 594, 158), fill="red")
        d.line((577, 141, 589, 153), fill="white", width=4)
        d.line((589, 141, 577, 153), fill="white", width=4)
    return frame


class Positioning(unittest.TestCase):
    def test_scaled_ant_kingdom_gear_needs_the_full_rim(self):
        # The 1204 x 903 player leaves a 34-pixel outline after normalization.
        frame = Image.new("RGB", (800, 600), "#213045")
        draw = ImageDraw.Draw(frame)
        draw.rectangle((12, 556, 45, 589), fill="#141414", outline="#dddddd")
        draw.ellipse((19, 563, 38, 582), fill="white")
        draw.ellipse((25, 569, 32, 576), fill="#141414")
        self.assertTrue(gear_visible(frame))
        draw.line((45, 556, 45, 589), fill="#141414")
        self.assertFalse(gear_visible(frame))

    def setUp(self):
        run = self.run_match = Run(None, "Planet Greenie Infinite", threading.Event())
        run.desktop = MagicMock()
        run.wait = MagicMock()

        def verified(point, check, **kwargs):
            if not check(run.frame):
                return False
            run.desktop.click(point)
            return True

        run.desktop.confirmed_click.side_effect = verified
        run.read_region = MagicMock(return_value=[])
        run.frame = game()
        run.words = [WAVE]
        self.screens = iter([])

        def read():
            run.frame, run.words = next(self.screens)
            return run.words

        run.read = read

    def test_no_input_without_recognizable_gear_or_for_resumed_wave(self):
        run = self.run_match
        self.assertTrue(gear_visible(run.frame))
        for mode, words, frame in (
            ("play", [WAVE], Image.new("RGB", (800, 600), "white")),
            ("play", [WAVE], Image.new("RGB", (900, 550))),
            ("preview", [WAVE], game()),
            ("play", [Word("Wave 4", 0.24, 0.11)], game()),
            ("play", [Word("Victory", 0.5, 0.5), WAVE], game()),
            ("play", [TITLE], game()),
        ):
            run.reset_match()
            run.mode, run.words, run.frame = mode, words, frame
            position_at_spawn(run)
        run.desktop.click.assert_not_called()
        run.desktop.menu_tick.assert_not_called()

    def test_scroll_to_spawn_then_close_once_and_rearm_on_replay(self):
        run = self.run_match
        frames = [
            (panel(), [TITLE, Word("Music", 0.4, 0.4)]),
            (panel(), [TITLE, SPAWN, TELEPORT, LOBBY, OTHER]),
            (panel(close=True), [TITLE, SPAWN, TELEPORT, LOBBY, OTHER]),
            (game(), [WAVE]),
            (game(), [WAVE]),
        ]
        self.screens = iter(frames * 2)
        for count in (1, 2):
            position_at_spawn(run)
            position_at_spawn(run)
            self.assertEqual(run.desktop.click.call_count, 3 * count)
            self.assertEqual(run.desktop.menu_tick.call_count, count)
            self.assertEqual(
                run.desktop.click.call_args_list[-3:],
                [call(GEAR), call((0.64, 0.52)), call((583 / 800, 147 / 600))],
            )
            run.reset_match()
            run.launched_match = True
            run.words = [Word("Wave 2", 0.24, 0.11)]
        run.desktop.scroll.assert_not_called()

    def test_skip_when_list_stalls_on_lobby(self):
        run = self.run_match
        self.screens = iter([(panel(), [TITLE, LOBBY, OTHER])] * 4 + [(game(), [WAVE])] * 2)
        position_at_spawn(run)
        self.assertEqual(run.desktop.click.call_args_list, [call(GEAR), call(GEAR)])
        run.desktop.menu_tick.assert_called_once()

    def test_spawn_mask_requires_action_and_confirmed_settings(self):
        frame = panel()
        with Image.open(Path(ryn.__file__).with_name("ryn_assets") / "Spawn.png") as glyph:
            frame.paste(glyph, (345, 302))
        self.assertIsNone(spawn_button([TITLE], frame))
        self.assertIsNone(spawn_button([TELEPORT], frame))
        self.assertEqual(spawn_button([TITLE, TELEPORT, LOBBY, OTHER], frame), (0.64, 0.52))
        ImageDraw.Draw(frame).rectangle((470, 299, 553, 324), fill="lime")
        self.assertAlmostEqual(spawn_button([TITLE], frame)[0], 0.64, delta=0.002)

    def test_never_click_lobby_or_toggle(self):
        for words in (
            [TITLE, LOBBY, OTHER],
            [TITLE, SPAWN, OTHER],
            [TITLE, SPAWN, TELEPORT, Word("Off", 0.67, 0.52)],
            [TITLE, SPAWN, TELEPORT, Word("Lobby", 0.57, 0.52)],
            [TITLE, SPAWN, TELEPORT, Word("Spawn", 0.41, 0.625)],
            [SPAWN, TELEPORT],
        ):
            self.assertIsNone(spawn_button(words, panel()))

    def test_no_close_click_if_teleport_dismisses_menu(self):
        run = self.run_match
        self.screens = iter([(panel(), [TITLE, SPAWN, TELEPORT]), (game(), [WAVE]), (game(), [WAVE])])
        position_at_spawn(run)
        self.assertEqual(run.desktop.click.call_args_list, [call(GEAR), call((0.64, 0.52))])
        run.desktop.menu_tick.assert_not_called()
