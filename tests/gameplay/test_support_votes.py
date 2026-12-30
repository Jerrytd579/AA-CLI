"""Exercise support switches and Summer votes on the same worker and clock."""

import unittest

from aa_cli.config.fixed import reference_pixel
from aa_cli.config.plan import Plan
from aa_cli.gameplay.commander import AUTO
from aa_cli.gameplay.direct import CLOSE
from aa_cli.gameplay.roster import printed_unit
from aa_cli.modes.summer import CONFIRM_VOTE, vote
from tests.support.events import EventDesktop, summer_ballot, support_panel
from tests.support.screens import game

FAMILIES = ("Commander", "Windsong", "Elfy (Sylph)")
CARD = (222, 354)


class SupportVotes(unittest.TestCase):
    """Use real selection, vote and Auto guards with no Windows input."""

    def worker(self, name, plan=None):
        """Start a multiplayer field with four nearby confirmed copies."""
        d = EventDesktop("Summer Hunt", game(), multiplayer=True)
        r = d.run
        if plan:
            r.plan = plan
            r.reset_match()
        r.visual_mode = True
        r.phase = "abilities"
        r.sites = []
        r.units = {4: printed_unit(name)}
        for x in (0.5, 0.54, 0.58, 0.62):
            r.record_tower(4, (x, 0.55))
        d.time = 100
        return d, next(c for c in r.manager.schedule.chains if c.name == name)

    def activate(self, d, chain):
        """Select one tower, enable its switch and confirm it before closing."""
        d.following.extend((support_panel(chain.name, "off"), support_panel(chain.name, "on"), game()))
        index = chain.index
        self.assertTrue(d.run.manager.schedule.service(d.run))
        self.assertEqual(chain.index, index + 1)
        self.assertTrue(chain.group[index].automatic)

    def test_two_missed_votes_preserve_the_original_clock_and_confirmed_copies(self):
        # The recorded delays occurred at copy two and then copy three.
        # Also check a different signed SPA percentage on each family.
        custom = Plan.from_commands(
            [["commander-spa", "-4.25"], ["windsong-spa", "+8.2"], ["elfy-spa", "+5.5"]]
        )
        for name in FAMILIES:
            for plan in (None, custom):
                with self.subTest(name=name, custom=bool(plan)):
                    d, chain = self.worker(name, plan)
                    self.activate(d, chain)
                    start = chain.started
                    timing = (plan or Plan()).support_timings[name]
                    cooldown, gap = timing.cooldown, timing.pair_delay
                    targets = [0, gap + cooldown, 2.5 * cooldown, 2.5 * cooldown + gap]
                    for index, lag in enumerate((3.44, 1.02), 1):
                        missed = chain.deadline()
                        d.time = missed + lag
                        d.run.last_summer_vote = (missed - 0.6, d.time - 0.01)
                        presses = list(d.presses)
                        self.assertTrue(chain.service(d.run))
                        self.assertEqual(d.presses, presses)
                        self.assertEqual(chain.index, index)
                        self.assertFalse(chain.reset_used or chain.stopped)
                        self.assertFalse(chain.upcoming(d.run))
                        self.assertAlmostEqual(chain.deadline(), start + targets[index])
                        d.time = chain.deadline() - 1
                        self.activate(d, chain)
                    d.time = chain.deadline() - 1
                    self.activate(d, chain)
                    self.assertEqual(chain.started, start)
                    self.assertEqual(d.presses.count(reference_pixel(AUTO)), 4)
                    self.assertFalse(chain.upcoming(d.run))
                    for event, target in zip(chain.activations, targets, strict=True):
                        self.assertAlmostEqual(event["target"], target)
                        self.assertAlmostEqual(event["elapsed"], target)

    def test_vote_on_auto_hover_returns_to_the_same_copy_without_a_failed_attempt(self):
        for name in FAMILIES:
            with self.subTest(name=name):
                d, chain = self.worker(name)
                self.activate(d, chain)
                d.time = chain.deadline() - 1
                before = len(d.presses)
                d.hover.extend((game(), summer_ballot(support_panel(name, "off"))))
                d.following.extend(
                    (support_panel(name, "off"), summer_ballot(), summer_ballot(selected=True), game())
                )
                self.assertTrue(chain.service(d.run))
                self.assertEqual(
                    d.presses[before:],
                    [
                        reference_pixel(chain.group[1].point),
                        reference_pixel(CLOSE),
                        CARD,
                        reference_pixel(CONFIRM_VOTE),
                    ],
                )
                self.assertEqual((chain.index, chain.failures), (1, 0))
                self.assertFalse(chain.reset_used)
                self.assertAlmostEqual(d.run.last_summer_vote[0], chain.deadline())
                self.activate(d, chain)
                gap = chain.offsets[1]
                self.assertTrue(gap < chain.activations[1]["elapsed"] <= gap + 1)
                self.assertAlmostEqual(chain.deadline(), chain.started + chain.offsets[2])

    def test_vote_during_tower_selection_keeps_the_same_probe_and_retry_budget(self):
        for nested in (False, True):
            with self.subTest(during_field_read=nested):
                d, chain = self.worker("Commander")
                tower = chain.group[0]
                tower.ability_probe = 2
                if nested:
                    # A tower that didn't open causes select_panel to read
                    # the field. That read may have handled the entire vote.
                    d.following.append(game())
                    d.run.observe = lambda: vote(d.run, summer_ballot())
                    d.hover.extend((game(), summer_ballot()))
                else:
                    d.current = summer_ballot()
                d.following.extend((summer_ballot(selected=True), game()))
                self.assertTrue(chain.service(d.run))
                self.assertEqual(d.presses[-2:], [CARD, reference_pixel(CONFIRM_VOTE)])
                self.assertEqual(tower.ability_probe, 2)
                self.assertEqual((chain.failures, chain.index), (0, 0))
                self.assertIsNone(chain.started)
                self.activate(d, chain)

    def test_deferred_group_yields_to_the_other_familys_earlier_deadline(self):
        for name, other in zip(FAMILIES, FAMILIES[1:] + FAMILIES[:1]):
            with self.subTest(deferred=name):
                d, chain = self.worker(name)
                self.activate(d, chain)
                # Even a group that has already used its ordinary reset can
                # be delayed by a vote without stopping the other family.
                chain.reset_used = True
                d.time = chain.deadline() + 1.02
                d.run.last_summer_vote = (d.time - 2, d.time)
                self.assertTrue(chain.service(d.run))
                self.assertFalse(chain.stopped)
                d.run.units[6] = printed_unit(other)
                for x in (0.5, 0.54, 0.58, 0.62):
                    d.run.record_tower(6, (x, 0.65))
                second = next(c for c in d.run.manager.schedule.chains if c.name == other)
                d.time = chain.deadline() - second.offsets[1] - 0.7
                self.activate(d, second)
                d.time = second.deadline() - 0.6
                self.assertTrue(chain.upcoming(d.run))
                self.activate(d, second)
                self.assertEqual(chain.index, 1)
                self.activate(d, chain)
                self.assertAlmostEqual(chain.activations[1]["elapsed"], chain.cooldown + chain.offsets[1])

    def test_reopening_after_a_vote_can_use_up_the_last_fraction_of_a_second(self):
        d, chain = self.worker("Windsong")
        self.activate(d, chain)
        target = chain.deadline()
        d.time = target + 0.95
        d.run.last_summer_vote = (target - 1, d.time)
        d.following.extend((support_panel(chain.name, "off"), game()))
        self.assertTrue(chain.service(d.run))
        self.assertEqual(d.presses.count(reference_pixel(AUTO)), 1)
        self.assertEqual(chain.failures, 0)
        self.assertAlmostEqual(chain.deadline(), target + chain.cooldown)

    def test_vote_after_delivery_verifies_on_without_toggling_again(self):
        for name in FAMILIES:
            with self.subTest(name=name):
                d, chain = self.worker(name)
                d.following.extend(
                    (
                        support_panel(name, "off"),
                        summer_ballot(support_panel(name, "on")),
                        summer_ballot(),
                        summer_ballot(selected=True),
                        game(),
                    )
                )
                self.assertTrue(chain.service(d.run))
                self.assertTrue(chain.verifying)
                self.assertFalse(chain.activations[0]["confirmed"])
                d.time += 2
                d.following.extend((support_panel(name, "on"), game()))
                self.assertTrue(chain.service(d.run))
                self.assertEqual(chain.index, 1)
                self.assertEqual(len(chain.activations), 1)
                self.assertTrue(chain.activations[0]["confirmed"] and chain.group[0].automatic)
                self.assertEqual(d.presses.count(reference_pixel(AUTO)), 1)
                self.assertFalse(chain.reset_used)
                self.assertAlmostEqual(chain.deadline(), chain.started + chain.offsets[1])

    def test_ballot_blocks_a_reset_press_without_consuming_a_reset_retry(self):
        for name in FAMILIES:
            with self.subTest(name=name):
                d, chain = self.worker(name)
                chain.begin_reset("Partial rotation")
                d.hover.extend((game(), summer_ballot(support_panel(name, "on"))))
                d.following.extend(
                    (support_panel(name, "on"), summer_ballot(), summer_ballot(selected=True), game())
                )
                self.assertTrue(chain.service(d.run))
                self.assertNotIn((340, 275), d.presses)
                self.assertIn(reference_pixel(CONFIRM_VOTE), d.presses)
                self.assertEqual((chain.reset_index, chain.failures), (0, 0))
                d.following.extend((support_panel(name, "on"), support_panel(name, "off"), game()))
                self.assertTrue(chain.service(d.run))
                self.assertEqual(chain.reset_index, 1)
                self.assertEqual(d.presses.count((340, 275)), 1)

    def test_unrelated_vote_does_not_excuse_a_late_press_or_carry_into_replay(self):
        d, chain = self.worker("Windsong")
        self.activate(d, chain)
        self.assertFalse(vote(d.run, game()))
        self.assertIsNone(d.run.last_summer_vote)
        d.current = summer_ballot()
        d.following.extend((summer_ballot(selected=True), game()))
        self.assertTrue(vote(d.run, d.current))
        d.time = chain.deadline() + 1.02
        self.assertTrue(chain.service(d.run))
        self.assertEqual(chain.reset_index, 0)
        d.run.reset_match()
        self.assertIsNone(d.run.last_summer_vote)
        self.assertFalse(d.run.manager.windsong.group)

    def test_a_pause_well_past_the_ballot_still_uses_normal_recovery(self):
        d, chain = self.worker("Commander")
        self.activate(d, chain)
        target = chain.deadline()
        d.run.last_summer_vote = (target - 1, target + 0.1)
        d.time = target + 11
        self.assertTrue(chain.service(d.run))
        self.assertEqual(chain.reset_index, 0)
