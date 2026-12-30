"""Match-start positioning, separate from selecting a stage or placing units."""

import threading
import unittest
from pathlib import Path
from unittest.mock import MagicMock, call

from PIL import Image, ImageDraw

from aa_cli.desktop.viewport import analysis_frame
from aa_cli.gameplay.live import Run
from aa_cli.navigation.spawn import (
    GEAR,
    fast_panel,
    gear_visible,
    position_at_spawn,
    same_spawn_action,
    spawn_button,
)
from aa_cli.vision import ryn
from aa_cli.vision.reading import Word
from tests.support.events import EventReader
from tests.support.screens import WAVE, action_rows, game, panel

TITLE = Word("Settings", 0.5, 0.23)
SPAWN = Word("Teleport back to Spawn", 0.42, 0.52)
TELEPORT = Word("Teleport", 0.64, 0.52)
LOBBY = Word("Teleport to Lobby", 0.42, 0.64)
OTHER = Word("Teleport", 0.64, 0.64)


def settings_row(size, y, *, hover=False, label="Teleport back to Spawn"):
    """Scale one Settings view to client pixels and back through the live capture filter."""
    frame = action_rows(y - 320)
    draw = ImageDraw.Draw(frame)
    draw.text((233, y - 14), label, fill="white")
    if hover:
        draw.rounded_rectangle(
            (492, y - 15, 556, y + 15), radius=15, fill="#1e68a0", outline="#519fff", width=3
        )
        draw.line([(527, y + 7), (527, y - 2), (516, y - 2)], fill="white", width=5)
        draw.polygon([(524, y), (533, y + 9), (524, y + 12)], fill="white", outline="black")
    frame = analysis_frame(frame.resize(size, Image.Resampling.BICUBIC))
    frame.info["labels"] = {
        (225, 146, 326, 172): "Settings",
        (233, y - 15, 467, y + 5): label,
    }
    return frame


class Positioning(unittest.TestCase):
    def test_short_label_uses_the_actual_letter_width_without_lowering_confidence(self):
        class ShortLabel(EventReader):
            def line(self, frame, box, score):
                if box[0] == 233:
                    return ""
                if box[0] == 229 and box[2] < 410 and score >= 0.81:
                    return "Teleport to Spawn" if box[1] == 304 else ""
                return super().line(frame, box, score)

        reader = ShortLabel()
        frame = settings_row((800, 600), 320, label="Teleport to Spawn")
        self.assertEqual(spawn_button(fast_panel(frame, reader), frame), (524 / 800, 320 / 600))
        self.assertTrue(same_spawn_action(frame, frame, 320, reader))

    def test_hover_follows_the_measured_spawn_label_inside_the_same_button(self):
        reader = EventReader()
        sizes = [(800, 600), (960, 720), (1204, 903), (1608, 1206), (2048, 1536), (2560, 1920)]
        for i, size in enumerate(sizes):
            y = (318, 220, 320, 218)[i % 4]
            with self.subTest(size=size, y=y):
                before = settings_row(size, y)
                self.assertEqual(spawn_button(fast_panel(before, reader), before), (524 / 800, y / 600))
                moved = settings_row(size, y + (5 if i % 2 else -5), hover=True)
                self.assertTrue(same_spawn_action(before, moved, y, reader))

    def test_hover_never_follows_a_new_row_or_a_missing_button(self):
        reader = EventReader()
        size, y = (1608, 1206), 318
        before = settings_row(size, y)
        missing = settings_row(size, y, hover=True)
        missing.paste("#222222", (487, y - 18, 560, y + 19))
        for hover in (
            missing,
            game(),
            settings_row(size, y - 52, hover=True),
            settings_row(size, y + 13, hover=True),
            settings_row(size, y, hover=True, label="Return to Lobby"),
            settings_row(size, y, label="Vote to Lose"),
        ):
            self.assertFalse(same_spawn_action(before, hover, y, reader))

    def test_failed_hover_never_scrolls_past_the_spawn_row(self):
        run = self.run_match
        run.desktop.confirmed_click.side_effect = lambda point, check: point == GEAR
        self.screens = iter(
            [(action_rows(), [TITLE, SPAWN]), (panel(), [TITLE, LOBBY, OTHER])] + [(game(), [WAVE])] * 3
        )
        self.assertFalse(position_at_spawn(run))
        run.desktop.menu_tick.assert_not_called()
        self.assertFalse(run.spawn_sent)

    def test_one_pointer_entry_then_recheck_a_sliding_list_without_another_scroll(self):
        run = self.run_match
        run.reader = EventReader()
        size = (1608, 1206)
        first, second = panel(close=True), panel(close=True)
        second.paste("gray", (240, 260, 460, 300))
        first.info["labels"] = second.info["labels"] = {(225, 146, 326, 172): "Settings"}
        found, settled = settings_row(size, 318), settings_row(size, 220)
        hovers = iter([settled, settings_row(size, 222, hover=True)])
        ticks = []

        class Wheel:
            click = MagicMock()
            aim = MagicMock()

            def confirmed_menu_tick(self, point, direction, verify):
                ticks.append(("enter", point, direction))
                return verify(run.frame)

            def continue_list(self, point, direction, verify):
                ticks.append(("stay", point, direction))
                return verify(run.frame)

            def confirmed_click(self, point, verify):
                if not verify(next(hovers)):
                    return False
                self.click(point)
                return True

        run.desktop = Wheel()
        self.screens = iter(
            [(frame, fast_panel(frame, run.reader)) for frame in (first, second, found, settled)]
            + [(game(), [WAVE])] * 2
        )
        self.assertTrue(position_at_spawn(run))
        self.assertEqual([tick[0] for tick in ticks], ["enter", "stay"])
        self.assertEqual(ticks[0][1:], ticks[1][1:])
        self.assertEqual(run.desktop.click.call_args_list, [call(GEAR), call((524 / 800, 220 / 600))])
        run.desktop.aim.assert_called_once()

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

        def read(**kwargs):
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
