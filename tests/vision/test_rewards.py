"""Use both controlled text and a generated 800 × 600 result with the real OCR engine."""

import unittest
from unittest.mock import Mock, patch

from PIL import Image, ImageDraw, ImageFont

from aa_cli.vision.reading import Reader, Word
from aa_cli.vision.rewards import agreed_gains, labeled_gain, sheet_gains
from tests.support.screens import game, word


class ResultCredits(unittest.TestCase):
    def test_explicit_signed_whole_amount_only(self):
        for line, gain in (
            ("Gems: +1,250", ("gems", 1250)),
            ("+1 Gem", ("gems", 1)),
            ("GOLD+15", ("gold", 15)),
            ("+ 999999gold", ("gold", 999999)),
        ):
            self.assertEqual(labeled_gain(line), gain)
        for bad in (
            "Gold 250",
            "-15 Gems",
            "Gems",
            "200",
            "+350",
            "+3 XP",
            "Gems +0",
            "+01 Gems",
            "Gems +1,15",
            "Wallet Gems +20",
            "Gold +2.5",
            "+1000000 gold",
            "+150 Gems x2",
            "Gem +1O",
            "Gold +300K",
            "Buy +100 Gems",
            "+100 coins",
        ):
            self.assertIsNone(labeled_gain(bad), bad)

    def test_only_unique_nearby_boxes_on_a_confirmed_panel(self):
        frame, reader = game(), Mock()
        with patch("aa_cli.vision.rewards.result_sheet", return_value=None) as sheet:
            self.assertEqual(sheet_gains(frame, reader), (None, {}))
            reader.assert_not_called()
            sheet.return_value = "Victory"
            reader.return_value = [
                Word("Gems", 0.25, 0.25, (0.15, 0.21, 0.35, 0.29)),
                Word("+125", 0.5, 0.25, (0.40, 0.21, 0.60, 0.29)),
                word("+10 Gold", 0.4, 0.6),
                word("+30 Gold", 0.4, 0.82),
            ]
            self.assertEqual(sheet_gains(frame, reader)[1], {"gems": (125, (0.25, 0.25))})
            reader.return_value.insert(0, Word("Wallet", 0.07, 0.25, (0.01, 0.21, 0.13, 0.29)))
            self.assertEqual(sheet_gains(frame, reader)[1], {})
            reader.return_value = [
                Word("+35", 0.2, 0.2, (0.1, 0.15, 0.3, 0.25)),
                Word("gold", 0.45, 0.43, (0.31, 0.4, 0.56, 0.5)),
            ]
            self.assertEqual(sheet_gains(frame, reader)[1], {})

    def test_panel_title_movement_and_count_must_agree(self):
        first = ("Victory", {"gems": (35, (0.3, 0.5))})
        for second in (
            ("Defeat", first[1]),
            (None, {}),
            ("Victory", {"gold": (35, (0.3, 0.5))}),
            ("Victory", {"gems": (36, (0.3, 0.5))}),
            ("Victory", {"gems": (35, (0.6, 0.5))}),
        ):
            self.assertEqual(agreed_gains(first, second), {})
        self.assertEqual(agreed_gains(first, ("Victory", {"gems": (35, (0.32, 0.51))})), {"gems": 35})

    def test_generated_result_with_real_reader_rejects_wallet_and_unsigned_balance(self):
        try:
            ImageFont.truetype("arialbd.ttf", 24)
        except OSError:
            self.skipTest("The generated desktop sample uses Windows Arial Bold.")
        reader = Reader()

        def sheet(first, second):
            frame = Image.new("RGB", (800, 600), "#111111")
            draw = ImageDraw.Draw(frame)
            for point, text, size in (
                ((320, 185), "Victory", 48),
                ((321, 309), "Waves Completed 15", 24),
                ((327, 246), first, 30),
                ((327, 352), second, 30),
            ):
                draw.text(
                    point, text, anchor="mm", font=ImageFont.truetype("arialbd.ttf", size), fill="white"
                )
            return sheet_gains(frame, reader)

        before = sheet("Gems +1,240", "+10 Gold")
        after = sheet("Gems +1,240", "+10 Gold")
        self.assertEqual(agreed_gains(before, after), {"gems": 1240, "gold": 10})
        self.assertEqual(sheet("Wallet Gems +75", "Gold 500"), ("Victory", {}))
