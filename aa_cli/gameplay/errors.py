"""Transitions that need a different response from a normal click failure.

The surrounding loop decides whether to retry a card, remap the field or
leave the match. These exceptions carry no input or recovery logic.
"""

from aa_cli.vision.field import HudPending


class LobbyReturn(ValueError):
    """A verified lobby replaced an active field."""


class ReplayReturn(LobbyReturn):
    """A completed match already has a receipt and its next field never started."""


class PreviewInterrupted(HudPending):
    """A verified dialog replaced a preview. Recheck the slot without rejecting its site."""


class BallotInterrupted(PreviewInterrupted):
    """A Summer vote cancelled the preview before any placement click."""


class NoPlacementSite(ValueError):
    """The current set of candidate positions is exhausted."""


class PlacementBlocked(ValueError):
    """Ordinary placement retries need a fresh view of the field to continue."""


class CameraMismatch(ValueError):
    """The saved tower positions cannot safely be used."""
