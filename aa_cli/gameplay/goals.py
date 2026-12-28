"""Count confirmed results across a session. A lobby return never counts as a match."""

from dataclasses import dataclass

from aa_cli.config.commands import GOALS, RunOptions


def outcome_kind(result):
    """Only explicit result titles establish a win or a defeat."""
    name = str(result).strip().casefold().rstrip("!.")
    if name in ("victory", "win", "won"):
        return "Victory"
    if name in ("defeat", "loss", "lost"):
        return "Defeat"
    return "Unknown"


@dataclass
class FarmProgress:
    """One counter set per command, outside the field state cleared on each replay."""

    options: RunOptions
    wins: int = 0
    losses: int = 0
    loss_streak: int = 0
    finish_requested: bool = False
    reason: str = ""

    def counts(self, runs):
        """Use the same ordered counts for the GUI, terminal and stop decision."""
        return {"runs": runs, "wins": self.wins, "loss_streak": self.loss_streak}

    def summary(self, runs):
        """Fit the requested limits into the single progress line in the live panel."""
        if self.finish_requested:
            return "Finishing this match"
        return "   ·   ".join(
            f"{GOALS[key]} {count}/{limit}"
            for key, count in self.counts(runs).items()
            if (limit := getattr(self.options, key)) is not None
        )

    def record(self, result, runs):
        """Evaluate all limits once, before any route can click Replay or Next Room."""
        outcome = outcome_kind(result)
        self.wins += outcome == "Victory"
        self.losses += outcome == "Defeat"
        # Two defeats separated by an unreadable title are not a confirmed streak.
        self.loss_streak = self.loss_streak + 1 if outcome == "Defeat" else 0
        if self.finish_requested:
            self.reason = "Finished on request"
        elif self.options.loss_streak and self.loss_streak >= self.options.loss_streak:
            self.reason = f"Loss streak limit reached ({self.loss_streak})"
        elif self.options.wins and self.wins >= self.options.wins:
            self.reason = f"Win goal reached ({self.wins})"
        elif self.options.runs and runs >= self.options.runs:
            self.reason = f"Run limit reached ({runs})"
