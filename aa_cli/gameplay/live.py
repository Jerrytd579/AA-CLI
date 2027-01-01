"""One live session and its match lifecycle.

Run is the shared state for a single worker. Its three method groups live
in observation.py (read the screen), positioning.py (map the field) and
placement.py (deploy units). They operate on this same Run instance.
The route begins at run(), enters play_field() for a match, and ends in
results handling. reset_match() clears field-specific evidence on replay.
The thread and its stop control live in session.py.
"""

import logging
import time
from collections import Counter, defaultdict
from math import cos, radians, sin
from uuid import uuid4

from PIL import Image, ImageChops, ImageDraw

from aa_cli.config.commands import RunOptions
from aa_cli.config.fixed import SIZE
from aa_cli.config.levels import MISTY_ROUTES
from aa_cli.config.plan import Plan
from aa_cli.desktop.control import InputControl, InputStalled, active_time
from aa_cli.desktop.driver import Desktop, WindowChanged
from aa_cli.desktop.viewport import describe, proportional
from aa_cli.gameplay.errors import CameraMismatch, LobbyReturn, PlacementBlocked, ReplayReturn
from aa_cli.gameplay.goals import FarmProgress
from aa_cli.gameplay.idle import STALL_LIMIT
from aa_cli.gameplay.observation import ObservationMixin
from aa_cli.gameplay.placement import PlacementMixin
from aa_cli.gameplay.positioning import PositioningMixin
from aa_cli.gameplay.recovery import (
    STANDARD_REENTRY,
    complete_match,
    prepare_reentry,
    repeat_route,
    resume_field_window,
)
from aa_cli.gameplay.recovery_stats import RecoveryStats
from aa_cli.gameplay.resume import recover_field
from aa_cli.gameplay.roster import hovered_unit, opening_unit, priority_unit
from aa_cli.gameplay.watchdog import FieldWatch
from aa_cli.navigation.journey import enter_match
from aa_cli.navigation.lobby import LobbyScan, check_walk, click_play
from aa_cli.navigation.movement import WalkBlocked, WalkMonitor
from aa_cli.navigation.party import solo_vote
from aa_cli.navigation.results import replay_match
from aa_cli.navigation.selector import chooser, room_menu
from aa_cli.navigation.spawn import (
    close_settings,
    countdown,
    field_wave,
    gear_visible,
    has_settings,
    panel_visible,
    settings_words,
    wave_number,
)
from aa_cli.storage.diagnostics import diagnostic
from aa_cli.vision.field import HudPending, MatchOver, blackout, menu_target
from aa_cli.vision.hotbar import portrait_templates
from aa_cli.vision.match_hud import BalanceProbe, CompactHUD
from aa_cli.vision.minimap import green_route
from aa_cli.vision.reading import Reader, is_reference_frame, supports_lines
from aa_cli.vision.signals import FIELD
from aa_cli.vision.templates import recognize

from .overview import Overview
from .squad import Manager, Unit, identify, is_income_unit

logger = logging.getLogger(__name__)


class Run(ObservationMixin, PositioningMixin, PlacementMixin):
    """State for one command. A repeat command can play many matches on this same worker."""

    def __init__(self, settings, level, cancel, mode="play", *, options=RunOptions(), plan=Plan()):
        """Store session options, cumulative dungeon spending and window history before
        starting match one.
        """
        self.settings = settings
        self.level = level
        self.cancel = cancel
        self.control = InputControl(cancel)
        self.mode = mode
        self.dungeon_keys_used = 0
        self.dungeon_clears = self.dungeon_purchases = self.dungeon_spent = 0
        self.chest_counts = None
        # Summer can temporarily change the solo flag while processing results.
        # A recording needs the original choices at both replay entry points.
        options.validate(level, mode)
        self.start_options = options
        self.progress = FarmProgress(options)
        self.queue_position = None
        self.checkpoint = None
        self.resuming_queue = False
        # This local identifier groups replays and queue tasks without recording a player name.
        self.session_id = uuid4().hex
        self.metrics = Counter()
        self.task_complete = False
        self.recovering = False
        self.summer_result = None
        self.alerts = None
        self.site_memory = None
        self.route_memory = None
        self.recovery_stats = RecoveryStats()
        self.key_limit = options.key_limit
        self.wave_goal = options.wave_goal
        self.solo = options.solo
        self.multiplayer = options.multiplayer
        self.hordes = options.hordes
        # reset_match builds both support clocks, including on the first field.
        # Give it the immutable plan before creating any per-match state.
        self.plan = plan
        self.placements_only = False
        self.positions_from = None
        self.recording = None
        self.report_path = None
        self.message = "Preparing"
        self.frame = None
        self.completed = 0
        self.last_stadium_floor = None
        self.lobby_retries = 0
        self.transitions = 0
        self.navigating = mode in ("play", "repeat")
        self.window_resumes = 0
        self.window_events = []
        self.dock_link = None
        self.walk_monitor = WalkMonitor()
        # Movement Mode belongs to the Roblox window and can outlive one
        # match. Keep its pending restoration across repeat transitions.
        self.keyboard_pending = False
        self.lobby_scan = LobbyScan()
        self.rescan = False
        self.reset_match()

    def clock(self):
        """Measure elapsed seconds and deadlines independently of changes to local time."""
        return time.monotonic()

    @property
    def standard_play(self):
        """Distinguish ordinary Play and Repeat commands from one-shot diagnostic runs."""
        return (
            self.mode in ("play", "repeat")
            and self.recording is None
            and not self.placements_only
            and not self.positions_from
        )

    def save_match(self, result):
        """Write one history row per completed match, tolerating a failed local log write."""
        if not getattr(self, "track_history", False) or self.match_saved:
            return
        from aa_cli.storage.history import match_record, save_match

        try:
            if self.summer_result is None:
                save_match(self, result)
            else:
                # The pink reward appears after Next, when Repeat has already
                # cleared the tower counters. Snapshot those counters now.
                self.summer_result.row = match_record(self, result)
            self.match_saved = True
        except (OSError, TypeError, ValueError):
            logger.warning("Could not save match history", exc_info=True)

    def reset_match(self):
        """Forget evidence from the previous field while retaining the chosen mode, plan and
        session totals.
        """
        self.match_started = time.monotonic()
        self.metrics.clear()
        self.match_saved = False
        self.currency_gains = None
        self.result_confirmed = False
        self.ritual_sent = False
        self.pending_ritual = None
        self.ritual_check_at = 0.0
        self.ritual_site = None
        self.adapt_check = 0.0
        self.goal_next = self.goal_attempts = 0
        self.loss_sent = self.loss_yes = self.loss_confirmed = False
        self.result_advanced = False
        # References belong to one camera view. A replay may spawn somewhere else even on
        # the same map, so start without any usable world coordinates.
        self.map_frame = None
        self.terrain_pair = None
        self.field_backup = self.verified_field = None
        self.next_field_sample = 0
        self.camera_recoveries = 0
        self.field_retries = 0
        self.field_watch = FieldWatch()
        self.empty_passes = Counter()
        self.retry_receipts = set()
        self.uncounted_slots = set()
        self.uncounted_sites = {}
        self.remapped_empty_field = False
        self.next_idle_jump = None
        self.idle_input_stamp = None
        self.direct_scan = False
        self.next_field_detail = None
        self.entering = self.mode in ("play", "repeat")
        self.phase = "entry"
        self.prestart = False
        self.overview = Overview(self)
        self.setup_start = None
        self.setup_times = {}
        self.early_route = None
        self.before_spawn = None
        self.route_samples = []
        self.initial = []
        self.visual_mode = False
        self.invites_closed = 0
        self.attempts = Counter()
        self.unverified = defaultdict(list)
        self.new_portraits = set()
        self.last_detail = -10.0
        self.zoom_tried = False
        self.pitch_retried = False
        self.camera_checks = []
        self.camera_before = None
        self.card_counts = {}
        self.counter_misses = Counter()
        self.crowded_sites = set()
        self.site_misses = defaultdict(Counter)
        self.extra_sites = {}
        self.platforms = {}
        self.funds_until = 0.0
        self.funds_watch = None
        self.balance_probe = BalanceProbe()
        # A click can be sent before the game displays a new counter. Retain the slot,
        # location and previous count until the outcome is known.
        self.unresolved_click = None
        self.click_count = None
        self.pending_attempt = None
        self.path_info = {}
        self.slot_retry_at = {}
        self.placement_retries = {}
        self.held_clicks = {}
        self.saw_start = False
        self.ready_since = None
        self.misty_stage = None
        self.stadium_floor = self.stadium_target = None
        self.stadium_defense_checked = False
        self.hordes_checked = False
        self.horde_attempts = 0
        self.next_horde_check = 0
        self.vote_state = None
        self.spawn_checked = False
        self.spawn_sent = False
        self.settings_requested = False
        self.recheck_preview = False
        self.lobby_probe_at = 0
        self.launched_match = False
        self.compact_hud = CompactHUD()
        self.coverage = None
        # A placement count refers to confirmed copies. Rejected sites, explicit game
        # limits and user-defined stopping points are separate kinds of evidence.
        self.placed = Counter()
        self.audited_max = Counter()
        self.preview_base = None
        # A card vote can consume a scheduled Auto press even while upgrades
        # own the mouse. Keep its real start and end times for this match only.
        self.last_summer_vote = None
        self.preview_count = None
        self.red_skips = Counter()
        self.rejected = defaultdict(set)
        self.terrain_checks = {}
        self.refused_sites = set()
        self.capped = set()
        self.planned_done = set()
        self.commander_targets = set()
        self.placement_stalls = Counter()
        self.reported_limits = {}
        self.used = set()
        self.opening_scan_done = False
        self.room_selection = self.lane_summary = ""
        self.lane_reading = None
        self.opening_road = None
        self.walk_checked = False
        self.walk_steps = 0
        self.walk_distance = None
        self.units = {}
        self.deferred = set()
        self.tooltip_checked = set()
        self.words = []
        self.hills = []
        # Each match gets a new set of tower objects and ability schedules. Reusing a
        # previous timer could trigger a support before the new group is ready.
        self.manager = Manager(self)
        self.wave_signature = None
        self.wave_probe_at = 0
        self.last_wave_number = None
        self.last_wave_change = None
        self.last_wave_read = None
        self.wave_changed = active_time(self, time.monotonic())

    def wait(self, seconds):
        """Pause in a way that lets the stop event interrupt long transitions."""
        if self.cancel.wait(seconds):
            raise InterruptedError("Stopped")
        # An ability deadline can be awaited inside a hover check. The
        # driver must unwind that action before waiting for the operator.
        if getattr(getattr(self, "desktop", None), "_inside_action", False):
            return
        self.control.checkpoint()
        # Unreadable frames can keep a retry loop alive indefinitely.
        # Unwind to recovery before sending another movement.
        self.control.check_stall()

    def note(self, message):
        """Send the same progress message to the worker log and the status display."""
        self.message = message
        logger.info("live %s | %s", self.level, message)

    def mark_setup(self, label):
        """Record when a setup stage first completed, even if it later needs a retry."""
        if self.setup_start is None or label in self.setup_times:
            return
        elapsed = round(time.monotonic() - self.setup_start, 2)
        self.setup_times[label] = elapsed
        logger.info("Setup | %s | %.2fs", label, elapsed)

    def window_description(self):
        """Describe the captured client so pixel measurements have a scale."""
        return describe(getattr(getattr(self, "desktop", None), "box", None))

    def snapshot(self, label, reason):
        """Save the current frame and the state needed to interpret the observation."""
        return diagnostic(
            self.settings,
            self.frame,
            label,
            {
                "source": "windows-live",
                "window": self.window_description(),
                "level": self.level,
                "reason": reason,
                "step": self.message,
                "phase": self.phase,
                "placements": dict(self.placed),
                "placement_attempts": dict(self.attempts),
                "invitations_closed": self.invites_closed,
                "visual_placement": self.visual_mode,
                "confirmed_caps": sorted(self.capped),
                "placement_limits": dict(self.reported_limits),
                "maxed_positions": [(t.slot, t.point) for t in self.manager.towers if t.maxed],
                "farm_upgrades": dict(self.overview.farm_upgrades),
                "team_upgrades": dict(self.overview.team_upgrades),
                "red_skips": dict(self.red_skips),
                "upgrades": self.overview.status,
                "transitions": self.transitions,
                "setup_seconds": self.setup_times,
                "path": self.path_info,
                "approach": self.lane_summary,
                "walk_steps": self.walk_steps,
                "lobby_seconds": self.lobby_scan.times,
                "window_events": self.window_events,
                "pointer_recoveries": self.control.recoveries,
                "walks": self.walk_monitor.events,
            },
        )

    def click_report(self, reason):
        """Mark action locations and preserve field evidence to explain a blocked run."""
        trace = getattr(self.desktop, "last_lobby_click", None)
        if self.map_frame is not None and self.phase in ("placing", "abilities", "overview"):
            # The lobby Play trace may be several waves old. Preserve the field
            # reference as well as the frame that failed the position check.
            current = self.snapshot("placement-blocked", reason)
            original = diagnostic(
                self.settings,
                self.map_frame,
                "field-reference",
                {"level": self.level, "phase": self.phase, "comparison": str(current)},
            )
            return f"{reason} | {current} | Reference {original}"
        if not isinstance(trace, dict) or "before" not in trace:
            label = "navigation-blocked" if self.navigating else "placement-blocked"
            return f"{reason} | {self.snapshot(label, reason)}"
        # Use the same frame that determined the menu result.
        after = self.frame if trace["clicked"] else None
        w, h = trace["before"].size
        canvas = Image.new("RGB", (3 * w, h + 32), "#212121")
        draw = ImageDraw.Draw(canvas)
        tx, ty = trace.get("analysis_target", trace["client_target"])
        physical = trace["client_target"]
        details = [reason]
        hover_title = "Hover"
        if "screen_actual" in trace:
            px, py = trace["screen_actual"]
            left, top, _, _ = trace["client_box"]
            actual = (px - left, py - top)
            details.append(f"Cursor {actual}, target {physical}")
            hover_title += f" | cursor {actual}"
        if "hover_changed_percent" in trace:
            change = f"{trace['hover_changed_percent']}% of button area changed"
            details.append(change)
            hover_title += " | " + change
        frames = [
            (f"Before | {trace['button']} target {physical}", trace["before"]),
            (hover_title, trace.get("hover")),
            ("After click", after),
        ]
        for i, (title, frame) in enumerate(frames):
            draw.text(
                (i * w + 8, 8),
                title if frame is not None else title + " unavailable",
                fill="white",
                font_size=15,
            )
            if frame is not None:
                canvas.paste(frame, (i * w, 32))
                if i < 2:
                    x, y = i * w + tx, 32 + ty
                    draw.rectangle((x - 35, y - 18, x + 35, y + 18), outline="yellow", width=2)
        info = {k: v for k, v in trace.items() if k not in ("before", "hover")}
        info.update(
            reason=reason,
            level=self.level,
            step=self.message,
            transitions=self.transitions,
            window_events=self.window_events,
            walks=self.walk_monitor.events,
        )
        path = diagnostic(self.settings, canvas, "lobby-click", info)
        return " | ".join([*details, str(path)])

    def recover_window(self, change, deadline=None, *, field=False):
        """Settle the window between actions. Only the outer field loop may request a refit.

        A capture deep inside a placement or upgrade may still have a target
        from an older view. Let that action unwind completely before refitting.
        """
        if not self.navigating and not field:
            raise change
        previous_step = self.message
        start = active_time(self, time.monotonic())
        if deadline is None:
            deadline = start + 90
        event = {
            "step": previous_step,
            "cause": change.kind,
            "detail": str(change),
            "expected_box": self.desktop.box,
            "observed_box": change.observed,
        }
        self.window_events.append(event)
        del self.window_events[:-12]
        self.note(f"Input paused | {change} Waiting for Roblox to settle")
        stable = inactive = 0
        last = None
        asked_focus = False
        original = self.desktop.window
        old_size = self.desktop.box[2:]
        needs_fit = False
        while active_time(self, time.monotonic()) < deadline:
            try:
                sample = self.desktop.recovery_sample(allow_replacement=not field)
                inactive = 0
                # A window being dragged can be readable at every step. Require three
                # identical measurements before trusting its coordinates again.
                stable = stable + 1 if sample == last else 1
                last = sample
                if stable >= 3:
                    window, box = sample
                    if field and window != original:
                        raise WindowChanged("process", "The original Roblox window changed.")
                    if needs_fit or box != self.desktop.box or window != original:
                        needs_fit = True
                        self.desktop.refit(box)
                        needs_fit = False
                        original = window
                        stable = 0
                    else:
                        self.desktop.guard()
                        if field:
                            # Fractions survive a move or a proportional resize.
                            # A different field of view needs a new map.
                            if self.desktop.window != original:
                                raise WindowChanged("process", "The original Roblox window changed.")
                            size = self.desktop.box[2:]
                            if size != old_size and not (proportional(old_size) and proportional(size)):
                                raise ValueError(
                                    "Roblox changed aspect ratio. Saved field clicks withheld."
                                )
                        self.window_resumes += 1
                        # The old text boxes belong to the previous screen. Force the
                        # caller to read the settled window before using any of them.
                        self.rescan = True
                        self.words = []
                        event.update(
                            recovered_box=box,
                            wait_seconds=round(active_time(self, time.monotonic()) - start, 2),
                        )
                        logger.info("Roblox ready | %s", event)
                        self.note(previous_step)
                        return
            except WindowChanged as exc:
                if field and exc.kind == "process":
                    raise
                change = exc
                stable = 0
                inactive = inactive + 1 if exc.kind == "inactive" else 0
                if not field and inactive >= 3 and not asked_focus:
                    self.desktop.restore_if_inactive()
                    asked_focus = True
            self.wait(0.15)
        event.update(
            last_issue=str(change), wait_seconds=round(active_time(self, time.monotonic()) - start, 2)
        )
        message = f"Roblox did not settle during {previous_step}. Last window check | {change}"
        if field:
            raise WindowChanged(change.kind, message, change.observed)
        raise ValueError(message)

    def remember_unit(self, slot, unit):
        """Apply terrain once per new reading. Later placement feedback may correct it."""
        previous = self.units.get(slot)
        self.units[slot] = unit
        if self.placed[slot] and (previous is None or previous.covers_lane != unit.covers_lane):
            self.rebuild_coverage()
        if self.plan.unit_rules:
            unit.terrain = self.plan.terrain_for(unit)
            if rule := self.plan.rule(unit):
                self.note(f"Unit rule | slot {slot} | " + " ".join(rule.command()[1:]))

    def refresh_priority_unit(self, slot, frame):
        """Recheck the printed strip away from opening animations and tooltips."""
        if not is_reference_frame(frame) or not supports_lines(self.reader):
            return
        current = self.units.get(slot, Unit())
        if current.rotation or is_income_unit(current.name) or current.name == "Shadow Sorcerer (Ritual)":
            return
        # Never reclassify a placed copy as an unused Ritual card.
        unit = priority_unit(frame, self.reader, slot, allow_ritual=not self.placed[slot])
        if unit is not None:
            self.remember_unit(slot, unit)
            self.deferred.discard(slot)
            if unit.name != "Shadow Sorcerer (Ritual)":
                self.note(f"Slot {slot} | hotbar confirmed {unit.name}")

    def quick_team(self, gallery):
        """Read the name strip once. Resolve unfamiliar terrain on first use."""
        if not supports_lines(self.reader) or self.frame.size != SIZE:
            return False
        if not self.initial or any(c.slot is None for c in self.initial):
            return False
        for card in self.initial:
            self.desktop.guard()
            slot = card.slot
            portrait = gallery.get(f"slot{slot}", {}).get("label", "")
            unit = opening_unit(self.frame, self.reader, slot, portrait)
            self.remember_unit(slot, unit)
            # A one-line hotbar may omit the form. Check the second
            # tooltip line before comparing it with a Mage's full title.
            if (
                not unit.name
                or unit.terrain == "unknown"
                or unit.name in ("Explosion Mage", "Water Goddess")
            ):
                self.deferred.add(slot)
        return True

    def inspect_card(self, slot, card, *, quick=False):
        """Check a first-use tooltip cheaply. Save broad text detection for retries."""

        def hover(point):
            """Roblox needs a motion event both to show and to dismiss the card."""
            self.desktop.aim(point)
            if hasattr(type(self.desktop), "nudge"):
                self.desktop.nudge()

        clean = self.frame
        hover((card.x, card.y))
        self.wait(0.21)
        fresh = self.desktop.capture()
        hover(self.neutral)
        if blackout(fresh):
            self.read()
            return
        unit = self.units[slot]
        if refined := hovered_unit(fresh, self.reader, slot, unit, self.plan.unit_rules):
            self.remember_unit(slot, refined)
            self.deferred.discard(slot)
            self.note(f"Slot {slot} | {refined.name or 'card'} tooltip | {refined.terrain} terrain")
            self.wait(0.08)
            return
        if quick:
            # Keep the fallback inspection available if this tooltip was
            # late or covered. The next placement pass takes a fresh frame.
            self.wait(0.08)
            return
        left = max(12, round(card.x * 800) - 185)
        box = (left, 230, min(788, left + 370), 515)
        difference = ImageChops.difference(clean.crop(box), fresh.crop(box)).convert("L")
        count = sum(difference.histogram()[34:])
        if count > 0.06 * difference.width * difference.height:
            words = self.reader(fresh.crop(box))
            old = {w.text.casefold() for w in self.words if 0.37 < w.y < 0.87}
            tip = [w for w in words if w.text.casefold() not in old]
            refined = identify(tip, unit.name)
            self.remember_unit(
                slot,
                Unit(
                    refined.name or unit.name,
                    refined.terrain if refined.terrain != "unknown" else unit.terrain,
                ),
            )
        self.deferred.discard(slot)
        self.wait(0.08)

    def identify_team(self):
        """Build the slot-to-unit mapping from portraits, card text and hover details."""
        gallery = recognize(self.frame, portrait_templates(self.settings.root))
        if self.quick_team(gallery):
            self.note(
                "Hotbar | " + ", ".join(f"{k} {u.name or 'checking on use'}" for k, u in self.units.items())
            )
            return
        clean_frame = self.frame
        # A tooltip is the small panel that appears over a hovered card. Subtract text
        # already present before the hover so a map label cannot become the unit name.
        base = {(w.text, round(w.x, 2), round(w.y, 2)) for w in self.words}
        for index, card in enumerate(self.initial, 1):
            slot = card.slot or index
            self.desktop.aim((card.x, max(0.68, card.y - 0.035)))
            self.wait(0.38)
            words = self.read()
            tip = [
                w
                for w in words
                if abs(w.x - card.x) < 0.28
                and 0.38 < w.y < card.y
                and (w.text, round(w.x, 2), round(w.y, 2)) not in base
            ]
            portrait = gallery.get(f"slot{slot}", {}).get("label", "")
            unit = identify(tip, "" if portrait == "unknown" else portrait)
            if not unit.name or unit.terrain == "unknown":
                w, h = self.frame.size
                box = (
                    round(max(0.02, card.x - 0.23) * w),
                    round(0.43 * h),
                    round(min(0.98, card.x + 0.23) * w),
                    round(card.y * h),
                )

                def detail(frame, region=box):
                    """Enlarge the same rectangle in the original and hovered pictures."""
                    crop = frame.crop(region)
                    return self.reader(
                        crop.resize((2 * crop.width, 2 * crop.height), Image.Resampling.LANCZOS)
                    )

                background = {word.text.casefold() for word in detail(clean_frame)}
                details = [word for word in detail(self.frame) if word.text.casefold() not in background]
                refined = identify(details, unit.name)
                if not unit.name:
                    unit.name = refined.name
                if unit.terrain == "unknown":
                    unit.terrain = refined.terrain
            self.remember_unit(slot, unit)
        self.desktop.aim(self.neutral)
        self.wait(0.25)
        self.note(
            "Hotbar | "
            + ", ".join(f"{i}: {u.name or 'unreadable'} ({u.terrain})" for i, u in self.units.items())
        )

    def run(self, *, offline=None, reader=None):
        """Choose a device or recording, dispatch the requested route and handle repetitions."""
        self.wait(0.05)
        # Playback has no Windows fallback, even on a Windows computer.
        continuing = (
            self.queue_position is not None and self.queue_position[0] > 1 and not self.resuming_queue
        )
        if not continuing:
            self.desktop = Desktop(self.cancel) if offline is None else offline
        else:
            # The queue already has a guard-checked player and a loaded text
            # reader. Do not bind a different player between two tasks.
            reader = self.reader
        if offline is None:
            self.desktop.dock = self.dock_link
            self.desktop.control = self.control
            self.desktop.navigating = lambda: self.navigating
        if self.mode in ("play", "repeat"):
            self.desktop.camera_check = self.camera_screen
        if offline is None and self.mode in ("play", "repeat", "area", "checkplay", "checkwalk"):
            self.note("Measuring Roblox and fitting the game window")
            try:
                self.desktop.fit()
            except WindowChanged as exc:
                self.recover_window(exc)
                self.desktop.fit()
        if self.window_description():
            self.note(self.window_description())
        if self.recording is not None:
            from aa_cli.storage.recording import RecordDesktop

            self.desktop = RecordDesktop(self.desktop, self.recording)
        self.reader = reader if reader is not None else Reader()
        # Queued tasks can reuse the recognition model. Attach this task's
        # counters even when the previous task used the same reader.
        if isinstance(getattr(self.reader, "metrics", None), Counter):
            self.reader.metrics = self.metrics
        if self.checkpoint:
            if self.resuming_queue:
                from .handoff import verify_resume_lobby

                verify_resume_lobby(self)
            self.checkpoint.begin(self)
        if self.mode == "area":
            from aa_cli.navigation.lobby import travel_area

            return travel_area(self)
        if self.mode == "checkwalk":
            return check_walk(self)
        if self.mode == "checkplay":
            words = self.read()
            if chooser(words):
                return "Stage chooser already open. Close it to test the Play button."
            if room_menu(words, self.frame) or any(
                "wave" in w.text.casefold() for w in words if w.y < 0.34
            ):
                return "Open the lobby to test the Play button."
            self.note("Checking Play once")
            _, opened = click_play(self)
            outcome = "Stage chooser detected" if opened else "Play click sent. Stage chooser unconfirmed"
            return self.click_report(outcome)
        if self.mode == "pick":
            target = menu_target(self.read(), self.level)
            self.desktop.click(target)
            return "Clicked the visible world name."
        if self.mode in ("play", "repeat"):
            # Only arm after binding the player and validating queue entry.
            # Diagnostics and playback must still return their report and exit.
            if offline is None and self.standard_play:
                self.control.watch_input(STALL_LIMIT)
                if self.settings is not None:
                    from aa_cli.storage.route_memory import RouteMemory
                    from aa_cli.storage.site_memory import SiteMemory

                    self.route_memory = RouteMemory.load(self.settings.root)
                    self.site_memory = SiteMemory.load(self.settings.root)
            # These modes own the transitions between rounds. Returning here keeps the
            # ordinary replay loop below from also acting on the same result screen.
            if self.level == "Summer Hunt":
                from aa_cli.modes.summer import farm

                return repeat_route(self, farm)
            if self.level in MISTY_ROUTES.values():
                from aa_cli.modes.misty import farm

                return repeat_route(self, farm)
            if self.level == "Dungeon Keys":
                from aa_cli.modes.dungeon.keys import collect

                return collect(self)
            if self.level == "Dungeon":
                from aa_cli.modes.dungeon.run import farm

                return farm(self)
            if self.level in ("Challenge", "Daily Challenge"):
                from aa_cli.modes.challenge import challenges

                return repeat_route(self, challenges)
            self.note("Finding the requested stage")
            try:
                enter_match(self)
            except MatchOver as result:
                if self.mode != "repeat":
                    self.phase = "replay"
                    replay_match(self)
                    return str(result)
                self.navigating = True
                self.phase = "replay"
                replay_match(self)
                self.launched_match = True
                self.phase = "entry"
                self.navigating = False
            if offline is not None and getattr(offline, "joined", False) is True:
                self.launched_match = True
            if self.recording is not None:
                self.recording.field_start()
            self.entering = False
        while True:
            try:
                return self.play_field()
            except LobbyReturn as exc:
                if self.level not in STANDARD_REENTRY:
                    raise
                prepare_reentry(self, exc)
                enter_match(self)
                self.entering = self.navigating = False
                continue
            except MatchOver as result:
                result = complete_match(self, result)
                if self.mode != "repeat":
                    if self.mode == "play" and self.visual_mode:
                        self.phase = "replay"
                        self.note(f"{result}. Clearing rewards before stopping")
                        replay_match(self)
                    return str(result)
                self.navigating = True
                self.note(f"Match {self.completed}: {result}. Waiting for Replay.")
                self.reset_match()
                self.phase = "replay"
                try:
                    replay_match(self)
                except ReplayReturn as interruption:
                    if self.level not in STANDARD_REENTRY:
                        raise
                    prepare_reentry(self, interruption)
                    enter_match(self)
                    self.entering = self.navigating = False
                    continue
                self.launched_match = True
                self.phase = "entry"
                self.entering = False

    def confirm_solo_opening(self):
        """Wait for a fresh single-player ballot without repeating the host click.

        The map title can appear before the vote. A move during this gap
        invalidates the old picture. Only count readable frames toward the
        ballot limit and share one recovery deadline across all moves.
        """
        deadline = active_time(self, time.monotonic()) + 90
        frame = self.frame
        polls = 0
        while polls < 20:
            try:
                if frame is None:
                    frame = self.desktop.capture()
                confirmed = solo_vote(frame, self.reader)
                self.desktop.guard()
            except WindowChanged as change:
                self.recover_window(change, deadline, field=not self.navigating)
                frame = None
                continue
            self.frame = frame
            if confirmed:
                self.words = [FIELD]
                self.prestart = self.launched_match = True
                self.note("Solo match confirmed at opening vote")
                return
            polls += 1
            frame = None
            if polls < 20:
                self.wait(0.24)
        raise ValueError("Solo start requires a 0/1 opening vote. Gameplay withheld.")

    def play_field(self):
        """Run one match from opening checks through placement and upgrade management."""
        if self.solo:
            self.confirm_solo_opening()
        if self.mode in ("play", "repeat"):
            self.setup_start = time.monotonic()
            self.visual_mode = is_reference_frame(self.frame) and supports_lines(self.reader)
            if self.visual_mode and not self.launched_match and not self.prestart:
                # Reattaching after an interrupted selection must not map the
                # red preview as terrain or drag a ghost while positioning.
                self.desktop.deselect()
                self.wait(0.15)
        self.entering = False
        self.phase = "setup"
        try:
            if self.plan.teleport_spawn and (self.prestart or (self.visual_mode and self.launched_match)):
                # The gear may render a few frames after the Start dialog.
                for _ in range(12):
                    if gear_visible(self.frame):
                        break
                    self.wait(0.08)
                    self.read(
                        scan=lambda frame: (
                            field_wave(frame, self.reader) if supports_lines(self.reader) else None
                        )
                    )
            # A new public match can show the road before the Start vote.
            # Teleport may then hide the heart under the party. Keep the
            # first map for its road only. Movement still needs a live vote
            # and two matching player readings after teleport.
            wave = wave_number(self.words)
            opening = self.prestart or countdown(self.words) or wave == 0
            arriving = self.launched_match and self.visual_mode and self.plan.walk_to_lane
            if opening or (arriving and wave is None):
                road = green_route(self.frame)
                # Without an opening prompt this picture is only a possible
                # reference for a later vote. Keep it out of placement scans.
                if opening:
                    self.early_route = road
                if road is not None and self.plan.walk_to_lane:
                    self.before_spawn = self.frame
            self.prepare_view()
        except WindowChanged as exc:
            # Reacquire a fresh screen after an interrupted drag. Never
            # repeat an unconfirmed teleport or an incomplete zoom sequence.
            self.recover_window(exc)
            words = settings_words(self)
            if has_settings(words) or (self.settings_requested and panel_visible(self.frame)):
                close_settings(self, words)
        mapped = False
        while True:
            try:
                if not mapped:
                    preview = self.map_field()
                    if preview is not None:
                        return preview
                    mapped = True
                return self.manage_field()
            except (
                PlacementBlocked,
                WalkBlocked,
                CameraMismatch,
                HudPending,
                InputStalled,
                WindowChanged,
            ) as exc:
                # Stay inside the current mode's match loop. In particular, a
                # successful retry never repeats a solo vote or Spawn teleport.
                mapped = recover_field(self, exc, mapped=mapped)

    def map_field(self):
        """Identify the team and lane, returning a report only for a preview command."""
        self.phase = "opening"
        # read() must see a fresh, verified ballot after the camera finishes.
        # If the countdown expired during setup there is no stale Yes click.
        self.note("Checking match controls and hotbar portraits")
        first = self.board()
        self.phase = "placing"
        self.mark_setup("Map")
        self.navigating = False
        if self.mode == "preview":
            first = self.observe()
        if self.initial and self.field_retries:
            self.cards(first)  # A remap must still show the same hotbar.
        self.initial = first.cards
        if self.mode == "preview":
            marked = self.frame.copy()
            draw = ImageDraw.Draw(marked)
            w, h = marked.size
            lane, (cols, rows) = self.lane_overlay
            if "marker" in self.path_info:
                x, y = self.path_info["marker"]
                heading = radians(self.path_info["heading"])
                draw.ellipse((x - 7, y - 7, x + 7, y + 7), outline="orange", width=2)
                draw.line((x, y, x + 15 * sin(heading), y - 15 * cos(heading)), fill="orange", width=2)
            for x, y in lane:
                draw.point((int((x + 0.5) * w / cols), int((y + 0.5) * h / rows)), fill="white")
            for x, y in self.hills[:5]:
                x, y = int(x * w), int(y * h)
                draw.rectangle((x - 10, y - 10, x + 10, y + 10), outline="magenta", width=2)
            for i, (x, y) in enumerate(self.sites[:10], 1):
                x, y = round(x * w), round(y * h)
                draw.ellipse((x - 7, y - 7, x + 7, y + 7), outline="yellow", width=3)
                draw.text(
                    (x + 9, y - 8),
                    str(i),
                    fill="yellow",
                    stroke_width=1,
                    stroke_fill="black",
                )
            for card in first.cards:
                x, y = round(card.x * w), round(card.y * h)
                draw.rectangle((x - 14, y - 9, x + 14, y + 9), outline="cyan", width=2)
            self.frame = marked
            path = self.snapshot(
                "placement-preview",
                "White marks the lane, yellow the ground sites, magenta the hill candidates, "
                "cyan the prices and orange the minimap heading when used.",
            )
            return f"Preview | cash {first.cash} | costs {[c.cost for c in first.cards]} | {path}"
        self.note("Hotbar slots " + ", ".join(str(c.slot or i) for i, c in enumerate(first.cards, 1)))
        self.identify_team()
        # Moving arrows give a verified route even with a hill-only loadout.
        if (
            self.visual_mode
            and not self.walk_checked
            and self.lane_overlay[0]
            and self.path_info.get("source", "").startswith("Opening arrows")
        ):
            self.approach_lane((self.sites, self.hills, *self.lane_overlay))
        self.overview.remember(self.frame)

    def finish_placement_pass(self):
        """Run the same placement and receipt checks at opening and after a summon."""
        self.phase = "placing"
        while not self.placement_pass_done():
            try:
                self.place()
            except WindowChanged as change:
                resume_field_window(self, change)
            except HudPending as exc:
                self.note(str(exc))
                self.wait(0.22)
            if not self.placement_pass_done():
                self.wait(0.1)

    def manage_field(self):
        """Start or resume the existing deployment, upgrade and ability schedules."""
        # Mapping or a verified return to the original field resolves a walk
        # or lost view. A placement failure needs evidence of deployment.
        pending = self.recovery_stats.pending
        if pending and pending.kind != "Placement" and not self.field_watch.awaiting:
            self.recovery_stats.close(self, "Resumed")
        # A crowded slot can still defer its next attempt until an upgrade.
        self.finish_placement_pass()
        if (
            not self.field_watch.awaiting
            and not self.placement_retries
            and not self.uncounted_slots
            and not self.unresolved_click
        ):
            self.recovery_stats.close(self, "Resumed")
        if self.placement_retries:
            self.mark_setup("Upgrading confirmed towers with placement retries pending")
        else:
            self.mark_setup("Placement plan complete" if self.plan.placement else "All slots capped")
        if self.placements_only:
            return "Placement test complete. All slots capped. Upgrades left unchanged."
        if self.visual_mode:
            from .direct import manage, restore

            while True:
                try:
                    fresh = self.desktop.capture()
                    break
                except WindowChanged as change:
                    resume_field_window(self, change)
            for slot in self.units:
                self.refresh_priority_unit(slot, fresh)
            if getattr(self, "positions_from", None):
                restore(self, self.positions_from)
            # In a live visual run the manager now has verified map points. It can select
            # those individual towers directly even when several copies share one slot.
            return manage(self)
        self.phase = "overview"
        self.overview.upgrade()
        self.phase = "abilities"
        self.mark_setup("Team auto-upgrade")
        from .direct import watch_match

        watch_match(self, True)

    def blocked_report(self, exc):
        """Save the original failure once, even when the worker can wait for recovery."""
        result = f"Blocked | {exc}"
        if self.frame is not None:
            try:
                if isinstance(exc, WalkBlocked):
                    return self.walk_monitor.report(self, result)
                return self.click_report(result)
            except Exception:
                logger.exception("Could not save diagnostic")
        return result

    def can_wait(self):
        """Only a still-active live task may wait for a verified recovery view."""
        return (
            self.control.stall_limit is not None
            and not self.task_complete
            and not self.progress.reason
            and not self.progress.finish_requested
            and not self.cancel.is_set()
        )

    def worker(self):
        """Convert completion, a stop or an error into one status and close any recording."""
        self.track_history = self.mode in ("play", "repeat")
        if self.standard_play:
            self.recovery_stats.connect(self)
        self.recovering = False
        finished = False
        try:
            result = self.run()
            if self.progress.reason:
                result = f"{self.progress.reason} | {result}"
            if self.queue_position:
                from .handoff import ready_for_next

                finished = ready_for_next(self)
                if not finished:
                    result = f"Queue stopped | {result}"
            else:
                finished = True
        except (InterruptedError, MatchOver) as exc:
            result = str(exc)
        except Exception as exc:
            logger.exception("Live session halted")
            # A terminal error leaves the operator on the failed screen.
            # Only the recoverable paths inside the route may keep polling.
            if self.can_wait():
                self.recovery_stats.begin(self, exc)
            result = self.blocked_report(exc)
        stopped = self.cancel.is_set() or self.progress.finish_requested
        self.recovery_stats.close(self, "Stopped" if stopped else "Blocked")
        self.control.watch_input(None)
        if self.recording is not None:
            self.note("Writing the local replay. Input stopped.")
            try:
                self.report_path = self.recording.save(result)
            except Exception as exc:
                logger.exception("Could not save recording")
                result += f" | Could not save replay ({exc})"
        if self.visual_mode and self.initial:
            self.save_match(result)
        self.note(result)
        return finished and not self.cancel.is_set()
