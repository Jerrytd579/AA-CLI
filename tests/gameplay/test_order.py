"""Scripted matches for ordered placement, voting and currency priorities."""

import threading
import unittest
from unittest.mock import MagicMock, patch

from aa_cli.gameplay.live import Run
from aa_cli.gameplay.overview import TITLE, Row, auto_state
from aa_cli.gameplay.squad import Unit, currency_slots
from aa_cli.navigation.journey import enter_match
from aa_cli.vision.field import Card, Hud, placement_feedback
from tests.support.overview import Drawer, setup_game
from tests.support.screens import Lines, action_rows, game, prompt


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
            *([] if expires else [prompt()] * 20),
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

    def test_opening_obeys_the_target_and_still_votes_if_walking_is_disabled(self):
        for enabled in (True, False):
            with self.subTest(enabled=enabled):
                r = self.r
                r.reset_match()
                r.phase, r.entering, r.visual_mode = "opening", False, True
                r.setup_times["Camera"] = 0
                r.plan = r.plan.edit(["lane", "37"]).edit(["walk-to-lane", "on" if enabled else "off"])
                r.desktop.reset_mock()
                r.desktop.capture.return_value = prompt()
                r.reader.wave = ""
                r.approach_lane = MagicMock(return_value=False)
                with (
                    patch("aa_cli.gameplay.observation.detect_board", return_value=None),
                    patch("aa_cli.gameplay.observation.opening_approach") as read,
                ):
                    self.assertTrue(r.handle_ballot(prompt()))
                    if enabled:
                        self.assertEqual(read.call_args.kwargs["goal"], 0.37)
                        r.approach_lane.assert_called_once_with(
                            None, before_vote=True, step=read.return_value
                        )
                    else:
                        read.assert_not_called()
                        r.approach_lane.assert_not_called()
                    r.desktop.confirmed_click.assert_not_called()
                    self.assertTrue(r.handle_ballot(prompt()))
                    r.desktop.confirmed_click.assert_called_once()

    def arrive_before_vote(self, words):
        """Load the first game frame without sending movement or voting."""
        from dataclasses import replace

        from tests.support.terrain import field

        r = self.r
        r.multiplayer = r.launched_match = True
        r.plan = replace(r.plan, lane_percent=80)
        r.prestart = False
        r.frame = field(turns=2)
        r.words = words
        r.prepare_view = MagicMock()
        r.map_field = MagicMock(return_value="ready")
        self.assertEqual(r.play_field(), "ready")
        self.assertFalse(r.prestart)
        r.desktop.walk.assert_not_called()
        r.desktop.confirmed_click.assert_not_called()
        return r

    def test_public_field_before_the_vote_keeps_the_pre_teleport_road(self):
        from aa_cli.vision.signals import FIELD
        from tests.support.terrain import covered_heart

        r = self.arrive_before_vote([FIELD])
        self.assertIs(r.before_spawn, r.frame)
        self.assertIsNone(r.early_route)
        # Cover the entire heart after teleport. Only the original view
        # can supply the road, but the new arrow points the opposite way.
        now = covered_heart()
        now.paste("#182e4b", (763, 495, 781, 504))
        vote = prompt()
        vote.paste(now.crop((640, 440, 800, 600)), (640, 440))
        r.phase = "opening"
        r.setup_times["Camera"] = 0
        r.reader.wave = ""
        r.desktop.capture.return_value = vote
        r.approach_lane = MagicMock(return_value=False)
        with patch("aa_cli.gameplay.observation.detect_board", side_effect=ValueError):
            self.assertTrue(r.handle_ballot(vote))
        step = r.approach_lane.call_args.kwargs["step"]
        self.assertEqual(step.goal, 0.8)
        self.assertLess(step.target[0], 0.5)
        self.assertIsNone(r.before_spawn)
        r.desktop.confirmed_click.assert_not_called()

    def test_joining_after_wave_one_does_not_save_an_opening_road(self):
        from tests.support.screens import WAVE

        r = self.arrive_before_vote([WAVE])
        self.assertIsNone(r.before_spawn)
        self.assertIsNone(r.early_route)

    def test_nearby_arrows_do_not_end_the_minimap_scan(self):
        r = self.r
        r.phase, r.entering, r.visual_mode = "opening", False, True
        r.setup_times["Camera"] = 0
        r.before_spawn = start = prompt()
        r.desktop.capture.return_value = prompt()
        r.reader.wave = ""
        r.approach_lane = MagicMock(return_value=False)
        road = ([], [], {(52, 39)}, (104, 78))

        def visible(*args, report, **kwargs):
            report["source"] = "Opening arrows"
            return road

        target = object()
        with (
            patch("aa_cli.gameplay.observation.detect_board", side_effect=visible),
            patch("aa_cli.gameplay.observation.opening_approach", side_effect=[None, target]) as read,
        ):
            self.assertTrue(r.handle_ballot(prompt()))
        self.assertEqual(read.call_count, 2)
        self.assertIs(read.call_args.kwargs["before_spawn"], start)
        self.assertIsNone(r.before_spawn)
        r.approach_lane.assert_called_once_with(road, before_vote=True, step=target)
        r.desktop.confirmed_click.assert_not_called()

    def test_early_walk_only_saves_samples_when_the_player_has_a_target(self):
        """Keep the whole opening sweep if we will use that view for placement."""
        from aa_cli.vision.minimap import Approach

        for point, captures in (((0.33, 0.44), 3), (None, 9)):
            with self.subTest(point=point):
                r = self.r
                r.reset_match()
                r.phase, r.entering, r.visual_mode = "opening", False, True
                r.setup_times["Camera"] = 0
                r.desktop.reset_mock()
                r.desktop.capture.return_value = prompt()
                r.reader.wave = ""
                r.approach_lane = MagicMock(return_value=False)
                target = Approach(0.50, point, (42, 48))
                with (
                    patch("aa_cli.gameplay.observation.green_route", return_value=object()),
                    patch("aa_cli.gameplay.observation.detect_board", return_value=None),
                    patch("aa_cli.gameplay.observation.opening_approach", return_value=target),
                ):
                    self.assertTrue(r.handle_ballot(prompt()))
                self.assertEqual(r.desktop.capture.call_count, captures)
                r.approach_lane.assert_called_once_with(None, before_vote=True, step=target)
                r.desktop.confirmed_click.assert_not_called()

    def test_switches_cover_spawn_preview_walk_and_obstacle_fallback(self):
        from aa_cli.vision.minimap import Approach

        r = self.r
        r.plan = r.plan.edit(["teleport-spawn", "off"]).edit(["click-to-move", "off"])
        road = ([], [], {(73, y) for y in range(25, 53)}, (104, 78))
        with patch("aa_cli.gameplay.positioning.position_at_spawn") as teleport:
            r.prepare_view()
            teleport.assert_not_called()
        r.walk_to_road = MagicMock()
        self.assertFalse(r.approach_lane(road))
        r.desktop.capture.assert_not_called()
        # A stationary arrow can be a late minimap update. Retry the same
        # direction once on foot, without jumping or opening Roblox settings.
        view = prompt()
        r.desktop.capture.return_value = view
        r.covered_view = MagicMock(return_value=False)
        step = Approach(0.5, (0.5, 0.27), (133, 75), 2, 15, goal=0.72)
        with patch("aa_cli.gameplay.positioning.map_approach", return_value=step):
            r.follow_minimap(view, step)
        self.assertEqual([call.args[0] for call in r.desktop.walk.call_args_list], ["W", "W"])
        r.desktop.jump.assert_not_called()
        r.walk_to_road.assert_not_called()
        self.assertIn("target 72% not reached", r.lane_summary)

        r.plan = r.plan.edit(["walk-to-lane", "off"]).edit(["click-to-move", "on"])
        r.walk_checked = False
        r.desktop.reset_mock()
        self.assertFalse(r.approach_lane(road, step=step, before_vote=True))
        self.assertFalse(r.approach_lane(road))
        r.desktop.walk.assert_not_called()
        r.desktop.jump.assert_not_called()
        r.walk_to_road.assert_not_called()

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


class Economy(unittest.TestCase):
    def test_disabled_economy_rule_leaves_spending_to_the_team(self):
        from aa_cli.config.plan import Plan

        r, d = setup_game(False)
        r.plan = Plan(economy_first=False)
        r.overview.upgrade()
        self.assertEqual(d.actions, ["open", "on", "close"])

    def test_plural_switch_and_obscured_notice(self):
        d = Drawer(False)
        d.opened = True
        f = d.capture()
        for label, expected in (
            ("Auto Upgs Paused", False),
            ("Auto Upgs Active", True),
            ("uto Upgs Paused", None),
            ("Auto Upgs Inactive", False),
        ):
            d.line = lambda frame, box, threshold: "Unit Overview" if box == TITLE else label
            self.assertIs(auto_state(f, d), expected)

    def test_green_buttons_then_team(self):
        r, d = setup_game(False)
        r.overview.upgrade()
        self.assertEqual(d.actions, ["open", 2, 2, 3, "on", "close"])

    def test_pause_active_until_done(self):
        r, d = setup_game(True)
        r.overview.upgrade()
        self.assertEqual(d.actions, ["open", "off", 2, 2, 3, "on", "close"])

    def test_already_maxed_active(self):
        r, d = setup_game(True)
        d.prices[2:] = [0, 0]
        r.overview.upgrade()
        self.assertEqual(d.actions, ["open", "close"])

    def test_inactive_is_not_active(self):
        r, d = setup_game(False)
        d.opened = True
        self.assertIs(auto_state(d.capture(), r.reader), False)

    def test_income_before_farm_purchase(self):
        r, d = setup_game(False)
        d.cash = 100

        def income(seconds):
            if seconds == 0.42:
                self.assertEqual(d.actions, ["open"])
                d.cash = 10000

        r.wait = income
        r.overview.upgrade()
        self.assertEqual(d.actions, ["open", 2, 2, 3, "on", "close"])
