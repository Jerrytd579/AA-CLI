"""Handle Summer Hunt entry, three-card votes and the event result row.

A vote can cover the field during another action. The gameplay worker
services that interruption on its own thread, then obtains a fresh picture
before resuming. The GUI and terminal both supply the same Plan.cards order.
"""

import re

import numpy as np

from aa_cli.config.fixed import SIZE, normalized
from aa_cli.config.plan import CARD_NAMES, CARD_ORDER
from aa_cli.desktop.control import active_time
from aa_cli.gameplay.recovery import complete_match
from aa_cli.gameplay.resume import enter_with_recovery
from aa_cli.navigation.party import solo_vote
from aa_cli.vision.ballot import button_padding
from aa_cli.vision.field import MatchOver
from aa_cli.vision.reading import FrameReader, is_reference_frame, read_key
from aa_cli.vision.text import key


def host(f, r):
    """Check the event title and host information before using a local room."""
    return (
        read_key(r, f, (22, 255, 178, 282), 0.5) == "summerhunt"
        and r.line(f, (167, 303, 196, 324), 0.5).strip() == "1/6"
        and read_key(r, f, (59, 339, 149, 362), 0.5) == "youhost"
    )


CENTERS = (222, 400, 578)
# Stay left of the text and the color samples used to verify Vote.
CONFIRM_VOTE = normalized((295, 497))


def bright_heading(frame):
    """Check for enough white lettering above the three cards to read a heading."""
    crop = np.asarray(frame.crop((318, 151, 482, 178)).convert("RGB"))
    return (crop.min(2) > 225).sum() >= 140


def timer_visible(frame):
    """Fast interrupt signal only. Voting still requires the ballot and readable offers."""
    if frame.size != SIZE:
        return False
    # The horizontal countdown has a black outline even at zero. Its fill
    # runs from blue to dark grey, independently of weather and card sizes.
    # Downsampling a 1204 × 903 client shifts the upper outline up one
    # row and blends the other edge into the background. Check each line
    # across the full width rather than assuming one exact pair of rows.
    bar = np.asarray(frame.crop((184, 441, 616, 451)).convert("RGB"))[:, ::6]
    edges = bar[[0, 1, 7, 8, 9]].max(axis=2)
    dark = (edges < 40).mean(axis=1)
    if dark[:2].max() < 0.94:
        return False
    if dark[2:].max() < 0.94:
        # On the Otherworldly Plane capture the yellow MVP caption bled
        # into the bottom edge during the fade. Allow that one weak edge
        # only with a continuous blue fill directly below the black top.
        r, g, b = bar[2].T
        return bool((edges[3] < 60).mean() >= 0.94 and ((r < 90) & (g > 140) & (b > 210)).mean() >= 0.80)
    red, green, blue = bar[4].T
    filled = (red < 88) & (green > 120) & (green < 190) & (blue > 185)
    empty = (bar[4].min(axis=1) >= 10) & (bar[4].max(axis=1) < 45)
    if (filled | empty).mean() >= 0.94 and (filled.any() or edges.mean(axis=1).min() + 5 < blue.mean()):
        return True
    # Some countdowns start with a completely black bar. The center
    # and right counters and bright heading distinguish it from a fade
    # even when a unit covers the left card. A vote still needs prompt().
    return bool(
        (bar[4].max(axis=1) < 45).mean() > 0.94 and settled(frame, CENTERS[1:]) and bright_heading(frame)
    )


def vote_caption(frame, r):
    """Look for the voting instruction near the bottom of the three cards."""
    caption = read_key(r, frame, (263, 449, 537, 484), 0.45)
    # On a crowded ballot the very first character can be clipped.
    return "vote" in caption or "oteendsin" in caption or "playersvoting" in caption


def fading_heading(words):
    """Recognize the caption during the few frames before any card can be clicked.

    Reuse the field reader's words and fractional window coordinates. Some
    sizes split the heading across multiple words. A match here only asks
    for another picture, never for a Vote press.
    """
    heading = " ".join(w.text for w in words if 0.35 < w.x < 0.65 and 0.22 < w.y < 0.32)
    return bool(re.search(r"\b(?:choose|select)\s+a\s+card\b", heading, re.I))


def prompt(frame, r):
    """Confirm an event vote using the dialog header and voting indicators."""
    timer = timer_visible(frame)
    if not bright_heading(frame):
        # The timer and caption arrive before the title finishes fading in.
        return timer and (settled(frame) or vote_caption(frame, r))
    # A boss bar directly above the title corrupts the larger OCR crop.
    if timer and settled(frame):
        return True
    title = read_key(r, frame, (298, 146, 503, 181), 0.48)
    if not ("chooseacar" in title or "weathershift" in title):
        if not timer:
            return False
        tight = read_key(r, frame, (325, 153, 475, 176), 0.45)
        if not ("chooseacar" in tight or "weathershift" in tight):
            return vote_caption(frame, r)
    if timer:
        return True
    # Multiplayer appends the voter count and moves "Vote" far to the left.
    return (
        settled(frame) or vote_caption(frame, r) or "vote" in read_key(r, frame, (320, 449, 485, 484), 0.45)
    )


def counter_height(frame, x):
    """Locate the vote counter to distinguish the two card sizes."""
    # Hovering compresses one card and shifts its neighbours horizontally.
    for y in (425, 407):
        crop = np.asarray(frame.crop((x - 20, y - 8, x + 20, y + 9)).convert("RGB"))
        if (crop.min(2) > 226).sum() >= 30:
            return y
    return None


def settled(frame, centers=CENTERS):
    """Wait for the counters underneath the cards we can actually inspect."""
    return all(counter_height(frame, x) for x in centers)


def category(title):
    """Map a displayed title to the key used by the priority editor."""
    t = key(title)
    for token, group in (
        ("randomcurse", "curses"),
        ("randombless", "blessings"),
        ("activecool", "activecd"),
        ("bossdamage", "boss"),
        ("yen", "yen"),
        ("starforg", "starforged"),
        ("doomsday", "doomsday"),
        ("stardust", "stardust"),
        ("wishing", "wish"),
        ("manashield", "mana"),
        ("manasurge", "surge"),
        ("cosmicray", "cosmic"),
        ("arcanestorm", "storm"),
        ("areanestorm", "storm"),
        ("arcane", "arcane"),
        ("leyline", "leyline"),
        ("dispel", "dispel"),
        ("tsunami", "tsunami"),
        ("risingtide", "rising"),
        ("lowtide", "low"),
        ("regen", "regen"),
        ("spelp", "spellproof"),
        ("spellp", "spellproof"),
        ("plated", "plated"),
        ("armor", "armored"),
        ("resist", "resist"),
        ("esist", "resist"),
        ("attack", "attack"),
        ("shield", "shield"),
        ("health", "health"),
        ("speed", "speed"),
        ("explos", "explosive"),
        ("cooldown", "cooldown"),
        ("damage", "damage"),
        ("range", "range"),
    ):
        if token in t:
            return group
    return "other"


def offers(frame, r, centers=CENTERS):
    """Read each card into a category, pearl bonus, horizontal center and original title."""
    rows = []
    for x in centers:
        # During a hover the artwork can grow. Read this card's own counter position
        # instead of assuming that all three titles have the same height.
        small = counter_height(frame, x) == 407
        title_box = (x - 62, 226, x + 62, 256) if small else (x - 74, 210, x + 74, 243)
        title = r.line(frame, title_box, 0.36)
        if category(title) == "other":
            zoom = frame.crop(title_box if small else (x - 72, 209, x + 72, 243)).resize((432, 102))
            alternate = r.line(zoom, (0, 0, 432, 102), 0.4)
            if category(alternate) != "other":
                title = alternate
        reward_box = (x - 63, 256, x + 63, 279) if small else (x - 74, 246, x + 74, 273)
        reward = r.line(frame, reward_box, 0.36)
        match = re.search(r"([0-9]{1,3})%?summerpear", reward.lower().replace(" ", ""))
        if not match:
            # Small gold lettering sometimes loses the "e" in SummerPearls.
            zoom = frame.crop(reward_box if small else (x - 66, 249, x + 66, 270)).resize((396, 63))
            reward = r.line(zoom, (0, 0, 396, 63), 0.3)
            match = re.search(r"([0-9]{1,3})%?summerpe?ar", reward.lower().replace(" ", ""))
        bonus = int(match[1]) if match else 0
        rows.append((category(title), bonus, x, title))
    return rows


def pick(rows, order=CARD_ORDER):
    """Choose a readable offer using the saved order and pearl preference."""
    # The pearls entry is a divider. Earlier categories have absolute priority. Later
    # categories compete first by the displayed bonus, with the chosen order breaking ties.
    cutoff = order.index("pearls")

    def rank(row):
        """Sort forced choices first, then higher bonuses, user priority and leftmost
        position.
        """
        group, bonus, x, _ = row
        pos = order.index(group)
        return (min(pos, cutoff), -bonus, pos, x)

    return min((row for row in rows if row[1] or row[0] != "other"), key=rank, default=None)


def vote_ready(frame, reader):
    """Require an active Summer ballot and its specific two-button confirmation.

    The action appears only after picking a card. Checking solid padding
    in two rows survives the hand cursor obscuring the word Vote. Neither
    a green patch alone nor the wave-start prompt can authorize this click.
    """
    sides = (310, 375, 424, 512)
    return (
        frame.size == SIZE
        and button_padding(frame, sides, 490)
        and button_padding(frame, sides, 499)
        and prompt(frame, reader)
    )


def vote(run, frame):
    """Record when a verified card ballot occupied the single gameplay worker."""
    if not prompt(frame, run.reader):
        return False
    opened = run.clock()
    _cast_vote(run, frame)
    # A fresh tuple also tells a caller that a nested field read voted and
    # closed its tower panel. A timer-like patch alone never sets this marker.
    run.last_summer_vote = (opened, run.clock())
    return True


def _cast_vote(run, frame):
    """Choose a readable card, confirm Vote and wait for the field to return."""
    from aa_cli.gameplay.direct import close_selected, selected_panel

    r, d = run.reader, run.desktop
    preview = getattr(run, "preview_base", None) is not None
    if preview:
        d.deselect()
    d.aim((0.51, 0.17))
    if preview:
        # The Place/Rotate/Cancel hint can conceal the pearl percentage.
        # Never rank that stale image after cancelling the ghost.
        run.wait(0.12)
        frame = d.capture()
    order = run.plan.cards
    sent = False
    attempted_close = False
    presses = lingering = 0
    last_offer = frame
    recording = getattr(run, "recording", None)
    limit = active_time(run) + 17
    misses = 0

    def ready(f):
        """Check the original ballot again after moving onto the Vote button."""
        return vote_ready(f, r)

    def preferred(f):
        """Rank just the readable cards. The left offer can reappear after a slow close."""
        centers = CENTERS[1:] if selected_panel(f) else CENTERS
        if settled(f, centers) and prompt(f, r):
            return pick(offers(f, r, centers), order)
        return None

    while active_time(run) < limit:
        if not attempted_close and selected_panel(frame):
            attempted_close = True
            if recording is not None:
                recording.remember("summer-panel", frame)
            close_selected(run, frame)
            d.aim((0.51, 0.17))
            frame = d.capture()
            if selected_panel(frame):
                run.note("Summer | left card covered. Comparing the two unobstructed offers")
        # Never rank a tower portrait as a card. If both close attempts
        # missed, the center and right cards are still fully accessible.
        if not sent:
            last_offer = frame
            choice = preferred(frame)
            if choice:
                group, bonus, x, title = choice

                def same(f):
                    """Re-rank on hover, including the left card if the tower closed late."""
                    other = preferred(f)
                    return other is not None and other[:3] == choice[:3]

                sent = d.confirmed_click((x / 800, 0.59), same)
                if sent:
                    label = CARD_NAMES[group] if group != "other" else title
                    run.note(f"Summer | selected {label} (+{bonus}% pearls)")
                    run.wait(0.12)
                    frame = d.capture()
                else:
                    # A hover can shrink a card and shift the neighbors.
                    d.aim((0.51, 0.17))
        if sent and presses < 3:
            if ready(frame):
                lingering += 1
                # Allow the accepted press to animate out. Only retry if
                # both buttons remain for three consecutive observations.
                if (not presses or lingering >= 3) and d.confirmed_click(CONFIRM_VOTE, ready):
                    presses += 1
                    lingering = 0
                    if recording is not None:
                        recording.remember("summer-vote", frame, presses=presses)
                    run.note("Summer | pressed Vote")
            else:
                lingering = 0
        run.wait(0.18)
        frame = d.capture()
        if prompt(frame, r):
            misses = 0
        else:
            misses += 1
            if misses >= 2:
                if not presses:
                    if recording is not None:
                        recording.remember("summer-missed", last_offer, selected=sent)
                    reason = "no Vote press" if sent else "no readable pick"
                    run.note(f"Summer | {reason} before ballot closed")
                return
    # Re-enter through the regular observation loop so results take
    # precedence even if the vote stayed on screen beyond its countdown.
    run.note("Summer | ballot still visible. Rechecking the match")


def private(f, r):
    """Recognize the friends-only event confirmation."""
    return (
        read_key(r, f, (244, 294, 554, 323), 0.5) == "portaltosummerhunt"
        and "friend" in read_key(r, f, (336, 330, 463, 355), 0.4)
        and "only" in read_key(r, f, (337, 348, 461, 372), 0.4)
    )


def tile(f, r):
    """Verify the Summer destination inside the lobby teleport picker."""
    return (
        read_key(r, f, (414, 260, 613, 307), 0.5) == "summerevent"
        and read_key(r, f, (234, 136, 562, 190), 0.5) == "pickteleport"
    )


def summer_heading(frame, reader):
    """Read the upper title shared by the match and the close-up entrance sign."""
    return "summerhunt" in read_key(reader, frame, (184, 15, 619, 50), 0.48)


def active(f, r):
    """The pier sign can fill the exact same title area as an active match."""
    from aa_cli.vision.signals import confirmed_lobby

    return summer_heading(f, r) and not confirmed_lobby(f, r)


def summary_heading(frame, reader):
    """Read the mode just below Victory or Defeat on a verified summary."""
    return read_key(reader, frame, (220, 215, 423, 237), 0.55) == "summerhunt"


def finished(frame, reader):
    """Recognize an old Summer summary or its replay row when a run is restarted."""
    from aa_cli.vision.results import result_sheet

    # The summary can hide the map title and all replay controls. Only
    # accept this layout when the mode printed under the outcome agrees.
    if result_sheet(frame, reader):
        return summary_heading(frame, reader) or active(frame, reader)
    return bool(active(frame, reader) and replay_point(frame, reader))


def portal_view(frame):
    """Return the sign center in 800 × 600 pixels and whether the avatar is near the rim.

    At night the ground is as dark as a menu. Look for the pale bottom
    edge of the sign and the gold platform below it. Near the circle,
    the sign's support hides the middle of the platform. Its two curved
    sides are still visible. Menu checks always take priority over this cue.
    """
    from aa_cli.vision.signals import groups

    if not is_reference_frame(frame):
        return None
    left, top = 106, 55
    red, green, blue = np.moveaxis(np.asarray(frame.crop((left, top, 694, 360)).convert("RGB")), 2, 0)
    rim = (red > 207) & (green > 198) & (blue > 130) & (red > blue)
    # Start with the lowest long edge. The smaller Forecast sign above
    # the entrance can have an identical border.
    rows = np.flatnonzero(rim[:156].sum(axis=1) >= 40)
    for band in reversed(list(groups(rows, 3))):
        y = int(band[-1])
        columns = np.flatnonzero(rim[max(0, y - 8) : y + 2].sum(axis=0) >= 2)
        for edge in groups(columns, 5):
            if len(edge) < 74:
                continue
            x = (int(edge[0]) + int(edge[-1])) // 2
            lo, hi = int(edge[0]), int(edge[-1]) + 1
            width = hi - lo
            # Scale the side search with the sign. Both arcs must be
            # gold on the same rows, clear of the bottom unit cards.
            margin = width // 2 if width >= 210 else 0
            start = max(0, lo - margin)
            box = np.s_[y + 20 : y + 160, start : hi + margin]
            floor = (red[box] > 192) & (green[box] > 114) & (blue[box] > 26) & (blue[box] < 128)
            if margin:
                west = floor[:, : lo - start].sum(axis=1)
                east = floor[:, hi - start :].sum(axis=1)
                if (np.minimum(west, east) >= width // 8).sum() >= 10:
                    return left + x, True
            middle = floor[:, lo - start : hi - start]
            if (middle.sum(axis=1) >= max(36, len(edge) // 4)).sum() >= 3:
                return left + x, False


def portal_center(frame, *, near=None):
    """Return an entrance x in reference pixels. A ring alone can guide an existing walk."""
    from aa_cli.vision.signals import groups

    if view := portal_view(frame):
        return view[0]
    if near is None or not is_reference_frame(frame):
        return None

    left = 106
    # A close ring has a wide gold arc lower in the view. Require several
    # rows of it near the verified entrance, away from the side controls.
    red, green, blue = np.moveaxis(np.asarray(frame.crop((left, 220, 694, 460)).convert("RGB")), 2, 0)
    gold = (red > 205) & (green > 145) & (green <= red) & (blue < 128)
    for band in groups(np.flatnonzero(gold.sum(axis=1) >= 72), 2):
        if len(band) < 4:
            continue
        columns = np.flatnonzero(gold[band].sum(axis=0) >= 3)
        if len(columns) >= 80:
            x = left + int(np.median(columns))
            if abs(x - near) <= 130:
                return x


def at_circle(frame, reader):
    """Allow a short restart at the rim only in the named Summer lobby."""
    from aa_cli.navigation.lobby import center_modal
    from aa_cli.navigation.spawn import panel_visible
    from aa_cli.vision.signals import central_notice, confirmed_lobby, invitation

    view = portal_view(frame)
    if not view or not view[1] or center_modal(frame, on_path=True):
        return False
    if (
        central_notice(frame)
        or panel_visible(frame)
        or invitation(frame)
        or not confirmed_lobby(frame, reader)
    ):
        return False
    return summer_heading(frame, reader) or "specialrewards" in read_key(
        reader, frame, (230, 60, 560, 109), 0.55
    )


def approach(run, *, resume_circle=False):
    """Reach Select Mode from the verified Summer teleport, keeping the camera still."""
    from aa_cli.navigation.lobby import center_modal, walk_approach
    from aa_cli.navigation.movement import WalkBlocked
    from aa_cli.navigation.party import entry_frame
    from aa_cli.navigation.results import continuing
    from aa_cli.navigation.spawn import panel_visible
    from aa_cli.vision.field import blackout
    from aa_cli.vision.signals import central_notice, confirmed_lobby, mode_dialog

    # Keep the established route continuous. At night, the shared walk
    # checks the entrance before treating a dark stretch of pier as a menu.
    steps = [("W", 1.4), ("WA", 1.2), ("W", 1.25), ("W", 0.45)]
    index = len(steps) if resume_circle else 0
    before = None
    if not resume_circle:
        run.wait(1.0)
    deadline = active_time(run) + 14
    # Allow up to eight more seconds of travel within the original search
    # timeout. A frozen view or frequent interruptions cannot renew the walk.
    remaining = 16

    def entrance(f):
        """Only an uninterrupted walk may use the ring without its sign."""
        return portal_center(f, near=target)

    def follow(x):
        """Steer in half-second legs, sharing one movement budget across interruptions."""
        nonlocal remaining, target
        if not remaining or active_time(run) >= deadline:
            return None
        target = x
        remaining -= 1
        return ("WA" if x < 346 else "WD" if x > 454 else "W"), 0.5

    while active_time(run) < deadline:
        if not continuing(run):
            raise InterruptedError("Finished before the Summer portal")
        # As soon as a hold ends, read the possible menu with the keys up.
        frame = entry_frame(run)
        if blackout(frame) or central_notice(frame) or panel_visible(frame):
            run.wait(0.25)
            continue
        arrived = mode_dialog(frame, run.reader)
        if before is not None:
            run.walk_monitor.record(
                getattr(run.desktop, "last_walk", None), before, frame, selector=arrived
            )
            before = None
        if arrived:
            run.note("Summer | Select Mode confirmed")
            return
        view = portal_view(frame)
        if not view or center_modal(frame, on_path=True) or not confirmed_lobby(frame, run.reader):
            run.wait(0.25)
            continue
        target, near = view
        # A restart or a late interruption can leave us one step away.
        # Replaying the original diagonal from here would miss the circle.
        if near:
            index = len(steps)
        elif resume_circle:
            break
        before = frame
        if index < len(steps):
            run.note(f"Summer | entrance at x={target} | walking from leg {index + 1}")
            index = walk_approach(run, steps, index, frame, landmark=entrance, follow=follow)
        elif step := follow(target):
            # A pause or invitation released the keys. Resume only from
            # the freshly verified sign, using the same remaining budget.
            run.note(f"Summer | entrance at x={target} | resuming {step[0]}")
            walk_approach(run, (step,), 0, frame, landmark=entrance, follow=follow)
        else:
            break
    raise WalkBlocked("Summer entrance not confirmed. Rechecking the lobby before another walk.")


def enter(run):
    """Follow the appropriate route from an event tile, room prompt or active match."""
    from aa_cli.navigation.lobby import click_play
    from aa_cli.navigation.party import event_press, join_public, public
    from aa_cli.navigation.spawn import field_wave
    from aa_cli.vision.signals import confirmed_lobby, mode_dialog

    d, r = run.desktop, run.reader
    f = d.capture()
    first = FrameReader(f, r)
    # A menu can open in front of a still visible sign. Always give the
    # existing party flow priority over a correction at the yellow circle.
    if not (host(f, first) or private(f, first) or active(f, first) or mode_dialog(f, first)):
        if at_circle(f, first):
            run.note("Summer | resuming at the yellow circle")
            approach(run, resume_circle=True)
        else:
            if not tile(f, first) and confirmed_lobby(f, first):
                click_play(run)
                run.wait(0.4)
            if not event_press(run, (0.645, 0.403), lambda fresh: tile(fresh, r)):
                raise ValueError("Open Play in the lobby or the Summer Hunt portal.")
            run.note("Summer | walking to the event portal")
            approach(run)
    opened = started = selected = False
    deadline = active_time(run) + 100
    while active_time(run) < deadline:
        f = d.capture()
        if active(f, r) and (solo_vote(f, r) or field_wave(f, r)):
            run.frame, run.words = f, r(f)
            run.prestart = solo_vote(f, r)
            return
        if started and solo_vote(f, r):
            run.frame, run.words, run.prestart = f, r(f), True
            return
        if public(run):
            # Never open a private portal or press Start while queueing.
            if host(f, r) or private(f, r):
                raise ValueError("A private Summer room is open. Leave it, then use Multiplayer.")
            if mode_dialog(f, r) and join_public(run):
                return
        elif not started and host(f, r):
            started = d.confirmed_click((0.5, 0.775), lambda fresh: host(fresh, r))
            if started:
                run.note("Summer | started as sole host")
        elif not opened and private(f, r):
            # The game draws a hand over the pointer. At the button center
            # it hides "Only", so the second read could never pass. Use the
            # yellow padding below "Open", clear of both lines of text.
            opened = d.confirmed_click(normalized((354, 359)), lambda fresh: private(fresh, r))
            if not opened:
                d.aim((0.5, 0.3))
        elif not selected and mode_dialog(f, r):
            selected = d.confirmed_click((0.357, 0.55), lambda fresh: mode_dialog(fresh, r))
        run.wait(0.4)
    raise ValueError("Summer Hunt not confirmed. Check the event portal and player count.")


def replay_point(frame, reader):
    """Four-button results put Find Match where the usual Replay button sits."""
    from aa_cli.vision.results import replay_strip

    red, green, blue = frame.getpixel((240, 116))[:3]
    if (
        red >= 180
        and green >= 165
        and blue < 105
        and read_key(reader, frame, (246, 101, 377, 139), 0.6) == "replay"
    ):
        return (312, 120)
    if replay_strip(frame, reader):
        return (400, 120)
    return None


def find_point(frame, reader, *, replay=None):
    """Find Match is one button to the right of Replay on both result rows.

    Victory can omit Save for Later and center the remaining three buttons.
    Read the actual label, since other modes also show a centered Replay.
    The caller may reuse a Replay reading from this very frame only.
    """
    replay = replay or replay_point(frame, reader)
    if replay:
        x, y = replay[0] + 176, replay[1]
        if read_key(reader, frame, (x - 75, 100, x + 76, 141), 0.55) == "findmatch":
            return (x, y)
    return None


def farm(run):
    """Service each match and its rewards, re-entering only for Repeat."""
    from aa_cli.navigation.results import replay_match

    public_replay = run.multiplayer
    run.phase = "entry"
    run.navigating = True
    frame = run.desktop.capture()
    if finished(frame, run.reader):
        if run.mode != "repeat":
            return "Summer results open. Use repeat summer to replay."
        run.note("Summer | resuming from results")
        run.phase = "replay"
        run.solo = not public_replay
        try:
            replay_match(run)
        finally:
            run.solo = False
    else:
        enter_with_recovery(run, enter)
    while True:
        run.entering = run.navigating = False
        run.launched_match = True
        if run.recording is not None:
            run.recording.field_start()
        try:
            return run.play_field()
        except MatchOver as result:
            from .summer_rewards import check_summary, collecting

            with collecting(run):
                result = complete_match(run, result)
                run.note(f"Summer | {result}")
                # A verified summary can already satisfy the pearl target.
                # Decide before resetting the field or requesting a replay.
                check_summary(run)
                run.navigating = True
                if run.mode == "repeat":
                    run.reset_match()
                run.phase = "replay"
                run.solo = not public_replay
                try:
                    replay_match(run)
                finally:
                    run.solo = False
            if run.mode != "repeat":
                return str(result)
