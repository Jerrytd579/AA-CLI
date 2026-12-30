"""Keep proposed prices separate from verified Dungeon spending."""

import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from aa_cli.config.fixed import normalized
from aa_cli.modes.dungeon.rooms import same_choice
from aa_cli.modes.dungeon.shop import Purchase, check_exit, is_purchase
from aa_cli.vision.reading import FrameReader, Word
from tests.support.screens import game


class DungeonShop(unittest.TestCase):
    def test_share_one_menu_but_never_a_hover_or_changed_price(self):
        """A scaled crop can be rebuilt. Its text lasts only until the pointer moves."""
        frame = game()
        model = Mock()
        model.line.side_effect = ["30", "50", "60", "90"]
        first = FrameReader(frame, model)
        box = (538, 217, 570, 237)
        self.assertEqual(first.line(frame, box), "30")
        self.assertEqual(first.line(frame, box), "30")
        self.assertEqual(first.line(frame, box, 0.94), "50")
        for _ in range(2):
            scaled = frame.crop(box).resize((128, 80))
            self.assertEqual(first.line(scaled, (0, 0, 128, 80), 0.60), "60")
        hover = frame.copy()
        self.assertEqual(FrameReader(hover, model).line(hover, box), "90")
        self.assertEqual(model.line.call_count, 4)

    def setUp(self):
        self.frame = object()
        self.choice = ("shop100", normalized((583, 227)))
        self.run = SimpleNamespace(
            dungeon_spent=250,
            dungeon_purchases=1,
            note=Mock(),
            wait=Mock(),
            desktop=Mock(),
            reader=Mock(),
        )
        self.run.reader.line.return_value = "Shop"

    def test_hover_rejects_a_changed_price_or_balance(self):
        with patch("aa_cli.modes.dungeon.shop.coin_amount", side_effect=[1300, 500]) as read:
            offer = Purchase.read(self.frame, self.run.reader, self.choice)
        self.assertEqual(read.call_args.args[-1], (538, 217, 570, 237))
        for readings, allowed in (([1300, 500], True), ([1300, 600], False), ([1200], False)):
            with self.subTest(readings=readings):
                with patch("aa_cli.modes.dungeon.shop.coin_amount", side_effect=readings):
                    self.assertEqual(offer.unchanged(self.frame, self.run.reader), allowed)

    def test_unreadable_or_unaffordable_offer_cannot_be_accepted(self):
        for amounts in ([None, 500], [700, None], [300, 500], [700, 0]):
            with self.subTest(amounts=amounts):
                with patch("aa_cli.modes.dungeon.shop.coin_amount", side_effect=amounts):
                    self.assertIsNone(Purchase.read(self.frame, self.run.reader, self.choice))

    def test_only_a_verified_debit_advances_the_budget_and_retires_a_row(self):
        skipped = set()
        offer = Purchase(1300, 500, (538, 217, 570, 237))
        with patch("aa_cli.modes.dungeon.shop.coin_amount", return_value=1300):
            with self.assertRaisesRegex(ValueError, "unconfirmed"):
                offer.confirm(self.run, skipped)
        self.assertEqual((self.run.dungeon_spent, self.run.dungeon_purchases), (250, 1))
        self.assertFalse(skipped)
        with patch("aa_cli.modes.dungeon.shop.coin_amount", side_effect=[None, 1300, 800]):
            offer.confirm(self.run, skipped)
        self.assertEqual((self.run.dungeon_spent, self.run.dungeon_purchases), (750, 2))
        # The first row was bought. Items below it slide up, hiding the last row.
        self.assertEqual(skipped, {335})

    def test_hoard_uses_its_own_currency_and_does_not_remove_a_coin_row(self):
        def labels(balance):
            return [Word("Dungeon Shop", 0.5, 0.2), Word(f"Hoard {balance}", 0.5, 0.4)]

        self.run.reader.side_effect = [labels(30), labels(30), labels(20)]
        choice = ("buy 10 hoard", (0.5, 0.5))
        self.assertTrue(is_purchase(choice[0]))
        self.assertFalse(is_purchase("usekey"))
        offer = Purchase.read(self.frame, self.run.reader, choice)
        self.assertTrue(offer.unchanged(self.frame, self.run.reader))
        skipped = set()
        offer.confirm(self.run, skipped)
        self.assertEqual(self.run.dungeon_spent, 260)
        self.assertFalse(skipped)

    def test_uncertain_shop_waits_then_stays_open_without_a_purchase(self):
        with (
            patch("aa_cli.modes.dungeon.shop.offer_visible", return_value=True),
            patch("aa_cli.modes.dungeon.shop.coin_amount", return_value=None),
        ):
            for checks in range(2):
                self.assertEqual(
                    check_exit(self.frame, self.run.reader, set(), checks, self.run.note),
                    (False, checks + 1),
                )
            with self.assertRaisesRegex(ValueError, "left open"):
                check_exit(self.frame, self.run.reader, set(), 2, self.run.note)

    def test_changed_room_or_offer_is_rejected_at_the_pointer(self):
        other = ("shop100", normalized((583, 281)))
        self.assertFalse(same_choice(self.frame, self.run.reader, self.choice, other))
        with patch("aa_cli.modes.dungeon.rooms.active_card", return_value=True):
            self.assertFalse(
                same_choice(self.frame, self.run.reader, ("chest", (0.4, 0.5)), ("chest", (0.6, 0.5)))
            )
            self.assertTrue(
                same_choice(self.frame, self.run.reader, ("chest", (0.4, 0.5)), ("chest", (0.4, 0.5)))
            )

    def test_empty_prices_and_balance_do_not_imply_sold_out(self):
        with (
            patch("aa_cli.modes.dungeon.shop.offer_visible", return_value=False),
            patch("aa_cli.modes.dungeon.shop.coin_amount", return_value=None),
        ):
            self.assertFalse(check_exit(self.frame, self.run.reader, set(), 0, self.run.note)[0])
            self.assertFalse(
                check_exit(self.frame, self.run.reader, set(), 0, self.run.note, hover=True)[0]
            )

    def test_sold_out_shop_on_restart_requires_a_blank_shelf_even_at_hover(self):
        frame = game()
        frame.paste("#15121e", (380, 201, 600, 370))
        with patch("aa_cli.modes.dungeon.shop.coin_amount", return_value=492):
            for hover in (False, True):
                self.assertTrue(check_exit(frame, self.run.reader, set(), 0, self.run.note, hover=hover)[0])
            # The icon has arrived but the orange price has not settled.
            frame.paste("white", (388, 205, 415, 243))
            for hover in (False, True):
                self.assertFalse(
                    check_exit(frame, self.run.reader, set(), 0, self.run.note, hover=hover)[0]
                )

    def test_menu_alignment_before_reading_tiny_prices(self):
        from aa_cli.modes.dungeon.rooms import continue_aligned

        for top, ready in ((389, True), (390, True), (394, False), (399, False), (383, False)):
            frame = game()
            frame.paste("lime", (419, top, 571, top + 37))
            self.assertEqual(continue_aligned(frame), ready)
