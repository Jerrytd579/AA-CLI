"""Choose and verify unit placements on a Run.

Follow place() first. It picks a slot and a site, inspects the translucent
placement preview, then asks for a guarded click. confirm_attempt() looks
for the result. Only confirmed copies become towers for the upgrade loop.
When proof arrives late, reconcile_click() checks the previous attempt
before another click can accidentally spend currency twice.
"""

from math import cos, dist, radians, sin

from PIL import Image

from aa_cli.config.fixed import SIZE, hotbar_center, normalized
from aa_cli.desktop.driver import WindowChanged
from aa_cli.gameplay.errors import BallotInterrupted, NoPlacementSite
from aa_cli.gameplay.squad import currency_slots
from aa_cli.navigation.spawn import panel_visible
from aa_cli.vision.ballot import pair
from aa_cli.vision.board import LaneCoverage, open_ground
from aa_cli.vision.field import HudPending, blackout, reported_limit
from aa_cli.vision.pose import close_view, terrain_pose
from aa_cli.vision.preview import blocked_sites, highlighted_sites, landmarks_match, pink_range
from aa_cli.vision.scene import balance_changed, moved, preview_changed, scene
from aa_cli.vision.signals import (
    cursor_controls,
    invitation,
    persistent_unit,
    red_counter,
    selection_count,
    tower_close_visible,
)

from .commander import MAX_SPAN, distance
from .squad import Tower, Unit, terrain_restriction

# Changes in this strip of gold digits indicate that income may have arrived.
BALANCE_BOX = (365, 489, 436, 508)


class PlacementMixin:
    """Methods of Run for choosing a slot and proving one placement at a time."""

    def cards(self, obs):
        """Pair each verified hotbar entry with its one-based slot, preserving any empty gaps."""
        if len(obs.cards) != len(self.initial) or any(
            abs(a.x - b.x) > 0.016 or abs(a.y - b.y) > 0.025 or a.cost != b.cost
            for a, b in zip(obs.cards, self.initial)
        ):
            raise ValueError("Hotbar readings changed. Check the screenshot before another run.")
        return ((c.slot or index, c) for index, c in enumerate(obs.cards, 1))

    def remaining_slots(self):
        """Return the outstanding plan entries that are eligible on this pass."""
        slots = {c.slot or i for i, c in enumerate(self.initial, 1)}
        if slots and self.plan.placement and slots.isdisjoint(dict(self.plan.placement)):
            raise ValueError("No detected hotbar slots match plan place.")
        pending = self.plan.pending(
            slots, self.capped | self.commander_targets | self.planned_done, self.placed
        )
        if (
            self.level == "Heaven's Stadium Climb"
            and not self.plan.placement
            and self.visual_mode
            and any(not self.rotation_slot(s) for s in self.capped)
        ):
            # Start the buff clock while the rest of the team deploys.
            # Keep the current slot until its last click has a receipt.
            active = self.unresolved_click[0] if self.unresolved_click else None
            # Establish coverage before committing to four support placements.
            income = currency_slots(self.units)

            def priority(s):
                """Keep a pending click with its slot and favor initial damage coverage in
                Stadium.
                """
                first = not self.placed[s] and s not in income and not self.units.get(s, Unit()).support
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
            and bool(self.manager.towers)
            and not self.placements_only
            and not self.remaining_slots()
        )

    def postpone_placement(self, slot, delay=12):
        """Save unfinished evidence and schedule a later retry for a blocked slot."""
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
        """Put a deferred slot back into consideration for a placement turn."""
        del self.placement_retries[slot]
        self.unresolved_click = self.held_clicks.pop(slot, None)
        self.note(f"Slot {slot} | checking the counter and nearby ground again")

    def retry_placement(self):
        """Take a short placement turn between upgrades and after Max."""
        slot = min(self.placement_retries, key=self.placement_retries.get, default=None)
        if (
            slot is None
            or self.clock() < self.placement_retries[slot]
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
        finally:
            self.phase = prior
        if slot in self.remaining_slots():
            self.postpone_placement(slot, 3 if self.placed[slot] > count else 12)
        return True

    def rotation_slot(self, slot):
        """Check whether this card needs a coordinated group of support units."""
        return self.visual_mode and bool(self.units.get(slot, Unit()).rotation)

    def next_site(self, slot, blocked=frozenset()):
        """Rank usable sites by terrain, road coverage, overlap and nearby allies."""
        unit = self.units.get(slot, Unit())
        rejected = self.rejected[slot]
        # Hill-only units need a platform from the placement highlight. A useful patch of
        # ordinary ground beside the road cannot satisfy that requirement.
        if self.visual_mode and unit.terrain == "hill":
            pads = [
                p
                for p in self.platforms.get(slot, ())
                if p not in self.used
                and p not in rejected
                and p not in blocked
                and all(distance(p, q) >= 22 for q in self.used)
            ]
            if not pads:
                return None
            if self.level == "Heaven's Stadium Climb":
                from aa_cli.modes.stadium import defend_center

                return defend_center(pads, self.manager.towers)
            if self.coverage:
                return self.coverage.best(pads)
            return min(pads, key=lambda p: min((distance(p, q) for q in self.used), default=0))
        if self.level == "Heaven's Stadium Climb" and not unit.support:
            from aa_cli.modes.stadium import defend_center

            pads = [
                p
                for p in self.platforms.get(slot, ())
                if p not in self.used
                and p not in rejected
                and p not in blocked
                and 175 <= p[0] * 800 <= 580
                and 145 <= p[1] * 600 <= 435
                and all(distance(p, q) >= 22 for q in self.used)
            ]
            if pads:
                return defend_center(pads, self.manager.towers)
        if (
            self.visual_mode
            and self.placement_stalls[slot] >= 5
            and not self.rotation_slot(slot)
            and not unit.support
        ):
            # A silent preview failure must not keep selecting the same
            # highest-ranked cluster. Explore distinct terrain candidates.
            # Spread probes across previously unexplored open patches.
            fresh = [
                p
                for p in self.extra_sites.get(slot, ())
                if p not in blocked
                and p not in rejected
                and p not in self.used
                and p not in self.crowded_sites
                and all(distance(p, q) >= 28 for q in self.used)
            ]
            if self.coverage:
                fresh = self.coverage.near_lane(fresh)
            if fresh:
                tried = set(blocked) | rejected | self.crowded_sites
                if tried:
                    return max(fresh, key=lambda p: min(85, min(distance(p, q) for q in tried)))
                return fresh[(self.placement_stalls[slot] - 5) % len(fresh)]
            pool = list(dict.fromkeys(self.sites + (self.hills if unit.terrain == "unknown" else [])))
            pool = [p for p in pool if p not in self.used and p not in rejected and p not in blocked]
            if self.coverage:
                pool = self.coverage.near_lane(pool)
            if pool:

                def separation_from_towers(p):
                    """Measure available space around a possible extra placement."""
                    return min((distance(p, t.point) for t in self.manager.towers), default=110)

                pool.sort(key=lambda p: (p in self.crowded_sites, separation_from_towers(p) < 30))
                # Visit the whole pool before revisiting the first site.
                return pool[(self.placement_stalls[slot] - 5) % len(pool)]
        # Silent preview failures do not populate rejected. Alternate terrain
        # probes for unknown units after repeated failures as well.
        probe_hills = (
            self.visual_mode
            and unit.terrain == "unknown"
            and self.placement_stalls[slot] >= 5
            and (self.placement_stalls[slot] // 5) % 2 == 1
        )
        use_hills = (
            unit.terrain == "hill" or probe_hills or (unit.terrain == "unknown" and len(rejected) % 2)
        )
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
            """Measure between normalized sites using the reference image proportions."""
            return dist((p[0] * 800, p[1] * 600), (q[0] * 800, q[1] * 600))

        if self.visual_mode and self.used:
            spaced = [p for p in candidates if all(separation(p, q) >= 22 for q in self.used)]
            candidates = spaced or candidates
            # Repeated silent misses at the same point on different cards
            # waste a placement attempt. Prefer other valid neighbors.
            candidates = [p for p in candidates if p not in self.crowded_sites] or candidates
            if self.placement_stalls[slot] >= 2 and self.crowded_sites:
                # A neighboring grid cell may still lie on the same blocked footprint.
                clear = [p for p in candidates if all(separation(p, q) >= 20 for q in self.crowded_sites)]
                candidates = clear or candidates
        if self.visual_mode and self.rotation_slot(slot):
            from .commander import cluster_options

            candidates = cluster_options(candidates, 3 - self.placed[slot])
            # The selected-unit chevron appears above the unit. Keep it
            # clear of the fixed ability switch where the cluster permits.
            clear = [p for p in candidates if not (276 <= 800 * p[0] <= 363 and 248 <= 600 * p[1] <= 312)]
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
            return min(
                candidates,
                key=lambda p: (max(distance(p, q) for q in points), sum(distance(p, q) for q in points)),
            )
        if unit.rotation == "magic" and self.manager.towers:
            income = currency_slots(self.units)
            damage = [
                t.point
                for t in self.manager.towers
                if t.slot not in income and not self.units[t.slot].support
            ]
            if damage:
                # Anchor on the damage group before considering highlighted
                # terrain, which can be on the opposite side of the map.
                return min(
                    candidates,
                    key=lambda p: (
                        sum(min(distance(p, q), MAX_SPAN) for q in damage),
                        min(distance(p, q) for q in damage),
                    ),
                )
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
                    key=lambda p: (
                        max(separation(p, q) for q in allies),
                        sum(separation(p, q) for q in allies),
                    ),
                )
        if self.visual_mode and self.manager.towers:
            # Points are normalized to 800 x 600. Preserve terrain, preview
            # exclusions and lane coverage while growing from proven sites.
            def neighbors(p):
                """Count nearby copies of this unit first, then all nearby allies."""
                close = [t for t in self.manager.towers if separation(p, t.point) <= 76]
                return sum(t.slot == slot for t in close), len(close)

            scores = {p: neighbors(p) for p in candidates}
            best = max(scores.values())
            if best[1]:
                candidates = [p for p in candidates if scores[p] == best]

                def nearest(p):
                    """Find the distance to the closest confirmed tower for a clustering tie."""
                    return min(separation(p, t.point) for t in self.manager.towers)

                radius = min(map(nearest, candidates)) + 14
                candidates = sorted((p for p in candidates if nearest(p) <= radius), key=nearest)
        return self.coverage.best(candidates) if self.coverage and not unit.support else candidates[0]

    def refusal(self, slot, site, feedback, *, counter_limit=None):
        """Distinguish a full slot, unsuitable ground and a temporary lack of currency."""
        if self.recording is not None:
            self.recording.remember(
                f"slot-{slot}-{feedback}",
                self.frame,
                point=site,
                counter=self.card_counts.get(slot) if counter_limit else None,
            )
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
            if self.visual_mode and getattr(self.frame, "size", None) == SIZE:
                self.funds_watch = (slot, self.clock() + 7, self.frame.crop(BALANCE_BOX))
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
            x, _ = hotbar_center(slot)
            box = (x - 18, 506, x + 19, 524)
            if (
                before.crop(box).tobytes() == frame.crop(box).tobytes()
                or selection_count(before, self.reader, slot) == count
            ):
                return False
        limit = dict(self.plan.placement).get(slot)
        if limit and limit <= count[0] < count[1]:
            self.wait(0.08)
            fresh = self.desktop.capture()
            if selection_count(fresh, self.reader, slot) == count:
                self.reconcile_click(slot, count, proof=fresh)
                self.planned_done.add(slot)
                self.note(f"Slot {slot} | requested {limit} reached")
            return True
        if rotating and 4 <= count[0] < count[1]:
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
            self.reconcile_click(slot, count, proof=fresh)
            self.commander_targets.add(slot)
            self.note(
                f"{self.units[slot].name} target reached | {count[0]}/{count[1]} | {self.placed[slot]} positions confirmed"
            )
            return True
        if count[0] != count[1]:
            if self.preview_base is not None:
                self.preview_count = (slot, count)
            # An early capture may still display the previous count. It
            # cannot discard the only outstanding location while the ghost
            # animates. Consume unchanged readings only at the next click.
            last = self.unresolved_click
            if last and last[0] == slot and count[0] < count[1] and count == (last[2][0] + 1, last[2][1]):
                self.reconcile_click(slot, count, proof=frame)
            elif (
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
        self.reconcile_click(slot, count)
        self.note(f"Slot {slot} | confirmed counter {count[0]}/{count[1]} twice")
        self.refusal(slot, site, "cap", counter_limit=count[1])
        return True

    def aim_preview(self, slot, card, site):
        """Rerank before committing. Never infer a cap, success or hill from tint."""
        before = self.frame
        candidates = set(self.sites + self.hills) - self.used - self.rejected[slot]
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
                        self.wait(0.10)
                        fresh = highlighted_sites(before, self.desktop.capture())
                        if not pads and fresh:
                            pads = fresh
                            self.wait(0.09)
                            fresh = highlighted_sites(before, self.desktop.capture())
                        pads = [p for p in fresh if any(distance(p, q) <= 16 for q in pads)]
                    if self.level == "Heaven's Stadium Climb":
                        pads = [p for p in pads if 175 <= p[0] * 800 <= 580 and 145 <= p[1] * 600 <= 435]
                    self.platforms[slot] = pads
                    if hill:
                        candidates = set(pads) - self.used - self.rejected[slot]
                        site = self.next_site(slot, excluded)
                        if site is None:
                            self.unverified[slot].clear()
                            self.note(f"Slot {slot} | no clear green hill. Withholding placement")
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
                if (
                    attempt == 0
                    and self.visual_mode
                    and not hill
                    and not self.units[slot].support
                    and isinstance(early, Image.Image)
                    and (
                        farm
                        or (self.placement_stalls[slot] >= 4 and self.level != "Heaven's Stadium Climb")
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
        except BallotInterrupted:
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
        # Only this confirmation step reserves the location. Adding a point when the mouse
        # went down would leave phantom towers after rejected placements.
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
                point = normalized((x, y))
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
        self.slot_retry_at.pop(slot, None)
        self.manager.towers.append(Tower(slot, site))
        self.note(f"Slot {slot} | confirmed tower position {site}")
        if self.rotation_slot(slot):
            if self.placed[slot] == 1:
                # Seed nearby terrain probes even on sparse lane maps.
                for radius in (32, 54, 78, 102):
                    for angle in range(0, 360, 30):
                        x = site[0] * 800 + radius * cos(radians(angle))
                        y = site[1] * 600 + radius * sin(radians(angle))
                        p = normalized((x, y))
                        if 165 < x < 635 and 153 < y < 425 and all(distance(p, q) > 14 for q in self.sites):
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
            self.refusal(slot, site, response.feedback)
            self.wait(0.18)
            return

        if (
            self.level == "Dungeon"
            and self.visual_mode
            and self.click_count
            and self.unresolved_click
            and not response.panel
            and not response.placement_hint
            and response.cash is None
        ):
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
        """Use a quiet gap in repeat play only when no pending input needs the cursor."""
        if (
            self.mode != "repeat"
            or self.next_repeat_jump is None
            or self.clock() < self.next_repeat_jump
            or obs.panel
            or obs.placement_hint
            or obs.feedback
            or self.pending_attempt
            or self.unresolved_click
            or self.manager.schedule.upcoming(self, 3)
        ):
            return False
        self.desktop.jump()
        self.next_repeat_jump = self.clock() + 600
        self.note("Repeat idle prevention - waiting for landing")
        self.wait(1.5)
        return True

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
        if (
            self.hordes
            and not self.hordes_checked
            and self.manager.towers
            and self.level == "Heaven's Stadium Climb"
            and not obs.placement_hint
            and not self.unresolved_click
        ):
            from aa_cli.modes.stadium import enable_hordes

            self.hordes_checked = True
            enable_hordes(self)
            return True
        return self.jump_due(obs)

    def _await_feedback(self, obs, slot):
        """Wait out a stale notice or resolve a late response before selecting a new card."""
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
            last = self.pending_attempt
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

    def _extend_ground(self):
        """Add candidate points to both the search list and the lane coverage model."""
        extra = open_ground(self.frame, self.sites, self.used)
        self.sites.extend(extra)
        if self.coverage:
            self.coverage.extend(extra)
        return extra

    def _starting_site(self, slot):
        """Try new ground first and allow previously uncertain points on a second pass."""
        if (
            self.visual_mode
            and slot not in self.extra_sites
            and self.units[slot].terrain != "hill"
            and (len(self.unverified[slot]) >= 4 or self.placement_stalls[slot] >= 5)
        ):
            extra = self._extend_ground()
            self.extra_sites[slot] = extra
            self.note(f"Slot {slot} | checking {len(extra)} more open ground sites")
        site = self.next_site(slot, set(self.unverified[slot]))
        if self.visual_mode and self.units[slot].terrain == "hill":
            # Hover away until selecting this slot reveals the green platforms.
            return (0.50, 0.74)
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
        """A vote took the mouse before placement. Keep the previous pending receipt."""
        self.pending_attempt = prior_attempt
        self.placement_stalls[slot] -= 1

    def _commit_preview(self, slot, card, site, before_select, selected, prior_attempt):
        """Recheck the exact preview, then request one map press and look for a receipt.

        The device calls still_clear with the image taken after moving the
        pointer. It must approve that image before the mouse button goes down.
        A delivered click alone does not count as a placed tower.
        """
        count = selection_count(self.frame, self.reader, slot) if self.visual_mode else None
        # A Stadium horde arrow can cover the fraction during the final
        # hover. Retain only this same selection's earlier visible count.
        if not count and self.preview_count and self.preview_count[0] == slot:
            count = self.preview_count[1]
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
                    self._interrupt_placement(slot, prior_attempt)
                    # Let the next field read service the vote on a clean image.
                    raise BallotInterrupted("Summer vote appeared before the placement click")
                self.defer_site(slot, site)
                self.note(f"Slot {slot} preview changed before the click. Rechecking")
                return
        else:
            self.desktop.click(site)
        if self.visual_mode:
            self._remember_press(slot, site, count)
        self.confirm_attempt(slot, card, site, before_select, selected)

    def _remember_press(self, slot, site, count):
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
        self.reconcile_click(slot, count)
        # Only a delivered world press can own a future increase.
        # An old funds toast or interrupted receipt scan must not
        # erase the baseline before the next selection is readable.
        self.unresolved_click = (slot, site, count) if count else None
        self.click_count = count
        # Red reranking can change the target after card selection.
        self.pending_attempt = (slot, site, self.clock())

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
                self._extend_ground()
                self.postpone_placement(slot)
                continue

            if not self._begin_attempt(slot, card):
                continue
            # Keep the image from before the hotbar press. Its terrain is the
            # baseline for finding changes caused by the translucent preview.
            before_select = self.frame
            if not self._select_card(slot, card):
                continue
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
                self._interrupt_placement(slot, prior_attempt)
                raise
            except WindowChanged:
                raise
            except ValueError:
                self.desktop.deselect()
                raise
            if choice == "remapped":
                return
            if not choice:
                if (
                    self.visual_mode
                    and slot not in self.capped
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
