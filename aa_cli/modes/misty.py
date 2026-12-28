"""Misty Village event menu and repeat route."""

from aa_cli.config.fixed import SIZE, normalized
from aa_cli.desktop.control import active_time
from aa_cli.gameplay.recovery import complete_match
from aa_cli.gameplay.resume import enter_with_recovery
from aa_cli.navigation.lobby import click_play, travel_area
from aa_cli.navigation.movement import WalkBlocked, checked_walk
from aa_cli.navigation.party import solo_vote
from aa_cli.navigation.selector import chooser
from aa_cli.navigation.spawn import field_wave
from aa_cli.vision.field import MatchOver, blackout
from aa_cli.vision.reading import read_key, supports_lines
from aa_cli.vision.signals import confirmed_lobby, mode_dialog
from aa_cli.vision.text import key


def choose(words, level, selected=False):
    """Pick an available stage, preferring Night unless the command specifies Day."""
    labels = [(key(w.text), w) for w in words if 0.1 < w.x < 0.9 and 0.08 < w.y < 0.92]
    names = {name for name, _ in labels}
    if not any("mistyvillage" in name for name in names) and not {"misty", "village"} <= names:
        return None
    if names.intersection(
        {"pickteleport", "regularstages", "shop", "villageshop", "purchase", "buy", "confirm", "robux"}
    ):
        return None
    preferred = ("night", "day") if level == "Misty Village" else ("night" if "Night" in level else "day",)
    for mode in preferred:
        if mode + "locked" in names or mode + "unavailable" in names:
            continue
        options = (
            ("start", "play", "enter")
            if selected
            else (mode + "stage", mode, "play" + mode, "mistyvillage" + mode + "stage")
        )
        for option in options:
            hits = [(w.x, w.y) for name, w in labels if name == option and w.y > 0.23]
            if len(hits) == 1:
                return option, hits[0]


def in_stage(run, frame, words):
    """Check the stage identity and match controls after teleportation."""
    title = "".join(
        key(w.text) for w in sorted(words, key=lambda w: w.x) if 0.16 < w.x < 0.84 and w.y < 0.17
    )
    if supports_lines(run.reader) and getattr(frame, "size", None) == SIZE:
        fixed = read_key(run.reader, frame, (268, 20, 535, 46), 0.55)
        if fixed in ("mistyvillagedaystage", "mistyvillagenightstage"):
            title = fixed
    if "mistyvillage" not in title:
        return False
    if "Night" in run.level and "daystage" in title:
        return False
    if "Day" in run.level and "nightstage" in title:
        return False
    opening = solo_vote(frame, run.reader)
    if not opening and not field_wave(frame, run.reader):
        return False
    run.frame, run.words = frame, words
    run.prestart = opening
    return True


def village_tile(frame, reader):
    """Locate the event destination in the lobby picker."""
    if not chooser(reader(frame)):
        return False
    return read_key(reader, frame, (185, 397, 389, 444), 0.62) == "mistyvillage"


def selector(frame, reader):
    """Read the selected stage from its named panel."""
    if not read_key(reader, frame, (232, 174, 568, 201), 0.55).startswith("misty"):
        return None
    mode = read_key(reader, frame, (388, 215, 519, 246), 0.62)
    if (
        mode in ("daystage", "nightstage")
        and read_key(reader, frame, (358, 420, 443, 456), 0.68) == "select"
    ):
        return mode


def stage_menu(frame, reader):
    """Check for the Misty Village event heading."""
    return read_key(reader, frame, (211, 214, 581, 261), 0.6) == "mistyvillagestages"


def event_direction(frame):
    """Use the horizontal event marker to choose forward or diagonal movement."""
    import numpy as np

    a = np.asarray(frame.convert("RGB"))
    r, g, b = a[70:185, 100:690].transpose(2, 0, 1)
    _, xs = np.nonzero((r > 230) & (g > 140) & (g < 230) & (b < 90))
    if len(xs) < 1400:
        return None
    center = 100 + np.median(xs)
    return "WD" if center > 530 else "WA" if center < 270 else "W"


def approach_event(run):
    """Walk from the Misty teleport without changing camera pitch, yaw or zoom."""
    d = run.desktop

    def arrived(frame):
        """Recognize the destination before sending another walking input."""
        return stage_menu(frame, run.reader) or selector(frame, run.reader)

    frame = d.capture()
    if arrived(frame):
        return
    direction = event_direction(frame)
    if direction:
        # Preserve the older approach when already facing the event sign.
        steps = [(direction, 1.3)]
        if direction != "W":
            steps.append((direction, 0.65))
        steps.append(("W", 0.9))
    else:
        # At the default Roblox heading the entrance is behind and right.
        steps = [("SD", 1.8), ("D", 0.95)]
    run.note("Misty Village | walking to Play Event | " + " then ".join(k for k, _ in steps))
    for keys, seconds in steps:
        checked_walk(run, keys, seconds)
        run.wait(0.35)
        if arrived(d.capture()):
            return
    for _ in range(4):
        run.wait(0.3)
        if arrived(d.capture()):
            return
    raise WalkBlocked("Misty Village stage menu not confirmed after walking. Camera unchanged.")


def portal_mode(f, r):
    """Identify the selected stage in the event confirmation dialog."""
    if read_key(r, f, (276, 215, 529, 265), 0.55) != "openportal":
        return None
    title = read_key(r, f, (277, 293, 522, 323), 0.55)
    if title in ("portaltodaystage", "portaltonightstage"):
        return title[8:]


def host_mode(f, r):
    """Require a single player and a named stage in the six-player host panel."""
    if (
        r.line(f, (167, 303, 196, 324), 0.60).replace(" ", "") != "1/6"
        or read_key(r, f, (59, 339, 149, 362), 0.60) != "youhost"
        or read_key(r, f, (21, 230, 157, 262), 0.60) != "mistyvillage"
        or read_key(r, f, (340, 445, 460, 483), 0.60) != "start"
    ):
        return None
    mode = read_key(r, f, (24, 260, 114, 281), 0.60)
    return mode if mode in ("daystage", "nightstage") else None


def launch(run, mode):
    """Follow the selected local or public route without switching stage types."""
    from aa_cli.navigation.party import await_public, public, restrict_room

    d, r = run.desktop, run.reader
    if ("Night" in run.level and mode != "nightstage") or ("Day" in run.level and mode != "daystage"):
        raise ValueError("Wrong Misty stage selected")
    initial = d.capture()
    if not host_mode(initial, r) and not portal_mode(initial, r):
        restrict_room(run, private=not public(run))
        if not d.confirmed_click((0.5, 0.73), lambda f: selector(f, r) == mode):
            raise ValueError("Misty stage changed")
    if public(run):
        return await_public(run)
    sent = opened = False

    def private(f):
        """Require the intended stage and the restricted room option on the same frame."""
        return (
            portal_mode(f, r) == mode
            and read_key(r, f, (335, 333, 465, 353), 0.52).startswith("openfriends")
            and read_key(r, f, (352, 351, 452, 372), 0.52) == "only"
        )

    for _ in range(24):
        run.wait(0.4)
        f = d.capture()
        if not opened and private(f):
            opened = d.confirmed_click((0.5, 0.585), private)
            if opened:
                run.note(f"Misty Village | private portal {mode}")
            continue
        if host_mode(f, r) == mode:
            if d.confirmed_click((0.5, 0.775), lambda fresh: host_mode(fresh, r) == mode):
                run.note(f"Misty Village | solo {mode} started")
                return
        elif not sent and mode_dialog(f, r):
            sent = d.confirmed_click(normalized((286, 326)), lambda fresh: mode_dialog(fresh, r))
        elif solo_vote(f, r):
            return
    raise ValueError("Misty Village solo host unconfirmed")


def enter(run):
    """Navigate from the current lobby or event menu until the chosen field loads."""
    from aa_cli.navigation.party import join_public, public

    frame = run.desktop.capture()
    if in_stage(run, frame, run.reader(frame)):
        run.note("Misty Village | attached to requested stage")
        return
    if mode_dialog(frame, run.reader) and read_key(
        run.reader, frame, (225, 171, 490, 196), 0.55
    ).startswith("misty"):
        run.desktop.confirmed_click(normalized((591, 206)), lambda f: mode_dialog(f, run.reader))
        run.wait(0.5)
        frame = run.desktop.capture()
    ready = (
        host_mode(frame, run.reader)
        or portal_mode(frame, run.reader)
        or selector(frame, run.reader)
        or stage_menu(frame, run.reader)
    )
    if not ready and confirmed_lobby(frame, run.reader) and not chooser(run.reader(frame)):
        click_play(run)
        run.wait(0.45)
        frame = run.desktop.capture()
    if not ready and village_tile(frame, run.reader):
        if not run.desktop.confirmed_click(normalized((287, 384)), lambda f: village_tile(f, run.reader)):
            raise ValueError("Misty Village teleport changed")
        run.note("Misty Village | Play teleport selected")
        run.wait(2)
        approach_event(run)
    elif not ready and confirmed_lobby(frame, run.reader) and not chooser(run.reader(frame)):
        travel_area(run, "Misty Village")
        run.wait(1)
    deadline = active_time(run) + 90
    selected = False
    while active_time(run) < deadline:
        frame = run.desktop.capture()
        if blackout(frame):
            run.wait(0.45)
            continue
        mode = host_mode(frame, run.reader) or portal_mode(frame, run.reader) or selector(frame, run.reader)
        if mode:
            launch(run, mode)
            if public(run):
                return
            selected = True
            break
        if stage_menu(frame, run.reader):
            import numpy as np

            locked = (np.asarray(frame.convert("RGB"))[284:328, 420:510].min(2) > 185).sum() > 170
            if locked and "Night" in run.level:
                raise ValueError("Night unavailable. Clear Day first.")
            x = 335 if locked or "Day" in run.level else 465
            run.desktop.confirmed_click((x / 800, 0.56), lambda f: stage_menu(f, run.reader))
            run.wait(0.8)
            continue
        if public(run) and join_public(run):
            return
        words = run.reader(frame)
        if in_stage(run, frame, words):
            return
        action = choose(words, run.level, selected)
        if action and not (public(run) and selected):

            def stable(f):
                """Ensure the expected button is still close to its original position."""
                hit = choose(run.reader(f), run.level, selected)
                return (
                    hit
                    and hit[0] == action[0]
                    and max(abs(a - b) for a, b in zip(hit[1], action[1])) < 0.01
                )

            if run.desktop.confirmed_click(action[1], stable):
                run.note(f"Misty Village | {action[0]}")
                if selected:
                    break
                selected = True
        run.wait(0.65)
    if selected:
        # Loading time is independent of OCR throughput.
        deadline = active_time(run) + 115
        while active_time(run) < deadline:
            frame = run.desktop.capture()
            if not blackout(frame):
                if in_stage(run, frame, []):
                    run.words = run.reader(frame)
                    return
                if in_stage(run, frame, run.reader(frame)):
                    return
            run.wait(0.5)
    raise ValueError("Misty Village stage was not confirmed")


def farm(run):
    """Reuse the common match loop and lobby return, resetting the field for Repeat."""
    from aa_cli.navigation.results import return_lobby

    while True:
        run.phase = "entry"
        run.navigating = True
        enter_with_recovery(run, enter)
        run.entering = run.navigating = False
        run.launched_match = True
        if run.recording is not None:
            run.recording.field_start()
        try:
            return run.play_field()
        except MatchOver as result:
            result = complete_match(run, result)
            run.note(f"Misty Village | match {run.completed} ended | {result}")
            return_lobby(run)
            if run.mode != "repeat":
                return str(result)
            run.reset_match()
            run.note(f"Misty Village | starting match {run.completed + 1}")
