"""Exercise per-copy upgrade retries when animations or nearby units hide the selected panel."""

import unittest
from unittest.mock import MagicMock, patch

from PIL import Image, ImageDraw

from aa_cli.gameplay.commander import CommanderChain
from aa_cli.gameplay.direct import CLOSE, UPGRADE, manage, upgrade, watch_match
from aa_cli.gameplay.squad import Tower, Unit
from tests.support.files import REPORTS, gameplay_image


class Direct(unittest.TestCase):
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
        run = MagicMock()
        run.manager.schedule = CommanderChain()
        clear = MagicMock(panel=False, placement_hint=False, feedback="")
        run.observe.side_effect = [clear, MagicMock(panel=True), clear, clear, clear, InterruptedError]
        run.clock.side_effect = [0, 599, 601, 601, 1200, 1201, 1201]
        with self.assertRaises(InterruptedError):
            watch_match(run, False)
        self.assertEqual(run.desktop.jump.call_count, 2)
        self.assertEqual([c.args[0] for c in run.wait.call_args_list], [0.4, 0.4, 1.5, 0.4, 1.5])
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
            patch("aa_cli.gameplay.direct.watch_match"),
            patch("aa_cli.gameplay.audit.verify", side_effect=check),
        ):
            manage(run)
        self.assertEqual(visits, ["direct", "overview", "direct"])
        run.mark_setup.assert_not_called()
