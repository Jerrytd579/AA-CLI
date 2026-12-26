"""Exercise the route from stage selection to results with a scripted game and no Windows input."""

import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from PIL import Image, ImageDraw

from aa_cli.gameplay.live import Run
from aa_cli.gameplay.squad import (
    Manager,
    Tower,
    Unit,
    cooldown,
    identify,
    terrain_restriction,
    upgrade_price,
)
from aa_cli.navigation.journey import enter_match
from aa_cli.navigation.selector import Target
from aa_cli.vision.board import detect_board
from aa_cli.vision.reading import Word


def word(s, x=0.5, y=0.3):
    return Word(s, x, y)


def field():
    image = Image.new("RGB", (900, 550), "#448044")
    d = ImageDraw.Draw(image)
    d.line([(230, 340), (510, 340), (510, 145)], fill="#bea375", width=40)
    d.rectangle((556, 223, 623, 261), fill="#446744")
    d.rectangle((556, 210, 623, 242), fill="#999966")
    return image


class Perception(unittest.TestCase):
    def test_lane_hill_and_blank(self):
        f = field()
        g, h, lane, (w, height) = detect_board([f, f])
        self.assertGreater(len(g), 2)
        self.assertTrue(
            any(550 < x * f.width < 630 and 215 < y * f.height < 247 for x, y in h[:8])
        )
        self.assertIn((int(w * 0.563), int(height * 0.54)), lane)
        with self.assertRaises(ValueError):
            detect_board([Image.new("RGB", f.size)] * 2)

    def test_tooltip_and_panel(self):
        self.assertEqual(
            identify([word("Falcon", 0.5, 0.5), word("Hill", 0.5, 0.54)]),
            Unit("Falcon", "hill"),
        )
        self.assertEqual(identify([word("Unit: Unknown Hero")]), Unit("Unknown Hero"))
        self.assertEqual(identify([word("Wenda")]).support, "magic")
        self.assertEqual(
            terrain_restriction([word("Can only be placed on hills")]), "hill"
        )
        self.assertEqual(upgrade_price([word("Upgrade ¥1,150")]), 1150)
        self.assertIsNone(upgrade_price([word("Sell ¥500")]))
        self.assertEqual(cooldown([word("Cooldown: 5s")]), 5)

    def test_unverified_world_never_launches(self):
        r = MagicMock()
        r.level = "Magic Town Act 3"
        r.read.side_effect = [
            [word("Select World"), word("Magic Town", 0.75)],
        ] * 3 + [[word("Select World"), word("Wrong World", 0.3), word("Act 3", 0.35)]] * 13
        with self.assertRaisesRegex(ValueError, "verify"):
            enter_match(r)
        r.desktop.click.assert_called_once()
        self.assertEqual(Target.parse("Storm Hideout (Raid)").mode, "Raid")

    def test_single_commander_reserved_for_chain(self):
        r = MagicMock()
        r.units = {1: Unit("Commander"), 2: Unit("Wenda")}
        m = Manager(r)
        m.towers = [Tower(1, (0.5, 0.5)), Tower(2, (0.6, 0.5))]
        self.assertFalse(m.due(m.towers[0], 100))
        self.assertTrue(m.due(m.towers[1], 100))
        m.ability(m.towers[0], 100)
        r.desktop.click.assert_not_called()

    def test_effect_timer_reanchors_rotation(self):
        r = MagicMock()
        r.units = {1: Unit("Windsong")}
        m = Manager(r)
        m.towers = [Tower(1, (0.5 + i * 0.025, 0.55)) for i in range(4)]
        m.open = lambda t: (None, [word("Sky Enchantment", 0.3, 0.4)])
        r.words = [
            word("Cooldown: 54s", 0.3, 0.4),
            word("Magic damage buff +100% (27s)", 0.3, 0.5),
        ]
        with patch("aa_cli.gameplay.squad.time.monotonic", return_value=100):
            m.ability(m.towers[0], 100)
        with patch("aa_cli.gameplay.squad.time.monotonic", return_value=106):
            m.ability(m.towers[1], 106)
        self.assertEqual(m.next_group["magic"], 127)
        self.assertEqual(m.observed_peak, {"magic": 100})

    def test_missing_cast_receipt_does_not_advance_rotation(self):
        r = MagicMock()
        r.units = {1: Unit("Wenda")}
        m = Manager(r)
        m.towers = [Tower(1, (0.55, 0.5))]
        m.open = lambda t: (None, [word("Use Ability")])
        r.words = [word("Use Ability")]
        m.ability(m.towers[0], 100)
        self.assertFalse(m.casts)
        self.assertFalse(m.observed_peak)


class ScreenGame:
    """Scripted visible UI driving the actual Run, placement and panel managers."""

    def __init__(self):
        self.vote_seen=False
        self.screen = "lobby"
        self.image = field()
        self.hover = self.selected = self.panel = None
        self.built = {}
        self.terrain_error = False
        self.auto = set()
        self.cast = set()
        self.actions = []
        self.cash = 9000
        self.reads = 0

    def capture(self):
        return self.image

    def guard(self):
        pass

    def aim(self, p):
        self.hover = (
            1
            if abs(p[0] - 0.4) < 0.02 and p[1] > 0.85
            else 2
            if abs(p[0] - 0.59) < 0.02 and p[1] > 0.85
            else None
        )

    def fit(self):
        self.fitted = True

    def lobby_click(self, point, name):
        self.click(point)

    def walk(self, keys, seconds, **kwargs):
        assert self.screen == "door"
        self.screen = "world"

    def deselect(self):
        self.selected = None
        self.terrain_error = False

    def upgrade(self):
        assert self.panel
        self.actions.append(("upgrade", self.panel))
        self.cash -= 900
        self.after_upgrade = 2

    def scroll(self, *args):
        pass

    def orbit(self, *args):
        pass

    def click(self, p):
        transitions = {
            "lobby": "travel_menu",
            "travel_menu": "door",
            "world": "act",
            "act": "launch",
            "launch": "vote",
            "vote": "match",
        }
        if self.screen == "lobby":
            assert self.fitted and p == (86/800, 297/600)
        if self.screen == "world":
            assert p == (696/800, 375/600)
        if self.screen == "act":
            assert p == (288/800, 308/600)
        if self.screen == "travel_menu" and p != (530/800, 325/600):
            return
        if self.screen in transitions:
            self.screen = transitions[self.screen]
            return
        if p[1] > 0.85:
            self.selected = 1 if p[0] < 0.5 else 2
            self.panel = None
        elif self.selected:
            slot = self.selected
            if slot == 2 and not (556 < p[0] * 900 < 623 and 210 < p[1] * 550 < 243):
                self.terrain_error = True
                return
            self.cash -= 400 if slot == 1 else 800
            self.built[p] = slot
            self.actions.append(("place", slot))
            self.selected = None
        elif p == (0.22, 0.46):
            self.auto.add(self.panel)
        elif p == (0.23, 0.52):
            self.cast.add(self.panel)
        else:
            self.panel = self.built.get(p)

    def ocr(self, frame):
        if hasattr(self, "after_upgrade"):
            if self.after_upgrade == 0:
                self.screen = "victory"
            self.after_upgrade -= 1
        self.reads += 1
        if self.reads > 180:
            raise AssertionError("Replay stalled")
        menus = {
            "lobby": [word("Areas", 0.9, 0.8), word("Play", 0.1, 0.49)],
            "travel_menu": [word("Regular", .55, .46), word("Stages", .55, .50), word("Cancel", .50, .92)],
            "door": [word("Players: 0 / 4")],
            "world": [word("Select World"), word("Magic Town", 0.76, 0.625)],
            "act": [
                word("Select World"),
                word("Magic Town", 0.3, 0.24),
                word("Act 2", 0.34, 0.51),
            ],
            "launch": [word("Start")],
            "vote": [word("Vote Start")],
            "victory": [word("Victory")],
        }
        if self.screen=="vote" and getattr(self,"vote_seen",False):
            self.screen="match"  # automatic countdown when the gear is absent
        if self.screen=="vote":
            self.vote_seen=True
        if self.screen in menus:
            return menus[self.screen]
        words = [
            word("Wave 7", 0.5, 0.08),
            word(str(self.cash), 0.5, 0.8),
            word("400", 0.4, 0.95),
            word("800", 0.59, 0.95),
        ]
        if self.hover and not self.selected and not self.panel:
            words.extend(
                [
                    word(
                        "Unit: " + ("Commander" if self.hover == 1 else "Falcon"),
                        0.5,
                        0.57,
                    ),
                    word("Ground" if self.hover == 1 else "Hill", 0.5, 0.64),
                ]
            )
        if self.terrain_error:
            words.append(word("Can only be placed on hills", 0.48, 0.38))
        if self.selected:
            words.append(
                word(
                    "Max placements"
                    if self.selected in self.built.values()
                    else "Rotate",
                    0.52,
                    0.65,
                )
            )
        if self.panel:
            words += [word("Upgrade ¥900", 0.23, 0.7)]
            if self.panel == 1:
                words.append(
                    word(
                        "Cooldown: 60s" if self.panel in self.cast else "Use Ability",
                        0.23,
                        0.52,
                    )
                )
            else:
                words.append(
                    word(
                        "Auto ability on"
                        if self.panel in self.auto
                        else "Auto ability off",
                        0.22,
                        0.46,
                    )
                )
        return words


def team_upgrade(overview):
    game = overview.run.desktop
    assert overview.run.deployed() and not game.auto
    game.actions.append(("team upgrade", None))
    game.after_upgrade = 6


class FullRun(unittest.TestCase):
    @patch("aa_cli.gameplay.live.Overview.upgrade", team_upgrade)
    def test_lobby_to_victory(self):
        game = ScreenGame()
        with tempfile.TemporaryDirectory() as d:
            run = Run(
                SimpleNamespace(root=Path(d)), "Magic Town Act 2", threading.Event()
            )
            run.wait = lambda s: None
            with (
                patch("aa_cli.gameplay.live.Desktop", return_value=game),
                patch("aa_cli.gameplay.live.Reader", return_value=game.ocr),
            ):
                run.worker()
            self.assertEqual(run.message, "Victory")
            self.assertEqual(game.actions[:2], [("place", 1), ("place", 2)])
            self.assertEqual(game.actions[2][0], "team upgrade")
            self.assertEqual(game.auto, {2})
            self.assertEqual(game.cast, set())
            self.assertEqual(run.units[2], Unit("Falcon", "hill"))
            self.assertEqual(run.capped, {1, 2})
            self.assertEqual(sum(t.upgrades for t in run.manager.towers), 0)
            self.assertIn(next(p for p, s in game.built.items() if s == 2), run.hills)


class ReplayRun(unittest.TestCase):
    @patch("aa_cli.gameplay.live.Overview.upgrade", team_upgrade)
    def test_repeat_rebuilds_team_and_stops_during_second_match(self):
        game = ScreenGame()
        real_ocr, real_click = game.ocr, game.click
        rounds = []

        def read(frame):
            if len(rounds) == 1 and len(game.built) == 2:
                raise InterruptedError("Stopped")
            words = real_ocr(frame)
            if game.screen == "victory":
                words.append(word("Replay", .63, .46))
            return words

        def click(point):
            if game.screen == "victory":
                self.assertEqual(point, (.63, .46))
                rounds.append(dict(game.built))
                game.__init__()
                # ScreenGame's upgrade installs this instance attribute.
                del game.after_upgrade
                game.screen = "vote"
            else:
                real_click(point)

        game.click = click
        with tempfile.TemporaryDirectory() as path:
            run = Run(SimpleNamespace(root=Path(path)), "Magic Town Act 2", threading.Event(), "repeat")
            run.wait = lambda delay: None
            with patch("aa_cli.gameplay.live.Desktop", return_value=game), patch("aa_cli.gameplay.live.Reader", return_value=read):
                run.worker()
        self.assertEqual(run.message, "Stopped")
        self.assertEqual(run.completed, 1)
        self.assertEqual(len(rounds[0]), 2)
        self.assertEqual(len(game.built), 2)
        self.assertEqual(run.capped, {1})  # Slot 1 capped again before slot 2 was placed.
