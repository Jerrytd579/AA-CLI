"""Named rules follow recognized cards, while the player retains slot and group control."""

import threading
import unittest

from aa_cli.config.commands import words
from aa_cli.config.plan import Plan
from aa_cli.gameplay.direct import upgrade_groups
from aa_cli.gameplay.live import Run
from aa_cli.gameplay.squad import Unit
from aa_cli.vision.field import Card


class UnitRules(unittest.TestCase):
    def setUp(self):
        self.run = Run(None, "Summer Hunt", threading.Event())
        self.run.initial = [Card.from_slot(i, None) for i in (1, 3, 4, 6)]
        self.run.plan = Plan().edit(words("unit Bulby --cap 2 --place 1 --upgrade 2"))
        for slot, name in ((1, "Windsong"), (3, "C.E.O."), (4, "Bulby"), (6, "Shadow Sorcerer (Ritual)")):
            self.run.remember_unit(slot, Unit(name))

    def test_slot_changes_and_partial_detection(self):
        r = self.run
        self.assertEqual(r.remaining_slots(), [4, 1, 3, 6])
        r.placed[4] = 2
        self.assertNotIn(4, r.remaining_slots())
        r.units[4] = Unit()
        self.assertEqual(r.remaining_slots(), [1, 3, 4, 6])
        r.remember_unit(6, Unit("Bulby (Shiny)"))
        self.assertEqual(r.remaining_slots(), [6, 1, 3, 4])
        self.assertEqual(r.plan.for_team(r.units).upgrades, (1, 6, 3, 4))
        self.assertFalse(r.plan.placement)
        self.assertFalse(r.plan.upgrades)

    def test_explicit_slot_exclusion_and_lower_cap_win(self):
        r = self.run
        r.plan = r.plan.edit(words("place 1 3 6"))
        self.assertEqual(r.remaining_slots(), [1, 3, 6])
        r.plan = r.plan.edit(words("place 3 4:1 6"))
        self.assertEqual(r.plan.copy_limit(4, r.units), 1)
        r.placed[4] = 1
        self.assertEqual(r.remaining_slots(), [3, 6])
        r.plan = r.plan.edit(words("place 2"))
        with self.assertRaisesRegex(ValueError, "No detected"):
            r.remaining_slots()

    def test_groups_outrank_unit_position(self):
        r = self.run
        r.plan = r.plan.edit(words("unit Windsong --upgrade 1")).edit(words("unit CEO --upgrade 6"))
        effective = r.plan.for_team(r.units)
        self.assertEqual(upgrade_groups(r.units, effective), ({3, 4}, {1}))
        self.assertLess(effective.rank(4), effective.rank(3))
        self.assertEqual(effective.upgrades, (1, 4, 6, 3))

    def test_full_hotbar_name_only_and_terrain_hint_can_be_corrected(self):
        r = self.run
        r.plan = r.plan.edit(words("unit Carrot (Ultra) --terrain hill --cap 1"))
        r.remember_unit(3, Unit("Carrot"))
        r.units[3].panel_name = "Carrot (Ultra)"
        self.assertIsNone(r.plan.rule(r.units[3]))
        r.remember_unit(3, Unit("Carrot (Ultra) (Skin)"))
        self.assertEqual(r.units[3].terrain, "hill")
        r.units[3].terrain = "ground"
        r.remaining_slots()
        self.assertEqual(r.units[3].terrain, "ground")

    def test_base_terrain_is_inherited_but_limits_and_order_need_the_full_name(self):
        r = self.run
        r.plan = r.plan.edit(words("unit Water Goddess --terrain hill --cap 1 --upgrade 1"))
        r.remember_unit(3, Unit("Water Goddess (Holy)", "ground"))
        self.assertEqual(r.units[3].terrain, "hill")
        self.assertIsNone(r.plan.rule(r.units[3]))
        self.assertFalse(r.plan.copy_limit(3, r.units))
        r.plan = r.plan.edit(words("unit Water Goddess (Holy) --terrain hybrid --cap 3"))
        r.remember_unit(3, Unit("Water Goddess (Holy) (Shiny)"))
        self.assertEqual(r.units[3].terrain, "hybrid")
        self.assertEqual(r.plan.copy_limit(3, r.units), 3)
        r.remember_unit(3, Unit("Water Goddess II (Holy)"))
        self.assertEqual(r.units[3].terrain, "unknown")

    def test_stable_rank_collisions_and_profile_round_trip(self):
        r = self.run
        r.plan = r.plan.edit(words("unit CEO --place 1 --cap 1"))
        self.assertEqual(r.remaining_slots(), [3, 4, 1, 6])
        self.assertEqual(Plan.from_commands(r.plan.commands()), r.plan)
        updated = r.plan.edit(words("unit C.E.O. --cap 3"))
        self.assertEqual(len(updated.unit_rules), 2)
        self.assertEqual(updated.copy_limit(3, r.units), 3)
        self.assertEqual(updated.edit(words("unit remove CEO")).unit_rules, r.plan.unit_rules[:1])
        self.assertFalse(updated.edit(words("unit reset")).unit_rules)

    def test_reject_bad_data_with_no_mutation(self):
        for line in (
            "unit --cap 3",
            "unit unknown --cap 1",
            "unit CEO --terrain any",
            "unit CEO --place 7",
            "unit CEO --cap 2 --cap 3",
            "unit CEO --upgrade -1",
            "unit CEO --cap 0",
            "unit remove Other",
        ):
            with self.subTest(line=line), self.assertRaises(ValueError):
                self.run.plan.edit(words(line))
        with self.assertRaises(ValueError):
            Plan.from_commands(self.run.plan.commands() * 2)
        self.assertEqual(len(self.run.plan.unit_rules), 1)
