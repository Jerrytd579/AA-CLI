"""Exercise first-use identification before a defender gets a placement site."""

import unittest
from threading import Event
from unittest.mock import Mock

from PIL import Image

from aa_cli.config.fixed import hotbar_center, normalized
from aa_cli.gameplay.errors import NoPlacementSite
from aa_cli.gameplay.live import Run
from aa_cli.gameplay.roster import hovered_unit, printed_unit
from aa_cli.gameplay.squad import Unit
from aa_cli.vision.field import Card
from aa_cli.vision.preview import highlighted_sites
from aa_cli.vision.reading import Reader
from aa_cli.vision.signals import selection_count
from tests.support.files import REPORTS
from tests.support.screens import Lines, game


class HillCards(unittest.TestCase):
    def setUp(self):
        self.run = Run(None, "Summer Hunt", Event())
        self.run.visual_mode = True
        self.run.desktop = Mock()
        self.run.reader = Lines()
        self.run.frame = game()
        self.run.wait = Mock()
        self.run.neutral = (0.7, 0.35)
        self.run.check_match_end = Mock()

    def test_hover_before_choosing_a_site_in_any_slot(self):
        r = self.run
        for slot in (1, 3, 6):
            card = Card.from_slot(slot, None)
            x, _ = hotbar_center(slot)
            tip = game()
            tip.paste("black", (x - 50, 405, x + 50, 503))
            r.desktop.capture.return_value = tip
            r.units[slot] = Unit("WatarGoddes")
            r.deferred.add(slot)
            r.reader.line = Mock(side_effect=["Water Goddess", "(Holy)"])
            r.inspect_card(slot, card, quick=True)
            self.assertEqual(r.units[slot], Unit("Water Goddess (Holy)", "hill"))
            self.assertNotIn(slot, r.deferred)
            self.assertEqual(r._starting_site(slot), normalized((600, 192)))
            r.sites = [normalized((350, 325))]
            self.assertIsNone(r.next_site(slot))
            r.platforms[slot] = [normalized((284, 360))]
            self.assertEqual(r.next_site(slot), normalized((284, 360)))
            r.desktop.click.assert_not_called()

    def test_badge_without_a_title_does_not_invent_an_identity(self):
        r = self.run
        card = Card.from_slot(5, None)
        r.units[5] = Unit()
        r.deferred.add(5)
        tip = game()
        tip.paste("#00ee12", (511, 439, 542, 449))
        r.reader.line = Mock(return_value="")
        r.desktop.capture.return_value = tip
        r.inspect_card(5, card, quick=True)
        self.assertIn(5, r.deferred)
        r.reader.line.assert_not_called()
        tip.paste("black", (445, 405, 545, 503))
        tip.paste("#00ee12", (511, 439, 542, 449))
        self.assertIsNone(hovered_unit(tip, r.reader, 4, Unit()))
        r.inspect_card(5, card, quick=True)
        self.assertEqual(r.units[5], Unit("", "hill"))
        self.assertNotIn(5, r.deferred)

    def test_full_roof_yields_without_marking_a_limit_or_clicking_ground(self):
        r = self.run
        r.level = "Walled City Infinite"
        r.units[5] = Unit("Water Goddess (Holy)", "hill")
        r.used.add(normalized((284, 360)))
        r.sites = [normalized((340, 360))]
        r.desktop.capture.return_value = r.frame
        r.check_counter = Mock(return_value=False)
        r.placement_stalls[5] = 2
        with self.assertRaises(NoPlacementSite):
            r.aim_preview(5, Card.from_slot(5, None), r._starting_site(5))
        r.desktop.click.assert_not_called()
        self.assertNotIn(5, r.capped)
        self.assertFalse(r.platforms[5])

    def test_partial_form_cannot_gain_a_cap_or_become_a_mage(self):
        r = self.run
        tip = game()
        tip.paste("black", (445, 405, 545, 503))
        plan = r.plan.edit(["unit", "Water Goddess", "--cap", "1"])
        for name in ("Water Goddess", "Explosion Mage"):
            r.reader.line = Mock(side_effect=[name, ""])
            self.assertIsNone(hovered_unit(tip, r.reader, 5, Unit(), plan.unit_rules))
        self.assertEqual(printed_unit("Water Goddess").terrain, "hill")
        self.assertEqual(printed_unit("Explosion Mage (Archdemon)").terrain, "ground")

    def test_walled_city_before_and_after_both_roofs(self):
        root = REPORTS / "hill-mage" / "live"
        if not (root / "team-tip5.png").exists():
            self.skipTest("Private Summer Hunt tooltip and placement captures unavailable")

        def shot(name):
            with Image.open(root / f"{name}.png") as image:
                return image.convert("RGB")

        r = self.run
        r.reader = Reader()
        r.plan = r.plan.edit(["unit", "Water Goddess", "--terrain", "hill"])
        for slot in range(1, 7):
            value = hovered_unit(shot(f"team-tip{slot}"), r.reader, slot, Unit(), r.plan.unit_rules)
            if slot == 4:
                self.assertEqual(value, Unit("Explosion Mage (Archdemon)", "ground"))
            elif slot == 5:
                self.assertEqual(value, Unit("Water Goddess (Holy)", "hill"))
                r.remember_unit(slot, value)
            else:
                self.assertIsNone(value)
        self.assertIsNone(hovered_unit(shot("hill-before"), r.reader, 5, Unit()))
        clean = shot("hill-before")
        r.desktop.capture.return_value = shot("hill-live2")
        points = r.stable_hills(clean, highlighted_sites(clean, shot("hill-live")))
        self.assertEqual(set(points), {normalized((352, 344)), normalized((284, 360))})
        for count in (1, 2):
            preview = shot(f"hill-attempt{count}")
            self.assertEqual(selection_count(preview, r.reader, 5), (count, 4))
            r.platforms[5] = highlighted_sites(shot(f"hill-base{count}"), preview)
            self.assertEqual(r.next_site(5), normalized((284, 360)) if count == 1 else None)
