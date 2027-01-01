"""Turn a stream of frames into safe observations for Run.

Start at read(). It refreshes the screenshot, gives results and dialogs
priority, and only then lets a caller interpret the field. observe_field()
adds camera checks before stored positions can be trusted again. Every
method here runs on the same worker that requested the observation.
"""

import time
from collections import Counter
from math import dist

from PIL import Image

from aa_cli.config.fixed import SIZE, normalized
from aa_cli.desktop.control import active_time
from aa_cli.desktop.driver import WindowChanged
from aa_cli.gameplay.errors import BallotInterrupted, CameraMismatch, LobbyReturn, PlacementBlocked
from aa_cli.navigation.spawn import field_wave, gear_visible, panel_body, panel_visible, ready_view
from aa_cli.storage.diagnostics import missed_walk
from aa_cli.vision.ballot import ballot, pair, unchanged_ballot
from aa_cli.vision.board import LaneCoverage, detect_board
from aa_cli.vision.field import HudPending, MatchOver, blackout, hud, loading_text
from aa_cli.vision.minimap import green_route, opening_approach, route_issue
from aa_cli.vision.pose import TerrainPair, stable_offset
from aa_cli.vision.preview import landmarks_match
from aa_cli.vision.reading import Word, is_reference_frame, region_words, supports_lines
from aa_cli.vision.results import replay_strip, result_sheet, result_strip_hint, results_controls
from aa_cli.vision.scene import moved, scene, stable_preview
from aa_cli.vision.signals import (
    FIELD,
    central_notice,
    confirmed_lobby,
    feedback_lines,
    field_visible,
    horizon_visible,
    invitation,
    invitation_hover,
    lobby_surface,
    player_profile,
    tower_close_visible,
    visible_cards,
)

from .overview import DrawerUnavailable, overview_visible
from .recovery import close_field_settings, handle_disconnect, repeat_field
from .squad import Unit, panel_evidence


def terrain_pair(run, frame):
    """Share measurements only for the identical opening map and current capture."""
    previous = getattr(run, "terrain_pair", None)
    if previous is None or previous.source is not run.map_frame or previous.frame is not frame:
        run.terrain_pair = TerrainPair(run.map_frame, frame, previous)
    return run.terrain_pair


class ObservationMixin:
    """Read and reconcile screenshots on the current Run.

    A mixin groups related Run methods in one file. Every method has the
    same self as Run. It owns no separate match state and starts no thread.
    """

    def handle_ballot(self, frame):
        """Only respond to verified Start and wave Skip prompts on live runs."""
        if self.mode not in ("play", "repeat") or not supports_lines(self.reader):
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
        if (
            kind == "start"
            and self.phase != "opening"
            and not (
                self.phase == "placing"
                and self.zoom_tried
                and not self.placed
                and self.preview_base is None
            )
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
            if (
                kind == "start"
                and self.level == "Heaven's Stadium Climb"
                and not self.stadium_defense_checked
            ):
                from aa_cli.modes.stadium import try_decoy

                self.stadium_defense_checked = True
                try_decoy(self, frame)
                return True  # Re-read the ballot after moving the mouse.
            if (
                kind == "start"
                and self.visual_mode
                and not self.opening_scan_done
                and not self.used
                and not self.manager.towers
            ):
                self.opening_scan_done = True
                if self.keyboard_pending:
                    from aa_cli.navigation.roblox_mode import restore_keyboard

                    # A repeat can inherit a temporary setting from the last
                    # room. Take new pictures after the menu closes.
                    if not restore_keyboard(self):
                        self.walk_checked = True
                        return True
                    frame = self.desktop.capture()
                    if not pair(frame):
                        self.walk_checked = True
                        return True
                if self.level == "Heaven's Stadium Climb":
                    # The Stadium map uses concentric sites at spawn. Walking
                    # toward one arrow would move every proposed site off base.
                    self.walk_checked = True
                    self.note("Stadium | holding the central spawn")
                    return True
                self.route_samples = [frame]
                self.early_route = green_route(frame)

                def walk_target():
                    """Verify two live markers before following the requested fraction."""
                    if self.plan.walk_to_lane:
                        return opening_approach(
                            self.route_samples,
                            self.early_route,
                            goal=self.plan.lane_percent / 100,
                            before_spawn=self.before_spawn,
                        )

                step = None
                for _ in range(9):
                    self.wait(0.13)
                    fresh = self.desktop.capture()
                    if not pair(fresh):
                        self.walk_checked = True
                        return True
                    self.route_samples.append(fresh)
                    # The pre-walk view will be replaced. On a clear minimap
                    # we can start soon after the arrow settles. Keep the full
                    # sample window when standing still or the route is hidden.
                    if len(self.route_samples) == 4 and self.early_route is not None:
                        early = walk_target()
                        if early and early.target:
                            step = early
                            break
                report = {}
                try:
                    road = detect_board(
                        self.route_samples[-3:],
                        early_route=self.early_route,
                        report=report,
                        arrows=self.route_samples,
                    )
                except ValueError:
                    road = None

                step = step or walk_target()
                field_known = report.get("source", "").startswith(("Opening arrows", "Minimap"))
                if step is None and (self.plan.walk_to_lane or not field_known):
                    from aa_cli.vision.board import arrow_lane, rank_sites

                    # A nearby road in the main view tells us nothing about
                    # progress along it. Retry the corner map independently.
                    for index in range(6 if field_known else 10):
                        self.wait(0.12)
                        fresh = self.desktop.capture()
                        if not pair(fresh):
                            self.walk_checked = True
                            return True
                        self.route_samples.append(fresh)
                        if index in (1, 5, 9):
                            step = walk_target()
                            if step:
                                break
                    lane = (
                        None
                        if field_known
                        else arrow_lane(self.route_samples, fresh, (104, 78), (8, 8, 96, 63))
                    )
                    if lane:
                        small = fresh.convert("RGB").resize((104, 78), Image.Resampling.BOX)
                        try:
                            road = rank_sites(small, lane, (16, 15, 88, 58))
                        except ValueError:
                            pass
                        else:
                            report["source"] = "Opening arrows"
                    if step is None and self.plan.walk_to_lane:
                        missed_walk(self.settings, self.before_spawn or frame, fresh)
                        self.note(
                            f"Minimap | target {self.plan.lane_percent}% unverified | {route_issue(fresh)}"
                        )
                self.before_spawn = None
                source = report.get("source", "unconfirmed")
                self.note(f"Before Yes | {source}")
                trusted = (
                    road
                    and road[2]
                    and (
                        self.level != "Dungeon"
                        or source.startswith(("Opening arrows", "Minimap", "Enemy health bars"))
                    )
                )
                if step or trusted:
                    if trusted:
                        self.opening_road = (road, source, scene(self.route_samples[-1]))
                    if self.approach_lane(road if trusted else None, before_vote=True, step=step):
                        self.opening_road = None
                        if self.route_samples:
                            report = {}
                            try:
                                road = detect_board(
                                    self.route_samples[-3:],
                                    early_route=self.early_route,
                                    report=report,
                                    arrows=self.route_samples,
                                )
                                self.opening_road = (
                                    road,
                                    report.get("source", "Terrain"),
                                    scene(self.route_samples[-1]),
                                )
                                self.note("Before Yes | remapped after movement")
                            except ValueError:
                                self.note(
                                    "Before Yes | new lane unclear. Will verify with placement preview"
                                )
                # The opening walk is complete. Only two agreeing placement
                # previews can justify one correction before the first tower.
                self.walk_checked = True
                return True
            self.note("Voting Yes to " + ("start" if kind == "start" else "skip the wave"))
            # A short countdown may expire during OCR or cursor movement.
            restore = self.desktop.anchor() if kind == "skip" and not self.navigating else None

            def same_vote(fresh):
                """Do not answer a matching Start ballot on a different event field."""
                if lobby_surface(fresh) or not unchanged_ballot(frame, fresh):
                    return False
                if kind == "start" and (self.misty_stage or self.stadium_floor):
                    from .resume import same_event

                    return same_event(self, fresh)
                return True

            if self.desktop.confirmed_click((yes.x, yes.y), same_vote):
                self.vote_state = (kind, attempts + 1, now + 0.55)
                self.saw_start |= kind == "start"
                if self.multiplayer and kind == "start":
                    self.ready_since = active_time(self)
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
        """Dismiss an accidentally opened player profile before reading the field again."""
        if self.mode not in ("play", "repeat", "checkplay", "checkwalk", "pick"):
            return frame
        for attempt in range(2):
            close = player_profile(frame, self.reader)
            if not close:
                return frame
            self.note(f"Closing player profile | attempt {attempt + 1}/2")
            self.desktop.confirmed_click(
                close, lambda f: player_profile(f, self.reader, hovered=True) == close, settle=0.06
            )
            self.desktop.aim((0.51, 0.32))
            self.desktop.nudge()
            self.wait(0.45)
            frame = self.desktop.capture()
            if not blackout(frame) and not player_profile(frame, self.reader):
                self.note("Player profile dismissed. Rechecking screen")
                return frame
        if player_profile(frame, self.reader):
            raise ValueError("Player profile still visible after two attempts. Underlying clicks withheld.")
        return frame

    def check_return(self, frame):
        """Check lobby-specific labels and schedule the next lobby probe."""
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
                started = (wave(frame, self.reader) or wave(frame, self.reader, True) or 0) > 0
            if started:
                self.ready_since = None
                self.prestart = False
                self.note("Multiplayer match started")
                return False
        if active_time(self) - self.ready_since >= 180:
            raise ValueError("No active wave confirmed within 3 minutes of voting Ready.")
        self.wait(0.3)
        return True

    def check_match_end(self, frame):
        """Hand control to the mode's results handler before any field action."""
        if (
            self.phase == "replay"
            or not is_reference_frame(frame)
            or not supports_lines(getattr(self, "reader", None))
        ):
            return
        result = result_sheet(frame, self.reader)
        if not result and self.mode in ("play", "repeat"):
            if replay_strip(frame, self.reader):
                result = "Replay available"
            elif self.phase in ("placing", "abilities", "opening", "overview", "recovering") or (
                self.level == "Heaven's Stadium Climb" and self.phase == "setup"
            ):
                if self.level == "Summer Hunt":
                    from aa_cli.modes.summer import replay_point

                    if replay_point(frame, self.reader):
                        result = "Summer results available"
                if not result and result_strip_hint(frame):
                    if self.level == "Heaven's Stadium Climb":
                        from aa_cli.modes.stadium import result_action

                        # The wave and hotbar can survive a defeat. Credit an
                        # outcome only when both buttons name this run's floor.
                        action = result_action(frame, self.reader)
                        if action and action[0] == self.stadium_floor:
                            result = "Defeat" if action[1] == "retry" else "Victory"
                        elif action:
                            result = "Stadium results"
                    if not result and results_controls(frame, self.reader):
                        result = "Match results"
        if result:
            self.frame = frame
            raise MatchOver(result)

    def dismiss_invitation(self, frame, close, attempt):
        """Close a verified event ad and return a fresh view for the caller.

        Both the lobby and the field show this ad. The colored Accept button
        is only evidence of the panel. Input always targets its small X.
        """
        self.frame = frame
        if attempt > 3:
            raise ValueError("The event invitation stayed open after three close attempts.")
        previous = self.message
        self.note("Closing the event invitation")

        def same_ad(fresh):
            """The pointer may hide the X, so also compare the ad body on hover."""
            updated = invitation(fresh)
            return bool(updated and dist(close, updated) < 0.008) or invitation_hover(frame, fresh, close)

        sent = self.desktop.confirmed_click(close, same_ad, settle=0.07)
        self.desktop.aim((0.51, 0.32))
        self.desktop.nudge()
        self.wait(0.35)
        check = self.desktop.capture()
        if not invitation(check) and not invitation_hover(frame, check, close):
            if sent and not blackout(check):
                self.invites_closed += 1
        elif attempt >= 3:
            raise ValueError("Event invitation still visible. Stage selection withheld.")
        self.note(previous)
        return check

    def read(self, scan=None, *, expect_settings=False):
        """Read a usable frame. An intentional Settings visit owns its own controls."""
        deadline = active_time(self, time.monotonic()) + 90
        previous_step = self.message
        waiting = self.rescan
        fading = False
        visible = 0
        ad_attempts = 0
        polls = 0
        while self.ready_since is not None or active_time(self, time.monotonic()) < deadline:
            try:
                frame = self.desktop.capture()
                if self.ready_since is not None:
                    # Keep the opening wait separate from map and loading retries.
                    deadline = active_time(self, time.monotonic()) + 90
                    if self.waiting_for_players(frame):
                        continue
                self.check_match_end(frame)
                summer_field = self.level == "Summer Hunt" and self.phase in (
                    "setup",
                    "opening",
                    "placing",
                    "overview",
                    "abilities",
                )
                if summer_field:
                    from aa_cli.modes.summer import fading_heading, vote

                    if vote(self, frame):
                        if self.preview_base is not None:
                            raise BallotInterrupted("Summer vote closed. Reselecting the unit")
                        continue
                # A timed vote gets the first opportunity to clear a tower.
                # Otherwise a missed close can consume the entire ballot.
                if self.visual_mode and self.phase == "abilities" and self.preview_base is None:
                    from .direct import close_selected, selected_panel

                    if selected_panel(frame):
                        close_selected(self, frame)
                        continue
                frame = self.clear_profile(frame)
                if repeat_field(self) and self.clock() >= self.lobby_probe_at and self.check_return(frame):
                    self.wait(0.6)
                    again = self.desktop.capture()
                    if confirmed_lobby(again, self.reader):
                        raise LobbyReturn("Unexpected return to lobby")
                    continue
                if (
                    self.ritual_sent
                    and self.phase in ("abilities", "placing")
                    and self.clock() >= self.adapt_check
                    and not self.manager.schedule.upcoming(self, 1.5)
                ):
                    from .ritual import adapt

                    self.adapt_check = self.clock() + 2
                    if adapt(self, frame):
                        self.wait(0.35)
                        continue
                dark = blackout(frame)
                words = []
                if not dark:
                    if self.mode in ("play", "repeat", "area") and self.phase in (
                        "entry",
                        "setup",
                        "opening",
                        "placing",
                        "abilities",
                    ):
                        close = invitation(frame)
                        if close:
                            ad_attempts += 1
                            self.dismiss_invitation(frame, close, ad_attempts)
                            visible = 0
                            continue
                    if (
                        self.mode in ("play", "repeat")
                        and self.phase != "overview"
                        and overview_visible(frame, self.reader)
                    ):
                        # A right-hand overview can hide prices and is not a
                        # tower panel. Only dismiss it using its own F tab.
                        try:
                            self.overview.close(frame)
                        except DrawerUnavailable:
                            self.wait(0.35)
                        continue
                    if (
                        self.phase == "opening"
                        and self.camera_before is not None
                        and is_reference_frame(frame)
                    ):
                        self.camera_checks.append(
                            dict(
                                scene_changed=moved(self.camera_before, frame),
                                horizon=horizon_visible(frame),
                            )
                        )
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
                    elif self.entering and supports_lines(self.reader):
                        words = field_wave(frame, self.reader)
                    if not words:
                        words = self.reader(frame)
                    if summer_field and FIELD not in words and fading_heading(words):
                        # A single fading heading is enough to withhold
                        # gameplay, never enough to click. Read a fresh
                        # screen so a result can interrupt even this gap.
                        self.wait(0.14)
                        continue
                self.desktop.guard()
                # A clean field already passed the panel checks in
                # placement_scan. Only inspect unexpected screens here.
                if (
                    not dark
                    and not expect_settings
                    and self.visual_mode
                    and self.phase in ("placing", "abilities")
                    and FIELD not in words
                    and close_field_settings(self, frame)
                ):
                    continue
            except WindowChanged as exc:
                self.recover_window(exc, deadline)
                waiting = True
                visible = 0
                continue
            # Discard observations that spanned a focus or client-area change.
            self.frame, self.words = frame, words
            if (
                not dark
                and self.visual_mode
                and self.phase in ("placing", "abilities")
                and FIELD not in words
            ):
                handle_disconnect(self, words)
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
        raise PlacementBlocked(f"Roblox was still loading after 90 seconds during {previous_step}.")

    def read_region(self, box):
        """Enlarge a relative region to read small labels without taking a newer screenshot."""
        # Re-read small button text at a higher scale, using the same screenshot.
        x, y, right, bottom = box
        rect = tuple(round(v * n) for v, n in zip(box, self.frame.size * 2))
        region = self.frame.crop(rect)
        enlarged = region.resize((2 * region.width, 2 * region.height), Image.Resampling.LANCZOS)
        return [Word(w.text, x + w.x * (right - x), y + w.y * (bottom - y)) for w in self.reader(enlarged)]

    def placement_scan(self, frame):
        """Read just match landmarks and possible responses to a placement."""
        if not self.visual_mode or not is_reference_frame(frame) or panel_visible(frame):
            return None
        if not field_visible(frame, gear_visible(frame)):
            # Stadium's red base bar and horde icons can hide the normal
            # green health bar and minimap. Verify the stage and hotbar.
            from aa_cli.vision.stadium import field_floor

            if not (
                self.level == "Heaven's Stadium Climb"
                and self.initial
                and visible_cards(frame)
                and supports_lines(self.reader)
                and self.stadium_floor
                and field_floor(frame, self.reader) == self.stadium_floor
            ):
                return None
        # A results sheet or a card vote can cover an otherwise intact HUD.
        if panel_body(frame) or central_notice(frame):
            return None
        return [FIELD, *feedback_lines(frame, self.reader, self.preview_base)]

    def watch_scan(self, frame):
        """Use the normal field checks between upgrade turns and after Max.

        read() already handles the result buttons, Summer ballots and
        interrupted inputs before calling a scan. Return None to request
        full text on any unclear view or periodically for new dialogs.
        """
        now = self.clock()
        if self.next_field_detail is None:
            self.next_field_detail = now + 15
        if now >= self.next_field_detail and not self.manager.schedule.upcoming(self, 2.5):
            self.next_field_detail = now + 15
            return None
        return self.placement_scan(frame)

    def detail_feedback(self):
        """Occasional larger read for an unclear selection, e.g. a white cap banner."""
        now = self.clock()
        if not self.visual_mode or now - self.last_detail < 1.4:
            return ""
        self.last_detail = now
        if self.level == "Summer Hunt":
            from aa_cli.modes.summer import fading_heading, vote

            if vote(self, self.frame):
                raise HudPending("Summer vote closed. Refreshing placement")
        words = region_words(self.frame, self.reader, (146, 60, 655, 486))
        if self.level == "Summer Hunt" and fading_heading(words):
            # This enlarged read also reaches hud(). Do not mistake an
            # incoming ballot for placement feedback or a blocking menu.
            raise HudPending("Summer vote opening. Refreshing placement")
        self.words.extend(words)
        return hud(words, visual_cards=self.initial).feedback

    def read_hud(self):
        """Combine text and card evidence, preserving the last known team during selection."""
        if self.visual_mode:
            # The preview and ability loops use the confirmed cards. Read
            # portraits only on passes that can use or update the roster.
            reuse = bool(self.initial) and (
                self.phase == "abilities" or (self.phase == "placing" and self.preview_base is not None)
            )
            cards = self.initial if reuse else visible_cards(self.frame)
            if (
                FIELD not in self.words
                and not ready_view(self.words)
                and not field_visible(self.frame, gear_visible(self.frame))
            ):
                # Results and modal messages must still take precedence.
                hud(self.words, visual_cards=[])
            if self.initial and self.phase == "placing" and not reuse:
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
                covered = (
                    self.level == "Heaven's Stadium Climb"
                    and current in {c.slot for c in self.initial}
                    and len(seen) >= 2
                    and len(seen) == len(self.initial) - 1
                )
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
        """Decide if a colored preview still lines up with the previously verified field."""
        if stable_preview(self.reference, before, after):
            return True
        if (
            not self.visual_mode
            or self.map_frame is None
            or (before is not self.verified_field and self.field_shift(before))
        ):
            return False
        # Compare with the just-verified clean field, not the empty arena.
        if landmarks_match(before, after, require_tint=False):
            return True
        return TerrainPair(before, after).close()

    def field_shift(self, frame):
        """Test whether fixed terrain has moved far enough to invalidate stored click points."""
        if not self.visual_mode or self.map_frame is None:
            return moved(self.reference, frame)
        if landmarks_match(self.map_frame, frame, require_tint=False):
            return False
        # Ant Kingdom has the same low-light texture as Dungeon rooms.
        # Both matchers reject bright references and require distributed edges.
        if frame.size == self.map_frame.size == SIZE:
            from aa_cli.vision.preview import dark_landmarks, dim_edge_match

            if dark_landmarks(self.map_frame, frame) or dim_edge_match(self.map_frame, frame):
                return False
        return not terrain_pair(self, frame).close()

    def translate_field(self, frame, delta):
        """Move only world-space points. Keep tower objects shared with the scheduler."""
        if (
            not hasattr(self, "lane_overlay")
            or self.preview_base is not None
            or not 0 < dist(delta, (0, 0)) <= 30
        ):
            return False
        dx, dy = delta

        def shift(point):
            """Convert the measured pixel offset to fractions of the client before adding it."""
            x, y = point
            return (x + dx / 800, y + dy / 600)

        def safe(point):
            """Keep projected points in the playfield and out of the minimap corner."""
            x, y = point
            return 0.15 <= x <= 0.79 and 0.20 <= y <= 0.79 and not (x > 0.76 and y > 0.71)

        def candidates(points):
            """Translate uncommitted possibilities and drop ones that left the usable area."""
            return [p for p in map(shift, points) if safe(p)]

        # Candidates are disposable. Existing towers and outstanding clicks are
        # commitments. Reject the entire translation if any of these would move under a
        # menu or off screen.
        critical = set(self.used) | {tower.point for tower in self.manager.towers}
        for attempt in (self.unresolved_click, self.pending_attempt, *self.held_clicks.values()):
            if attempt and attempt[1] is not None:
                critical.add(attempt[1])
        critical.update(point for point, _, _ in self.uncounted_sites.values())
        if not all(safe(shift(p)) for p in critical):
            return False
        sites, hills = candidates(self.sites), candidates(self.hills)
        if self.phase == "placing" and not (sites or hills):
            return False

        lane, (cols, rows) = self.lane_overlay

        def grid(cells):
            """Apply the same offset to coarse lane cells, which use a different scale."""
            return {
                (x, y)
                for i, j in cells
                for x, y in [(round(i + dx * cols / 800), round(j + dy * rows / 600))]
                if 0 <= x < cols and 0 <= y < rows
            }

        # Compute the replacement map before publishing it. The lane, sites and towers must
        # all refer to the same camera view.
        shifted_lane = grid(lane)
        if self.coverage is not None:
            coverage = LaneCoverage(shifted_lane, (cols, rows), candidates(self.coverage.reach))
            coverage.covered = grid(self.coverage.covered)
            self.coverage = coverage
        self.lane_overlay = shifted_lane, (cols, rows)
        self.sites, self.hills = sites, hills
        self.used = set(map(shift, self.used))
        self.crowded_sites = set(map(shift, self.crowded_sites))
        # A measured translation keeps the relative history of failed spots.
        for slot, counts in self.site_misses.items():
            self.site_misses[slot] = Counter({shift(p): n for p, n in counts.items()})
        # Do not train negative preferences from a previous camera view.
        self.terrain_checks.clear()
        self.refused_sites.clear()
        if self.ritual_site:
            slot, site = self.ritual_site
            projected = shift(site)
            self.ritual_site = (slot, projected) if safe(projected) else None
        for slot, points in self.rejected.items():
            self.rejected[slot] = set(map(shift, points))
        for collection in (self.extra_sites, self.platforms, self.unverified):
            for slot, points in collection.items():
                collection[slot] = candidates(points)
        for tower in self.manager.towers:
            tower.point = shift(tower.point)
            # Only the position changed. Preserve each confirmed Max and
            # Auto state, but collect both provisional Max probes in one view.
            if not tower.maxed and tower.max_probe is not None:
                tower.clear_max()
        if self.pending_attempt and self.pending_attempt[1] is not None:
            slot, site, when = self.pending_attempt
            self.pending_attempt = slot, shift(site), when
        for slot, site, count in list(self.held_clicks.values()):
            self.held_clicks[slot] = slot, shift(site), count
        for slot, (point, count, _) in list(self.uncounted_sites.items()):
            if count:
                self.uncounted_sites[slot] = shift(point), count, None
            else:
                # A pre-click image from another camera cannot prove a new object.
                del self.uncounted_sites[slot]
        if self.unresolved_click:
            slot, site, count = self.unresolved_click
            self.unresolved_click = slot, shift(site), count
            self.defer_site(slot, shift(site))
        if shifted_lane:
            x, y = min(shifted_lane, key=lambda p: dist((p[0] / cols, p[1] / rows), (0.62, 0.52)))
            self.neutral = ((x + 0.5) / cols, (y + 0.5) / rows)
        self.map_frame = frame.copy()
        self.terrain_pair = None
        self.field_backup = self.verified_field = None
        self.next_field_sample = 0
        self.reference = scene(frame)
        self.route_samples = []
        self.opening_road = None
        self.note(
            f"Camera | confirmed shift x={dx:+d}px y={dy:+d}px. Updated {len(self.manager.towers)} saved towers and lane"
        )
        return True

    def restore_heading(self):
        """Compare terrain after each correction and stop once the view is aligned."""
        # Measure each correction against the original view. The input
        # sensitivity varies by client, so bound each drag and verify again.
        rate = -0.175
        for step in range(4):
            if landmarks_match(self.map_frame, self.frame, require_tint=False):
                return True
            check = terrain_pair(self, self.frame)
            if check.close():
                return True
            pose = check.pose
            if (
                not pose
                or abs(pose[0]) < 0.8
                or abs(pose[1] - 1) > 0.12
                or pose[2] > 30
                or step == 3
                or not self.camera_screen(self.frame)
            ):
                return False
            angle = pose[0]
            drag = max(-360, min(360, round(-angle / rate)))
            self.note(f"Camera rotated {angle:+.1f} degrees. Correcting heading ({step + 1}/3)")
            self.desktop.orbit(drag, 0)
            self.wait(0.65)
            self.read(scan=self.placement_scan)
            updated = terrain_pair(self, self.frame).pose
            if updated and drag:
                measured = (updated[0] - angle) / drag
                if -0.9 < measured < -0.035:
                    rate = measured
        return False

    def observe(self):
        """Read a stable field and give an optional completed-wave goal its turn."""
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
        summer = self.level == "Summer Hunt"
        if (
            not self.visual_mode
            or self.phase not in ("placing", "abilities")
            or self.preview_base is not None
            or self.last_hud.panel
            or not (summer or self.level.endswith(" Infinite") or self.field_watch.active(self))
            or not supports_lines(self.reader)
            or self.clock() < self.wave_probe_at
            or self.manager.schedule.upcoming(self, 1.5)
        ):
            return
        from aa_cli.modes.wave_goal import wave

        now = self.clock()
        self.wave_probe_at = now + (6 if summer else 30)
        number = wave(self.frame, self.reader)
        if number is None:
            return
        if not self.level.endswith(" Infinite"):
            # The sidebar and match history share this reading. Summer
            # bosses can take a long time, so keep Infinite's timeout
            # and optional wave cutoff separate.
            self.last_wave_number = number
            return
        # A gap in readable HUD samples cannot establish a continuous stall.
        now = active_time(self, now)
        previous = self.last_wave_read
        self.last_wave_read = now
        if number != self.last_wave_number or previous is None or now - previous > 90:
            self.last_wave_change = now
            self.last_wave_number = number
        elif now - self.last_wave_change >= 480:
            if wave(self.frame, self.reader, True) == number:
                if self.field_watch.active(self):
                    self.field_watch.stalled(f"Wave {number} has not advanced in eight active minutes.")
                raise ValueError(f"Wave {number} has not advanced in eight minutes. Input stopped.")

    def remember_field(self):
        """Keep one recent clear view, always tied to the original geometry."""
        if (
            not self.visual_mode
            or self.map_frame is None
            or self.preview_base is not None
            or self.phase not in ("placing", "abilities")
            or self.last_hud.panel
            or self.last_hud.placement_hint
            or self.clock() < self.next_field_sample
        ):
            return
        self.next_field_sample = self.clock() + 8
        # Never chain observations. Otherwise small errors can accumulate until
        # an adjacent tower occupies a saved point.
        if terrain_pair(self, self.frame).offset == (0, 0):
            self.field_backup = self.frame.copy()

    def recheck_field(self, attempts, delay):
        """Pause world input while reading the normal vote and results flow."""
        samples = []
        for attempt in range(attempts):
            if attempt < 3 or attempt % 30 == 0:
                label = (
                    "Summer | tower clicks paused, watching for terrain or results"
                    if attempts > 8
                    else "Checking camera landmarks"
                )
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
            if (
                not self.visual_mode
                or self.map_frame is None
                or self.phase not in ("placing", "abilities")
                or panel_visible(fresh)
                or tower_close_visible(fresh)
                or blackout(fresh)
            ):
                samples.clear()
                continue

            check = terrain_pair(self, fresh)
            if check.offset is None and self.field_backup is not None:
                # The occupied field may share more terrain with this view.
                # A positive movement reading from the original takes priority.
                if check.pose is None:
                    check = TerrainPair(self.field_backup, fresh)
            delta = check.offset
            if stable_offset(samples, check.source, fresh, delta):
                pose = check.pose
                pure = pose is None or (
                    abs(pose[0]) < 0.4
                    and abs(pose[1] - 1) < 0.009
                    and abs(pose[2] - dist(delta, (0, 0))) < 2
                )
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
        return None

    def observe_field(self):
        """Combine a fresh HUD with camera evidence before allowing a field action."""
        # One extra capture is available only for discarding an interrupted
        # preview. Unreadable HUDs still get three attempts.
        for attempt in range(4):
            if self.visual_mode and (self.phase == "placing" or getattr(self, "direct_scan", False)):
                self.read(scan=self.placement_scan)
            elif self.visual_mode and self.phase == "abilities" and supports_lines(self.reader):
                self.read(scan=self.watch_scan)
            else:
                self.read()
            try:
                self.last_hud = self.read_hud()
                if self.recheck_preview and not self.last_hud.panel:
                    self.recheck_preview = False
                    if self.last_hud.placement_hint and self.preview_base is None:
                        # The player may still be holding a translucent
                        # preview after the old click was interrupted.
                        self.desktop.deselect()
                        self.wait(0.12)
                        continue
                break
            except HudPending:
                if attempt >= 2:
                    raise
                self.wait(0.15)
        self.check_progress()
        self.field_watch.observe(self)
        # Results can cover the entire playfield. Recognize them before
        # comparing camera geometry against the saved tower positions.
        wave = next(
            (w.text.casefold() for w in self.words if "wave" in w.text.casefold() and w.y < 0.34),
            None,
        )
        signature = (wave, self.last_hud.cash, len(self.used))
        if signature != self.wave_signature:
            self.wave_signature = signature
            self.wave_changed = active_time(self, time.monotonic())
        elif not self.visual_mode and active_time(self, time.monotonic()) - self.wave_changed > 480:
            raise ValueError(
                "The wave, balance, and placement count have been unchanged for eight minutes."
            )
        if (
            not self.last_hud.panel
            and (
                moved(self.reference, self.frame)
                if self.preview_base is not None
                else self.field_shift(self.frame)
            )
            and not (self.preview_base is not None and self.preview_stable(self.preview_base, self.frame))
        ):
            if self.visual_mode and self.preview_base is not None:
                # A crowded preview can hide the last stable landmarks.
                # Cancel it and let the next plain observation recheck the
                # original map. Never accept a click on an ambiguous view.
                if self.recording is not None:
                    self.recording.remember("obscured-field", self.preview_base)
                    self.recording.remember("obscured-preview", self.frame)
                raise HudPending("Checking camera stability without the placement overlay")
            if self.recheck_field(3, 0.25) is not None:
                return self.last_hud
            fresh = self.frame
            active = (
                self.visual_mode
                and self.map_frame is not None
                and self.phase in ("placing", "abilities")
                and self.launched_match
            )

            def obscured(view):
                """Check whether both the shift and rotation measurements lack enough terrain."""
                check = terrain_pair(self, view)
                return check.offset is None and check.pose is None

            # A failed measurement tells us nothing about the direction of motion. Blind
            # camera input at this point could cause the very shift we are trying to
            # correct.
            if active and obscured(fresh):
                # No measurable motion. Let spells and notices clear before
                # trying a camera correction that could move a stationary view.
                self.note("Camera | waiting for terrain to reappear")
                if self.recheck_field(8, 0.55) is not None:
                    return self.last_hud
                fresh = self.frame
            if (
                self.visual_mode
                and self.map_frame is not None
                and self.camera_recoveries < 2
                and not self.last_hud.placement_hint
                and not self.unresolved_click
                and not (active and self.level == "Summer Hunt" and obscured(fresh))
            ):
                previous = self.phase
                try:
                    self.phase = "setup"
                    if self.camera_screen(fresh):
                        self.camera_recoveries += 1
                        self.note("Restoring overhead view and checking original map edges")
                        if self.desktop.top_down() is not False:
                            self.wait(0.6)
                            self.read(scan=self.placement_scan)
                            if self.restore_heading():
                                self.last_hud = self.read_hud()
                                self.reference = scene(self.frame)
                                self.note("Original view verified. Resuming saved positions")
                                return self.last_hud
                finally:
                    self.phase = previous
            if (
                self.visual_mode
                and self.phase == "placing"
                and not self.used
                and not self.manager.towers
                and not any(self.placed.values())
                and not self.unresolved_click
                and not self.pending_attempt
                and not getattr(self, "remapped_empty_field", False)
                and not self.last_hud.placement_hint
                and self.camera_screen(fresh)
            ):
                self.remapped_empty_field = True
                self.note("No towers placed. Rebuilding the lane from the current view")
                self.opening_road = self.early_route = None
                self.route_samples = []
                self.phase = "opening"
                try:
                    self.last_hud = self.board()
                finally:
                    self.phase = "placing"
                self.overview.remember(self.frame)
                self.rejected.clear()
                self.unverified.clear()
                self.crowded_sites.clear()
                self.site_misses.clear()
                self.ritual_site = None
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
            raise CameraMismatch(
                "Could not verify the saved tower positions. Restore the original view before resuming."
            )
        self.remember_field()
        return self.last_hud

    def close_panel(self):
        """Close a selected tower and verify that its controls have gone away."""
        if self.visual_mode and self.phase == "abilities":
            from .direct import close_selected, selected_panel

            if selected_panel(self.frame):
                if close_selected(self, self.frame):
                    self.last_hud.panel = False
                return
        self.desktop.deselect()
        badge = (
            self.visual_mode
            and tower_close_visible(self.frame)
            and hasattr(type(self.desktop), "confirmed_click")
        )
        if badge:
            pressed = self.desktop.confirmed_click(normalized((277, 227)), tower_close_visible)
        else:
            self.desktop.click(self.neutral)
        for delay in (0.12, 0.15, 0.26):
            self.wait(delay)
            obs = self.observe()
            last = self.pending_attempt
            if (
                self.visual_mode
                and self.phase == "placing"
                and obs.feedback == "cap"
                and last
                and self.clock() - last[2] <= 5
            ):
                self.refusal(last[0], last[1], "cap")
            if not obs.panel:
                return
            if badge and not pressed and tower_close_visible(self.frame):
                # Hover may have changed the badge. Use the original neutral
                # target only after a fresh observation confirms the panel.
                self.desktop.click(self.neutral)
                badge = False
        raise ValueError("Could not dismiss the unit panel.")
