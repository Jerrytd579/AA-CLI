"""Misty Village event menu, party handoff and verified Day or Night arrival."""

import re
from math import dist
from unicodedata import normalize

import numpy as np

from aa_cli.config.fixed import SIZE, normalized
from aa_cli.config.levels import MISTY_ROUTES
from aa_cli.desktop.control import active_time
from aa_cli.gameplay.recovery import complete_match
from aa_cli.gameplay.resume import enter_with_recovery
from aa_cli.navigation.lobby import center_modal, click_play, travel_area, walk_approach
from aa_cli.navigation.movement import WalkBlocked
from aa_cli.navigation.party import (
    await_public,
    entry_frame,
    event_press,
    friends_only,
    public,
    restrict_room,
    solo_vote,
)
from aa_cli.navigation.results import capture, continuing
from aa_cli.navigation.selector import chooser, require_clear
from aa_cli.navigation.spawn import field_wave, panel_visible
from aa_cli.vision.ballot import ballot, pair
from aa_cli.vision.field import MatchOver, blackout, loading_text
from aa_cli.vision.reading import PanelText, Word, read_key, supports_lines
from aa_cli.vision.results import result_sheet, results_controls
from aa_cli.vision.signals import central_notice, confirmed_lobby, invitation
from aa_cli.vision.signals import mode_dialog as shared_dialog
from aa_cli.vision.text import key

STAGES = ("nightstage", "daystage")
HEADING = (232, 174, 568, 201)


def requested(level):
    """Resolve only catalog stages. Auto can choose again after returning to the lobby."""
    if level == MISTY_ROUTES["misty"]:
        return STAGES
    for name in ("day", "night"):
        if level == MISTY_ROUTES[f"misty {name}"]:
            return (name + "stage",)
    raise ValueError("Choose Misty Village, Day or Night.")


def unavailable(mode, labels):
    """Distinguish a named lock from unrelated timers, other stages and shop offers."""
    if mode == "nightstage" and any(
        label in {"nightfallsin", "clearthedaystagefirst"} or re.fullmatch(r"nightfallsin[0-9]{3,6}", label)
        for label in labels
    ):
        return True
    day = mode.removesuffix("stage")
    return any(
        label in {day + suffix, mode + suffix, mode + "is" + suffix, suffix + day, suffix + mode}
        for label in labels
        for suffix in ("locked", "unavailable", "closed")
    )


def check_menu(words):
    """A lock on one card leaves the other playable. A lock dialog blocks both."""
    require_clear([w for w in words if not any(unavailable(stage, (key(w.text),)) for stage in STAGES)])


def choose(words, level):
    """Pick an available stage, preferring Night unless the command specifies Day."""
    labels = [(key(w.text), w) for w in words if 0.1 < w.x < 0.9 and 0.08 < w.y < 0.92]
    names = {name for name, _ in labels}
    if not any("mistyvillage" in name for name in names) and not {"misty", "village"} <= names:
        return None
    if names.intersection(
        {"pickteleport", "regularstages", "shop", "villageshop", "purchase", "buy", "confirm", "robux"}
    ):
        return None
    for stage in requested(level):
        mode = stage.removesuffix("stage")
        if unavailable(stage, names):
            continue
        options = (stage, mode, "play" + mode, "mistyvillage" + stage)
        for option in options:
            hits = [(w.x, w.y) for name, w in labels if name == option and w.y > 0.23]
            if len(hits) == 1:
                return option, hits[0]


def field_title(frame, reader, words, *, launched=None):
    """Read the named field, or link a Misty-only opening to its verified launch."""
    title = "".join(
        key(w.text) for w in sorted(words, key=lambda w: w.x) if 0.16 < w.x < 0.84 and w.y < 0.17
    )
    fixed = ""
    if supports_lines(reader) and getattr(frame, "size", None) == SIZE:
        fixed = read_key(reader, frame, (268, 20, 535, 46), 0.55)
    if any(label in text for text in (title, fixed) for label in ("mistyvillagestages", "bloodmoon")):
        return None
    # Roblox hides the top title for the entire start vote. Only a launch
    # that already verified the named stage may use the event's unique
    # lower-left panel. A generic ballot, mid-wave join or conflicting
    # title must never manufacture a Day/Night choice.
    if (
        launched in STAGES
        and not any(stage in text for text in (title, fixed) for stage in STAGES)
        and pair(frame)
        and read_key(reader, frame, (15, 391, 161, 419), 0.63) == "villagedefenses"
        and (vote := ballot(frame, reader))
        and vote[0] == "start"
    ):
        return launched
    if "mistyvillage" not in title and fixed not in (
        "mistyvillage",
        "mistyvillagedaystage",
        "mistyvillagenightstage",
    ):
        return None
    modes = [stage for stage in STAGES if stage in title or stage in fixed]
    if len(modes) > 1:
        return None
    return modes[0] if modes else "village"


def stage_view(run, frame, words, *, launched=None):
    """Read a field without changing the run while a second observation is pending."""
    mode = field_title(frame, run.reader, words, launched=launched)
    if not mode:
        return None
    reference = getattr(frame, "size", None) == SIZE
    if reference and (
        confirmed_lobby(frame, run.reader)
        or central_notice(frame)
        or result_sheet(frame, run.reader)
        or results_controls(frame, run.reader)
        or panel_visible(frame)
    ):
        return None
    opening = solo_vote(frame, run.reader)
    if not opening and reference and pair(frame):
        proposal = ballot(frame, run.reader)
        if not proposal or proposal[0] == "start" and not public(run):
            return None
        opening = proposal[0] == "start"
    if not opening and not field_wave(frame, run.reader):
        return None
    return mode, opening


def in_stage(run, frame, words):
    """Recognize a single Misty view for route diagnostics, including a partial title."""
    view = stage_view(run, frame, words)
    if not view or view[0] not in (*requested(run.level), "village"):
        return False
    run.frame, run.words = frame, words
    run.prestart = view[1]
    return True


def village_tile(frame, reader, panel=None):
    """Locate the event destination in the lobby picker."""
    panel = panel or PanelText(frame, reader)
    if not chooser(panel.words()):
        return False
    return bool(panel.label((185, 397, 389, 444), 0.62, "mistyvillage"))


def village_heading(panel, box):
    """Accept the exact event title with or without the displayed unit requirement.

    The level is part of the heading, never the selected stage. Keep the
    parentheses and digits so shop titles and other suffixes cannot match.
    """

    def valid(text):
        """Match the whole heading, including a possible level requirement."""
        return bool(
            re.fullmatch(
                r"mistyvillage(?:stages|\(unitlevel:?[1-9][0-9]{0,2}\+?\))?",
                # The text reader sometimes returns a full-width opening
                # parenthesis. Keep both brackets and the level mandatory.
                normalize("NFKC", text).casefold().replace(" ", ""),
            )
        )

    if box == HEADING:
        # The level suffix ends around reference x=485. Extra empty space
        # at the right made the reader drop letters when the border glowed.
        tight = panel.reader.line(panel.frame, (232, 174, 491, 201), 0.55)
        if "(" in normalize("NFKC", tight) and valid(tight):
            return True
    return valid(panel.reader.line(panel.frame, box, 0.55)) or valid(panel.single(box))


def selector(frame, reader, panel=None):
    """Read the selected stage from its named panel."""
    panel = panel or PanelText(frame, reader)
    if not village_heading(panel, HEADING):
        return None
    mode = panel.label((388, 215, 519, 246), 0.62, *STAGES)
    if mode and panel.label((358, 420, 443, 456), 0.68, "select"):
        return mode


def stage_menu(frame, reader, panel=None):
    """Check for the Misty Village event heading."""
    panel = panel or PanelText(frame, reader)
    return bool(panel.label((211, 214, 581, 261), 0.6, "mistyvillagestages"))


def mode_dialog(frame, reader, panel=None):
    """The three-option Misty dialog has Play Here on the left."""
    panel = panel or PanelText(frame, reader)
    return shared_dialog(frame, reader, panel=panel)


def village_prompt(frame, reader, panel=None):
    """Return None for no prompt, False for an unrelated prompt and True for Misty."""
    panel = panel or PanelText(frame, reader)
    if not mode_dialog(frame, reader, panel):
        return None
    # The dialog can cover the bottom of the event name. Only use the
    # second name inside the Select World panel, with the selector behind it.
    return village_heading(panel, (225, 171, 490, 196)) or bool(
        panel.label((634, 169, 768, 206), 0.65, "selectworld")
        and panel.label((626, 207, 732, 235), 0.65, "mistyvillage")
        and panel.label((358, 420, 443, 456), 0.68, "select")
    )


def event_direction(frame):
    """Use the horizontal event marker to choose forward or diagonal movement."""
    r, g, b = np.asarray(frame.crop((100, 70, 690, 185)).convert("RGB")).transpose(2, 0, 1)
    _, xs = np.nonzero((r > 230) & (g > 140) & (g < 230) & (b < 90))
    if len(xs) < 1400:
        return None
    center = 100 + np.median(xs)
    return "WD" if center > 530 else "WA" if center < 270 else "W"


def village_clock(frame):
    """Recognize the gold and blue clock that stays visible behind the Misty tree."""
    r, g, b = np.asarray(frame.crop((16, 62, 85, 132)).convert("RGB")).transpose(2, 0, 1)
    gold = (r > 110) & (g > 55) & (g < 175) & (b < 95)
    blue = (b > 40) & (r < 92) & (g < 100) & (b > r)
    digits = (r > 175) & (g > 175) & (b > 175)
    return bool(gold.sum() >= 400 and blue.sum() >= 400 and digits.sum() >= 60)


def approach_event(run):
    """Walk only after teleport. Recheck the event sign and stop as soon as a menu arrives."""
    r = run.reader

    def arrived(panel):
        """Stop before another hold on a menu or an interrupted view."""
        frame = panel.frame
        if menu_state(frame, r, panel) or mode_dialog(frame, r, panel):
            return True
        if (
            central_notice(frame)
            or invitation(frame)
            or panel_visible(frame)
            or center_modal(frame, on_path=village_clock(frame))
        ):
            raise WalkBlocked("Misty Village approach interrupted by another panel.")
        return False

    def settled():
        """Wait through loading, including a delayed fade between the two holds."""
        for _ in range(30):
            frame = capture(run)
            if not blackout(frame):
                # A visible stage menu ends the approach. Let the selector
                # dismiss any ad there once all movement keys are up.
                if invitation(frame) and not stage_menu(frame, r):
                    frame = entry_frame(run)
                words = r(frame)
                if not chooser(words) and not loading_text(words):
                    check_menu(words)
                    return PanelText(frame, r, words)
            run.wait(0.4)
        raise WalkBlocked("Misty teleport did not settle. Walking withheld.")

    panel = settled()
    if arrived(panel):
        return
    direction = event_direction(panel.frame)
    if direction:
        steps = [(direction, 1.3)]
        if direction != "W":
            steps.append((direction, 0.65))
        steps.append(("W", 0.9))
    else:
        # Default Roblox heading faces away from the entrance.
        steps = [("SD", 1.8), ("D", 0.95)]
    run.note("Misty Village | walking to Play Event | " + " then ".join(k for k, _ in steps))
    index = 0
    while index < len(steps):
        before = panel.frame
        index = walk_approach(run, steps, index, before, heading=event_direction, landmark=village_clock)
        run.wait(0.22)
        panel = settled()
        reached = arrived(panel)
        run.walk_monitor.record(
            getattr(run.desktop, "last_walk", None), before, panel.frame, selector=reached
        )
        if reached:
            return
    # A slow dialog should not cause a second approach or a camera drag.
    for _ in range(8):
        run.wait(0.3)
        if arrived(settled()):
            return
    raise WalkBlocked("Misty Village stage menu not confirmed after walking. Camera unchanged.")


def portal_mode(f, r, panel=None):
    """Identify the selected stage in the event confirmation dialog."""
    panel = panel or PanelText(f, r)
    if not panel.label((276, 215, 529, 265), 0.55, "openportal"):
        return None
    title = panel.label((277, 293, 522, 323), 0.55, "portaltodaystage", "portaltonightstage")
    return title[8:] if title else None


def host_mode(f, r, panel=None):
    """Require a single player and a named stage in the six-player host panel."""
    panel = panel or PanelText(f, r)
    if (
        panel.label((167, 303, 196, 324), 0.60, "1/6", count=True)
        and panel.label((59, 339, 149, 362), 0.60, "youhost")
        and panel.label((21, 230, 157, 262), 0.60, "mistyvillage")
        and panel.label((340, 445, 460, 483), 0.60, "start")
    ):
        return panel.label((24, 260, 114, 281), 0.60, *STAGES) or None
    return None


def menu_state(frame, reader, panel=None):
    """Name a specific resumable event screen and its stage, if already chosen."""
    panel = panel or PanelText(frame, reader)
    for name, detect in (("host", host_mode), ("portal", portal_mode), ("selector", selector)):
        if mode := detect(frame, reader, panel):
            return name, mode
    if stage_menu(frame, reader, panel):
        return "stages", None
    return None


def stage_choice(frame, reader, level, words=None):
    """Read the requested event tile and lock status from one view in reference pixels."""
    words = reader(frame) if words is None else words
    check_menu(words)
    labels = {key(w.text) for w in words if 0.10 < w.x < 0.90 and 0.08 < w.y < 0.92}
    if labels.intersection(
        {
            "shop",
            "purchase",
            "villageshop",
            "robux",
            "buy",
            "confirm",
            "pickteleport",
            "locked",
            "unavailable",
            "regularstages",
        }
    ):
        return None
    if stage_menu(frame, reader, PanelText(frame, reader, words)) and frame.size == SIZE:
        # The Night tile also has an icon-only lock in the older two-card layout.
        tile = np.asarray(frame.crop((420, 284, 510, 328)).convert("RGB"))
        locked = (tile.min(2) > 185).sum() > 170
        for mode in requested(level):
            if unavailable(mode, labels) or (mode == "nightstage" and locked):
                continue
            return mode, normalized((465 if mode == "nightstage" else 335, 336))
        return "locked", None
    action = choose(words, level)
    if action:
        label, point = action
        return ("nightstage" if "night" in label else "daystage"), point


def select_stage(run, choice):
    """Send one selection only if the same stage is still available on hover."""
    mode, point = choice
    if mode == "locked":
        run.wait(0.35)
        probe = stage_choice(capture(run), run.reader, run.level)
        if probe and probe[0] == "locked":
            raise ValueError("Requested Misty stage unavailable. Check Day clearance and the event menu.")
        return False

    def unchanged(frame):
        """A new lock, different stage or moved tile invalidates this choice."""
        again = stage_choice(frame, run.reader, run.level)
        return again and again[0] == mode and dist(point, again[1]) < 0.012 and continuing(run)

    if event_press(run, point, unchanged):
        run.note(f"Misty Village | selected {mode}")
        return True
    return False


def launch(run, mode):
    """Submit each menu once. Only the selected stage can pass the private portal or host."""
    r = run.reader
    if mode not in requested(run.level):
        raise ValueError("Wrong Misty stage selected")
    # Day and Night slide into place. Re-read an incomplete screen without
    # selecting another tile or accepting a different named stage.
    for attempt in range(3):
        if attempt:
            run.wait(0.20)
        frame = entry_frame(run)
        panel = PanelText(frame, r)
        check_menu(panel.words())
        screen = menu_state(frame, r, panel)
        if screen and screen[1]:
            if screen[1] != mode:
                raise ValueError("Misty selection changed before launch.")
            break
    else:
        raise WalkBlocked("Misty selector is still obscured. Waiting for a clear event menu.")
    if screen[0] == "selector":
        if not continuing(run):
            raise InterruptedError("Finished before Misty party setup")
        private_party = not public(run)
        # A resumed worker can start with the pointer covering the checkbox.
        run.desktop.aim((0.51, 0.52))
        run.desktop.nudge()
        restrict_room(
            run, private=private_party, selector=lambda f: continuing(run) and selector(f, r) == mode
        )

        def ready(f):
            """Repeat the party restriction and exact stage check at the Select button."""
            run.frame = f
            panel = PanelText(f, r)
            check_menu(panel.words())
            return selector(f, r, panel) == mode and friends_only(f, r) is private_party

        # The live capture includes Roblox's pointer. Aim at blank padding
        # inside each button (800 × 600 reference pixels) so the final
        # hover check can still read Select, Open (Friends Only) and Start.
        if not event_press(run, normalized((436, 443)), ready):
            raise ValueError("Misty stage or party setting changed. Select withheld.")
    elif public(run):
        raise ValueError("Misty is already in a local room. Find Match requires the stage selector.")
    if public(run):
        await_public(run)
        return
    local_sent = opened = False

    def private(f, panel=None):
        """Require both parts of the restricted portal label and the selected stage."""
        panel = panel or PanelText(f, r)
        return (
            continuing(run)
            and portal_mode(f, r, panel) == mode
            and panel.label((335, 333, 465, 353), 0.52, "openfriends")
            and panel.label((352, 351, 452, 372), 0.52, "only")
        )

    deadline = active_time(run) + 24
    while active_time(run) < deadline:
        run.wait(0.35)
        f = entry_frame(run)
        if blackout(f):
            continue
        if not continuing(run):
            raise InterruptedError("Finished before the Misty launch")
        panel = PanelText(f, r)
        if central_notice(f):
            check_menu(panel.words())
        portal = portal_mode(f, r, panel)
        host = host_mode(f, r, panel)
        if any(stage and stage != mode for stage in (portal, host)):
            raise ValueError("Misty stage changed during room setup. Start withheld.")
        if portal:
            if not opened and private(f, panel):
                opened = event_press(run, normalized((450, 361)), private)
                if opened:
                    run.note(f"Misty Village | private portal {mode}")
        elif host:
            if event_press(run, normalized((466, 465)), lambda fresh: host_mode(fresh, r) == mode):
                run.note(f"Misty Village | solo {mode} started")
                return
        elif not local_sent and not opened and mode_dialog(f, r, panel):
            local_sent = event_press(run, normalized((286, 326)), lambda fresh: mode_dialog(fresh, r))
        elif solo_vote(f, r):
            return
    raise ValueError("Misty Village solo host unconfirmed")


def arrival_words(frame, reader):
    """Read the wide title strip after a named launch, without scanning the entire map.

    The start countdown runs during recognition. The fixed title, vote,
    party size and Village Defenses panel still have their own checks in
    stage_view. A second, wider title catches a conflicting stage name.
    """
    if not supports_lines(reader) or getattr(frame, "size", None) != SIZE:
        return reader(frame)
    title = reader.line(frame, (134, 15, 666, 49), 0.55)
    return [Word(title, 0.5, 0.05)] if title else []


def confirm_field(run, frame, words, expected=None, *, quick=False):
    """Bind the field only after two independent observations of the same stage."""
    first = stage_view(run, frame, words, launched=expected)
    if not first or first[0] not in STAGES:
        return False
    run.wait(0.25)
    fresh = capture(run)
    if blackout(fresh):
        return False
    current = arrival_words(fresh, run.reader) if quick else run.reader(fresh)
    second = stage_view(run, fresh, current, launched=expected)
    if not second or second[0] != first[0]:
        return False
    mode, opening = second
    if mode not in requested(run.level) or (expected and mode != expected):
        raise ValueError("Wrong Misty stage confirmed. Gameplay withheld.")
    run.frame, run.words = fresh, current
    run.prestart, run.misty_stage = opening, mode
    run.note(f"Misty Village | {mode} confirmed twice")
    return True


def wait_stage(run, mode):
    """Verify the named field after either the local or public join finishes."""
    deadline = active_time(run) + 115
    field_since = None
    while active_time(run) < deadline:
        frame = entry_frame(run)
        # Loading scenes have no usable field. Reading chat and the entire
        # lobby here consumed much of the opening vote in the Day recording.
        if not blackout(frame):
            voting = pair(frame)
            if voting or field_wave(frame, run.reader):
                if field_since is None:
                    field_since = active_time(run)
                # A joined wave may need a wider text search for a split title.
                quick = bool(voting) or active_time(run) - field_since < 3
                words = arrival_words(frame, run.reader) if quick else run.reader(frame)
                if confirm_field(run, frame, words, mode, quick=quick):
                    return
        run.wait(0.5)
    raise ValueError("Misty Village stage was not confirmed")


def enter(run):
    """Take the closest verified entry point and keep one stage through this launch."""
    r = run.reader
    for _ in range(60):
        frame = entry_frame(run)
        if not blackout(frame):
            words = r(frame)
            if not loading_text(words):
                break
        run.wait(0.5)
    else:
        raise WalkBlocked("Waiting for Misty Village to load.")
    if confirm_field(run, frame, words):
        return
    check_menu(words)
    panel = PanelText(frame, r, words)
    prompt = village_prompt(frame, r, panel)
    if prompt is not None:
        if not prompt or not event_press(run, normalized((591, 206)), lambda f: village_prompt(f, r)):
            raise ValueError("Unverified mode dialog. Open Misty Village Stages.")
        run.wait(0.5)
        frame = entry_frame(run)
        panel = PanelText(frame, r)
    ready = menu_state(frame, r, panel)
    if not ready and confirmed_lobby(frame, r) and not chooser(panel.words()):
        click_play(run)
        run.wait(0.45)
        frame = entry_frame(run)
        panel = PanelText(frame, r)
        ready = menu_state(frame, r, panel)
    if not ready and village_tile(frame, r, panel):
        if not event_press(run, normalized((287, 384)), lambda f: village_tile(f, r)):
            raise ValueError("Misty Village teleport changed")
        run.note("Misty Village | Play teleport selected")
        run.wait(2)
        approach_event(run)
    elif not ready and confirmed_lobby(frame, r) and not chooser(panel.words()):
        travel_area(run, "Misty Village")
        run.wait(1)
        approach_event(run)
    selected = None
    deadline = active_time(run) + 90
    while active_time(run) < deadline:
        if not continuing(run):
            raise InterruptedError("Finished before the next Misty match")
        frame = entry_frame(run)
        if blackout(frame):
            run.wait(0.45)
            continue
        panel = PanelText(frame, r)
        menu = menu_state(frame, r, panel)
        if menu and menu[1]:
            mode = menu[1]
            if selected and mode != selected:
                raise ValueError("Misty tile and confirmation disagree. Launch withheld.")
            launch(run, mode)
            return wait_stage(run, mode)
        words = panel.words()
        if confirm_field(run, frame, words, selected):
            return
        check_menu(words)
        if not selected:
            action = stage_choice(frame, r, run.level, words)
            if action and select_stage(run, action):
                selected = action[0]
                # A lingering menu is not permission to select a second tile.
                deadline = active_time(run) + 20
        run.wait(0.45)
    if selected:
        raise ValueError("Misty stage selected but confirmation did not arrive. No second press sent.")
    raise WalkBlocked("Misty Village stage menu not confirmed. Waiting for the lobby or event menu.")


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
            if run.mode != "repeat" or not continuing(run):
                return str(result)
            run.reset_match()
            run.note(f"Misty Village | starting match {run.completed + 1}")
