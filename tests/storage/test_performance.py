"""Per-match performance measurements should work offline and survive replay resets."""

import threading
import unittest
from unittest.mock import Mock

from PIL import Image

from aa_cli import __version__
from aa_cli.gameplay.live import Run
from aa_cli.storage.history import match_record
from aa_cli.storage.performance import count
from aa_cli.vision.reading import Reader


class MatchPerformance(unittest.TestCase):
    def test_only_record_numbers_and_detach_on_repeat(self):
        """One recognized line, one region and one screen belong to the first match."""
        run = Run(None, "Summer Hunt", threading.Event())
        reader = Reader.__new__(Reader)
        reader.metrics = run.metrics
        reader.ocr = Mock(return_value=([], None))
        frame = Image.new("RGB", (800, 600))
        reader(frame)
        reader(frame.crop((50, 60, 150, 90)))
        reader.line(frame, (0, 0, 30, 30))
        count(run, "upgrade_clicks", 3)
        run.setup_times["Map"] = 10
        row = match_record(run, "Victory")
        run.reset_match()
        self.assertFalse(reader.metrics)
        self.assertEqual(row["version"], __version__)
        self.assertEqual(row["setup"], {"Map": 10})
        for key in ("screen_reads", "region_reads", "line_reads"):
            self.assertEqual(row["performance"][key], 1)
        self.assertEqual(row["performance"]["upgrade_clicks"], 3)
