"""Follow one recovery across waits, remaps and lobby entry on the existing worker."""

import logging
from dataclasses import dataclass

from aa_cli.desktop.control import InputStalled, active_time
from aa_cli.desktop.driver import WindowChanged
from aa_cli.gameplay.errors import CameraMismatch, LobbyReturn, PlacementBlocked
from aa_cli.navigation.movement import WalkBlocked
from aa_cli.storage.recoveries import RecoveryTotals, append_recovery
from aa_cli.storage.statistics import duration
from aa_cli.vision.field import HudPending

logger = logging.getLogger(__name__)


def cause(error):
    """Classify the first interruption without storing window details or raw error text."""
    if isinstance(error, PlacementBlocked):
        return "Placement"
    if isinstance(error, WalkBlocked):
        return "Movement"
    if isinstance(error, (WindowChanged, CameraMismatch, HudPending)):
        return "View"
    if isinstance(error, InputStalled):
        return "Stall"
    if isinstance(error, LobbyReturn):
        return "Lobby"
    return "Other"


@dataclass
class Incident:
    """Hold the first cause and active start time while the worker tries to resume."""

    kind: str
    started: float
    retries: int = 0

    def elapsed(self, run):
        """Remove completed F7 pauses and pointer handoffs from the measured wait."""
        return max(0.0, active_time(run) - self.started)


class RecoveryStats:
    """Accumulate resolved incidents for one session, including all queue tasks."""

    def __init__(self):
        self.pending = None
        self.total = RecoveryTotals()
        self.root = None

    def connect(self, run):
        """Identify the last live session even when the new task never fails."""
        if self.root is None and run.settings is not None:
            self.root = run.settings.root
            self._write(run)

    def _write(self, run, **fields):
        if self.root is not None:
            try:
                append_recovery(self.root, run.session_id, run.level, **fields)
            except (OSError, ValueError, TypeError):
                logger.warning("Could not save recovery statistics. Continuing in memory.")

    def begin(self, run, error=None, *, disconnect=False):
        """Keep repeated failures and a subsequent lobby return in the same incident."""
        if self.pending is None:
            self.pending = Incident("Disconnect" if disconnect else cause(error), active_time(run))

    def retry(self):
        """Count a new entry or field attempt. Passive probes and jumps do not count."""
        if self.pending is not None:
            self.pending.retries += 1

    def close(self, run, outcome):
        """Commit one incident only after a verified transition or worker exit."""
        item = self.pending
        if item is None:
            return
        self.pending = None
        elapsed = round(item.elapsed(run), 1)
        self.total.record(item.kind, outcome, item.retries, elapsed)
        self._write(run, kind=item.kind, outcome=outcome, retries=item.retries, seconds=elapsed)

    def current(self, run):
        """Return a single compact line for the running worker without reading disk."""
        item = self.pending
        if item is None:
            return ""
        return f"{item.kind}  ·  Retries {item.retries}  ·  Down {duration(item.elapsed(run))}"

    def status(self, run):
        """Keep closed statistics separate from the still-running clock."""
        lines = []
        if current := self.current(run):
            lines.append(f"Recovering | {current}")
        if self.total.incidents:
            lines.append(f"Recovery | {self.total.describe()}")
        return "\n".join(lines)
