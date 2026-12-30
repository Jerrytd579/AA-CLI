"""Establish the view and locate the enemy lane before placing towers.

prepare_view() handles the initial view. board() samples the world after
movement settles. It saves candidate sites and a reference picture on
the Run. A site describes a possible click, never a confirmed placement.
Movement invalidates the old view, so later observations must check it.
"""

import logging
import re
import time
from math import dist
from statistics import median

from PIL import ImageStat

from aa_cli.config.fixed import normalized
from aa_cli.desktop.control import active_time
from aa_cli.desktop.driver import WindowChanged
from aa_cli.gameplay.errors import PlacementBlocked
from aa_cli.navigation.movement import checked_movement, checked_walk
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
from aa_cli.storage.diagnostics import missed_walk
from aa_cli.storage.route_memory import RouteMemory
from aa_cli.vision.ballot import ballot, pair
from aa_cli.vision.board import LaneCoverage, detect_board, open_ground
from aa_cli.vision.field import HudPending, blackout, loading_text
from aa_cli.vision.minimap import approach as map_approach
from aa_cli.vision.minimap import green_route
from aa_cli.vision.pose import aligned, close_view, terrain_pose
from aa_cli.vision.reading import Word, is_reference_frame, supports_lines
from aa_cli.vision.ryn import locate
from aa_cli.vision.scene import moved, scene
from aa_cli.vision.signals import FIELD, field_visible, invitation, lobby_surface, visible_cards

from .overview import overview_visible

logger = logging.getLogger(__name__)


def _walk_command(step, speed):
    """Convert a waypoint into movement keys and a hold time for this map.

    A diagonal moves on both axes at once. Walk the longer axis alone for
    the excess distance, then add the other key. This also handles headings
    between the eight compass directions without turning the camera.
    """
    x, y = step.target
    dx, dy = (x - 0.5) * 800, (y - 0.5) * 600
    axes = sorted(((abs(dx), "D" if dx > 0 else "A"), (abs(dy), "S" if dy > 0 else "W")))
    (minor, second), (major, first) = axes
    diagonal = minor * 2**0.5
    lead = (major - minor) / (major - minor + diagonal)
    seconds = round(max(0.16, min(1.35, step.stride / speed)), 2)
    if seconds * (1 - lead) < 0.10:
        return first, seconds, 0.0
    if seconds * lead < 0.10:
        return first + second, seconds, 0.0
    return first + second, seconds, round(seconds * lead, 2)


def _walk_summary(step):
    """Show measured progress even if the walk ended short of the goal."""
    if step is None:
        return "Minimap | marker lost. Rescanning terrain"
    status = "reached" if step.centered else "not reached"
    return (
        f"Minimap | {step.progress:.1%} from heart | {step.distance:.1f} map px from lane"
        f" | target {step.goal:.0%} {status}"
    )


def _walk_open(frame):
    """Movement is only safe while the opening prompt and playfield are visible."""
    return bool(pair(frame)) and not panel_visible(frame) and not blackout(frame)


def _read_marker(run, frame, reference, *, deadline=None):
    """Recheck a missing arrow with the movement keys up and the vote still open.

    A road can be reused across frames, but the little arrow that points
    in the camera direction can change even when the avatar stands still.
    Give a passing effect three more frames. A tree covering the center
    needs a different response, so hand it back to the walk after one retry.
    """
    for attempt in range(4):
        step = map_approach(frame, reference=reference)
        covered = run.covered_view(frame)
        if (step and not covered) or (covered and attempt) or attempt == 3:
            break
        if not _walk_open(frame) or (deadline is not None and run.clock() + 0.16 >= deadline):
            break
        run.wait(0.16)
        frame = run.desktop.capture()
    return frame, step


def _measured_speed(previous, current, seconds, speed):
    """Estimate map pixels per second, or return None for a stalled arrow.

    A correction close to the goal can be shorter than two pixels. Count
    it as progress, but only change speed on a large enough measurement.
    """
    travel = dist(previous.marker, current.marker)
    if travel < min(2.0, previous.stride * 0.35):
        return None
    if travel >= 3 and seconds > 0:
        return min(35.0, max(4.0, travel / seconds))
    return speed


def _initial_speed(memory, step):
    """Seed only the first stride from a previous successful walk on this route."""
    if isinstance(memory, RouteMemory) and memory.enabled and memory.last_lane is not None:
        prior, speed = memory.last_lane
        if step.trace is not None and prior.agrees(step.trace.pixels):
            return speed
    return 12.0


class _LaneHold:
    """Steer one uninterrupted walk using the icon on the bottom-right minimap.

    The desktop calls check during a stride and turn at its end. These
    methods only inspect the current frame. Release the keys before
    waiting for another image, reading text or trying a detour.
    """

    def __init__(self, run, step, command, speed, deadline, remaining):
        self.run = run
        self.step = step
        self.command = command
        self.speed = speed
        self.deadline = deadline
        self.remaining = remaining
        self.misses = 0
        self.early = None
        self.speeds = []

    def check(self, frame):
        """Finish early at the waypoint, after two hidden arrows or when the vote closes."""
        if not _walk_open(frame) or self.run.clock() >= self.deadline:
            return True
        live = map_approach(frame, reference=self.step)
        if live is None:
            # One passing effect should not interrupt a long stride.
            self.misses += 1
            return self.misses >= 2
        self.misses = 0
        if not live.target or dist(self.step.marker, live.marker) >= self.step.stride:
            self.early = live
            return True
        return False

    def turn(self, frame, elapsed):
        """Change direction without lifting shared keys on a clear, moving route."""
        if (
            not self.remaining
            or self.misses >= 2
            or self.run.clock() >= self.deadline
            or not _walk_open(frame)
            or self.run.covered_view(frame)
        ):
            return None
        # The early-turn signal and this callback receive the same image.
        # A time-based turn instead needs a fresh marker reading here.
        live = self.early or map_approach(frame, reference=self.step)
        if not live or not live.target:
            return None
        speed = _measured_speed(self.step, live, elapsed, self.speed)
        if speed is None:
            return None
        if elapsed >= 0.20 and dist(self.step.marker, live.marker) >= 3:
            self.speeds.append(speed)
        command = _walk_command(live, speed)
        if self.run.clock() + command[1] > self.deadline:
            return None
        self.step = self.run.lane_reading = live
        self.speed, self.command = speed, command
        self.remaining -= 1
        self.early, self.misses = None, 0
        self.run.lane_summary = f"Minimap | {live.progress:.1%} from heart → {live.goal:.0%}"
        return command


class PositioningMixin:
    """Methods of Run that establish and verify the field coordinate system."""

    def prepare_view(self):
        """Try the Spawn action and wait for the settings panel to clear before tilting."""
        if not self.plan.teleport_spawn or lobby_surface(self.frame, self.words):
            return
        try:
            self.note(
                f"Spawn check | gear {gear_visible(self.frame)} | vote {self.prestart} | wave {wave_number(self.words)}"
            )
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

    def board_scan(self, frame):
        """Use match landmarks during play and detailed price readings in preview mode."""
        # Live placement uses visual match markers and occupied slots.
        # The read-only preview retains its detailed monetary diagnostics.
        if self.mode == "preview" or not supports_lines(self.reader):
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
            or not is_reference_frame(frame)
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
        """Tilt and zoom once the client is confirmed to be showing a field."""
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
        if self.visual_mode and is_reference_frame(self.frame):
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
        """Summarize how the current lane and placement sites were obtained."""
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
        """Gather stable views, map the enemy route and return the first usable HUD."""
        recovered_menu = False

        def covered(frame, words):
            """Handle a late settings dialog once, invalidating earlier terrain samples."""
            nonlocal recovered_menu
            if not (has_settings(words) or panel_visible(frame)):
                return False
            self.frame = frame
            if (
                recovered_menu
                or self.mode not in ("play", "repeat")
                or not (self.settings_requested or has_settings(words))
            ):
                raise PlacementBlocked("A menu is covering the playfield. Stopped before mapping.")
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
                if (
                    self.multiplayer
                    and self.phase == "opening"
                    and self.prestart
                    and not self.saw_start
                    and not pair(self.frame)
                ):
                    # A manual vote can remove the buttons before our first scan.
                    self.ready_since = active_time(self)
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
                    if self.level == "Summer Hunt":
                        from aa_cli.modes.summer import vote

                        if vote(self, frame):
                            break
                    frames.append(frame)
                if len(frames) == count:
                    if self.visual_mode and [c.slot for c in observed.cards] != [
                        c.slot for c in visible_cards(frames[-1])
                    ]:
                        self.note("Waiting for a stable hotbar")
                        continue
                    if moved(scene(frames[0]), frames[-1]):
                        if self.visual_mode and close_view(
                            frames[0], frames[-1], terrain_pose(frames[0], frames[-1])
                        ):
                            self.note("Map edges stable despite animation")
                            break
                        unstable += 1
                        if unstable >= 6:
                            raise PlacementBlocked(
                                "The camera is still moving. Could not confirm a stable lane."
                            )
                        self.note("Waiting for the camera to settle")
                        self.wait(0.06)
                        continue
                    break
            else:
                raise PlacementBlocked("The field kept changing while the map was being read.")
            report = {"views": view + 1, "source": "Unconfirmed"}
            try:
                if self.level == "Heaven's Stadium Climb":
                    from aa_cli.modes.stadium import base_sites

                    self.sites = base_sites()
                    self.hills = open_ground(frames[-1], self.sites, self.used) or self.sites.copy()
                    self.coverage = None
                    lane, (w, h) = set(), (104, 78)
                    report["source"] = "Stadium central base"
                    self.note("Stadium | covering the base from multiple sides")
                    break
                if self.opening_road and not moved(self.opening_road[2], frames[-1]):
                    (self.sites, self.hills, lane, (w, h)), report["source"], _ = self.opening_road
                    self.note("Using verified pre-vote lane")
                else:
                    self.sites, self.hills, lane, (w, h) = detect_board(
                        frames,
                        early_route=self.early_route,
                        report=report,
                        **({"arrows": self.route_samples} if self.route_samples else {}),
                    )
                self.opening_road = None
                self.coverage = LaneCoverage(lane, (w, h), set(self.sites + self.hills))
            except ValueError:
                if panel_body(frames[-1]) and (
                    panel_visible(frames[-1]) or not field_visible(frames[-1], gear_visible(frames[-1]))
                ):
                    raise
                if dungeon_retry and view + 1 < views:
                    self.note("Dungeon | waiting for lane evidence in the same view")
                    self.wait(0.45)
                    continue
                if view + 1 == views or not gear_visible(frames[-1]):
                    if not self.visual_mode or not all(field_visible(f, gear_visible(f)) for f in frames):
                        raise
                    # A verified field can still have an unreadable road.
                    # Probe near the player with the same red and preview
                    # checks. Never claim that a guessed site is a lane.
                    self.sites = [
                        normalized((x, y))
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
        self.terrain_pair = None
        self.field_backup = self.verified_field = None
        self.next_field_sample = 0
        self.lane_overlay = (lane, (w, h))
        self.neutral = (0.77, 0.28)
        if lane:
            neutral = min(lane, key=lambda p: dist((p[0] / w, p[1] / h), (0.62, 0.52)))
            self.neutral = ((neutral[0] + 0.5) / w, (neutral[1] + 0.5) / h)
        return observed

    @staticmethod
    def covered_view(frame):
        """Detect a roof or other obstruction that removed most detail around the avatar."""
        # A tree or roof between the camera and avatar wipes out central detail.
        area = frame.crop((345, 245, 455, 355)).convert("L")
        return ImageStat.Stat(area).stddev[0] < 4

    def follow_minimap(self, current, step):
        """Walk the opening lane using a fixed route and a fresh arrow at each turn."""
        start = current
        deadline = self.clock() + 20
        stalled = retried = clicked = sidestepped = False
        memory = getattr(self, "route_memory", None)
        speed = _initial_speed(memory, step)
        samples = []
        obscured_steps = []
        remaining = 18
        while remaining:
            if not step or not step.target or not _walk_open(current) or self.clock() >= deadline:
                break
            remaining -= 1
            previous = step
            self.lane_reading = step
            detour = stalled and retried and not self.plan.click_to_move
            if detour:
                if (
                    sidestepped
                    or not isinstance(memory, RouteMemory)
                    or not memory.enabled
                    or step.stride < 6
                    or self.clock() + 1 >= deadline
                ):
                    break
                sidestepped = True
            elif stalled and retried:
                if clicked:
                    break
                # Give Roblox one chance to find a way around a wall. Make
                # the next decision from the new marker, even after a detour.
                self.note("Minimap | marker stalled twice. Trying Click to Move")
                current = self.walk_to_road(current, step.target, None)
                clicked = True
                current, step = _read_marker(self, current, previous, deadline=deadline)
                if self.keyboard_pending or not step or dist(previous.marker, step.marker) < 2:
                    break
                stalled = retried = False
                continue
            if stalled and not detour:
                # A delayed minimap update can look like a wall. Retry the
                # observed direction once on the ground before a detour.
                retried = True
            keys, stride, lead = _walk_command(step, speed)
            if detour:
                # Try the minor axis of a diagonal, or one short perpendicular
                # step. The next movement must come from a newly read arrow.
                keys = keys[1:] or {"W": "D", "D": "S", "S": "A", "A": "W"}[keys]
                stride, lead = min(0.32, stride), 0.0
                self.note("Minimap | marker stalled twice. Trying one keyboard sidestep")
            self.lane_summary = f"Minimap | {step.progress:.1%} from heart → {step.goal:.0%}"
            self.note(f"{self.lane_summary} | {keys} for {stride:.2f}s")
            # A normal route can flow through many waypoints. Keep a retry,
            # sidestep or canopy crossing to one stride so a stationary
            # observation can confirm that the obstruction has cleared.
            hold = _LaneHold(self, step, (keys, stride, lead), speed, deadline, remaining)
            continuous = remaining and not (stalled or detour or obscured_steps)
            checked_walk(
                self,
                keys,
                stride,
                lead=lead,
                stop_when=hold.check,
                next_leg=hold.turn if continuous else None,
            )
            previous, speed, remaining = hold.step, hold.speed, hold.remaining
            samples.extend(hold.speeds)
            keys, stride, lead = hold.command
            self.wait(0.18)
            current, step = _read_marker(self, self.desktop.capture(), previous, deadline=deadline)
            if not _walk_open(current):
                break
            if self.covered_view(current):
                obscured_steps.append((keys, stride, lead))
                if (
                    len(obscured_steps) < 3
                    and step
                    and step.target
                    and abs(step.progress - step.goal) < abs(previous.progress - step.goal) - 0.02
                    and remaining
                    and self.clock() + 1.6 < deadline
                ):
                    self.note("Minimap | crossing obstruction toward clear ground")
                    continue
                self.note("Minimap | view obstructed. Backing out toward last clear view")
                for keys, stride, lead in reversed(obscured_steps):
                    reverse = keys.translate(str.maketrans("WASD", "SDWA"))
                    checked_walk(self, reverse, stride, lead=lead, stop_when=lambda f: not _walk_open(f))
                    self.wait(0.3)
                    current = self.desktop.capture()
                    if not self.covered_view(current) or not _walk_open(current):
                        break
                step = map_approach(current, reference=previous)
                break
            obscured_steps.clear()
            if not step or not step.target:
                break
            measured = _measured_speed(previous, step, stride, speed)
            stalled = measured is None
            if not stalled:
                retried = False
                speed = measured
        self.lane_reading = step
        self.lane_summary = _walk_summary(step)
        if isinstance(memory, RouteMemory) and memory.enabled:
            # Keep no marker or keyboard instructions. Two clear turns
            # and a verified arrival are needed to remember the map scale.
            memory.last_lane = None
            if (
                step
                and step.centered
                and step.trace is not None
                and len(samples) >= 2
                and not (clicked or sidestepped)
            ):
                memory.last_lane = step.trace, min(18.0, max(8.0, median(samples)))
        if not step or not step.centered:
            missed_walk(self.settings, start, current)
        self.note(self.lane_summary)
        return current

    def walk_to_road(self, start, point, distance):
        """Use the temporary movement setting, check scene changes and restore controls."""
        from aa_cli.navigation.roblox_mode import MovementUnavailable, movement_mode, restore_keyboard

        opening = bool(pair(start))

        def ready(frame):
            """Do not carry a pre-vote target through a vote, scene or menu change."""
            self.check_match_end(frame)
            return not (
                blackout(frame)
                or panel_visible(frame)
                or lobby_surface(frame)
                or (opening and not pair(frame))
            )

        try:
            movement_mode(self, True)
            self.wait(0.48)
            fresh = self.desktop.capture()
            if ready(fresh):
                self._click_road(start, point, distance, ready)
            else:
                self.note("Lane | field changed while switching controls. Skipping the walk")
        except MovementUnavailable as error:
            self.note(f"Lane | {error}. Skipping Click to Move")
            # A previous session can leave the client in Click to Move even
            # when we never saw a readable setting in this session.
            self.keyboard_pending = True
        finally:
            if self.keyboard_pending:
                restore_keyboard(self)
        self.wait(0.25)
        current = self.desktop.capture()
        if (
            distance is not None
            and not self.keyboard_pending
            and ready(current)
            and not moved(scene(start), current)
        ):
            x, y = point
            keys = (("D" if x > 0.5 else "A") if abs(x - 0.5) > 0.065 else "") + (
                ("S" if y > 0.5 else "W") if abs(y - 0.5) > 0.085 else ""
            )
            if keys:
                self.note(f"Lane | short keyboard approach {keys}")
                checked_walk(self, keys, 0.46, stop_when=lambda frame: opening and not pair(frame))
                self.wait(0.35)
                current = self.desktop.capture()
        return current

    def _click_road(self, start, point, distance, ready):
        """Walk to a verified field point and wait for the moving scenery to settle."""
        checked_movement(self, self.desktop.walk_to, point)
        self.wait(0.65)
        # Only a measured field edge justifies a longer second step.
        prior = self.desktop.capture()
        if not ready(prior):
            return
        if distance is not None and not moved(scene(start), prior):
            self.note("Lane | retrying on the road")
            x, y = point
            scale = 1.0 if distance <= 65 else min(1.24, distance / max(1, distance - 44))
            checked_movement(
                self,
                self.desktop.walk_to,
                (
                    max(0.19, min(0.79, 0.5 + (x - 0.5) * scale)),
                    max(0.2, min(0.74, 0.5 + (y - 0.5) * scale)),
                ),
            )
        stable = 0
        for i in range(24):
            self.wait(0.22)
            current = self.desktop.capture()
            changing = moved(scene(prior), current)
            # Animated summons and votes can keep a still map visually busy.
            if changing and i >= 6 and aligned(terrain_pose(prior, current)):
                changing = False
            stable = 0 if changing else stable + 1
            prior = current
            if i >= 5 and stable >= 3:
                return
        # The normal board scan requires several stable frames before
        # placement. Give it a fresh look after closing the settings menu.
        self.note("Lane | movement still unclear. Rechecking the field before placement")

    def approach_lane(self, road, *, before_vote=False, step=None):
        """Move toward a supported section of the road before any tower position is recorded."""
        from aa_cli.vision.board import lane_approach

        if not self.plan.walk_to_lane or self.level == "Heaven's Stadium Climb":
            self.walk_checked = True
            return False
        distance, point = lane_approach(road[2], road[3]) if road else (None, None)
        if step is None and distance is None:
            return False
        previous_distance = self.walk_distance
        if previous_distance is not None and distance is not None:
            measured = f"Lane distance | {previous_distance:.0f} → {distance:.0f} pixels"
            self.note(measured)
            if not self.lane_summary.startswith("Minimap"):
                self.lane_summary = measured
            self.walk_distance = None
        # Reaching the requested percentage and actually standing near
        # the lane are separate checks. If the first move came up short,
        # allow a single correction using fresh moving arrows or a road
        # seen in two placement previews. Never walk after a placement.
        follow = (
            self.walk_steps == 1
            # Screen distance to a weak field edge must not undo a verified
            # arrival on the minimap, especially on heavily zoomed maps.
            and not (self.lane_reading and self.lane_reading.centered)
            and distance is not None
            and distance > 115
            and (before_vote or previous_distance is not None)
        )
        if (
            (self.walk_checked and not follow)
            or self.keyboard_pending
            or self.used
            or any(self.placed.values())
            or self.manager.towers
        ):
            return False
        self.walk_checked = True
        if step is not None:
            self.lane_reading = step
            if step.centered:
                self.lane_summary = _walk_summary(step)
                self.note(self.lane_summary)
                return False
            point = step.target
        elif not self.plan.click_to_move:
            # Only the minimap gives us a heading for a keyboard walk.
            # A field point alone would require changing Roblox settings.
            self.note("Lane | no minimap walk available. Click to Move is off")
            return False
        if point is None:
            if distance is None:
                return False
            self.lane_summary = f"Lane | {distance:.0f}px to road. Track percentage unknown"
            self.note(self.lane_summary)
            return False
        if not before_vote:
            self.desktop.deselect()
            self.pending_attempt = None
            self.wait(0.22)
        start = self.desktop.capture()
        if panel_visible(start) or blackout(start) or (before_vote and not pair(start)):
            return False
        if step:
            # A manual camera turn or pause between scanning and walking
            # can change the direction of the very first key press.
            start, step = _read_marker(self, start, step)
            self.lane_reading = step
            if not step or not step.target or not _walk_open(start):
                self.lane_summary = _walk_summary(step)
                self.note(self.lane_summary)
                return False
        self.walk_steps += 1
        self.walk_distance = distance
        if step:
            current = self.follow_minimap(start, step)
        else:
            self.lane_reading = None
            destination = "track interior" if distance <= 65 else "nearest edge"
            self.note(f"Lane | walking toward {destination} {point}")
            current = self.walk_to_road(start, point, distance)
            # Only a field-only walk needs this coarse brightness check.
            # Two different stretches of a dark road can look alike even
            # after the live minimap has confirmed the entire walk.
            self.note(
                "Lane | "
                + ("view changed" if moved(scene(start), current) else "movement unconfirmed")
                + ". Rescanning"
            )
        self.route_samples = []
        self.early_route = None
        self.frame = current
        if before_vote:
            if pair(current):
                self.route_samples = [current]
                self.early_route = green_route(current)
                for _ in range(7):
                    self.wait(0.13)
                    fresh = self.desktop.capture()
                    if not pair(fresh):
                        break
                    self.route_samples.append(fresh)
                from aa_cli.vision.board import arrow_lane

                lane = arrow_lane(self.route_samples, self.route_samples[-1], (104, 78), (7, 8, 97, 62))
                if lane:
                    if self.approach_lane(([], [], lane, (104, 78)), before_vote=True):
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
