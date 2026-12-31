"""Resume an interrupted live task without replaying its last input.

Only a failed walk before launch or a recoverable field error reaches this
module. The worker keeps the original mode, queue position and match records
while it checks the screen. Results go back to the mode that owns the match.
"""

import logging

from aa_cli.config.levels import MISTY_ROUTES
from aa_cli.desktop.control import InputControl
from aa_cli.desktop.driver import WindowChanged
from aa_cli.desktop.viewport import proportional
from aa_cli.gameplay.errors import LobbyReturn, ReplayReturn
from aa_cli.gameplay.handoff import lobby_ready
from aa_cli.gameplay.idle import wait_for_recovery
from aa_cli.gameplay.overview import overview_visible
from aa_cli.gameplay.recovery import (
    MAX_REENTRIES,
    STANDARD_REENTRY,
    recheck_interrupted_input,
    reconnect,
    reconnect_target,
    repeat_field,
)
from aa_cli.gameplay.watchdog import fingerprint
from aa_cli.navigation.movement import WalkBlocked
from aa_cli.navigation.selector import chooser, require_clear, room_menu
from aa_cli.navigation.spawn import gear_visible, panel_visible
from aa_cli.vision.ballot import ballot, pair
from aa_cli.vision.field import MatchOver, blackout
from aa_cli.vision.reading import FrameReader, supports_lines
from aa_cli.vision.signals import (
    central_notice,
    confirmed_lobby,
    field_visible,
    invitation,
    lobby_surface,
    persistent_unit,
    player_profile,
    selection_count,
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
        or run.uncounted_slots
    )


def allowed_views(run, attempts, *, entry, selector):
    """Limit recovery to transitions the interrupted route can already handle."""
    if entry:
        if run.level == "Summer Hunt":
            return {"lobby", "summer"}
        if run.level in MISTY_ROUTES.values():
            return {"lobby", "misty"}
        if run.level == "Heaven's Stadium Climb":
            return {"lobby", "stadium"}
        return {"lobby", "selector"} if selector else {"lobby"}
    views = {"result"}
    if repeat_field(run) and run.lobby_retries < MAX_REENTRIES:
        views.update(("lobby", "reconnect"))
    if attempts < MAX_RETRIES and run.uncounted_slots <= run.uncounted_sites.keys():
        views.add("field")
        if run.phase == "opening" and not has_positions(run) and not run.saw_start:
            views.add("opening")
    return views


def same_event(run, frame, words=None):
    """Keep recovery on the named field that was verified before the interruption."""
    if run.level in MISTY_ROUTES.values():
        from aa_cli.modes.misty import field_title

        stage = getattr(run, "misty_stage", None)
        if stage:
            text = run.reader(frame) if words is None else words
            return field_title(frame, run.reader, text, launched=stage) == stage
    if run.level == "Heaven's Stadium Climb":
        from aa_cli.vision.stadium import active_floor

        target = getattr(run, "stadium_target", None)
        floor = target or getattr(run, "stadium_floor", None)
        if floor:
            view = active_floor(frame, run.reader, solo=bool(run.solo and (target or pair(frame))))
            return bool(view and view[0] == floor)
    return True


def read_view(run, frame, allowed):
    """Describe a single screen without clicking, walking, changing menus or voting."""
    if blackout(frame):
        return None
    if central_notice(frame):
        point = reconnect_target(run.reader(frame)) if "reconnect" in allowed else None
        return ("reconnect", point) if point else None
    if "result" in allowed:
        try:
            run.check_match_end(frame)
        except MatchOver as result:
            return "result", str(result)
        if len(allowed) == 1:
            return None
    # A missing event label can already trigger a full text pass. Give
    # the lobby checks those same words without sharing anything with
    # the independent second capture in stable_view.
    reader = FrameReader(frame, run.reader) if supports_lines(run.reader) else run.reader
    if "summer" in allowed:
        from aa_cli.modes.summer import at_circle
        from aa_cli.vision.signals import mode_dialog

        # The menu can finish opening just after the walk timed out.
        # Confirm it twice and let the usual entry code recheck the choice.
        if mode_dialog(frame, reader):
            return "summer", None
        # The sign can occupy the same area as a match title. Recognize
        # the named pad twice and let the entrance recheck before moving.
        if at_circle(frame, reader):
            return "summer", "circle"
    if "misty" in allowed:
        from aa_cli.modes.misty import menu_state

        menu = menu_state(frame, reader)
        if menu:
            return "misty", menu
    if "stadium" in allowed:
        from aa_cli.modes.stadium import menu_state as stadium_menu

        menu = stadium_menu(frame, reader)
        if menu:
            return "stadium", menu
    if (
        panel_visible(frame)
        or invitation(frame)
        or tower_close_visible(frame)
        or player_profile(frame, reader)
    ):
        return None
    if pair(frame):
        # A minimap walk can fail before the first Ready vote. Only the
        # ordinary opening handler may re-read and answer that same prompt.
        if "opening" in allowed and gear_visible(frame) and not lobby_surface(frame):
            prompt = ballot(frame, reader)
            if prompt and prompt[0] == "start" and same_event(run, frame):
                return "opening", prompt[1]
        return None
    # Stadium can show a red base bar instead of the usual green health
    # bar. Require its named active floor and the same hotbar in that case.
    stadium_field = (
        "field" in allowed
        and run.level == "Heaven's Stadium Climb"
        and getattr(run, "stadium_floor", None)
        and same_event(run, frame)
    )
    if stadium_field or field_visible(frame, gear_visible(frame)):
        if "field" not in allowed or overview_visible(frame, reader):
            return None
        # Reject a frozen picture or wrong team before expensive text or
        # terrain work. Repeat can still recognize the disconnect dialog
        # even when it covers the hotbar or the game stops drawing.
        slots = tuple(card.slot for card in visible_cards(frame))
        usable = (
            bool(slots)
            and (not run.initial or slots == tuple(card.slot for card in run.initial))
            and not (run.field_watch.frozen and fingerprint(frame) == run.field_watch.picture)
        )
        if not usable and "reconnect" not in allowed:
            return None
        words = reader(frame)
        point = reconnect_target(words)
        if point:
            return ("reconnect", point) if "reconnect" in allowed else None
        require_clear(words)
        if not usable or (not stadium_field and not same_event(run, frame, words)):
            return None
        if has_positions(run) and (run.map_frame is None or run.field_shift(frame)):
            return None
        return "field", slots
    if "lobby" not in allowed:
        return None
    words = reader(frame)
    point = reconnect_target(words)
    if point:
        return ("reconnect", point) if "reconnect" in allowed else None
    require_clear(words)
    if room_menu(words, frame):
        return ("selector", None) if "selector" in allowed else None
    if not chooser(words) and lobby_surface(frame, words) and lobby_ready(frame, reader):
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
    previous = first = None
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
        if first is None:
            first = frame
        previous = current
    run.frame = frame
    if current[0] == "field" and run.uncounted_slots:
        slot = min(run.uncounted_slots)
        site, known, before = run.uncounted_sites[slot]
        if slot not in current[1] or site in run.used:
            return None
        if not known and not persistent_unit(before, first, frame, site):
            return None
        return "receipt", slot
    return current


def inspect_receipt(run, slot):
    """Reopen a card on a stable field. Never press a world point to test a purchase.

    A previous fraction must advance exactly once with the same denominator.
    Without a fraction, require a fresh match, a new persistent object at
    the one possible location and two readings of the new personal count.
    """
    site, known, _ = run.uncounted_sites[slot]
    card = next((card for card in run.initial if card.slot == slot), None)
    desktop = run.desktop
    window, box, generation = desktop.window, desktop.box, run.control.generation

    def safe():
        """Reject an observation spanning a pause, handoff, window change or stop."""
        desktop.guard()
        return (
            desktop.window == window
            and desktop.box == box
            and run.control.generation == generation
            and desktop.controls_released()
            and not run.progress.finish_requested
            and not run.cancel.is_set()
        )

    def visible(frame):
        """Confirm the same unobstructed hotbar after hovering over its card."""
        return safe() and read_view(run, frame, {"field"}) is not None and safe()

    if not card or not safe() or not desktop.confirmed_click((card.x, card.y), visible):
        return False
    last = None
    try:
        for _ in range(2):
            run.wait(0.18)
            frame = desktop.capture()
            run.check_match_end(frame)
            if (
                not safe()
                or blackout(frame)
                or central_notice(frame)
                or panel_visible(frame)
                or pair(frame)
            ):
                return False
            if invitation(frame) or tower_close_visible(frame) or not run.preview_stable(run.frame, frame):
                return False
            count = selection_count(frame, run.reader, slot)
            if not count or count[0] != run.placed[slot] + 1 or (known and count[1] != known[1]):
                return False
            if last and last != count:
                return False
            last = count
    finally:
        if safe():
            desktop.deselect()
    if not safe():
        return False
    # An outstanding press from another slot still owns its own evidence.
    pending, unresolved = run.pending_attempt, run.unresolved_click
    run.card_counts[slot] = last
    run.record_tower(slot, site, proof=frame)
    if pending and pending[0] != slot:
        run.pending_attempt = pending
    run.unresolved_click = unresolved
    run.retry_receipts.discard(slot)
    run.placement_retries.pop(slot, None)
    run.note(f"Recovery | Slot {slot} placement confirmed twice at {last[0]}/{last[1]}")
    return True


def replay_eligible(run):
    """Only watch a new, completed live Repeat, never an old result or an inventory route."""
    return (
        isinstance(getattr(run, "control", None), InputControl)
        and run.control.stall_limit is not None
        and run.mode == "repeat"
        and run.phase == "replay"
        and run.standard_play
        and run.completed > 0
        and run.lobby_retries < MAX_REENTRIES
        and (run.level in STANDARD_REENTRY or run.level == "Summer Hunt")
        and run.can_wait()
    )


def replay_lobby(run):
    """Leave replay once. Preserve a missing Summer payout as unreadable before re-entry."""
    if run.level == "Summer Hunt":
        from aa_cli.modes.summer_rewards import check_reward

        if check_reward(run, None):
            raise InterruptedError(run.progress.reason)
    raise ReplayReturn("Lobby confirmed between matches")


def replay_interrupted(run, frame):
    """Give a possible lobby or disconnect two fresh checks before any continuation click.

    A transient view consumes this iteration only. Never use an old result
    button after a new capture. Public matchmaking can leave the lobby
    visible while searching, so an ordinary lobby cannot relaunch it.
    """
    if not replay_eligible(run):
        return False
    if central_notice(frame):
        words = run.reader(frame)
        if reconnect_target(words):
            allowed = {"reconnect"}
        else:
            # Withhold the previous buttons even on a partially loaded disconnect.
            return any(w.text.strip().casefold() == "disconnected" for w in words)
    elif not run.multiplayer and confirmed_lobby(frame, run.reader):
        allowed = {"lobby"}
    else:
        return False
    view = stable_view(run, allowed, run.desktop.box[2:])
    if view and replay_eligible(run):
        if view[0] == "lobby" or reconnect(run, view[1], recovering=True):
            replay_lobby(run)
    return True


def wait_for_view(run, error, attempts, *, entry=False, selector=False, replay=False):
    """Try a short rescan once, then watch for a safe transition without moving."""
    if not run.can_wait():
        raise error
    phase, navigating = run.phase, run.navigating
    limit = run.control.stall_limit
    allowed = allowed_views(run, attempts, entry=entry, selector=selector)
    if replay:
        if not replay_eligible(run):
            raise error
        # The old wave may still be visible behind results. Only a fresh
        # opening ballot or a verified trip back through the lobby is safe.
        allowed = {"opening", "reconnect"}
        if not run.multiplayer:
            allowed.add("lobby")
    run.recovery_stats.begin(run, error)
    original = run.desktop.window
    original_size = run.desktop.box[2:]
    inspections = {}

    def probe():
        """Discard transient read failures. A lost player or a stop ends this worker."""
        if run.desktop.window != original or run.desktop.window_pid(original.hwnd) != original.pid:
            raise InterruptedError("Original Roblox player closed")
        try:
            view = stable_view(run, allowed, original_size)
            if view and view[0] == "receipt":
                slot = view[1]
                if inspections.get(slot, 0) >= MAX_RETRIES:
                    allowed.discard("field")
                    return None
                inspections[slot] = inspections.get(slot, 0) + 1
                if inspect_receipt(run, slot):
                    if not run.uncounted_slots:
                        run.wait(0.25)
                        return stable_view(run, allowed, original_size)
                elif inspections[slot] >= MAX_RETRIES:
                    allowed.discard("field")
                    run.note("Placement still unclear. Watching for results or a permitted lobby return")
                # A hotbar selection changes the screen. Check the clean
                # field again before handing control back to the worker.
                return None
            return view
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
    run.recovering = True
    try:
        view = None
        if attempts == 0:
            run.note(f"Recovery | Rechecking the game | {error}")
            run.wait(1)
            view = probe()
        waiting = False
        while True:
            if view is None:
                if not waiting:
                    reason = run.blocked_report(error)
                    if replay:
                        reason = f"Watching for a new opening after Replay | {reason}"
                    elif attempts >= MAX_RETRIES:
                        reason = f"Retry limit reached. Watching for results | {reason}"
                    elif not entry and "field" not in allowed:
                        reason = f"Unconfirmed placement. Watching for results | {reason}"
                    run.note(reason)
                    if run.alerts:
                        run.alerts.send(run, "Waiting for recovery", problem=True)
                    waiting = True
                view = wait_for_recovery(run, probe=probe)
                if view is None:
                    raise InterruptedError(run.message)
            if view[0] != "reconnect":
                break
            if reconnect(run, view[1], recovering=True):
                view = "lobby", None
                break
            # Hover changed before the button went down. No request went out.
            view = None
        if waiting and run.alerts and run.alerts.options.events != "issues":
            run.alerts.send(run, "Recovery confirmed")
    finally:
        run.phase, run.navigating = phase, navigating
        run.recovering = False
        run.control.watch_input(limit)

    if not run.can_wait():
        raise InterruptedError("Recovery stopped")
    run.words = []
    run.rescan = True
    kind, detail = view
    if replay:
        if kind == "lobby":
            replay_lobby(run)
        run.prestart = run.launched_match = True
        run.recovery_stats.retry()
        run.note("Replay | fresh opening confirmed twice")
        return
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
    run.recovery_stats.retry()
    run.field_retries += 1
    run.field_watch.reset_timers()
    run.last_wave_read = None
    run.wave_probe_at = 0
    run.navigating = False
    run.next_idle_jump = None
    recheck_interrupted_input(run)
    run.empty_passes.clear()
    if has_positions(run):
        return mapped
    # The avatar may have moved partway. Rebuild from where it is now,
    # without reusing opening arrows or replaying an old key hold.
    run.walk_checked = run.opening_scan_done = True
    run.walk_distance = None
    run.opening_road = run.early_route = run.before_spawn = None
    run.route_samples = []
    run.rejected.clear()
    run.terrain_checks.clear()
    run.refused_sites.clear()
    run.unverified.clear()
    run.crowded_sites.clear()
    run.site_misses.clear()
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
            run.recovery_stats.retry()
            attempts += 1
            run.lobby_scan = LobbyScan(walk_retry=attempts)
            run.desktop.last_lobby_click = None
