"""Resume an interrupted live task without replaying its last input.

Only a failed walk before launch or a recoverable field error reaches this
module. The worker keeps the original mode, queue position and match records
while it checks the screen. Results go back to the mode that owns the match.
"""

import logging

from aa_cli.desktop.driver import WindowChanged
from aa_cli.desktop.viewport import proportional
from aa_cli.gameplay.errors import LobbyReturn
from aa_cli.gameplay.handoff import lobby_ready
from aa_cli.gameplay.idle import JUMP_INTERVAL, keep_alive
from aa_cli.gameplay.overview import overview_visible
from aa_cli.gameplay.recovery import MAX_REENTRIES, repeat_field
from aa_cli.navigation.movement import WalkBlocked
from aa_cli.navigation.selector import chooser, require_clear, room_menu
from aa_cli.navigation.spawn import gear_visible, panel_visible
from aa_cli.vision.ballot import ballot, pair
from aa_cli.vision.field import MatchOver, blackout
from aa_cli.vision.signals import (
    central_notice,
    field_visible,
    invitation,
    lobby_surface,
    player_profile,
    tower_close_visible,
    visible_cards,
)

logger = logging.getLogger(__name__)
MAX_RETRIES = 3


def has_positions(run):
    """Even one pending receipt ties its world point to the old camera."""
    return bool(
        run.used
        or run.manager.towers
        or any(run.placed.values())
        or run.unresolved_click
        or run.held_clicks
        or run.pending_attempt
    )


def allowed_views(run, attempts, *, entry, selector):
    """Limit recovery to transitions the interrupted route can already handle."""
    if entry:
        return {"lobby", "selector"} if selector else {"lobby"}
    views = {"result"}
    if repeat_field(run) and run.lobby_retries < MAX_REENTRIES:
        views.add("lobby")
    if attempts < MAX_RETRIES and not run.uncounted_slots:
        views.add("field")
        if run.phase == "opening" and not has_positions(run) and not run.saw_start:
            views.add("opening")
    return views


def read_view(run, frame, allowed):
    """Describe a single screen without clicking, walking, changing menus or voting."""
    if blackout(frame) or central_notice(frame):
        return None
    if "result" in allowed:
        try:
            run.check_match_end(frame)
        except MatchOver as result:
            return "result", str(result)
    if (
        panel_visible(frame)
        or invitation(frame)
        or tower_close_visible(frame)
        or player_profile(frame, run.reader)
    ):
        return None
    if pair(frame):
        # A minimap walk can fail before the first Ready vote. Only the
        # ordinary opening handler may re-read and answer that same prompt.
        if "opening" in allowed and gear_visible(frame) and not lobby_surface(frame):
            prompt = ballot(frame, run.reader)
            if prompt and prompt[0] == "start":
                return "opening", prompt[1]
        return None
    if field_visible(frame, gear_visible(frame)):
        if "field" not in allowed or overview_visible(frame, run.reader):
            return None
        require_clear(run.reader(frame))
        slots = tuple(card.slot for card in visible_cards(frame))
        if not slots or (run.initial and slots != tuple(card.slot for card in run.initial)):
            return None
        if has_positions(run) and (run.map_frame is None or run.field_shift(frame)):
            return None
        return "field", slots
    if "lobby" not in allowed:
        return None
    words = run.reader(frame)
    require_clear(words)
    if room_menu(words, frame):
        return ("selector", None) if "selector" in allowed else None
    if not chooser(words) and lobby_surface(frame, words) and lobby_ready(run, frame):
        return "lobby", None
    return None


def stable_view(run, allowed, original_size):
    """Require two matching observations across a short, interruptible settling period."""
    desktop = run.desktop
    desktop.guard()
    window, box = desktop.window, desktop.box
    generation = run.control.generation
    # Some clients stay at a nonstandard size after fitting. Honor that
    # original view, but never carry saved points across an aspect change.
    if box[2:] != original_size and not (proportional(original_size) and proportional(box[2:])):
        return None
    if not desktop.controls_released():
        return None
    previous = None
    for _ in range(2):
        if previous is not None:
            run.wait(0.4)
        frame = desktop.capture()
        current = read_view(run, frame, allowed)
        if current is None or (previous is not None and current != previous):
            return None
        desktop.guard()
        if (
            desktop.window != window
            or desktop.box != box
            or generation != run.control.generation
            or not desktop.controls_released()
            or run.progress.finish_requested
            or run.cancel.is_set()
        ):
            return None
        previous = current
    run.frame = frame
    return current


def wait_for_view(run, error, attempts, *, entry=False, selector=False):
    """Try a short rescan once. If blocked, keep jumping while watching for a safe transition."""
    if not run.can_wait():
        raise error
    phase, navigating = run.phase, run.navigating
    limit = run.control.stall_limit
    allowed = allowed_views(run, attempts, entry=entry, selector=selector)
    original = run.desktop.window
    original_size = run.desktop.box[2:]

    def probe():
        """Discard transient read failures. A lost player or a stop ends this worker."""
        if run.desktop.window != original or run.desktop.window_pid(original.hwnd) != original.pid:
            raise InterruptedError("Original Roblox player closed")
        try:
            return stable_view(run, allowed, original_size)
        except InterruptedError:
            raise
        except WindowChanged as change:
            if change.kind == "process":
                raise InterruptedError("Original Roblox player changed") from change
            if change.kind in ("moved", "resized") and change.observed:
                run.desktop.box = change.observed
        except (OSError, ValueError, RuntimeError):
            logger.debug("Waiting for a readable recovery view", exc_info=True)
        return None

    run.control.watch_input(None)
    run.navigating = False
    run.jump_fallback = True
    try:
        view = None
        if attempts == 0:
            run.note(f"Recovery | Rechecking the game | {error}")
            run.wait(1)
            view = probe()
        if view is None:
            reason = run.blocked_report(error)
            if attempts >= MAX_RETRIES:
                reason = f"Retry limit reached. Watching for results | {reason}"
            elif not entry and "field" not in allowed:
                reason = f"Unconfirmed placement. Watching for results | {reason}"
            run.note(reason)
            if run.alerts:
                run.alerts.send(run, "Waiting for recovery", problem=True)
            view = keep_alive(run, probe=probe)
            if view is None:
                raise InterruptedError(run.message)
            if run.alerts and run.alerts.options.events != "issues":
                run.alerts.send(run, "Recovery confirmed")
    finally:
        run.phase, run.navigating = phase, navigating
        run.jump_fallback = False
        run.control.watch_input(limit)

    if not run.can_wait():
        raise InterruptedError("Recovery stopped")
    run.words = []
    run.rescan = True
    kind, detail = view
    if kind == "result":
        raise MatchOver(detail)
    if not entry and kind == "lobby":
        raise LobbyReturn("Lobby confirmed during recovery")
    run.note(f"Recovery | {kind} confirmed twice. Resuming ({attempts + 1}/{MAX_RETRIES})")


def recover_field(run, error, *, mapped):
    """Return whether existing terrain must be reused instead of mapping an empty field."""
    if not run.visual_mode or run.loss_sent or run.result_confirmed:
        raise error
    if isinstance(error, WindowChanged) and error.kind not in (
        "moved",
        "resized",
        "focus",
        "inactive",
        "hidden",
        "capture",
        "bounds",
    ):
        raise error
    wait_for_view(run, error, run.field_retries)
    run.field_retries += 1
    run.navigating = False
    run.next_idle_jump = run.clock() + JUMP_INTERVAL
    run.preview_base = run.preview_count = None
    run.recheck_preview = True
    run.empty_passes.clear()
    run.retry_receipts.update(run.held_clicks)
    if run.unresolved_click:
        run.retry_receipts.add(run.unresolved_click[0])
    if has_positions(run):
        return mapped
    # The avatar may have moved partway. Rebuild from where it is now,
    # without reusing opening arrows or replaying an old key hold.
    run.walk_checked = run.opening_scan_done = True
    run.walk_distance = None
    run.opening_road = run.early_route = run.before_spawn = None
    run.route_samples = []
    run.rejected.clear()
    run.unverified.clear()
    run.crowded_sites.clear()
    run.extra_sites.clear()
    run.platforms.clear()
    run.ritual_site = None
    run.placement_stalls.clear()
    run.placement_retries.clear()
    return False


def enter_with_recovery(run, enter, *, selector=False):
    """Restart only a pre-launch walk from a verified lobby or a late stage selector."""
    from aa_cli.navigation.lobby import LobbyScan

    attempts = 0
    while True:
        try:
            return enter(run)
        except WalkBlocked as error:
            if attempts >= MAX_RETRIES or run.launched_match:
                raise
            wait_for_view(run, error, attempts, entry=True, selector=selector)
            attempts += 1
            run.lobby_scan = LobbyScan(walk_retry=attempts)
            run.desktop.last_lobby_click = None
