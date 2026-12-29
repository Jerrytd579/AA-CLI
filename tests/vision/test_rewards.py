"""Use both controlled text and a generated 800 × 600 result with the real OCR engine."""

import unittest
from unittest.mock import Mock, patch

from PIL import Image, ImageDraw, ImageFont

from aa_cli.vision.reading import Reader, Word
from aa_cli.vision.rewards import agreed_gains, labeled_gain, sheet_gains
from tests.support.events import EventReader, gem_result
from tests.support.files import REPORTS, gameplay_image
from tests.support.screens import game, word


class ResultCredits(unittest.TestCase):
    def test_replay_clips_the_lower_icon_edge_but_cannot_create_a_purchase_or_pearl(self):
        from aa_cli.desktop.viewport import analysis_frame

        reader = EventReader()
        frame = gem_result("+21", wave=7, button=None)
        frame.info["labels"].update(
            {
                (142, 104, 307, 137): "Return to Lobby",
                (349, 101, 450, 139): "Replay",
            }
        )
        frame.paste("#4df300", (140, 99, 307, 141))
        frame.paste("#ffdf00", (314, 99, 485, 141))
        original = sheet_gains(frame, reader)
        for size in ((800, 600), (960, 720), (1280, 960), (1600, 1200)):
            with self.subTest(size=size):
                second = analysis_frame(frame.resize(size))
                self.assertEqual(agreed_gains(original, sheet_gains(second, reader)), {"gems": 21})
                second.paste("#ff9bea", (198, 83, 222, 98))  # Pink Summer pearl
                self.assertFalse(agreed_gains(original, sheet_gains(second, reader)))
        frame.info["labels"][(349, 101, 450, 139)] = "Buy"
        self.assertFalse(sheet_gains(frame, reader)[1])

    def test_number_wave_room_and_button_must_stay_identical(self):
        reader = EventReader()

        def read(frame):
            return sheet_gains(frame, reader, mansion=True)

        first = read(gem_result("+1,250", room=4))
        self.assertEqual(agreed_gains(first, read(gem_result("+1,250", room=4))), {"gems": 1250})
        for frame in (
            gem_result("+1,200", room=4),
            gem_result("+1,250", room=5),
            gem_result("+1,250", room=4, wave=16),
            gem_result("+1,250", room=4, button="Retry"),
            gem_result("+1,250", room=4, button=None),
        ):
            self.assertEqual(agreed_gains(first, read(frame)), {})

    def test_gem_icon_and_positive_number_require_a_supported_result(self):
        reader = EventReader()
        for text in ("", "150", "+0", "Gold +150", "Wallet +150", "+15O", "+1.5", "-150"):
            self.assertFalse(sheet_gains(gem_result(text), reader, mansion=True)[1], text)
        for box in ((188, 19, 600, 49), (406, 102, 570, 139), (230, 103, 395, 141), (149, 52, 258, 81)):
            frame = gem_result()
            del frame.info["labels"][box]
            self.assertFalse(sheet_gains(frame, reader, mansion=True)[1], box)
        for color in ("pink", "white", "cyan", "#213045"):
            frame = gem_result()
            frame.paste(color, (198, 83, 222, 98))
            self.assertFalse(sheet_gains(frame, reader, mansion=True)[1], color)
        self.assertFalse(sheet_gains(gem_result(), reader)[1])

    def test_result_sheet_cannot_double_count_or_override_another_amount(self):
        reader = EventReader()
        frame = gem_result("+21", button=None)
        with (
            patch("aa_cli.vision.rewards.result_sheet", return_value="Defeat"),
            patch("aa_cli.vision.rewards.labeled_lines") as lines,
        ):
            for amount in (21, 24):
                lines.side_effect = lambda f, r, amount=amount: {
                    "gems": [(amount, (0.2, 0.5))],
                    "gold": [(40, (0.68, 0.5))],
                }
                received = agreed_gains(sheet_gains(frame, reader), sheet_gains(frame.copy(), reader))
                self.assertEqual(received, {"gems": 21, "gold": 40} if amount == 21 else {"gold": 40})

    def test_recorded_ant_kingdom_sheet_and_replay_rows(self):
        reader = Reader()
        for earlier, later in (
            ("1798256817197070100", "1798256818711781700"),
            ("1798256821771772700", "1798256823316057100"),
        ):
            with (
                gameplay_image(REPORTS / f"ant47-{earlier}.png") as first,
                gameplay_image(REPORTS / f"ant47-{later}.png") as second,
            ):
                self.assertEqual(
                    agreed_gains(sheet_gains(first, reader), sheet_gains(second, reader)), {"gems": 21}
                )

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
