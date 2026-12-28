"""Connect shell commands to the one live worker shared by both interfaces.

Live holds the preferences for the next run. start() copies those choices
onto a Run before starting the thread. The user interface can then read
status or request cancellation without issuing its own gameplay clicks.
"""

import threading

from aa_cli.config.commands import RunOptions
from aa_cli.config.levels import MISTY_ROUTES
from aa_cli.config.plan import Plan
from aa_cli.config.tasks import validate_queue
from aa_cli.gameplay.checkpoints import QueueCheckpoint
from aa_cli.gameplay.idle import keep_alive
from aa_cli.gameplay.live import Run


def match_label(session):
    """Display the confirmed destination without changing the repeat command or queue row."""
    if session.level == MISTY_ROUTES["misty"]:
        stage = getattr(session, "misty_stage", None)
        if stage in ("daystage", "nightstage"):
            return MISTY_ROUTES["misty " + stage.removesuffix("stage")]
    if session.level == "Heaven's Stadium Climb":
        floor = getattr(session, "stadium_floor", None)
        if isinstance(floor, int) and floor > 0:
            return f"Heaven's Stadium · Floor {floor}"
    return session.level


class Live:
    """Hold one active worker plus the settings to apply to the next one."""

    def __init__(self, settings):
        """Keep a plan and an optional link to the GUI even when no run exists."""
        self.plan = Plan()
        self.dock_link = None
        self.settings = settings
        self.thread = self.session = None
        # Publish a new task and accept Finish under the same lock. A request
        # made during Return to lobby must not vanish with the previous Run.
        self._transition = threading.Lock()

    @property
    def active(self):
        """Check the worker thread because the last completed session is kept for status."""
        return self.thread is not None and self.thread.is_alive()

    def start(
        self,
        level,
        mode,
        *,
        record_folder=None,
        placements_only=False,
        positions_from=None,
        wave_goal=None,
        solo=False,
        multiplayer=False,
        hordes=False,
        key_limit=1,
        **goals,
    ):
        """Validate combinations and finish attaching options before the worker can read them."""
        if self.active:
            raise ValueError("A live session is already running.")
        options = RunOptions(
            solo=solo,
            multiplayer=multiplayer,
            hordes=hordes,
            wave_goal=wave_goal,
            key_limit=key_limit,
            **goals,
        )
        options.validate_party(level)
        self.session = Run(self.settings, level, threading.Event(), mode, options=options)
        self.session.dock_link = self.dock_link
        # Plan is immutable. Later edits replace Live.plan and cannot reorder the current
        # match in the middle of a click.
        self.session.plan = self.plan
        self.session.placements_only = placements_only
        self.session.positions_from = positions_from
        if record_folder is not None:
            from aa_cli.storage.recording import Recording

            self.session.recording = Recording(self.session, record_folder)
        self.thread = threading.Thread(target=self._worker, daemon=True)
        self.thread.start()
        if mode == "checkwalk":
            return "Testing W once in Regular Stages. Keep Roblox in front. Type status afterward for the result."
        if mode == "checkplay":
            return "Testing Play once. Leave Roblox in front. Type status after the click for the result."
        return f"{mode.capitalize()} {level} started. Keep Roblox in front. F7 pauses or resumes. F8 stops."

    def start_queue(self, tasks, *, resume=False, prepare=None):
        """Snapshot the queue and publish its first session before starting a single worker."""
        if self.active:
            raise ValueError("A live session is already running.")
        tasks = tuple(tasks)
        checkpoint = QueueCheckpoint(self.settings.root, tasks)
        if resume:
            checkpoint.read()
        else:
            validate_queue(tasks)
        # Validate the complete saved list before a GUI callback can focus the player.
        if prepare:
            prepare()
        position = checkpoint.position
        self.session = self._queued_run(tasks, position.task - 1, threading.Event())
        self.session.checkpoint = checkpoint
        self.session.resuming_queue = resume
        position.restore(self.session)
        self.thread = threading.Thread(target=self._worker, args=(tasks,), daemon=True)
        self.thread.start()
        return (
            f"Queue started | {position.describe(tasks)}. F7 pauses or resumes. F8 stops the whole queue."
        )

    def _worker(self, tasks=()):
        """Open alerts once for actual live play. Offline replay calls Run directly."""
        from .alerts import AlertChannel

        first = self.session
        if first.standard_play:
            first.alerts = AlertChannel.open(self.settings)
        try:
            finished = self._run_queue(tasks) if tasks else first.worker()
            if first.alerts:
                first.alerts.ended(self.session, finished)
        finally:
            if first.alerts:
                first.alerts.close()
        # Save diagnostics and deliver the usual problem alert immediately.
        # A blocked queue stays on the failed task, even after a long wait.
        if self.session.jump_fallback:
            try:
                keep_alive(self.session)
            finally:
                self.session.recovery_stats.close(self.session, "Blocked")

    def _queued_run(self, tasks, index, cancel):
        """Give each destination clean counters, tower positions and its saved priorities."""
        task = tasks[index]
        run = Run(self.settings, task.level, cancel, task.mode, options=task.options)
        run.plan = task.plan
        run.dock_link = self.dock_link
        run.queue_position = (index + 1, len(tasks))
        return run

    def _run_queue(self, tasks):
        """Reuse the device and pause control only after the prior match confirms the lobby."""
        for index in range(self.session.queue_position[0] - 1, len(tasks)):
            current = self.session
            if current.cancel.is_set():
                current.note("Queue stopped")
                return
            current.note(f"Task {index + 1}/{len(tasks)} | {tasks[index].line}")
            if not current.worker():
                return
            if index + 1 == len(tasks):
                current.note("Queue complete | " + current.message)
                return True
            if current.alerts and current.alerts.options.events == "matches":
                current.alerts.send(current, "Task complete")
            following = self._queued_run(tasks, index + 1, current.cancel)
            following.session_id = current.session_id
            following.recovery_stats = current.recovery_stats
            following.checkpoint = current.checkpoint
            following.alerts = current.alerts
            following.control = current.control
            following.desktop = current.desktop
            following.reader = current.reader
            following.keyboard_pending = current.keyboard_pending
            with self._transition:
                if current.cancel.is_set() or current.progress.finish_requested:
                    current.note("Queue stopped after this task")
                    return
                self.session = following

    def pause(self, value=None):
        """Toggle with F7 or the button. Explicit terminal commands are idempotent."""
        if not self.active:
            return "No live session."
        return self.session.control.pause(value)

    def finish(self):
        """Request a clean stop at the next result without interrupting a match."""
        with self._transition:
            if self.active and self.session.jump_fallback:
                self.stop()
                return "Stopping jump fallback."
            if (
                not self.active
                or (not self.session.queue_position and self.session.mode != "repeat")
                or self.session.level == "Dungeon Keys"
            ):
                raise ValueError("Finish needs an active Repeat match.")
            self.session.progress.finish_requested = True
        return "Finishing after the current match. F8 still stops immediately."

    @property
    def message(self):
        """Show temporary input status without overwriting the worker's original step."""
        session = self.session
        if self.active:
            if session.control.paused:
                return "Paused | F7 to resume"
            if session.control.waiting:
                return session.control.waiting
        return session.message

    def stop(self):
        """Request cancellation without blocking the UI while the worker unwinds."""
        if self.session:
            self.session.cancel.set()

    def close(self):
        """Request a stop and wait for final history and recording writes."""
        self.stop()
        if self.thread:
            self.thread.join()

    def status(self):
        """Summarize available progress, unit counts, navigation and any local evidence."""
        session = self.session
        units = " | ".join(
            f"Card {s}: {u.display_name or 'unreadable'}, {u.terrain}, placed {session.placed[s]}"
            for s, u in list(session.units.items())
        )
        peak = " | ".join(
            f"{family} {value}%" for family, value in list(session.manager.observed_peak.items())
        )
        return "\n".join(
            line
            for line in (
                f"{match_label(session)} | {session.message}",
                f"Queue | {session.queue_position[0]}/{session.queue_position[1]}"
                if session.queue_position
                else "",
                self.message if self.message != session.message else "",
                session.recovery_stats.status(session),
                f"Mouse recoveries | {session.control.recoveries}" if session.control.recoveries else "",
                session.window_description(),
                f"Replay file | {session.report_path}" if session.report_path else "",
                "Lobby elapsed | "
                + " | ".join(f"{k} {v:.2f}s" for k, v in list(session.lobby_scan.times.items()))
                if session.lobby_scan.times
                else "",
                "Setup elapsed | "
                + " | ".join(f"{k} {v:.2f}s" for k, v in list(session.setup_times.items()))
                if session.setup_times
                else "",
                session.path_status(),
                f"Invitations closed | {session.invites_closed}" if session.invites_closed else "",
                "Attempts | " + " | ".join(f"slot {s} {n}" for s, n in list(session.attempts.items()))
                if session.attempts
                else "",
                f"Window recoveries | {session.window_resumes}" if session.window_resumes else "",
                session.walk_monitor.summary() if session.navigating and self.active else "",
                f"Completed matches: {session.completed}" if session.mode == "repeat" else "",
                session.progress.summary(session.completed),
                session.progress.earnings(session.level) if not session.progress.options.resource else "",
                units,
                "Last card counts | "
                + " | ".join(f"slot {s} {n}/{limit}" for s, (n, limit) in list(session.card_counts.items()))
                if session.card_counts
                else "",
                "Caps confirmed | " + ", ".join(map(str, sorted(session.capped))) if session.capped else "",
                "Reported limits | "
                + " | ".join(f"slot {s} {n}" for s, n in list(session.reported_limits.items()))
                if session.reported_limits
                else "",
                f"Maxed towers | {sum(t.maxed for t in session.manager.towers)}/{len(session.manager.towers)}"
                if session.manager.towers
                else "",
                "Upgrade clicks | "
                + " | ".join(
                    f"slot {s} {n}"
                    for s, n in list(
                        (session.overview.farm_upgrades + session.overview.team_upgrades).items()
                    )
                )
                if session.overview.farm_upgrades or session.overview.team_upgrades
                else "",
                "Red highlights skipped | "
                + " | ".join(f"slot {slot} {n}" for slot, n in list(session.red_skips.items()))
                if session.red_skips
                else "",
                session.overview.status,
                "Highest panel buff observed: " + peak if peak else "",
                "Windsong: " + session.manager.windsong.status
                if any(u.rotation == "magic" for u in list(session.units.values()))
                else "",
                "Commander: " + session.manager.commander.status
                if any(u.support == "physical" for u in list(session.units.values()))
                else "",
            )
            if line
        )
