"""Regression checks for the camera, low limit message and hotbar placement checks."""

import threading
import unittest
from unittest.mock import MagicMock, patch

from PIL import ImageDraw

from aa_cli.gameplay.live import Run
from aa_cli.gameplay.overview import Row
from aa_cli.gameplay.roster import printed_unit
from aa_cli.gameplay.squad import Unit, currency_slots
from aa_cli.vision.board import LaneCoverage
from aa_cli.vision.field import Card, Hud, hud, placement_feedback, reported_limit
from aa_cli.vision.reading import Word
from aa_cli.vision.scene import scene
from aa_cli.vision.signals import feedback_lines, horizon_visible, selection_count
from tests.support.events import EventDesktop, summer_ballot
from tests.support.files import FIXTURES, gameplay_image
from tests.support.overview import Drawer
from tests.support.screens import Lines, game, prompt

LIMIT = "Cannot place more than 2 of this unit!"
SITE = (0.42, 0.47)
NEAR = (0.47, 0.47)
FAR = (0.72, 0.45)


def run():
    r = Run(None, "Planet Greenie Infinite", threading.Event())
    r.desktop = MagicMock()
    r.wait = MagicMock()
    r.reader = Lines()
    r.visual_mode = True
    r.entering = False
    r.phase = "placing"
    r.units = {
        1: Unit("Elyssia", "ground"),
        2: Unit("Zombie", "ground"),
        4: Unit("Bulby", "ground"),
        5: Unit("C.E.O.", "ground"),
        6: Unit("Commander"),
    }
    r.initial = [Card((239 + 64 * (i - 1)) / 800, 0.905, None, i) for i in r.units]
    r.frame = game()
    r.neutral = (0.52, 0.35)
    r.sites = [FAR, SITE, NEAR]
    return r


class SupportReceipts(unittest.TestCase):
    """Replay the two places a delayed count can arrive after a site was picked."""

    def worker(self, name):
        """Use the ordinary preview and click checks with a stationary game window."""
        r = run()
        r.level = "Summer Hunt"
        r.units[4] = printed_unit(name)
        r.reference = scene(r.frame)
        r.desktop = EventDesktop(r.level, r.frame)
        r.desktop.deselect = MagicMock()
        r.confirm_attempt = MagicMock()
        r.note = MagicMock()
        return r

    def preview(self, r, site, first, hover):
        """Supply the selection and final hover counts in the order the worker reads them."""
        card = next(c for c in r.initial if c.slot == 4)
        selected = Hud(None, r.initial, "", False, True)
        r.preview_count = None
        with patch("aa_cli.gameplay.placement.selection_count", side_effect=[first, hover]):
            if not r.check_counter(4, site, r.frame, r.frame) and site not in r.used:
                r._commit_preview(4, card, site, r.frame, selected, r.pending_attempt)

    def test_late_first_copy_invalidates_distant_site_then_allows_nearby_press(self):
        # Two normalized window positions from the same Summer match.
        anchor, far = (0.485577, 0.326923), (0.639423, 0.275641)
        for name in ("Windsong", "Commander"):
            for first in ((1, 6), None, (0, 6)):
                with self.subTest(unit=name, selection=first):
                    r = self.worker(name)
                    r.sites = [anchor, far]
                    r._remember_press(4, anchor, (0, 6))
                    self.preview(r, far, first, (1, 6))
                    self.assertEqual(r.used, {anchor})
                    self.assertIsNone(r.unresolved_click)
                    self.assertFalse(r.desktop.presses)
                    self.assertFalse(r.unverified[4])
                    r.desktop.deselect.assert_called_once()
                    r.confirm_attempt.assert_not_called()
                    near = r.next_site(4)
                    self.assertNotEqual(near, far)
                    self.preview(r, near, (1, 6), (1, 6))
                    self.assertEqual(len(r.desktop.presses), 1)
                    self.assertEqual(r.unresolved_click, (4, near, (1, 6)))
                    self.assertEqual(r.placed[4], 1)

    def test_late_neighbor_must_fit_every_copy_and_keep_the_minimum_gap(self):
        for name in ("Windsong", "Commander"):
            for stale in ((0.31, 0.47), (0.48, 0.47)):
                with self.subTest(unit=name, stale=stale):
                    r = self.worker(name)
                    r.record_tower(4, SITE)
                    r._remember_press(4, NEAR, (1, 6))
                    self.preview(r, stale, None, (2, 6))
                    self.assertEqual(r.used, {SITE, NEAR})
                    self.assertFalse(r.desktop.presses)

    def test_vote_after_receipt_keeps_the_tower_and_releases_the_unsent_preview(self):
        from aa_cli.gameplay.errors import BallotInterrupted

        for name in ("Windsong", "Commander"):
            with self.subTest(name=name):
                r = self.worker(name)
                card = next(c for c in r.initial if c.slot == 4)
                r._remember_press(4, SITE, (0, 6))
                prior = r.pending_attempt
                r._begin_attempt(4, card)
                r.pending_attempt = (4, NEAR, r.clock())
                with patch("aa_cli.gameplay.placement.selection_count", return_value=(1, 6)):
                    r.check_counter(4, NEAR, r.frame, r.frame)
                r.desktop.hover.append(summer_ballot())
                with self.assertRaises(BallotInterrupted):
                    r._commit_preview(4, card, NEAR, r.frame, Hud(None, r.initial, "", False, True), prior)
                self.assertEqual(r.used, {SITE})
                self.assertIsNone(r.unresolved_click)
                self.assertIsNone(r.pending_attempt)
                self.assertEqual(r.placement_stalls[4], 0)
                self.assertFalse(r.desktop.presses)
                self.assertFalse(r.unverified[4])

    def test_fourth_receipt_during_hover_waits_for_confirmation_and_never_clicks_a_fifth(self):
        for name in ("Windsong", "Commander"):
            with self.subTest(unit=name):
                r = self.worker(name)
                for point in (SITE, NEAR, (0.42, 0.52)):
                    r.record_tower(4, point)
                fourth = (0.47, 0.52)
                r._remember_press(4, fourth, (3, 6))
                self.preview(r, (0.51, 0.52), (3, 6), (4, 6))
                self.assertFalse(r.desktop.presses)
                self.assertEqual(r.unresolved_click, (4, fourth, (3, 6)))
                self.assertFalse(r.manager.schedule.upcoming(r))
                self.preview(r, NEAR, (4, 6), (4, 6))
                self.assertTrue(r.manager.schedule.upcoming(r))
                self.assertEqual(r.placed[4], 4)
                self.assertIn(4, r.commander_targets)
                self.assertFalse(r.desktop.presses)

    def test_invalid_restored_group_explains_why_auto_was_withheld_once(self):
        for name in ("Windsong", "Commander"):
            with self.subTest(unit=name):
                r = self.worker(name)
                for point in (SITE, NEAR, (0.42, 0.52), FAR):
                    r.record_tower(4, point)
                r.manager.schedule.register(r.manager.towers, r.units, note=r.note)
                self.assertFalse(r.manager.schedule.upcoming(r))
                warnings = [call.args[0] for call in r.note.call_args_list if "withheld" in call.args[0]]
                self.assertEqual(warnings, [f"{name} group too spread out. Auto withheld"])


class FieldChecks(unittest.TestCase):
    @staticmethod
    def snowy(wave):
        from PIL import Image

        frame = Image.new("RGB", (800, 600))
        with gameplay_image(FIXTURES / f"snowy-field-{wave}.png") as crop:
            frame.paste(crop, (0, 120))
        return frame

    @staticmethod
    def blizzard(name):
        from PIL import Image

        frame = Image.new("RGB", (800, 600))
        with gameplay_image(FIXTURES / f"blizzard-{name}.png") as crop:
            frame.paste(crop, (0, 118))
        return frame

    def blizzard_run(self):
        from aa_cli.gameplay.squad import Tower

        r = run()
        r.level = "Summer Hunt"
        r.map_frame = self.blizzard("start")
        r.frame = self.blizzard("blocked")
        r.lane_overlay = ({(44, 36), (45, 36)}, (104, 78))
        r.coverage = LaneCoverage(*r.lane_overlay, r.sites)
        r.coverage.confirm(SITE)
        r.used.add(SITE)
        r.manager.towers.append(Tower(1, SITE, upgrades=3, automatic=True))
        r.placed[1] = 1
        r.unresolved_click = (2, NEAR, (1, 4))
        r.pending_attempt = (2, NEAR, 42.0)
        r.read_hud = MagicMock(return_value=Hud(None, r.initial, "", False, False))
        return r

    def plane_run(self):
        r = self.blizzard_run()

        def capture(name):
            with gameplay_image(FIXTURES / f"plane-{name}.png") as image:
                return image.convert("RGB")

        r.map_frame = capture("opening")
        r.frame = capture("crowded")
        r.launched_match = True
        r.read = MagicMock()
        return r

    def test_otherworldly_plane_color_survives_blizzard_and_summons(self):
        from PIL import ImageChops

        from aa_cli.vision.pose import _patch_offset, field_offset

        r = self.plane_run()
        self.assertIsNone(_patch_offset(r.map_frame, r.frame, "L"))
        self.assertEqual(field_offset(r.map_frame, r.frame), (0, 0))
        r.observe()
        self.assertEqual(r.read.call_count, 1)
        self.assertEqual(r.unresolved_click, (2, NEAR, (1, 4)))
        self.assertEqual(r.pending_attempt, (2, NEAR, 42.0))
        self.assertEqual(len(r.manager.towers), 1)
        r.desktop.top_down.assert_not_called()
        shifted = ImageChops.offset(r.frame, -15, 8)
        self.assertEqual(field_offset(r.map_frame, shifted), (-15, 8))
        self.assertTrue(r.field_shift(shifted))
        self.assertTrue(r.field_shift(r.frame.rotate(3)))
        self.assertTrue(r.field_shift(self.blizzard("blocked")))

    def test_recent_terrain_bridges_occlusion_without_drift(self):
        r = self.plane_run()
        r.observe()
        original = r.map_frame
        sample = r.field_backup
        self.assertIsNotNone(sample)
        covered = r.frame.copy()
        covered.paste((8, 62, 100), (515, 110, 636, 317))
        self.assertTrue(r.field_shift(covered))
        r.read = MagicMock(side_effect=lambda **kw: setattr(r, "frame", covered.copy()))
        r.observe()
        self.assertEqual(r.read.call_count, 3)
        self.assertIs(r.verified_field, r.frame)
        self.assertIs(r.map_frame, original)
        self.assertIs(r.field_backup, sample)
        self.assertEqual(r.manager.towers[0].point, SITE)
        r.reset_match()
        self.assertIsNone(r.field_backup)
        self.assertIsNone(r.verified_field)

    def test_spell_hides_map_past_original_retry_limit(self):
        from PIL import Image

        r = self.plane_run()
        obscured = Image.new("RGB", (800, 600), (70, 113, 255))
        frames = iter([obscured] * 5 + [r.frame])
        r.read = MagicMock(side_effect=lambda **kw: setattr(r, "frame", next(frames)))
        r.observe()
        self.assertEqual(r.read.call_count, 6)
        self.assertEqual(r.unresolved_click, (2, NEAR, (1, 4)))
        self.assertFalse(r.placed[2])
        r.desktop.top_down.assert_not_called()
        r.desktop.click.assert_not_called()

    def test_summer_recovers_upgrades_after_extended_obstruction(self):
        from PIL import Image

        r = self.plane_run()
        r.phase = "abilities"
        r.pending_attempt = r.unresolved_click = None
        r.camera_screen = MagicMock(return_value=True)
        frames = iter([Image.new("RGB", (800, 600), (70, 113, 255))] * 13 + [r.frame])
        r.read = MagicMock(side_effect=lambda **kw: setattr(r, "frame", next(frames)))
        r.observe()
        self.assertEqual(r.read.call_count, 14)
        self.assertEqual(r.manager.towers[0].point, SITE)
        self.assertEqual(r.manager.towers[0].upgrades, 3)
        r.desktop.top_down.assert_not_called()
        r.desktop.click.assert_not_called()

    def test_summer_obscured_until_four_button_results(self):
        from PIL import Image

        from aa_cli.vision.field import MatchOver
        from aa_cli.vision.reading import Reader

        r = self.plane_run()
        r.reader = Reader()
        with gameplay_image(FIXTURES / "summer-results.png") as image:
            results = image.convert("RGB")
        frames = iter([Image.new("RGB", (800, 600), (70, 113, 255))] * 12 + [results])
        r.read = MagicMock(side_effect=lambda **kw: setattr(r, "frame", next(frames)))
        with self.assertRaisesRegex(MatchOver, "Summer results"):
            r.observe()
        self.assertEqual(r.read.call_count, 13)
        r.desktop.click.assert_not_called()
        r.desktop.confirmed_click.assert_not_called()
        r.desktop.top_down.assert_not_called()

    def test_blizzard_banner_and_zombie_range_are_not_motion(self):
        from aa_cli.vision.pose import field_offset

        r = self.blizzard_run()
        r.read = MagicMock()
        self.assertEqual(field_offset(r.map_frame, r.frame), (0, 0))
        r.observe()
        self.assertEqual(r.read.call_count, 1)
        self.assertEqual(r.unresolved_click, (2, NEAR, (1, 4)))
        self.assertEqual(r.manager.towers[0].point, SITE)
        r.desktop.top_down.assert_not_called()

    def test_translate_two_live_views_preserving_pending_counter(self):
        from PIL import ImageChops

        from aa_cli.vision.field import HudPending

        r = self.blizzard_run()
        tower = r.manager.towers[0]
        hotbar = [(card.x, card.y) for card in r.initial]
        r.extra_sites[2] = [FAR]
        r.rejected[2].add(FAR)
        r.platforms[2] = [NEAR]
        first = ImageChops.offset(r.frame, -15, 8)
        second = ImageChops.offset(self.blizzard("later"), -15, 8)
        frames = iter([first, first.copy(), second])
        r.read = lambda **kw: setattr(r, "frame", next(frames))
        with self.assertRaisesRegex(HudPending, "coordinates updated"):
            r.observe()

        def shifted(p):
            return p[0] - 15 / 800, p[1] + 8 / 600

        self.assertIs(r.manager.towers[0], tower)
        self.assertTrue(tower.automatic)
        self.assertEqual(tower.upgrades, 3)
        self.assertEqual(tower.point, shifted(SITE))
        self.assertEqual(r.used, {shifted(SITE)})
        self.assertEqual(r.extra_sites[2], [shifted(FAR)])
        self.assertIn(shifted(FAR), r.rejected[2])
        self.assertEqual(r.platforms[2], [shifted(NEAR)])
        self.assertEqual(r.coverage.lane, {(42, 37), (43, 37)})
        self.assertIn(shifted(SITE), r.coverage.reach)
        self.assertEqual(r.unresolved_click, (2, shifted(NEAR), (1, 4)))
        self.assertEqual(r.pending_attempt, (2, shifted(NEAR), 42.0))
        self.assertFalse(r.placed[2])
        r.reconcile_click(2, (2, 4))
        self.assertEqual(r.manager.towers[-1].point, shifted(NEAR))
        self.assertEqual(hotbar, [(card.x, card.y) for card in r.initial])
        self.assertFalse(r.field_shift(second))
        r.desktop.click.assert_not_called()

    def test_upgrade_translation_applied_once(self):
        from PIL import ImageChops

        r = self.blizzard_run()
        r.phase = "abilities"
        r.unresolved_click = r.pending_attempt = None
        tower = r.manager.towers[0]
        first = ImageChops.offset(r.frame, 13, -7)
        later = ImageChops.offset(self.blizzard("later"), 13, -7)
        frames = iter([first, first.copy(), later, later.copy()])
        r.read = lambda **kw: setattr(r, "frame", next(frames))
        for _ in range(2):
            r.observe()
            self.assertEqual(tower.point, (SITE[0] + 13 / 800, SITE[1] - 7 / 600))
            self.assertEqual(tower.upgrades, 3)
        r.desktop.click.assert_not_called()
        self.assertFalse(r.translate_field(later, (31, 0)))

    def test_repeated_offset_survives_one_pixel_of_rounding_on_the_captured_lane(self):
        from PIL import ImageChops

        r = self.blizzard_run()
        r.phase = "abilities"
        tower = r.manager.towers[0]
        tower.max_probe = (0, 0)
        tower.max_title = "elyssia"
        # Read from one fixed picture. Each observation replaces r.frame.
        source = r.frame
        frames = (ImageChops.offset(source, x, -7) for x in (13, 14, 13))
        r.read = lambda **kwargs: setattr(r, "frame", next(frames))
        self.assertIsNotNone(r.recheck_field(3, 0.25))
        self.assertEqual(tower.point, (SITE[0] + 13 / 800, SITE[1] - 7 / 600))
        self.assertIsNone(tower.max_probe)
        self.assertEqual(tower.max_title, "")
        self.assertTrue(tower.automatic)
        self.assertEqual(r.unresolved_click, (2, (NEAR[0] + 13 / 800, NEAR[1] - 7 / 600), (1, 4)))
        r.desktop.click.assert_not_called()

    def test_recovery_rejects_moving_scene_and_off_field_tower(self):
        from PIL import ImageChops

        from aa_cli.gameplay.errors import CameraMismatch
        from aa_cli.vision.pose import field_offset

        r = self.blizzard_run()
        self.assertIsNone(field_offset(r.map_frame, r.frame.rotate(3)))
        source = r.frame
        frames = (ImageChops.offset(source, x, 0) for x in (12, 13, 16, 19))
        r.read = lambda **kw: setattr(r, "frame", next(frames))
        with self.assertRaises(CameraMismatch):
            r.observe()
        self.assertEqual(r.manager.towers[0].point, SITE)
        r.manager.towers[0].point = (0.78, 0.55)
        self.assertFalse(r.translate_field(r.frame, (23, 0)))
        self.assertEqual(r.used, {SITE})
        self.assertEqual(r.unresolved_click, (2, NEAR, (1, 4)))

    def test_weather_and_summons_preserve_pending_receipt(self):
        from aa_cli.vision.pose import stable_patches

        r = run()
        r.map_frame = self.snowy(1)
        r.unresolved_click = pending = (1, SITE, (0, 1))
        r.pending_attempt = (1, SITE, 0)
        r.read = MagicMock()
        r.read_hud = MagicMock(return_value=Hud(None, r.initial, "", False, False))
        for level, wave in [("Summer Hunt", 5), ("Dungeon", 13), ("Planet Greenie Infinite", 13)]:
            r.level, r.frame = level, self.snowy(wave)
            self.assertTrue(stable_patches(r.map_frame, r.frame))
            r.observe()
            self.assertEqual(r.unresolved_click, pending)
            self.assertFalse(r.manager.towers)
            self.assertFalse(r.placed[1])
        r.desktop.top_down.assert_not_called()
        r.desktop.click.assert_not_called()

    def test_snowy_shift_still_blocks_saved_sites(self):
        from PIL import ImageChops

        from aa_cli.gameplay.errors import CameraMismatch

        r = run()
        r.level = "Summer Hunt"
        r.map_frame = self.snowy(1)
        r.frame = ImageChops.offset(self.snowy(5), 12, 0)
        r.unresolved_click = (1, SITE, (0, 1))
        r.read = MagicMock()
        r.read_hud = MagicMock(return_value=Hud(None, r.initial, "", False, False))
        with self.assertRaises(CameraMismatch):
            r.observe()
        r.desktop.click.assert_not_called()
        self.assertFalse(r.manager.towers)

    def test_field_diagnostic_keeps_reference_instead_of_lobby(self):
        r = run()
        r.map_frame = self.snowy(1)
        r.frame = self.snowy(5)
        r.desktop.last_lobby_click = {"before": game()}
        with patch("aa_cli.gameplay.live.diagnostic", side_effect=["field.png", "ref.png"]) as save:
            msg = r.click_report("Camera changed")
        self.assertIn("ref.png", msg)
        self.assertEqual([c.args[2] for c in save.call_args_list], ["placement-blocked", "field-reference"])
        self.assertIs(save.call_args_list[1].args[1], r.map_frame)

    def test_stalled_card_yields_after_two_fresh_counter_checks(self):
        r = run()
        r.clock = lambda: 10
        r.unresolved_click = (1, SITE, (0, 2))
        r.placement_stalls[1] = 5
        r.desktop.capture.return_value = r.frame
        with patch("aa_cli.gameplay.placement.selection_count", return_value=(0, 2)):
            self.assertTrue(r.check_counter(1, NEAR, r.frame, r.frame))
        self.assertEqual(r.remaining_slots()[0], 2)
        self.assertNotIn(1, r.capped)
        self.assertFalse(r.deployed())
        r.clock = lambda: 24
        r.unresolved_click = (2, FAR, (0, 4))
        self.assertEqual(r.remaining_slots()[0], 2)
        r.reconcile_click(2, (1, 4))
        self.assertEqual(r.remaining_slots()[0], 1)
        self.assertEqual(r.placed[2], 1)

    def test_glowing_card_border_is_not_part_of_fraction(self):
        r = run()
        ImageDraw.Draw(r.frame).rectangle((542, 508, 576, 520), fill="red")
        r.reader.line = MagicMock(side_effect=["6/6:", "6/6-"])
        self.assertEqual(selection_count(r.frame, r.reader, 6), (6, 6))
        r.reader.line = MagicMock(return_value="676-")
        self.assertIsNone(selection_count(r.frame, r.reader, 6))
        r.verify_or_record(6, SITE)
        self.assertFalse(r.manager.towers)

    def test_full_counter_skips_obscured_preview_without_clicking(self):
        r = run()
        selected = r.frame.copy()
        ImageDraw.Draw(selected).rectangle((286, 508, 320, 520), fill="red")
        r.desktop.capture.return_value = selected
        r.observe = MagicMock(side_effect=AssertionError("no map view required"))
        with patch("aa_cli.gameplay.placement.selection_count", return_value=(4, 4)):
            self.assertIsNone(r.aim_preview(2, r.initial[1], SITE))
        self.assertEqual(r.reported_limits, {2: 4})
        self.assertFalse(r.manager.towers)
        r.desktop.confirmed_click.assert_not_called()
        r.desktop.click.assert_not_called()

    def test_red_flash_or_disagreeing_fraction_cannot_cap(self):
        r = run()
        selected = r.frame.copy()
        ImageDraw.Draw(selected).rectangle((286, 508, 320, 520), fill="red")
        r.desktop.capture.return_value = selected
        with patch("aa_cli.gameplay.placement.selection_count", side_effect=[(4, 4), (3, 4), (4, 4)]):
            self.assertFalse(r.check_counter(2, SITE, r.frame, selected))
            self.assertFalse(r.check_counter(2, SITE, selected, selected))
        self.assertFalse(r.capped)

    def test_only_one_increment_anchors_the_previous_click(self):
        r = run()
        r.click_count = (0, 2)
        r.verify_or_record(1, SITE)
        self.assertFalse(r.used)
        for count in ((0, 2), (1, 3), (2, 2)):
            r.unresolved_click = (1, SITE, r.click_count)
            r.reconcile_click(1, count)
            self.assertFalse(r.used)
        r.unresolved_click = (1, SITE, r.click_count)
        r.reconcile_click(1, (1, 2))
        r.reconcile_click(1, (1, 2))
        self.assertEqual(r.placed[1], 1)
        self.assertNotIn(SITE, r.unverified[1])
        self.assertEqual(r.next_site(1, {SITE}), NEAR)

    def test_early_equal_fraction_and_stale_funds_leave_receipt_open(self):
        r = run()
        r.unresolved_click = (2, SITE, (1, 4))
        r.refusal(2, SITE, "funds")
        with patch("aa_cli.gameplay.placement.selection_count", side_effect=[(1, 4), (2, 4)]):
            self.assertFalse(r.check_counter(2, NEAR, r.frame, r.frame))
            self.assertFalse(r.used)
            self.assertFalse(r.check_counter(2, NEAR, r.frame, r.frame))
        self.assertEqual(r.used, {SITE})
        self.assertEqual(r.placed[2], 1)
        self.assertIsNone(r.unresolved_click)

    def test_repeated_miss_is_a_preference_and_never_an_occupied_site(self):
        r = run()
        r.record_tower(1, SITE)
        r.defer_site(2, NEAR)
        r.unresolved_click = (2, NEAR, (1, 4))
        r.reconcile_click(2, (1, 4))
        self.assertEqual(r.next_site(4), FAR)
        self.assertEqual(r.next_site(4, {FAR}), NEAR)
        self.assertEqual(r.used, {SITE})

    def test_clean_counter_attempt_reads_once_then_services_a_late_cash_notice(self):
        r = run()
        r._remember_press(2, NEAR, (1, 4))
        plain = Hud(None, r.initial, "", False)
        r.observe = MagicMock(return_value=plain)
        r.confirm_attempt(2, r.initial[1], NEAR, r.frame, plain)
        r.observe.assert_called_once_with()
        self.assertIn(NEAR, r.unverified[2])
        self.assertFalse(r.used)
        self.assertTrue(r._await_feedback(Hud(None, r.initial, "funds", False), 2))
        self.assertNotIn(NEAR, r.unverified[2])
        self.assertEqual(r.unresolved_click, (2, NEAR, (1, 4)))
        r.reconcile_click(2, (1, 4))
        self.assertFalse(r.crowded_sites)
        self.assertFalse(r.used)

    def test_late_terrain_response_belongs_only_to_the_last_delivered_press(self):
        r = run()
        terrain = Hud(None, r.initial, "terrain", False)
        r._remember_press(2, NEAR, (1, 4))
        self.assertTrue(r._await_feedback(terrain, 1))
        self.assertFalse(r.rejected[1])
        self.assertFalse(r.rejected[2])
        self.assertTrue(r._await_feedback(terrain, 2))
        self.assertEqual(r.rejected[2], {NEAR})
        self.assertIsNone(r.pending_attempt)
        self.assertFalse(r.used)

    def test_preview_added_tower_contributes_to_the_next_coverage_choice(self):
        lane = {(x, 37) for x in range(30, 79)}
        coverage = LaneCoverage(lane, (104, 78), [FAR])
        coverage.confirm(SITE)
        self.assertTrue(coverage.covered)
        self.assertEqual(coverage.covered, coverage.reach[SITE])
        self.assertEqual(coverage.best([SITE, FAR]), FAR)

    def test_panel_alone_is_not_a_tower(self):
        r = run()
        plain = Hud(None, r.initial, "", False)
        panel = Hud(None, r.initial, "", True)
        r.observe = MagicMock(side_effect=[plain, panel, plain])
        r.confirm_attempt(1, r.initial[0], SITE, r.frame, plain)
        self.assertFalse(r.used)
        self.assertIn(SITE, r.unverified[1])

    def test_limit_during_panel_close(self):
        r = run()
        r.words = [Word(LIMIT, 0.5, 0.774)]
        r.pending_attempt = (1, SITE, r.clock())
        r.observe = MagicMock(return_value=Hud(None, r.initial, "cap", False))
        r.close_panel()
        self.assertEqual(r.reported_limits, {1: 2})
        self.assertIsNone(r.pending_attempt)

    def test_cluster_favors_two_neighbors_over_extending_a_chain(self):
        r = run()
        r.record_tower(1, SITE)
        r.record_tower(1, NEAR)
        inside = (0.445, 0.53)
        r.sites = [(0.53, 0.47), inside]
        self.assertEqual(r.next_site(1), inside)
        self.assertEqual(r.next_site(1, {inside}), r.sites[0])

    def test_red_banner_below_old_crop(self):
        r = run()
        ImageDraw.Draw(r.frame).rectangle((187, 456, 614, 473), fill="#fa4141")
        reader = MagicMock()
        reader.line.return_value = LIMIT
        words = feedback_lines(r.frame, reader)
        self.assertEqual(hud(words, visual_cards=r.initial).feedback, "cap")
        self.assertEqual(reported_limit(words), 2)
        self.assertGreater(reader.line.call_args.args[1][3], 473)
        self.assertEqual(placement_feedback("Can't place more than 12 of this unit!"), "cap")
        self.assertEqual(placement_feedback("Cannot place on the path"), "terrain")
        self.assertIsNone(reported_limit([Word(LIMIT, 0.08, 0.77)]))

    def test_vote_before_either_press_preserves_the_previous_attempt(self):
        """The card may be pressed, but a new vote must prevent the map press."""
        from aa_cli.gameplay.errors import BallotInterrupted

        for on_map in (False, True):
            with self.subTest(on_map=on_map):
                r = run()
                r.level = "Summer Hunt"
                prior = (2, NEAR, r.clock())
                r.pending_attempt = prior
                observation = Hud(None, r.initial, "", False)
                r.observe = MagicMock(return_value=observation)
                r.next_site = MagicMock(return_value=SITE)
                r.refresh_priority_unit = MagicMock()
                r.aim_preview = MagicMock(return_value=(SITE, observation))
                r.check_counter = MagicMock(return_value=False)
                r.confirm_attempt = MagicMock()
                presses = []

                class Device:
                    deselect = MagicMock()

                    def confirmed_click(self, point, verify, **kwargs):
                        if not verify(r.frame):
                            return False
                        presses.append(point)
                        return True

                r.desktop = Device()
                answers = [False, True] if on_map else [True]
                with patch("aa_cli.modes.summer.prompt", side_effect=answers):
                    if on_map:
                        with self.assertRaises(BallotInterrupted):
                            r.place(rounds=1)
                        r.desktop.deselect.assert_called_once()
                    else:
                        r.place(rounds=1)
                        r.aim_preview.assert_not_called()
                self.assertEqual(len(presses), int(on_map))
                self.assertNotIn(SITE, presses)
                self.assertEqual(r.pending_attempt, prior)
                self.assertFalse(any(r.placement_stalls.values()))
                self.assertFalse(r.used)
                r.confirm_attempt.assert_not_called()

    def test_ballot_interrupt_does_not_consume_a_placement_site(self):
        from PIL import Image

        from aa_cli.gameplay.errors import BallotInterrupted
        from aa_cli.vision.reading import Reader

        r = run()
        r.level = "Summer Hunt"
        r.reader = Reader()
        previous = (2, NEAR, r.clock())
        r.pending_attempt = previous
        r.observe = MagicMock(return_value=Hud(None, r.initial, "", False))
        r.next_site = MagicMock(return_value=SITE)
        r.refresh_priority_unit = MagicMock()
        with gameplay_image(FIXTURES / "summer-boss.png") as image:
            ballot = image.convert("RGB")
        blank = Image.new("RGB", ballot.size)
        with gameplay_image(FIXTURES / "summer-boss-selected.png") as image:
            selected = image.convert("RGB")
        r.desktop.capture.side_effect = [ballot, ballot, selected, selected, blank, blank]
        hovers = iter([ballot, selected])
        r.desktop.confirmed_click.side_effect = lambda pt, check: check(next(hovers))
        with self.assertRaises(BallotInterrupted):
            r.place()
        r.desktop.deselect.assert_called_once()
        r.desktop.click.assert_called_once()
        self.assertEqual(
            [c.args[0] for c in r.desktop.confirmed_click.call_args_list],
            [(222 / 800, 0.59), (295 / 800, 497 / 600)],
        )
        self.assertIsNone(r.preview_base)
        self.assertEqual(r.pending_attempt, previous)
        self.assertFalse(r.used)
        self.assertFalse(any(r.unverified.values()))
        self.assertFalse(any(r.placement_stalls.values()))

    def test_public_limit_does_not_create_five_windsongs(self):
        from aa_cli.gameplay.squad import confirmed_copies

        r = run()
        r.multiplayer = True
        r.words = [Word("Cannot place more than 6 of this unit", 0.5, 0.77)]
        r.card_counts[4] = (1, 6)
        r.record_tower(4, SITE)
        r.unresolved_click = (4, NEAR, (1, 6))
        r.refusal(4, NEAR, "cap")
        self.assertEqual(confirmed_copies(r), {4: 1})
        self.assertNotIn(4, r.capped)
        self.assertIn(4, r.placement_retries)
        self.assertIn(4, r.held_clicks)
        r.reopen_slot(4)
        r.reconcile_click(4, (2, 6))
        self.assertEqual(confirmed_copies(r), {4: 2})

    def test_delayed_limit_advances_once(self):
        r = run()
        r.words = [Word(LIMIT, 0.5, 0.774)]
        r.pending_attempt = (1, SITE, r.clock())
        capped = Hud(None, r.initial, "cap", False)
        r.observe = MagicMock(side_effect=[capped, capped, Hud(None, r.initial, "", False)])
        r.desktop.click.side_effect = InterruptedError
        with self.assertRaises(InterruptedError):
            r.place()
        self.assertEqual(r.capped, {1})
        self.assertEqual(r.reported_limits, {1: 2})
        r.desktop.click.assert_called_once_with((r.initial[1].x, r.initial[1].y))
        self.assertFalse(r.used)

    def test_stale_limit_is_not_assigned_to_a_new_attempt(self):
        r = run()
        r.pending_attempt = (1, SITE, r.clock() - 10)
        r.observe = MagicMock(side_effect=[Hud(None, r.initial, "cap", False), InterruptedError])
        with self.assertRaises(InterruptedError):
            r.place()
        self.assertFalse(r.capped)
        r.desktop.click.assert_not_called()

    def test_retry_for_persistent_sky_before_yes(self):
        r = run()
        sky = prompt()
        ImageDraw.Draw(sky).rectangle((120, 126, 665, 225), fill=(136, 197, 249))
        ImageDraw.Draw(sky).rectangle((120, 76, 288, 126), fill=(136, 197, 249))
        ImageDraw.Draw(sky).rectangle((511, 76, 665, 126), fill=(136, 197, 249))
        self.assertTrue(horizon_visible(sky))
        self.assertFalse(horizon_visible(game()))
        r.phase = "opening"
        r.setup_start = r.clock()
        r.setup_times = {"Camera": 1}
        events = []
        r.desktop.capture.side_effect = [sky] * 23 + [game()]
        r.desktop.top_down.side_effect = lambda: events.append("overhead")

        def vote(p, check):
            self.assertTrue(check(sky))
            events.append("yes")
            return True

        r.desktop.confirmed_click.side_effect = vote
        r.read()
        self.assertEqual(events, ["overhead", "yes"])
        self.assertIn("Camera retry", r.setup_times)
        r.desktop.zoom_out.assert_not_called()

    def test_nearby_site_must_be_clear_and_on_allowed_terrain(self):
        r = run()
        r.coverage = LaneCoverage({(73, 35)}, (104, 78), r.sites)
        self.assertEqual(r.next_site(1), FAR)
        r.defer_site(1, SITE)
        self.assertEqual(r.next_site(1), FAR)
        r.record_tower(1, SITE)
        self.assertEqual(r.next_site(1), NEAR)
        self.assertEqual(r.next_site(2), NEAR)
        self.assertEqual(r.next_site(2, {NEAR}), FAR)
        r.rejected[1].add(NEAR)
        self.assertEqual(r.next_site(1), FAR)
        r.hills = [FAR]
        r.units[2].terrain = "hill"
        self.assertIsNone(r.next_site(2))  # Terrain estimate alone cannot authorize a hill.
        r.platforms[2] = [FAR]
        self.assertEqual(r.next_site(2), FAR)

    def test_sparse_preview_grid_gets_nearby_alternatives(self):
        r = run()
        r.path_info["source"] = "Placement previews near player"
        r.sites = [FAR, SITE]
        r.record_tower(1, SITE)
        choice = r.next_site(1)
        self.assertNotIn(choice, (SITE, FAR))
        self.assertAlmostEqual(
            ((choice[0] - SITE[0]) * 800) ** 2 + ((choice[1] - SITE[1]) * 600) ** 2, 38**2
        )


class VerifyPlacements(unittest.TestCase):
    def setUp(self):
        r = self.r = run()
        d = self.d = Drawer(True)
        d.deselect = MagicMock()
        r.reader = r.desktop = d
        r.frame = d.capture()

    def tearDown(self):
        self.assertFalse(self.d.actions)
        self.assertFalse(self.d.opened)
        self.assertTrue(self.d.active)
        self.assertEqual(self.r.phase, "placing")

    def test_resume_only_anchors_the_new_copy(self):
        r = self.r
        self.assertEqual(currency_slots(r.units), {4, 5})
        r.unresolved_click = (5, SITE, (2, 3))
        r.verify_or_record(5, SITE)
        self.assertFalse(r.used)
        self.assertIn(SITE, r.unverified[5])
        r.reconcile_click(5, (2, 3))
        self.assertFalse(r.used)
        r.unresolved_click = (5, NEAR, (2, 3))
        r.reconcile_click(5, (3, 3))
        self.assertEqual(r.used, {NEAR})
        self.assertEqual(r.placed[5], 1)
        self.assertFalse(r.capped)  # A separate full-counter check is required.

    def test_only_the_bottom_fraction_confirms_bulby(self):
        r = self.r
        clean = Hud(None, r.initial, "", False)
        r.observe = MagicMock(return_value=clean)
        r.click_count = (0, 1)
        r.unresolved_click = (4, SITE, r.click_count)
        r.confirm_attempt(4, r.initial[2], SITE, r.frame, clean)
        self.assertFalse(r.used)
        selected = r.frame.copy()
        ImageDraw.Draw(selected).rectangle((413, 508, 449, 520), fill="red")
        self.d.capture = MagicMock(return_value=selected)
        with patch("aa_cli.gameplay.placement.selection_count", return_value=(1, 1)):
            self.assertTrue(r.check_counter(4, NEAR, r.frame, selected))
        self.assertEqual(r.used, {SITE})
        self.assertEqual(r.capped, {4})
        self.assertEqual(r.reported_limits, {4: 1})

    def test_flashing_effect_alone_cannot_confirm_bulby(self):
        r = self.r
        clean = Hud(None, r.initial, "", False)
        r.observe = MagicMock(return_value=clean)
        with patch("aa_cli.gameplay.placement.persistent_unit", return_value=True):
            r.confirm_attempt(4, r.initial[2], SITE, r.frame, clean)
        self.assertFalse(r.used)
        self.assertFalse(r.manager.towers)
        self.assertIn(SITE, r.unverified[4])

    def test_no_drawer_for_early_rejections_or_support(self):
        r = self.r
        r.observe = MagicMock(return_value=Hud(None, r.initial, "funds", False))
        r.confirm_attempt(4, r.initial[2], SITE, r.frame, Hud(None, r.initial, "", False))
        r.verify_or_record(6, NEAR)
        self.assertFalse(r.placed)
        self.assertFalse(r.deployed())

    def test_no_open_spend_or_toggle_during_placement(self):
        r = self.r
        self.assertRaises(ValueError, r.overview.tab, r.frame, False)
        self.assertFalse(r.overview.buy(Row(624, 217, 4, 800)))
        self.assertRaises(ValueError, r.overview.set_auto, False)
        self.assertRaises(ValueError, r.overview.upgrade)
