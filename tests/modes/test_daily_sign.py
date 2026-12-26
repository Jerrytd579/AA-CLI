"""Locate the Daily Challenge sign and the nearby doors in local lobby captures."""

import unittest

from aa_cli.modes.challenge import daily_sign
from aa_cli.vision.reading import Reader
from tests.support.files import REPORTS, gameplay_image


class Screens(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.reader = Reader()

    def frame(self, name):
        with gameplay_image(REPORTS / (name + ".png")) as f:
            return f.convert("RGB")

    def test_gold_sign_and_purple_doors(self):
        self.assertIsNone(daily_sign(self.frame("daily1"), self.reader))
        for name in ("daily2", "daily3"):
            self.assertTrue(daily_sign(self.frame(name), self.reader)[1])
