"""A card label is a hint. Several independent reads must agree before a correction."""

import threading
import unittest
from unittest.mock import Mock, patch

from PIL import Image

from aa_cli.gameplay.direct import panel_rotation, same_unit, upgrade
from aa_cli.gameplay.live import Run
from aa_cli.gameplay.roster import corroborated_title, printed_unit
from aa_cli.gameplay.squad import Tower, Unit
from aa_cli.vision.text import key


class CardReader:
    """Return the card's own name separately from the selected unit panel."""

    def __init__(self, card, title):
        self.card = card
        self.title = title

    def line(self, frame, rect, threshold):
        return self.card if rect[1] >= 550 else self.title


class IdentityRecovery(unittest.TestCase):
    def setUp(self):
        r = self.run_game = Run(None, "Summer Hunt", threading.Event())
        r.phase = "abilities"
        r.visual_mode = True
        r.placement_pass_done = lambda: True
        r.units = {2: Unit("Dlyssia (Abysal)", "ground")}
        self.copy = Tower(2, (0.43, 0.50))
        r.manager.towers = [self.copy]
        r.reader = CardReader(r.units[2].name, "Elyssia (Abyssal)")
        r.desktop = Mock()
        r.frame = Image.new("RGB", (800, 600))

    def test_correct_once_then_require_another_panel(self):
        self.check_reopen("Dlyssia (Abysal)", "Elyssia (Abyssal)")

    def check_reopen(self, original, corrected):
        """Three different selections may correct a name, never authorize spending."""
        r = self.run_game
        with (
            patch("aa_cli.gameplay.direct.select_panel", return_value=r.frame),
            patch("aa_cli.gameplay.direct.close_selected"),
            patch("aa_cli.gameplay.direct.service_ballot", return_value=False),
            patch("aa_cli.gameplay.direct.upgrade_ready", return_value=False),
            patch("aa_cli.gameplay.direct.maximum", return_value=True) as maximum,
        ):
            for probe in ((0, 0), (0, 0), (0, 5)):
                self.copy.selected_probe = probe
                upgrade(r, self.copy)
            self.assertEqual(r.units[2].name, original)
            self.copy.selected_probe = (5, 0)
            upgrade(r, self.copy)
            self.assertEqual(r.units[2], Unit(corrected, "ground"))
            self.assertEqual(r.metrics["identity_corrections"], 1)
            self.assertFalse(self.copy.maxed)
            maximum.assert_not_called()
            r.desktop.confirmed_click.assert_not_called()
            upgrade(r, self.copy)
            self.assertTrue(self.copy.maxed)

    def test_wrong_panel_ambiguous_team_or_different_form_cannot_teach_a_name(self):
        r = self.run_game
        for original, title in (
            ("Lombio(Rison)", "Zombie (Risen)"),
            ("Zombig(Rison)", "Zombie (Risen)"),
            ("Zombio(Risep)", "Zombie (Risen)"),
            ("Dark Mago", "Dark Mage"),
        ):
            r.units[2] = Unit(original)
            r.reader.card = original if "Zombie" in title else title
            self.assertTrue(corroborated_title(r, 2, r.frame, title))
            r.units[3] = Unit(title)
            self.assertFalse(corroborated_title(r, 2, r.frame, title))
            del r.units[3]
            r.reader.card = "Other"
            self.assertFalse(corroborated_title(r, 2, r.frame, title))
        for original, title in (
            ("Windsong", "Elfy"),
            ("Elfy", "Elfy (Sylph)"),
            ("Shadow Sorcerer", "Shadow Sorcerer (Ritual)"),
            ("C.E.O.", "Windsong"),
            ("Abyssal Eel", "Abyssal Jelly"),
        ):
            r.units[2] = Unit(original)
            r.reader.card = title
            self.assertFalse(corroborated_title(r, 2, r.frame, title))

    def test_support_readers_agree_at_all_three_stages(self):
        for label, family, name in (
            ("Commander(Erwin)", "physical", "commander"),
            ("Erwin (Commander)", "physical", "erwin"),
            ("WindsongShiny", "magic", "windsong"),
            ("Elfy (Sylph) (Shiny)", "elfy", "elfysylph"),
        ):
            self.assertEqual(printed_unit(label).rotation, family)
            self.assertEqual(Unit(label).rotation, family)
            self.assertEqual(panel_rotation(label), family)
            self.assertTrue(same_unit(name, key(label)))
        self.assertFalse(same_unit("windsong", "elfysylph"))
        self.assertFalse(same_unit("elfy", "elfysylph"))
        self.assertIsNone(panel_rotation("Commander (Other)"))

    def test_short_title_needs_its_own_card_and_a_fresh_selection(self):
        r = self.run_game
        r.units[2] = Unit("yFishi", "ground")
        r.reader = CardReader("Fishi", "Fishi")
        self.assertFalse(same_unit("yfishi", "fishi"))
        self.assertFalse(corroborated_title(r, 2, r.frame, "Fisho"))
        r.units[1] = Unit("Fishi")
        self.assertFalse(corroborated_title(r, 2, r.frame, "Fishi"))
        del r.units[1]
        self.check_reopen("yFishi", "Fishi")
