"""One visible match, with one outstanding placement attempt at a time."""

import logging
import re
import threading
import time
from collections import Counter, defaultdict
from math import cos, dist, radians, sin
from statistics import median

from PIL import Image, ImageChops, ImageDraw, ImageStat

from aa_cli.vision.ballot import ballot, pair, unchanged_ballot
from aa_cli.config.plan import Plan
from aa_cli.vision.board import LaneCoverage, detect_board, open_ground
from .commander import MAX_SPAN, distance
from aa_cli.storage.diagnostics import diagnostic
from aa_cli.vision.pose import aligned, terrain_pose, close_view, field_offset
from aa_cli.desktop.driver import Desktop, WindowChanged
from aa_cli.vision.field import (
    HudPending,
    MatchOver,
    Reader,
    Word,
    blackout,
    hud,
    loading_text,
    menu_target,
    reported_limit,
)
from aa_cli.vision.hotbar import portrait_templates
from aa_cli.navigation.journey import (
    LobbyScan,
    check_walk,
    chooser,
    click_play,
    enter_match,
    confirmed_lobby,
    replay_match,
    replay_strip,
    solo_vote,
    room_menu,
)
from aa_cli.vision.match_hud import CompactHUD
from aa_cli.vision.minimap import green_route, approach as map_approach
from aa_cli.navigation.movement import WalkBlocked, WalkMonitor
from .overview import Overview, overview_visible, currency_slots
from aa_cli.vision.preview import blocked_sites, highlighted_sites, landmarks_match, overlay_only, pink_range
from aa_cli.vision.ryn import locate
from aa_cli.vision.signals import (
    FIELD,
    compact,
    cursor_controls,
    feedback_lines,
    field_visible,
    full_counter,
    horizon_visible,
    invitation,
    invitation_hover,
    player_profile,
    lobby_surface,
    persistent_unit,
    red_counter,
    selection_count,
    tower_close_visible,
    region_words,
    visible_cards,
)
from aa_cli.navigation.spawn import (
    close_settings,
    countdown,
    field_wave,
    gear_visible,
    has_settings,
    panel_body,
    panel_visible,
    position_at_spawn,
    ready_view,
    search_settings,
    settings_words,
    wave_number,
)
from .squad import Manager, Tower, Unit, identify, panel_evidence, terrain_restriction
from aa_cli.desktop.viewport import describe
from aa_cli.vision.templates import recognize

logger = logging.getLogger(__name__)


def scene(frame):
    w, h = frame.size
    return frame.crop((int(0.19 * w), int(0.23 * h), int(0.81 * w), int(0.73 * h))).resize(
        (28, 16), Image.Resampling.BOX
    )


class LobbyReturn(ValueError):
    """A verified lobby replaced an active field."""


class BallotInterrupted(HudPending):
    """A Summer vote cancelled the preview before any placement click."""


class NoPlacementSite(ValueError):
    """The current set of candidate positions is exhausted."""


class CameraMismatch(ValueError):
    """The saved tower positions cannot safely be used."""


def result_sheet(frame, reader):
    if not compact(frame) or not hasattr(type(reader), "line"):
        return None
    # A selected unit can cover the title and left half of Waves Completed.
    # Require both exposed result controls before handing off to rewards.
    if max(frame.getpixel((475,304))[:3]) <= 65 and (
            max(frame.getpixel((172,302))[:3]) > 65 or
            frame.getpixel((362,392))[1] > 115):
        if (reader.line(frame, (289,377,375,414), .75).strip().lower() == "next"
                and "xpprogress" in reader.line(frame, (567,125,740,164), .65).lower().replace(" ", "")):
            return "Match results"
    if any(max(frame.getpixel(p)[:3]) > 65 for p in ((172,302), (475,304))):
        return None
    if "waves completed" not in reader.line(frame, (183,293,460,326), .6).casefold():
        climb = reader.line(frame, (202,214,440,240), .7).lower().replace(" ", "")
        if not re.search(r"climb:floor\d+[.!]*$", climb):
            return None
    title = reader.line(frame, (145,150,495,220), .55).casefold()
    if "victory" in title:
        return "Victory"
    if "defeat" in title or "lost" in title:
        return "Defeat"
    if "xp progress" in reader.line(frame, (567,125,740,164), .6).casefold():
        return "Match results"


def balance_changed(before, after):
    import numpy as np
    def digits(crop):
        r,g,b=np.asarray(crop.convert("RGB")).transpose(2,0,1)
        return (r>205)&(g>146)&(b<95)
    a,b=digits(before),digits(after)
    return a.sum()<24 or b.sum()<24 or (a^b).sum()>=14


def moved(reference, frame):
    difference = ImageChops.difference(reference, scene(frame))
    return median(difference.convert("L").tobytes()) > 24


def stable_preview(reference, before, after):
    if moved(reference, before):
        return False
    return overlay_only(reference, scene(before), scene(after)) or landmarks_match(before, after)


def preview_changed(before, after, site):
    w, h = before.size
    x, y = int(w * site[0]), int(h * site[1])
    r = max(8, int(h * 0.045))
    box = (x - r, y - r, x + r, y + r)
    diff = ImageChops.difference(before.crop(box), after.crop(box)).convert("L")
    mask = diff.point(lambda p: 255 if p >= 30 else 0)
    return ImageStat.Stat(mask).mean[0] / 255 >= 0.09


# Names provide initial hints only. Actual price and placement feedback
# always come from the current match.
PRINTED_UNITS = {
    "windsong": "Windsong",
    # Compact hotbar lettering on the Shibuya portal. Panel titles are
    # still verified independently before switching Auto.
    "windrong": "Windsong",
    "windseng": "Windsong",
    "windieng": "Windsong",
    "windiong": "Windsong",
    "windreng": "Windsong",
    "commander": "Commander",
    "erwin": "Erwin",
    "commander(erwin)": "Commander",
    "erwin(commander)": "Erwin",
    "elyssia": "Elyssia",
    "zombie": "Zombie",
    "idol(star)": "Idol (Star)",
    "shadowsorcerer(ritual)": "Shadow Sorcerer (Ritual)",
    "bulby": "Bulby",
    "ceo": "C.E.O.",
}


def ritual_card(frame, reader, slot):
    """Require both lines of the small Ritual card, even when unaffordable."""
    x = 239 + 64 * (slot - 1)
    title = reader.line(frame, (x-15, 558, x+30, 566), .45)
    if not re.sub("[^a-z]", "", title.lower()).startswith(("shad", "shod", "shot", "shat")):
        return False
    form = reader.line(frame, (x, 564, x+29, 573), .45)
    return re.sub("[^a-z]", "", form.lower()).startswith("ritua")


def printed_unit(name):
    if re.sub(r"\s+", "", name.casefold()) == "cerret(ultra)":
        return Unit("Carrot (Ultra)", "hill")
    if not re.fullmatch(r"[A-Za-z][A-Za-z .’'()0-9-]{1,42}", name):
        return Unit()
    known = PRINTED_UNITS.get(re.sub(r"[.\s]+", "", name.casefold()))
    if known:
        return Unit(known, "hybrid" if known == "Windsong" else "ground")
    return identify([], name)


class Run:
    def __init__(self, settings, level, cancel, mode="play"):
        self.settings = settings
        self.level = level
        self.cancel = cancel
        self.mode = mode
        self.dungeon_keys_used = 0
        self.dungeon_clears = self.dungeon_purchases = self.dungeon_spent = 0
        self.chest_counts = None
        self.key_limit = 1
        self.wave_goal = None
        self.solo = False
        self.multiplayer = False
        self.hordes = False
        self.plan = Plan()
        self.placements_only = False
        self.recording = None
        self.report_path = None
        self.message = "Preparing"
        self.frame = None
        self.completed = 0
        self.lobby_retries = 0
        self.transitions = 0
        self.navigating = mode in ("play", "repeat")
        self.window_resumes = 0
        self.window_events = []
        self.dock_link = None
        self.walk_monitor = WalkMonitor()
        self.lobby_scan = LobbyScan()
        self.rescan = False
        self.reset_match()

    def clock(self):
        return time.monotonic()

    def save_match(self, result):
        if not getattr(self, "track_history", False) or self.match_saved:
            return
        from aa_cli.storage.history import save_match
        try:
            save_match(self, result)
            self.match_saved = True
        except (OSError, TypeError, ValueError):
            logger.warning("Could not save match history", exc_info=True)

    def reset_match(self):
        self.match_started = time.monotonic()
        self.match_saved = False
        self.ritual_sent = False
        self.adapt_check = 0.0
        self.goal_next = self.goal_attempts = 0
        self.loss_sent = self.loss_yes = self.loss_confirmed = False
        self.result_advanced = False
        self.map_frame = None
        self.field_backup = self.verified_field = None
        self.next_field_sample = 0
        self.camera_recoveries = 0
        self.remapped_empty_field = False
        self.next_repeat_jump = None
        self.direct_scan = False
        self.entering = self.mode in ("play", "repeat")
        self.phase = "entry"
        self.prestart = False
        self.overview = Overview(self)
        self.setup_start = None
        self.setup_times = {}
        self.early_route = None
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
        self.extra_sites = {}
        self.platforms = {}
        self.funds_until = 0.0
        self.funds_watch = None
        self.unresolved_click = None
        self.click_count = None
        self.pending_attempt = None
        self.path_info = {}
        self.slot_retry_at = {}
        self.placement_retries = {}
        self.held_clicks = {}
        self.saw_start = False
        self.ready_since = None
        self.stadium_defense_checked = False
        self.hordes_checked = False
        self.vote_state = None
        self.spawn_checked = False
        self.spawn_sent = False
        self.settings_requested = False
        self.launched_match = False
        self.compact_hud = CompactHUD()
        self.coverage = None
        self.placed = Counter()
        self.preview_base = None
        self.preview_count = None
        self.red_skips = Counter()
        self.rejected = defaultdict(set)
        self.capped = set()
        self.planned_done = set()
        self.commander_targets = set()
        self.placement_stalls = Counter()
        self.reported_limits = {}
        self.used = set()
        self.opening_scan_done = False
        self.room_selection = self.lane_summary = ""
        self.opening_road = None
        self.walk_checked = False
        self.walk_steps = 0
        self.walk_distance = None
        self.units = {}
        self.deferred = set()
        self.words = []
        self.hills = []
        self.manager = Manager(self)
        self.wave_signature = None
        self.wave_probe_at = 0
        self.last_wave_number = None
        self.last_wave_change = None
        self.last_wave_read = None
        self.wave_changed = time.monotonic()

    def wait(self, seconds):
        if self.cancel.wait(seconds):
            raise InterruptedError("Stopped")

    def note(self, message):
        self.message = message
        logger.info("live %s | %s", self.level, message)

    def mark_setup(self, label):
        if self.setup_start is None or label in self.setup_times:
            return
        elapsed = round(time.monotonic() - self.setup_start, 2)
        self.setup_times[label] = elapsed
        logger.info("Setup | %s | %.2fs", label, elapsed)

    def window_description(self):
        return describe(getattr(getattr(self, "desktop", None), "box", None))

    def snapshot(self, label, reason):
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
                "lobby_seconds": self.lobby_scan.times,
                "window_events": self.window_events,
                "walks": self.walk_monitor.events,
            },
        )

    def click_report(self, reason):
        trace = getattr(self.desktop, "last_lobby_click", None)
        if self.map_frame is not None and self.phase in ("placing", "abilities", "overview"):
            # The lobby Play trace may be several waves old. Preserve the field
            # reference as well as the frame that failed the position check.
            current = self.snapshot("placement-blocked", reason)
            original = diagnostic(self.settings, self.map_frame, "field-reference",
                                  {"level": self.level, "phase": self.phase,
                                   "comparison": str(current)})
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

    def recover_window(self, change, deadline=None):
        """Wait outside input calls, then remeasure and require a fresh screen."""
        if not self.navigating:
            raise change
        previous_step = self.message
        start = time.monotonic()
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
        needs_fit = False
        while time.monotonic() < deadline:
            try:
                sample = self.desktop.recovery_sample()
                inactive = 0
                stable = stable + 1 if sample == last else 1
                last = sample
                if stable >= 3:
                    window, box = sample
                    if needs_fit or box != self.desktop.box or window != original:
                        needs_fit = True
                        self.desktop.refit(box)
                        needs_fit = False
                        original = window
                        stable = 0
                    else:
                        self.desktop.guard()
                        self.window_resumes += 1
                        self.rescan = True
                        self.words = []
                        event.update(recovered_box=box, wait_seconds=round(time.monotonic() - start, 2))
                        logger.info("Roblox ready | %s", event)
                        self.note(previous_step)
                        return
            except WindowChanged as exc:
                change = exc
                stable = 0
                inactive = inactive + 1 if exc.kind == "inactive" else 0
                if inactive >= 3 and not asked_focus:
                    self.desktop.restore_if_inactive()
                    asked_focus = True
            self.wait(0.15)
        event.update(last_issue=str(change), wait_seconds=round(time.monotonic() - start, 2))
        raise ValueError(f"Roblox did not settle during {previous_step}. Last window check | {change}")

    def handle_ballot(self, frame):
        """Only respond to verified Start and wave Skip prompts on live runs."""
        if self.mode not in ("play", "repeat") or not hasattr(type(self.reader), "line"):
            return False
        if self.entering or self.phase in ("setup", "ending", "replay") or lobby_surface(frame):
            return False
        if self.phase == "opening" and "Camera" not in self.setup_times:
            return False
        proposal = ballot(frame, self.reader)
        if not proposal:
            self.vote_state = None
            return False
        kind, yes = proposal
        if kind == "start" and self.phase != "opening" and not (
            self.phase == "placing" and self.zoom_tried and not self.placed and self.preview_base is None
        ):
            return False
        if self.multiplayer and kind == "start" and self.saw_start:
            return False
        now = self.clock()
        last, attempts, retry_at = self.vote_state or (kind, 0, 0)
        if last != kind:
            attempts, retry_at = 0, 0
        if attempts >= 2 and now >= retry_at:
            # A ballot can remain on screen after our vote.
            # Let the match continue without endlessly retrying the same Yes.
            return False
        if attempts < 2 and now >= retry_at:
            if (kind == "start" and self.level == "Heaven's Stadium Climb"
                    and not self.stadium_defense_checked):
                from aa_cli.modes.stadium import try_decoy
                self.stadium_defense_checked = True
                try_decoy(self, frame)
                return True  # Re-read the ballot after moving the mouse.
            if (kind == "start" and self.visual_mode and not self.opening_scan_done
                    and not self.used and not self.manager.towers):
                self.opening_scan_done = True
                self.route_samples = [frame]
                self.early_route = green_route(frame)
                for _ in range(9):
                    self.wait(.13)
                    fresh = self.desktop.capture()
                    if not pair(fresh):
                        self.walk_checked = True
                        return True
                    self.route_samples.append(fresh)
                report = {}
                try:
                    road = detect_board(self.route_samples[-3:],early_route=self.early_route,
                                        report=report,arrows=self.route_samples)
                except ValueError:
                    road = None
                # Arrows can be between passes when Spawn finishes. Give
                # them another sweep before relying on static terrain.
                step = map_approach(fresh, self.early_route)
                if step and step.target:
                    prior = map_approach(self.route_samples[-2], self.early_route)
                    if not prior or not prior.target or dist(prior.target, step.target) > .04:
                        step = None
                steer = bool(step and step.target)
                if not steer and not report.get("source","").startswith(("Opening arrows","Minimap")):
                    from aa_cli.vision.board import arrow_lane, rank_sites
                    for _ in range(10):
                        self.wait(.12)
                        fresh = self.desktop.capture()
                        if not pair(fresh):
                            self.walk_checked = True
                            return True
                        self.route_samples.append(fresh)
                    lane = arrow_lane(self.route_samples,fresh,(104,78),(8,8,96,63))
                    if lane:
                        small = fresh.convert("RGB").resize((104,78),Image.Resampling.BOX)
                        try:
                            road = rank_sites(small,lane,(16,15,88,58))
                        except ValueError:
                            pass
                        else:
                            report["source"] = "Opening arrows"
                source = report.get("source","unconfirmed")
                self.note(f"Before Yes | {source}")
                trusted = road and road[2] and (self.level != "Dungeon" or source.startswith(("Opening arrows", "Minimap", "Enemy health bars")))
                if steer or trusted:
                    if trusted:
                        self.opening_road = (road,source,scene(self.route_samples[-1]))
                    if self.approach_lane(road if trusted else None, before_vote=True, step=step if steer else None):
                        self.opening_road = None
                        if self.route_samples:
                            report = {}
                            try:
                                road = detect_board(self.route_samples[-3:],early_route=self.early_route,
                                                    report=report,arrows=self.route_samples)
                                self.opening_road = (road,report.get("source","Terrain"),scene(self.route_samples[-1]))
                                self.note("Before Yes | remapped after movement")
                            except ValueError:
                                self.note("Before Yes | new lane unclear. Will verify with placement preview")
                # No world input after the start vote. A placement preview
                # can still refine the sites without moving the avatar.
                self.walk_checked = True
                return True
            self.note("Voting Yes to " + ("start" if kind == "start" else "skip the wave"))
            # A short countdown may expire during OCR or cursor movement.
            restore = self.desktop.anchor() if kind == "skip" and not self.navigating else None
            if self.desktop.confirmed_click(
                (yes.x, yes.y), lambda fresh: not lobby_surface(fresh) and unchanged_ballot(frame, fresh)
            ):
                self.vote_state = (kind, attempts + 1, now + 0.55)
                self.saw_start |= kind == "start"
                if self.multiplayer and kind == "start":
                    self.ready_since = self.clock()
                    self.note("Ready | Waiting for other players and wave 1")
                if kind == "start" and self.level == "Heaven's Stadium Climb":
                    from aa_cli.modes.stadium import confirm_opening
                    confirm_opening(self)
                if self.phase == "opening":
                    self.mark_setup("Opening Yes")
                if restore and len(restore) == 2 and all(0.02 <= v <= 0.98 for v in restore):
                    self.desktop.aim(restore)
        self.wait(0.11 if attempts < 2 else 0.22)
        return True

    def clear_profile(self, frame):
        if self.mode not in ("play", "repeat", "checkplay", "checkwalk", "pick"):
            return frame
        for attempt in range(2):
            if not player_profile(frame, self.reader):
                return frame
            self.note(f"Closing player profile | attempt {attempt+1}/2")
            self.desktop.confirmed_click((718/800, 212/600),
                lambda f: player_profile(f, self.reader, hovered=True), settle=.06)
            self.desktop.aim((.51, .32))
            self.desktop.nudge()
            self.wait(.45)
            frame = self.desktop.capture()
            if not blackout(frame) and not player_profile(frame, self.reader):
                self.note("Player profile dismissed. Rechecking screen")
                return frame
        if player_profile(frame, self.reader):
            raise ValueError("Player profile still visible after two attempts. Underlying clicks withheld.")
        return frame

    def check_return(self, frame):
        # Both the lobby and the battlefield have Settings. Check the lobby
        # labels instead, outside the input-critical loop on ordinary frames.
        self.lobby_probe_at = self.clock() + 1.5
        return confirmed_lobby(frame, self.reader)

    def waiting_for_players(self, frame):
        """The vote may disappear locally while the server still waits."""
        from aa_cli.modes.wave_goal import wave
        if not blackout(frame) and not lobby_surface(frame):
            proposal = ballot(frame, self.reader)
            if proposal and proposal[0] == "start" and not self.saw_start:
                # The prompt was temporarily hidden during setup. Allow Yes.
                self.ready_since = None
                return False
            started = proposal and proposal[0] == "skip"
            if not proposal:
                started = (wave(frame,self.reader) or wave(frame,self.reader,True) or 0) > 0
            if started:
                self.ready_since = None
                self.prestart = False
                self.note("Multiplayer match started")
                return False
        if self.clock() - self.ready_since >= 180:
            raise ValueError("No active wave confirmed within 3 minutes of voting Ready.")
        self.wait(.3)
        return True

    def check_match_end(self, frame):
        """Hand control to the mode's results handler before any field action."""
        if self.phase == "replay" or not compact(frame) or not hasattr(type(getattr(self,"reader",None)), "line"):
            return
        result = result_sheet(frame, self.reader)
        if not result and self.mode in ("play", "repeat"):
            if replay_strip(frame, self.reader):
                result = "Replay available"
            elif self.phase in ("placing", "abilities", "opening", "overview"):
                if self.level == "Summer Hunt":
                    from aa_cli.modes.summer import replay_point
                    if replay_point(frame, self.reader):
                        result = "Summer results available"
                # Two-button lobby/next and portal results use different x
                # positions. Only run extra OCR on a plausible control strip.
                if not result:
                    red, green, blue = frame.getpixel((241,107))[:3]
                    if red < 115 and green > 160 and blue < 110:
                        from aa_cli.navigation.journey import results_controls
                        if results_controls(frame, self.reader):
                            result = "Match results"
        if result:
            self.frame = frame
            raise MatchOver(result)

    def read(self, scan=None):
        """Keep a transition inside the current step, without consuming retries."""
        deadline = time.monotonic() + 90
        previous_step = self.message
        waiting = self.rescan
        fading = False
        visible = 0
        overview_closes = 0
        ad_attempts = 0
        polls = 0
        while self.ready_since is not None or time.monotonic() < deadline:
            try:
                frame = self.desktop.capture()
                if self.ready_since is not None:
                    # Keep the opening wait separate from map and loading retries.
                    deadline = time.monotonic() + 90
                    if self.waiting_for_players(frame):
                        continue
                self.check_match_end(frame)
                # Tower actions use their own direct captures. On returning to
                # the field loop dismiss any lingering selection before OCR.
                if self.visual_mode and self.phase=="abilities" and self.preview_base is None:
                    from .direct import panel, close_selected
                    if panel(frame):
                        close_selected(self,frame)
                        continue
                if self.level == "Summer Hunt" and self.phase in ("setup","opening","placing","overview","abilities"):
                    from aa_cli.modes.summer import vote
                    if vote(self,frame):
                        if self.preview_base is not None:
                            raise BallotInterrupted("Summer vote closed. Reselecting the unit")
                        continue
                frame = self.clear_profile(frame)
                if (self.mode == "repeat" and (self.level.endswith(" Infinite") or self.level == "Dungeon")
                        and self.phase in ("placing", "abilities") and self.visual_mode
                        and self.clock() >= getattr(self, "lobby_probe_at", 0)
                        and self.check_return(frame)):
                    self.wait(.6)
                    again = self.desktop.capture()
                    if confirmed_lobby(again, self.reader):
                        raise LobbyReturn("Unexpected return to lobby")
                    continue
                if (self.ritual_sent and self.phase in ("abilities", "placing")
                        and self.clock() >= self.adapt_check
                        and not self.manager.schedule.upcoming(self, 1.5)):
                    from .ritual import adapt
                    self.adapt_check = self.clock() + 2
                    if adapt(self, frame):
                        self.wait(.35)
                        continue
                dark = blackout(frame)
                words = []
                if not dark:
                    if self.mode in ("play", "repeat", "area") and self.phase in (
                        "entry",
                        "setup",
                        "opening",
                        "placing",
                    ):
                        close = invitation(frame)
                        if close:
                            self.frame = frame
                            if ad_attempts >= 3:
                                raise ValueError(
                                    "The event invitation stayed open after three close attempts."
                                )
                            ad_attempts += 1
                            self.note("Closing the event invitation")

                            def same_ad(fresh, point=close, prior=frame):
                                updated = invitation(fresh)
                                return bool(updated and dist(point, updated) < 0.008) or invitation_hover(prior, fresh, point)

                            sent = self.desktop.confirmed_click(close, same_ad, settle=0.07)
                            # A hovering pointer hides the X. Clear it even if
                            # the click was withheld before testing dismissal.
                            self.desktop.aim((0.51, 0.32))
                            self.desktop.nudge()
                            self.wait(0.35)
                            check = self.desktop.capture()
                            if not invitation(check) and not invitation_hover(frame, check, close):
                                if sent and not blackout(check):
                                    self.invites_closed += 1
                            elif ad_attempts >= 3:
                                raise ValueError("Event invitation still visible. Stage selection withheld.")
                            self.note(previous_step)
                            visible = 0
                            continue
                    if (
                        self.mode in ("play", "repeat")
                        and self.phase != "overview"
                        and overview_visible(frame, self.reader)
                    ):
                        # A right-hand overview can hide prices and is not a
                        # tower panel. Only dismiss it using its own F tab.
                        if overview_closes >= 2:
                            self.frame = frame
                            raise ValueError("Unit Overview stayed open over the field.")
                        self.overview.tab(frame, opened=True)
                        overview_closes += 1
                        continue
                    if self.phase == "opening" and self.camera_before is not None and compact(frame):
                        self.camera_checks.append(dict(
                            scene_changed=moved(self.camera_before, frame),
                            horizon=horizon_visible(frame),
                        ))
                        self.camera_before = None
                    if (
                        self.phase == "opening"
                        and self.visual_mode
                        and not self.pitch_retried
                        and "Camera" in self.setup_times
                        and horizon_visible(frame)
                        and self.camera_screen(frame)
                    ):
                        # Confirm on a second observation, in case the game is
                        # still interpolating the camera. Do this before Yes.
                        self.wait(0.10)
                        second = self.desktop.capture()
                        if horizon_visible(second) and self.camera_screen(second):
                            self.frame = second
                            self.pitch_retried = self.set_overhead(retry=True)
                        continue
                    if self.handle_ballot(frame):
                        continue
                    if scan is not None:
                        words = scan(frame)
                    elif self.entering and hasattr(type(self.reader), "line"):
                        words = field_wave(frame, self.reader)
                    if not words:
                        words = self.reader(frame)
                self.desktop.guard()
            except WindowChanged as exc:
                self.recover_window(exc, deadline)
                waiting = True
                visible = 0
                continue
            # Discard observations that spanned a focus or client-area change.
            self.frame, self.words = frame, words
            if (not dark and self.mode == "repeat" and (self.level.endswith(" Infinite") or self.level == "Dungeon")
                    and self.phase in ("placing", "abilities")
                    and any(w.text.casefold().strip() == "disconnected" for w in words)):
                from .recovery import reconnect, reconnect_target
                point = reconnect_target(words)
                if point is None or self.lobby_retries >= 2:
                    raise ValueError("Disconnected. Cannot confirm safe reconnect or retry budget exhausted.")
                reconnect(self, point)
                raise LobbyReturn("Reconnected to lobby")
            if dark or loading_text(self.words):
                if not fading:
                    self.note(f"Waiting for the screen to return | {previous_step}")
                waiting = fading = True
                visible = 0
            elif not waiting:
                return self.words
            else:
                visible += 1
                if visible >= 2:
                    self.transitions += int(fading)
                    self.rescan = False
                    self.note(previous_step)
                    return self.words
            polls += 1
            self.wait(0.08 if polls <= 4 else 0.20)
        raise ValueError(f"Roblox was still loading after 90 seconds during {previous_step}.")

    def read_region(self, box):
        # Re-read small button text at a higher scale, using the same screenshot.
        x, y, right, bottom = box
        rect = tuple(round(v * n) for v, n in zip(box, self.frame.size * 2))
        region = self.frame.crop(rect)
        enlarged = region.resize((2 * region.width, 2 * region.height), Image.Resampling.LANCZOS)
        return [Word(w.text, x + w.x * (right - x), y + w.y * (bottom - y)) for w in self.reader(enlarged)]

    def placement_scan(self, frame):
        """Read just match landmarks and possible responses to a placement."""
        if not self.visual_mode or not compact(frame) or panel_visible(frame):
            return None
        if not field_visible(frame, gear_visible(frame)):
            # Stadium's red base bar and horde icons can hide the normal
            # green health bar and minimap. Verify the stage and hotbar.
            if not (self.level == "Heaven's Stadium Climb" and self.initial
                    and visible_cards(frame) and hasattr(type(self.reader), "line")
                    and re.fullmatch(r"heaven'sstadiumclimb:floor[1-9]\d*",
                        self.reader.line(frame, (257,20,542,49), .75).lower().replace(" ",""))):
                return None
        # A results sheet or a card vote can cover an otherwise intact HUD.
        if panel_body(frame):
            return None
        return [FIELD, *feedback_lines(frame, self.reader, self.preview_base)]

    def detail_feedback(self):
        """Occasional larger read for an unclear selection, e.g. a white cap banner."""
        now = self.clock()
        if not self.visual_mode or now - self.last_detail < 1.4:
            return ""
        self.last_detail = now
        if self.level=="Summer Hunt":
            from aa_cli.modes.summer import vote
            if vote(self,self.frame):
                raise HudPending("Summer vote closed. Refreshing placement")
        words = region_words(self.frame, self.reader, (146, 60, 655, 486))
        self.words.extend(words)
        return hud(words, visual_cards=self.initial).feedback

    def read_hud(self):
        if self.visual_mode:
            cards = visible_cards(self.frame)
            if (
                FIELD not in self.words
                and not ready_view(self.words)
                and not field_visible(self.frame, gear_visible(self.frame))
            ):
                # Results and modal messages must still take precedence.
                hud(self.words, visual_cards=[])
            if self.initial and self.phase in ("placing", "abilities"):
                # A selected or dimmed card may temporarily lose its label.
                # Keep the confirmed roster until the preview ends.
                if self.preview_base is not None or self.phase == "abilities":
                    cards = self.initial
                else:
                    current = next(iter(self.remaining_slots()), None)
                    seen = {c.slot for c in cards}
                    extra = seen - {c.slot for c in self.initial}
                    if extra and not extra <= self.new_portraits:
                        self.new_portraits = extra
                        raise HudPending("Checking newly visible hotbar portraits.")
                    self.new_portraits.clear()
                    if extra:
                        for c in cards:
                            if c.slot in extra:
                                self.initial.append(c)
                                self.units[c.slot] = Unit()
                                self.deferred.add(c.slot)
                        self.initial.sort(key=lambda c: c.slot)
                        self.overview.remember(self.frame)
                    # Stadium horde arrows can obscure one portrait for a
                    # whole wave. Only reuse an already verified roster slot.
                    covered = (self.level == "Heaven's Stadium Climb"
                               and current in {c.slot for c in self.initial}
                               and len(seen) >= 2 and len(seen) == len(self.initial) - 1)
                    if current is not None and current not in seen and not covered:
                        raise HudPending(f"Waiting for the portrait in slot {current}.")
                    cards = self.initial
            result = hud(self.words, visual_cards=cards)
        else:
            result = hud(self.words, lambda: self.compact_hud.read(self.frame, self.words, self.reader))
        if self.phase in ("placing", "abilities") and self.preview_base is None:
            result.panel = panel_evidence(self.frame, self.words, result.panel)
        if self.visual_mode and tower_close_visible(self.frame):
            result.panel = True
        return result

    def preview_stable(self, before, after):
        if stable_preview(self.reference, before, after):
            return True
        if (not self.visual_mode or self.map_frame is None
                or (before is not self.verified_field and self.field_shift(before))):
            return False
        # Compare with the just-verified clean field, not the empty arena.
        if landmarks_match(before, after, require_tint=False):
            return True
        pose = terrain_pose(before, after)
        return close_view(before,after,pose)

    def field_shift(self, frame):
        if not self.visual_mode or self.map_frame is None:
            return moved(self.reference, frame)
        if landmarks_match(self.map_frame, frame, require_tint=False):
            return False
        # Ant Kingdom has the same low-light texture as Dungeon rooms.
        # Both matchers reject bright references and require distributed edges.
        if frame.size == self.map_frame.size == (800,600):
            from aa_cli.vision.preview import dark_landmarks, dim_edge_match
            if dark_landmarks(self.map_frame,frame) or dim_edge_match(self.map_frame,frame):
                return False
        pose = terrain_pose(self.map_frame, frame)
        return not close_view(self.map_frame,frame,pose)

    def translate_field(self, frame, delta):
        """Move only world-space points. Keep tower objects shared with the scheduler."""
        if (not hasattr(self,"lane_overlay") or self.preview_base is not None
                or not 0 < dist(delta,(0,0)) <= 30):
            return False
        dx,dy=delta
        def shift(point):
            x,y=point
            return (x+dx/800, y+dy/600)

        def safe(point):
            x,y=point
            return .15<=x<=.79 and .20<=y<=.79 and not (x>.76 and y>.71)

        def candidates(points):
            return [p for p in map(shift,points) if safe(p)]

        critical=set(self.used) | {tower.point for tower in self.manager.towers}
        for attempt in (self.unresolved_click,self.pending_attempt,*self.held_clicks.values()):
            if attempt and attempt[1] is not None:
                critical.add(attempt[1])
        if not all(safe(shift(p)) for p in critical):
            return False
        sites,hills=candidates(self.sites),candidates(self.hills)
        if self.phase=="placing" and not (sites or hills):
            return False

        lane,(cols,rows)=self.lane_overlay
        def grid(cells):
            return {(x,y) for i,j in cells
                    for x,y in [(round(i+dx*cols/800),round(j+dy*rows/600))]
                    if 0<=x<cols and 0<=y<rows}
        shifted_lane=grid(lane)
        if self.coverage is not None:
            coverage=LaneCoverage(shifted_lane,(cols,rows),candidates(self.coverage.reach))
            coverage.covered=grid(self.coverage.covered)
            self.coverage=coverage
        self.lane_overlay=shifted_lane,(cols,rows)
        self.sites,self.hills=sites,hills
        self.used=set(map(shift,self.used))
        self.crowded_sites=set(map(shift,self.crowded_sites))
        for slot,points in self.rejected.items():
            self.rejected[slot]=set(map(shift,points))
        for collection in (self.extra_sites,self.platforms,self.unverified):
            for slot,points in collection.items():
                collection[slot]=candidates(points)
        for tower in self.manager.towers:
            tower.point=shift(tower.point)
        if self.pending_attempt and self.pending_attempt[1] is not None:
            slot,site,when=self.pending_attempt
            self.pending_attempt=slot,shift(site),when
        for slot,site,count in list(self.held_clicks.values()):
            self.held_clicks[slot] = slot,shift(site),count
        if self.unresolved_click:
            slot,site,count=self.unresolved_click
            self.unresolved_click=slot,shift(site),count
            self.defer_site(slot,shift(site))
        if shifted_lane:
            x,y=min(shifted_lane,key=lambda p: dist((p[0]/cols,p[1]/rows),(.62,.52)))
            self.neutral=((x+.5)/cols,(y+.5)/rows)
        self.map_frame=frame.copy()
        self.field_backup = self.verified_field = None
        self.next_field_sample = 0
        self.reference=scene(frame)
        self.route_samples=[]
        self.opening_road=None
        self.note(f"Camera | confirmed shift x={dx:+d}px y={dy:+d}px. Updated {len(self.manager.towers)} saved towers and lane")
        return True

    def restore_heading(self):
        # Measure each correction against the original view. The input
        # sensitivity varies by client, so bound each drag and verify again.
        rate = -.175
        for step in range(4):
            if landmarks_match(self.map_frame, self.frame, require_tint=False):
                return True
            pose = terrain_pose(self.map_frame, self.frame)
            if close_view(self.map_frame, self.frame, pose):
                return True
            if (not pose or abs(pose[0]) < .8 or abs(pose[1]-1) > .12
                    or pose[2] > 30 or step == 3 or not self.camera_screen(self.frame)):
                return False
            angle = pose[0]
            drag = max(-360, min(360, round(-angle / rate)))
            self.note(f"Camera rotated {angle:+.1f} degrees. Correcting heading ({step+1}/3)")
            self.desktop.orbit(drag, 0)
            self.wait(.65)
            self.read(scan=self.placement_scan)
            updated = terrain_pose(self.map_frame, self.frame)
            if updated and drag:
                measured = (updated[0]-angle)/drag
                if -.9 < measured < -.035:
                    rate = measured
        return False

    def observe(self):
        obs = self.observe_field()
        if self.wave_goal and self.phase in ("placing", "abilities"):
            from aa_cli.modes.wave_goal import check_goal
            if check_goal(self, obs):
                if self.loss_sent:
                    self.phase = "ending"
                    for _ in range(60):
                        self.read(scan=lambda frame: [FIELD])
                        check_goal(self, obs)
                    raise ValueError("Vote submitted but match end not confirmed. No further votes sent.")
                return self.observe_field()
        return obs

    def check_progress(self):
        """Sample the printed wave only on clean fields, outside ability deadlines."""
        if (not self.visual_mode or self.phase not in ("placing", "abilities")
                or self.preview_base is not None or self.last_hud.panel
                or not self.level.endswith(" Infinite") or not hasattr(type(self.reader), "line")
                or self.clock() < self.wave_probe_at or self.manager.schedule.upcoming(self, 1.5)):
            return
        from aa_cli.modes.wave_goal import wave
        now = self.clock()
        self.wave_probe_at = now + 30
        number = wave(self.frame, self.reader)
        if number is None:
            return
        # A gap in readable HUD samples cannot establish a continuous stall.
        previous = self.last_wave_read
        self.last_wave_read = now
        if number != self.last_wave_number or previous is None or now - previous > 90:
            self.last_wave_change = now
            self.last_wave_number = number
        elif now - self.last_wave_change >= 480:
            if wave(self.frame, self.reader, True) == number:
                raise ValueError(f"Wave {number} has not advanced in eight minutes. Input stopped.")

    def remember_field(self):
        """Keep one recent clear view, always tied to the original geometry."""
        if (not self.visual_mode or self.map_frame is None or self.preview_base is not None
                or self.phase not in ("placing", "abilities") or self.last_hud.panel
                or self.last_hud.placement_hint or self.clock() < self.next_field_sample):
            return
        self.next_field_sample = self.clock() + 8
        # Never chain observations. Otherwise small errors can accumulate until
        # an adjacent tower occupies a saved point.
        if field_offset(self.map_frame, self.frame) == (0, 0):
            self.field_backup = self.frame.copy()

    def recheck_field(self, attempts, delay):
        """Pause world input while reading the normal vote and results flow."""
        prior_offset = prior_frame = None
        for attempt in range(attempts):
            if attempt < 3 or attempt % 30 == 0:
                label = "Summer | tower clicks paused, watching for terrain or results" if attempts > 8 else "Checking camera landmarks"
                self.note(f"{label} | {attempt + 1}/{attempts}")
            self.wait(delay)
            self.read(scan=self.placement_scan)
            fresh = self.frame
            if self.level == "Summer Hunt" and self.launched_match:
                from aa_cli.modes.summer import replay_point
                if replay_point(fresh, self.reader):
                    raise MatchOver("Summer results available")
            if not self.field_shift(fresh):
                self.last_hud = self.read_hud()
                return self.last_hud
            if (not self.visual_mode or self.map_frame is None
                    or self.phase not in ("placing", "abilities")
                    or panel_visible(fresh) or tower_close_visible(fresh) or blackout(fresh)):
                prior_offset = prior_frame = None
                continue

            source = self.map_frame
            delta = field_offset(source, fresh)
            if delta is None and self.field_backup is not None:
                # The occupied field may share more terrain with this view.
                # A positive movement reading from the original takes priority.
                if terrain_pose(self.map_frame, fresh) is None:
                    source = self.field_backup
                    delta = field_offset(source, fresh)
            if delta is not None and delta == prior_offset and fresh is not prior_frame:
                pose = terrain_pose(source, fresh)
                pure = pose is None or (abs(pose[0]) < .4 and abs(pose[1]-1) < .009
                                        and abs(pose[2]-dist(delta,(0,0))) < 2)
                if pure:
                    obs = self.read_hud()
                    if not obs.panel and not obs.placement_hint:
                        if delta == (0, 0):
                            self.verified_field = fresh
                            self.note("Camera | recent field verified against the opening view")
                            self.last_hud = obs
                            return obs
                        if self.translate_field(fresh, delta):
                            self.last_hud = obs
                            if self.phase == "placing":
                                raise HudPending("Field coordinates updated. Rechecking placement")
                            return obs
            prior_offset, prior_frame = delta, fresh
        return None

    def observe_field(self):
        for attempt in range(3):
            if self.visual_mode and (self.phase == "placing" or getattr(self, "direct_scan", False)):
                self.read(scan=self.placement_scan)
            else:
                self.read()
            try:
                self.last_hud = self.read_hud()
                break
            except HudPending:
                if attempt == 2:
                    raise
                self.wait(0.15)
        self.check_progress()
        # Results can cover the entire playfield. Recognize them before
        # comparing camera geometry against the saved tower positions.
        wave = next(
            (w.text.casefold() for w in self.words if "wave" in w.text.casefold() and w.y < 0.34),
            None,
        )
        signature = (wave, self.last_hud.cash, len(self.used))
        if signature != self.wave_signature:
            self.wave_signature = signature
            self.wave_changed = time.monotonic()
        elif not self.visual_mode and time.monotonic() - self.wave_changed > 480:
            raise ValueError(
                "The wave, balance, and placement count have been unchanged for eight minutes."
            )
        if (
            not self.last_hud.panel
            and (moved(self.reference, self.frame) if self.preview_base is not None
                 else self.field_shift(self.frame))
            and not (
                self.preview_base is not None
                and self.preview_stable(self.preview_base, self.frame)
            )
        ):
            if self.visual_mode and self.preview_base is not None:
                # A crowded preview can hide the last stable landmarks.
                # Cancel it and let the next plain observation recheck the
                # original map. Never accept a click on an ambiguous view.
                if self.recording is not None:
                    self.recording.remember("obscured-field", self.preview_base)
                    self.recording.remember("obscured-preview", self.frame)
                raise HudPending("Checking camera stability without the placement overlay")
            if self.recheck_field(3, .25) is not None:
                return self.last_hud
            fresh = self.frame
            active = (self.visual_mode and self.map_frame is not None
                      and self.phase in ("placing", "abilities") and self.launched_match)
            def obscured(view):
                return field_offset(self.map_frame, view) is None and terrain_pose(self.map_frame, view) is None

            if active and obscured(fresh):
                # No measurable motion. Let spells and notices clear before
                # trying a camera correction that could move a stationary view.
                self.note("Camera | waiting for terrain to reappear")
                if self.recheck_field(8, .55) is not None:
                    return self.last_hud
                fresh = self.frame
            if (self.visual_mode and self.map_frame is not None and self.camera_recoveries < 2
                    and not self.last_hud.placement_hint and not self.unresolved_click
                    and not (active and self.level == "Summer Hunt" and obscured(fresh))):
                previous = self.phase
                try:
                    self.phase = "setup"
                    if self.camera_screen(fresh):
                        self.camera_recoveries += 1
                        self.note("Restoring overhead view and checking original map edges")
                        if self.desktop.top_down() is not False:
                            self.wait(.6)
                            self.read(scan=self.placement_scan)
                            if self.restore_heading():
                                self.last_hud = self.read_hud()
                                self.reference = scene(self.frame)
                                self.note("Original view verified. Resuming saved positions")
                                return self.last_hud
                finally:
                    self.phase = previous
            if (self.visual_mode and self.phase=="placing" and not self.used
                    and not self.manager.towers and not any(self.placed.values())
                    and not self.unresolved_click and not self.pending_attempt
                    and not getattr(self,"remapped_empty_field",False)
                    and not self.last_hud.placement_hint and self.camera_screen(fresh)):
                self.remapped_empty_field=True
                self.note("No towers placed. Rebuilding the lane from the current view")
                self.opening_road=self.early_route=None
                self.route_samples=[]
                self.phase="opening"
                try:
                    self.last_hud=self.board()
                finally:
                    self.phase="placing"
                self.overview.remember(self.frame)
                self.rejected.clear()
                self.unverified.clear()
                self.crowded_sites.clear()
                self.extra_sites.clear()
                self.platforms.clear()
                raise HudPending("New terrain verified. Restarting placement")
            if active and self.level == "Summer Hunt":
                # Keep the match and all pending receipts alive. read() still
                # services ballots and raises MatchOver for the usual flow.
                if self.recheck_field(1200, 1.0) is not None:
                    self.note("Summer | terrain visible again. Resuming")
                    if self.phase == "placing":
                        raise HudPending("Rechecking the placement counter after camera recovery")
                    return self.last_hud
            raise CameraMismatch("Could not verify the saved tower positions. "
                                 "Restore the original view before resuming.")
        self.remember_field()
        return self.last_hud

    def close_panel(self):
        if self.visual_mode and self.phase == "abilities":
            from .direct import CLOSE, panel
            if panel(self.frame) and self.desktop.confirmed_click(CLOSE, panel, settle=.04):
                self.wait(.23)
                self.frame = self.desktop.capture()
                if not panel(self.frame):
                    self.last_hud.panel = False
                    return
        self.desktop.deselect()
        badge = (
            self.visual_mode
            and tower_close_visible(self.frame)
            and hasattr(type(self.desktop), "confirmed_click")
        )
        if badge:
            pressed = self.desktop.confirmed_click((277 / 800, 227 / 600), tower_close_visible)
        else:
            self.desktop.click(self.neutral)
        for delay in (0.12, 0.15, 0.26):
            self.wait(delay)
            obs = self.observe()
            last = self.pending_attempt
            if (self.visual_mode and self.phase == "placing" and obs.feedback == "cap"
                    and last and self.clock() - last[2] <= 5):
                self.refusal(last[0], last[1], "cap")
            if not obs.panel:
                return
            if badge and not pressed and tower_close_visible(self.frame):
                # Hover may have changed the badge. Use the original neutral
                # target only after a fresh observation confirms the panel.
                self.desktop.click(self.neutral)
                badge = False
        raise ValueError("Could not dismiss the unit panel.")

    def board_scan(self, frame):
        # Live placement uses visual match markers and occupied slots.
        # The read-only preview retains its detailed monetary diagnostics.
        if self.mode == "preview" or not hasattr(type(self.reader), "line"):
            return None
        words = field_wave(frame, self.reader)
        if not words:
            return None
        if self.visual_mode or wave_number(words) is None:
            return words
        money = self.reader.line(frame, (359, 484, 452, 512), 0.82)
        if not money:
            # CompactHUD still verifies the balance from a larger local crop.
            return words
        return [*words, Word(money, 0.51, 0.831)]

    def camera_screen(self, frame):
        """Recheck the hovered client just before the first wheel packet."""
        if (
            self.entering
            or self.phase not in ("setup", "opening")
            or self.mode not in ("play", "repeat")
            or not compact(frame)
            or lobby_surface(frame)
            or blackout(frame)
            or panel_visible(frame)
            or overview_visible(frame, self.reader)
            or invitation(frame)
            or locate(frame, "ModeCancel")
            or locate(frame, "AreaText")
        ):
            return False
        # An old Match HUD token, cards or a Settings cog cannot authorize
        # input. Use evidence in this newly captured game image.
        if field_visible(frame, gear_visible(frame)):
            return True
        if pair(frame) and ballot(frame, self.reader):
            return True
        words = field_wave(frame, self.reader)
        return bool(words and gear_visible(frame) and (countdown(words) or wave_number(words) is not None))

    def set_overhead(self, *, retry=False):
        self.note(
            "Sky still visible. Retrying the overhead camera"
            if retry
            else "Level detected. Zooming in, tilting down and zooming out before the opening vote"
        )
        if self.desktop.top_down() is False:
            self.note("Waiting for a clear level view before moving the camera")
            self.wait(0.08)
            return False
        self.zoom_tried = True
        if self.visual_mode and compact(self.frame):
            self.camera_before = scene(self.frame)
        self.mark_setup("Camera retry" if retry else "Camera")
        return True

    def widen_view(self):
        """Use the full overhead sequence even if Spawn could not be verified."""
        if (
            self.zoom_tried
            or self.entering
            or self.phase != "opening"
            or lobby_surface(self.frame, self.words)
            or (FIELD in self.words and not field_visible(self.frame, gear_visible(self.frame)))
            or self.mode not in ("play", "repeat")
            or not ready_view(self.words)
            or (not gear_visible(self.frame) and FIELD not in self.words)
            or blackout(self.frame)
            or loading_text(self.words)
            or has_settings(self.words)
            or panel_body(self.frame)
            or any(
                re.search(
                    r"\b(victory|defeat|match results|purchase|choose a card|select a card|inventory)\b",
                    w.text,
                    re.I,
                )
                for w in self.words
                if 0.2 < w.x < 0.8 and w.y < 0.8
            )
            or overview_visible(self.frame, self.reader)
        ):
            return False
        self.set_overhead()
        return True  # Always acquire a fresh image before the next decision.

    def path_status(self):
        info = self.path_info
        if not info:
            return ""
        views = info["views"]
        result = f"Path | {info['source']} | {views} view{'s' if views != 1 else ''} | {info['scan_ms']} ms scanning"
        if "heading" in info:
            result += f" | arrow {info['heading']} deg"
            if info["early"]:
                result += " | opening route"
        return result

    def board(self):
        recovered_menu = False

        def covered(frame, words):
            nonlocal recovered_menu
            if not (has_settings(words) or panel_visible(frame)):
                return False
            self.frame = frame
            if (
                recovered_menu
                or self.mode not in ("play", "repeat")
                or not (self.settings_requested or has_settings(words))
            ):
                raise ValueError("A menu is covering the playfield. Stopped before mapping.")
            # Settings can appear late after a gear click or a teleport fade.
            # Discard every map sample collected before closing it.
            close_settings(self, words)
            recovered_menu = True
            return True

        # Wait for loading and HUD readiness independently from the camera
        # budget. At most one additional tilt, with no horizontal orbit.
        views = 2 if self.mode in ("play", "repeat") else 1
        dungeon_retry = self.level == "Dungeon" and self.visual_mode and views == 2
        if dungeon_retry:
            views = 4
        scan_time = 0
        unstable = 0
        for view in range(views):
            for attempt in range(40):
                self.read(scan=self.board_scan)
                if self.phase == "opening" and lobby_surface(self.frame, self.words):
                    self.note("Lobby still visible. Waiting for the level without moving the camera")
                    self.wait(0.15)
                    continue
                if covered(self.frame, self.words):
                    continue
                if self.phase == "opening" and not self.zoom_tried:
                    try:
                        if self.widen_view():
                            continue  # Nothing measured before the wheel can be placed.
                        if self.visual_mode:
                            # Stay in setup if the field is still rendering.
                            # Never advance to a Skip-capable phase early.
                            self.wait(0.10)
                            continue
                    except WindowChanged as change:
                        self.recover_window(change)
                        continue
                if (self.multiplayer and self.phase == "opening" and self.prestart
                        and not self.saw_start and not pair(self.frame)):
                    # A manual vote can remove the buttons before our first scan.
                    self.ready_since = self.clock()
                    self.note("Waiting for the multiplayer start")
                    continue
                if (
                    self.phase == "opening"
                    and wave_number(self.words) is None
                    and (
                        countdown(self.words)
                        or pair(self.frame)
                        or (FIELD not in self.words and ready_view(self.words))
                    )
                ):
                    if attempt == 39:
                        raise ValueError("The opening countdown did not clear.")
                    if self.early_route is None:
                        self.early_route = green_route(self.frame)
                    if self.message != "Waiting for the opening countdown":
                        self.note("Waiting for the opening countdown")
                    self.wait(0.10)
                    continue
                try:
                    observed = self.read_hud()
                except HudPending as exc:
                    if self.mode == "preview" or attempt == 39:
                        raise
                    if self.message != str(exc):
                        self.note(str(exc))
                    self.wait(0.14)
                    continue
                self.mark_setup("HUD ready")
                frames = [self.frame]
                mini = green_route(self.frame)
                self.note(
                    "Checking the minimap against the field"
                    if mini is not None
                    else "Checking the visible lane"
                )
                count = 2 if mini is not None else 3
                started = time.monotonic()
                for _ in range(count - 1):
                    self.wait(0.05)
                    try:
                        frame = self.desktop.capture()
                    except WindowChanged as change:
                        self.recover_window(change)
                        break
                    if (
                        blackout(frame)
                        or invitation(frame)
                        or covered(frame, [])
                        or overview_visible(frame, self.reader)
                    ):
                        break
                    if self.level=="Summer Hunt":
                        from aa_cli.modes.summer import vote
                        if vote(self,frame):
                            break
                    frames.append(frame)
                if len(frames) == count:
                    if self.visual_mode and [c.slot for c in observed.cards] != [
                        c.slot for c in visible_cards(frames[-1])
                    ]:
                        self.note("Waiting for a stable hotbar")
                        continue
                    if moved(scene(frames[0]), frames[-1]):
                        if self.visual_mode and close_view(frames[0],frames[-1],terrain_pose(frames[0],frames[-1])):
                            self.note("Map edges stable despite animation")
                            break
                        unstable += 1
                        if unstable >= 6:
                            raise ValueError("The camera is still moving. Could not confirm a stable lane.")
                        self.note("Waiting for the camera to settle")
                        self.wait(0.06)
                        continue
                    break
            else:
                raise ValueError("The field kept changing while the map was being read.")
            report = {"views": view + 1, "source": "Unconfirmed"}
            try:
                if self.level == "Heaven's Stadium Climb":
                    from aa_cli.modes.stadium import base_sites
                    self.sites = base_sites()
                    self.hills = open_ground(frames[-1], self.sites, self.used) or self.sites.copy()
                    self.coverage = None
                    lane, (w,h) = set(), (104,78)
                    report["source"] = "Stadium central base"
                    self.note("Stadium | covering the base from multiple sides")
                    break
                if self.opening_road and not moved(self.opening_road[2],frames[-1]):
                    (self.sites,self.hills,lane,(w,h)),report["source"],_ = self.opening_road
                    self.note("Using verified pre-vote lane")
                else:
                    self.sites, self.hills, lane, (w, h) = detect_board(
                        frames, early_route=self.early_route, report=report,
                        **({"arrows": self.route_samples} if self.route_samples else {})
                    )
                self.opening_road = None
                self.coverage = LaneCoverage(lane, (w, h), set(self.sites + self.hills))
            except ValueError:
                if panel_body(frames[-1]) and (
                    panel_visible(frames[-1]) or not field_visible(frames[-1],gear_visible(frames[-1]))
                ):
                    raise
                if dungeon_retry and view + 1 < views:
                    self.note("Dungeon | waiting for lane evidence in the same view")
                    self.wait(.45)
                    continue
                if view + 1 == views or not gear_visible(frames[-1]):
                    if not self.visual_mode or not all(field_visible(f, gear_visible(f)) for f in frames):
                        raise
                    # A verified field can still have an unreadable road.
                    # Probe near the player with the same red and preview
                    # checks. Never claim that a guessed site is a lane.
                    self.sites = [
                        (x / 800, y / 600)
                        for radius in (84, 125, 165, 205)
                        for dx, dy in (
                            (-1, 0),
                            (1, 0),
                            (-0.74, -0.66),
                            (0.74, -0.66),
                            (-0.74, 0.66),
                            (0.74, 0.66),
                            (0, -1),
                            (0, 1),
                        )
                        for x, y in [(400 + dx * radius, 300 + dy * radius)]
                        if 165 < x < 635 and 153 < y < 425
                    ]
                    self.hills = list(reversed(self.sites))
                    self.coverage = None
                    lane, (w, h) = set(), (104, 78)
                    report = {"views": view + 1, "source": "Placement previews near player"}
                    break
            else:
                break
            finally:
                scan_time += time.monotonic() - started
                report["scan_ms"] = round(scan_time * 1000)
                self.path_info = report
                logger.info("%s", self.path_status())
            self.note("Checking one more angle for the enemy path")
            try:
                self.desktop.orbit(0, 145)
                self.wait(0.18)
            except WindowChanged as change:
                self.recover_window(change)
        self.frame = frames[-1]
        self.reference = scene(self.frame)
        self.map_frame = self.frame.copy()
        self.field_backup = self.verified_field = None
        self.next_field_sample = 0
        self.next_repeat_jump = self.clock() + 600
        self.lane_overlay = (lane, (w, h))
        self.neutral = (0.77, 0.28)
        if lane:
            neutral = min(lane, key=lambda p: dist((p[0] / w, p[1] / h), (0.62, 0.52)))
            self.neutral = ((neutral[0] + 0.5) / w, (neutral[1] + 0.5) / h)
        return observed

    def refresh_priority_unit(self, slot, frame):
        """Recheck the printed strip away from opening animations and tooltips."""
        if not compact(frame) or not hasattr(type(self.reader), "line"):
            return
        current = self.units.get(slot, Unit())
        if current.rotation or current.name in ("Bulby", "C.E.O.", "Shadow Sorcerer (Ritual)"):
            return
        if not self.placed[slot] and ritual_card(frame, self.reader, slot):
            self.units[slot] = printed_unit("Shadow Sorcerer (Ritual)")
            self.deferred.discard(slot)
            return
        x = 214 + 64 * (slot - 1)
        for inset, y, bottom in ((0,559,571), (20,558,572), (14,559,572), (1,558,572), (0,557,572), (0,560,572)):
            unit = printed_unit(self.reader.line(frame, (x+inset,y,x+55,bottom), .78))
            if unit.rotation or unit.name in ("Bulby", "C.E.O."):
                self.units[slot] = unit
                self.deferred.discard(slot)
                self.note(f"Slot {slot} | hotbar confirmed {unit.name}")
                return

    def quick_team(self, gallery):
        """Read the name strip once. Resolve unfamiliar terrain on first use."""
        if not hasattr(type(self.reader), "line") or self.frame.size != (800, 600):
            return False
        if not self.initial or any(c.slot is None for c in self.initial):
            return False
        for card in self.initial:
            self.desktop.guard()
            slot = card.slot
            portrait = gallery.get(f"slot{slot}", {}).get("label", "")
            name = "" if portrait == "unknown" else portrait
            if not name:
                left = 214 + 64 * (slot - 1)
                name = self.reader.line(self.frame, (left, 559, left + 55, 571), 0.83)
                if not name:
                    name = self.reader.line(self.frame, (left + 2, 560, left + 54, 571), 0.83)
                # Short right-aligned names can merge with animated icons.
                guess = printed_unit(name)
                if not guess.support and guess.name not in PRINTED_UNITS.values():
                    if ritual_card(self.frame, self.reader, slot):
                        name = "Shadow Sorcerer (Ritual)"
                    for inset, top in ((6, 559), (20, 558), (14, 559), (11, 558), (17, 558)):
                        tight = self.reader.line(self.frame, (left + inset, top, left + 55, 572), 0.80)
                        if re.sub(r"[.\s]", "", tight.lower()) in PRINTED_UNITS:
                            name = tight
                            break
            unit = printed_unit(name)
            self.units[slot] = unit
            if not unit.name or unit.terrain == "unknown":
                self.deferred.add(slot)
        return True

    def inspect_card(self, slot, card):
        """Check one tooltip without paying for every card at match entry."""
        clean = self.frame
        self.desktop.aim((card.x, card.y - 0.024))
        self.wait(0.18)
        fresh = self.desktop.capture()
        if blackout(fresh):
            self.read()
            return
        left = max(12, round(card.x * 800) - 185)
        box = (left, 230, min(788, left + 370), 515)
        difference = ImageChops.difference(clean.crop(box), fresh.crop(box)).convert("L")
        count = sum(difference.histogram()[34:])
        unit = self.units[slot]
        if count > 0.06 * difference.width * difference.height:
            words = self.reader(fresh.crop(box))
            old = {w.text.casefold() for w in self.words if 0.37 < w.y < 0.87}
            tip = [w for w in words if w.text.casefold() not in old]
            refined = identify(tip, unit.name)
            self.units[slot] = Unit(
                refined.name or unit.name,
                refined.terrain if refined.terrain != "unknown" else unit.terrain,
            )
        self.deferred.discard(slot)
        self.desktop.aim(self.neutral)
        self.wait(0.08)

    def identify_team(self):
        gallery = recognize(self.frame, portrait_templates(self.settings.root))
        if self.quick_team(gallery):
            self.note(
                "Hotbar | " + ", ".join(f"{k} {u.name or 'checking on use'}" for k, u in self.units.items())
            )
            return
        clean_frame = self.frame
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
            self.units[slot] = unit
        self.desktop.aim(self.neutral)
        self.wait(0.25)
        self.note(
            "Hotbar | "
            + ", ".join(f"{i}: {u.name or 'unreadable'} ({u.terrain})" for i, u in self.units.items())
        )

    def run(self, *, offline=None, reader=None):
        self.wait(0.05)
        # Playback has no Windows fallback, even on a Windows computer.
        self.desktop = Desktop(self.cancel) if offline is None else offline
        if offline is None:
            self.desktop.dock = self.dock_link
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
        if self.mode == "area":
            from aa_cli.navigation.journey import travel_area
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
            if self.level == "Summer Hunt":
                from aa_cli.modes.summer import farm
                return farm(self)
            if self.level.startswith("Misty Village"):
                from aa_cli.modes.misty import farm
                return farm(self)
            if self.level == "Dungeon Keys":
                from aa_cli.modes.dungeon_keys import collect
                return collect(self)
            if self.level == "Dungeon":
                from aa_cli.modes.dungeon import farm
                return farm(self)
            if self.level in ("Challenge", "Daily Challenge"):
                from aa_cli.modes.challenge import challenges
                return challenges(self)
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
                self.save_match(exc)
                if (self.mode != "repeat" or not self.level.endswith(" Infinite")
                        or self.lobby_retries >= 2):
                    raise
                self.lobby_retries += 1
                self.note(f"Lobby confirmed twice. Re-entering {self.level} ({self.lobby_retries}/2)")
                self.reset_match()
                self.navigating = True
                self.lobby_scan = LobbyScan()
                enter_match(self)
                self.entering = self.navigating = False
                continue
            except MatchOver as result:
                self.lobby_retries = 0
                self.completed += 1
                self.save_match(result)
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
                replay_match(self)
                self.launched_match = True
                self.phase = "entry"
                self.entering = False

    def prepare_view(self):
        if lobby_surface(self.frame, self.words):
            return
        try:
            self.note(f"Spawn check | gear {gear_visible(self.frame)} | vote {self.prestart} | wave {wave_number(self.words)}")
            positioned = position_at_spawn(self)
        except WindowChanged as exc:
            self.recover_window(exc)
            words = settings_words(self)
            if self.spawn_sent or not has_settings(words):
                if self.settings_requested or has_settings(words):
                    close_settings(self, words)
                return
            positioned = search_settings(self, words)
        if not positioned:
            return
        self.mark_setup("Spawn click")
        if (
            ready_view(self.words)
            and not has_settings(self.words)
            and not lobby_surface(self.frame, self.words)
        ):
            self.set_overhead()

    def play_field(self):
        if self.solo:
            for _ in range(20):
                if solo_vote(self.frame,self.reader):
                    self.words = [FIELD]
                    self.prestart = self.launched_match = True
                    self.note("Solo match confirmed at opening vote")
                    break
                self.wait(.24)
                self.frame = self.desktop.capture()
            else:
                raise ValueError("Solo start requires a 0/1 opening vote. Gameplay withheld.")
        if self.mode in ("play", "repeat"):
            self.setup_start = time.monotonic()
            self.visual_mode = compact(self.frame) and hasattr(type(self.reader), "line")
            if self.visual_mode and not self.launched_match and not self.prestart:
                # Reattaching after an interrupted selection must not map the
                # red preview as terrain or drag a ghost while positioning.
                self.desktop.deselect()
                self.wait(0.15)
        self.entering = False
        self.phase = "setup"
        try:
            if self.prestart or (self.visual_mode and self.launched_match):
                # The gear may render a few frames after the Start dialog.
                for _ in range(12):
                    if gear_visible(self.frame):
                        break
                    self.wait(0.08)
                    self.read(
                        scan=lambda frame: (
                            field_wave(frame, self.reader) if hasattr(type(self.reader), "line") else None
                        )
                    )
            # The countdown usually has the clearest line. Keep only its
            # green pixels, never a pre-teleport position or heading.
            if self.prestart or countdown(self.words) or wave_number(self.words) == 0:
                self.early_route = green_route(self.frame)
            self.prepare_view()
        except WindowChanged as exc:
            # Reacquire a fresh screen after an interrupted drag. Never
            # repeat an unconfirmed teleport or an incomplete zoom sequence.
            self.recover_window(exc)
            words = settings_words(self)
            if has_settings(words) or (self.settings_requested and panel_visible(self.frame)):
                close_settings(self, words)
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
        if (self.visual_mode and not self.walk_checked and self.lane_overlay[0]
                and self.path_info.get("source","").startswith("Opening arrows")):
            self.approach_lane((self.sites,self.hills,*self.lane_overlay))
        self.overview.remember(self.frame)
        while not self.placement_pass_done():
            try:
                self.place()
            except HudPending as exc:
                self.note(str(exc))
                self.wait(0.22)
            if not self.placement_pass_done():
                self.wait(0.1)
        if self.placement_retries:
            self.mark_setup("Upgrading confirmed towers with placement retries pending")
        else:
            self.mark_setup("Placement plan complete" if self.plan.placement else "All slots capped")
        if self.placements_only:
            return "Placement test complete. All slots capped. Upgrades left unchanged."
        if self.visual_mode:
            from .direct import manage, restore
            fresh = self.desktop.capture()
            for slot in self.units:
                self.refresh_priority_unit(slot, fresh)
            if getattr(self, "positions_from", None):
                restore(self, self.positions_from)
            return manage(self)
        self.phase = "overview"
        self.overview.upgrade()
        self.phase = "abilities"
        self.mark_setup("Team auto-upgrade")
        from .direct import watch_match
        watch_match(self, True)

    def cards(self, obs):
        if len(obs.cards) != len(self.initial) or any(
            abs(a.x - b.x) > 0.016 or abs(a.y - b.y) > 0.025 or a.cost != b.cost
            for a, b in zip(obs.cards, self.initial)
        ):
            raise ValueError("Hotbar readings changed. Check the screenshot before another run.")
        return ((c.slot or index, c) for index, c in enumerate(obs.cards, 1))

    def remaining_slots(self):
        slots = {c.slot or i for i, c in enumerate(self.initial, 1)}
        if slots and self.plan.placement and slots.isdisjoint(dict(self.plan.placement)):
            raise ValueError("No detected hotbar slots match plan place.")
        pending = self.plan.pending(slots, self.capped | self.commander_targets | self.planned_done, self.placed)
        if (self.level == "Heaven's Stadium Climb" and not self.plan.placement
                and self.visual_mode and any(not self.rotation_slot(s) for s in self.capped)):
            # Start the buff clock while the rest of the team deploys.
            # Keep the current slot until its last click has a receipt.
            active = self.unresolved_click[0] if self.unresolved_click else None
            from .overview import currency_slots
            # Establish coverage before committing to four support placements.
            income = currency_slots(self.units)
            def priority(s):
                first = not self.placed[s] and s not in income and not self.units.get(s, Unit()).support
                return (s != active, not first, not self.rotation_slot(s))
            pending.sort(key=priority)
        if self.slot_retry_at:
            now = self.clock()
            owner = self.unresolved_click[0] if self.unresolved_click else None
            pending.sort(key=lambda slot: (slot != owner, self.slot_retry_at.get(slot,0)>now))
        return [s for s in pending if s not in self.placement_retries]

    def deployed(self):
        return bool(self.initial) and not self.placement_retries and not self.remaining_slots()

    def placement_pass_done(self):
        # A deferred slot is still below its limit. Allow direct upgrades
        # only once every other planned slot has had its placement turn.
        return self.deployed() or (bool(self.placement_retries) and bool(self.manager.towers)
                                   and not self.placements_only and not self.remaining_slots())

    def postpone_placement(self, slot, delay=12):
        # Keep an unanswered world click attached to its own slot until
        # that card is selected again. Never infer a cap from failed clicks.
        if self.unresolved_click and self.unresolved_click[0] == slot:
            self.held_clicks[slot] = self.unresolved_click
            self.unresolved_click = None
        if self.pending_attempt and self.pending_attempt[0] == slot:
            self.pending_attempt = None
        self.placement_retries[slot] = self.clock() + delay
        self.placement_stalls[slot] = 0
        self.extra_sites.pop(slot, None)
        self.note(f"Slot {slot} | {self.placed[slot]} confirmed. Retrying placement in {delay}s")

    def reopen_slot(self, slot):
        del self.placement_retries[slot]
        self.unresolved_click = self.held_clicks.pop(slot, None)
        self.note(f"Slot {slot} | checking the counter and nearby ground again")

    def retry_placement(self):
        """Take a short placement turn between upgrades and after Max."""
        slot = min(self.placement_retries, key=self.placement_retries.get, default=None)
        if (slot is None or self.clock() < self.placement_retries[slot]
                or self.manager.schedule.upcoming(self, 6.0)):
            return False
        prior = self.phase
        count = self.placed[slot]
        self.reopen_slot(slot)
        self.phase = "placing"
        try:
            # One placement and a fresh counter read, then yield to upgrades.
            self.place(rounds=2)
        except HudPending as exc:
            self.note(str(exc))
        finally:
            self.phase = prior
        if slot in self.remaining_slots():
            self.postpone_placement(slot, 3 if self.placed[slot] > count else 12)
        return True

    def rotation_slot(self, slot):
        return self.visual_mode and bool(self.units.get(slot, Unit()).rotation)

    def next_site(self, slot, blocked=frozenset()):
        unit = self.units.get(slot, Unit())
        rejected = self.rejected[slot]
        if self.visual_mode and unit.terrain == "hill":
            pads = [p for p in self.platforms.get(slot, ()) if p not in self.used
                    and p not in rejected and p not in blocked
                    and all(distance(p, q) >= 22 for q in self.used)]
            if not pads:
                return None
            if self.level == "Heaven's Stadium Climb":
                from aa_cli.modes.stadium import defend_center
                return defend_center(pads, self.manager.towers)
            if self.coverage:
                return self.coverage.best(pads)
            return min(pads, key=lambda p: min((distance(p,q) for q in self.used), default=0))
        if self.level == "Heaven's Stadium Climb" and not unit.support:
            from aa_cli.modes.stadium import defend_center
            pads = [p for p in self.platforms.get(slot, ()) if p not in self.used
                    and p not in rejected and p not in blocked
                    and 175 <= p[0]*800 <= 580 and 145 <= p[1]*600 <= 435
                    and all(distance(p, q) >= 22 for q in self.used)]
            if pads:
                return defend_center(pads, self.manager.towers)
        if (self.visual_mode and self.placement_stalls[slot] >= 5
                and not self.rotation_slot(slot) and not unit.support):
            # A silent preview failure must not keep selecting the same
            # highest-ranked cluster. Explore distinct terrain candidates.
            # Spread probes across previously unexplored open patches.
            fresh = [p for p in self.extra_sites.get(slot, ())
                     if p not in blocked and p not in rejected and p not in self.used
                     and p not in self.crowded_sites and all(distance(p,q) >= 28 for q in self.used)]
            if self.coverage:
                fresh = self.coverage.near_lane(fresh)
            if fresh:
                tried = set(blocked) | rejected | self.crowded_sites
                if tried:
                    return max(fresh, key=lambda p: min(85, min(distance(p,q) for q in tried)))
                return fresh[(self.placement_stalls[slot]-5) % len(fresh)]
            pool = list(dict.fromkeys(self.sites + (self.hills if unit.terrain == "unknown" else [])))
            pool = [p for p in pool if p not in self.used and p not in rejected and p not in blocked]
            if self.coverage:
                pool = self.coverage.near_lane(pool)
            if pool:
                def separation_from_towers(p):
                    return min((distance(p, t.point) for t in self.manager.towers), default=110)
                pool.sort(key=lambda p: (p in self.crowded_sites,
                                         separation_from_towers(p) < 30))
                # Visit the whole pool before revisiting the first site.
                return pool[(self.placement_stalls[slot] - 5) % len(pool)]
        # Silent preview failures do not populate rejected. Alternate terrain
        # probes for unknown units after repeated failures as well.
        probe_hills = (self.visual_mode and unit.terrain == "unknown"
                       and self.placement_stalls[slot] >= 5
                       and (self.placement_stalls[slot] // 5) % 2 == 1)
        use_hills = unit.terrain == "hill" or probe_hills or (unit.terrain == "unknown" and len(rejected) % 2)
        primary = self.hills if use_hills and (self.hills or unit.terrain == "hill") else self.sites
        if self.rotation_slot(slot) and self.placed[slot]:
            points = [t.point for t in self.manager.towers if t.slot == slot]
            primary = [p for p in self.sites if all(22 <= distance(p, q) <= MAX_SPAN for q in points)]
            if not primary:
                raise NoPlacementSite(f"No sites within the {unit.name} cluster")
        candidates = [p for p in primary if p not in self.used and p not in rejected and p not in blocked]
        if not candidates and unit.terrain in ("unknown", "hybrid") and not self.rotation_slot(slot):
            candidates = [
                p
                for p in self.hills + self.sites
                if p not in self.used and p not in rejected and p not in blocked
            ]
        if not candidates and blocked:
            return None
        if not candidates and self.visual_mode and rejected:
            # Terrain overlays and crowding can change. Revisit the rejected
            # sites only after a full pass, never a confirmed occupied point.
            self.note(f"Slot {slot} | retrying placement sites")
            self.wait(0.45)
            rejected.clear()
            candidates = [p for p in primary if p not in self.used]
        if not candidates:
            raise NoPlacementSite(f"Slot {slot} has no unused sites left. Upgrades withheld.")
        def separation(p, q):
            return dist((p[0] * 800, p[1] * 600), (q[0] * 800, q[1] * 600))

        if self.visual_mode and self.used:
            spaced = [p for p in candidates if all(separation(p, q) >= 22 for q in self.used)]
            candidates = spaced or candidates
            # Repeated silent misses at the same point on different cards
            # waste a placement attempt. Prefer other valid neighbors.
            candidates = [p for p in candidates if p not in self.crowded_sites] or candidates
            if self.placement_stalls[slot] >= 2 and self.crowded_sites:
                # A neighboring grid cell may still lie on the same blocked footprint.
                clear = [p for p in candidates if all(separation(p,q)>=20 for q in self.crowded_sites)]
                candidates = clear or candidates
        if self.visual_mode and self.rotation_slot(slot):
            from .commander import cluster_options
            candidates = cluster_options(candidates, 3 - self.placed[slot])
            # The selected-unit chevron appears above the unit. Keep it
            # clear of the fixed ability switch where the cluster permits.
            clear = [p for p in candidates if not
                     (276 <= 800*p[0] <= 363 and 248 <= 600*p[1] <= 312)]
            candidates = clear or candidates
        if self.coverage and not unit.support:
            candidates = self.coverage.near_lane(candidates)
            # Leave enough space to reselect income towers individually.
            # Do not expand beyond the preferred lane band to do so.
            if self.visual_mode and unit.name in ("C.E.O.", "Bulby") and self.used:
                clear = [p for p in candidates if all(separation(p, q) >= 38 for q in self.used)]
                candidates = clear or candidates
        highlights = [p for p in self.platforms.get(slot, ()) if p in candidates]
        if self.rotation_slot(slot) and self.placed[slot]:
            return min(candidates, key=lambda p: (max(distance(p, q) for q in points),
                                                   sum(distance(p, q) for q in points)))
        if unit.rotation == "magic" and self.manager.towers:
            from .overview import currency_slots
            income = currency_slots(self.units)
            damage = [t.point for t in self.manager.towers
                      if t.slot not in income and not self.units[t.slot].support]
            if damage:
                # Anchor on the damage group before considering highlighted
                # terrain, which can be on the opposite side of the map.
                return min(candidates, key=lambda p: (
                    sum(min(distance(p,q), MAX_SPAN) for q in damage),
                    min(distance(p,q) for q in damage)))
        if unit.support and self.manager.towers:
            allies = [t.point for t in self.manager.towers if not self.units[t.slot].support]
            if allies:
                nearby = [p for p in candidates if min(separation(p, q) for q in allies) <= 145]
                if nearby:
                    candidates = nearby
                    highlights = [p for p in highlights if p in nearby]
        if self.level == "Heaven's Stadium Climb" and not unit.support:
            from aa_cli.modes.stadium import defend_center
            return defend_center(candidates, self.manager.towers)
        if highlights:
            candidates = highlights
        elif not use_hills and slot in self.extra_sites:
            available = set(candidates)
            choices = [p for p in self.extra_sites[slot] if p in available]
            # Stay near the group while giving the clearest patches a turn.
            candidates = choices[:6] or candidates
        if unit.support:
            group = [t.point for t in self.manager.towers if self.units[t.slot].support == unit.support]
            allies = group or [t.point for t in self.manager.towers]
            if allies:
                return min(
                    candidates,
                    key=lambda p: (max(separation(p, q) for q in allies), sum(separation(p, q) for q in allies)),
                )
        if self.visual_mode and self.manager.towers:
            # Points are normalized to 800 x 600. Preserve terrain, preview
            # exclusions and lane coverage while growing from proven sites.
            def neighbors(p):
                close = [t for t in self.manager.towers if separation(p, t.point) <= 76]
                return sum(t.slot == slot for t in close), len(close)

            scores = {p: neighbors(p) for p in candidates}
            best = max(scores.values())
            if best[1]:
                candidates = [p for p in candidates if scores[p] == best]
                def nearest(p):
                    return min(separation(p, t.point) for t in self.manager.towers)
                radius = min(map(nearest, candidates)) + 14
                candidates = sorted((p for p in candidates if nearest(p) <= radius), key=nearest)
        return self.coverage.best(candidates) if self.coverage and not unit.support else candidates[0]

    def refusal(self, slot, site, feedback, *, counter_limit=None):
        if self.recording is not None:
            self.recording.remember(f"slot-{slot}-{feedback}", self.frame, point=site,
                                    counter=self.card_counts.get(slot) if counter_limit else None)
        self.pending_attempt = None
        if feedback == "cap":
            self.unresolved_click = None
            self.capped.add(slot)
            limit = counter_limit or reported_limit(self.words)
            if limit is not None:
                self.reported_limits[slot] = limit
            self.note(
                f"Slot {slot} reached its limit of {limit}"
                if limit
                else f"Slot {slot} reached its limit after {self.placed[slot]} observed placements"
            )
            if self.visual_mode:
                self.last_detail = self.clock()
                self.wait(0.45)
        elif feedback == "terrain":
            self.rejected[slot].add(site)
            restriction = terrain_restriction(self.words)
            if restriction:
                self.units.setdefault(slot, Unit()).terrain = restriction
            self.note(f"Slot {slot} needs another site")
        elif feedback == "funds":
            # Waiting for cash says nothing about the selected terrain.
            self.placement_stalls[slot] = max(0, self.placement_stalls[slot] - 1)
            self.funds_until = self.clock() + 2.4
            if self.visual_mode and getattr(self.frame,"size",None)==(800,600):
                self.funds_watch = (slot, self.clock()+7, self.frame.crop((365,489,436,508)))
            self.note(f"Slot {slot} needs income. Retrying the same card")
        else:
            raise ValueError("Unexpected placement response. Upgrades withheld.")

    def check_counter(self, slot, site, before, frame):
        """A full hotbar card needs no clear ground and authorizes no map click."""
        if not self.visual_mode or not isinstance(frame, Image.Image):
            return False
        red = red_counter(frame, slot)
        rotating = self.rotation_slot(slot)
        count = selection_count(frame, self.reader, slot)
        if not count:
            return False
        if count[0] == count[1] and (not red or red_counter(before, slot)):
            # Red artwork can fill the unselected card. Require a new
            # fraction, then verify it again on the fresh capture below.
            x = 239 + 64 * (slot - 1)
            box = (x - 18, 506, x + 19, 524)
            if (before.crop(box).tobytes() == frame.crop(box).tobytes()
                    or selection_count(before, self.reader, slot) == count):
                return False
        limit = dict(self.plan.placement).get(slot)
        if limit and limit <= count[0] < count[1]:
            self.wait(.08)
            fresh = self.desktop.capture()
            if selection_count(fresh, self.reader, slot) == count:
                self.reconcile_click(slot, count, proof=fresh)
                self.planned_done.add(slot)
                self.note(f"Slot {slot} | requested {limit} reached")
            return True
        if rotating and 4 <= count[0] < count[1]:
            self.wait(.08)
            fresh = self.desktop.capture()
            if (blackout(fresh) or panel_visible(fresh) or tower_close_visible(fresh)
                    or invitation(fresh) or selection_count(fresh, self.reader, slot) != count):
                return False
            self.frame = fresh
            self.reconcile_click(slot, count, proof=fresh)
            self.commander_targets.add(slot)
            self.note(f"{self.units[slot].name} target reached | {count[0]}/{count[1]} | {self.placed[slot]} positions confirmed")
            return True
        if count[0] != count[1]:
            if self.preview_base is not None:
                self.preview_count = (slot, count)
            # An early capture may still display the previous count. It
            # cannot discard the only outstanding location while the ghost
            # animates. Consume unchanged readings only at the next click.
            last = self.unresolved_click
            if (last and last[0] == slot and count[0] < count[1]
                    and count == (last[2][0] + 1, last[2][1])):
                self.reconcile_click(slot, count, proof=frame)
            elif (last and last[0] == slot and last[2] == count
                  and self.placement_stalls[slot] >= 5 and self.placement_stalls[slot] % 5 == 0 and not rotating
                  and not self.plan.placement and len(self.remaining_slots()) > 1
                  and self.clock() >= self.slot_retry_at.get(slot,0)):
                # Confirm a stale count again before giving another slot a turn.
                # Never lose the one location awaiting a server receipt.
                self.wait(.22)
                fresh = self.desktop.capture()
                if selection_count(fresh,self.reader,slot) == count:
                    self.reconcile_click(slot,count)
                    self.pending_attempt = None
                    self.slot_retry_at[slot] = self.clock()+12
                    self.note(f"Slot {slot} unchanged at {count[0]}/{count[1]}. Trying another unit before retrying")
                    return True
            return False
        self.wait(0.08)
        fresh = self.desktop.capture()
        if (
            blackout(fresh) or panel_visible(fresh) or tower_close_visible(fresh)
            or invitation(fresh) or selection_count(fresh, self.reader, slot) != count
        ):
            return False
        self.frame = fresh
        self.reconcile_click(slot, count)
        self.note(f"Slot {slot} | confirmed counter {count[0]}/{count[1]} twice")
        self.refusal(slot, site, "cap", counter_limit=count[1])
        return True

    @staticmethod
    def covered_view(frame):
        # A tree or roof between the camera and avatar wipes out central detail.
        area = frame.crop((345,245,455,355)).convert("L")
        return ImageStat.Stat(area).stddev[0] < 4

    def follow_minimap(self, current, step):
        """Use the opening countdown for walking, without two trips through Settings."""
        reference = current
        deadline = self.clock() + 8.5
        stalled = False
        jumped = False
        obscured_steps = []
        for index in range(7):
            if (not step or not step.target or not pair(current) or panel_visible(current)
                    or blackout(current) or self.clock() >= deadline):
                break
            x,y = step.target
            dx,dy = (x-.5)*800, (y-.5)*600
            keys = (("D" if dx>0 else "A") if abs(dx)>.38*abs(dy) else "") + (
                ("S" if dy>0 else "W") if abs(dy)>.38*abs(dx) else "")
            self.note(f"Minimap | {step.progress:.0%} from heart. Following lane {keys}")
            if stalled:
                if jumped:
                    break
                self.desktop.jump()
                jumped = True
            # Clear the heart icon on the first stride so the markers stay separate.
            stride = 1.35 if index == 0 else 1.05
            if abs(step.progress-.5) < .25:
                stride = .4
            self.desktop.walk(keys,stride,stop_when=lambda f: not pair(f))
            self.wait(.21)
            current = self.desktop.capture()
            if self.covered_view(current) and pair(current):
                self.wait(.14)
                current = self.desktop.capture()
            if self.covered_view(current) and pair(current) and not panel_visible(current):
                obscured_steps.append((keys,stride))
                under = map_approach(current,self.early_route,reference=reference)
                # Adjacent trees can obscure successive steps. Stay on the
                # minimap only while the arrow advances toward the middle.
                if (len(obscured_steps)<3 and under and under.target
                        and abs(under.progress-.5)<abs(step.progress-.5)-.02
                        and index<6 and self.clock()+1.4 < deadline):
                    self.note("Minimap | crossing obstruction toward clear ground")
                    step = under
                    continue
                self.note("Minimap | view obstructed. Backing out toward last clear view")
                for keys,stride in reversed(obscured_steps):
                    reverse = keys.translate(str.maketrans("WASD","SDWA"))
                    self.desktop.walk(reverse,stride,stop_when=lambda f: not pair(f))
                    self.wait(.3)
                    current = self.desktop.capture()
                    if not self.covered_view(current) or not pair(current) or panel_visible(current):
                        break
                step = map_approach(current,self.early_route,reference=reference)
                break
            obscured_steps.clear()
            previous, step = step, map_approach(current,self.early_route,reference=reference)
            if step is None and pair(current):
                self.wait(.16)
                current = self.desktop.capture()
                step = map_approach(current,self.early_route,reference=reference)
            if not step or abs(step.progress-.5) > abs(previous.progress-.5)+.035:
                break
            stalled = dist(previous.marker,step.marker) < 5
        if step:
            self.lane_summary = f"Minimap | {step.progress:.0%} along lane from heart after movement"
            self.note(self.lane_summary)
        else:
            self.note("Minimap | marker lost. Stopping to rescan terrain")
        return current

    def walk_to_road(self, start, point, distance):
        from aa_cli.navigation.roblox_mode import movement_mode
        try:
            movement_mode(self, True)
            self.wait(.48)
            self.desktop.walk_to(point)
            self.wait(.65)
            if not moved(scene(start),self.desktop.capture()):
                self.note("Lane | retrying on the road")
                x,y = point
                scale = 1.0 if distance<=65 else min(1.24,distance/max(1,distance-44))
                self.desktop.walk_to((max(.19,min(.79,.5+(x-.5)*scale)),
                                      max(.2,min(.74,.5+(y-.5)*scale))))
            prior = start
            stable = 0
            for i in range(24):
                self.wait(.22)
                current = self.desktop.capture()
                changing = moved(scene(prior),current)
                # Animated summons and votes can keep a still map visually busy.
                if changing and i>=6 and aligned(terrain_pose(prior,current)):
                    changing = False
                stable = 0 if changing else stable+1
                prior = current
                if i >= 5 and stable >= 3:
                    break
            else:
                raise ValueError("Still moving. Placement withheld")
        finally:
            if not self.cancel.is_set():
                movement_mode(self, False)
        self.wait(.25)
        current = self.desktop.capture()
        if not moved(scene(start),current):
            x,y = point
            keys = (("D" if x>.5 else "A") if abs(x-.5)>.065 else "") + (
                ("S" if y>.5 else "W") if abs(y-.5)>.085 else "")
            if keys and not panel_visible(current) and not blackout(current):
                self.note(f"Lane | short keyboard approach {keys}")
                self.desktop.walk(keys,.46)
                self.wait(.35)
                current = self.desktop.capture()
        return current

    def approach_lane(self, road, *, before_vote=False, step=None):
        from aa_cli.vision.board import walk_target, supported_lane
        lane = supported_lane(road[2]) if road else set()
        if not lane and step is None:
            return False
        distance = min((dist((400,300),((x+.5)*800/road[3][0], (y+.5)*600/road[3][1])) for x,y in lane), default=None)
        previous_distance = self.walk_distance
        if previous_distance is not None and distance is not None:
            self.lane_summary = f"Lane distance | {self.walk_distance:.0f} → {distance:.0f} pixels"
            self.note(self.lane_summary)
            self.walk_distance = None
        # Only the rescan from moving arrows can extend a pre-vote approach.
        follow = (before_vote and distance is not None and previous_distance is not None and self.walk_steps == 1
                  and 115 < distance <= previous_distance - 25)
        if (self.walk_checked and not follow) or self.used or any(self.placed.values()) or self.manager.towers:
            return False
        self.walk_checked = True
        point = step.target if step else walk_target(lane,road[3])
        if point is None:
            self.lane_summary = f"Lane | distance {distance:.0f}px. Keeping position"
            self.note(self.lane_summary)
            return False
        if not before_vote:
            self.desktop.deselect()
            self.pending_attempt = None
            self.wait(.22)
        start = self.desktop.capture()
        if panel_visible(start) or blackout(start) or (before_vote and not pair(start)):
            return False
        self.walk_steps += 1
        if step:
            current = self.follow_minimap(start, step)
        else:
            self.walk_distance = distance
            destination = "track interior" if distance<=65 else "nearest edge"
            self.note(f"Lane | walking toward {destination} {point}")
            current = self.walk_to_road(start, point, distance)
        self.note("Lane | " + ("view changed" if moved(scene(start),current) else "movement unconfirmed") + ". Rescanning")
        self.route_samples = []
        self.early_route = None
        self.frame = current
        if before_vote:
            if pair(current):
                self.route_samples = [current]
                self.early_route = green_route(current)
                for _ in range(7):
                    self.wait(.13)
                    fresh = self.desktop.capture()
                    if not pair(fresh):
                        break
                    self.route_samples.append(fresh)
                from aa_cli.vision.board import arrow_lane
                lane = arrow_lane(self.route_samples,self.route_samples[-1],(104,78),(7,8,97,62))
                if lane:
                    if self.approach_lane(([],[],lane,(104,78)),before_vote=True):
                        return True
            self.note("Pre-vote positioning complete")
            return True
        self.phase = "opening"
        try:
            self.board()
        finally:
            self.phase = "placing"
        self.overview.remember(self.frame)
        return True

    def aim_preview(self, slot, card, site):
        """Rerank before committing. Never infer a cap, success or hill from tint."""
        before = self.frame
        candidates = set(self.sites + self.hills) - self.used - self.rejected[slot]
        excluded = set(self.unverified[slot])
        neighbors = []
        def alternative_site(avoid):
            for p in neighbors:
                if p not in avoid and p not in self.used:
                    return p
            return self.next_site(slot, avoid)

        self.preview_base = before
        try:
            for attempt in range(5):
                self.desktop.aim(site)
                # SetCursorPos alone leaves Roblox's ghost on the hotbar.
                # Deliver relative motion before reading highlights/counters.
                if self.visual_mode and hasattr(type(self.desktop), "nudge"):
                    self.desktop.nudge()
                self.wait(0.085)
                # Use the hover time to check all sites without OCR. Only
                # skip broad regions that persist in a second capture.
                early = self.desktop.capture() if isinstance(before, Image.Image) else None
                if early is not None:
                    self.check_match_end(early)
                if self.level=="Summer Hunt" and early is not None:
                    from aa_cli.modes.summer import vote
                    if vote(self,early):
                        raise BallotInterrupted("Summer vote closed. Reselecting the unit")
                placed = self.placed[slot]
                if self.check_counter(slot, site, before, early):
                    return None
                # The fallback grid is provisional even when the pre-vote walk
                # already finished. Verify it against the actual placement overlay.
                verify_lane = getattr(self, "path_info", {}).get("source") in (
                    "Terrain", "Placement previews near player")
                if (self.visual_mode and attempt == 0 and not self.used
                        and (verify_lane or not self.walk_checked or self.walk_distance is not None)
                        and isinstance(early, Image.Image) and self.units[slot].terrain != "hill"):
                    from aa_cli.vision.board import preview_road
                    edges = self.level == "Dungeon" or not self.walk_checked or self.walk_distance is not None
                    if edges:
                        # Keep the ghost and its range ring away from the lane.
                        self.desktop.aim((.29,.80))
                        self.desktop.nudge()
                        self.wait(.18)
                        early = self.desktop.capture()
                    road = preview_road(before, early, edges=edges)
                    fresh = None
                    if road:
                        self.wait(.09)
                        fresh = preview_road(before, self.desktop.capture(), edges=edges)
                    if edges:
                        self.note(f"Lane preview | {len(road[2]) if road else 0} cells | repeat {len(fresh[2]) if fresh else 0}")
                        self.desktop.aim(site)
                        self.desktop.nudge()
                    if road and fresh and len(fresh[2] & road[2]) >= .8 * max(len(fresh[2]), len(road[2])):
                        if self.approach_lane(fresh):
                            self.preview_base = None
                            return "remapped"
                        if verify_lane:
                            self.sites, self.hills, lane, size = fresh
                            self.coverage = LaneCoverage(lane, size, set(self.sites + self.hills))
                            self.lane_overlay = (lane, size)
                            self.path_info["source"] = "Placement preview road"
                            self.note("Road verified in two placement previews. Ranking lane edges")
                            candidates = set(self.sites + self.hills) - self.rejected[slot]
                            site = self.next_site(slot, excluded) or site
                            continue
                    if edges:
                        self.wait(.085)
                        early = self.desktop.capture()
                hill = self.visual_mode and self.units[slot].terrain == "hill"
                if self.visual_mode and attempt == 0 and (hill or (
                        not self.platforms.get(slot) and self.units[slot].terrain != "ground")):
                    pads = highlighted_sites(before, early)
                    if hill:
                        self.wait(.10)
                        fresh = highlighted_sites(before, self.desktop.capture())
                        if not pads and fresh:
                            pads = fresh
                            self.wait(.09)
                            fresh = highlighted_sites(before, self.desktop.capture())
                        pads = [p for p in fresh if any(distance(p,q) <= 16 for q in pads)]
                    if self.level == "Heaven's Stadium Climb":
                        pads = [p for p in pads if 175 <= p[0]*800 <= 580 and 145 <= p[1]*600 <= 435]
                    self.platforms[slot] = pads
                    if hill:
                        candidates = set(pads) - self.used - self.rejected[slot]
                        site = self.next_site(slot, excluded)
                        if site is None:
                            self.unverified[slot].clear()
                            self.note(f"Slot {slot} | no clear green hill. Withholding placement")
                            return None
                        self.note(f"Slot {slot} | targeting green hill at {round(site[0]*800)}, {round(site[1]*600)}")
                        continue
                    if pads:
                        self.hills.extend(p for p in pads if p not in self.hills)
                        if self.coverage:
                            self.coverage.extend(pads)
                        candidates.update(pads)
                        self.note(f"Slot {slot} | probing {len(pads)} highlighted sites")
                        alternate = self.next_site(slot, excluded)
                        if alternate and alternate != site:
                            site = alternate
                            continue
                farm = slot in currency_slots(self.units)
                if (attempt == 0 and self.visual_mode and not hill and not self.units[slot].support
                        and isinstance(early, Image.Image)
                        and (farm or (self.placement_stalls[slot] >= 4
                                      and self.level != "Heaven's Stadium Climb"))):
                    from aa_cli.vision.preview import neighboring_sites
                    neighbors = neighboring_sites(before, early, self.manager.towers, slot,
                                                  excluded | self.rejected[slot] | self.crowded_sites, site)
                    if neighbors:
                        if self.coverage and not farm:
                            neighbors = self.coverage.near_lane(neighbors)
                        candidates.update(neighbors)
                        candidates.difference_update(self.used)
                        if neighbors[0] != site:
                            site = neighbors[0]
                            continue
                if self.placed[slot] > placed:
                    # Use the newly verified neighbor before choosing this site.
                    candidates.difference_update(self.used)
                    alternate = self.next_site(slot, excluded)
                    if alternate and alternate != site:
                        site = alternate
                        continue
                red = blocked_sites(before, early, candidates)
                self.wait(0.055)
                if (self.visual_mode and attempt < 4 and site not in red and pink_range(early, site)
                        and pink_range(self.desktop.capture(), site)):
                    alternative = alternative_site(excluded | {site})
                    if alternative is not None:
                        excluded.add(site)
                        self.red_skips[slot] += 1
                        site = alternative
                        continue
                if site in red:
                    red &= blocked_sites(before, self.desktop.capture(), candidates)
                    if site in red:
                        alternative = alternative_site(excluded | red)
                        if alternative is not None and attempt < 4:
                            self.red_skips[slot] += len(red - excluded)
                            excluded.update(red)
                            site = alternative
                            continue

                selected = self.observe()
                self.cards(selected)
                if selected.feedback:
                    self.refusal(slot, site, selected.feedback)
                    return None
                if selected.panel:
                    return None
                preview = self.frame
                red = blocked_sites(before, preview, candidates)
                if site in red:
                    # Late red, or no clear candidate. Let a short effect
                    # pass, and prioritize any delayed cap or terrain message.
                    self.wait(0.085)
                    confirmed = self.observe()
                    self.cards(confirmed)
                    if confirmed.feedback:
                        self.refusal(slot, site, confirmed.feedback)
                        return None
                    if confirmed.panel:
                        return None
                    selected = confirmed
                    preview = self.frame
                    red &= blocked_sites(before, preview, candidates)
                    if site in red:
                        self.red_skips[slot] += len(red - excluded)
                        excluded.update(red)
                        site = alternative_site(excluded)
                        if site is None:
                            break
                        continue

                if not selected.placement_hint and not preview_changed(before, preview, site):
                    if self.visual_mode and cursor_controls(preview, self.reader, slot, site):
                        return site, selected
                    self.wait(0.14)
                    late = self.observe()
                    self.cards(late)
                    if late.feedback:
                        self.refusal(slot, site, late.feedback)
                        return None
                    if not late.panel and (
                        late.placement_hint or preview_changed(before, self.frame, site)
                    ):
                        if not blocked_sites(before, self.frame, [site]):
                            return site, late
                    if not self.visual_mode:
                        raise ValueError("No placement preview at the intended spot.")
                    feedback = self.detail_feedback()
                    if feedback:
                        self.refusal(slot, site, feedback)
                    else:
                        self.defer_site(slot, site)
                        self.note(f"Slot {slot} | waiting for a placement preview")
                    return None
                return site, selected
            if not self.visual_mode:
                raise ValueError(f"Slot {slot} has no clear preview after red highlights.")
            self.note(f"Slot {slot} | looking for a clear site")
            self.defer_site(slot, site)
            return None
        except BallotInterrupted:
            raise
        except HudPending:
            self.defer_site(slot, site)
            raise
        finally:
            self.preview_base = None

    def defer_site(self, slot, site):
        if site is None:
            return
        recent = self.unverified[slot]
        if site not in recent:
            recent.append(site)
        # place() starts a fresh pass when every candidate is exhausted.
        # Forgetting the sixth miss created loops inside crowded clusters.

    def verify_or_record(self, slot, site, panel=False):
        if self.visual_mode:
            # Re-selecting the card gives an independent counter reading.
            # This applies to economy units and supports as well as damage.
            if panel:
                self.close_panel()
            self.defer_site(slot, site)
            return
        self.record_tower(slot, site)

    def record_tower(self, slot, site, *, proof=None):
        if self.recording is not None:
            self.recording.remember(f"slot-{slot}-placed-{min(6, self.placed[slot]+1)}",
                                    proof if proof is not None else self.frame, point=site,
                                    counter=self.card_counts.get(slot))
        self.pending_attempt = None
        self.unresolved_click = None
        self.used.add(site)
        if (
            self.visual_mode
            and self.coverage is None
            and self.path_info.get("source") == "Placement previews near player"
        ):
            # A sparse fallback grid can run out of neighbors quickly.
            # Extend only this grid. Mapped playfields use ranked lane edges.
            for angle in range(0, 360, 45):
                x = 800 * site[0] + 38 * cos(radians(angle))
                y = 600 * site[1] + 38 * sin(radians(angle))
                point = (x / 800, y / 600)
                if (
                    165 < x < 635
                    and 153 < y < 425
                    and all(dist((x, y), (a * 800, b * 600)) > 18 for a, b in self.sites)
                ):
                    self.sites.append(point)
                    self.hills.append(point)
        self.mark_setup("First placement")
        if self.coverage and not self.units.get(slot, Unit()).support:
            self.coverage.confirm(site)
        self.placed[slot] += 1
        self.placement_stalls[slot] = 0
        self.slot_retry_at.pop(slot,None)
        self.manager.towers.append(Tower(slot, site))
        self.note(f"Slot {slot} | confirmed tower position {site}")
        if self.rotation_slot(slot):
            if self.placed[slot] == 1:
                # Seed nearby terrain probes even on sparse lane maps.
                for radius in (32, 54, 78, 102):
                    for angle in range(0, 360, 30):
                        x = site[0]*800 + radius*cos(radians(angle))
                        y = site[1]*600 + radius*sin(radians(angle))
                        p = (x/800, y/600)
                        if (165 < x < 635 and 153 < y < 425
                                and all(distance(p, q) > 14 for q in self.sites)):
                            self.sites.append(p)
            if self.placed[slot] == 4:
                self.commander_targets.add(slot)
            if not self.placements_only:
                self.manager.schedule.register(self.manager.towers, self.units)
        self.note(f"Slot {slot} | {self.placed[slot]} placements seen")

    def reconcile_click(self, slot, count, *, proof=None):
        """Only a single intervening world click can own a counter increase."""
        outstanding = self.unresolved_click
        if count is None:
            return
        self.unresolved_click = None
        self.card_counts[slot] = count
        if not outstanding or outstanding[0] != slot:
            return
        _, point, old = outstanding
        if count == old and point in self.unverified[slot]:
            self.crowded_sites.add(point)
            if self.placement_stalls[slot]>=3:
                self.note(f"Slot {slot} | no counter change at {round(point[0]*800)}, {round(point[1]*600)} | {count[0]}/{count[1]}")
        if old and count == (old[0] + 1, old[1]) and point not in self.used:
            self.note(f"Slot {slot} | verified previous click from {count[0]}/{count[1]}")
            self.record_tower(slot, point, proof=proof)

    def confirm_attempt(self, slot, card, site, before, selected):
        """Use a visible response. An unanswered click never proves a cap."""
        self.wait(0.14)
        # Some terrain errors and placement-limit messages disappear on Q.
        # Read the response while the card is still selected, then cancel an
        # outstanding preview before looking for a lasting new object.
        self.preview_base = before
        try:
            response = self.observe()
            self.cards(response)
            if self.recording is not None:
                self.recording.remember(f"slot-{slot}-response", self.frame, point=site)
        except HudPending:
            self.desktop.deselect()
            self.defer_site(slot, site)
            raise
        finally:
            self.preview_base = None
        self.desktop.deselect()
        if response.feedback:
            self.refusal(slot, site, response.feedback)
            self.wait(0.18)
            return

        if (self.level == "Dungeon" and self.visual_mode and self.click_count
                and self.unresolved_click and not response.panel and not response.placement_hint
                and response.cash is None):
            # The next selection must reconcile this press before another click.
            self.defer_site(slot, site)
            return
        previous = None
        for attempt in range(3):
            if self.visual_mode or attempt:
                self.wait(0.105)
                after = self.observe()
                self.cards(after)
            else:
                after = response
            if after.feedback:
                self.refusal(slot, site, after.feedback)
                self.wait(0.18)
                return
            receipt = (
                selected.cash is not None
                and after.cash is not None
                and card.cost is not None
                and selected.cash - after.cash == card.cost
            )
            if (
                receipt
                or (after.panel and not selected.panel and not self.visual_mode)
                or (
                    self.visual_mode
                    and previous is not None
                    and not after.panel
                    and not after.placement_hint
                    and persistent_unit(before, previous, self.frame, site)
                )
            ):
                self.verify_or_record(slot, site, after.panel)
                return
            if self.visual_mode and after.panel:
                self.close_panel()
                if slot in self.capped:
                    return
                self.defer_site(slot, site)
                self.note(f"Slot {slot} | panel opened without a placement receipt")
                return
            if self.visual_mode and self.click_count:
                # The next counter is more informative than additional full
                # frame OCR on a busy field. Keep the same slot active.
                self.defer_site(slot, site)
                return
            previous = self.frame
        if not self.visual_mode:
            raise ValueError("Placement outcome unclear. No additional world clicks sent.")
        feedback = self.detail_feedback()
        if feedback:
            self.refusal(slot, site, feedback)
        else:
            self.defer_site(slot, site)
            self.note(f"Slot {slot} | no clear response. Trying another site")
        self.wait(0.22)

    def jump_due(self, obs):
        if (self.mode != "repeat" or self.next_repeat_jump is None
                or self.clock() < self.next_repeat_jump or obs.panel
                or obs.placement_hint or obs.feedback or self.pending_attempt
                or self.unresolved_click or self.manager.schedule.upcoming(self, 3)):
            return False
        self.desktop.jump()
        self.next_repeat_jump = self.clock() + 600
        self.note("Repeat idle prevention - waiting for landing")
        self.wait(1.5)
        return True

    def place(self, *, rounds=180):
        idle = 0
        for _ in range(rounds):
            if self.placement_pass_done():
                return f"Finished placement search | confirmed {sum(self.placed.values())} placements"
            obs = self.observe()
            cards = sorted(self.cards(obs), key=lambda pair: pair[0])
            if self.visual_mode and not self.placed and pair(self.frame):
                self.wait(0.15)
                continue
            remaining = self.remaining_slots()
            if not remaining:
                if not self.placement_retries:
                    break
                # No confirmed towers yet, or a placements-only session.
                # Continue observing votes and results between retries.
                slot = min(self.placement_retries, key=self.placement_retries.get)
                if self.clock() < self.placement_retries[slot]:
                    self.wait(.4)
                    continue
                self.reopen_slot(slot)
                continue
            slot = remaining[0]
            card = dict(cards)[slot]
            if self.visual_mode and not self.attempts[slot] and not obs.panel and not obs.placement_hint:
                self.refresh_priority_unit(slot, self.frame)
            if obs.panel:
                # An upgrade UI opened by the game may cover the next site.
                self.close_panel()
                continue
            if not obs.placement_hint and self.manager.schedule.service(self):
                continue
            # A crowded placement can occupy the mouse for over four seconds.
            # Leave the panel closed until service is due, and keep reading votes.
            if (self.visual_mode and not obs.placement_hint and not self.unresolved_click
                    and self.manager.schedule.upcoming(self, 5.0)):
                self.wait(.15)
                continue
            if (self.hordes and not self.hordes_checked and self.manager.towers
                    and self.level == "Heaven's Stadium Climb"
                    and not obs.placement_hint and not self.unresolved_click):
                from aa_cli.modes.stadium import enable_hordes
                self.hordes_checked = True
                enable_hordes(self)
                continue
            if self.jump_due(obs):
                continue
            # The legacy numeric reader can provide an explicit price and
            # balance. The visual controller never waits for either value.
            if (
                not self.visual_mode
                and card.cost is not None
                and obs.cash is not None
                and obs.cash < card.cost
            ):
                idle += 1
                if idle >= 10:
                    return f"Still waiting for slot {slot} income"
                self.wait(0.3)
                continue
            idle = 0
            if self.visual_mode and self.clock() < self.funds_until:
                # Let a previous low-balance toast clear before a new press.
                self.wait(0.2)
                continue
            if self.visual_mode and self.funds_watch:
                watched, until, crop = self.funds_watch
                if (slot == watched and self.clock()<until and not obs.feedback and
                        not self.pending_attempt):
                    # Compare only the gold digit mask. Animated scenery is irrelevant.
                    if not balance_changed(crop,self.frame.crop((365,489,436,508))):
                        self.wait(.35)
                        continue
                self.funds_watch = None
            if obs.feedback and obs.feedback != "funds":
                # A server response can arrive after the final receipt scan.
                # Only the most recently attempted card can own that message.
                last = self.pending_attempt
                if (
                    self.visual_mode
                    and obs.feedback == "cap"
                    and last
                    and last[0] == slot
                    and self.clock() - last[2] <= 5
                ):
                    self.refusal(slot, last[1], "cap")
                    continue
                # Don't attribute an old cap banner to a new card.
                self.note(f"Slot {slot} | waiting for the previous message to clear")
                self.wait(0.19)
                continue
            if slot in self.deferred and not self.visual_mode:
                self.inspect_card(slot, card)
                continue
            if slot in self.deferred and self.attempts[slot] and self.rejected[slot]:
                self.inspect_card(slot, card)
                continue
            if self.visual_mode and self.placement_stalls[slot] >= (8 if slot in currency_slots(self.units) else 12):
                self.postpone_placement(slot)
                continue
            if (self.visual_mode and slot not in self.extra_sites
                    and self.units[slot].terrain != "hill"
                    and (len(self.unverified[slot]) >= 4 or self.placement_stalls[slot] >= 5)):
                extra = open_ground(self.frame, self.sites, self.used)
                self.extra_sites[slot] = extra
                self.sites.extend(extra)
                if self.coverage:
                    self.coverage.extend(extra)
                self.note(f"Slot {slot} | checking {len(extra)} more open ground sites")
            try:
                site = self.next_site(slot, set(self.unverified[slot]))
                if self.visual_mode and self.units[slot].terrain == "hill":
                    # Hover away until this selection reveals the platforms.
                    site = (.50,.74)
                if site is None:
                    self.unverified[slot].clear()
                    site = self.next_site(slot)
            except NoPlacementSite:
                if not self.visual_mode:
                    raise
                extra = open_ground(self.frame, self.sites, self.used)
                self.sites.extend(extra)
                if self.coverage:
                    self.coverage.extend(extra)
                self.postpone_placement(slot)
                continue
            self.attempts[slot] += 1
            self.placement_stalls[slot] += 1
            if self.placement_stalls[slot] == 5 and slot in self.deferred:
                self.note(f"Slot {slot}: repeated preview failures. Inspecting the unit tooltip.")
                self.inspect_card(slot, card)
            if not self.visual_mode and self.placement_stalls[slot] == 20:
                self.note(f"Slot {slot}: refreshing terrain after 20 attempts")
                self.unverified[slot].clear()
                self.rejected[slot].clear()
                self.desktop.deselect()
                self.wait(.5)
                continue
            if not self.visual_mode and self.placement_stalls[slot] >= 40:
                raise ValueError(f"Slot {slot}: placement stalled after refreshing candidates. "
                                 "Stopping without sending further world clicks.")
            self.note(f"Trying slot {slot} | attempt {self.attempts[slot]} | placed {self.placed[slot]}")
            self.preview_count = None
            before_select = self.frame
            if self.visual_mode and hasattr(type(self.desktop), "confirmed_click"):
                def can_select(fresh):
                    self.check_match_end(fresh)
                    if self.level == "Summer Hunt":
                        from aa_cli.modes.summer import prompt
                        if prompt(fresh, self.reader):
                            return False
                    return not blackout(fresh) and not panel_visible(fresh)
                if not self.desktop.confirmed_click((card.x, card.y), can_select, settle=.018):
                    self.placement_stalls[slot] -= 1
                    continue
            else:
                self.desktop.click((card.x, card.y))
            prior_attempt = self.pending_attempt
            if self.visual_mode:
                self.pending_attempt = (slot, site, self.clock())
            self.mark_setup("First card")
            self.wait(0.08)
            try:
                choice = self.aim_preview(slot, card, site)
            except NoPlacementSite:
                self.desktop.deselect()
                if not self.visual_mode:
                    raise
                self.postpone_placement(slot)
                continue
            except BallotInterrupted:
                self.pending_attempt = prior_attempt
                self.placement_stalls[slot] -= 1
                raise
            except WindowChanged:
                raise
            except ValueError:
                self.desktop.deselect()
                raise
            if choice == "remapped":
                return
            if not choice:
                if (self.visual_mode and slot not in self.capped and not self.rotation_slot(slot)
                        and self.clock() >= self.funds_until):
                    self.crowded_sites.add(site)
                self.desktop.deselect()
                self.wait(0.32 if slot not in self.capped else 0.12)
                continue
            site, selected = choice
            if self.manager.schedule.upcoming(self):
                self.desktop.deselect()
                continue
            if self.check_counter(slot, site, before_select, self.frame):
                self.desktop.deselect()
                continue
            if site in self.used:
                self.desktop.deselect()
                continue
            count = selection_count(self.frame, self.reader, slot) if self.visual_mode else None
            # A Stadium horde arrow can cover the fraction during the final
            # hover. Retain only this same selection's earlier visible count.
            if not count and self.preview_count and self.preview_count[0] == slot:
                count = self.preview_count[1]
            if hasattr(type(self.desktop), "confirmed_click"):

                ballot_open = False
                def still_clear(f, before_select=before_select, site=site, selected=selected):
                    nonlocal count, ballot_open
                    self.check_match_end(f)
                    if self.level=="Summer Hunt":
                        from aa_cli.modes.summer import prompt
                        if prompt(f,self.reader):
                            ballot_open = True
                            return False
                    if (self.visual_mode and self.units[slot].terrain == "hill"
                            and site not in self.platforms.get(slot, ())):
                        return False
                    if (
                        blackout(f)
                        or invitation(f)
                        or panel_visible(f)
                        or tower_close_visible(f)
                        or (self.visual_mode and not self.placed and pair(f))
                        or blocked_sites(before_select, f, [site])
                    ):
                        return False
                    if self.visual_mode and not landmarks_match(before_select, f, require_tint=False):
                        pose = terrain_pose(before_select, f)
                        if pose is not None and not close_view(before_select,f,pose):
                            return False
                    if moved(self.reference, f) and not self.preview_stable(before_select, f):
                        return False
                    if self.visual_mode:
                        # Unreadable red ink withholds a world click. Only
                        # two readable fractions can actually advance a slot.
                        if red_counter(f, slot) and not red_counter(before_select, slot):
                            return False
                        reading = selection_count(f, self.reader, slot)
                        limit = dict(self.plan.placement).get(slot)
                        if limit and (not (reading or count) or (reading or count)[0] >= limit):
                            return False
                        if self.rotation_slot(slot) and (not reading or reading[0] >= 4):
                            return False
                        if any(v and v[0] == v[1] for v in (reading, count)):
                            return False
                        if count and reading and reading != count:
                            return False
                        count = reading or count
                        if count:
                            self.counter_misses[slot] = 0
                        elif slot in self.card_counts and self.counter_misses[slot] < 2:
                            self.counter_misses[slot] += 1
                            return False
                        last = self.unresolved_click
                        if last and not count and (last[2][1] == 1 or self.level == "Heaven's Stadium Climb"):
                            return False
                        if last and last[:2] == (slot, site) and count and count != last[2]:
                            # A receipt arrived during the final hover. Don't
                            # press a site that just became occupied.
                            self.reconcile_click(slot, count, proof=f)
                            return False
                        if self.recording is not None:
                            self.recording.remember(f"slot-{slot}-preview", f, point=site, counter=count)
                    if preview_changed(before_select, self.frame, site):
                        return preview_changed(before_select, f, site)
                    if self.visual_mode and not selected.placement_hint:
                        return cursor_controls(f, self.reader, slot, site)
                    return selected.placement_hint and not moved(scene(self.frame), f)

                if not self.desktop.confirmed_click(site, still_clear):
                    self.desktop.deselect()
                    if ballot_open:
                        self.pending_attempt = prior_attempt
                        self.placement_stalls[slot] -= 1
                        # Let the next field read service the vote on a clean image.
                        raise BallotInterrupted("Summer vote appeared before the placement click")
                    self.defer_site(slot, site)
                    self.note(f"Slot {slot} preview changed before the click. Rechecking")
                    continue
            else:
                self.desktop.click(site)
            if self.visual_mode:
                # A horde marker may hide the fraction for the whole preview.
                # Carry a confirmed baseline across exactly one world press.
                # A second blind press would make the location ambiguous.
                if not count and not self.unresolved_click and (
                    self.level == "Heaven's Stadium Climb" or self.card_counts.get(slot, (0, 0))[1] == 1
                ):
                    known = self.card_counts.get(slot)
                    if known and self.placed[slot] == known[0] < known[1]:
                        count = known
                self.reconcile_click(slot, count)
                # Only a delivered world press can own a future increase.
                # An old funds toast or interrupted receipt scan must not
                # erase the baseline before the next selection is readable.
                self.unresolved_click = (slot, site, count) if count else None
                self.click_count = count
                # Red reranking can change the target after card selection.
                self.pending_attempt = (slot, site, self.clock())
            self.confirm_attempt(slot, card, site, before_select, selected)
        return "Placement observation budget reached"

    def worker(self):
        self.track_history = self.mode in ("play", "repeat")
        try:
            result = self.run()
        except (InterruptedError, MatchOver) as exc:
            result = str(exc)
        except Exception as exc:
            logger.exception("Live session halted")
            result = f"Blocked | {exc}"
            if self.frame is not None:
                try:
                    if isinstance(exc, WalkBlocked):
                        result = self.walk_monitor.report(self, result)
                    else:
                        result = self.click_report(result)
                except OSError:
                    logger.exception("Could not save diagnostic")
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


class Live:
    def __init__(self, settings):
        self.plan = Plan()
        self.dock_link = None
        self.settings = settings
        self.thread = self.session = None

    @property
    def active(self):
        return self.thread is not None and self.thread.is_alive()

    def start(self, level, mode, *, record_folder=None, placements_only=False, positions_from=None, wave_goal=None, solo=False, multiplayer=False, hordes=False, key_limit=1):
        if self.active:
            raise ValueError("A live session is already running.")
        self.session = Run(self.settings, level, threading.Event(), mode)
        self.session.dock_link = self.dock_link
        self.session.plan = self.plan
        self.session.hordes = hordes
        if multiplayer:
            if (solo or wave_goal is not None or mode not in ("play", "repeat")
                    or level.startswith("Dungeon")):
                raise ValueError("--multiplayer works with match modes, without --solo, --wave or Dungeon.")
            self.session.multiplayer = True
        if wave_goal is not None and (not level.endswith(" Infinite") or not 1 <= wave_goal <= 9998):
            raise ValueError("Use a wave from 1 to 9998 on an Infinite stage.")
        self.session.key_limit = key_limit
        self.session.wave_goal = wave_goal
        if solo:
            from aa_cli.navigation.journey import Target, MAP_ROWS
            target = Target.parse(level)
            if level != "Heaven's Stadium Climb" and target.name not in MAP_ROWS.get(target.mode, {}):
                raise ValueError("Solo verification is available on Story, Infinite and Legend stages.")
            self.session.solo = True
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
        return f"{mode.capitalize()} {level} started. Keep Roblox in front. F8 stops. Type status after the run."

    def stop(self):
        if self.session:
            self.session.cancel.set()

    def close(self):
        self.stop()
        if self.thread:
            self.thread.join()

    def status(self):
        session = self.session
        units = " | ".join(
            f"Card {s}: {u.name or 'unreadable'}, {u.terrain}, placed {session.placed[s]}"
            for s, u in list(session.units.items())
        )
        peak = " | ".join(
            f"{family} {value}%" for family, value in list(session.manager.observed_peak.items())
        )
        return "\n".join(
            line
            for line in (
                f"{session.level} | {session.message}",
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
                if session.manager.towers else "",
                "Upgrade clicks | "
                + " | ".join(f"slot {s} {n}" for s, n in list((session.overview.farm_upgrades + session.overview.team_upgrades).items()))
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
