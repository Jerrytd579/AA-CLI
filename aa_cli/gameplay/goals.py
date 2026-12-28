"""Count confirmed results across a session. A lobby return never counts as a match."""

from dataclasses import dataclass

from aa_cli.config.commands import GOALS, RunOptions
from aa_cli.storage.history import outcome_kind


@dataclass
class FarmProgress:
    """One counter set per command, outside the field state cleared on each replay."""

    options: RunOptions
    wins: int = 0
    losses: int = 0
    loss_streak: int = 0
    pearls: int = 0
    missing_rewards: int = 0
    finish_requested: bool = False
    reason: str = ""

    def counts(self, runs):
        """Use the same ordered counts for the GUI, terminal and stop decision."""
        return {"runs": runs, "wins": self.wins, "loss_streak": self.loss_streak, "pearls": self.pearls}

    def summary(self, runs, *, include_pearls=True):
        """Fit the requested limits into the single progress line in the live panel."""
        if self.finish_requested:
            return "Finishing this match"
        return "   ·   ".join(
            f"{GOALS[key]} {count}/{limit}"
            for key, count in self.counts(runs).items()
            if (key != "pearls" or include_pearls) and (limit := getattr(self.options, key)) is not None
        )

    def reward(self, amount):
        """Credit only an agreed amount. An unreadable goal must not farm indefinitely."""
        if amount is None:
            self.missing_rewards += 1
        else:
            self.pearls += amount
            self.missing_rewards = 0
        if self.reason:
            return
        if self.finish_requested:
            self.reason = "Finished on request"
        elif self.options.pearls and self.pearls >= self.options.pearls:
            self.reason = f"Pearl goal reached ({self.pearls:,})"
        elif self.options.pearls and self.missing_rewards >= 3:
            self.reason = "Stopped after three unreadable pearl rewards"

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
