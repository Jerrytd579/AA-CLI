"""Recover from temporary window changes, known menus and verified lobby returns."""

from math import dist

from aa_cli.config.commands import CURRENCY_LEVELS, RESOURCES
from aa_cli.config.levels import MISTY_ROUTES, run_catalog
from aa_cli.desktop.control import active_time
from aa_cli.desktop.driver import WindowChanged
from aa_cli.gameplay.checkpoints import save_progress
from aa_cli.gameplay.errors import LobbyReturn, PreviewInterrupted, ReplayReturn
from aa_cli.gameplay.goals import FarmProgress
from aa_cli.navigation.spawn import close_settings, fast_panel, has_settings
from aa_cli.vision.field import MatchOver
from aa_cli.vision.reading import is_reference_frame, read_key, supports_lines
from aa_cli.vision.signals import confirmed_lobby


def recheck_interrupted_input(run):
    """Discard a stale preview, keeping each delivered press for a fresh counter read."""
    run.preview_base = run.preview_count = None
    run.recheck_preview = True
    run.retry_receipts.update(run.held_clicks)
    if run.unresolved_click:
        run.retry_receipts.add(run.unresolved_click[0])


def resume_field_window(run, change):
    """Keep tower receipts through a move, resize or temporary switch to another app.

    The driver has already released held inputs. A simple focus interruption
    only needs two guard checks. For new bounds, reuse the stable measurements
    used in navigation, bound to the original window. In either case the
    caller starts a fresh observation instead of replaying a mouse press.
    """
    if run.visual_mode is not True:
        raise change
    deadline = active_time(run) + 90
    if change.kind == "focus":
        run.note("Waiting for Roblox focus. Keeping confirmed tower positions")
    stable = 0
    while stable < 2:
        if active_time(run) >= deadline:
            raise change
        if change.kind in ("moved", "resized", "bounds", "inactive", "hidden", "capture"):
            run.recover_window(change, deadline, field=True)
            break
        if change.kind != "focus":
            raise change
        run.wait(0.25)
        try:
            run.desktop.guard()
            stable += 1
        except WindowChanged as latest:
            change = latest
            stable = 0
    run.rescan = True
    run.words = []
    recheck_interrupted_input(run)
    run.note("Roblox ready. Reading the field again")


def close_field_settings(run, frame):
    """Close only the titled game Settings panel, using the normal verified X.

    The close routine reads two more frames with expect_settings=True, just
    like an intentional Spawn or Vote to Lose action. Those reads must not
    start a second close loop.
    """
    if not supports_lines(run.reader):
        return False
    # Only text in the Settings header can identify this panel. A word
    # elsewhere in the scene or another dark dialog is insufficient.
    words = fast_panel(frame, run.reader, closing=True)
    if not words or not has_settings(words):
        return False
    run.frame = frame
    close_settings(run, words)
    run.recheck_preview = True
    if run.preview_base is not None:
        raise PreviewInterrupted("Settings closed. Reselecting the unit")
    return True


# An unexpected lobby is different from a normal results page. Only
# restart modes that have a known entry route and an explicit Repeat.
MAX_REENTRIES = 2
# Expand each supported command once. A custom level ending in "Infinite"
# or "Act 1" must never inherit another level's launch permissions.
STANDARD_REENTRY = frozenset(
    level
    for command, level in run_catalog().items()
    if command.split()[0] in {"story", "legend", "infinite", "raid", "stadium", "mansion"}
)
EVENT_REENTRY = frozenset(
    {
        "Dungeon",
        "Summer Hunt",
        "Challenge",
        "Daily Challenge",
        *MISTY_ROUTES.values(),
    }
)


def repeat_field(run):
    """Return whether this active field may resume from a confirmed lobby."""
    return (
        run.mode == "repeat"
        and run.visual_mode
        and run.phase in ("placing", "abilities")
        and (run.level in STANDARD_REENTRY or run.level in EVENT_REENTRY)
    )


def handle_disconnect(run, words):
    """Respond only to a central heading, never to player chat mentioning a disconnect."""
    if not any(
        abs(w.x - 0.5) < 0.14 and 0.16 < w.y < 0.76 and w.text.strip().casefold() == "disconnected"
        for w in words
    ):
        return
    if not repeat_field(run) or run.progress.finish_requested:
        raise ValueError("Disconnected. This command does not automatically re-enter the match.")
    if run.lobby_retries >= MAX_REENTRIES:
        raise ValueError("Disconnected. Re-entry limit reached.")
    point = reconnect_target(words)
    if point is None:
        raise ValueError("Disconnected. Both Leave and Reconnect must be visible.")
    reconnect(run, point)
    raise LobbyReturn("Reconnected to lobby")


def read_currencies(run):
    """Compare two result panels without changing the pointer or clicking through rewards."""
    from aa_cli.vision.rewards import agreed_gains, sheet_gains

    if not run.visual_mode or not is_reference_frame(run.frame) or not supports_lines(run.reader):
        return {}
    mansion = run.level == "Infinity Castle"
    try:
        first = sheet_gains(run.frame, run.reader, mansion=mansion)
        if not first[1]:
            return {}
        run.wait(0.2)
        return agreed_gains(first, sheet_gains(run.desktop.capture(), run.reader, mansion=mansion))
    except InterruptedError:
        raise
    except (OSError, ValueError, RuntimeError):
        # A failed read cannot invent credit or erase an already verified result.
        return {}


def credit_currencies(run):
    """Keep one receipt per newly finished field, even if its title is read again."""
    progress = run.progress
    target = progress.options.resource
    if (
        run.level not in CURRENCY_LEVELS
        or getattr(run, "currency_gains", None) is not None
        or not getattr(run, "standard_play", False)
        or not (target in ("gems", "gold") or getattr(run, "track_history", False))
    ):
        return
    gains = run.currency_gains = read_currencies(run)
    progress.currencies(gains)
    if gains:
        run.note("Confirmed rewards | " + " | ".join(f"+{n:,} {name}" for name, n in gains.items()))
    if target in ("gems", "gold") and target not in gains and not progress.reason:
        run.note(f"{RESOURCES[target]} reward unreadable ({progress.missing_rewards}/3). No credit added")


def complete_match(run, result):
    """Record one actual result and choose the existing Play exit when a goal is met."""
    if getattr(run, "recovery_stats", None) is not None:
        run.recovery_stats.close(run, "Result")
    # Next and XP Progress can be legible before the title is read. Check
    # the header of this same confirmed result, even outside Dungeons.
    if (
        str(result) == "Match results"
        and is_reference_frame(getattr(run, "frame", None))
        and callable(getattr(getattr(run, "reader", None), "line", None))
    ):
        title = read_key(run.reader, run.frame, (145, 150, 495, 220), 0.50)
        if "defeat" in title or "lost" in title:
            result = MatchOver("Defeat")
        elif "victory" in title:
            result = MatchOver("Victory")
    interrupted = None
    run.result_confirmed = True
    # Repeat resets the field before dismissing the previous summary.
    # A final match can switch to Play without another field reset. Give
    # this new result its own Next click, even on Finish or a met goal.
    run.result_advanced = False
    if getattr(run, "level", None) == "Heaven's Stadium Climb":
        run.last_stadium_floor = getattr(run, "stadium_floor", None)
    run.completed += 1
    run.lobby_retries = 0
    if isinstance(getattr(run, "progress", None), FarmProgress):
        run.progress.record(result, run.completed)
        try:
            credit_currencies(run)
        except InterruptedError as exc:
            # F8 during the second read still leaves one genuine match.
            # Save its counters without awarding an unverified amount.
            interrupted = exc
        if run.progress.reason:
            run.note(run.progress.reason)
            # Every route already knows how to finish one Play command.
            # Reuse that cleanup and leave the immutable start options intact.
            run.mode = "play"
    run.task_complete = run.mode == "play"
    if (
        isinstance(getattr(run, "progress", None), FarmProgress)
        and run.progress.options.resource in ("gems", "gold")
        and run.progress.missing_rewards >= 3
    ):
        run.task_complete = False
    run.save_match(result)
    save_progress(run)
    if interrupted is not None:
        raise interrupted
    if getattr(run, "site_memory", None) is not None and run.visual_mode:
        run.site_memory.remember(
            run.level, run.coverage, run.manager.towers, run.units, refusals=run.refused_sites
        )
    # Summer sends its alert after checking the earnings. The Daily also
    # ends automatically on success, so it needs only the end alert.
    if (
        getattr(run, "alerts", None)
        and run.level != "Summer Hunt"
        and (run.level != "Daily Challenge" or run.progress.loss_streak)
    ):
        run.alerts.match(run)
    return result


def prepare_reentry(run, interruption):
    """Forget field evidence after two confirmed lobby views. Keep the selected route."""
    from aa_cli.navigation.lobby import LobbyScan

    if not isinstance(interruption, ReplayReturn):
        run.save_match(interruption)
    run.recovery_stats.begin(run, interruption)
    if run.cancel.is_set() is True:
        raise InterruptedError("Stopped before re-entry")
    if run.mode != "repeat" or run.progress.finish_requested or run.lobby_retries >= MAX_REENTRIES:
        raise interruption
    run.lobby_retries += 1
    run.recovery_stats.retry()
    run.note(f"Lobby confirmed twice. Re-entering {run.level} ({run.lobby_retries}/{MAX_REENTRIES})")
    run.reset_match()
    run.last_stadium_floor = None
    run.frame = None
    run.solo = run.start_options.solo
    run.navigating = True
    run.lobby_scan = LobbyScan()


def repeat_route(run, route):
    """Restart an event's own entry path without nesting another match loop."""
    while True:
        try:
            return route(run)
        except LobbyReturn as interruption:
            prepare_reentry(run, interruption)


def reconnect_target(words):
    """Identify the full Disconnected dialog and return its Reconnect point."""

    def find(label):
        """Require one matching label in the central dialog region."""
        matches = [
            w
            for w in words
            if w.text.strip().casefold() == label and 0.15 < w.x < 0.85 and 0.16 < w.y < 0.84
        ]
        return matches[0] if len(matches) == 1 else None

    title, leave, reconnect = map(find, ("disconnected", "leave", "reconnect"))
    if not (title and leave and reconnect):
        return None
    if (
        abs(title.x - 0.5) < 0.14
        and title.y + 0.08 < reconnect.y
        and abs(leave.y - reconnect.y) < 0.03
        and leave.x < 0.5 < reconnect.x
    ):
        return reconnect.x, reconnect.y


def reconnect(run, point, *, recovering=False):
    """Send a single verified request and wait for the lobby before discarding the old field."""

    run.recovery_stats.begin(run, disconnect=True)
    generation = run.control.generation if recovering else None

    def verify(frame):
        """Re-read the dialog under the cursor and reject a moved control."""
        fresh = reconnect_target(run.reader(frame))
        if run.cancel.is_set() or run.progress.finish_requested:
            return False
        if recovering and (run.control.generation != generation or not run.desktop.controls_released()):
            return False
        return fresh is not None and dist(fresh, point) < 0.018

    run.note("Disconnected. Checking Reconnect and Leave controls")
    try:
        if not run.desktop.confirmed_click(point, verify):
            if recovering:
                return False
            raise ValueError("Reconnect dialog changed. Click withheld.")
    except WindowChanged as change:
        if not change.press_sent:
            raise
        # A press may have reached the client. Wait for the lobby
        # instead of reissuing the request on a changed screen.
        resume_field_window(run, change)
    deadline = active_time(run) + 90
    confirmed = 0
    while active_time(run) < deadline:
        run.wait(0.75)
        try:
            frame = run.desktop.capture()
        except WindowChanged as change:
            resume_field_window(run, change)
            confirmed = 0
            continue
        confirmed = confirmed + 1 if confirmed_lobby(frame, run.reader) else 0
        if confirmed == 2:
            return True
    raise ValueError("Reconnect sent once. Lobby not confirmed, old coordinates discarded.")
