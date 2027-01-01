"""Keep the live map, team, fight and result boundaries distinct on future reworks."""

from dataclasses import replace
from random import Random
from unittest import TestCase
from unittest.mock import Mock

from PIL import Image, ImageDraw

from aa_cli.config.plan import Plan
from aa_cli.desktop.control import PointerMoved
from aa_cli.desktop.driver import WindowChanged
from aa_cli.modes.dungeon.floor import (
    Floor,
    Preview,
    coins,
    field_floor,
    floor,
    preview,
    prompt,
    ready,
    shrine_offer,
)
from aa_cli.modes.dungeon.grid import tiles
from aa_cli.modes.dungeon.journey import Journey, Room, available, eligible
from aa_cli.modes.dungeon.lineup import apply_changes, prepare
from aa_cli.modes.dungeon.run import enter_room, entry_menu, next_button
from aa_cli.modes.dungeon.team import Candidate, Restrictions
from aa_cli.vision.reading import Reader
from tests.support.events import EventDesktop
from tests.support.files import REPORTS


class RoomPolicy(TestCase):
    def setUp(self):
        self.board = Floor(1, 439)
        self.fight = Preview(self.board, "battle", "fiendcity", "battle", (525, 376))

    def test_priority_does_not_consent_to_a_curse(self):
        plan = Plan().edit(["rooms", "shrine", "rarechest"])
        shrine = Preview(self.board, "shrine", "", "enter", (525, 357))
        cursed = Preview(self.board, "cursed", "alienspaceship", "battle", (525, 376))
        self.assertFalse(eligible(shrine, plan, 0))
        self.assertFalse(eligible(cursed, plan, 0))
        plan = plan.edit(["dungeon-shrines", "on"])
        self.assertTrue(eligible(shrine, plan, None))
        self.assertFalse(eligible(cursed, plan, 0))
        plan = plan.edit(["dungeon-curses", "on"])
        self.assertTrue(eligible(cursed, plan, 0))
        self.assertEqual(Plan.from_commands(plan.commands()), plan)

    def test_free_rooms_do_not_need_a_coin_count(self):
        shop = Preview(self.board, "shop", "", "enter", (525, 357))
        plan = Plan().edit(["dungeon-assisted", "on"])
        self.assertEqual(Plan.from_commands(plan.commands()), plan)
        self.assertFalse(eligible(shop, Plan(), 200))
        for missing in (None, 0):
            self.assertFalse(eligible(shop, plan, missing))
            self.assertTrue(eligible(self.fight, Plan(), missing))
        self.assertTrue(eligible(shop, plan, 200))
        self.assertEqual(available(plan, 200)[0], "shop")
        self.assertEqual(available(Plan(), 200)[0], "hoard")

    def test_retry_needs_the_same_room_and_map_position(self):
        room = Room((365, 284), self.fight)
        self.assertTrue(room.matches(Room((367, 286), self.fight)))
        self.assertFalse(room.matches(Room((401, 284), self.fight)))
        bans = frozenset({"dark"})
        original = replace(self.fight, limits=Restrictions(bans, (1,)))
        retry = replace(self.fight, board=Floor(1, 438), point=(525, 375), limits=Restrictions(bans))
        self.assertTrue(Room(room.point, original).matches(Room(room.point, retry)))
        self.assertFalse(Room(room.point, original).matches(room))
        self.assertFalse(room.matches(Room(room.point, replace(self.fight, stage="hauntedacademy"))))
        self.assertFalse(
            room.matches(
                Room((365, 284), Preview(Floor(2, 439), "battle", "fiendcity", "battle", (525, 376)))
            )
        )

    def test_marked_square_is_separate_from_a_blank_connector_and_tick(self):
        f = Image.new("RGB", (800, 600))
        pen = ImageDraw.Draw(f)
        pen.rectangle((307, 280, 352, 313), outline="white", width=2)
        pen.rectangle((324, 292, 336, 301), fill="lime")
        pen.rectangle((366, 292, 378, 301), fill="orange")
        # Outline thickness and the fitted cell ratio can shift the
        # estimate by one pixel. Exactly one click must be inside the
        # orange icon, with a margin on all four sides.
        (point,) = tiles(f, self.board)
        self.assertAlmostEqual(point[0], 372, delta=2)
        self.assertAlmostEqual(point[1], 297, delta=2)
        self.assertEqual(f.getpixel(point), (255, 165, 0))
        self.assertEqual(tiles(Image.new("RGB", (800, 600)), self.board), ())

    def test_old_profiles_keep_room_order_and_opt_out(self):
        codes = ["rarechest", "shop", "chest", "hoard", "shrine", "relic"]
        plan = Plan.from_commands([["rooms", *codes]])
        self.assertEqual(plan.rooms[: len(codes)], tuple(codes))
        self.assertFalse(plan.dungeon_shrines or plan.dungeon_curses or plan.dungeon_assisted)


class Lineup(TestCase):
    def setUp(self):
        self.team = Mock()
        self.old = Candidate("Shadow Sorcerer (Ritual)", "dark", 100)
        self.new = Candidate("Paradox (Divine Sight)", "water", 100)

    def test_no_bans_never_searches_or_equips(self):
        self.assertEqual(prepare(self.team, Restrictions(), {}, (), Random(1)), ())
        self.assertFalse(self.team.mock_calls)

    def test_one_missing_candidate_prevents_every_swap(self):
        self.team.equipped.return_value = self.old
        self.team.find.return_value = self.new
        room = Restrictions(frozenset(("dark",)), (1, 3))
        with self.assertRaises(ValueError):
            prepare(self.team, room, {}, (), Random(1))
        self.team.replace.assert_not_called()

    def test_restore_only_when_original_is_allowed(self):
        saved = {1: (self.old, self.new)}
        self.team.equipped.return_value = self.new
        self.team.locate.return_value = ((210, 368), self.old)
        room = Restrictions(frozenset(("dark",)))
        self.assertEqual(prepare(self.team, room, saved, (), Random(1)), ())
        restore = prepare(self.team, Restrictions(), saved, (), Random(1))
        self.assertEqual(restore, ((1, self.new, self.old),))
        apply_changes(self.team, restore, saved)
        self.assertFalse(saved)

    def test_partial_failure_undoes_only_the_proved_change(self):
        other = Candidate("Zombie (Risen)", "lightning", 100)
        fire = Candidate("Berserker (Rage)", "fire", 110)
        self.team.equipped.side_effect = [self.old, other, other, self.new]
        self.team.replace.side_effect = [self.new, ValueError("picker timed out"), self.old]
        saved = {}
        with self.assertRaisesRegex(ValueError, "picker timed out"):
            apply_changes(self.team, ((1, self.old, self.new), (3, other, fire)), saved)
        self.team.replace.assert_called_with(1, self.new, self.old)
        self.assertEqual(self.team.replace.call_count, 3)
        self.assertFalse(saved)

    def test_interrupted_input_never_attempts_rollback_into_another_window(self):
        self.team.equipped.return_value = self.old
        for interruption in (WindowChanged("focus", "lost"), PointerMoved(), InterruptedError()):
            with self.subTest(error=type(interruption).__name__):
                self.team.replace.side_effect = interruption
                with self.assertRaises(type(interruption)):
                    apply_changes(self.team, ((1, self.old, self.new),), {})
                self.team.close_picker.assert_not_called()


class PrivateFloorCaptures(TestCase):
    """Run against real player captures locally. Never ship these with the repository."""

    @classmethod
    def setUpClass(cls):
        cls.live = REPORTS / "dungeon-rework" / "live"
        if cls.live.is_dir():
            cls.reader = Reader()

    def load(self, name):
        path = self.live / (name + ".png")
        if not path.is_file():
            self.skipTest("Private Dungeon capture unavailable")
        with Image.open(path) as f:
            return f.convert("RGB")

    def test_locked_cleared_and_available_previews(self):
        for name, expected in (
            ("jan-forge", None),
            ("jan-boss", None),
            ("jan-receipt", None),
            ("jan-select0", "battle"),
            ("jan-select1", "crossroads"),
            ("jan-select2", "shop"),
            ("jan-first-fight", "battle"),
            ("jan-shrine", "shrine"),
            ("ref-cursed", "cursed"),
        ):
            with self.subTest(name=name):
                f = self.load(name)
                board = floor(f, self.reader)
                self.assertEqual(board.number, 1)
                card = preview(f, self.reader, board)
                self.assertEqual(card and card.room, expected)

    def test_repeated_fits_at_different_zooms(self):
        for name, goal, balance in (
            ("jan-full", (351, 297), None),
            ("jan-after-shrine", (393, 297), None),
            ("jan-battle-fit", (366, 284), 200),
            ("jan-fit2", (366, 284), 200),
        ):
            f = self.load(name)
            board = floor(f, self.reader)
            self.assertTrue(any(abs(x - goal[0]) < 6 and abs(y - goal[1]) < 6 for x, y in tiles(f, board)))
            self.assertEqual(coins(f, self.reader, board), balance)

    def test_reworked_start_and_result(self):
        review = self.load("fiend1-battle")
        self.assertTrue(ready(review, self.reader, prompt(review, self.reader)))
        self.assertFalse(preview(review, self.reader, floor(review, self.reader)))
        self.assertEqual(field_floor(self.load("fiend3-vote"), self.reader), 1)
        result = self.load("fiend3-last")
        self.assertFalse(field_floor(result, self.reader))
        self.assertTrue(next_button(result, self.reader))
        self.assertFalse(next_button(self.load("jan-beyond"), self.reader))

    def test_shrine_deal_cannot_be_accepted_from_an_ordinary_preview(self):
        self.assertIsNone(shrine_offer(self.load("jan-shrine"), self.reader))
        deal = shrine_offer(self.load("jan-offer"), self.reader)
        self.assertEqual(deal.treasure, "Ice Lily")
        self.assertTrue(deal.matches(shrine_offer(self.load("jan-deal-hover"), self.reader)))
        self.assertIsNone(shrine_offer(self.load("jan-receipt"), self.reader))

    def replay(self, *names):
        """Feed saved pictures to the normal controller without touching a live desktop."""
        ui = EventDesktop("Dungeon", *map(self.load, names), key_limit=0)
        ui.run.reader = self.reader
        return ui

    def test_unfinished_battle_and_invite_recheck_the_map_without_a_key(self):
        ui = self.replay(
            "jan-ad",
            "fiend1-battle",
            "jan-first-fight",
            "jan-after-shrine",
            "jan-boss",
            "jan-after-shrine",
            "jan-first-fight",
            "fiend1-battle",
            "fiend3-vote",
        )
        enter_room(ui.run, False)
        self.assertTrue(ui.run.prestart)
        self.assertEqual(ui.run.dungeon_floor, 1)
        self.assertEqual(ui.run.dungeon_keys_used, 0)
        self.assertEqual(ui.presses[:2], [(760, 216), (538, 210)])
        self.assertEqual(ui.presses[-2:], [(525, 376), (272, 366)])
        self.assertFalse(any(x == 409 for x, y in ui.presses))

    def test_wide_lobby_accounts_for_new_run_but_never_for_resume(self):
        ui = self.replay("ref-08")
        with self.assertRaisesRegex(ValueError, "key limit"):
            enter_room(ui.run, False)
        self.assertFalse(ui.presses)
        for screen, expected in (("ref-08", 1), ("ref-20", 0)):
            with self.subTest(screen=screen):
                ui = self.replay(
                    screen,
                    "jan-first-fight",
                    "jan-after-shrine",
                    "jan-boss",
                    "jan-after-shrine",
                    "jan-first-fight",
                    "fiend1-battle",
                    "fiend3-vote",
                )
                ui.run.key_limit = expected
                enter_room(ui.run, False)
                self.assertTrue(ui.run.prestart)
                self.assertEqual(ui.presses.count((400, 468)), 1)
                self.assertEqual(ui.run.dungeon_keys_used, expected)

    def test_yellow_resume_cannot_authorize_a_green_key_purchase(self):
        ui = self.replay("ref-20")
        ui.hover.append(self.load("ref-08"))
        with self.assertRaisesRegex(ValueError, "key limit"):
            enter_room(ui.run, False)
        self.assertFalse(ui.presses)
        self.assertFalse(ui.hover)
        # A green background with Resume text is a transition, not consent.
        f = self.load("ref-20")
        f.paste("lime", (351, 436, 449, 444))
        self.assertIsNone(entry_menu(f, self.reader))
        self.assertIsNone(entry_menu(self.load("jan-beyond"), self.reader))

    def test_assisted_pause_resumes_on_a_map_only(self):
        ui = self.replay("df-small1")
        board = floor(ui.current, self.reader)
        card = preview(ui.current, self.reader, board)
        journey = Journey(ui.run, board)
        # A recording already contains the next screen, so never pause
        # for external input. A lingering shop cannot authorize re-entry.
        with self.assertRaisesRegex(ValueError, "No second room click"):
            journey.handoff(card)
        ui.control = ui.run.control
        ui.run.control.pause = Mock()
        ui.run.control.checkpoint = Mock()
        ui.current = self.load("df-shrunken")
        journey.handoff(card)
        ui.control.pause.assert_called_once_with(True)
        ui.control.checkpoint.assert_called_once()
        self.assertFalse(ui.presses)

    def test_resumed_floor_zooms_out_then_verifies_top_priority_preview(self):
        for target, index, expected, command in (
            ("shop", 1, (295, 358), ["dungeon-assisted", "on"]),
            ("boss", 5, (400, 258), ["rooms", "boss"]),
        ):
            with self.subTest(target=target):
                ui = self.replay("df-panel", "df-zc", "df-z1", "df-z2", "df-shrunken", f"df-small{index}")
                ui.run.plan = Plan().edit(command)
                room = Journey(ui.run, floor(ui.current, self.reader)).choose()
                self.assertEqual(room.card.room, target)
                self.assertEqual(ui.presses, [(453, 397)] + [(409, 397)] * 3 + [expected])
                self.assertFalse(ui.following)

    def test_locked_vault_and_locked_forge_never_count_as_an_offer(self):
        for name in ("df-small6", "df-small7"):
            image = self.load(name)
            self.assertIsNone(preview(image, self.reader, floor(image, self.reader)))
        # The muted Forge icon is visible even though its preview is locked.
        for name in ("df-shrunken", "df-fit-end"):
            image = self.load(name)
            points = tiles(image, floor(image, self.reader))
            self.assertIn((225, 334), points)
            self.assertNotIn((225, 358), points)
