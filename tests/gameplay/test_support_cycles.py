"""Compare four-copy rotations without touching Roblox or measuring live buffs.

Run with Python's -m tests.gameplay.test_support_cycles to print the comparison.
The model assumes all four supports and one damage unit are in range. A cast
cannot replace an unexpired effect. A buffed caster multiplies the incoming
damage multiplier by its own, up to twice the normal damage. Track cast
strength and time without a buff separately. Both are model predictions.
"""

import unittest
from itertools import product

from aa_cli.config.fixed import normalized
from aa_cli.config.support import BUFF_DURATION, COMMANDER, WINDSONG, SupportTiming
from aa_cli.gameplay.commander import switch_order
from aa_cli.gameplay.squad import Tower

EXAMPLES = (("Commander", COMMANDER, 25), ("Windsong", WINDSONG, 30), ("Elfy", SupportTiming(8), 50))


def buff_events(offsets, cooldown, bonus, *, lag=0, drift=(0, 0, 0, 0), interruption=None, cycles=12):
    """Return (milliseconds, bonus percent) each time the damage unit receives an effect.

    The four start times and cooldown are in seconds. Afterwards each copy
    repeats independently. All artificial delays are integer milliseconds.
    An interruption delays one copy from its fourth cast onward.
    """
    period = round(1000 * cooldown) + lag
    casts = []
    for i, start in enumerate(offsets):
        t = round(1000 * start)
        for cycle in range(cycles):
            if cycle == 3 and interruption and interruption[0] == i:
                t += interruption[1]
            # Compare equal spans of time. A very late cast must not
            # outlive every faster copy at the end of a long test.
            if t >= cycles * period:
                break
            casts.append((t, i))
            t += period + drift[i]

    # Positions 0–3 are casters. Position 4 only receives buffs.
    expires = [0] * 5
    strength = [1.0] * 5
    received = []
    for t, caster in sorted(casts):
        factor = strength[caster] if t < expires[caster] else 1.0
        effect = min(2.0, factor * (1 + bonus / 100))
        for unit in range(5):
            if unit != caster and t >= expires[unit]:
                strength[unit] = effect
                expires[unit] = t + BUFF_DURATION * 1000
                if unit == 4:
                    received.append((t, round(100 * (effect - 1), 2)))
    return received


def applications(*args, **kwargs):
    """Project the event history to the strength of each newly applied buff."""
    return [bonus for _, bonus in buff_events(*args, **kwargs)]


def stresses():
    """Try unequal recasts and one-off delays separately, using identical inputs per schedule."""
    for lag in range(0, 2001, 500):
        for mask in product((0, 1), repeat=4):
            if len(set(mask)) == 1:
                continue  # Equal periods are checked separately.
            for delta in range(50, 301, 50):
                yield dict(lag=lag, drift=tuple(delta * item for item in mask))
        for copy in range(4):
            for pause in range(500, 4001, 500):
                yield dict(lag=lag, interruption=(copy, pause))


def comparison(timing, bonus, *, cycles=12):
    """Count trials reaching full strength and keeping it on each subsequent application."""
    half = timing.cooldown / 2
    original = (0, 5, half, half + 5)
    total = previous = current = regressions = 0

    def holds(offsets, delays):
        """Count a later weak cast as a failure even if the next cast recovers."""
        levels = applications(offsets, timing.cooldown, bonus, cycles=cycles, **delays)
        return 100 in levels and min(levels[levels.index(100) :]) == 100

    for delays in stresses():
        old, new = holds(original, delays), holds(timing.offsets, delays)
        total += 1
        previous += old
        current += new
        regressions += old and not new
    return previous, current, total, regressions


class SupportCycles(unittest.TestCase):
    def test_equal_timers_can_hold_full_strength_with_a_gap_between_effects(self):
        # A 30-second effect can expire before the next empowered copy.
        # A gap is different from the reported run of weaker applications.
        for name, timing, bonus in EXAMPLES:
            with self.subTest(name=name):
                events = buff_events(timing.offsets, timing.cooldown, bonus)
                expected = round(500 * timing.cooldown) - 1000 * BUFF_DURATION
                self.assertGreater(expected, 0)
                for (start, effect), (end, following) in zip(events[4:], events[5:]):
                    self.assertEqual((effect, following), (100, 100))
                    self.assertEqual(end - start - 1000 * BUFF_DURATION, expected)

    def test_unequal_timers_eventually_outrun_a_fixed_schedule(self):
        # An extra 250 ms per cycle on just the later two partners
        # accumulates to 24.75 seconds by the hundredth cast.
        for name, timing, bonus in EXAMPLES:
            with self.subTest(name=name):
                levels = applications(
                    timing.offsets, timing.cooldown, bonus, drift=(0, 250, 0, 250), cycles=100
                )
                self.assertEqual(set(levels[4:24]), {100})
                self.assertEqual(levels[-2:], [bonus, bonus])

    def test_empowered_cast_propagates_across_multiple_cycles(self):
        for name, timing, bonus in EXAMPLES:
            for lag in (0, 1000, 2000):
                with self.subTest(name=name, lag=lag):
                    levels = applications(timing.offsets, timing.cooldown, bonus, lag=lag, cycles=100)
                    self.assertEqual(levels[0], bonus)
                    self.assertGreaterEqual(len(levels), 190)
                    self.assertEqual(set(levels[4:]), {100})

    def test_unequal_recasts_can_reproduce_the_reported_multi_cast_drop(self):
        for name, timing, bonus in EXAMPLES:
            with self.subTest(name=name):
                half = timing.cooldown / 2
                lag = (300, 0, 300, 0)
                old = applications((0, 5, half, half + 5), timing.cooldown, bonus, drift=lag)
                self.assertIn(100, old)
                self.assertEqual(old[-2:], [bonus, bonus])
                new = applications(timing.offsets, timing.cooldown, bonus, drift=lag)
                self.assertEqual(set(new[4:]), {100})

    def test_recast_delay_grid(self):
        for name, timing, bonus in EXAMPLES:
            with self.subTest(name=name):
                old, new, total, regressions = comparison(timing, bonus)
                self.assertGreater(new, old)
                self.assertEqual(regressions, 0)
                self.assertEqual(total, 580)

    def test_switch_order_shortens_the_return_leg_and_preserves_all_four_placements(self):
        # A line of four can make the last-to-first handoff the longest.
        # The roster stays in placement order even when the switches do not.
        group = [Tower(4, normalized((x, 280))) for x in (240, 270, 300, 330)]
        order = switch_order(group)
        self.assertEqual(order, (group[0], group[1], group[3], group[2]))
        self.assertEqual({id(t) for t in order}, {id(t) for t in group})


if __name__ == "__main__":
    for name, timing, bonus in EXAMPLES:
        print(f"{name} {timing.signed}% | {timing.targets()}")
        for cycles in (12, 100):
            old, new, total, lost = comparison(timing, bonus, cycles=cycles)
            print(
                f"  {cycles} cycles | full-strength applications {old} -> {new} of {total} cases | lost {lost}"
            )
