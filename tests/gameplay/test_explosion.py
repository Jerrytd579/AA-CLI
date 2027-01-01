"""Explosion targeting must get fresh permission for each click and each individual copy."""

import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from PIL import Image, ImageDraw

from aa_cli.config.fixed import normalized
from aa_cli.gameplay import direct, explosion
from aa_cli.gameplay.squad import Tower, Unit
from aa_cli.vision.field import Card, Hud, MatchOver
from aa_cli.vision.reading import Reader
from tests.support.events import EventDesktop, screen, summer_ballot, support_panel
from tests.support.files import REPORTS

NAME = "Explosion Mage (Archdemon)"
TITLE = "explosionmagearchdemon"
BUTTON = (299, 334)
POINT = (558, 396)
CENTER = (400, 300)


def field(frame):
    """Add the narrow cyan edges of the in-match minimap."""
    ImageDraw.Draw(frame).rectangle((646, 446, 793, 592), outline="cyan", width=2)
    return frame


def mage(name=NAME, *, dim=False, success=False):
    """Supply the title, two button labels and optional in-game notice."""
    frame = field(support_panel(name, None))
    labels = frame.info["labels"]
    labels[290, 295, 349, 317] = "Set"
    labels[290, 313, 349, 336] = "Target"
    if not dim:
        frame.paste("orange", (295, 289, 343, 310))
    if success:
        labels[274, 446, 527, 482] = "Explosion Target set!"
    return frame


def choosing(point, *, placement=False):
    """An ordinary unit preview would say Rotate on the second line."""
    x, y = point
    return field(
        screen(
            {
                (x + 28, y + 29, x + 99, y + 50): "Place",
                (x + 28, y + 50, x + 99, y + 71): "Rotate" if placement else "Cancel",
            }
        )
    )


def match(initial, *following):
    """Bind a mock desktop to the same copy and worker used during live play."""
    desktop = EventDesktop("Summer Hunt", initial, *following)
    desktop.deselect = Mock()
    r = desktop.run
    r.phase = "abilities"
    r.frame = initial
    r.visual_mode = True
    r.units[4] = Unit(NAME, "ground")
    tower = Tower(4, normalized(POINT))
    r.manager.towers.append(tower)
    return desktop, tower


class ExplosionTargets(unittest.TestCase):
    def test_each_copy_once_even_after_upgrade_recheck(self):
        d, tower = match(mage(), choosing(BUTTON), mage(dim=True, success=True))
        d.hover.extend([mage(), choosing(CENTER)])
        other = Tower(4, normalized((604, 350)))
        d.run.manager.towers.append(other)
        direct.ability_on_panel(d.run, tower, d.current, TITLE)
        self.assertEqual(d.presses, [BUTTON, CENTER])
        self.assertEqual(tower.explosion_target, (0.5, 0.5))
        self.assertIsNone(other.explosion_target)
        tower.clear_max()
        direct.ability_on_panel(d.run, tower, mage(), TITLE)
        self.assertEqual(d.presses, [BUTTON, CENTER])
        self.assertFalse(tower.automatic)
        d.deselect.assert_not_called()

    def test_ordinary_preview_or_vote_cancels_before_ground_click(self):
        for vote, interrupted in enumerate(
            (choosing(CENTER, placement=True), summer_ballot(choosing(CENTER)))
        ):
            d, tower = match(mage(), choosing(BUTTON))
            d.hover.extend([mage(), interrupted])
            direct.ability_on_panel(d.run, tower, d.current, TITLE)
            self.assertEqual(d.presses, [BUTTON])
            d.deselect.assert_called_once()
            self.assertIsNone(tower.explosion_target)
            if vote:
                self.assertTrue(explosion.just_placed(d.run))
            else:
                self.assertGreater(tower.explosion_due, d.time)

    def test_first_counter_increase_hands_off_before_another_placement(self):
        clean = field(screen())
        d, _ = match(clean, mage(), choosing(BUTTON), mage(success=True), clean)
        r = d.run
        r.manager.towers.clear()
        r.phase = "placing"
        r.initial = [Card.from_slot(4, None)]
        r.attempts[4] = 1
        r.unresolved_click = (4, normalized(POINT), (0, 2))
        r.pending_attempt = (4, normalized(POINT), 0.0)
        r.observe = Mock(return_value=Hud(None, r.initial, "", False))
        r._select_card = Mock(
            side_effect=AssertionError("Tried to buy the second Mage before targeting the first")
        )
        with patch("aa_cli.gameplay.placement.selection_count", return_value=(1, 2)):
            self.assertTrue(r.check_counter(4, normalized((604, 350)), clean, clean))
        self.assertTrue(explosion.just_placed(r))
        d.hover.extend([clean, mage(), choosing(CENTER)])
        r.place(rounds=1)
        self.assertEqual(d.presses, [POINT, BUTTON, CENTER, (283, 226)])
        self.assertEqual(r.manager.towers[0].explosion_target, explosion.CENTER)
        self.assertEqual(r.manager.towers[0].upgrades, 0)
        self.assertEqual(r.placed[4], 1)
        self.assertEqual(r.remaining_slots(), [4])

    def test_last_copy_gets_a_target_before_the_first_upgrade(self):
        """A full card can leave placement immediately. Targeting must follow it into upgrades."""
        clean = field(screen())
        d, first = match(clean, mage(), choosing(BUTTON), mage(success=True), clean)
        first.explosion_target = explosion.CENTER
        r = d.run
        r.phase = "placing"
        r.initial = [Card.from_slot(4, None)]
        r.placed[4] = 1
        spot = (604, 350)
        r.unresolved_click = (4, normalized(spot), (1, 2))
        r.reconcile_click(4, (2, 2))
        r.refusal(4, normalized(spot), "cap", counter_limit=2)
        self.assertTrue(r.placement_pass_done())
        second = r.manager.towers[-1]
        self.assertIsNone(second.explosion_target)
        d.hover.extend([clean, mage(), choosing(CENTER)])
        r.observe = Mock(return_value=Hud(None, r.initial, "", False))
        with patch.object(direct, "upgrade", side_effect=MatchOver("first upgrade")):
            with self.assertRaisesRegex(MatchOver, "first upgrade"):
                direct.manage(r)
        self.assertEqual(d.presses, [spot, BUTTON, CENTER, (283, 226)])
        self.assertEqual(second.explosion_target, explosion.CENTER)

    def test_prior_notice_can_fade_before_or_during_the_second_mages_hover(self):
        """Both copies can get targets in the same pass without sharing a receipt."""
        for on_hover in (False, True):
            with self.subTest(on_hover=on_hover):
                old = mage(success=True)
                d, second = match(mage() if on_hover else old, choosing(BUTTON), mage(success=True))
                first = Tower(4, normalized((240, 352)), explosion_target=explosion.CENTER)
                d.run.manager.towers.insert(0, first)
                if on_hover:
                    d.hover.append(old)
                d.hover.extend([mage(), choosing(CENTER)])

                def fade(seconds):
                    """Only the old message disappears. A new success needs a new press."""
                    d.advance(seconds)
                    if d.current is old:
                        d.current = mage()

                d.run.wait = fade
                direct.ability_on_panel(d.run, second, d.current, TITLE)
                self.assertEqual(d.presses, [BUTTON, CENTER])
                self.assertLess(d.time, 1.5)
                self.assertEqual(first.explosion_target, explosion.CENTER)
                self.assertEqual(second.explosion_target, explosion.CENTER)

    def test_wait_for_old_receipt_is_bounded_and_yields_to_a_vote_or_different_panel(self):
        """Never click through a stuck notice or an interruption while it fades."""
        for incoming in (mage(success=True), summer_ballot(mage()), mage("Zombie")):
            d, tower = match(mage(success=True))

            def replace(seconds):
                """Simulate the next game frame while the panel is open."""
                d.advance(seconds)
                d.current = incoming

            d.run.wait = replace
            direct.ability_on_panel(d.run, tower, d.current, TITLE)
            self.assertFalse(d.presses)
            self.assertIsNone(tower.explosion_target)
            self.assertGreater(d.time, 0)
            self.assertLessEqual(d.time, 1.0)
            if direct.summer_timer(d.run, incoming):
                self.assertTrue(explosion.just_placed(d.run))
            else:
                self.assertGreater(tower.explosion_due, d.time)

    def test_result_before_center_press_stops_all_inputs(self):
        end = choosing(CENTER)
        end.paste("black", (150, 135, 500, 350))
        end.info["labels"].update(
            {(183, 293, 460, 326): "Waves Completed: 50", (145, 150, 495, 220): "Victory!"}
        )
        d, tower = match(mage(), choosing(BUTTON))
        d.hover.extend([mage(), end])
        with self.assertRaises(MatchOver):
            direct.ability_on_panel(d.run, tower, d.current, TITLE)
        self.assertEqual(d.presses, [BUTTON])
        d.deselect.assert_not_called()

    def test_no_click_through_an_unrelated_or_unavailable_button(self):
        for frame in (
            mage("Water Goddess (Holy)"),
            mage(dim=True),
            mage(success=True),
            summer_ballot(mage()),
        ):
            d, tower = match(frame)
            direct.ability_on_panel(d.run, tower, d.current, TITLE)
            self.assertFalse(d.presses)
            self.assertIsNone(tower.explosion_target)
        d, tower = match(mage())
        with patch.object(direct, "wrong_copy", return_value=True):
            direct.ability_on_panel(d.run, tower, d.current, TITLE)
        self.assertFalse(d.presses)

    def test_both_switch_and_position_must_be_rechecked_on_hover(self):
        d, tower = match(mage())
        d.hover.append(mage("Zombie"))
        direct.ability_on_panel(d.run, tower, d.current, TITLE)
        self.assertFalse(d.presses)
        d, tower = match(mage(), choosing(BUTTON))
        d.hover.extend([mage(), choosing(BUTTON)])
        direct.ability_on_panel(d.run, tower, d.current, TITLE)
        self.assertEqual(d.presses, [BUTTON])

    def test_missing_or_wrong_receipt_is_not_success(self):
        for final in (mage(), mage("Elyssia", success=True)):
            d, tower = match(mage(), choosing(BUTTON), final)
            d.hover.extend([mage(), choosing(CENTER)])
            direct.ability_on_panel(d.run, tower, d.current, TITLE)
            self.assertEqual(d.presses, [BUTTON, CENTER])
            self.assertIsNone(tower.explosion_target)
            direct.ability_on_panel(d.run, tower, mage(), TITLE)
            self.assertEqual(len(d.presses), 2)

    def test_placement_only_never_queues_a_cast(self):
        d, _ = match(field(screen()))
        r = d.run
        r.placements_only = True
        r.manager.towers.clear()
        r.record_tower(4, normalized(POINT))
        self.assertIsNone(r.manager.towers[0].explosion_due)
        self.assertFalse(d.presses)

    def test_service_after_max_and_yield_to_a_scheduled_buff(self):
        clean = field(screen())
        d, tower = match(clean, mage(), choosing(BUTTON), mage(success=True), clean)
        tower.maxed = True
        explosion.request(tower, NAME)
        obs = SimpleNamespace(panel=False, placement_hint=False, feedback="")
        with patch.object(d.run.manager.schedule, "upcoming", return_value=True):
            self.assertFalse(explosion.service(d.run, obs))
        self.assertFalse(d.presses)
        d.hover.extend([clean, mage(), choosing(CENTER)])
        self.assertTrue(explosion.service(d.run, obs))
        self.assertEqual(d.presses, [POINT, BUTTON, CENTER, (283, 226)])
        self.assertTrue(tower.maxed)
        self.assertFalse(explosion.service(d.run, obs))
        self.assertEqual(tower.explosion_target, explosion.CENTER)

    def test_saved_walled_city_level_zero_and_max_sequences(self):
        root = REPORTS / "hill-mage" / "live"
        if not (root / "mage2-receipt.png").exists():
            self.skipTest("Private Explosion Mage captures unavailable")
        reader = Reader()

        def shot(name):
            with Image.open(root / f"{name}.png") as image:
                return image.convert("RGB")

        for names, aim in [
            (("mage-ready", "mage-ready", "mage-set", "mage-at2", "mage-result"), (511, 303)),
            (("action-now", "action-hover", "action-open", "action-target", "action-receipt"), (351, 266)),
            (("mage2-now", "mage2-hover", "mage2-open", "mage2-target", "mage2-receipt"), (298, 269)),
        ]:
            start, hover, opened, aimed, end = map(shot, names)
            d, tower = match(start, opened, end)
            d.run.reader = reader
            d.hover.extend([hover, aimed])
            # The manual tests used different points. The labels must
            # follow the cursor in each capture, not an absolute crop.
            with patch.object(explosion, "CENTER", normalized(aim)):
                direct.ability_on_panel(d.run, tower, start, TITLE)
            self.assertEqual(d.presses, [BUTTON, aim])
            self.assertEqual(tower.explosion_target, normalized(aim))
            self.assertFalse(explosion.ready(d.run, tower, end, 0))
        self.assertFalse(explosion.cursor(shot("hill-attempt2"), reader, normalized((600, 192))))
        self.assertFalse(explosion.clear_field(d.run, shot("mage-hover")))
