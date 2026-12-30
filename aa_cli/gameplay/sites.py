"""Rank candidate positions before the placement loop moves the mouse.

All points are (x, y) fractions of the game area. Distances use the same
800 by 600 reference as the ability scheduler. The map and the unit preview
supply possibilities. Only the placement loop can confirm a new tower.

First remove unavailable points. Among the remaining choices, prefer safe
spacing and useful lane coverage. A preference may be relaxed when no better
site exists. Hard limits such as hill-only terrain must still hold.
"""

from math import cos, radians, sin

from aa_cli.config.fixed import MIN_TOWER_GAP, PIXEL_EPSILON, SIZE, normalized
from aa_cli.config.fixed import reference_distance as distance
from aa_cli.gameplay.commander import MAX_SPAN, cluster_options, fits_cluster
from aa_cli.gameplay.errors import NoPlacementSite
from aa_cli.gameplay.squad import currency_slots

# After this many misses the placement loop probes a different patch.
EXPLORE_AFTER = 5


def available(run, slot, points, blocked):
    """Leave candidates in map order, excluding occupied, refused and temporarily blocked sites."""
    rejected = run.rejected[slot]
    return [p for p in points if p not in run.used and p not in rejected and p not in blocked]


def spaced_points(candidates, obstacles, gap):
    """Keep sites at least the specified number of reference pixels from all obstacles."""
    minimum = gap - PIXEL_EPSILON
    return [p for p in candidates if all(distance(p, q) >= minimum for q in obstacles)]


def platform_site(run, slot, blocked, *, central_only=False):
    """Choose a highlighted pad for a hill unit or a central Stadium defender."""
    pads = available(run, slot, run.platforms.get(slot, ()), blocked)
    if central_only:
        # Stadium lanes converge at the base. A distant green patch is
        # less useful for a ground defender even when placement is legal.
        pads = [p for p in pads if 175 <= p[0] * SIZE[0] <= 580 and 145 <= p[1] * SIZE[1] <= 435]
    pads = spaced_points(pads, run.used, MIN_TOWER_GAP)
    if not pads:
        return None
    if run.level == "Heaven's Stadium Climb":
        from aa_cli.modes.stadium import defend_center

        return defend_center(pads, run.manager.towers)
    if run.coverage:
        return lane_choice(run, slot, pads)
    return min(pads, key=lambda p: min((distance(p, q) for q in run.used), default=0))


def explore_site(run, slot, unit, blocked):
    """Try a different patch after repeated clicks with no visible placement feedback."""
    index = run.placement_stalls[slot] - EXPLORE_AFTER
    extra = available(run, slot, run.extra_sites.get(slot, ()), blocked)
    fresh = spaced_points((p for p in extra if p not in run.crowded_sites), run.used, 28)
    if run.coverage:
        fresh = run.coverage.near_lane(fresh)
    if fresh:
        tried = set(blocked) | run.rejected[slot] | run.crowded_sites
        if tried:
            # Once a new patch is 85 pixels away, moving farther from earlier
            # attempts adds no advantage. Keep map order to break a tie.
            return max(fresh, key=lambda p: min(85, min(distance(p, q) for q in tried)))
        return fresh[index % len(fresh)]

    # A unit with unknown placement rules may accept either ground or a hill.
    # Remove duplicate coordinates without changing their order.
    points = run.sites + (run.hills if unit.terrain == "unknown" else [])
    pool = available(run, slot, dict.fromkeys(points), blocked)
    if run.coverage:
        pool = run.coverage.near_lane(pool)
    if not pool:
        return None

    def crowded(p):
        """Prefer points without a previous miss or a tower within 30 pixels."""
        return p in run.crowded_sites, any(distance(p, t.point) < 30 for t in run.manager.towers)

    pool.sort(key=crowded)
    return pool[index % len(pool)]


def terrain_sites(run, slot, unit):
    """Return the preferred terrain list and whether this attempt is probing hills."""
    # Some misses show no rejection banner. Alternate terrain every five
    # silent misses as well as after explicit refusals for an unknown unit.
    stalls = run.placement_stalls[slot]
    probe_hills = run.visual_mode and (stalls // EXPLORE_AFTER) % 2 == 1
    use_hills = unit.terrain == "hill" or (
        unit.terrain == "unknown" and (probe_hills or len(run.rejected[slot]) % 2 == 1)
    )
    primary = run.hills if use_hills and (run.hills or unit.terrain == "hill") else run.sites
    return primary, use_hills


def group_sites(run, slot, unit, candidates=None):
    """Keep each additional support in range of every earlier copy of the same slot."""
    group = [t.point for t in run.manager.towers if t.slot == slot]
    pool = run.sites if candidates is None else candidates
    points = [p for p in pool if all(fits_cluster(p, q) for q in group)]
    if not points and candidates is None:
        raise NoPlacementSite(f"No sites within the {unit.name} cluster")
    return points, group


def prefer_spacing(run, slot, candidates):
    """Prefer uncrowded sites and leave space for later support copies."""
    if run.visual_mode:
        if run.used:
            candidates = spaced_points(candidates, run.used, MIN_TOWER_GAP) or candidates
        candidates = [p for p in candidates if p not in run.crowded_sites] or candidates
        if run.placement_stalls[slot] >= 2 and run.crowded_sites:
            # A neighboring grid cell may still lie on the same blocked footprint.
            clear = spaced_points(candidates, run.crowded_sites, 20)
            candidates = clear or candidates
        # Once every usable gap has failed, spread retries over the least
        # tried locations. A temporary obstruction never bans a spot forever.
        misses = run.site_misses.get(slot)
        if misses and candidates:
            fewest = min(misses[p] for p in candidates)
            candidates = [p for p in candidates if misses[p] == fewest]
    if run.rotation_slot(slot):
        candidates = cluster_options(candidates, 3 - run.placed[slot])
        # Keep the selected-unit arrow clear of the ability switch where possible.
        clear = [
            p for p in candidates if not (276 <= SIZE[0] * p[0] <= 363 and 248 <= SIZE[1] * p[1] <= 312)
        ]
        candidates = clear or candidates
    return candidates


def preview_sites(run, slot, candidates):
    """Filter clear gaps around the red circles using the same map and team rules.

    The preview includes other players' circles. Keep support copies in
    mutual range and prefer a gap that still leaves room for the rest of
    the group. Damage units should stay near the lane. Farms can use free
    ground farther away when the team already occupies that strip.
    """
    unit = run.units[slot]
    if run.rotation_slot(slot):
        candidates, group = group_sites(run, slot, unit, candidates)
        if candidates and group:
            candidates = prefer_spacing(run, slot, candidates)
            first = closest_group(candidates, group)
            return [first, *(p for p in candidates if p != first)]
    elif run.coverage and unit.covers_lane and candidates:
        candidates = run.coverage.near_lane(candidates)
        # Among clear gaps beside occupied rings, favor the bend or
        # uncovered lane cells, just as we do on the original grid.
        first = lane_choice(run, slot, candidates)
        return [first, *(p for p in candidates if p != first)]
    return candidates


def closest_group(candidates, allies):
    """Minimize the distance to the farthest ally, then the total distance to all allies."""

    def score(p):
        """Compute each gap once and keep the original candidate order for equal scores."""
        gaps = [distance(p, q) for q in allies]
        return max(gaps), sum(gaps)

    return min(candidates, key=score)


def support_anchor(run, candidates):
    """Favor defenders when starting a group of four coordinated supports."""
    damage = [t.point for t in run.manager.towers if run.units[t.slot].covers_lane]
    if not damage:
        # The team may place its farms before its first damage unit.
        # Keep the future buff cluster near the lane in that case.
        return run.coverage.best(candidates) if run.coverage else None

    def score(p):
        """Cap each contribution at the buff span so a distant outlier has limited influence."""
        gaps = [distance(p, q) for q in damage]
        return sum(min(gap, MAX_SPAN) for gap in gaps), min(gaps)

    return min(candidates, key=score)


def near_towers(candidates, towers, slot):
    """Prefer same-slot neighbors, then other allies, then the closest group."""

    def neighbors(p):
        """Measure the point once against each placed copy for both counting and tie-breaking."""
        same = total = 0
        nearest = float("inf")
        for tower in towers:
            gap = distance(p, tower.point)
            nearest = min(nearest, gap)
            if gap <= 76 + PIXEL_EPSILON:
                same += tower.slot == slot
                total += 1
        return (same, total), nearest

    scores = {p: neighbors(p) for p in candidates}
    best = max(counts for counts, _ in scores.values())
    if not best[1]:
        return candidates
    tied = [p for p in candidates if scores[p][0] == best]
    # Preserve a narrow choice of equally good neighbors. The lane reader
    # can then favor cells that the existing towers do not cover yet.
    radius = min(scores[p][1] for p in tied) + 14 + PIXEL_EPSILON
    return sorted((p for p in tied if scores[p][1] <= radius), key=lambda p: scores[p][1])


def lane_choice(run, slot, candidates):
    """Apply memory only to the current legal shortlist, before the normal preview checks."""
    memory = getattr(run, "site_memory", None)
    if memory and run.visual_mode and run.placement_stalls[slot] <= 1:
        hints = memory.hints(run.level, run.coverage, run.units.get(slot))
        if hints:
            return run.coverage.best(candidates, hints=hints)
    return run.coverage.best(candidates)


def rank_site(run, slot, unit, candidates, *, use_hills, group):
    """Pick one eligible position, respecting support range before local preferences."""
    towers = run.manager.towers
    candidates = prefer_spacing(run, slot, candidates)
    if run.coverage and not unit.support:
        candidates = run.coverage.near_lane(candidates)
        # Give income units more room for individual selection without
        # moving out of the preferred lane band.
        if run.visual_mode and run.used and slot in currency_slots(run.units):
            clear = spaced_points(candidates, run.used, 38)
            candidates = clear or candidates
    if group:
        return closest_group(candidates, group)
    if unit.rotation:
        anchor = support_anchor(run, candidates)
        if anchor is not None:
            return anchor
    if unit.support and towers:
        allies = [t.point for t in towers if not run.units[t.slot].support]
        if allies:
            nearby = [p for p in candidates if any(distance(p, q) <= 145 + PIXEL_EPSILON for q in allies)]
            candidates = nearby or candidates
    if run.level == "Heaven's Stadium Climb" and not unit.support:
        from aa_cli.modes.stadium import defend_center

        return defend_center(candidates, towers)

    highlights = [p for p in run.platforms.get(slot, ()) if p in candidates]
    if highlights:
        candidates = highlights
    elif not use_hills and slot in run.extra_sites:
        allowed = set(candidates)
        choices = [p for p in run.extra_sites[slot] if p in allowed]
        candidates = choices[:6] or candidates
    if unit.support and towers:
        peers = [t.point for t in towers if run.units[t.slot].support == unit.support]
        return closest_group(candidates, peers or [t.point for t in towers])
    if run.visual_mode and towers:
        candidates = near_towers(candidates, towers, slot)
    return lane_choice(run, slot, candidates) if run.coverage and not unit.support else candidates[0]


def extend_around(points, center, *, radii, angle_step, gap):
    """Add rings of candidate sites around a confirmed copy and return only the new points."""
    old_size = len(points)
    for radius in radii:
        for angle in range(0, 360, angle_step):
            x = center[0] * SIZE[0] + radius * cos(radians(angle))
            y = center[1] * SIZE[1] + radius * sin(radians(angle))
            p = normalized((x, y))
            # Keep probes inside the visible field and out of the controls.
            # Check the list as it grows so the rings cannot duplicate each other.
            if 165 < x < 635 and 153 < y < 425 and all(distance(p, q) > gap for q in points):
                points.append(p)
    return points[old_size:]
