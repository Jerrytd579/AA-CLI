"""Count confirmed results across a session. A lobby return never counts as a match."""

from dataclasses import dataclass

from aa_cli.config.commands import GOALS, RESOURCES, RunOptions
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
    gems: int = 0
    gold: int = 0
    chests: int = 0
    rare_chests: int = 0
    # The safety guard resets after a good read. Keep a separate count
    # for the operator so earlier gaps do not disappear from the subtotal.
    missed_payouts: int = 0

    def counts(self, runs):
        """Use the same ordered counts for the GUI, terminal and stop decision."""
        return {"runs": runs, **{name: getattr(self, name) for name in GOALS if name != "runs"}}

    def summary(self, runs, *, include_pearls=True):
        """Fit the requested limits into the single progress line in the live panel."""
        if self.finish_requested:
            return "Finishing this match"
        return "   ·   ".join(
            f"{GOALS[key]} {count}/{limit}"
            for key, count in self.counts(runs).items()
            if (key not in RESOURCES or include_pearls)
            and (limit := getattr(self.options, key)) is not None
        )

    def earnings(self, level):
        """Fit the selected target or the confirmed resource totals on one live line."""
        target = self.options.resource
        if target == "pearls" or (not target and level == "Summer Hunt"):
            limit = f" / {self.options.pearls:,}" if self.options.pearls else ""
            if self.missed_payouts:
                return f"Pearls    {self.pearls:,}{limit}  ·  {self.missed_payouts} missed"
            return f"Confirmed pearls    {self.pearls:,}{limit}"
        if target:
            label = "Rare chests" if target == "rare_chests" else RESOURCES[target]
            return f"{label}    {getattr(self, target):,} / {getattr(self.options, target):,}"
        if level == "Dungeon" and self.chests:
            return f"Opened {self.chests:,} chests   ·   {self.rare_chests:,} rare"
        return "   ·   ".join(
            f"{RESOURCES[name]} {getattr(self, name):,}" for name in ("gems", "gold") if getattr(self, name)
        )

    def currencies(self, amounts):
        """Apply one new result sheet and guard against endless unreadable goals."""
        self.gems += amounts.get("gems", 0)
        self.gold += amounts.get("gold", 0)
        target = self.options.resource
        if target not in ("gems", "gold") or self.reason:
            return
        self.missing_rewards = 0 if target in amounts else self.missing_rewards + 1
        if self.finish_requested:
            self.reason = "Finished on request"
        elif getattr(self, target) >= getattr(self.options, target):
            self.reason = f"{RESOURCES[target]} goal reached ({getattr(self, target):,})"
        elif self.missing_rewards >= 3:
            self.reason = f"Stopped after three unreadable {target} rewards"

    @property
    def chest_goal_met(self):
        """Stop only before another Dungeon, after the entire boss inventory is handled."""
        target = self.options.resource
        return target in ("chests", "rare_chests") and getattr(self, target) >= getattr(
            self.options, target
        )

    def reward(self, amount):
        """Credit only an agreed amount. An unreadable goal must not farm indefinitely."""
        if amount is None:
            self.missing_rewards += 1
            self.missed_payouts += 1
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
