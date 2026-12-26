"""Scripted matches for ordered placement, voting and currency priorities."""

import threading
import unittest
from unittest.mock import MagicMock

from PIL import ImageDraw
from test_match_start import Lines, action_rows, game, prompt
from aa_cli.vision.field import Card, Hud, Word, placement_feedback
from aa_cli.navigation.journey import enter_match
from aa_cli.gameplay.live import Run
from aa_cli.gameplay.overview import AUTO, TITLE, auto_state, rows, Row
from aa_cli.gameplay.squad import currency_slots
from aa_cli.gameplay.squad import Unit


class Order(unittest.TestCase):
    def setUp(self):
        r = self.r = Run(None, "Planet Greenie Infinite", threading.Event())
        r.desktop = MagicMock()
        r.wait = MagicMock()
        r.reader = Lines()
        r.frame = game()
        r.initial = [Card(0.3, 0.9, 1500, 1), Card(0.4, 0.9, 500, 2), Card(0.6, 0.9, 300, 5)]
        r.units = {1: Unit("Commander", "ground"), 2: Unit("Zombie", "ground"), 5: Unit("Bulby", "ground")}
        r.sites = [(0.25 + i * 0.03, 0.4) for i in range(15)]

    def test_multiple_copies_including_more_than_four_commanders(self):
        r = self.r
        views = []

        def view(cash=9000, feedback=""):
            return Hud(cash, r.initial, feedback, False, True)

        for card, limit in zip(r.initial, [5, 4, 1]):
            for _ in range(limit):
                views.extend([view(), view(), view(9000 - card.cost)])
            views.extend([view(), view(feedback="cap")])
        r.observe = MagicMock(side_effect=views)
        r.manager.tick = MagicMock()
        r.place()
        self.assertTrue(r.deployed())
        self.assertEqual([t.slot for t in r.manager.towers], [1] * 5 + [2] * 4 + [5])
        r.manager.tick.assert_not_called()
        self.assertEqual(r.desktop.click.call_count, 23)
        r.desktop.confirmed_click.assert_not_called()

    def test_low_cash_does_not_skip(self):
        r = self.r
        r.observe = MagicMock(return_value=Hud(700, r.initial, "", False))
        r.place()
        self.assertFalse(r.deployed())
        r.desktop.click.assert_not_called()

    def test_no_sites_never_authorizes_upgrades(self):
        r = self.r
        r.sites = []
        r.observe = lambda: Hud(4000, r.initial, "", False)
        with self.assertRaisesRegex(ValueError, "sites"):
            r.place()
        r.phase = "overview"
        with self.assertRaisesRegex(ValueError, "limit"):
            r.overview.upgrade()
        r.desktop.confirmed_click.assert_not_called()

    def test_feedback(self):
        for text in (
            "You can only place 4 of this unit!",
            "Maximum amount of this unit",
            "PlacementLimitReached",
        ):
            self.assertEqual(placement_feedback(text), "cap")
        self.assertEqual(placement_feedback("Can only be placed on hills"), "terrain")
        self.assertEqual(placement_feedback("Not enough yen"), "funds")
        self.assertFalse(placement_feedback("Max Upgrade"))

    def opening(self, expires):
        r = self.r
        actions = []
        r.reader.wave = ""
        r.desktop.capture.side_effect = [
            prompt(),
            action_rows(),
            action_rows(),
            prompt(),
            prompt(),
            game() if expires else prompt(),
            *([] if expires else [prompt()]*20),
            game(),
        ]

        def press(point, verify, **kw):
            x = round(point[0] * 800)
            self.assertTrue(verify(prompt() if x < 400 else action_rows()))
            if x == 352:
                self.assertTrue(r.opening_scan_done)
                self.assertTrue(r.walk_checked)
            actions.append(x)
            return True

        r.desktop.confirmed_click.side_effect = press
        r.desktop.click.side_effect = lambda p: actions.append(round(p[0] * 800))
        r.desktop.top_down.side_effect = lambda: actions.append("camera")
        enter_match(r)
        self.assertFalse(actions)

        def board():
            r.read()
            raise InterruptedError()

        r.board = board
        self.assertRaises(InterruptedError, r.play_field)
        self.assertEqual(actions, [28, 524, 583, "camera"] + ([] if expires else [352]))

    def test_yes_after_camera(self):
        self.opening(False)

    def test_expired_yes_not_clicked(self):
        self.opening(True)

    def test_only_named_farms(self):
        self.assertEqual(
            currency_slots(
                {1: Unit("Bulby"), 2: Unit("C.E.O."), 3: Unit("Zombie"), 5: Unit(), 6: Unit("New")}
            ),
            {1, 2},
        )
        self.assertEqual(currency_slots({5: Unit(), 6: Unit("Windsong")}), set())
        self.assertEqual(currency_slots({5: Unit("CEO"), 6: Unit("Bulby")}), {5, 6})

    def test_missing_row_or_stale_tile_receives_no_click(self):
        r = self.r
        r.desktop.confirmed_click.side_effect = lambda p, check, **kw: check(game())
        self.assertFalse(r.overview.buy(Row(624, 217, 5, 800)))
        self.assertFalse(r.overview.farm_upgrades)


class Drawer:
    def __init__(self, active):
        self.active = active
        self.prices = [2000, 5000, 800, 900]
        self.opened = False
        self.actions = []
        self.cash = 10000

    def capture(self):
        f = game()
        d = ImageDraw.Draw(f)
        x = 493 if self.opened else 775
        d.polygon([(x - 12, 282), (x + 12, 300), (x - 12, 318)], fill="yellow")
        d.rectangle((x - 6, 294, x, 305), fill="white")
        if self.opened:
            for i, price in enumerate(self.prices):
                x = 624 + (i % 2) * 130
                y = 129 + (i // 2) * 88
                d.rectangle((x - 91, y - 29, x - 69, y - 12), fill="red")
                d.rectangle((x - 83, y - 24, x - 78, y - 16), fill="white")
                d.rectangle((x - 4, y + 14, x + 26, y + 33), fill="cyan")
                d.rectangle((x - 26, y - 10, x + 26, y + 10), fill="lime" if price else "gray")
        return f

    def __call__(self, frame):
        return [Word("Wave 4", 0.24, 0.11)]

    def line(self, f, box, threshold):
        if box == TITLE:
            return "Unit Overview"
        if box[0] == 359:
            return str(self.cash)
        if box[1] > 440 or box[0] == 0:
            return "Auto Upg: Active" if self.active else "Auto Upg: Inactive"
        x, y = (box[0] + box[2]) // 2, (box[1] + box[3]) // 2
        i = int(x > 660) + 2 * int(y > 190)
        if x in (569, 699):
            return ["Zombie", "Commander", "Bulby", "CEO"][i]
        return "Upg:" + str(self.prices[i]) if self.prices[i] else "Max"

    def confirmed_click(self, p, check, **kwargs):
        assert check(self.capture())
        if p == AUTO:
            self.active = not self.active
            self.actions.append("on" if self.active else "off")
        elif p[1] == 0.5:
            self.opened = not self.opened
            self.actions.append("open" if self.opened else "close")
        else:
            assert not self.active
            x, y = round(p[0] * 800), round(p[1] * 600)
            i, = [index for index, (cx, cy) in enumerate(rows(self.capture()))
                  if abs(cx - x) <= 25 and abs(cy - y) <= 9]
            assert i >= 2 and self.prices[i] > 0
            self.actions.append(i)
            self.cash -= self.prices[i]
            self.prices[i] = 1200 if self.prices[i] == 800 else 0
        return True

    def guard(self):
        pass


class Economy(unittest.TestCase):
    def test_plural_switch_and_obscured_notice(self):
        d = Drawer(False)
        d.opened = True
        f = d.capture()
        for label, expected in (("Auto Upgs Paused", False), ("Auto Upgs Active", True),
                                ("uto Upgs Paused", None), ("Auto Upgs Inactive", False)):
            d.line = lambda frame, box, threshold: "Unit Overview" if box == TITLE else label
            self.assertIs(auto_state(f, d), expected)

    def setup_game(self, active):
        d = Drawer(active)
        r = Run(None, "Planet Greenie Infinite", threading.Event())
        r.phase = "overview"
        r.entering = False
        r.reader = r.desktop = d
        r.wait = MagicMock()
        r.units = {1: Unit("Commander"), 2: Unit("Zombie"), 5: Unit("Bulby"), 6: Unit("CEO")}
        r.initial = [Card(0.2 + 0.06 * i, 0.905, 400, i) for i in r.units]
        r.capped = set(r.units)
        r.placed.update(r.units.keys())
        return r, d

    def test_green_buttons_then_team(self):
        r, d = self.setup_game(False)
        r.overview.upgrade()
        self.assertEqual(d.actions, ["open", 2, 2, 3, "on", "close"])

    def test_pause_active_until_done(self):
        r, d = self.setup_game(True)
        r.overview.upgrade()
        self.assertEqual(d.actions, ["open", "off", 2, 2, 3, "on", "close"])

    def test_already_maxed_active(self):
        r, d = self.setup_game(True)
        d.prices[2:] = [0, 0]
        r.overview.upgrade()
        self.assertEqual(d.actions, ["open", "close"])

    def test_inactive_is_not_active(self):
        r, d = self.setup_game(False)
        d.opened = True
        self.assertIs(auto_state(d.capture(), r.reader), False)

    def test_income_before_farm_purchase(self):
        r, d = self.setup_game(False)
        d.cash = 100

        def income(seconds):
            if seconds == 0.42:
                self.assertEqual(d.actions, ["open"])
                d.cash = 10000

        r.wait = income
        r.overview.upgrade()
        self.assertEqual(d.actions, ["open", 2, 2, 3, "on", "close"])
