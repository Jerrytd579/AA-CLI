"""Translate a support's seconds-per-attack (SPA) change into four Auto switch times.

The plan, editor and game worker share this calculation. The game repeats
the ability after Auto is enabled, so the macro schedules only the first
press for each of the four copies.
"""

import re
from dataclasses import dataclass

BASE_COOLDOWN = 60
BUFF_DURATION = 30
MIN_PAIR_DELAY = 5
MAX_PAIR_DELAY = 7
# Reserve this many seconds for a late automatic recast. The game
# still controls each copy's actual cooldown once Auto is enabled.
RECAST_ALLOWANCE = 2


def seconds(value):
    """Print hundredths, keeping a third decimal when a curse needs milliseconds."""
    return f"{value:.3f}".removesuffix("0")


@dataclass(frozen=True)
class SupportTiming:
    """One signed SPA percentage. Positive values make the cooldown longer."""

    spa: float

    @property
    def signed(self):
        """Use the sign printed in the game, leaving zero unsigned for a unit without a curse."""
        return f"{self.spa:+g}" if self.spa else "0"

    @classmethod
    def parse(cls, text):
        """Read a percentage from a form or plan without rounding an invalid entry."""
        value = text.strip().removesuffix("%").strip().replace("−", "-").replace(",", ".")
        if not re.fullmatch(r"[+-]?(?:[0-9]{1,3}(?:\.[0-9]{1,2})?|\.[0-9]{1,2})", value):
            raise ValueError("Enter an SPA percentage with up to two decimals, like +6.4 or -2.5.")
        timing = cls(float(value) or 0.0)
        if timing.cooldown / 2 <= timing.pair_delay:
            raise ValueError(
                "The third Auto switch must come after the second. Check the SPA sign and value."
            )
        return timing

    @property
    def cooldown(self):
        """Convert hundredths of a percent to seconds and discard floating-point noise."""
        return round(BASE_COOLDOWN * (1 + self.spa / 100), 3)

    @property
    def pair_delay(self):
        """Give the fourth copy's buff time to reach the first on its next cast.

        Let H be half the cycle and D the duration of one buff. Starting
        copy three at H leaves H - D seconds after the old effect expires.
        If the two pairs each have spacing G, copy four casts at H + G.
        Its buff expires G - (H - D) seconds after copy one's next cast.
        To keep at least H - D seconds on both sides even when that cast
        is late by L, choose G = 2 * (H - D) + L. Stay in the established
        five to seven second range for small or unusual curses.
        """
        gap = self.cooldown - 2 * BUFF_DURATION + RECAST_ALLOWANCE
        return round(max(MIN_PAIR_DELAY, min(MAX_PAIR_DELAY, gap)), 3)

    @property
    def offsets(self):
        """Measure every switch from the same first press, including after a vote."""
        half = self.cooldown / 2
        gap = self.pair_delay
        return (0.0, gap, half, round(half + gap, 3))

    def targets(self):
        """Show absolute seconds from copy one's first press, in copy order."""
        return " / ".join(map(seconds, self.offsets))


# Keep the signed percentages used by profiles that omit these settings.
COMMANDER = SupportTiming(6.4)
WINDSONG = SupportTiming(6.7)
ELFY = SupportTiming(0.0)
SPA_DEFAULTS = {"commander-spa": COMMANDER, "windsong-spa": WINDSONG, "elfy-spa": ELFY}
SPA_LABELS = {"commander-spa": "Commander", "windsong-spa": "Windsong", "elfy-spa": "Elfy (Sylph)"}
