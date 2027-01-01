"""Check how the opening hotbar and a later, clearer screen update the same slots."""

import unittest
from threading import Event
from unittest.mock import Mock, call

from aa_cli.gameplay.live import Run
from aa_cli.gameplay.roster import opening_unit, printed_unit, priority_unit
from aa_cli.gameplay.squad import Unit, currency_slots, identify, is_income_unit
from aa_cli.vision.field import Card
from tests.support.screens import Lines, game


class RosterTests(unittest.TestCase):
    def setUp(self):
        self.run = Run(None, "Snowy Town Infinite", Event())
        self.run.frame = game()
        self.run.desktop = Mock()
        self.run.reader = Lines()
        self.run.reader.line = Mock()

    def test_opening_keeps_empty_slots_and_reads_only_unidentified_portraits(self):
        run = self.run
        run.initial = [Card.from_slot(slot, None) for slot in (1, 4, 6)]
        run.reader.line.side_effect = ["Wind Song", "CEO"]
        self.assertTrue(run.quick_team({"slot1": {"label": "Zombie"}, "slot4": {"label": "unknown"}}))
        self.assertEqual(list(run.units), [1, 4, 6])
        self.assertEqual(run.units[1].name, "Zombie")
        self.assertEqual(run.units[4].rotation, "magic")
        self.assertEqual(currency_slots(run.units), {6})
        self.assertEqual(
            run.reader.line.call_args_list,
            [call(run.frame, (406, 559, 461, 571), 0.83), call(run.frame, (534, 559, 589, 571), 0.83)],
        )

    def test_sylph_needs_the_evolution_on_one_card(self):
        r = self.run
        for title in ("Elfy (Sylph)", "Elfy Sylph", "Elfy (Sylph) (Shiny)"):
            unit = printed_unit(title)
            self.assertEqual((unit.rotation, unit.terrain, unit.support), ("elfy", "hybrid", "magic"))
        for title in ("Elfy", "Elfy (Shiny)", "Sylph", "Elfy (Spirit)", "Elfysylph2"):
            self.assertIsNone(printed_unit(title).rotation)
        r.reader.line.side_effect = ["Elfy", "Elfy", "(Sylph)"]
        self.assertEqual(opening_unit(r.frame, r.reader, 4, "").rotation, "elfy")
        r.reader.line.side_effect = ["(Sylph)", "Elfy", "(Sylph)"]
        self.assertEqual(priority_unit(r.frame, r.reader, 4, allow_ritual=False).rotation, "elfy")
        r.reader.line.side_effect = ["Elfy", "Elfy", ""]
        self.assertEqual(opening_unit(r.frame, r.reader, 4, ""), Unit("Elfy", "hybrid"))
        hover = [Mock(text="Name: Elfy", y=0.2), Mock(text="(Sylph)", y=0.3)]
        self.assertEqual(identify(hover).rotation, "elfy")
        self.assertIsNone(identify(hover[:1]).rotation)

    def test_priority_recheck_uses_the_same_strip_for_an_uncertain_card(self):
        run = self.run
        run.units[4] = Unit()
        run.deferred.add(4)
        run.placed[4] = 1
        run.reader.line.return_value = "C.E.O."
        run.refresh_priority_unit(4, run.frame)
        run.reader.line.assert_called_once_with(run.frame, (406, 559, 461, 571), 0.78)
        self.assertNotIn(4, run.deferred)
        self.assertEqual(currency_slots(run.units), {4})

    def test_known_income_name_is_not_replaced_by_an_overlapping_title(self):
        for name in ("CEO", "C.E.O.", "Bulby"):
            with self.subTest(name=name):
                self.run.units[1] = Unit(name)
                self.run.reader.line.return_value = "Windsong"
                self.run.refresh_priority_unit(1, self.run.frame)
                self.run.reader.line.assert_not_called()
                self.assertEqual(self.run.units[1].name, name)
        for text in ("", "CEO clone", "Bulby 2", "Commander"):
            self.assertFalse(is_income_unit(text))

    def test_unknown_first_crop_can_be_recovered_by_a_shorter_strip(self):
        # The second call checks the top line for Shadow Sorcerer. A third
        # read starts farther to the right to avoid a badge over the name.
        self.run.reader.line.side_effect = ["?", "", "Bulby"]
        recovered = opening_unit(self.run.frame, self.run.reader, 1, "")
        self.assertEqual(recovered.name, "Bulby")
        self.assertEqual(self.run.reader.line.call_args.args[1], (220, 559, 269, 572))

    def test_short_name_needs_two_consistent_inner_readings(self):
        r = self.run
        for wide, inner, second, expected in (
            ("yFishi", "Fishi", "Fishi", "Fishi"),
            ("aFishi", "Fishi", "Fishi", "Fishi"),
            ("yFishi", "Fishi", "Ishi", "yFishi"),
            ("yFishi", "Ishi", "Fishi", "yFishi"),
            ("YFishi", "Fishi", "Fishi", "YFishi"),
            ("Fishi", "Ishi", "Ishi", "Fishi"),
        ):
            with self.subTest(wide=wide, inner=inner, second=second):
                labels = {
                    (278, 559, 333, 571): wide,
                    (284, 559, 333, 572): inner,
                    (280, 560, 332, 571): second,
                }
                r.reader.line.side_effect = lambda f, box, score: labels.get(box, "")
                self.assertEqual(opening_unit(r.frame, r.reader, 2, "").name, expected)
