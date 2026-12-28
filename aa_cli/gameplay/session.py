"""Connect shell commands to the one live worker shared by both interfaces.

Live holds the preferences for the next run. start() copies those choices
onto a Run before starting the thread. The user interface can then read
status or request cancellation without issuing its own gameplay clicks.
"""

import threading

from aa_cli.config.commands import RunOptions
from aa_cli.config.plan import Plan
from aa_cli.gameplay.live import Run


class Live:
    """Hold one active worker plus the settings to apply to the next one."""

    def __init__(self, settings):
        """Keep a plan and an optional link to the GUI even when no run exists."""
        self.plan = Plan()
        self.dock_link = None
        self.settings = settings
        self.thread = self.session = None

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
        runs=None,
        wins=None,
        loss_streak=None,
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
            runs=runs,
            wins=wins,
            loss_streak=loss_streak,
        )
        if solo:
            from aa_cli.config.fixed import MAP_ROWS
            from aa_cli.navigation.selector import Target

            target = Target.parse(level)
            if level != "Heaven's Stadium Climb" and target.name not in MAP_ROWS.get(target.mode, {}):
                raise ValueError("Solo verification is available on Story, Infinite and Legend stages.")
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
        self.thread = threading.Thread(target=self.session.worker, daemon=True)
        self.thread.start()
        if mode == "checkwalk":
            return "Testing W once in Regular Stages. Keep Roblox in front. Type status afterward for the result."
        if mode == "checkplay":
            return "Testing Play once. Leave Roblox in front. Type status after the click for the result."
        return f"{mode.capitalize()} {level} started. Keep Roblox in front. F7 pauses or resumes. F8 stops."

    def pause(self, value=None):
        """Toggle with F7 or the button. Explicit terminal commands are idempotent."""
        if not self.active:
            return "No live session."
        return self.session.control.pause(value)

    def finish(self):
        """Request a clean stop at the next result without interrupting a match."""
        if not self.active or self.session.mode != "repeat" or self.session.level == "Dungeon Keys":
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
                f"{session.level} | {session.message}",
                self.message if self.message != session.message else "",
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
