"""Room bans, inventory lookup and saved priorities are independent inputs."""

from pathlib import Path
from random import Random
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock

from aa_cli.config.plan import Plan
from aa_cli.config.profiles import profiles, save_profile
from aa_cli.config.reserves import ELEMENTS, Reserve
from aa_cli.gui.model import Order
from aa_cli.modes.dungeon.team import Candidate, Restrictions, plan_swaps


class TeamTest(TestCase):
    def setUp(self):
        self.room = Restrictions(frozenset({"dark", "lightning"}), (1, 3))

    def test_profiles_keep_order_switch_and_element_hints(self):
        plan = Plan().edit(["reserves", "Wind=Windsong", "Dark Mage", "storm=Zombie (Risen)"])
        plan = plan.edit(["dungeon-swaps", "off"])
        self.assertEqual(plan.reserves[2].element, "lightning")
        self.assertFalse(plan.dungeon_swaps)
        self.assertEqual(plan, Plan.from_commands(plan.commands()))
        self.assertEqual(Order.from_plan(plan).plan(plan), plan)
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "teams.json"
            save_profile(path, "Dungeon", plan, [""] * 6)
            self.assertEqual(profiles(path)["Dungeon"][0], plan)
        self.assertEqual(plan.edit(["reserves", "reset"]).reserves, ())
        self.assertEqual(Plan().commands(), [])
        self.assertTrue(Plan.from_commands([]).dungeon_swaps)

    def test_invalid_plan_does_not_fall_back_silently(self):
        for tokens in (
            [],
            ["=A"],
            ["wind="],
            ["fake=Hero"],
            ["Windsong", "wind=Wind Song"],
            ["unknown"],
            ["a\nb"],
            ["dark=Hero", "reset"],
        ):
            with self.subTest(tokens=tokens), self.assertRaises(ValueError):
                Plan().edit(["reserves", *tokens])

    def test_named_choices_win_with_filtered_random_fallback(self):
        requests = []

        def find(request):
            requests.append(request)
            if request.name == "Dark Mage":
                return Candidate(request.name, "lightning", 100)
            if request.name == "Missing":
                return None
            return Candidate(request.name or request.element.title(), request.element, 90)

        prefs = (
            Plan()
            .edit(["reserves", "dark=Shadow", "Dark Mage", "Missing", "wind=Windsong", "wind=Elfy"])
            .reserves
        )
        result = plan_swaps(self.room, prefs, find, rng=Random(123))
        self.assertEqual([s for s, _ in result], [1, 3])
        self.assertEqual(result[0][1].name, "Windsong")
        self.assertNotIn(result[1][1].element, ("wind", "dark", "lightning"))
        self.assertEqual([r.name for r in requests], ["Dark Mage", "Missing", "Windsong", ""])

    def test_two_distinct_draws_exclude_both_bans(self):
        draws = set()

        def lookup(request):
            return Candidate(request.element.title(), request.element, 80)

        for seed in range(24):
            choices = plan_swaps(self.room, (), lookup, rng=Random(seed))
            pair = tuple(unit.element for _, unit in choices)
            self.assertEqual(len(set(pair)), 2)
            self.assertTrue(set(pair) <= set(ELEMENTS) - self.room.banned)
            draws.add(pair)
        self.assertGreater(len(draws), 2)

    def test_room_changes_only_crossed_slots(self):
        find = Mock(return_value=Candidate("Windsong", "wind", 100))
        self.assertEqual(plan_swaps(Restrictions(self.room.banned), (), find, rng=Random()), ())
        find.assert_not_called()
        result = plan_swaps(
            Restrictions(self.room.banned, (3,)), (Reserve("Windsong"),), find, rng=Random()
        )
        self.assertEqual([s for s, _ in result], [3])
        find.assert_called_once()

    def test_missing_or_suspicious_data_never_returns_a_partial_plan(self):
        find = Mock(return_value=Candidate("Windsong", "wind", 100))
        for room in (
            self.room,
            Restrictions(frozenset({"unknown"}), (2,)),
            Restrictions(frozenset(), (1,)),
            Restrictions(self.room.banned, (0,)),
            Restrictions(self.room.banned, (2, 2)),
        ):
            with self.subTest(room=room), self.assertRaisesRegex(ValueError, "unchanged"):
                plan_swaps(room, (), find, rng=Random())
