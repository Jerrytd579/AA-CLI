"""Detect a live field that keeps accepting input without making progress.

The driver's no-input timer covers read-only loops. This independent check
uses observations the game already made. A jump, click, provisional upgrade
or moving cursor never counts as a completed piece of work.
"""

from aa_cli.desktop.control import InputStalled, active_time
from aa_cli.gameplay.idle import STALL_LIMIT
from aa_cli.vision.scene import BALANCE_BOX, scene

SAMPLE_SECONDS = 15
FROZEN_SECONDS = 180
UPGRADE_SECONDS = 120
MIN_VISITS = 12


def fingerprint(frame):
    """Compare the central scene and balance digits in the 800 × 600 reference view."""
    return scene(frame).tobytes(), frame.crop(BALANCE_BOX).tobytes()


class FieldWatch:
    """Keep independent evidence for one live field, including any retries."""

    def __init__(self):
        self.best = None
        self.awaiting = False
        self.reset_timers()

    def reset_timers(self):
        """Give a recovered field a full interval without forgetting confirmed milestones."""
        self.next_sample = 0
        self.last_progress = None
        self.still_since = None
        self.picture = None
        self.frozen = False
        self.visits = 0
        self.first_miss = None

    @staticmethod
    def active(run):
        """Only ordinary live games arm the input timer. Replays and diagnostics stay deterministic."""
        return (
            run.visual_mode
            and run.phase in ("placing", "abilities")
            and run.control.stall_limit is not None
            and run.standard_play
            and not run.jump_fallback
            and not run.loss_sent
            and not run.result_confirmed
            and not run.cancel.is_set()
        )

    def stalled(self, message):
        """Route a stalled field through the existing retry budget and guarded screen checks."""
        self.awaiting = True
        raise InputStalled(message)

    def upgrade_visit(self, run, tower, previous_probe):
        """Watch a sequence of fruitless visits across all copies, excluding real income waits."""
        if not self.active(run):
            return
        if (
            tower.maxed
            or tower.income_wait is not None
            or (previous_probe is None and tower.max_probe is not None)
        ):
            self.visits = 0
            self.first_miss = None
            return
        now = active_time(run)
        if self.first_miss is None:
            self.first_miss = now
        self.visits += 1
        if self.visits >= MIN_VISITS and now - self.first_miss >= UPGRADE_SECONDS:
            self.stalled(f"No Max or income confirmation in {self.visits} upgrade visits.")

    def observe(self, run):
        """Measure progress between safe field actions without taking extra screenshots."""
        if not self.active(run):
            return
        now = active_time(run)
        if now < self.next_sample:
            return
        gap = now - self.next_sample
        self.next_sample = now + SAMPLE_SECONDS
        towers = run.manager.towers
        counts = (
            sum(run.placed.values()),
            len(run.capped),
            sum(t.maxed for t in towers),
            run.last_wave_number or 0,
        )
        # High-water marks prevent a toggling panel or a repeated reading
        # of an earlier wave from postponing the next check indefinitely.
        best = counts if self.best is None else tuple(map(max, self.best, counts))
        if self.best != best:
            if self.best is not None and self.awaiting:
                self.awaiting = False
                run.recovery_stats.close(run, "Resumed")
            if self.best is None or best[:3] != self.best[:3]:
                self.first_miss = None
                self.visits = 0
            self.best = best
            self.last_progress = self.still_since = now
        if self.last_progress is None:
            self.last_progress = now
        # Animating bosses can legitimately take a long time. At full
        # deployment require an actually frozen picture, not just one wave.
        if run.last_hud.panel or run.preview_base is not None or run.last_hud.placement_hint:
            self.picture = self.still_since = None
        else:
            current = fingerprint(run.frame)
            if gap > 2 * SAMPLE_SECONDS or current != self.picture or self.still_since is None:
                self.picture, self.still_since = current, now
            elif now - self.still_since >= FROZEN_SECONDS:
                self.frozen = True
                self.stalled("Field and balance unchanged for three active minutes.")
        unfinished = (
            run.phase == "placing"
            or run.placement_retries
            or run.uncounted_slots
            or any(not tower.maxed for tower in towers)
        )
        if unfinished and now - self.last_progress >= STALL_LIMIT:
            self.stalled("No new wave, placement, cap or Max for twelve active minutes.")
