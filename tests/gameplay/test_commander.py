"""Fixed, one-shot Auto scheduling on confirmed live positions."""

import threading
import unittest
from unittest.mock import MagicMock, patch

from PIL import Image

from aa_cli.config.fixed import reference_distance as distance
from aa_cli.config.plan import Plan
from aa_cli.gameplay.commander import ACTIVATION_OFFSETS, AUTO, MAX_SPAN, auto_state, support_matches
from aa_cli.gameplay.direct import ability_on_panel, panel_rotation, same_unit, upgrade_groups
from aa_cli.gameplay.live import Run
from aa_cli.gameplay.roster import printed_unit
from aa_cli.gameplay.squad import Tower, Unit
from aa_cli.vision.board import LaneCoverage
from aa_cli.vision.field import Card
from tests.support.files import REPORTS, gameplay_image
from tests.support.screens import ability_panel as panel


class Commander(unittest.TestCase):
    @patch("aa_cli.gameplay.direct.close_selected")
    @patch("aa_cli.gameplay.direct.select_panel")
    def test_same_windsong_title_over_the_wrong_copy_does_not_toggle_or_reset(self, select, close):
        from aa_cli.config.fixed import normalized

        r = self.run_game
        r.units[6] = printed_unit("Windsong")
        self.chain = r.manager.windsong
        r.reader.line.return_value = "Windsong"
        self.place_four()
        with gameplay_image(REPORTS / "temple51-max-4.png") as frame:
            # The marker is above the fourth copy even though the name
            # matches every member of the chain.
            for tower, p in zip(self.chain.group, ((342, 365), (324, 380), (342, 397), (372, 380))):
                tower.point = normalized(p)
            select.return_value = frame
            self.assertTrue(self.chain.service(r))
            self.assertIsNone(self.chain.started)
            self.assertEqual(self.chain.index, 0)
            self.assertEqual(self.chain.group[0].ability_probe, 1)
            self.chain.begin_reset("partial")
            self.assertTrue(self.chain.service(r))
            self.assertEqual(self.chain.reset_index, 0)
            self.assertEqual(self.chain.group[0].ability_probe, 2)
            r.desktop.confirmed_click.assert_not_called()
            self.assertEqual(close.call_count, 2)

    @patch("aa_cli.gameplay.direct.close_selected")
    @patch("aa_cli.gameplay.direct.select_panel", return_value=panel("off"))
    def test_windsong_late_and_unconfirmed_dungeon(self, select, close):
        r = self.run_game
        r.level = "Dungeon"
        r.units[6] = printed_unit("Wind Song")
        r.reader.line.return_value = "Windsong"
        self.chain = r.manager.windsong
        self.place_four()
        self.chain.service(r)
        self.now = 108
        self.chain.service(r)
        self.assertEqual(self.chain.reset_index, 0)
        self.assertEqual(len(self.clicks), 1)
        self.assertIsNone(self.chain.started)

    def test_shibuya_hotbar_misreads_still_use_windsong_chain(self):
        for text in ("Windrong", "Windieng", "Windiong", "Windseng.", "Windreng"):
            self.assertEqual(printed_unit(text).rotation, "magic")

    def test_windsong_prefers_damage_over_distant_highlights(self):
        r = self.run_game
        r.units = {1: printed_unit("Dark Mage"), 5: printed_unit("Bulby"), 6: printed_unit("Windsong")}
        r.record_tower(1, (0.4, 0.55))
        r.record_tower(5, (0.8, 0.6))
        r.sites = [(0.45, 0.55), (0.75, 0.6)]
        r.platforms[6] = [(0.75, 0.6)]
        self.assertEqual(r.next_site(6), (0.45, 0.55))

    def setUp(self):
        r = self.run_game = Run(None, "Walled City Infinite", threading.Event())
        r.visual_mode = True
        r.units = {6: printed_unit("Commander")}
        r.initial = [Card(0.7, 0.9, None, 6)]
        r.sites = [(0.5, 0.4), (0.8, 0.6)]
        self.now = 100
        r.clock = lambda: self.now
        r.wait = self.wait
        r.reader = MagicMock(return_value=[])
        r.reader.line.return_value = "Commander"
        r.desktop = MagicMock()
        self.chain = r.manager.commander
        self.clicks = []
        self.state = "off"
        r.desktop.capture.side_effect = lambda: panel(self.state)
        r.desktop.confirmed_click.side_effect = self.press

    def wait(self, delay):
        self.now += delay

    def press(self, point, verify, **kwargs):
        self.assertEqual(point, AUTO)
        kwargs["before_capture"]()
        if not verify(panel(self.state)):
            return False
        self.clicks.append(self.now)
        self.state = "on"
        return True

    def place_four(self):
        r = self.run_game
        for i in range(4):
            self.assertFalse(self.chain.upcoming(r))
            site = r.next_site(6)
            r.unresolved_click = (6, site, (i, 6))
            r.reconcile_click(6, (i + 1, 6))

    def test_placement_quota_separate_from_game_cap(self):
        self.place_four()
        r = self.run_game
        self.assertTrue(r.deployed())
        self.assertFalse(r.capped)
        self.assertTrue(self.chain.upcoming(r))
        points = {t.point for t in self.chain.group}
        self.assertEqual(len(points), 4)
        self.assertTrue(all(distance(a, b) <= MAX_SPAN for a in points for b in points))
        r.reset_match()
        self.assertFalse(r.manager.commander.group)
        self.assertFalse(r.commander_targets)

    @patch("aa_cli.gameplay.direct.close_selected")
    @patch("aa_cli.gameplay.direct.select_panel", return_value=panel("off"))
    def test_sylph_uses_four_of_six_and_only_switches_each_copy_once(self, select, close):
        r = self.run_game
        r.units[6] = printed_unit("Elfy (Sylph)")
        self.chain = r.manager.elfy
        r.reader.line.return_value = "Elfy (Sylph)"
        self.place_four()
        self.assertTrue(r.deployed())
        self.assertFalse(r.capped)
        self.assertEqual(upgrade_groups(r.units, Plan()), (set(), {6}))
        self.assertFalse(r.manager.due(self.chain.group[0], 100))
        for now in (100, 105.2, 129, 134):
            self.state = "off"
            self.now = now
            self.assertTrue(r.manager.schedule.service(r))
        self.assertEqual([a["target"] for a in self.chain.activations], [0, 5, 30, 35])
        self.assertEqual(self.clicks, [100, 105.2, 130, 135])
        self.assertTrue(all(t.automatic for t in self.chain.group))
        self.now += 600
        self.assertFalse(r.manager.schedule.service(r))
        r.reset_match()
        self.assertFalse(r.manager.elfy.group)

    def test_sylph_cannot_borrow_a_windsong_or_base_elfy(self):
        r = self.run_game
        r.units = {1: printed_unit("Elfy"), 2: printed_unit("Windsong"), 6: printed_unit("Elfy (Sylph)")}
        for slot, x in ((6, 0.5), (6, 0.53), (6, 0.56), (2, 0.59), (1, 0.62)):
            r.record_tower(slot, (x, 0.53))
        self.assertFalse(r.manager.schedule.upcoming(r))
        self.assertEqual(upgrade_groups(r.units, Plan()), (set(), {2, 6}))
        self.assertIsNone(panel_rotation("Elfy"))
        self.assertEqual(panel_rotation("Elfy (Sylph) (Shiny)"), "elfy")
        self.assertFalse(same_unit("elfysylph", "elfy"))
        self.assertTrue(same_unit("elfysylph", "elfysylphshiny"))
        for title in ("Elfy", "Windsong", "Commander"):
            r.reader.line.return_value = title
            self.assertFalse(support_matches(r, panel("off"), "elfy"))
        r.reader.line.return_value = "Elfy (Sylph)"
        with patch("aa_cli.gameplay.commander.windsong_portrait", return_value=True):
            self.assertFalse(support_matches(r, panel("off"), "magic"))

    def test_first_field_and_repeat_keep_the_snapshot_but_clear_activations(self):
        from aa_cli.gameplay.session import Live

        live = Live(None)
        live.plan = Plan().edit(["commander-spa", "-5"]).edit(["windsong-spa", "+8"])
        with patch.object(threading.Thread, "start"):
            live.start("Summer Hunt", "repeat")
        run = live.session
        live.plan = Plan()
        for _ in range(2):
            self.assertEqual(run.manager.commander.offsets, (0, 5, 28.5, 33.5))
            self.assertEqual(run.manager.windsong.offsets, (0, 6.8, 32.4, 39.2))
            self.assertIsNone(run.manager.commander.started)
            self.assertFalse(run.manager.windsong.reset_used)
            run.manager.commander.started = 123.0
            run.manager.windsong.begin_reset("Interrupted")
            run.reset_match()

    @patch("aa_cli.gameplay.direct.close_selected")
    @patch("aa_cli.gameplay.direct.select_panel", return_value=panel("off"))
    def test_signed_spa_drives_real_switch_deadlines_and_the_other_groups_reset(self, select, close):
        r = self.run_game
        r.plan = Plan().edit(["commander-spa", "-4.25"]).edit(["windsong-spa", "+8.2"])
        r.reset_match()
        r.visual_mode = True
        self.chain = r.manager.commander
        r.units = {6: printed_unit("Commander"), 2: printed_unit("Windsong")}
        for slot, x in ((6, 0.5), (2, 0.65)):
            for i in range(4):
                r.record_tower(slot, (x + i * 0.035, 0.53))
        magic = r.manager.windsong
        self.assertEqual(len(magic.group), 4)
        magic.begin_reset("Partial rotation")
        r.reader.line.return_value = "Windsong"
        for _ in range(4):
            self.assertTrue(magic.service(r))
        self.assertAlmostEqual(magic.ready_at, self.now + 64.92)
        r.reader.line.return_value = "Commander"
        # Copy two was late. The third and fourth must still use the first press.
        for now in (100, 105.2, 128, 133):
            self.state = "off"
            self.now = now
            self.assertTrue(r.manager.schedule.service(r))
        self.assertEqual([a["target"] for a in self.chain.activations], [0, 5, 28.725, 33.725])
        self.assertEqual([a["elapsed"] for a in self.chain.activations], [0, 5.2, 28.725, 33.725])
        self.assertEqual(len(self.clicks), 4)
        self.assertIn("target=33.725s", self.chain.status)
        self.now = magic.ready_at - 0.01
        self.assertFalse(r.manager.schedule.upcoming(r))
        self.now = magic.ready_at
        self.assertTrue(r.manager.schedule.upcoming(r))
        self.assertFalse(self.chain.upcoming(r))
        r.reader.line.return_value = "Windsong"
        for offset in (0, 6, 32, 39):
            self.now = magic.ready_at + offset
            self.state = "off"
            self.assertTrue(r.manager.schedule.service(r))
        self.assertEqual([a["elapsed"] for a in magic.activations], [0, 6.92, 32.46, 39.38])
        self.assertTrue(all(a["restart"] for a in magic.activations))
        self.now += 600
        self.assertFalse(r.manager.schedule.service(r))
        self.assertEqual(len(self.clicks), 8)

    @patch("aa_cli.gameplay.direct.close_selected")
    @patch("aa_cli.gameplay.direct.select_panel", return_value=panel("off"))
    def test_windsong_absolute_times_and_no_extra_casts(self, select, close):
        r = self.run_game
        r.units[6] = printed_unit("Wind Song")
        self.chain = r.manager.windsong
        r.reader.line.return_value = "Windsong"
        self.place_four()
        self.assertTrue(r.deployed())
        self.assertFalse(r.manager.commander.group)
        self.assertEqual(self.chain.cooldown, 64.02)
        self.assertFalse(r.manager.due(self.chain.group[0], 100))
        for now in (100, 106.25, 131, 137):
            self.state = "off"
            self.now = now
            self.assertTrue(r.manager.schedule.service(r))
        self.assertEqual(len(self.clicks), 4)
        self.assertEqual([a["elapsed"] for a in self.chain.activations], [0, 6.25, 32.01, 38.03])
        self.assertTrue(all(a["confirmed"] for a in self.chain.activations))
        for actual, target in zip(self.clicks, (100, 106.25, 132.01, 138.03)):
            self.assertAlmostEqual(actual, target)
        self.now += 600
        self.assertFalse(r.manager.schedule.service(r))
        self.assertTrue(all(t.automatic for t in self.chain.group))
        r.reset_match()
        self.assertFalse(r.manager.windsong.group)

    @patch("aa_cli.gameplay.direct.close_selected")
    @patch("aa_cli.gameplay.direct.select_panel", return_value=panel("off"))
    def test_mixed_team_reserves_each_group_and_checks_title(self, select, close):
        r = self.run_game
        self.place_four()
        r.units[2] = printed_unit("Windsong")
        for i in range(3):
            r.record_tower(2, (0.65 + i * 0.03, 0.55))
        self.assertFalse(r.manager.windsong.group)
        ability_on_panel(r, r.manager.towers[-1], panel("off"), "windsong")
        self.assertFalse(self.clicks)
        r.record_tower(2, (0.74, 0.55))
        self.assertEqual([t.slot for t in r.manager.windsong.group], [2] * 4)
        self.assertTrue(r.manager.schedule.service(r))
        self.assertEqual(self.clicks, [100])
        self.state = "off"
        r.manager.schedule.service(r)  # Commander title over a Windsong location.
        self.assertEqual(self.clicks, [100])
        r.reader.line.return_value = "Wind Song"
        self.now = 102
        r.manager.schedule.service(r)
        self.assertEqual(r.manager.windsong.started, 102)
        self.assertEqual(r.manager.commander.started, 100)
        self.now = 106
        self.state = "off"
        r.reader.line.return_value = "Commander"
        r.manager.schedule.service(r)
        self.assertEqual(r.manager.commander.index, 2)
        self.assertEqual(r.manager.windsong.index, 1)

    @patch("aa_cli.gameplay.direct.close_selected")
    @patch("aa_cli.gameplay.direct.select_panel", return_value=panel("off"))
    def test_windsong_reset_waits_own_cooldown(self, select, close):
        r = self.run_game
        self.chain = r.manager.windsong
        r.units[6] = printed_unit("Windsong")
        r.reader.line.return_value = "Windsong"
        self.place_four()
        self.chain.begin_reset("partial")
        for _ in range(4):
            r.manager.schedule.service(r)
        self.assertAlmostEqual(self.chain.ready_at, 164.02)
        self.now = 164
        self.assertFalse(r.manager.schedule.upcoming(r))

    def test_counter_without_positions_does_not_start(self):
        r = self.run_game
        f = Image.new("RGB", (800, 600), "gray")
        r.desktop.capture.side_effect = None
        r.desktop.capture.return_value = f
        with patch("aa_cli.gameplay.placement.selection_count", return_value=(4, 6)):
            self.assertTrue(r.check_counter(6, (0.5, 0.4), f, f))
        self.assertTrue(r.deployed())
        self.assertFalse(self.chain.service(r))
        self.assertFalse(self.clicks)

    def test_income_after_commander_cluster_on_mapped_lane(self):
        r = self.run_game
        r.coverage = LaneCoverage([(24, 15)], (48, 36), r.sites)
        r.units[5] = Unit("Bulby", "ground")
        self.place_four()
        # Exercise a point introduced by the first Commander after mapping.
        site = r.next_site(5, {(0.8, 0.6)})
        self.assertIn(site, r.coverage.reach)
        self.assertNotIn(site, r.used)
        r.record_tower(5, site)
        self.assertTrue(self.chain.upcoming(r))

    @patch("aa_cli.gameplay.direct.close_selected")
    @patch("aa_cli.gameplay.direct.select_panel", return_value=panel("off"))
    def test_dungeon_missed_deadline(self, select, close):
        self.place_four()
        r = self.run_game
        r.level = "Dungeon"
        self.chain.service(r)
        self.now = 106.938
        self.chain.service(r)
        self.assertEqual(self.clicks, [100])
        self.assertEqual(self.chain.reset_index, 0)
        self.assertIsNone(self.chain.started)

    @patch("aa_cli.gameplay.direct.close_selected")
    @patch("aa_cli.gameplay.direct.select_panel", return_value=panel("off"))
    def test_late_second_press_does_not_move_later_deadlines(self, select, close):
        self.place_four()
        r = self.run_game
        self.assertEqual(ACTIVATION_OFFSETS, (0, 5.84, 31.92, 37.76))
        for t in (100, 106.09, 131, 137):
            self.state = "off"
            self.now = t
            self.assertTrue(self.chain.service(r))
            self.assertFalse(self.chain.service(r))
        for actual, expected in zip(self.clicks, [100, 106.09, 131.92, 137.76], strict=True):
            self.assertAlmostEqual(actual, expected)
        self.assertEqual([c.args[1] for c in select.call_args_list], list(self.chain.group))
        self.assertEqual(close.call_count, 4)
        self.assertTrue(all(t.automatic and not t.maxed for t in self.chain.group))
        self.now += 600
        self.assertFalse(self.chain.service(r))

    @patch("aa_cli.gameplay.direct.close_selected")
    @patch("aa_cli.gameplay.direct.select_panel", return_value=panel(None))
    def test_commander_no_off_label_or_confirmation(self, select, close):
        self.place_four()
        r = self.run_game
        r.desktop.capture.side_effect = lambda: panel(None)
        for i, offset in enumerate(ACTIVATION_OFFSETS):
            self.now = 100 + offset
            self.state = None
            self.assertTrue(self.chain.service(r))
            self.assertEqual(self.chain.index, i + 1)
            self.assertIn("press unconfirmed", self.chain.status)
        self.assertFalse(self.chain.service(r))
        self.assertEqual(len(self.clicks), 4)

    @patch("aa_cli.gameplay.direct.close_selected")
    @patch("aa_cli.gameplay.direct.select_panel", return_value=panel(None))
    def test_wrong_support_at_press(self, select, close):
        self.place_four()
        r = self.run_game
        r.reader.line.side_effect = ["Commander", "Zombie", "Zombie", "Zombie"]
        self.chain.service(r)
        self.assertFalse(self.clicks)
        self.assertEqual(self.chain.index, 0)

    def test_live_challenge_windsong_dim_switch(self):
        from aa_cli.gameplay.commander import enable, support_matches
        from aa_cli.vision.reading import Reader

        r = self.run_game
        r.level = "Challenge"
        r.reader = Reader()
        root = REPORTS
        with (
            gameplay_image(root / "challenge-wind-idle.png") as before,
            gameplay_image(root / "challenge-wind-after.png") as after,
        ):
            self.assertTrue(support_matches(r, before, "magic"))
            r.desktop.capture.side_effect = lambda: after

            def press(point, verify, **kwargs):
                self.assertEqual(point, AUTO)
                return verify(before)

            r.desktop.confirmed_click.side_effect = press
            self.assertEqual(enable(r, MagicMock(), before, family="magic"), (100, True))
            r.desktop.confirmed_click.assert_called_once()

    @patch("aa_cli.gameplay.direct.close_selected")
    @patch("aa_cli.gameplay.direct.select_panel")
    def test_partial_reset_disables_only_on_and_waits(self, select, close):
        self.place_four()
        r = self.run_game
        self.chain.begin_reset("missed activation")
        select.side_effect = [panel(s) for s in ("on", "off", "on", "off")]
        r.desktop.confirmed_click.side_effect = lambda p, verify: verify(panel("on"))
        for _ in range(4):
            self.chain.service(r)
        self.assertEqual(r.desktop.confirmed_click.call_count, 2)
        self.assertIsNone(self.chain.reset_index)
        self.now += 63
        self.assertFalse(self.chain.upcoming(r))
        self.now += 1
        self.assertTrue(self.chain.upcoming(r))

    def test_reset_rechecks_delayed_off_without_second_click(self):
        self.place_four()
        r = self.run_game
        self.chain.begin_reset("late")
        r.desktop.confirmed_click.side_effect = lambda point, check: check(panel("on"))
        r.desktop.capture.side_effect = [panel("on"), panel("off")]
        self.chain.reset_switch(r, panel("on"), self.chain.group[0])
        self.assertEqual(self.chain.reset_index, 1)
        self.assertEqual(r.desktop.confirmed_click.call_count, 1)

    def test_reset_changes_probe_on_unreadable_toggle(self):
        self.place_four()
        r = self.run_game
        self.chain.begin_reset("late")
        tower = self.chain.group[1]
        self.chain.reset_index = 1
        r.desktop.capture.side_effect = lambda: panel(None)
        self.chain.reset_switch(r, panel(None), tower)
        self.assertEqual(self.chain.reset_index, 1)
        self.assertEqual(tower.ability_probe, 1)
        r.desktop.confirmed_click.assert_not_called()

    def test_regular_auto_only_once_and_never_for_commander(self):
        r = self.run_game
        r.units[2] = Unit("Regular")
        tower = Tower(2, (0.6, 0.3))
        self.assertIsNone(auto_state(panel(None)))
        ability_on_panel(r, tower, panel("off"), "commander")
        self.assertFalse(self.clicks)
        # A different title appearing between selection and press must cancel it.
        ability_on_panel(r, tower, panel("off"), "regular")
        self.assertFalse(self.clicks)
        r.reader.line.return_value = "Regular"
        for _ in range(2):
            ability_on_panel(r, tower, panel("off"), "regular")
        self.assertEqual(self.clicks, [100])
        self.assertTrue(tower.automatic)

    def test_placements_only_and_aliases(self):
        r = self.run_game
        for name in ("Commander", "Commander (Erwin)", "Erwin", "Commander (Shiny)"):
            self.assertEqual(printed_unit(name).support, "physical")
        r.placements_only = True
        self.place_four()
        self.assertFalse(self.chain.service(r))
        self.assertFalse(self.clicks)
