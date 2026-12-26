"""Compact match HUD, slot boundaries, ambiguity and fallback lane evidence."""

import threading
import unittest
from unittest.mock import MagicMock

import numpy as np
from PIL import Image, ImageDraw

from aa_cli.vision.board import detect_board, enemy_lane
from aa_cli.vision.field import HudPending, MatchOver, Word
from aa_cli.gameplay.live import Run

# Small synthetic numbers with independent raster variations. No player image.
DIGITS = {
    "0": ["0443", "4434", "4304", "4434", "0443"],
    "1": ["044", "444", "044", "044", "044"],
    "2": ["2444", "4444", "2244", "3443", "4444"],
    "4": ["1414", "4414", "4444", "0124", "0014"],
    "5": ["4444", "4442", "3444", "4444", "3440"],
    "8": ["3444", "4444", "4444", "4444", "1442"],
    "¥": ["44044", "14441", "14441", "01410", "14441"],
}


def compact(costs, shifts=(0, 0)):
    frame = Image.new("RGB", (800, 600), "#103561")
    draw = ImageDraw.Draw(frame)
    for slot, cost in enumerate(costs):
        if cost is None:
            continue
        x, y = 260 + 64 * slot + shifts[0], 552 + shifts[1]
        draw.rectangle((x - 39, 520, x - 26, 525), fill="white")
        draw.rectangle((x - 26, 562, x, 567), fill="white")
        draw.rectangle((x - 32, y - 1, x + 6, y + 5), fill="#272422")
        if cost == "?":
            continue
        for ch in "¥" + str(cost)[::-1]:
            if ch != "¥":
                x -= len(DIGITS[ch][0])
            for j, row in enumerate(DIGITS[ch]):
                for i, val in enumerate(row):
                    light = 85 + int(val) * 40
                    draw.point((x + i, y + j), (light, light, 15))
            if ch == "¥":
                x -= 2
    return frame


class CompactMatch(unittest.TestCase):
    def setUp(self):
        self.run = Run(None, "Planet Greenie Infinite", threading.Event(), "preview")
        self.run.words = [Word("Wave4", 0.24, 0.11), Word("7650Y", 0.51, 0.83), Word("115", 0.51, 0.97)]
        self.run.reader = MagicMock(return_value=[])
        self.run.wait = lambda _: None

    def test_wave_four_and_five_cards_busy_hud(self):
        costs = [2000, 1400, 1000, 800, 550]
        self.run.frame = compact(costs)
        hud = self.run.read_hud()
        self.assertEqual(hud.cash, 7650)
        self.assertEqual([c.cost for c in hud.cards], costs)
        self.assertEqual([round(c.x * 800) for c in hud.cards], [239, 303, 367, 431, 495])
        self.run.reader.assert_not_called()
        self.run.words[1] = Word("7,100￥", 0.51, 0.83)
        self.assertEqual(self.run.read_hud().cash, 7100)
        self.run.words[1] = Word("7,100 XP", 0.51, 0.83)
        with self.assertRaisesRegex(HudPending, "balance"):
            self.run.read_hud()

    def test_mixed_brightness_at_low_balance(self):
        prices = [2000, 1400, 1000, 800, 550]
        self.run.words[1] = Word("600Y", 0.51, 0.83)
        for gain in (0.62, 0.70, 0.78, 0.85, 1.0):
            frame = compact(prices)
            bar = frame.crop((210, 550, 461, 558))
            frame.paste(bar.point(lambda p, gain=gain: p * gain), (210, 550))
            self.run.frame = frame
            read = self.run.read_hud()
            self.assertEqual(read.cash, 600)
            self.assertEqual([c.cost for c in read.cards], prices)
        self.run.reader.assert_not_called()

    def test_changed_team_and_sixth_price(self):
        for prices in ([850, 2100, 450, 1200, 1500, 500], [1000], [None, 550, 800, None, 2000]):
            self.run.frame = compact(prices, shifts=(1, -1))
            result = self.run.read_hud()
            self.assertEqual([c.cost for c in result.cards], [c for c in prices if c])
            self.run.initial = result.cards
            self.assertEqual(
                [n for n, _ in self.run.cards(result)], [n for n, c in enumerate(prices, 1) if c]
            )
            self.assertEqual(
                [round(c.x * 800) for c in result.cards], [239 + 64 * i for i, p in enumerate(prices) if p]
            )

    def test_missing_price_does_not_reuse_cached_price_or_shift_slots(self):
        self.run.frame = compact([500, 800, 400])
        self.run.read_hud()
        self.run.frame = compact([500, "?", 400])
        with self.assertRaisesRegex(HudPending, "slot 2"):
            self.run.read_hud()

    def test_enlarged_balance_fallback_and_ambiguous_balance(self):
        self.run.frame = compact([1500, 2000])
        del self.run.words[1]
        self.run.reader.return_value = [Word("￥10,500", 0.5, 0.45)]
        self.assertEqual(self.run.read_hud().cash, 10500)
        self.run.reader.return_value.append(Word("250", 0.51, 0.45))
        with self.assertRaises(HudPending):
            self.run.read_hud()

    def test_overlay_and_results_take_precedence(self):
        self.run.frame = compact([2000, 450])
        self.run.words.append(Word("Settings", 0.51, 0.28))
        with self.assertRaisesRegex(ValueError, "menu"):
            self.run.read_hud()
        self.run.words.append(Word("Victory", 0.5, 0.36))
        with self.assertRaises(MatchOver):
            self.run.read_hud()

    def test_observe_retries_transient_missing_hud_before_progress(self):
        im = compact([1000, 1200])
        self.run.desktop = MagicMock()
        self.run.desktop.capture.return_value = im
        self.run.reader.side_effect = [[], self.run.words]
        from aa_cli.gameplay.live import scene

        self.run.reference = scene(im)
        self.assertEqual(self.run.observe().cash, 7650)
        self.assertEqual(self.run.desktop.capture.call_count, 2)
        self.run.desktop.click.assert_not_called()

    def test_health_bar_evidence_and_ambiguous_rejection(self):
        frame = Image.new("RGB", (800, 600), "#2050fa")
        draw = ImageDraw.Draw(frame)

        def add(x, y):
            draw.rectangle((x - 45, y, x + 45, y + 4), fill="red")
            draw.rectangle((x - 11, y, x + 11, y + 4), fill="white")

        for y in (300, 345, 398):
            add(439, y)
        args = (frame, (104, 78), (16, 15, 88, 58))
        self.assertFalse(enemy_lane(*args))
        add(439, 430)
        lane = enemy_lane(*args)
        self.assertTrue(lane)
        self.assertLess(np.ptp([x for x, _ in lane]), 5)
        self.assertTrue(detect_board([frame] * 3)[0])
        for y in (300, 345, 398, 430):
            add(255, y)
        self.assertFalse(enemy_lane(*args))
