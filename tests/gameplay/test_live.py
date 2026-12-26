"""Check level selection, the visible match controls and how placement decisions use them."""

import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import MagicMock

from PIL import Image, ImageDraw
from prompt_toolkit.document import Document

from aa_cli.config.commands import words
from aa_cli.config.levels import STORY, Levels
from aa_cli.gameplay.live import Run
from aa_cli.terminal import Menu
from aa_cli.vision.field import Card, Hud, MatchOver, hud, menu_target, ranked_sites
from aa_cli.vision.reading import Word


class LevelsAndHUD(unittest.TestCase):
    def test_completion_roundtrip(self):
        with tempfile.TemporaryDirectory() as path:
            levels = Levels(Path(path))
            menu = Menu(levels)
            for line in (
                "preview village",
                "pick Future",
            ):
                results = list(menu.get_completions(Document(line), None))
                self.assertTrue(results)
                for c in results:
                    completed = line[: len(line) + c.start_position] + c.text
                    self.assertEqual(levels.resolve(words(completed)[1]), c.text)
            for line in ("story Magic", "repeat infinite Magic", "record raid Sand", "portal Pup"):
                choices = list(menu.get_completions(Document(line), None))
                self.assertTrue(choices)
                for c in choices:
                    completed = line[: len(line) + c.start_position] + c.text
                    route = completed.removeprefix("repeat ").removeprefix("record ")
                    self.assertIn(route, levels.routes())
            self.assertEqual(len(STORY), 22)
            levels.add("Tester's Island")
            self.assertEqual(Levels(Path(path)).resolve("tester's island"), "Tester's Island")

    def test_hud(self):
        words = [
            Word("Wave 9", 0.48, 0.05),
            Word("¥1,400", 0.5, 0.84),
            Word("350", 0.4, 0.95),
            Word("2,000¥", 0.51, 0.951),
        ]
        result = hud(words)
        self.assertEqual(result.cash, 1400)
        self.assertEqual([c.cost for c in result.cards], [350, 2000])
        with self.assertRaises(ValueError):
            hud(words[1:])
        with self.assertRaises(ValueError):
            hud(words + [Word("Settings", 0.5, 0.4)])
        with self.assertRaises(MatchOver):
            hud(words + [Word("Defeat", 0.5, 0.4)])

    def test_exact_menu_match(self):
        menu = [Word("Select World", 0.5, 0.2), Word("Magic Town", 0.68, 0.43)]
        self.assertEqual(menu_target(menu, "Magic Town Act 2"), (0.68, 0.43))
        for items in [menu[1:], menu + menu[1:], menu[:1]]:
            with self.assertRaises(ValueError):
                menu_target(items, "Magic Town")

    def test_board_ranking(self):
        frame = Image.new("RGB", (900, 500), "#397736")
        draw = ImageDraw.Draw(frame)
        draw.line([(260, 300), (510, 300), (510, 160)], fill="#c3a583", width=44)
        sites = ranked_sites(frame, (0.55, 0.60))
        self.assertGreater(len(sites), 2)
        for x, y in sites:
            self.assertEqual(frame.getpixel((int(x * 900), int(y * 500))), (57, 119, 54))
        with self.assertRaises(ValueError):
            ranked_sites(Image.new("RGB", frame.size), (0.55, 0.60))

    def test_f8_aborts_delay(self):
        event = threading.Event()
        event.set()
        with self.assertRaises(InterruptedError):
            Run(None, "Magic Town", event).run()


class PlacementTests(unittest.TestCase):
    def setUp(self):
        self.run = Run(None, "Magic Town", threading.Event())
        self.run.initial = [Card(0.45, 0.94, 400), Card(0.55, 0.94, 800)]
        self.run.sites = [(0.52, 0.48), (0.58, 0.51)]
        self.run.desktop = MagicMock()
        self.run.wait = lambda delay: None

    def view(self, cash, feedback=""):
        return Hud(cash, self.run.initial, feedback, False, True)

    def test_rejection_then_success_and_cap_before_switch(self):
        self.run.sites.extend([(0.45, 0.42), (0.41, 0.51)])
        self.run.observe = MagicMock(
            side_effect=[
                self.view(1200),
                self.view(1200),
                self.view(1200, "terrain"),
                self.view(1200),
                self.view(1200),
                self.view(800),
                self.view(800),
                self.view(800, "cap"),
                self.view(800),
                self.view(800),
                self.view(0),
                self.view(800),
                self.view(800, "cap"),
            ]
        )
        self.assertIn("2 placements", self.run.place())
        self.assertEqual(dict(self.run.placed), {1: 1, 2: 1})
        self.assertEqual(self.run.capped, {1, 2})

    def test_unknown_receipt_stops_after_one_click(self):
        self.run.observe = lambda: self.view(1000)
        with self.assertRaisesRegex(ValueError, "outcome unclear"):
            self.run.place()
        self.assertEqual(self.run.desktop.click.call_count, 2)
        self.assertFalse(self.run.placed)

    def test_cap_only_affects_current_card(self):
        self.run.observe = MagicMock(
            side_effect=[
                self.view(1200),
                self.view(1200),
                self.view(1200, "cap"),
                self.view(1200),
                self.view(1200),
                self.view(400),
                self.view(400),
                MatchOver("results"),
            ]
        )
        with self.assertRaises(MatchOver):
            self.run.place()
        self.assertEqual(self.run.capped, {1})
        self.assertEqual(dict(self.run.placed), {2: 1})

    def test_unaffordable_never_clicks(self):
        self.run.observe = lambda: self.view(0)
        self.assertIn("waiting", self.run.place())
        self.run.desktop.click.assert_not_called()

    def test_no_preview_no_world_click(self):
        self.run.frame = Image.new("RGB", (800, 600))
        self.run.observe = lambda: Hud(1400, self.run.initial, "", False)
        with self.assertRaisesRegex(ValueError, "No placement preview"):
            self.run.place()
        self.run.desktop.click.assert_called_once_with((0.45, 0.94))


class LiveInputTests(unittest.TestCase):
    def test_stop_and_focus_loss_inhibit_input(self):
        from aa_cli.desktop.driver import Desktop
        from aa_cli.desktop.windows import Window

        d = object.__new__(Desktop)
        d.user = MagicMock()
        d.window = Window(12, 3, "RobloxPlayerBeta.exe")
        d.identify = MagicMock(return_value=None)
        d.cancel = threading.Event()
        with self.assertRaisesRegex(ValueError, "lost focus"):
            d.click((0.5, 0.5))
        d.cancel.set()
        with self.assertRaises(InterruptedError):
            d.click((0.5, 0.5))
        d.user.mouse_event.assert_not_called()
        d.user.SetCursorPos.assert_not_called()
