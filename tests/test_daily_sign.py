from fixture_support import gameplay_image
from pathlib import Path
import unittest
from PIL import Image
from aa_cli.vision.field import Reader
from aa_cli.modes.challenge import daily_sign


class Screens(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.reader = Reader()

    def frame(self, name):
        with gameplay_image(Path(__file__).parents[1]/"reports"/(name+".png")) as f:
            return f.convert("RGB")

    def test_gold_sign_and_purple_doors(self):
        self.assertIsNone(daily_sign(self.frame("daily1"), self.reader))
        for name in ("daily2", "daily3"):
            self.assertTrue(daily_sign(self.frame(name), self.reader)[1])
