"""Transitions that need a different response from a normal click failure.

The surrounding loop decides whether to retry a card, remap the field or
leave the match. These exceptions carry no input or recovery logic.
"""

from aa_cli.vision.field import HudPending


class LobbyReturn(ValueError):
    """A verified lobby replaced an active field."""


class BallotInterrupted(HudPending):
    """A Summer vote cancelled the preview before any placement click."""


class NoPlacementSite(ValueError):
    """The current set of candidate positions is exhausted."""


class CameraMismatch(ValueError):
    """The saved tower positions cannot safely be used."""
