"""Best-effort end-of-run and match alerts. Delivery never owns the game input."""

import json
import logging
from concurrent.futures import ThreadPoolExecutor
from http.client import HTTPSConnection

from aa_cli.config.alerts import Alerts, webhook_path
from aa_cli.config.levels import run_catalog

log = logging.getLogger(__name__)


def post_discord(message):
    """Send a minimal text message over a fixed HTTPS connection without following redirects."""
    path = webhook_path()
    if not path:
        return False
    data = json.dumps({"content": message, "allowed_mentions": {"parse": []}}).encode("utf8")
    client = HTTPSConnection("discord.com", timeout=4)
    try:
        client.request(
            "POST", path, body=data, headers={"Content-Type": "application/json", "User-Agent": "AA-CLI"}
        )
        response = client.getresponse()
        return 200 <= response.status < 300
    finally:
        client.close()


def deliver(options, message, problem):
    """Isolate temporary failures from gameplay. Exceptions can contain secret addresses."""
    if options.channel in ("sound", "both"):
        try:
            import winsound

            winsound.MessageBeep(winsound.MB_ICONEXCLAMATION if problem else winsound.MB_OK)
        except (ImportError, OSError, RuntimeError):
            log.warning("Local alert sound unavailable.")
    if options.discord:
        try:
            if post_discord(message):
                return
        except Exception:
            # Never include transport exceptions, headers or response bodies in logs.
            pass
        log.warning("Discord alert unavailable. Check your webhook and network.")


def summary(run, title):
    """Format only known game names, outcome counts and numbers. Exclude custom strings."""
    level = run.level if run.level in run_catalog().values() else "Custom level"
    if level == "Infinity Castle":
        level = "Infinity Mansion"
    position = run.queue_position
    task = f" | Task {position[0]}/{position[1]}" if position else ""
    progress = run.progress
    parts = [
        f"AA-CLI | {title} | {level}{task}",
        f"{run.completed} results | {progress.wins} wins | {progress.losses} losses",
    ]
    if run.level == "Summer Hunt":
        parts.append(f"{progress.pearls:,} confirmed pearls")
    elif callable(getattr(progress, "earnings", None)):
        earnings = progress.earnings(run.level)
        if isinstance(earnings, str) and earnings:
            parts.append(earnings)
    return "\n".join(parts)


class AlertChannel:
    """One optional sender per live worker. No desktop, reader or screenshots cross threads."""

    def __init__(self, options):
        self.options = options
        self.pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="aa-alert")
        self.pending = None

    @classmethod
    def open(cls, settings):
        """Keep recordings, tests, disabled installs and invalid preferences offline."""
        if settings is None:
            return None
        try:
            options = Alerts.load(settings.root)
        except (OSError, ValueError):
            log.warning("Unreadable alerts. Alerts disabled for this run.")
            return None
        return cls(options) if options.channel != "off" else None

    def send(self, run, title, *, problem=False, final=False):
        """Drop overlapping progress messages, while reserving space for the final report."""
        if run.cancel.is_set():
            return
        if not final and self.pending is not None and not self.pending.done():
            return
        try:
            self.pending = self.pool.submit(deliver, self.options, summary(run, title), problem)
        except RuntimeError:
            log.warning("Alert sender unavailable.")

    def match(self, run):
        """Send a running count only when another match remains. The last one gets the end alert."""
        if self.options.events == "matches" and run.mode == "repeat" and not run.progress.reason:
            self.send(run, "Match finished")

    def ended(self, run, finished):
        """Treat blocked transitions and safety limits as attention events. F8 stays quiet."""
        if run.cancel.is_set():
            return
        p = run.progress
        limit = p.options.loss_streak
        if limit and p.loss_streak >= limit:
            title = "Loss streak limit reached"
        elif p.options.pearls and p.missing_rewards >= 3 and not run.task_complete:
            title = "Pearl rewards unreadable"
        elif p.options.resource in ("gems", "gold") and p.missing_rewards >= 3 and not run.task_complete:
            title = "Currency rewards unreadable"
        elif p.finish_requested:
            title = "Finished on request"
        elif not finished or not run.task_complete:
            title = "Needs attention"
        else:
            title = "Queue complete" if run.queue_position else "Run complete"
        problem = title in (
            "Loss streak limit reached",
            "Needs attention",
            "Pearl rewards unreadable",
            "Currency rewards unreadable",
        )
        if problem or self.options.events != "issues":
            self.send(run, title, problem=problem, final=True)

    def close(self):
        """Let an in-flight delivery finish without delaying the stop key or GUI."""
        self.pool.shutdown(wait=False)
