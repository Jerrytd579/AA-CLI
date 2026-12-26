"""Check compact Roblox controls against saved live frames."""

import unittest
from types import SimpleNamespace
from unittest.mock import patch

from aa_cli.config.fixed import PORTAL_SELECT, START, VOTE_YES, normalized
from aa_cli.modes.portal import portal_card, verified_select
from aa_cli.navigation.journey import launch_control, launch_scan
from aa_cli.navigation.lobby import fixed_area
from aa_cli.navigation.party import fixed_start
from aa_cli.vision.ballot import ballot, pair, unchanged_ballot
from aa_cli.vision.reading import Reader
from aa_cli.vision.results import result_lobby
from tests.support.files import REPORTS, gameplay_image


class FixedControls(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.reader = Reader()

    def frame(self, name):
        with gameplay_image(REPORTS / (name + ".png")) as f:
            return f.convert("RGB")

    def test_top_tiles_only(self):
        f = self.frame("areas-menu")
        for title, point in (
            ("Infinity Mansion", (304, 349)),
            ("Challenges", (225, 393)),
            ("Raids", (422, 393)),
        ):
            self.assertEqual(fixed_area(f, self.reader, title), normalized(point))
        self.assertIsNone(fixed_area(f, self.reader, "Heaven's Stadium"))
        f.paste("black", (594, 186, 600, 209))
        self.assertIsNone(fixed_area(f, self.reader, "Challenges"))

    def test_challenge_lobby_without_full_screen_read(self):
        class CropsOnly:
            line = self.reader.line

        self.assertEqual(result_lobby(self.frame("challenge_after"), CropsOnly()), normalized((224, 134)))

    def test_ballot_animation(self):
        for name in ("route-2", "shibuya-arrival", "stad-defense", "tracked-1"):
            f = self.frame(name)
            self.assertEqual(pair(f), VOTE_YES)
            action, yes = ballot(f, self.reader)
            self.assertEqual(action, "start")
            self.assertEqual((yes.x, yes.y), normalized(VOTE_YES))
        self.assertEqual(pair(self.frame("route-0")), (352, 124))
        self.assertFalse(unchanged_ballot(self.frame("route-1"), self.frame("route-2")))

    def test_host_start_without_template_search(self):
        for name in ("host30", "stadhost"):
            run = SimpleNamespace(frame=self.frame(name), reader=self.reader)
            with patch("aa_cli.navigation.journey.locate", side_effect=AssertionError):
                words = launch_scan(run, run.frame, 2, 1)
                self.assertEqual(launch_control(run, words)[:2], (3, START))
        self.assertFalse(fixed_start(self.frame("areas-menu"), self.reader))

    def test_portal_picker_requires_matching_name(self):
        for name in ("portal-picked", "portal-hover"):
            f = self.frame(name)
            with patch("aa_cli.modes.portal.region_words", side_effect=AssertionError):
                self.assertEqual(portal_card(f, self.reader, "Puppet Portal"), normalized((218, 277)))
            self.assertTrue(verified_select(f, self.reader, "Puppet Portal", normalized(PORTAL_SELECT)))
            self.assertFalse(verified_select(f, self.reader, "Eclipse Portal", normalized(PORTAL_SELECT)))
