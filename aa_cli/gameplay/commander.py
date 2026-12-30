"""Coordinate the Auto switches for four copies of a support unit.

A support temporarily improves nearby allies. Auto is an on/off switch
that lets the game reuse an ability. Staggering when those switches turn
on spaces out the buffs. Each group measures every offset from its first
press on a monotonic clock. After all four are enabled the game handles
the later casts. There is no second worker competing for the mouse.
"""

import numpy as np

from aa_cli.config.fixed import MIN_TOWER_GAP, PIXEL_EPSILON, SIZE, normalized
from aa_cli.config.fixed import reference_distance as distance
from aa_cli.config.plan import Plan
from aa_cli.config.support import COMMANDER, ELFY, WINDSONG, seconds
from aa_cli.vision.text import key

# Keep the original public names for tools that inspect the default rotation.
ACTIVATION_OFFSETS = COMMANDER.offsets
WINDSONG_OFFSETS = WINDSONG.offsets
MAX_LATENESS = 1.0  # Keep the same press tolerance for every support.
PANEL_LEAD = 1.65  # Seconds reserved to select a tower before its switch is due.
MAX_SPAN = 110  # conservative diameter in the normalized 800 x 600 view
AUTO = normalized((305, 270))


def fits_cluster(a, b):
    """Check that two proposed supports have room and can still reach each other."""
    return MIN_TOWER_GAP - PIXEL_EPSILON <= distance(a, b) <= MAX_SPAN + PIXEL_EPSILON


def switch_order(group):
    """Minimize the longest handoff, including the one back to copy one.

    Placement order can leave the last support far from the first. There
    are just three distinct ways around four positions once rotations and
    reversed paths are ignored. Keep the same starter and break ties by
    total distance in reference pixels, then by the original order.
    """
    a, b, c, d = group

    def spans(order):
        """Compare the four consecutive distances without changing any tower."""
        legs = [distance(x.point, y.point) for x, y in zip(order, order[1:] + order[:1])]
        return max(legs), sum(legs)

    return min(((a, b, c, d), (a, b, d, c), (a, c, b, d)), key=spans)


def cluster_options(candidates, remaining):
    """Prefer anchors that leave space for all remaining buff copies."""
    if remaining <= 0 or len(candidates) <= remaining:
        return candidates

    # Stop at the first valid combination for each possible anchor.
    def fits(pool, count):
        """Check that the remaining towers can all fit without overlapping or leaving buff
        range.
        """
        if count == 0:
            return True
        for i, point in enumerate(pool):
            if len(pool) - i < count:
                break
            if count == 1 or fits([q for q in pool[i + 1 :] if fits_cluster(point, q)], count - 1):
                return True
        return False

    viable = []
    for p in candidates:
        around = [q for q in candidates if fits_cluster(p, q)]
        if fits(around, remaining):
            viable.append(p)
    return viable or candidates


def auto_state(frame, offset=0):
    """Read the separate ability slider, never the Auto: Max upgrade button."""
    if frame.size != SIZE:
        return None
    rgb = np.asarray(frame.crop((290, 256 + offset, 349, 283 + offset)).convert("RGB"), dtype=int)
    r, g, b = rgb.transpose(2, 0, 1)
    if offset == -30:
        # The Stadium slider dims further during hover. Its label stays
        # light gray on an almost black green track.
        ink = (rgb.min(axis=2) > 122) & (rgb.max(axis=2) - rgb.min(axis=2) < 15)
        dark_green = (r < 10) & (g >= 11) & (g > b + 4)
        if dark_green[:, 29:].sum() > 315 and ink[7:21, 30:53].sum() >= 14:
            return "off"
    track = (g > r + 23) & (g > b + 9)
    white = rgb.min(axis=2) > 182
    # The Off position has a solid dark grey knob on the left and white
    # lettering on the right. A hovered cursor can cover part of the knob.
    grey = (rgb.max(axis=2) - rgb.min(axis=2) < 8) & (r > 32) & (r < 110)
    # A blue selection chevron can obscure the middle of the switch.
    # Require the exposed end of the text and the opposite dark knob.
    blue = (b > r + 55) & (b > g + 20)
    if blue[4:23, 10:49].sum() > 35:
        left = white[7:19, 5:16].sum()
        right = white[7:19, 43:53].sum()
        if (
            left >= 12
            and right == 0
            and (g[6:21, 5:15] > 150).sum() >= 90
            and g[6:21, 43:53].mean() < 120
            and r[6:21, 43:53].mean() < 105
        ):
            return "on"
        if (
            right >= 15
            and left == 0
            and g[6:21, 5:15].mean() < 130
            and (g[6:21, 40:54] > r[6:21, 40:54] + 25).sum() > 75
        ):
            return "off"
    if grey[6:21, 6:21].sum() >= 105 and track[:, 28:].sum() > 270 and white[7:19, 29:53].sum() >= 14:
        return "off"
    if (
        white[6:21, 4:29].sum() >= 14
        and track[:, :30].sum() > 240
        and not white[7:19, 32:52].any()
        and grey[6:21, 6:21].sum() < 50
    ):
        return "on"
    return None


def windsong_portrait(frame):
    """Stadium horde arrows can hide the title above the portrait."""
    # RGB means from a 3 by 3 grid on the verified Floor 15 portrait.
    reference = np.array(
        [
            [[44, 75, 85], [57, 109, 155], [48, 50, 38]],
            [[69, 108, 126], [132, 132, 107], [88, 123, 92]],
            [[78, 121, 123], [69, 119, 63], [85, 159, 121]],
        ]
    )
    tiles = frame.crop((45, 279, 114, 346)).convert("RGB").resize((3, 3))
    return np.abs(np.asarray(tiles) - reference).mean() < 10


def switch_offset(run, frame):
    """Account for a mode-specific vertical shift of the Auto control."""
    # Stadium's Move action shifts the whole ability column up a row.
    if getattr(run, "level", "") == "Heaven's Stadium Climb":
        # A selected tower or cursor can cover Move. The switch itself
        # remains readable on the opposite side of its knob.
        if (
            auto_state(frame, -30) is not None
            or run.reader.line(frame, (319, 232, 345, 248), 0.76).lower() == "off"
            or run.reader.line(frame, (294, 230, 322, 249), 0.78).lower() == "on"
            or run.reader.line(frame, (296, 321, 344, 347), 0.65).lower() == "move"
        ):
            return -30
    return 0


def switch_state(run, frame):
    """Read the on or off state at the adjusted position, retaining ambiguity."""
    dy = switch_offset(run, frame)
    state = auto_state(frame, dy)
    if dy == -30 and state is None:
        if run.reader.line(frame, (319, 232, 345, 248), 0.76).lower() == "off":
            return "off"
        if run.reader.line(frame, (293, 231, 320, 249), 0.76).lower() == "on":
            return "on"
    if state is None and run.reader.line(frame, (319, 262 + dy, 344, 277 + dy), 0.8).lower() == "off":
        return "off"
    if state is None and run.reader.line(frame, (294, 260 + dy, 322, 279 + dy), 0.8).lower() == "on":
        return "on"
    if state is None and getattr(frame, "size", None) == SIZE:
        # Dim SDR labels can disappear at native resolution. Read the two
        # ends independently, staying clear of the selection chevron.
        labels = []
        for x, word in ((293, "on"), (318, "off")):
            crop = frame.crop((x, 261 + dy, x + 26, 278 + dy)).convert("L").resize((104, 68))
            from PIL import ImageOps

            if (
                run.reader.line(ImageOps.autocontrast(crop).convert("RGB"), (0, 0, 104, 68), 0.70)
                .lower()
                .strip()
                == word
            ):
                labels.append(word)
        if len(labels) == 1:
            return labels[0]
    return state


def support_matches(run, frame, family, tower=None):
    """Check the support family and reject a marker over a different copy."""
    from .direct import wrong_copy
    from .squad import Unit

    if tower is not None and wrong_copy(run, tower, frame):
        return False
    for box, confidence in (
        ((10, 228, 139, 249), 0.72),
        ((10, 226, 130, 250), 0.60),
        ((12, 230, 115, 248), 0.60),
    ):
        title = run.reader.line(frame, box, confidence)
        identified = Unit(title).rotation
        if identified:
            # A different named support takes precedence over a weaker
            # portrait match, even when both units deal magic damage.
            return identified == family
    return family == "magic" and windsong_portrait(frame)


def _switch_click(run, point, verify, **options):
    """Let a card ballot veto an Auto press, including one that turns Auto off.

    The desktop checks the hovered image while it owns the pointer. Save a
    blocking frame and finish that check before giving the mouse to Vote.
    """
    from .direct import service_ballot, summer_timer

    ballot = None

    def clear(frame):
        """Check the countdown before trusting a panel still visible behind the cards."""
        nonlocal ballot
        if summer_timer(run, frame):
            ballot = frame
            return False
        return verify(frame)

    sent = run.desktop.confirmed_click(point, clear, **options)
    if ballot is not None:
        service_ballot(run, ballot)
        return None
    return sent


def enable(run, tower, frame, deadline=None, *, family=None, expected=None):
    """Return the monotonic press time and whether On was confirmed."""
    from .direct import panel, service_ballot

    if not panel(frame):
        return None, False
    # Scheduled supports have a fixed ability control. Off may be too
    # dark to read. Ordinary units still require positive switch detection.
    if family:
        offset = -30 if run.level == "Heaven's Stadium Climb" else 0
        state = auto_state(frame, offset)
    else:
        offset = switch_offset(run, frame)
        state = switch_state(run, frame)
    if state == "on":
        tower.automatic = True
        return None, True
    if not family and state != "off":
        return None, False
    pressed = None

    def identity_ok(fresh):
        """Check the expected unit title when the caller supplied one."""
        if not expected:
            return True
        from .direct import read_identity, same_unit

        return same_unit(expected, key(read_identity(run.reader, fresh, expected)))

    def wait_until_due():
        """Wait only the time still remaining after opening the panel."""
        if deadline is not None and deadline > run.clock():
            run.wait(max(0, deadline - run.clock()))

    def verify(fresh):
        """Recheck the selected tower and record when the click becomes eligible."""
        nonlocal pressed
        if not panel(fresh):
            return False
        if family:
            if not support_matches(run, fresh, family, tower) or auto_state(fresh, offset) == "on":
                return False
        elif (
            switch_offset(run, fresh) != offset
            or switch_state(run, fresh) != "off"
            or not identity_ok(fresh)
        ):
            return False
        # Roblox keeps advancing while the operator has the mouse. A
        # late click would disturb the rotation. Let the existing missed
        # deadline check decide how to handle it on the next visit.
        if deadline is not None and run.clock() > deadline + MAX_LATENESS:
            return False
        pressed = run.clock()
        return True

    if not _switch_click(
        run, normalized((299, 245)) if offset else AUTO, verify, settle=0.02, before_capture=wait_until_due
    ):
        return None, False
    tower.automatic = False
    run.desktop.aim((0.54, 0.30))
    run.desktop.nudge()
    for delay in (0.14, 0.18, 0.22):
        run.wait(delay)
        fresh = run.desktop.capture()
        if service_ballot(run, fresh) or not panel(fresh):
            break
        if switch_state(run, fresh) == "on":
            if (family and not support_matches(run, fresh, family, tower)) or not identity_ok(fresh):
                # Another panel could have opened during a delayed server response.
                continue
            tower.automatic = True
            break
    return pressed, tower.automatic


class SupportChain:
    """One independent group of four verified support units."""

    def __init__(self, timing=None):
        """Use the same saved curse for the initial deadlines and a possible reset wait."""
        timing = timing or self.default_timing
        self.cooldown = timing.cooldown
        self.offsets = timing.offsets
        self.status = f"Waiting for four {self.name} units"
        self.group = ()
        self.started = None
        self.cycles = 0
        self.verifying = False
        self.index = 0
        self.stopped = False
        self.reset_index = None
        self.activations = []
        self.reset_used = False
        self.reset_pauses = 0
        self.ready_at = 0
        self.failures = 0

    def register(self, towers, units, *, note=None):
        """Arm the sequence only for four distinct confirmed positions within mutual range."""
        if self.group or self.stopped:
            return
        group = [t for t in towers if units[t.slot].rotation == self.family]
        if len(group) < 4:
            self.status = f"{self.name} confirmed {len(group)}/4"
            return
        # Check every pair. Being close to the first tower does not guarantee that towers
        # on opposite sides are close to each other.
        reason = None
        if len(group) != 4 or len({t.point for t in group}) != 4:
            reason = "needs four distinct positions"
        elif any(distance(a.point, b.point) > MAX_SPAN + PIXEL_EPSILON for a in group for b in group):
            reason = "group too spread out"
        if reason:
            message = f"{self.name} {reason}. Auto withheld"
            if note and self.status != message:
                note(message)
            self.status = message
            return
        self.status = f"{self.name} confirmed 4/4"
        self.group = switch_order(group)
        if all(t.automatic for t in group):
            self.stopped = True
            self.status = f"Recorded {self.name} Auto already enabled. Leaving switches unchanged"
        elif any(t.automatic for t in group):
            self.begin_reset("Partial rotation restored")
        elif note:
            times = " / ".join(map(seconds, self.offsets))
            note(f"{self.name} | four confirmed | Auto targets {times}s | cycle {seconds(self.cooldown)}s")

    def begin_reset(self, reason):
        """Start a bounded inspection of all four switches before trying the sequence again."""
        self.status = reason + f" | checking all four {self.name} switches"
        self.reset_index = 0
        self.reset_used = True
        self.index = self.failures = 0
        self.started = None
        self.cycles = 0
        self.verifying = False

    def reset_switch(self, run, frame, tower):
        """Inspect one member of a partial sequence and turn off an active switch."""
        from .direct import panel, service_ballot

        offset = switch_offset(run, frame)

        def on(f):
            """Require the expected panel, switch position and support before turning it off."""
            return (
                panel(f)
                and switch_offset(run, f) == offset
                and switch_state(run, f) == "on"
                and support_matches(run, f, self.family, tower)
            )

        if switch_state(run, frame) is None:
            run.desktop.aim((0.54, 0.30))
            run.desktop.nudge()
            run.wait(0.18)
            frame = run.desktop.capture()
            if service_ballot(run, frame):
                return
        if on(frame):
            sent = _switch_click(run, normalized((340, 275 + offset)), on)
            if sent is None:
                return
            if not sent:
                return self.retry(run, "Auto changed before reset")
            run.desktop.aim((0.54, 0.30))
            run.desktop.nudge()
            run.wait(0.35)
            frame = run.desktop.capture()
        for delay in (0, 0.16, 0.26):
            if delay:
                run.wait(delay)
                frame = run.desktop.capture()
            if service_ballot(run, frame):
                return
            if not panel(frame) or not support_matches(run, frame, self.family, tower):
                state = "panel changed"
                break
            state = switch_state(run, frame)
            if state == "off":
                break
        if state != "off":
            tower.ability_probe = getattr(tower, "ability_probe", 0) + 1
            return self.retry(run, f"Off unconfirmed during reset ({state or 'unreadable'})")
        tower.automatic = False
        self.reset_pauses = 0
        self.failures = 0
        self.reset_index += 1
        self.status = f"{self.name} {self.reset_index} Auto OFF verified | monotonic={run.clock():.3f}"
        run.note(self.status)
        print(self.status, flush=True)
        if self.reset_index == 4:
            self.reset_index = None
            # Start the wait after the last switch turns off. An earlier timer could let
            # the fourth unit restart while its old ability is still cooling down.
            self.ready_at = run.clock() + self.cooldown
            self.status = f"All four Off. Waiting {seconds(self.cooldown)}s before {self.name} restart"
            run.note(self.status)

    def target(self):
        """Return elapsed seconds from the first press, including whole missed cycles."""
        return round(self.offsets[self.index] + self.cycles * self.cooldown, 3)

    def deadline(self):
        """Use the same absolute time for selecting, ordering and pressing a switch."""
        return None if self.started is None or self.index == 4 else self.started + self.target()

    def missed(self, run, deadline):
        """Handle an expired, unsent press, including one that expired during selection."""
        if self.verifying or deadline is None:
            return False
        now = run.clock()
        late = now - deadline
        if late <= MAX_LATENESS:
            return False
        vote = getattr(run, "last_summer_vote", None)
        # A recent vote must overlap this copy's selection or press window.
        # A long pause after voting still calls for ordinary recovery.
        if (
            run.level == "Summer Hunt"
            and vote is not None
            and vote[0] <= deadline + MAX_LATENESS
            and vote[1] >= deadline - PANEL_LEAD
            and now - vote[1] <= PANEL_LEAD + MAX_LATENESS
            and late < self.cooldown
            and all(t.automatic for t in self.group[: self.index])
        ):
            # Roblox keeps casting the earlier copies. The next matching
            # opportunity is one whole SPA-adjusted cooldown from the missed
            # target. Adding the time spent voting would drift every cast.
            self.cycles += 1
            self.status = (
                f"{self.name} {self.index + 1} | Summer vote blocked Auto by {late:.2f}s. "
                f"Keeping earlier switches On | next target={seconds(self.target())}s "
                f"| monotonic={self.deadline():.3f}"
            )
            run.note(self.status)
        else:
            self.recover(run, f"Missed deadline by {late:.2f}s")
        return True

    def upcoming(self, run, lead=None):
        """Decide when to reserve input time for the next scheduled switch."""
        if lead is None:
            # A Stadium placement transaction can take over three seconds.
            # Reserve the mouse early. enable still waits for the deadline.
            lead = 4.0 if getattr(run, "level", "") in ("Dungeon", "Heaven's Stadium Climb") else PANEL_LEAD
        if not self.group or self.stopped or self.index == 4:
            return False
        if self.ready_at and run.clock() < self.ready_at:
            return False
        return self.started is None or run.clock() + lead >= self.deadline()

    def service(self, run):
        """Called only between input transactions on the live worker."""
        from .direct import close_selected, select_panel, service_ballot

        if not self.upcoming(run):
            return False
        i = self.index if self.reset_index is None else self.reset_index
        tower = self.group[i]
        # Opening the next panel early saves time. The deadline remains tied to the first
        # press, so the time spent selecting unit two cannot shift unit three.
        deadline = self.deadline()
        if self.missed(run, deadline):
            return True
        prior_vote = getattr(run, "last_summer_vote", None)
        probe = getattr(tower, "ability_probe", 0)
        frame = select_panel(run, tower)
        if getattr(run, "last_summer_vote", None) is not prior_vote:
            tower.ability_probe = probe
            return True
        if frame is None:
            self.retry(run, "tower panel unavailable")
            return True
        try:
            if tower.point[0] < 0.46 and (
                0.4 < tower.point[1] < 0.51
                or (run.level == "Dungeon" and 0.35 < tower.point[1] < 0.68)
                or (run.level == "Heaven's Stadium Climb" and 0.35 < tower.point[1] < 0.64)
            ):
                run.desktop.aim((0.54, 0.30))
                run.desktop.nudge()
                run.wait(0.14)
                frame = run.desktop.capture()
            if service_ballot(run, frame):
                return True
            if not support_matches(run, frame, self.family, tower):
                # The same pixel can select a neighboring damage unit.
                # Keep a successful probe, advance only after a mismatch.
                tower.ability_probe = getattr(tower, "ability_probe", 0) + 1
                if (
                    self.started is None
                    and i == 0
                    and self.reset_index is None
                    and getattr(run, "level", "") == "Heaven's Stadium Climb"
                ):
                    # No press has been made. Resetting all four here would
                    # stall placement while the same title remains covered.
                    self.ready_at = run.clock() + 5
                    run.note(f"{self.name} | first title unclear. Continuing deployment")
                    return True
                self.retry(run, f"{self.name} selection unconfirmed")
                return True
            if self.reset_index is not None:
                self.reset_switch(run, frame, tower)
                return True
            if self.verifying:
                # A vote covered the reply to a delivered toggle. Read the
                # same copy again. A second toggle could switch it back off.
                if switch_state(run, frame) != "on":
                    self.retry(run, "Auto On unconfirmed after Summer vote")
                    return True
                tower.automatic = True
                self.activations[-1]["confirmed"] = True
                self.verifying = False
                self.index += 1
                self.failures = 0
                self.status = f"{self.name} {i + 1} Auto ON verified after Summer vote"
                run.note(self.status)
                return True
            pressed, confirmed = enable(run, tower, frame, deadline, family=self.family)
            interrupted = getattr(run, "last_summer_vote", None) is not prior_vote
            if pressed is None:
                if interrupted:
                    return True
                if confirmed:
                    if i and self.failures < 2:
                        tower.ability_probe = getattr(tower, "ability_probe", 0) + 1
                        self.retry(run, "Unexpected Auto On, checking another point")
                        return True
                    if self.reset_used:
                        self.stop(run, "Unexpected Auto On after reset")
                        return True
                    self.begin_reset("Unexpected Auto On")
                    run.note(self.status)
                else:
                    # The deadline may have passed while reading the title
                    # on the freshly reopened panel after a vote.
                    if not self.missed(run, deadline):
                        self.retry(run, "Support panel changed before press")
                return True
            # A delivered toggle is one-shot. Repeating an unreadable
            # activation can undo it. Keep confirmation separate in the log.
            if i == 0:
                self.started = pressed
            elapsed = pressed - self.started
            target = self.target()
            self.activations.append(
                dict(
                    copy=i + 1,
                    target=target,
                    elapsed=round(elapsed, 3),
                    confirmed=bool(confirmed),
                    restart=self.reset_used,
                )
            )
            self.verifying = interrupted and not confirmed
            if not self.verifying:
                self.index += 1
            self.failures = 0
            self.status = (
                f"{self.name} {i + 1} Auto {'ON' if confirmed else 'press unconfirmed'} "
                f"| t={elapsed:.3f}s | target={seconds(target)}s "
                f"| monotonic={pressed:.3f}"
            )
            run.note(self.status)
            print(self.status, flush=True)
            if deadline is not None and pressed > deadline + MAX_LATENESS:
                self.recover(run, f"Late press by {pressed - deadline:.2f}s")
            elif (
                not confirmed
                and not self.verifying
                and (getattr(run, "level", "") == "Dungeon" or getattr(run, "multiplayer", False) is True)
            ):
                self.recover(run, "Unconfirmed support switch")
        finally:
            close_selected(run, run.desktop.capture())
        return True

    def recover(self, run, reason):
        """Request one reset for this group or stop if that allowance was already used."""
        if self.reset_used:
            self.stop(run, reason + " after recovery")
            return
        self.begin_reset(reason)
        run.note(self.status)

    def retry(self, run, reason):
        """Count inconclusive checks and yield before another bounded attempt."""
        self.failures = getattr(self, "failures", 0) + 1
        if self.failures >= 3:
            if self.reset_index is not None and self.reset_pauses < 2:
                self.reset_pauses += 1
                self.failures = 0
                self.ready_at = run.clock() + 5
                self.status = (
                    f"{self.name} {self.reset_index + 1} | {reason}. "
                    f"Rechecking reset in 5s ({self.reset_pauses}/2)"
                )
                run.note(self.status)
                return
            if not self.reset_used:
                self.begin_reset(reason)
                run.note(self.status)
                return
            self.stop(run, reason + " after three checks")
            return
        current = self.index if self.reset_index is None else self.reset_index
        self.status = f"{self.name} {current + 1} | {reason}. Rechecking ({self.failures}/3)"
        run.note(self.status)
        run.wait(0.3)

    def stop(self, run, reason):
        """Retire this chain and surface the reason without stopping the other family."""
        self.stopped = True
        current = self.index if self.reset_index is None else self.reset_index
        self.status = f"{self.name} {current + 1} | {reason}. Sequence stopped"
        run.note(self.status)
        print(self.status, flush=True)


class CommanderChain(SupportChain):
    """Use the physical support offsets for four Commanders."""

    name = "Commander"
    family = "physical"
    default_timing = COMMANDER


class WindsongChain(SupportChain):
    """Use the magic support offsets for four Windsongs."""

    name = "Windsong"
    family = "magic"
    default_timing = WINDSONG


class ElfyChain(SupportChain):
    """Only evolved Elfy copies can pass Verdant Enchantment to each other.

    Both Windsong and Elfy buff magic damage. Their copies, panel checks
    and clocks must remain separate even when both are in the hotbar.
    """

    name = "Elfy (Sylph)"
    family = "elfy"
    default_timing = ELFY


class SupportSchedule:
    """The live worker handles one panel at a time, earliest deadline first."""

    def __init__(self, plan=Plan()):
        """Keep one independent activation history and timeline per family."""
        self.commander = CommanderChain(plan.commander_spa)
        self.windsong = WindsongChain(plan.windsong_spa)
        self.elfy = ElfyChain(plan.elfy_spa)
        self.chains = (self.commander, self.windsong, self.elfy)

    def register(self, towers, units, *, note=None):
        """Offer the same confirmed towers to each chain for filtering."""
        for chain in self.chains:
            chain.register(towers, units, note=note)

    @property
    def pending(self):
        """A future switch, including one deferred by a vote, is still unfinished work."""
        return any(c.group and not c.stopped and c.index < len(c.offsets) for c in self.chains)

    def upcoming(self, run, lead=None):
        """Tell placement and spending when to leave the mouse free."""
        return any(chain.upcoming(run, lead) for chain in self.chains)

    def service(self, run):
        """Give the earliest eligible switch exclusive use of this input turn."""
        due = [chain for chain in self.chains if chain.upcoming(run)]
        if not due:
            return False

        def deadline(chain):
            """Compare absolute times while allowing an unstarted group to begin."""
            if chain.started is None:
                return float("inf")
            return chain.deadline()

        return min(due, key=deadline).service(run)
