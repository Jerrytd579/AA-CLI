"""Exercise per-copy upgrade retries when animations or nearby units hide the selected panel."""

import threading
import unittest
from unittest.mock import MagicMock, patch

from PIL import Image, ImageDraw

from aa_cli.gameplay.commander import CommanderChain
from aa_cli.gameplay.direct import CLOSE, UPGRADE, manage, upgrade, watch_match
from aa_cli.gameplay.live import Run
from aa_cli.gameplay.squad import Tower, Unit
from tests.support.files import REPORTS, gameplay_image


class Direct(unittest.TestCase):
    def test_a_clear_neighbor_marker_invalidates_both_max_probes(self):
        from aa_cli.gameplay.direct import accept_max
        from aa_cli.vision.signals import selected_neighbor

        run = MagicMock()
        run.reader.line.return_value = "Windsong"
        first = Tower(4, (0.4, 0.5), automatic=True, selected_probe=(0, 0))
        second = Tower(4, (0.45, 0.5))
        run.manager.towers = [first, second]
        view = Image.new("RGB", (800, 600), "#354057")
        draw = ImageDraw.Draw(view)

        def marker(x):
            # White-blue V with a black outline, above the selected copy.
            points = [(x - 6, 277), (x, 283), (x + 6, 277)]
            for width, color in [(10, "black"), (3, "#c0dbff")]:
                draw.line(points, fill=color, width=width, joint="curve")
                for px, py in points:
                    r = width // 2
                    draw.ellipse((px - r, py - r, px + r, py + r), fill=color)

        self.assertTrue(accept_max(run, first, view, "windsong", "windsong"))
        self.assertFalse(first.maxed)
        first.selected_probe = (0, -4)
        marker(360)
        self.assertTrue(selected_neighbor(view, first.point, [second.point]))
        self.assertFalse(accept_max(run, first, view, "windsong", "windsong"))
        self.assertIsNone(first.max_probe)
        self.assertTrue(first.automatic)
        self.assertFalse(first.maxed)
        marker(320)
        # Equally bright icons cannot by themselves resolve the selection.
        self.assertFalse(selected_neighbor(view, first.point, [second.point]))
        self.assertFalse(second.maxed)

    def test_mountain_temple_copies_have_separate_selection_markers(self):
        from aa_cli.config.fixed import normalized
        from aa_cli.gameplay.direct import dim_upgrade, maximum, upgrade_ready
        from aa_cli.vision.reading import Reader
        from aa_cli.vision.signals import selected_neighbor

        # These are actual counter-confirmed Windsong locations. The
        # selected fourth copy must not retire the first three as well.
        group = [normalized(p) for p in [(342, 365), (324, 380), (342, 397), (372, 380)]]
        with gameplay_image(REPORTS / "temple51-max-4.png") as frame:
            self.assertTrue(maximum(frame, Reader()))
            self.assertFalse(dim_upgrade(frame))
            for point in group:
                self.assertEqual(
                    selected_neighbor(frame, point, [p for p in group if p != point]), point != group[-1]
                )
        with gameplay_image(REPORTS / "route49-elyssia.png") as window:
            frame = window.crop((1, 31, 801, 631)).convert("RGB")
            self.assertFalse(upgrade_ready(frame))
            self.assertTrue(dim_upgrade(frame))
            self.assertFalse(maximum(frame, Reader()))
            self.assertTrue(selected_neighbor(frame, normalized((342, 335)), [normalized((358, 304))]))

    def test_do_not_pin_or_spend_on_the_adjacent_elyssia(self):
        from aa_cli.config.fixed import normalized
        from aa_cli.gameplay.direct import UPGRADE_PROBES

        run = MagicMock(phase="abilities", recording=None, level="Dungeon")
        run.reader.line.return_value = "Elyssia"
        run.units = {2: Unit("Elyssia")}
        run.manager.schedule = CommanderChain()
        first, second = [Tower(2, normalized(p)) for p in ((342, 335), (358, 304))]
        run.manager.towers = [first, second]
        with (
            gameplay_image(REPORTS / "route49-elyssia.png") as window,
            patch("aa_cli.gameplay.direct.close_selected") as close,
        ):
            frame = window.crop((1, 31, 801, 631)).convert("RGB")
            run.desktop.capture.return_value = frame
            upgrade(run, first)
            self.assertEqual(first.selected_probe, UPGRADE_PROBES[0])
            self.assertEqual(first.upgrade_probe, 1)
            self.assertIsNone(first.income_wait)
            with patch("aa_cli.gameplay.direct.upgrade_ready", return_value=True):
                upgrade(run, first)
            self.assertEqual(close.call_count, 2)
            self.assertEqual(first.upgrade_probe, 2)
            self.assertEqual(first.upgrades + second.upgrades, 0)
            run.desktop.confirmed_click.assert_not_called()

    def test_tiny_payouts_do_not_reopen_the_same_disabled_copy_continuously(self):
        from aa_cli.gameplay.direct import awaiting_income, wait_for_income

        run = MagicMock(last_wave_number=7)
        before = Image.new("RGB", (800, 600))
        before.paste("gold", (380, 492, 397, 506))
        run.frame = before.copy()
        run.frame.paste("gold", (400, 492, 416, 506))
        unit = Tower(2, (0.43, 0.48))
        farm = Tower(5, (0.55, 0.48))
        for i in range(5):
            run.clock.return_value = i * 5
            for tower in (unit, farm):
                wait_for_income(run, tower, before, bought=False, farm=tower is farm)
                self.assertEqual(awaiting_income(run, tower), i > 0)
        run.clock.return_value = 21.25
        self.assertFalse(awaiting_income(run, farm))
        self.assertTrue(awaiting_income(run, unit))
        run.last_wave_number = 8
        self.assertFalse(awaiting_income(run, unit))
        # A paid tier or corrected position gets an immediate check again.
        wait_for_income(run, unit, before, bought=True, farm=False)
        self.assertFalse(awaiting_income(run, unit))
        self.assertEqual(unit.dim_streak, 0)
        wait_for_income(run, unit, before, bought=False, farm=False)
        unit.clear_max()
        self.assertIsNone(unit.income_wait)
        self.assertEqual(unit.dim_streak, 0)

    def test_repeated_income_checks_share_digits_and_ignore_spending(self):
        """A different tower spent money. A real payout or timeout can still wake each copy."""
        from aa_cli.gameplay.direct import awaiting_income, wait_for_income
        from aa_cli.vision.match_hud import BalanceProbe

        class Cash:
            def __init__(self):
                self.calls = 0
                self.value = "3,000￥"

            def line(self, frame, rect, threshold):
                self.calls += 1
                return self.value

        run = MagicMock(last_wave_number=3, balance_probe=BalanceProbe(), reader=Cash())
        before = Image.new("RGB", (800, 600))
        before.paste("gold", (380, 492, 397, 506))
        run.clock.return_value = 0
        team = [Tower(2, (x, 0.5)) for x in (0.4, 0.5)]
        for unit in team:
            unit.dim_streak = 3
            wait_for_income(run, unit, before, bought=False, farm=False)
        self.assertEqual(run.reader.calls, 1)
        for tick, value in enumerate(("2700y", "3000", "3,001", "3500"), 4):
            run.clock.return_value = tick
            run.frame = before.copy()
            run.frame.paste("gold", (400, 492, 400 + tick, 506))
            run.reader.value = value
            for unit in team:
                self.assertEqual(awaiting_income(run, unit), tick < 7)
        self.assertEqual(run.reader.calls, 5)
        wait_for_income(run, team[0], run.frame, bought=False, farm=False)
        run.clock.return_value = 16
        self.assertFalse(awaiting_income(run, team[0]))
        wait_for_income(run, team[1], run.frame, bought=False, farm=False)
        run.last_wave_number += 1
        self.assertFalse(awaiting_income(run, team[1]))

    def test_unreadable_cash_cannot_extend_the_retry(self):
        """A cut-off currency label or a darkened screen must still permit a later probe."""
        from aa_cli.gameplay.direct import awaiting_income, wait_for_income
        from aa_cli.vision.match_hud import BalanceProbe

        class Cash:
            def line(self, frame, rect, threshold):
                return "unclear"

        run = MagicMock(last_wave_number=3, balance_probe=BalanceProbe(), reader=Cash())
        run.clock.return_value = 0
        run.frame = Image.new("RGB", (800, 600))
        run.frame.paste("gold", (380, 492, 397, 506))
        unit = Tower(2, (0.43, 0.48))
        unit.dim_streak = 4
        wait_for_income(run, unit, run.frame, bought=False, farm=False)
        run.clock.return_value = 4
        self.assertTrue(awaiting_income(run, unit))
        run.clock.return_value = 5
        self.assertFalse(awaiting_income(run, unit))

    def test_dim_button_keeps_the_useful_point_and_rechecks_on_income(self):
        from aa_cli.gameplay.direct import UPGRADE_PROBES, awaiting_income, dim_upgrade
        from aa_cli.vision.scene import BALANCE_BOX

        run = MagicMock(recording=None, phase="abilities", level="Dungeon")
        run.units = {2: Unit("Elyssia")}
        run.manager.schedule = CommanderChain()
        tower = Tower(2, (0.4, 0.5))
        tower.upgrade_probe = 2
        run.manager.towers = [tower]
        run.clock.return_value = 50
        run.reader.line.return_value = "Elyssia"
        run.frame = Image.new("RGB", (800, 600))
        self.assertFalse(dim_upgrade(run.frame))
        run.frame.paste((20, 61, 12), (154, 369, 264, 392))
        run.frame.paste("gold", (380, 492, 397, 506))
        run.desktop.capture.return_value = run.frame
        with (
            patch("aa_cli.gameplay.direct.panel", return_value=True),
            patch("aa_cli.gameplay.direct.close_selected"),
            patch("aa_cli.gameplay.direct.ability_on_panel"),
            patch("aa_cli.gameplay.direct.maximum") as maximum,
        ):
            upgrade(run, tower)
            maximum.assert_not_called()
        run.desktop.confirmed_click.assert_not_called()
        self.assertFalse(tower.maxed)
        self.assertEqual(tower.selected_probe, UPGRADE_PROBES[2])
        self.assertEqual(tower.upgrade_probe, 2)
        self.assertTrue(awaiting_income(run, tower))
        self.assertFalse(awaiting_income(run, Tower(2, (0.45, 0.5))))
        run.frame.paste("gold", (400, 492, 416, 506))
        self.assertFalse(awaiting_income(run, tower))
        self.assertIsNone(tower.income_wait)
        tower.income_wait = 55, run.frame.crop(BALANCE_BOX)
        run.clock.return_value = 55
        self.assertFalse(awaiting_income(run, tower))
        tower.income_wait = 60, run.frame.crop(BALANCE_BOX)
        run.frame.paste("black", BALANCE_BOX)
        self.assertFalse(awaiting_income(run, tower))

    def test_waiting_farms_share_one_observation_without_releasing_priorities(self):
        from aa_cli.vision.scene import BALANCE_BOX

        run = MagicMock(recording=None, level="Summer Hunt")
        run.manager.schedule = CommanderChain()
        run.units = {1: Unit("Elyssia"), 2: Unit("C.E.O.")}
        run.frame = Image.new("RGB", (800, 600))
        run.frame.paste("gold", (380, 492, 397, 506))
        farms = [Tower(2, (x, 0.5)) for x in (0.4, 0.45, 0.50)]
        for farm in farms:
            farm.income_wait = 15, run.frame.crop(BALANCE_BOX)
        run.manager.towers = [Tower(1, (0.35, 0.5)), *farms]
        run.observe.return_value = MagicMock(panel=False, feedback="", placement_hint=False)
        run.clock.return_value = 10
        visits = []

        def payout(seconds):
            if not visits:
                self.assertEqual(run.observe.call_count, 1)
                run.frame.paste("gold", (401, 492, 414, 506))

        def visit(session, tower):
            visits.append(tower.slot)
            tower.maxed = True

        run.wait.side_effect = payout
        with (
            patch("aa_cli.gameplay.direct.upgrade", side_effect=visit),
            patch("aa_cli.gameplay.direct.close_selected"),
            patch("aa_cli.gameplay.direct.watch_match"),
        ):
            manage(run)
        self.assertEqual(visits, [2, 2, 2, 1])

    def test_foreign_and_changed_titles_do_not_confirm_an_unknown_slot(self):
        run = MagicMock(recording=None, phase="abilities", level="Summer Hunt")
        run.units = {2: Unit(), 3: Unit("Zombio(Risan)")}
        run.manager.schedule = CommanderChain()
        tower = Tower(2, (0.4, 0.5))
        run.manager.towers = [tower, Tower(2, (0.45, 0.5))]
        with (
            patch("aa_cli.gameplay.direct.panel", return_value=True),
            patch("aa_cli.gameplay.direct.service_ballot", return_value=False),
            patch("aa_cli.gameplay.direct.read_identity", return_value="Zombie (Risen)") as title,
            patch("aa_cli.gameplay.direct.maximum", return_value=True) as maximum,
            patch("aa_cli.gameplay.direct.upgrade_ready", return_value=False),
            patch("aa_cli.gameplay.direct.close_selected"),
            patch("aa_cli.gameplay.direct.ability_on_panel"),
        ):
            upgrade(run, tower)
            maximum.assert_not_called()
            for label in ("Elyssia", "Unknown", "Elyssia", "Elyssia"):
                self.assertFalse(tower.maxed)
                title.return_value = label
                upgrade(run, tower)
        self.assertTrue(tower.maxed)

    def test_fast_panel_checks_keep_slow_animation_budget(self):

        from aa_cli.gameplay.direct import close_selected, select_panel

        hidden = Image.new("RGB", (800, 600))
        with gameplay_image(REPORTS / "wind-on.png") as opened:
            for slow in (False, True):
                run = MagicMock()
                run.desktop.capture.side_effect = [hidden, opened] if slow else [opened]
                self.assertIs(select_panel(run, Tower(3, (0.5, 0.5))), opened)
                run.desktop.click.assert_called_once()
                self.assertAlmostEqual(
                    sum(c.args[0] for c in run.wait.call_args_list), 0.39 if slow else 0.15
                )
                run.wait.reset_mock()
                run.desktop.capture.side_effect = [opened, hidden] if slow else [hidden]
                close_selected(run, opened)
                run.desktop.confirmed_click.assert_called_once()
                self.assertAlmostEqual(
                    sum(c.args[0] for c in run.wait.call_args_list), 0.23 if slow else 0.16
                )

    def test_dark_mage_keeps_retrying_past_old_cutoff(self):
        run = MagicMock()
        run.units = {2: Unit("Dark Mage"), 4: Unit("Commander")}
        run.manager.schedule = CommanderChain()
        copies = [Tower(2, (x, 0.4)) for x in (0.3, 0.35, 0.4)]
        run.manager.towers = copies + [Tower(4, (0.5, 0.5))]
        run.observe.return_value = MagicMock(panel=False, feedback="", placement_hint=False)
        run.clock.side_effect = range(0, 10000, 4)
        visits = []

        def visit(session, tower):
            visits.append(tower.point)
            tower.maxed = tower is not copies[1] or visits.count(tower.point) == 19

        with (
            patch("aa_cli.gameplay.direct.upgrade", side_effect=visit),
            patch("aa_cli.gameplay.direct.close_selected"),
            patch("aa_cli.gameplay.direct.watch_match"),
        ):
            manage(run)
        self.assertEqual(visits.count(copies[1].point), 19)
        self.assertEqual(visits[-1], (0.5, 0.5))
        self.assertTrue(all(t.maxed for t in copies))
        run.overview.drawer.assert_not_called()

    def test_duplicate_requires_another_selection_after_apparent_max(self):
        run = MagicMock()
        run.units = {2: Unit("Dark Mage")}
        run.manager.schedule = CommanderChain()
        tower = Tower(2, (0.4, 0.4))
        run.manager.towers = [tower, Tower(2, (0.45, 0.4))]
        run.reader.line.return_value = "Dark Mage"
        with (
            patch("aa_cli.gameplay.direct.panel", return_value=True),
            patch("aa_cli.gameplay.direct.close_selected"),
            patch("aa_cli.gameplay.direct.ability_on_panel"),
            patch("aa_cli.gameplay.direct.upgrade_ready", return_value=False),
            patch("aa_cli.gameplay.direct.maximum", side_effect=[True, False, True, True]),
        ):
            for expected in (False, False, False, True):
                upgrade(run, tower)
                self.assertEqual(tower.maxed, expected)
        clicks = run.desktop.click.call_args_list
        self.assertNotEqual(clicks[0], clicks[1])
        self.assertNotEqual(clicks[2], clicks[3])

    def test_unreadable_hotbar_uses_panel_title_only_for_display(self):
        run = MagicMock(recording=None, phase="abilities", level="Summer Hunt")
        unit = Unit("", "ground")
        run.units = {2: unit}
        tower = Tower(2, (0.3, 0.5))
        run.manager.towers = [tower]
        run.reader.line.return_value = "Elyssia (Abyssal)"
        with (
            patch("aa_cli.gameplay.direct.select_panel"),
            patch("aa_cli.gameplay.direct.service_ballot", return_value=False),
            patch("aa_cli.gameplay.direct.upgrade_ready", return_value=False),
            patch("aa_cli.gameplay.direct.maximum", return_value=True),
            patch("aa_cli.gameplay.direct.close_selected"),
            patch("aa_cli.gameplay.direct.ability_on_panel"),
        ):
            upgrade(run, tower)
        self.assertTrue(tower.maxed)
        self.assertEqual(unit.display_name, "Elyssia (Abyssal)")
        self.assertEqual(unit.name, "")
        self.assertIsNone(unit.rotation)
        self.assertEqual(unit.terrain, "ground")

    def test_wrong_support_panel_never_receives_upgrade_clicks(self):
        for title in ("Wind Song", "Windsong", "Commander (Erwin)"):
            run = MagicMock()
            run.units = {6: Unit()}
            run.reader.line.return_value = title
            with (
                patch("aa_cli.gameplay.direct.select_panel"),
                patch("aa_cli.gameplay.direct.close_selected") as close,
            ):
                upgrade(run, Tower(6, (0.4, 0.5)))
                close.assert_called_once()
                run.desktop.confirmed_click.assert_not_called()

    def test_both_buff_units_wait_for_all_other_copies(self):
        from aa_cli.config.plan import Plan
        from aa_cli.gameplay.commander import SupportSchedule

        run = MagicMock()
        run.plan = Plan(upgrades=(1, 5, 4, 3))
        run.units = {
            1: Unit("Wind Song"),
            2: Unit("C.E.O."),
            3: Unit("Carrot"),
            4: Unit("Vego"),
            5: Unit("Commander"),
            6: Unit("Bulby"),
        }
        run.capped = set()
        run.manager.schedule = SupportSchedule()
        run.manager.towers = [Tower(s, (0.3, 0.4)) for s in (5, 1, 2, 3, 4, 6, 5, 1)]
        run.mark_setup.side_effect = [None, AssertionError("repeated an already completed cycle")]
        run.observe.return_value = MagicMock(panel=False, feedback="", placement_hint=False)
        run.clock.return_value = 1
        visits = []

        def visit(session, tower):
            visits.append(tower.slot)
            tower.maxed = tower.slot != 3 or visits.count(3) == 2

        with (
            patch("aa_cli.gameplay.direct.upgrade", side_effect=visit),
            patch("aa_cli.gameplay.direct.close_selected"),
            patch("aa_cli.gameplay.direct.watch_match"),
        ):
            manage(run)
        self.assertEqual(visits, [2, 6, 4, 3, 3, 1, 1, 5, 5])

    def test_farm_waits_hold_team_spending_until_every_copy_is_max(self):
        from aa_cli.config.plan import Plan

        for level in ("Dungeon", "Summer Hunt", "Ant Kingdom Infinite"):
            with self.subTest(level=level):
                run = MagicMock(level=level)
                run.plan = Plan(upgrades=(1, 3, 2), focus=True)
                run.units = {1: Unit("Elyssia"), 2: Unit("Bulby"), 3: Unit("C.E.O.")}
                run.manager.schedule = CommanderChain()
                team, ceo, second_ceo, bulby = [
                    Tower(slot, (0.3 + i * 0.05, 0.4)) for i, slot in enumerate((1, 3, 3, 2))
                ]
                run.manager.towers = [team, ceo, second_ceo, bulby]
                run.observe.return_value = MagicMock(panel=False, feedback="", placement_hint=False)
                elapsed = 0
                visits = []

                def advance(delay):
                    nonlocal elapsed
                    elapsed += delay
                    self.assertLess(elapsed, 45)

                def visit(session, tower):
                    visits.append(tower)
                    if tower is team:
                        self.assertTrue(all(t.maxed for t in (ceo, second_ceo, bulby)))
                    # Wait beyond both the old three-miss Dungeon exception
                    # and the old six-miss exception in the other modes.
                    tower.maxed = tower is not second_ceo or visits.count(tower) == 8

                run.clock.side_effect = lambda: elapsed
                run.wait.side_effect = advance
                with (
                    patch("aa_cli.gameplay.direct.upgrade", side_effect=visit),
                    patch("aa_cli.gameplay.direct.close_selected"),
                    patch("aa_cli.gameplay.direct.watch_match"),
                ):
                    manage(run)
                self.assertEqual(visits[-1], team)
                self.assertEqual(visits.count(second_ceo), 8)
                self.assertGreater(elapsed, 3)

    def test_late_farm_joins_before_the_next_damage_upgrade(self):
        from aa_cli.config.plan import Plan

        run = MagicMock(level="Dungeon")
        run.plan = Plan(upgrades=(1, 2, 3))
        run.units = {1: Unit("Vego"), 2: Unit("Zombie"), 3: Unit()}
        run.manager.schedule = CommanderChain()
        run.manager.towers = [Tower(slot, (0.3, 0.4)) for slot in (1, 2)]
        run.observe.return_value = MagicMock(panel=False, feedback="", placement_hint=False)
        run.clock.return_value = 1
        run.placement_retries = {3: 0}
        visits = []

        def place():
            run.placement_retries.clear()
            run.manager.towers.append(Tower(3, (0.4, 0.5)))
            run.units[3] = Unit("CEO")
            return True

        def visit(session, tower):
            visits.append(tower.slot)
            tower.maxed = True

        run.retry_placement.side_effect = place
        with (
            patch("aa_cli.gameplay.direct.upgrade", side_effect=visit),
            patch("aa_cli.gameplay.direct.close_selected"),
            patch("aa_cli.gameplay.direct.watch_match"),
        ):
            manage(run)
        self.assertEqual(visits, [1, 3, 2])

    def test_economy_switch_takes_precedence_over_custom_order_only_when_enabled(self):
        from aa_cli.config.plan import Plan

        run = MagicMock()
        run.units = {1: Unit("Zombie"), 2: Unit("Vego"), 4: Unit("Bulby")}
        run.capped = set()
        run.manager.schedule = CommanderChain()
        run.observe.return_value = MagicMock(panel=False, feedback="", placement_hint=False)
        run.clock.return_value = 1
        visits = []

        def visit(session, tower):
            visits.append(tower.slot)
            tower.maxed = True

        with (
            patch("aa_cli.gameplay.direct.upgrade", side_effect=visit),
            patch("aa_cli.gameplay.direct.close_selected"),
            patch("aa_cli.gameplay.direct.watch_match"),
        ):
            for active, expected in ((True, [4, 2, 1]), (False, [2, 1, 4])):
                run.plan = Plan(upgrades=(2, 1), economy_first=active)
                run.manager.towers = [Tower(s, (0.3, 0.4)) for s in (1, 2, 4)]
                visits.clear()
                manage(run)
                self.assertEqual(visits, expected)

    def test_idle_jump_waits_for_clear_field_and_rearms(self):
        run = Run(None, "Snowy Town Infinite", threading.Event())
        run.desktop = MagicMock()
        run.observe = MagicMock()
        run.wait = MagicMock()
        run.phase = "abilities"
        run.control.stall_limit = 720
        run.deployed = MagicMock(return_value=True)
        run.manager.towers = [Tower(1, (0.43, 0.51), maxed=True)]
        clear = MagicMock(panel=False, placement_hint=False, feedback="")
        times = iter([0, 599, 600, 601, 1200, 1201, 1202, 1801])

        def observe():
            now = next(times, None)
            if now is None:
                raise InterruptedError
            run.clock = lambda: now
            return MagicMock(panel=True) if now == 600 else clear

        run.observe.side_effect = observe
        run.manager.tick = MagicMock()
        with self.assertRaises(InterruptedError):
            watch_match(run, False, verified=True)
        self.assertEqual(run.desktop.jump.call_count, 2)
        self.assertEqual([c.args[0] for c in run.wait.call_args_list], [0.4] * 5 + [1.5, 0.4, 1.5])
        run.manager.tick.assert_not_called()

    @patch.dict("os.environ", {"AA_POST_MAX_ABILITIES": "0"})
    def test_same_slot_copies_retire_individually_then_leave_panel_closed(self):
        run = MagicMock()
        run.manager.schedule = CommanderChain()
        run.clock.return_value = 0
        run.units = {2: Unit("Zombie")}
        a, b, c = [Tower(2, (0.3 + i * 0.1, 0.4)) for i in range(3)]
        a.maxed = True
        run.manager.towers = [a, b, c]
        run.desktop.capture.return_value = Image.new("RGB", (800, 600))
        run.observe.return_value.panel = False
        run.observe.return_value.feedback = ""
        run.observe.return_value.placement_hint = False
        visits = []

        def visit(session, tower):
            visits.append(tower)
            tower.maxed = tower is b or visits.count(tower) == 2

        def wait(seconds):
            if seconds == 0.4:
                raise InterruptedError

        run.wait.side_effect = wait
        with patch("aa_cli.gameplay.direct.upgrade", side_effect=visit):
            with self.assertRaises(InterruptedError):
                manage(run)
        self.assertEqual(visits, [b, c, c])
        self.assertTrue(all(t.maxed for t in run.manager.towers))
        run.manager.tick.assert_called_once_with(False)  # Only between unfinished passes.
        run.desktop.confirmed_click.assert_not_called()
        run.desktop.click.assert_not_called()

    def test_already_max_and_change_to_max(self):
        for levels in (0, 3):
            with self.subTest(levels=levels):
                run = MagicMock()
                run.manager.schedule = CommanderChain()
                run.units = {4: Unit("Bulby")}
                run.recording = None
                run.reader.line.side_effect = lambda f, box, threshold: "Bulby" if box[0] == 10 else "Max"
                tower = Tower(4, (0.5, 0.5))
                clicks = []
                empty = Image.new("RGB", (800, 600))

                def screen():
                    if CLOSE in clicks:
                        return empty
                    f = empty.copy()
                    draw = ImageDraw.Draw(f)
                    draw.rectangle((264, 214, 293, 240), fill="red")
                    draw.rectangle((80, 379, 135, 400), fill="red")
                    draw.rectangle((16, 379, 75, 400), fill="cyan")
                    if len(clicks) < levels:
                        draw.rectangle((160, 371, 258, 391), fill="yellow" if len(clicks) == 1 else "lime")
                    return f

                def press(point, verify, **kwargs):
                    if not verify(screen()):
                        return False
                    clicks.append(point)
                    return True

                run.desktop.capture.side_effect = screen
                run.desktop.confirmed_click.side_effect = press
                upgrade(run, tower)
                upgrade(run, tower)  # Re-dispatching a retired copy must be a no-op.
                run.desktop.click.assert_called_once_with(tower.point)
                self.assertEqual(clicks, [UPGRADE] * levels + [CLOSE])
                self.assertTrue(tower.maxed)
                run.overview.drawer.assert_not_called()


class UnitRecovery(unittest.TestCase):
    def test_foreign_max_then_shadow_at_another_point(self):
        run = MagicMock()
        run.units = {4: Unit("Shadow Sorcerer (Ritual)")}
        tower = Tower(4, (0.24, 0.56))
        run.manager.towers = [tower]
        run.manager.schedule = CommanderChain()
        run.ritual_sent = False
        with (
            patch("aa_cli.gameplay.direct.panel", return_value=True),
            patch("aa_cli.gameplay.direct.close_selected"),
            patch("aa_cli.gameplay.direct.ability_on_panel"),
            patch("aa_cli.gameplay.direct.upgrade_ready", return_value=False),
            patch("aa_cli.gameplay.direct.maximum", return_value=True) as maximum,
        ):
            run.reader.line.return_value = "Unknown neighbor"
            upgrade(run, tower)
            maximum.assert_not_called()
            self.assertFalse(tower.maxed)
            run.reader.line.return_value = "Shadow Sorcerer (Ritual)"
            upgrade(run, tower)
            self.assertIsNotNone(tower.max_probe)
            self.assertFalse(tower.maxed)
            self.assertNotEqual(*run.desktop.click.call_args_list)

    def test_existing_slots_get_checked_before_an_unfinished_support_can_block_them(self):
        from collections import Counter

        from aa_cli.gameplay.squad import confirmed_copies

        # Match resumed on Magic Town with three already deployed damage
        # units. The last Windsong is still missing, so the target is 14.
        run = MagicMock(visual_mode=True)
        run.units = {s: Unit() for s in range(1, 7)}
        run.manager.schedule = CommanderChain()
        run.manager.towers = [
            Tower(slot, (0.3 + n / 100, 0.5), maxed=True)
            for slot, copies in [(3, 4), (4, 3), (5, 3), (6, 1)]
            for n in range(copies)
        ]
        run.placed = Counter(t.slot for t in run.manager.towers)
        run.reported_limits = {1: 1, 2: 2, 3: 4, 5: 3, 6: 1}
        run.capped = set(run.reported_limits)
        run.card_counts = {1: (1, 1), 2: (2, 2), 4: (3, 6)}
        run.placement_retries = {4: 80}
        self.assertEqual(confirmed_copies(run), {1: 1, 2: 2, 3: 4, 4: 3, 5: 3, 6: 1})
        with (
            patch("aa_cli.gameplay.direct.close_selected"),
            patch("aa_cli.gameplay.audit.verify", return_value=True) as audit,
            patch("aa_cli.gameplay.direct.watch_match") as watch,
        ):
            manage(run)
        audit.assert_called_once_with(run)
        watch.assert_called_once()
        run.mark_setup.assert_not_called()
        self.assertEqual(len(run.manager.towers), 11)

    def test_active_upgrade_recovers_focus_without_forgetting_a_copy(self):
        from aa_cli.desktop.driver import WindowChanged

        run = MagicMock(visual_mode=True)
        run.clock.return_value = 5
        run.units = {1: Unit("Shadow Sorcerer (Ritual)"), 2: Unit("Elyssia")}
        run.manager.schedule = CommanderChain()
        run.manager.towers = [Tower(1, (0.64, 0.33)), Tower(2, (0.60, 0.33))]
        run.observe.return_value = MagicMock(panel=False, feedback="", placement_hint=False)
        visits = []

        def visit(session, tower):
            visits.append(tower.slot)
            if len(visits) == 2:
                raise WindowChanged("focus", "another app is active")
            tower.maxed = True

        with (
            patch("aa_cli.gameplay.direct.upgrade", side_effect=visit),
            patch("aa_cli.gameplay.direct.close_selected"),
            patch("aa_cli.gameplay.audit.verify", return_value=True),
            patch("aa_cli.gameplay.direct.watch_match"),
        ):
            manage(run)
        self.assertEqual(visits, [1, 2, 2])
        self.assertEqual(run.desktop.guard.call_count, 2)
        run.desktop.click.assert_not_called()

    def test_post_max_focus_rescans_without_clicking(self):
        from aa_cli.desktop.driver import WindowChanged

        run = MagicMock()
        run.visual_mode = True
        run.clock.return_value = 5
        run.observe.side_effect = [WindowChanged("focus", "test"), InterruptedError]
        run.desktop.guard.side_effect = [WindowChanged("focus", "test"), None, None]
        with self.assertRaises(InterruptedError):
            watch_match(run, False)
        self.assertEqual(run.desktop.guard.call_count, 3)
        run.desktop.click.assert_not_called()

    def test_wave30_shadow_panel(self):
        from aa_cli.gameplay.direct import maximum, panel, read_identity, upgrade_ready
        from aa_cli.vision.reading import Reader
        from aa_cli.vision.text import key

        path = REPORTS / "daily-shadow-wave30.jpg"
        if not path.exists():
            self.skipTest("Local Daily capture unavailable")
        with gameplay_image(path) as image:
            frame = image.crop((1, 31, 801, 631))
        reader = Reader()
        expected = "shadowsorcererritual"
        self.assertTrue(panel(frame))
        self.assertEqual(key(read_identity(reader, frame, expected)), expected)
        self.assertTrue(upgrade_ready(frame))
        self.assertFalse(maximum(frame, reader))

    def test_summer_unsettled_overview_keeps_all_max_confirmations_past_retry_timer(self):
        from collections import Counter

        # The Summer log cycled back to all 12 saved points every time the
        # list had unexpected row spacing. Wait beyond the old retry timer.
        slots = [1, 2, 2, 3, 4, 4, 4, 4, 5, 5, 5, 6]
        run = MagicMock(level="Summer Hunt", visual_mode=True, recording=None, standard_play=False)
        run.units = {slot: Unit() for slot in slots}
        run.manager.schedule = CommanderChain()
        towers = run.manager.towers = [
            Tower(slot, (0.3 + n / 100, 0.5), maxed=True, max_probe=(0, 5), automatic=True)
            for n, slot in enumerate(slots)
        ]
        run.placed = Counter(slots)
        run.card_counts = {slot: (n, n) for slot, n in run.placed.items()}
        run.placement_retries = {}
        run.overview.drawer.return_value = 0
        run.frame = Image.new("RGB", (800, 600))
        seconds = 0

        def observe():
            nonlocal seconds
            seconds += 25
            if seconds > 100:
                raise InterruptedError
            return MagicMock(panel=False, feedback="", placement_hint=False)

        run.observe.side_effect = observe
        run.clock.side_effect = lambda: seconds
        with (
            patch("aa_cli.gameplay.direct.close_selected"),
            patch("aa_cli.gameplay.direct.upgrade", side_effect=AssertionError("reopened a Max unit")),
            patch("aa_cli.gameplay.audit.scroll", return_value=0),
            patch("aa_cli.gameplay.audit.same_page", return_value=True),
            patch("aa_cli.gameplay.audit.rows", return_value=[(624, 155)]),
            self.assertRaises(InterruptedError),
        ):
            manage(run)
        self.assertEqual([c.args for c in run.overview.drawer.call_args_list], [(True,), (False,)])
        self.assertTrue(all(t.maxed and t.max_probe == (0, 5) and t.automatic for t in towers))
        run.mark_setup.assert_called_once_with("All recorded towers maxed")

    def test_inconclusive_overview_still_retries_untracked_copies(self):
        run = MagicMock(visual_mode=True)
        run.units = {1: Unit("Zombie")}
        run.manager.schedule = CommanderChain()
        run.manager.towers = [Tower(1, (0.4, 0.5), maxed=True)]
        run.placed = {1: 1}
        run.card_counts = {1: (2, 3)}
        with (
            patch("aa_cli.gameplay.direct.close_selected"),
            patch("aa_cli.gameplay.audit.verify", return_value=None),
            patch("aa_cli.gameplay.direct.watch_match") as watch,
        ):
            manage(run)
        self.assertTrue(watch.call_args.kwargs["recheck"])
        self.assertTrue(run.manager.towers[0].maxed)
        run.mark_setup.assert_not_called()

    def test_one_overview_only_after_direct_completion(self):
        run = MagicMock()
        run.visual_mode = True
        run.units = {2: Unit("Zombie")}
        run.capped = set()
        run.manager.schedule = CommanderChain()
        run.manager.towers = [Tower(2, (0.4, 0.4))]
        run.observe.return_value = MagicMock(panel=False, feedback="", placement_hint=False)
        run.clock.return_value = 1
        visits = []

        def visit(session, tower):
            visits.append("direct")
            tower.maxed = True

        def check(session):
            self.assertTrue(all(t.maxed for t in session.manager.towers))
            visits.append("overview")
            return False

        with (
            patch("aa_cli.gameplay.direct.upgrade", side_effect=visit),
            patch("aa_cli.gameplay.direct.close_selected"),
            patch("aa_cli.gameplay.audit.verify", side_effect=check),
            patch("aa_cli.gameplay.direct.watch_match") as watch,
        ):
            manage(run)
        self.assertEqual(visits, ["direct", "overview", "direct"])
        self.assertFalse(watch.call_args.kwargs["recheck"])
        run.mark_setup.assert_not_called()
