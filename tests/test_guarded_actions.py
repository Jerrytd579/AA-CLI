"""Menu timing, stale upgrade controls and Ryn panel evidence."""

import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import test_order
from PIL import Image, ImageDraw
from test_order import Drawer
from test_window_recovery import hall_scene

from aa_cli.vision import ryn
from aa_cli.vision.field import Hud, MatchOver, Word
from aa_cli.navigation.lobby import LobbyScan, click_play, lobby_read, mansion_close
from aa_cli.navigation.selector import require_clear, room_count
from aa_cli.gameplay.live import Run
from aa_cli.gameplay.overview import Row, upgrade_cost
from aa_cli.gameplay.squad import Manager, Tower, Unit, auto_button, panel_evidence, same_action


def setup_game(active=False):
    return test_order.Economy().setup_game(active)


class Reader:
    def __init__(self):
        self.labels = {
            (66, 304, 108, 321): "Play",
            (742, 480, 790, 500): "Areas",
            (617, 175, 669, 195): "Empty",
            (605, 218, 758, 243): "Don't Miss Out!",
            (603, 256, 756, 274): "Infinity Mansion this",
            (642, 295, 719, 322): "Accept",
        }
        self.calls = []
        self.center = []

    def line(self, f, box, confidence):
        return self.labels.get(box, "")

    def __call__(self, f):
        self.calls.append(f.size)
        return self.center


class Route(unittest.TestCase):
    def test_center_cache_tracks_every_pixel_not_time(self):
        r = Reader()
        scan = LobbyScan()
        f = hall_scene()
        words = scan.read(f, r)
        self.assertEqual(mansion_close(words, f), (0.95, 0.36))
        self.assertTrue(room_count(words))
        scan.read(f.copy(), r)
        self.assertEqual(len(r.calls), 1)
        f.putpixel((210, 215), (1, 2, 3))
        r.center = [Word("Purchase", 0.48, 0.43)]
        with self.assertRaisesRegex(ValueError, "purchase"):
            require_clear(scan.read(f, r))
        self.assertEqual(len(r.calls), 2)
        self.assertNotIn((800, 600), r.calls)

    def test_full_read_if_side_anchors_missing(self):
        reader = Reader()
        reader.labels.clear()
        reader.center = [Word("Select World", 0.5, 0.33)]
        r = Run(None, "Planet Greenie Infinite", threading.Event())
        r.reader = reader
        r.desktop = MagicMock()
        r.desktop.capture.return_value = hall_scene()
        self.assertEqual(lobby_read(r), reader.center)
        self.assertEqual(reader.calls, [(800, 600)])

    def test_play_waits_for_button_after_animated_title(self):
        r = MagicMock()
        title = Word("Where do you want to play?", 0.5, 0.3)
        button = Word("Regular Stages", 0.665, 0.54)
        r.read.side_effect = [[], [title], [title], [title, button]]
        self.assertEqual(click_play(r), ([title, button], True))
        self.assertEqual(r.read.call_count, 4)
        self.assertEqual(r.desktop.lobby_click.call_count, 1)

    def test_loading_overlay_in_front_of_a_hall(self):
        r = Run(None, "Planet Greenie Infinite", threading.Event())

        class Loading(Reader):
            def __call__(self, frame):
                return (
                    [Word("Joining server...", 0.5, 0.5)]
                    if frame.getpixel((170, 141)) == (255, 255, 255)
                    else []
                )

        r.reader = Loading()
        r.desktop = MagicMock()
        r.wait = MagicMock()
        f = hall_scene()
        g = f.copy()
        # Account for crop origin.
        g.putpixel((286, 195), (255, 255, 255))
        r.desktop.capture.side_effect = [g, g, f, f]
        self.assertTrue(room_count(lobby_read(r)))
        self.assertEqual(r.transitions, 1)
        self.assertEqual(r.desktop.capture.call_count, 4)
        r.desktop.walk.assert_not_called()


class Purchases(unittest.TestCase):
    def test_live_green_button_ignores_prices_and_stops_at_max(self):
        r, d = setup_game()
        r.visual_mode = d.opened = True
        d.aim = d.nudge = MagicMock()
        r.overview.cash = MagicMock(side_effect=AssertionError("price-independent"))
        with patch("aa_cli.gameplay.overview.outlined_price", side_effect=AssertionError("no price")):
            self.assertTrue(r.overview.burst(Row(624, 217, 5, None), d.capture()))
            self.assertEqual(d.actions, [2, 2])
            self.assertFalse(r.overview.burst(Row(624, 217, 5, None), d.capture()))

    def test_live_no_progress_backs_off_and_team_waits(self):
        r, d = setup_game()
        r.visual_mode = d.opened = True
        d.aim = d.nudge = MagicMock()
        d.confirmed_click = MagicMock(side_effect=lambda point, check, **kw: check(d.capture()))
        self.assertFalse(r.overview.burst(Row(624, 129, 2, None), d.capture(), team=True))
        d.confirmed_click.assert_not_called()
        self.assertFalse(r.overview.burst(Row(624, 217, 5, None), d.capture()))
        self.assertEqual(d.confirmed_click.call_count, 2)

    def test_two_agree_out_of_three_price_crops(self):
        f = Drawer(False)
        f.opened = True
        ocr = MagicMock()
        ocr.line.side_effect = ["Upg:600", "Upg:800", "Upg:800"]
        self.assertEqual(upgrade_cost(f.capture(), ocr, 624, 217), 800)

    def test_retry_only_after_stable_miss(self):
        r, d = setup_game()
        d.opened = True
        press = d.confirmed_click

        def swallow(point, verify, **kw):
            if not d.actions:
                self.assertTrue(verify(d.capture()))
                d.actions.append("miss")
                return True
            return press(point, verify, **kw)

        d.confirmed_click = swallow
        self.assertTrue(r.overview.buy(Row(624, 217, 5, 800)))
        self.assertEqual(d.actions, ["miss", 2])
        self.assertEqual(r.overview.farm_upgrades[5], 1)

    def test_no_retry_when_balance_changed_or_row_swapped(self):
        for change in ("cash", "row"):
            r, d = setup_game()
            d.opened = True

            def swap(p, verify, d=d, r=r, change=change, **kw):
                self.assertTrue(verify(d.capture()))
                d.actions.append("sent")
                if change == "cash":
                    d.cash += 100
                else:
                    r.units[5].name = "Changed"
                return True

            d.confirmed_click = swap
            with self.assertRaisesRegex(ValueError, "not confirmed"):
                r.overview.buy(Row(624, 217, 5, 800))
            self.assertEqual(d.actions, ["sent"])
            self.assertFalse(r.overview.farm_upgrades)

    def test_delayed_price_change_does_not_get_two_clicks(self):
        r, d = setup_game()
        d.opened = True

        def late(p, verify, **kw):
            self.assertTrue(verify(d.capture()))
            d.actions.append("sent")
            return True

        d.confirmed_click = late

        def advance(t):
            if t == 0.36:
                d.prices[2] = 0

        r.wait = advance
        self.assertTrue(r.overview.buy(Row(624, 217, 5, 800)))
        self.assertEqual(d.actions, ["sent"])

    def test_active_auto_prevents_spending(self):
        r, d = setup_game(True)
        d.opened = True
        d.confirmed_click = lambda p, check, **kw: check(d.capture())
        self.assertFalse(r.overview.buy(Row(624, 217, 5, 800)))
        self.assertFalse(r.overview.buy(Row(624, 129, 2, 2000)))

    def test_result_overlay_can_interrupt_drawer(self):
        r, d = setup_game()
        d.opened = True
        with patch.object(Drawer, "__call__", return_value=[Word("Defeat!", 0.5, 0.42)]):
            with self.assertRaises(MatchOver):
                r.overview.read()
        self.assertFalse(d.actions)


def marker(f, name, x, y):
    with Image.open(Path(ryn.__file__).with_name("ryn_assets") / (name + ".png")) as m:
        f.paste(m, (x, y))


class Panels(unittest.TestCase):
    def setUp(self):
        self.f = Image.new("RGB", (800, 600), "#444c55")
        self.r = SimpleNamespace(
            frame=self.f,
            last_hud=SimpleNamespace(panel=False),
            desktop=MagicMock(),
            reader=MagicMock(),
            wait=MagicMock(),
            observe=MagicMock(),
            close_panel=MagicMock(),
            note=MagicMock(),
            units={1: Unit("Falcon")},
            words=[],
        )
        self.manager = Manager(self.r)
        self.tower = Tower(1, (0.62, 0.51))

    def test_max_and_auto_mask_only_in_confirmed_panel(self):
        marker(self.f, "AutoOff", 355, 231)
        words = []
        self.assertFalse(panel_evidence(self.f, words, False))
        self.assertFalse(words)
        marker(self.f, "MaxText", 224, 366)
        self.assertTrue(panel_evidence(self.f, words, False))
        off = auto_button(words, "off")
        self.assertTrue(same_action(self.r.reader, self.f, self.f, off))
        g = self.f.copy()
        ImageDraw.Draw(g).rectangle((350, 220, 400, 264), fill="green")
        self.assertFalse(same_action(self.r.reader, self.f, g, off))

    def test_active_or_conflicting_auto_never_toggled(self):
        for words in (
            [Word("Auto On", 0.45, 0.43)],
            [Word("Auto On", 0.45, 0.43), Word("Auto Off", 0.45, 0.49)],
        ):
            tower = Tower(1, (0.6, 0.4))
            self.manager.open = lambda _, words=words: (None, words)
            self.manager.ability(tower, 1)
            self.r.desktop.click.assert_not_called()
            self.assertEqual(tower.automatic, len(words) == 1)

    def test_wait_for_open_animation_and_summon_exclusion(self):
        self.r.words = [Word("Upgrade", 0.3, 0.6)]
        self.r.observe.side_effect = [Hud(200, [], "", False), Hud(200, [], "", True)]
        self.assertTrue(self.manager.open(self.tower))
        self.r.desktop.click.assert_called_once_with(self.tower.point)
        marker(self.f, "ElyssiaSummons", 15, 201)
        self.r.observe.side_effect = [Hud(200, [], "", True)]
        self.assertIsNone(self.manager.open(self.tower))
        self.r.close_panel.assert_called_once()

    def test_wait_for_auto_receipt_and_no_double_toggle(self):
        self.r.last_hud.panel = True
        off = Word("Auto Off", 0.45, 0.42)
        self.manager.open = lambda _: (None, [off])
        lines = iter([[off], [off], [Word("Auto On", 0.45, 0.42)]])
        self.r.observe.side_effect = lambda: setattr(self.r, "words", next(lines))
        self.manager.ability(self.tower, 1)
        self.assertTrue(self.tower.automatic)
        self.r.desktop.click.assert_called_once_with((0.45, 0.42))

    def test_fresh_word_and_expired_cast(self):
        f = self.f
        r = self.r

        class Desktop:
            count = 0

            def confirmed_click(self, point, verify):
                if not verify(f):
                    return False
                self.count += 1
                return True

        r.desktop = Desktop()
        button = Word("Use Ability", 0.4, 0.44, (0.33, 0.42, 0.47, 0.46))
        r.reader.line.return_value = "On Cooldown"
        self.assertFalse(self.manager.press(button))
        r.reader.line.return_value = "USE ABILITY"
        self.assertFalse(self.manager.press(button, latest=0))
        self.assertTrue(self.manager.press(button))
        self.assertEqual(r.desktop.count, 1)
