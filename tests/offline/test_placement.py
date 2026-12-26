"""Confirm that the offline exercise learns limits only from a matching placement receipt."""

import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

from PIL import Image

from aa_cli.offline.controller import TARGETS
from aa_cli.offline.placement import Feedback, Outcome, PlacementSession, Uncertain
from aa_cli.offline.simulation import CONTEXT, SimulatedMatch
from aa_cli.offline.store import Store


class PlacementTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.db = Store(Path(self.dir.name) / "test.sqlite")
        self.sim = SimulatedMatch()
        self.session = PlacementSession(self.sim, self.db, CONTEXT, TARGETS, discover=True)

    def inject(self, outcome, **overrides):
        def fake(slot, terrain, site):
            self.sim.frame += 1
            return replace(Feedback(self.sim.match, self.sim.frame, slot, outcome), **overrides)

        self.sim.place = fake

    def finish(self, session):
        for n in range(101):
            if session.complete:
                return
            session.step()
        self.fail("Unbounded session")

    def test_learns_and_persists_caps_and_respects_strategy(self):
        self.finish(self.session)
        expected = dict(Aster=2, Birch=4, Cinder=1, Dune=6)
        reopened = Store(self.db.path)
        self.assertEqual(reopened.limits(CONTEXT), expected)
        self.assertEqual(reopened.limits(CONTEXT + ":different-modifier"), {})
        sim = SimulatedMatch()
        session = PlacementSession(sim, reopened, CONTEXT, TARGETS)
        self.finish(session)
        self.assertEqual(sim.counts, [2, 1, 1, 2])

    def test_revalidation_replaces_an_obsolete_cap(self):
        self.db.remember(CONTEXT, "Aster", 1)
        self.finish(self.session)
        self.assertEqual(self.db.limits(CONTEXT)["Aster"], 2)

    def test_repeated_bad_sites_stop(self):
        for outcome in [Outcome.TERRAIN, Outcome.OVERLAP]:
            with self.subTest(outcome=outcome):
                session = PlacementSession(self.sim, self.db, CONTEXT, TARGETS, True)
                self.inject(outcome)
                session.step()
                session.step()
                with self.assertRaises(Uncertain):
                    session.step()
                self.assertEqual(self.db.limits(CONTEXT), {})

    def test_restriction_unknown_money_and_zero_count_cap_never_learned(self):
        for outcome in [Outcome.RESTRICTED, Outcome.UNKNOWN, Outcome.POOR, Outcome.UNIT_CAP]:
            with self.subTest(outcome=outcome):
                self.inject(outcome)
                with self.assertRaises(Uncertain):
                    self.session.step()
        self.assertEqual(self.db.limits(CONTEXT), {})

    def test_stale_wrong_match_or_wrong_slot_feedback(self):
        for kw in [dict(frame=0), dict(match="different match"), dict(slot=2)]:
            self.inject(Outcome.PLACED, **kw)
            with self.assertRaisesRegex(Uncertain, "mismatched"):
                self.session.step()

    def test_success_requires_count_increase(self):
        self.inject(Outcome.PLACED)
        with self.assertRaisesRegex(Uncertain, "counts"):
            self.session.step()

    def test_inconsistent_cap_does_not_write(self):
        self.session.step()  # invalid first site
        self.session.step()  # verified first placement

        def fake(slot, terrain, site):
            self.sim.frame += 1
            self.sim.counts[1] += 1
            return Feedback(self.sim.match, self.sim.frame, slot, Outcome.UNIT_CAP)

        self.sim.place = fake
        with self.assertRaisesRegex(Uncertain, "counts"):
            self.session.step()
        self.assertEqual(self.db.limits(CONTEXT), {})

    def test_no_action_when_screen_unknown(self):
        self.sim.screen = Image.new("RGB", self.sim.screen.size)
        with self.assertRaises(Uncertain):
            self.session.step()
        self.assertEqual(self.sim.frame, 0)

    def test_outside_count_change_blocks(self):
        self.sim.counts[2] = 2
        with self.assertRaisesRegex(Uncertain, "outside"):
            self.session.step()

    def test_bounded_wait_for_funds(self):
        self.sim.cash = 0
        self.sim.wait_income = lambda: None
        for _ in range(4):
            self.session.step()
        with self.assertRaisesRegex(Uncertain, "income"):
            self.session.step()
        self.assertEqual(self.sim.counts, [0] * 4)
