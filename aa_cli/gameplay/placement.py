"""Choose and verify unit placements on a Run.

Follow place() first. It picks a slot and a site, inspects the translucent
placement preview, then asks for a guarded click. confirm_attempt() looks
for the result. Only confirmed copies become towers for the upgrade loop.
When proof arrives late, reconcile_click() checks the previous attempt
before another click can accidentally spend currency twice.
"""

from PIL import Image

from aa_cli.config.fixed import SIZE, hotbar_center, reference_distance, reference_pixel
from aa_cli.desktop.control import active_time
from aa_cli.desktop.driver import PressRejected, WindowChanged
from aa_cli.gameplay.errors import BallotInterrupted, NoPlacementSite, PlacementBlocked, PreviewInterrupted
from aa_cli.gameplay.idle import can_jump, idle_jump
from aa_cli.navigation.spawn import panel_visible
from aa_cli.storage.site_memory import MAX_REFUSALS, card_key
from aa_cli.vision.ballot import pair
from aa_cli.vision.board import LaneCoverage, open_ground
from aa_cli.vision.field import HudPending, blackout, reported_limit
from aa_cli.vision.pose import close_view, terrain_pose
from aa_cli.vision.preview import blocked_sites, highlighted_sites, landmarks_match, pink_range
from aa_cli.vision.scene import BALANCE_BOX, balance_changed, moved, preview_changed, scene
from aa_cli.vision.signals import (
    cursor_controls,
    invitation,
    persistent_unit,
    red_counter,
    selection_count,
    tower_close_visible,
)
from aa_cli.vision.text import key

from . import explosion, sites
from .squad import Tower, Unit, confirmed_copies, currency_slots, terrain_restriction


class PlacementMixin:
    """Methods of Run for choosing a slot and proving one placement at a time."""

    def cards(self, obs):
        """Pair each verified hotbar entry with its one-based slot, preserving any empty gaps."""
        if len(obs.cards) != len(self.initial) or any(
            abs(a.x - b.x) > 0.016 or abs(a.y - b.y) > 0.025 or a.cost != b.cost
            for a, b in zip(obs.cards, self.initial)
        ):
            raise PlacementBlocked("Hotbar readings changed. Check the screenshot before another run.")
        return ((c.slot or index, c) for index, c in enumerate(obs.cards, 1))

    def remaining_slots(self):
        """Return the outstanding plan entries that are eligible on this pass."""
        slots = {c.slot or i for i, c in enumerate(self.initial, 1)}
        if slots and self.plan.placement and slots.isdisjoint(dict(self.plan.placement)):
            raise ValueError("No detected hotbar slots match plan place.")
        plan = self.plan.for_team(self.units, slots)
        pending = plan.pending(slots, self.capped | self.commander_targets | self.planned_done, self.placed)
        if (
            self.level == "Heaven's Stadium Climb"
            and not self.plan.placement
            and not (
                plan.unit_rules and any((rule := plan.rule(u)) and rule.place for u in self.units.values())
            )
            and self.visual_mode
            and any(not self.rotation_slot(s) for s in self.capped)
        ):
            # Start the buff clock while the rest of the team deploys.
            # Keep the current slot until its last click has a receipt.
            active = self.unresolved_click[0] if self.unresolved_click else None

            # Establish coverage before committing to four support placements.
            def priority(s):
                """Keep a pending click with its slot and favor initial damage coverage in
                Stadium.
                """
                first = not self.placed[s] and self.units.get(s, Unit()).covers_lane
                return (s != active, not first, not self.rotation_slot(s))

            pending.sort(key=priority)
        if self.slot_retry_at:
            now = self.clock()
            owner = self.unresolved_click[0] if self.unresolved_click else None
            pending.sort(key=lambda slot: (slot != owner, self.slot_retry_at.get(slot, 0) > now))
        return [s for s in pending if s not in self.placement_retries]

    def deployed(self):
        """Report completion only with an observed team and no deferred or pending slots."""
        return bool(self.initial) and not self.placement_retries and not self.remaining_slots()

    def placement_pass_done(self):
        """Allow upgrades after deployment or when only explicitly deferred work remains."""
        # A deferred slot is still below its limit. Allow direct upgrades
        # only once every other planned slot has had its placement turn.
        return self.deployed() or (
            bool(self.placement_retries)
            and bool(self.manager.towers or confirmed_copies(self))
            and not self.placements_only
            and not self.remaining_slots()
        )

    def postpone_placement(self, slot, delay=12, *, keep_search=False):
        """Save unfinished evidence and schedule a later retry for a blocked slot."""
        # Keep an unanswered world click attached to its own slot until
        # that card is selected again. Never infer a cap from failed clicks.
        if self.unresolved_click and self.unresolved_click[0] == slot:
            self.held_clicks[slot] = self.unresolved_click
            self.unresolved_click = None
        if self.pending_attempt and self.pending_attempt[0] == slot:
            self.pending_attempt = None
        self.placement_retries[slot] = self.clock() + delay
        if not keep_search:
            if not self.manager.towers and not confirmed_copies(self):
                self.empty_passes[slot] += 1
            self.placement_stalls[slot] = 0
            self.extra_sites.pop(slot, None)
        when = f"in {delay}s" if delay else "on the next clear view"
        self.note(f"Slot {slot} | {self.placed[slot]} confirmed. Retrying placement {when}")

    def reopen_slot(self, slot):
        """Put a deferred slot back into consideration for a placement turn."""
        del self.placement_retries[slot]
        self.unresolved_click = self.held_clicks.pop(slot, None)
        self.note(f"Slot {slot} | checking the counter and nearby ground again")

    def retry_placement(self, *, continuous=False):
        """Take a short placement turn between upgrades and after Max."""
        # Reopening removes the slot. Postponing appends it at the back,
        # giving every unfinished slot a turn once upgrades are complete.
        slot = (
            next(iter(self.placement_retries), None)
            if continuous
            else min(self.placement_retries, key=self.placement_retries.get, default=None)
        )
        if (
            slot is None
            or (not continuous and self.clock() < self.placement_retries[slot])
            or self.manager.schedule.upcoming(self, 6.0)
        ):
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
        except WindowChanged:
            if slot in self.remaining_slots():
                self.postpone_placement(slot, 0, keep_search=True)
            raise
        finally:
            self.phase = prior
        if slot in self.remaining_slots():
            # A two-turn search must not keep resetting the failure
            # count, or the wider terrain search can never be reached.
            waiting = self.funds_watch and self.funds_watch[0] == slot
            delay = 0 if continuous else 3 if self.placed[slot] > count or waiting else 12
            self.postpone_placement(slot, delay, keep_search=True)
        if continuous and slot in self.placement_retries:
            self.wait(0.10)
        return True

    def rotation_slot(self, slot):
        """Check whether this card needs a coordinated group of support units."""
        return self.visual_mode and bool(self.units.get(slot, Unit()).rotation)

    def next_site(self, slot, blocked=frozenset()):
        """Choose a site for the current preview, keeping retries separate from ranking."""
        unit = self.units.get(slot, Unit())
        # A hill-only unit must have a verified platform. Stadium ground
        # defenders can still use other sites if the central pads are full.
        if self.visual_mode and unit.terrain == "hill":
            return sites.platform_site(self, slot, blocked)
        # A confirmed Ritual vacancy is a better first guess than a new
        # patch. This is only a candidate. Preview and receipt checks still
        # apply, and one failed press sends us back to normal ranking.
        if self.ritual_site and self.ritual_site[0] == slot:
            point = self.ritual_site[1]
            if point not in self.crowded_sites and sites.available(self, slot, [point], blocked):
                return point
        if self.level == "Heaven's Stadium Climb" and not unit.support:
            pad = sites.platform_site(self, slot, blocked, central_only=True)
            if pad is not None:
                return pad

        rotation = self.rotation_slot(slot)
        if (
            self.visual_mode
            and self.placement_stalls[slot] >= sites.EXPLORE_AFTER
            and not rotation
            and not unit.support
        ):
            fresh = sites.explore_site(self, slot, unit, blocked)
            if fresh is not None:
                return fresh

        primary, use_hills = sites.terrain_sites(self, slot, unit)
        group = []
        if rotation and self.placed[slot]:
            primary, group = sites.group_sites(self, slot, unit)
        candidates = sites.available(self, slot, primary, blocked)
        if not candidates and unit.terrain in ("unknown", "hybrid") and not rotation:
            candidates = sites.available(self, slot, self.hills + self.sites, blocked)
        if not candidates and blocked:
            return None
        if not candidates and self.visual_mode and self.rejected[slot]:
            # A temporary overlay can hide legal sites. Clear rejections
            # after a full pass while keeping every confirmed tower occupied.
            self.note(f"Slot {slot} | retrying placement sites")
            self.wait(0.45)
            self.rejected[slot].clear()
            candidates = sites.available(self, slot, primary, blocked)
        if not candidates:
            raise NoPlacementSite(f"Slot {slot} has no unused sites left. Upgrades withheld.")

        return sites.rank_site(self, slot, unit, candidates, use_hills=use_hills, group=group)

    def terrain_evidence(self, slot, site):
        """Pair an explicit terrain banner with one delivered press and a known baseline."""
        last = self.pending_attempt
        click = self.unresolved_click
        if (
            not self.visual_mode
            or not self.site_memory
            or not self.site_memory.enabled
            or not last
            or last[:2] != (slot, site)
            or not 0 <= self.clock() - last[2] <= 5
            or not click
            or click[:2] != last[:2]
            or not click[2]
            or len(self.refused_sites) >= MAX_REFUSALS
        ):
            return
        card = card_key(self.units.get(slot))
        if not card or self.units[slot].terrain not in ("hill", "ground", "hybrid"):
            return
        text = key(" ".join(w.text for w in self.words if 0.19 < w.x < 0.81 and 0.06 < w.y < 0.80))
        if any(term in text for term in ("occupied", "tooclose", "notenough", "insufficient")):
            return
        if terrain_restriction(self.words) or any(
            term in text
            for term in (
                "invalidterrain",
                "cannotplaceonpath",
                "cantplaceonpath",
                "cannotplaceontheroad",
                "cannotplaceonthepath",
                "cantplaceonthepath",
            )
        ):
            self.terrain_checks[slot] = (click, card)

    def refusal(self, slot, site, feedback, *, counter_limit=None, delivered=False):
        """Distinguish a full slot, unsuitable ground and a temporary lack of currency."""
        if self.recording is not None:
            self.recording.remember(
                f"slot-{slot}-{feedback}",
                self.frame,
                point=site,
                counter=self.card_counts.get(slot) if counter_limit else None,
            )
        if delivered and feedback == "terrain":
            self.terrain_evidence(slot, site)
        self.pending_attempt = None
        if feedback in ("funds", "terrain", "cap"):
            self.uncounted_slots.discard(slot)
            self.uncounted_sites.pop(slot, None)
        if feedback == "cap":
            # A multiplayer limit message can arrive while our own fraction
            # is still low. Let other units play, then check this card again.
            # Keep the less common message-only path for unreadable cards.
            limit = counter_limit or reported_limit(self.words)
            seen = self.card_counts.get(slot)
            if (
                self.visual_mode
                and counter_limit is None
                and seen
                and limit
                and max(seen[0], self.placed[slot]) < min(seen[1], limit)
            ):
                self.note(
                    f"Slot {slot} | limit message {limit} with counter {seen[0]}/{seen[1]}. Rechecking"
                )
                self.postpone_placement(slot)
                return
            self.unresolved_click = None
            self.capped.add(slot)
            if limit is not None:
                self.reported_limits[slot] = limit
            self.note(
                f"Slot {slot} reached its limit of {limit}"
                if limit
                else f"Slot {slot} reached its limit after {self.placed[slot]} observed placements"
            )
            if self.visual_mode:
                self.last_detail = self.clock()
                # A verified fraction vanishes with the preview. Only a
                # floating limit message can linger over the next card.
                if counter_limit is None:
                    self.wait(0.45)
        elif feedback == "terrain":
            self.rejected[slot].add(site)
            restriction = terrain_restriction(self.words)
            if restriction:
                self.units.setdefault(slot, Unit()).terrain = restriction
            self.note(f"Slot {slot} needs another site")
        elif feedback == "funds":
            # Waiting for cash says nothing about the selected terrain.
            if self.unresolved_click and self.unresolved_click[:2] == (slot, site):
                # A late toast may arrive after Q. Keep the receipt in case
                # the server accepted the click, but release that patch of
                # ground so an unchanged fraction cannot label it crowded.
                if site in self.unverified[slot]:
                    self.unverified[slot].remove(site)
            self.placement_stalls[slot] = max(0, self.placement_stalls[slot] - 1)
            self.funds_until = self.clock() + 2.4
            if self.visual_mode and getattr(self.frame, "size", None) == SIZE:
                self.funds_watch = (slot, self.clock() + 7, self.frame.crop(BALANCE_BOX))
            self.note(f"Slot {slot} needs income. Retrying the same card")
        else:
            raise ValueError("Unexpected placement response. Upgrades withheld.")

    def _confirmed_counter(self, slot, count):
        """Read a second clean preview before retiring a slot or a four-copy group."""
        self.wait(0.08)
        fresh = self.desktop.capture()
        if (
            blackout(fresh)
            or panel_visible(fresh)
            or tower_close_visible(fresh)
            or invitation(fresh)
            or selection_count(fresh, self.reader, slot) != count
        ):
            return False
        self.frame = fresh
        return True

    def check_counter(self, slot, site, before, frame):
        """A full hotbar card needs no clear ground and authorizes no map click."""
        if not self.visual_mode or not isinstance(frame, Image.Image):
            return False
        red = red_counter(frame, slot)
        rotating = self.rotation_slot(slot)
        count = selection_count(frame, self.reader, slot)
        if not count:
            return False
        # Keep full readings too. Even a fraction that cannot yet prove a
        # limit must prevent a world click until the next selection.
        self.preview_count = (slot, count)
        if count[0] == count[1] and (not red or red_counter(before, slot)):
            # Red artwork can fill the unselected card. Require a new
            # fraction, then verify it again on the fresh capture below.
            x, _ = hotbar_center(slot)
            box = (x - 18, 506, x + 19, 524)
            if (
                before.crop(box).tobytes() == frame.crop(box).tobytes()
                or selection_count(before, self.reader, slot) == count
            ):
                return False
        limit = self.plan.copy_limit(slot, self.units)
        if limit and limit <= count[0] < count[1]:
            self.wait(0.08)
            fresh = self.desktop.capture()
            if selection_count(fresh, self.reader, slot) == count:
                self.reconcile_click(slot, count, proof=fresh)
                self.planned_done.add(slot)
                self.note(f"Slot {slot} | requested {limit} reached")
            return True
        if rotating and 4 <= count[0] < count[1]:
            if not self._confirmed_counter(slot, count):
                return False
            self.reconcile_click(slot, count, proof=self.frame)
            self.commander_targets.add(slot)
            self.note(
                f"{self.units[slot].name} target reached | {count[0]}/{count[1]} | {self.placed[slot]} positions confirmed"
            )
            return True
        if count[0] != count[1]:
            # An early capture may still display the previous count. It
            # cannot discard the only outstanding location while the ghost
            # animates. Consume unchanged readings only at the next click.
            last = self.unresolved_click
            if self._confirm_increase(slot, count, frame):
                # Ordinary cards can place another copy in this preview.
                # A new Mage needs Q first to release the placement cursor.
                return explosion.just_placed(self)
            if (
                last
                and last[0] == slot
                and last[2] == count
                and self.placement_stalls[slot] >= 5
                and self.placement_stalls[slot] % 5 == 0
                and not rotating
                and not self.plan.placement
                and len(self.remaining_slots()) > 1
                and self.clock() >= self.slot_retry_at.get(slot, 0)
            ):
                # Confirm a stale count again before giving another slot a turn.
                # Never lose the one location awaiting a server receipt.
                self.wait(0.22)
                fresh = self.desktop.capture()
                if selection_count(fresh, self.reader, slot) == count:
                    self.reconcile_click(slot, count)
                    self.pending_attempt = None
                    self.slot_retry_at[slot] = self.clock() + 12
                    self.note(
                        f"Slot {slot} unchanged at {count[0]}/{count[1]}. Trying another unit before retrying"
                    )
                    return True
            return False
        if not self._confirmed_counter(slot, count):
            return False
        self.reconcile_click(slot, count)
        self.note(f"Slot {slot} | confirmed counter {count[0]}/{count[1]} twice")
        self.refusal(slot, site, "cap", counter_limit=count[1])
        return True

    def stable_hills(self, before, pads):
        """Allow a late highlight, but require matching pads on two consecutive fresh views."""
        for _ in range(3):
            self.wait(0.10)
            frame = self.desktop.capture()
            self.check_match_end(frame)
            if blackout(frame) or invitation(frame) or panel_visible(frame) or tower_close_visible(frame):
                return []
            fresh = highlighted_sites(before, frame)
            stable = [p for p in fresh if any(reference_distance(p, q) <= 16 for q in pads)]
            if stable:
                return stable
            pads = fresh
        return []

    def aim_preview(self, slot, card, site):
        """Rerank before committing. Never infer a cap, success or hill from tint."""
        before = self.frame
        candidates = set(self.sites + self.hills) - self.used - self.rejected[slot]
        # A replacement can reuse a gap found in an earlier preview which
        # never belonged to the original terrain grid. Test it for red too.
        candidates.add(site)
        excluded = set(self.unverified[slot])
        neighbors = []

        def alternative_site(avoid):
            """Choose another point without reusing a location already ruled out."""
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
                if self.level == "Summer Hunt" and early is not None:
                    from aa_cli.modes.summer import vote

                    if vote(self, early):
                        raise BallotInterrupted("Summer vote closed. Reselecting the unit")
                placed = self.placed[slot]
                if self.check_counter(slot, site, before, early):
                    return None
                # The fallback grid is provisional even when the pre-vote walk
                # already finished. Verify it against the actual placement overlay.
                verify_lane = getattr(self, "path_info", {}).get("source") in (
                    "Terrain",
                    "Placement previews near player",
                )
                if (
                    self.visual_mode
                    and attempt == 0
                    and not self.used
                    and (verify_lane or not self.walk_checked or self.walk_distance is not None)
                    and isinstance(early, Image.Image)
                    and self.units[slot].terrain != "hill"
                ):
                    from aa_cli.vision.board import preview_road

                    edges = (
                        self.level == "Dungeon" or not self.walk_checked or self.walk_distance is not None
                    )
                    if edges:
                        # Keep the ghost and its range ring away from the lane.
                        self.desktop.aim((0.29, 0.80))
                        self.desktop.nudge()
                        self.wait(0.18)
                        early = self.desktop.capture()
                    road = preview_road(before, early, edges=edges)
                    fresh = None
                    if road:
                        self.wait(0.09)
                        fresh = preview_road(before, self.desktop.capture(), edges=edges)
                    if edges:
                        self.note(
                            f"Lane preview | {len(road[2]) if road else 0} cells | repeat {len(fresh[2]) if fresh else 0}"
                        )
                        self.desktop.aim(site)
                        self.desktop.nudge()
                    if road and fresh and len(fresh[2] & road[2]) >= 0.8 * max(len(fresh[2]), len(road[2])):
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
                        self.wait(0.085)
                        early = self.desktop.capture()
                hill = self.visual_mode and self.units[slot].terrain == "hill"
                if (
                    self.visual_mode
                    and attempt == 0
                    and (hill or (not self.platforms.get(slot) and self.units[slot].terrain != "ground"))
                ):
                    pads = highlighted_sites(before, early)
                    if hill:
                        pads = self.stable_hills(before, pads)
                    if self.level == "Heaven's Stadium Climb":
                        pads = [p for p in pads if 175 <= p[0] * 800 <= 580 and 145 <= p[1] * 600 <= 435]
                    self.platforms[slot] = pads
                    if hill:
                        candidates = set(pads) - self.used - self.rejected[slot]
                        site = self.next_site(slot, excluded)
                        if site is None:
                            self.unverified[slot].clear()
                            self.note(f"Slot {slot} | no clear green hill. Withholding placement")
                            # Two searches already compare several fresh
                            # views. A full roof should not block the next
                            # unit or its upgrades for twelve identical tries.
                            if self.placement_stalls[slot] >= 2 and (
                                self.used or len(self.remaining_slots()) > 1
                            ):
                                raise NoPlacementSite("Recheck green hills on the next pass")
                            return None
                        self.note(
                            f"Slot {slot} | targeting green hill at {round(site[0] * 800)}, {round(site[1] * 600)}"
                        )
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
                clustered = self.rotation_slot(slot) and self.placed[slot] > 0
                if (
                    attempt == 0
                    and self.visual_mode
                    and not hill
                    and (not self.units[slot].support or clustered)
                    and isinstance(early, Image.Image)
                    and (
                        farm
                        or (
                            self.level != "Heaven's Stadium Climb"
                            and self.placement_stalls[slot] >= (2 if self.placed[slot] else 4)
                        )
                    )
                ):
                    from aa_cli.vision.preview import neighboring_sites

                    neighbors = neighboring_sites(
                        before,
                        early,
                        self.manager.towers,
                        slot,
                        excluded | self.rejected[slot] | self.crowded_sites,
                        site,
                    )
                    neighbors = sites.preview_sites(self, slot, neighbors)
                    if neighbors:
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
                if (
                    self.visual_mode
                    and attempt < 4
                    and site not in red
                    and pink_range(early, site)
                    and pink_range(self.desktop.capture(), site)
                ):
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
        except PreviewInterrupted:
            raise
        except HudPending:
            self.defer_site(slot, site)
            raise
        finally:
            self.preview_base = None

    def defer_site(self, slot, site):
        """Remember an inconclusive site without treating it as an occupied position."""
        if site is None:
            return
        recent = self.unverified[slot]
        if site not in recent:
            recent.append(site)
        # place() starts a fresh pass when every candidate is exhausted.
        # Forgetting the sixth miss created loops inside crowded clusters.

    def verify_or_record(self, slot, site, panel=False):
        """Require a follow-up counter in visual play even when a panel appears."""
        if self.visual_mode:
            # Re-selecting the card gives an independent counter reading.
            # This applies to economy units and supports as well as damage.
            if panel:
                self.close_panel()
            self.defer_site(slot, site)
            return
        self.record_tower(slot, site)

    def rebuild_coverage(self):
        """Recount the lane when a caster disappears or a late title changes a role.

        The reachable cells of two defenders can overlap. Removing one
        defender must not erase cells that another one still protects.
        """
        if self.coverage is not None:
            self.coverage.covered.clear()
            for tower in self.manager.towers:
                if self.units.get(tower.slot, Unit()).covers_lane:
                    self.coverage.confirm(tower.point)

    def record_tower(self, slot, site, *, proof=None):
        """Commit one confirmed copy and share its position with upgrade and ability logic."""
        if self.recording is not None:
            self.recording.remember(
                f"slot-{slot}-placed-{min(6, self.placed[slot] + 1)}",
                proof if proof is not None else self.frame,
                point=site,
                counter=self.card_counts.get(slot),
            )
        self.pending_attempt = None
        self.unresolved_click = None
        self.uncounted_slots.discard(slot)
        self.uncounted_sites.pop(slot, None)
        # Only this confirmation step reserves the location. Adding a point when the mouse
        # went down would leave phantom towers after rejected placements.
        self.used.add(site)
        self.crowded_sites.discard(site)
        self.site_misses.pop(slot, None)
        if self.rotation_slot(slot):
            # The next copy has a smaller area in mutual range.
            self.extra_sites.pop(slot, None)
        if self.ritual_site and self.ritual_site[0] == slot:
            self.ritual_site = None
        # Confirmed copies already live in used. Counting them as misses
        # would widen the search just because four placements succeeded.
        if site in self.unverified[slot]:
            self.unverified[slot].remove(site)
        if (
            self.visual_mode
            and self.coverage is None
            and self.path_info.get("source") == "Placement previews near player"
        ):
            # A sparse fallback grid can run out of neighbors quickly.
            # Extend only this grid. Mapped playfields use ranked lane edges.
            added = sites.extend_around(self.sites, site, radii=(38,), angle_step=45, gap=18)
            self.hills.extend(added)
        self.mark_setup("First placement")
        if self.coverage and self.units.get(slot, Unit()).covers_lane:
            self.coverage.confirm(site)
        self.placed[slot] += 1
        self.placement_stalls[slot] = 0
        self.slot_retry_at.pop(slot, None)
        tower = Tower(slot, site)
        self.manager.towers.append(tower)
        if self.visual_mode and not self.placements_only:
            explosion.request(tower, self.units.get(slot, Unit()).name)
        if not self.recovering and not self.uncounted_slots:
            self.recovery_stats.close(self, "Resumed")
        self.note(f"Slot {slot} | confirmed tower position {site}")
        if self.rotation_slot(slot):
            if self.placed[slot] == 1:
                # Seed nearby terrain probes even on sparse lane maps.
                sites.extend_around(self.sites, site, radii=(32, 54, 78, 102), angle_step=30, gap=14)
            if self.placed[slot] == 4:
                self.commander_targets.add(slot)
            if not self.placements_only:
                self.manager.schedule.register(self.manager.towers, self.units, note=self.note)
        self.note(f"Slot {slot} | {self.placed[slot]} placements seen")

    def _confirm_increase(self, slot, count, frame):
        """Credit one pending press only when the same card rises by exactly one copy."""
        last = self.unresolved_click
        if not last or last[0] != slot or count != (last[2][0] + 1, last[2][1]):
            return False
        self.reconcile_click(slot, count, proof=frame)
        return True

    def reconcile_click(self, slot, count, *, proof=None):
        """Only a single intervening world click can own a counter increase."""
        outstanding = self.unresolved_click
        if count is None:
            return
        self.retry_receipts.discard(slot)
        self.uncounted_slots.discard(slot)
        self.uncounted_sites.pop(slot, None)
        self.unresolved_click = None
        self.card_counts[slot] = count
        check = self.terrain_checks.pop(slot, None)
        if (
            check
            and check[0] == outstanding
            and count == outstanding[2]
            and card_key(self.units.get(slot)) == check[1]
        ):
            x, y = reference_pixel(outstanding[1])
            if 0 <= x < SIZE[0] and 0 <= y < SIZE[1]:
                self.refused_sites.add((check[1], x, y))
        if not outstanding or outstanding[0] != slot:
            return
        _, point, old = outstanding
        if count == old and point in self.unverified[slot]:
            self.crowded_sites.add(point)
            self.site_misses[slot][point] += 1
            if self.placement_stalls[slot] >= 3:
                self.note(
                    f"Slot {slot} | no counter change at {round(point[0] * 800)}, {round(point[1] * 600)} | {count[0]}/{count[1]}"
                )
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
            self.refusal(slot, site, response.feedback, delivered=True)
            self.wait(0.18)
            return

        if (
            self.visual_mode
            and self.click_count
            and self.unresolved_click
            and not response.panel
            and not response.placement_hint
            and response.cash is None
        ):
            # A clean response with a known baseline needs a counter,
            # not another scan for effects and summons. The next turn
            # handles late messages before selecting the same card.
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
                self.refusal(slot, site, after.feedback, delivered=True)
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
            self.refusal(slot, site, feedback, delivered=True)
        else:
            self.defer_site(slot, site)
            self.note(f"Slot {slot} | no clear response. Trying another site")
        self.wait(0.22)

    def jump_due(self, obs):
        """Arm only on a finished field. Pending deployments and support chains own input."""
        if (
            self.phase != "abilities"
            or self.result_confirmed
            or self.loss_sent
            or self.pending_ritual
            or self.uncounted_slots
            or self.held_clicks
            or not self.deployed()
            or any(not tower.maxed for tower in self.manager.towers)
            or self.manager.schedule.pending
            or obs.panel
            or obs.placement_hint
            or obs.feedback
            or self.pending_attempt
            or self.unresolved_click
        ):
            self.next_idle_jump = None
            return False
        return idle_jump(self, lambda frame: can_jump(frame, self.reader))

    def _yield_placement(self, obs, slot):
        """Give an open panel, timed ability or mode action this turn of the mouse.

        True asks the caller to start over with a fresh screenshot. The old
        observation may already be stale after processing the interruption.
        """
        if self.visual_mode and not self.attempts[slot] and not obs.panel and not obs.placement_hint:
            self.refresh_priority_unit(slot, self.frame)
        if obs.panel:
            # An upgrade UI opened by the game may cover the next site.
            self.close_panel()
            return True
        if not obs.placement_hint and self.manager.schedule.service(self):
            return True
        # A crowded placement can occupy the mouse for over four seconds.
        # Leave the panel closed until service is due, and keep reading votes.
        if (
            self.visual_mode
            and not obs.placement_hint
            and not self.unresolved_click
            and self.manager.schedule.upcoming(self, 5.0)
        ):
            self.wait(0.15)
            return True
        return explosion.service(self, obs) or self.try_hordes(obs)

    def try_hordes(self, obs):
        """Give a delayed Stadium switch one turn between placements or upgrades."""
        if (
            self.hordes
            and not self.hordes_checked
            and self.level == "Heaven's Stadium Climb"
            and self.stadium_floor
            and self.manager.towers
            and any(self.placed.values())
            and not obs.panel
            and not obs.placement_hint
            and not self.unresolved_click
            and active_time(self) >= self.next_horde_check
            and not self.manager.schedule.upcoming(self, 3.0)
        ):
            from aa_cli.modes.stadium import enable_hordes

            enable_hordes(self)
            return True
        return False

    def _await_feedback(self, obs, slot):
        """Wait out a stale notice or resolve a late response before selecting a new card."""
        last = self.pending_attempt
        if (
            self.visual_mode
            and obs.feedback in ("funds", "terrain")
            and last
            and last[0] == slot
            and self.unresolved_click
            and self.unresolved_click[:2] == last[:2]
            and self.clock() - last[2] <= 5
        ):
            # Some notices arrive after the preview closes. Attribute them
            # once to the actual map press, never to a newly hovered card.
            self.refusal(slot, last[1], obs.feedback, delivered=True)
            return True
        if self.visual_mode and self.clock() < self.funds_until:
            # Let a previous low-balance toast clear before a new press.
            self.wait(0.2)
            return True
        if self.visual_mode and self.funds_watch:
            watched, until, crop = self.funds_watch
            if slot == watched and self.clock() < until and not obs.feedback and not self.pending_attempt:
                # Compare only the gold digit mask. Animated scenery is irrelevant.
                if not balance_changed(crop, self.frame.crop(BALANCE_BOX)):
                    self.wait(0.35)
                    return True
            self.funds_watch = None
        if obs.feedback and obs.feedback != "funds":
            # A server response can arrive after the final receipt scan.
            # Only the most recently attempted card can own that message.
            if (
                self.visual_mode
                and obs.feedback == "cap"
                and last
                and last[0] == slot
                and self.clock() - last[2] <= 5
            ):
                self.refusal(slot, last[1], "cap")
                return True
            # Don't attribute an old cap banner to a new card.
            self.note(f"Slot {slot} | waiting for the previous message to clear")
            self.wait(0.19)
            return True
        return False

    def _extend_ground(self, slot):
        """Add candidate points to both the search list and the lane coverage model."""
        allowed = None
        if self.rotation_slot(slot) and self.placed[slot]:
            from .commander import fits_cluster

            group = [t.point for t in self.manager.towers if t.slot == slot]

            def allowed(point):
                """Only suggest ground that can reach every earlier support."""
                return all(fits_cluster(point, other) for other in group)

        extra = open_ground(self.frame, self.sites, self.used, allowed=allowed)
        self.sites.extend(extra)
        if self.coverage:
            self.coverage.extend(extra)
        return extra

    def _starting_site(self, slot):
        """Try new ground first and allow previously uncertain points on a second pass."""
        if self.visual_mode and self.units[slot].terrain == "hill":
            # This is only a hover. The old position near the bottom let
            # Place / Rotate / Cancel cover the selected card's fraction.
            # Wait for two fresh views of green before choosing a real site.
            return (0.75, 0.32)
        if (
            self.visual_mode
            and slot not in self.extra_sites
            and self.units[slot].terrain != "hill"
            and (
                len(self.unverified[slot]) >= 4
                or self.placement_stalls[slot] >= 5
                or (self.rotation_slot(slot) and len(self.site_misses[slot]) >= 3)
            )
        ):
            extra = self._extend_ground(slot)
            self.extra_sites[slot] = extra
            self.note(f"Slot {slot} | checking {len(extra)} more open ground sites")
        site = self.next_site(slot, set(self.unverified[slot]))
        if site is None:
            self.unverified[slot].clear()
            site = self.next_site(slot)
        return site

    def _summer_vote_visible(self, frame):
        """A ballot can appear between choosing a slot and clicking the map."""
        if self.level != "Summer Hunt":
            return False
        from aa_cli.modes.summer import prompt

        return prompt(frame, self.reader)

    def _begin_attempt(self, slot, card):
        """Count an attempt and refresh the unit or terrain after repeated failures."""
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
            self.wait(0.5)
            return False
        if not self.visual_mode and self.placement_stalls[slot] >= 40:
            raise ValueError(
                f"Slot {slot}: placement stalled after refreshing candidates. "
                "Stopping without sending further world clicks."
            )
        self.note(f"Trying slot {slot} | attempt {self.attempts[slot]} | placed {self.placed[slot]}")
        self.preview_count = None
        return True

    def _select_card(self, slot, card):
        """Select one hotbar card. A failed hover check leaves the map untouched."""
        if self.visual_mode and hasattr(type(self.desktop), "confirmed_click"):

            def can_select(fresh):
                """Recheck the hotbar and field after hovering, before selecting a card."""
                self.check_match_end(fresh)
                if self._summer_vote_visible(fresh):
                    return False
                return not blackout(fresh) and not panel_visible(fresh)

            if not self.desktop.confirmed_click((card.x, card.y), can_select, settle=0.018):
                self.placement_stalls[slot] -= 1
                return False
        else:
            self.desktop.click((card.x, card.y))
        return True

    def _interrupt_placement(self, slot, prior_attempt):
        """Undo the unsent preview without undoing a receipt confirmed during it."""
        # record_tower clears the pending press and resets this slot's
        # misses. Restoring that press could give it a second late response.
        if self.pending_attempt is not None:
            self.pending_attempt = prior_attempt
        self.placement_stalls[slot] = max(0, self.placement_stalls[slot] - 1)

    def _commit_preview(self, slot, card, site, before_select, selected, prior_attempt):
        """Recheck the exact preview, then request one map press and look for a receipt.

        The device calls still_clear with the image taken after moving the
        pointer. It must approve that image before the mouse button goes down.
        A delivered click alone does not count as a placed tower.
        """
        # A Stadium horde arrow can cover the fraction during the final
        # hover. Reuse the reading made by check_counter on this preview.
        # _begin_attempt clears it even when the same slot is selected twice.
        count = self.preview_count[1] if self.preview_count and self.preview_count[0] == slot else None
        rotating = self.rotation_slot(slot)
        regroup = False

        def support_site_clear():
            """Use the same spacing rule as the planner, with every copy confirmed so far."""
            nonlocal regroup
            valid, group = sites.group_sites(self, slot, self.units[slot], [site])
            regroup = len(group) >= 4 or not valid
            return not regroup

        if hasattr(type(self.desktop), "confirmed_click"):
            ballot_open = False

            def still_clear(f):
                """Revalidate the preview, location and counter before committing the map
                click.
                """
                nonlocal count, ballot_open
                self.check_match_end(f)
                if self._summer_vote_visible(f):
                    ballot_open = True
                    return False
                if (
                    self.visual_mode
                    and self.units[slot].terrain == "hill"
                    and site not in self.platforms.get(slot, ())
                ):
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
                    if pose is not None and not close_view(before_select, f, pose):
                        return False
                if moved(self.reference, f) and not self.preview_stable(before_select, f):
                    return False
                if self.visual_mode:
                    # Unreadable red ink withholds a world click. Only
                    # two readable fractions can actually advance a slot.
                    if red_counter(f, slot) and not red_counter(before_select, slot):
                        return False
                    reading = selection_count(f, self.reader, slot)
                    # The server can confirm copy one as the mouse moves
                    # toward copy two. Hand off without sending that press.
                    if (
                        reading
                        and self.unresolved_click
                        and key(self.units[slot].name) in explosion.TITLES
                        and self._confirm_increase(slot, reading, f)
                    ):
                        return False
                    if slot in self.retry_receipts:
                        # After a long interruption an old fraction is no
                        # longer enough. Read it under the cursor. A late
                        # increase belongs to the previous site, never this one.
                        last = self.unresolved_click
                        if not reading or not last or last[0] != slot:
                            return False
                        old = last[2]
                        if reading != old:
                            self._confirm_increase(slot, reading, f)
                            return False
                        if count != reading:
                            return False
                    limit = self.plan.copy_limit(slot, self.units)
                    if limit and (not (reading or count) or (reading or count)[0] >= limit):
                        return False
                    if rotating:
                        # The fourth copy and a full card still need the two reads
                        # in check_counter. Never authorize a fifth world press.
                        if not reading or reading[0] >= 4 or reading[0] == reading[1]:
                            return False
                        # A late receipt changes the cluster even if the site was
                        # clear when we selected this card. Credit the old press
                        # before deciding whether the new point can still fit.
                        self._confirm_increase(slot, reading, f)
                        if not support_site_clear():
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

            try:
                sent = self.desktop.confirmed_click(site, still_clear)
            except PressRejected as error:
                self._interrupt_placement(slot, prior_attempt)
                raise PlacementBlocked(str(error)) from error
            except WindowChanged as change:
                if change.press_sent:
                    self._remember_press(slot, site, count, before_select)
                else:
                    self._interrupt_placement(slot, prior_attempt)
                raise
            if not sent:
                self.desktop.deselect()
                if ballot_open:
                    self._interrupt_placement(slot, prior_attempt)
                    # Let the next field read service the vote on a clean image.
                    raise BallotInterrupted("Summer vote appeared before the placement click")
                if regroup:
                    # No map press was sent. The next pass ranks fresh neighbors
                    # without marking this point as a failed terrain attempt.
                    self.note(f"Slot {slot} | support group changed. Choosing a new site")
                    return
                if explosion.just_placed(self):
                    return
                self.defer_site(slot, site)
                self.note(f"Slot {slot} preview changed before the click. Rechecking")
                return
        else:
            if rotating and not support_site_clear():
                self.desktop.deselect()
                return
            self.desktop.click(site)
        if self.visual_mode:
            self._remember_press(slot, site, count, before_select)
        self.confirm_attempt(slot, card, site, before_select, selected)

    def _remember_press(self, slot, site, count, before=None):
        """Remember the pre-click counter while the server processes this placement."""
        # A horde marker may hide the fraction for the whole preview.
        # Carry a confirmed baseline across exactly one world press.
        # A second blind press would make the location ambiguous.
        if (
            not count
            and not self.unresolved_click
            and (self.level == "Heaven's Stadium Climb" or self.card_counts.get(slot, (0, 0))[1] == 1)
        ):
            known = self.card_counts.get(slot)
            if known and self.placed[slot] == known[0] < known[1]:
                count = known
        if not count:
            # Preserve exactly one possible owner. Two blind purchases cannot
            # be disambiguated later, even if the fraction eventually rises.
            known = self.card_counts.get(slot)
            if slot in self.uncounted_slots or self.unresolved_click or slot in self.held_clicks:
                self.uncounted_sites.pop(slot, None)
            elif known and known[0] == self.placed[slot] < known[1]:
                self.uncounted_sites[slot] = (site, known, None)
            elif not known and self.launched_match and before is not None:
                self.uncounted_sites[slot] = (site, None, before)
        self.reconcile_click(slot, count)
        if self.ritual_site and self.ritual_site[0] == slot:
            self.ritual_site = None
        # Only a delivered world press can own a future increase.
        # An old funds toast or interrupted receipt scan must not
        # erase the baseline before the next selection is readable.
        self.unresolved_click = (slot, site, count) if count else None
        self.click_count = count
        # Red reranking can change the target after card selection.
        self.pending_attempt = (slot, site, self.clock())
        if not count:
            # A deferred slot can outlive pending_attempt. Without a baseline
            # the recovery loop must not start a fresh search over this press.
            self.uncounted_slots.add(slot)

    def place(self, *, rounds=180):
        """Use one fresh observation per turn, for at most the requested number of rounds.

        A turn can end before either click. A card click starts a preview.
        A separate map click requests a unit. Only a later observation can
        confirm a copy. Returning to the top after interruptions keeps
        an old target out of a new vote or results screen.
        """
        idle = 0
        for _ in range(rounds):
            if self.placement_pass_done():
                return f"Finished placement search | confirmed {sum(self.placed.values())} placements"
            obs = self.observe()
            cards = dict(self.cards(obs))
            if self.visual_mode and not self.placed and pair(self.frame):
                self.wait(0.15)
                continue
            remaining = self.remaining_slots()
            if not remaining:
                if not self.placement_retries:
                    break
                # No confirmed towers yet, or a placements-only session.
                # Continue observing votes and results between retries.
                if (
                    self.control.stall_limit is not None
                    and self.visual_mode
                    and all(self.empty_passes[s] >= 3 for s in self.placement_retries)
                ):
                    raise PlacementBlocked("Three placement passes without a confirmed tower.")
                slot = min(self.placement_retries, key=self.placement_retries.get)
                if self.clock() < self.placement_retries[slot]:
                    self.wait(0.4)
                    continue
                self.reopen_slot(slot)
                continue
            slot = remaining[0]
            card = cards[slot]
            if self._yield_placement(obs, slot):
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
            if self._await_feedback(obs, slot):
                continue
            if (
                self.visual_mode
                and slot in self.deferred
                and slot not in self.tooltip_checked
                and not obs.placement_hint
                and not self.unresolved_click
            ):
                # A saved hill rule cannot match an unreadable hotbar.
                # Resolve this slot before choosing its first site, then
                # recheck the field, votes and priority on a clean image.
                self.inspect_card(slot, card, quick=True)
                self.tooltip_checked.add(slot)
                continue
            if slot in self.deferred and (
                not self.visual_mode or (self.attempts[slot] and self.rejected[slot])
            ):
                self.inspect_card(slot, card)
                continue
            if self.visual_mode and self.placement_stalls[slot] >= (
                8 if slot in currency_slots(self.units) else 12
            ):
                self.postpone_placement(slot)
                continue
            try:
                site = self._starting_site(slot)
            except NoPlacementSite:
                if not self.visual_mode:
                    raise
                self._extend_ground(slot)
                self.postpone_placement(slot)
                continue

            if not self._begin_attempt(slot, card):
                continue
            # Keep the image from before the hotbar press. Its terrain is the
            # baseline for finding changes caused by the translucent preview.
            before_select = self.frame
            try:
                if not self._select_card(slot, card):
                    continue
            except PressRejected as error:
                raise PlacementBlocked(str(error)) from error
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
            except (PreviewInterrupted, WindowChanged):
                self._interrupt_placement(slot, prior_attempt)
                raise
            except ValueError:
                self.desktop.deselect()
                raise
            if choice == "remapped":
                return
            if not choice:
                if explosion.just_placed(self):
                    self.desktop.deselect()
                    self.wait(0.10)
                    continue
                if (
                    self.visual_mode
                    and slot not in self.capped
                    and self.units[slot].terrain != "hill"
                    and not self.rotation_slot(slot)
                    and self.clock() >= self.funds_until
                ):
                    self.crowded_sites.add(site)
                self.desktop.deselect()
                self.wait(0.32 if slot not in self.capped else 0.12)
                continue
            site, selected = choice
            if (
                self.manager.schedule.upcoming(self)
                or self.check_counter(slot, site, before_select, self.frame)
                or site in self.used
            ):
                self.desktop.deselect()
                continue
            self._commit_preview(slot, card, site, before_select, selected, prior_attempt)
        return "Placement observation budget reached"
