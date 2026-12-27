"""Check that the form and CLI launch the same route without starting a real match."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from aa_cli.cli import Shell
from aa_cli.config.commands import RunOptions, words
from aa_cli.config.levels import Levels
from aa_cli.config.plan import Plan
from aa_cli.desktop.dock import fit_rect, panel_widths
from aa_cli.gameplay.commander import CommanderChain
from aa_cli.gameplay.direct import manage
from aa_cli.gameplay.squad import Tower, Unit
from aa_cli.gui.model import ACTIONS, PARTIES, Order, catalog, command, load_priorities, save_priorities


class GuiModelTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.levels = Levels(self.root)

    def test_catalog_includes_every_route_and_custom_stages(self):
        self.levels.add("Faraway World")
        modes = catalog(self.levels)
        routes = [
            route
            for mode, stages in modes.items()
            if mode != "area"
            for acts in stages.values()
            for route in acts.values()
        ]
        self.assertCountEqual(routes, list(self.levels.routes()))
        self.assertEqual(modes["story"]["Shibuya District"]["6"], "story Shibuya District 6")
        self.assertEqual(modes["other"]["Faraway World"][""], "other Faraway World")
        self.assertEqual(modes["area"]["Infinity Mansion"][""], "area mansion")

    def test_form_and_cli_resolve_identically_without_starting_a_game(self):
        # Avoid creating any actual Live session, stop key or windows.
        shell = object.__new__(Shell)
        shell.levels = self.levels
        shell.controller = MagicMock(state="idle")
        shell.stopkey = MagicMock(active=True)
        shell.live = MagicMock()
        shell.live.active = False
        shell.settings = MagicMock(root=self.root)
        with patch("aa_cli.cli.os") as platform:
            platform.name = "nt"
            platform.environ = {}
            for route, name in self.levels.routes().items():
                for action, mode in zip(ACTIONS, ("play", "repeat", "play")):
                    for party in PARTIES:
                        with self.subTest(route=route, action=action, party=party):
                            shell.live.start.reset_mock()
                            shell.live.start.return_value = "OK"
                            # The same form can retain values from previous modes.
                            # Only options valid on this destination should survive.
                            line = command(route, action, party, wave="50", keys="0", hordes=True)
                            shell.execute(words(line))
                            call = shell.live.start.call_args
                            self.assertEqual(call.args, (name, mode))
                            options = dict(call.kwargs)
                            folder = options.pop("record_folder", None)
                            self.assertEqual(folder is not None, action == "Record")
                            RunOptions(**options).validate(name, mode)

    def test_options_never_leak_to_other_modes(self):
        cases = [
            ("infinite Snowy Town", "Solo", "repeat infinite Snowy Town --solo --wave 50"),
            ("dungeon", "Solo", "repeat dungeon --keys 3"),
            ("dungeon keys", "Solo", "repeat dungeon keys"),
            ("stadium climb", "Solo", "repeat stadium climb --solo --hordes"),
            ("area stadium", "Solo", "area stadium"),
            ("misty day", "Solo", "repeat misty day"),
            ("portal Shibuya", "Solo", "repeat portal Shibuya"),
        ]
        for route, party, expected in cases:
            self.assertEqual(command(route, "Repeat", party, "50", "3", True), expected)
        self.assertEqual(command("infinite Walled City"), "infinite Walled City")

    def test_settings_column_only_uses_space_left_after_the_player_fits(self):
        # Include a larger minimum imposed by the player on a scaled display.
        for stage, gap in ((818, 16), (808, 8), (800, 0), (960, 16)):
            width, side = panel_widths(stage, gap, 2560)
            self.assertGreater(side, 0)
            self.assertEqual(panel_widths(stage, gap, width), (width, side))
            self.assertEqual(panel_widths(stage, gap, width - 1), (stage + 358 + 3 * gap, 0))
        self.assertEqual(panel_widths(0, 8, 2560), (374, 0))

    def test_edit_roundtrip(self):
        original = Plan()
        order = Order.from_plan(original)
        self.assertEqual(order.plan(original), original)
        order.move(False, 4, 0)
        order.move(True, 2, 0)
        order.enabled.remove(3)
        order.focus = True
        order.caps[2] = "1"
        plan = order.plan(original)
        self.assertEqual(plan.placement, ((2, 1), (1, None), (4, None), (5, None), (6, None)))
        self.assertEqual(plan.upgrades, (4, 1, 2, 3, 5, 6))
        self.assertTrue(plan.focus)
        self.assertEqual(plan.pending({1, 2, 3, 5}, set(), {2: 1}), [1, 5])
        self.assertEqual(Order.from_plan(plan).plan(plan), plan)
        labels = ["Elyssia", "Zombie", "", "", "C.E.O.", "Bulby"]
        path = self.root / "priority.json"
        save_priorities(path, plan, labels)
        self.assertEqual(load_priorities(path), (plan, labels))
        path.write_text(json.dumps({"plan": [["upgrade", "1", "1"]], "labels": labels}))
        with self.assertRaises(ValueError):
            load_priorities(path)

    def test_rules_round_trip(self):
        plan = Plan(((1, 2),), (3, 1), True, False, False, lane_percent=71, click_to_move=False)
        self.assertEqual(Order.from_plan(plan).plan(plan), plan)
        self.assertEqual(Plan.from_commands(plan.commands()), plan)

    def test_legacy_commands_and_reset(self):
        for cmd in ("plan upgrade 2 1", "plan upgrade --focus 2 1"):
            plan = Plan().edit(words(cmd)[1:])
            self.assertEqual(plan.commands(), [words(cmd)[1:]])
            self.assertEqual(Order.from_plan(plan).plan(plan), plan)
            self.assertEqual(plan.edit(["reset"]), Plan())
        with self.assertRaises(ValueError):
            Plan().edit(["upgrade", "--focus"])
        order = Order.from_plan(Plan())
        order.custom_place = True
        order.caps[3] = "100"
        with self.assertRaises(ValueError):
            order.plan(Plan())
        order.enabled.clear()
        with self.assertRaises(ValueError):
            order.plan(Plan())

    def test_focus_does_not_move_support_ahead_of_damage_or_income(self):
        def exercise(focus, stall, economy=True, supports=True):
            run = MagicMock()
            run.plan = Plan(
                upgrades=(3, 1, 2, 4), focus=focus, economy_first=economy, supports_last=supports
            )
            run.units = {1: Unit("Elyssia"), 2: Unit("Zombie"), 3: Unit("Windsong"), 4: Unit("Bulby")}
            run.manager.towers = [Tower(s, (0.3, 0.4)) for s in (2, 1, 3, 4)]
            run.manager.schedule = CommanderChain()
            run.observe.return_value = MagicMock(panel=False, feedback="", placement_hint=False)
            run.clock.side_effect = range(0, 10000, 4)
            visits = []

            def visit(session, tower):
                visits.append(tower.slot)
                tower.maxed = tower.slot != 1 or visits.count(1) >= stall

            with (
                patch("aa_cli.gameplay.direct.upgrade", side_effect=visit),
                patch("aa_cli.gameplay.direct.close_selected"),
                patch("aa_cli.gameplay.direct.watch_match"),
            ):
                manage(run)
            return visits

        self.assertEqual(exercise(False, 2), [4, 1, 2, 1, 3])
        self.assertEqual(exercise(True, 2), [4, 1, 1, 2, 3])
        self.assertEqual(exercise(False, 1, False, True), [1, 2, 4, 3])
        self.assertEqual(exercise(False, 1, True, False), [4, 3, 1, 2])
        self.assertEqual(exercise(False, 1, False, False), [3, 1, 2, 4])
        stalled = exercise(True, 18)
        self.assertLess(stalled.index(2), 18)
        self.assertEqual(stalled[-1], 3)

    def test_frame_margins_and_negative_monitor_coordinates(self):
        # Native rectangle includes a 7px invisible resize margin each side.
        outer = (30, 80, 916, 719)
        visible = (37, 80, 902, 712)
        rect, hole = fit_rect((-1600, 150, 818, 654), outer, visible, (900, 680))
        self.assertEqual(rect, (-1599, 161, 816, 639))
        self.assertEqual(hole, (8, 11, 802, 632))
        with self.assertRaises(ValueError):
            fit_rect((0, 0, 700, 654), outer, visible, (900, 680))
