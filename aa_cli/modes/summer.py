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
from aa_cli.navigation.party import solo_vote
from aa_cli.vision.field import MatchOver
from aa_cli.vision.reading import read_key
from aa_cli.vision.text import key


def host(f, r):
    """Check the event title and host information before using a local room."""
    return (
        read_key(r, f, (22, 255, 178, 282), 0.5) == "summerhunt"
        and r.line(f, (167, 303, 196, 324), 0.5).strip() == "1/6"
        and read_key(r, f, (59, 339, 149, 362), 0.5) == "youhost"
    )


CENTERS = (222, 400, 578)


def timer_visible(frame):
    """Fast interrupt signal only. Voting still requires the ballot and three cards."""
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
    if min(dark[:2].max(), dark[2:].max()) < 0.94:
        return False
    red, green, blue = bar[4].T
    filled = (red < 88) & (green > 120) & (green < 190) & (blue > 185)
    empty = (bar[4].min(axis=1) >= 10) & (bar[4].max(axis=1) < 45)
    # A uniformly dark loading screen is not an empty countdown.
    return bool(
        (filled | empty).mean() >= 0.94 and (filled.any() or edges.mean(axis=1).min() + 5 < blue.mean())
    )


def vote_caption(frame, r):
    """Look for the voting instruction near the bottom of the three cards."""
    caption = read_key(r, frame, (263, 449, 537, 484), 0.45)
    # On a crowded ballot the very first character can be clipped.
    return "vote" in caption or "oteendsin" in caption or "playersvoting" in caption


def prompt(frame, r):
    """Confirm an event vote using the dialog header and voting indicators."""
    crop = np.asarray(frame.crop((318, 151, 482, 178)).convert("RGB"))
    timer = timer_visible(frame)
    if (crop.min(2) > 225).sum() < 140:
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


def settled(frame):
    """Require all three cards to finish appearing before comparing their rewards."""
    return all(counter_height(frame, x) for x in CENTERS)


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


def offers(frame, r):
    """Read each card into a category, pearl bonus, horizontal center and original title."""
    rows = []
    for x in CENTERS:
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


def vote(run, frame):
    """Service the whole ballot on the gameplay worker, then reacquire the field."""
    r, d = run.reader, run.desktop
    if not prompt(frame, r):
        return False
    from aa_cli.gameplay.direct import close_selected, panel

    if panel(frame):
        close_selected(run, frame)
        frame = d.capture()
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
    confirmed = False
    limit = active_time(run) + 17
    misses = 0
    while active_time(run) < limit:
        if panel(frame):
            close_selected(run, frame)
            frame = d.capture()
            continue
        if not sent and settled(frame) and prompt(frame, r):
            choice = pick(offers(frame, r), order)
            if choice:
                group, bonus, x, title = choice

                def same(f):
                    """Re-evaluate the chosen card on a fresh frame to catch changing offers."""
                    if panel(f) or not settled(f) or not prompt(f, r):
                        return False
                    other = pick(offers(f, r), order)
                    return other is not None and other[:3] == choice[:3]

                sent = d.confirmed_click((x / 800, 0.59), same)
                if sent:
                    label = CARD_NAMES[group] if group != "other" else title
                    run.note(f"Summer | selected {label} (+{bonus}% pearls)")
                    run.wait(0.18)
        if sent and not confirmed:

            def ready(f):
                """Require the confirmation dialog with both the vote and cancel controls."""
                return (
                    prompt(f, r)
                    and read_key(r, f, (281, 480, 396, 514), 0.5) == "vote"
                    and read_key(r, f, (409, 480, 521, 514), 0.5) == "cancel"
                )

            current = d.capture()
            if ready(current):
                confirmed = d.confirmed_click((0.422, 0.829), ready)
                if confirmed:
                    run.note("Summer | pressed Vote")
        run.wait(0.18)
        frame = d.capture()
        if prompt(frame, r):
            misses = 0
        else:
            misses += 1
            if misses >= 2:
                if not sent:
                    run.note("Summer | no readable pick before ballot closed")
                return True
    raise ValueError("Summer ballot stayed open. Gameplay paused.")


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


def active(f, r):
    """Recognize a Summer Hunt already in progress by the match heading."""
    return "summerhunt" in read_key(r, f, (184, 15, 619, 50), 0.48)


def enter(run):
    """Follow the appropriate route from an event tile, room prompt or active match."""
    from aa_cli.navigation.lobby import click_play
    from aa_cli.navigation.party import join_public, public
    from aa_cli.navigation.spawn import field_wave
    from aa_cli.vision.signals import confirmed_lobby, mode_dialog

    d, r = run.desktop, run.reader
    f = d.capture()
    if not (host(f, r) or private(f, r) or active(f, r) or mode_dialog(f, r)):
        if not tile(f, r) and confirmed_lobby(f, r):
            click_play(run)
            run.wait(0.4)
        if not d.confirmed_click((0.645, 0.403), lambda fresh: tile(fresh, r)):
            raise ValueError("Open Play in the lobby or the Summer Hunt portal.")
        run.note("Summer | walking to the event portal")
        run.wait(1.7)
        for keys, duration in (("W", 1.4), ("WA", 1.2), ("W", 1.25), ("W", 0.45)):
            if mode_dialog(d.capture(), r):
                break
            d.walk(keys, duration)
            run.wait(0.3)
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


def find_point(frame, reader):
    """Identify the public return control on the four-button Summer result row."""
    if replay_point(frame, reader) != (312, 120):
        return None
    if read_key(reader, frame, (413, 100, 564, 141), 0.55) == "findmatch":
        return (488, 120)
    return None


def farm(run):
    """Service each match and its rewards, re-entering only for Repeat."""
    from aa_cli.navigation.results import replay_match

    public_replay = run.multiplayer
    run.phase = "entry"
    run.navigating = True
    frame = run.desktop.capture()
    if active(frame, run.reader) and replay_point(frame, run.reader):
        if run.mode != "repeat":
            return "Summer results open. Use repeat summer to replay."
        run.note("Summer | resuming from results")
        run.phase = "replay"
        run.solo = not public_replay
        replay_match(run)
        run.solo = False
    else:
        enter(run)
    while True:
        run.entering = run.navigating = False
        run.launched_match = True
        if run.recording is not None:
            run.recording.field_start()
        try:
            return run.play_field()
        except MatchOver as result:
            run.completed += 1
            run.save_match(result)
            run.note(f"Summer | {result}")
            run.navigating = True
            if run.mode == "repeat":
                run.reset_match()
            run.phase = "replay"
            run.solo = not public_replay
            replay_match(run)
            run.solo = False
            if run.mode != "repeat":
                return str(result)
