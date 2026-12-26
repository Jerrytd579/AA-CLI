"""Coordinate one trip from lobby or room to an active match.

The run owns the last screenshot and user options. Lobby handles travel,
selector chooses a world and act, and party checks who can join. This module
chooses which step comes next and hands control back when the match loads.
Reward collection and repeating a finished level live in results.
"""

import re
import time

from aa_cli.config.fixed import MAP_ROWS, PLAY_HERE, SELECT, START, normalized, reference_pixel
from aa_cli.config.levels import PORTALS
from aa_cli.navigation.lobby import (
    fixed_hall,
    lobby_read,
    mark_route,
    navigation_press,
    travel_area,
)
from aa_cli.navigation.party import (
    NO_FIND_MATCH,
    find_match,
    fixed_start,
    join_public,
    play_here_visible,
    public,
    restrict_room,
    solo_host,
    travelling,
)
from aa_cli.navigation.selector import (
    Target,
    act_row,
    check_selection,
    controls_in_menu,
    label,
    require_clear,
    room_menu,
    scroll_selector,
    select_fixed,
    selected_act,
    selector_title,
    vote_button,
    world_heading,
    world_thumb,
)
from aa_cli.vision.ballot import pair
from aa_cli.vision.reading import Word, is_reference_frame, supports_lines
from aa_cli.vision.ryn import STORY_CONFIRM, STORY_PLAY_HERE, locate, menu_scroll_hint
from aa_cli.vision.signals import FIELD, confirmed_lobby, invitation, lobby_surface

from .spawn import countdown, field_wave, gear_visible


def launch_control(run, words):
    """Follow Select → Play Here → Start, including clients that skip a step."""
    menu = controls_in_menu(words)
    if public(run):
        point = find_match(run.frame, run.reader)
        if point:
            return 2, point, "Find Match"
        if label(menu, "play here", "find match", "find a match", "start"):
            return None
    play_here = label(menu, "play here")
    if play_here:
        return 2, STORY_PLAY_HERE if getattr(run, "ryn_selector", False) is True else PLAY_HERE, "Play Here"
    # launch_scan emits the exact host position after checking Start and Cancel.
    button = label(menu, "start", "start game", "start match")
    if (
        button
        and is_reference_frame(run.frame)
        and abs(button.x * 800 - 400) < 45
        and abs(button.y * 600 - 465) < 18
    ):
        return 3, START, "Start the selected match"
    start = locate(run.frame, "StartStoryButton")
    if start:
        # Our masks already report client coordinates, without window chrome.
        return 3, reference_pixel((start.x, start.y)), "Start the selected match"
    if button:
        return 3, START, "Start the selected match"
    if room_menu(words, run.frame) or label(menu, "confirm", "select", "select stage"):
        return (
            1,
            STORY_CONFIRM if getattr(run, "ryn_selector", False) is True else SELECT,
            "Confirm selected stage",
        )
    return None


def launch_scan(run, frame, step, poll):
    """Small action labels while the launch dialog advances. No guessed clicks."""
    reader = run.reader
    if not is_reference_frame(frame) or not supports_lines(reader):
        return None
    if step == 0 and isinstance(getattr(run, "level", None), str) and run.level.endswith(" Infinite"):
        # Read the selected detail pane only when its title, act, enabled
        # Select control, and side list independently agree.
        target = Target.parse(run.level)
        if world_thumb(frame) is not None and not invitation(frame):
            title = reader.line(frame, (232, 174, 568, 201), 0.78).split("(")[0].strip()
            mode = reader.line(frame, (388, 215, 519, 246), 0.75)
            button = reader.line(frame, (358, 420, 443, 456), 0.75)
            r, g, b = frame.getpixel((350, 437))[:3]
            if (
                title.casefold() == target.name.casefold()
                and mode.lower().replace(" ", "") == "infinitemode"
                and button.casefold() == "select"
                and g > 145
                and max(r, b) < 135
            ):
                return [Word(title, 0.45, 0.31), Word(mode, 0.56, 0.38), Word("Select", 0.5, 0.73)]
    if step == 1 and reader.line(frame, (278, 339, 396, 373), 0.75).lower().replace(" ", "") == "playhere":
        return [Word("Play Here", 0.42, 0.54)]
    if step == 2 and (fixed_start(frame, reader) or locate(frame, "StartStoryButton")):
        return [Word("Start", 0.50, 0.775)]
    if lobby_surface(frame) or locate(frame, "ModeCancel"):
        return None
    field = field_wave(frame, reader)
    if field:
        return field
    if pair(frame) and (locate(frame, "VoteStart") or locate(frame, "VoteStartLaptop")):
        return [Word("Vote start", 0.5, 0.09)]
    if step >= 3:
        if locate(frame, "StartStoryButton"):
            return [Word("Start", 0.50, 0.775)]
        # A missing HUD is common during server transfer. Don't run a full
        # detector on every animated frame. Periodically check for errors.
        if poll % 7:
            return [Word("Awaiting match", 0.5, 0.5)]
        return None
    if step:
        if locate(frame, "StartStoryButton"):
            return [Word("Start", 0.5, 0.775)]
        if step == 1 and play_here_visible(frame, reader):
            return [Word("Play Here", 0.42, 0.54)]
    # The first confirmation still checks the chosen world, act and lock.
    return None


# Preserve legacy recording names while matching the live Areas labels.
SPECIAL_AREAS = {"Infinity Castle": "Infinity Mansion", "Raid": "Raids"}


def enter_match(run):
    """Route a level request through the observed menu stages until the field takes over."""
    if run.level == "Infinity Castle":
        from aa_cli.modes.mansion import enter

        return enter(run)
    if run.level == "Heaven's Stadium Climb":
        from aa_cli.modes.stadium import climb

        return climb(run)
    target = Target.parse(run.level)
    desktop = run.desktop
    multiplayer = public(run)
    if (
        multiplayer
        and run.level not in PORTALS
        and target.name not in MAP_ROWS.get(target.mode, {})
        and not (target.mode == "Raid" and is_reference_frame(desktop.capture()))
    ):
        raise ValueError(NO_FIND_MATCH)
    if target.mode == "Raid" and is_reference_frame(desktop.capture()):
        from aa_cli.modes.raids import approach, choose

        approach(run)
        return choose(run, target)
    deadline = time.monotonic() + 210
    # Track the requests we have sent separately from what we have verified. A click may
    # only start an animation, and the old screen can survive several captures.
    mapped = acted = launched = False
    world_verified = False
    mode_chosen = False
    visited = False
    repeats = {}
    scrolls = {"world": 0, "act": 0}
    last = None
    still = 0
    sweeps = 0
    fixed = target.name in MAP_ROWS.get(target.mode, {})
    approach_count = 0
    launch_step = 0
    launch_poll = 0
    last_launch = 0.0
    clock = getattr(run, "clock", time.monotonic)

    def click(control, step, delay=0.65):
        """Limit attempts per named control so a stale frame cannot trigger endless retries."""
        repeats[step] = repeats.get(step, 0) + 1
        if repeats[step] > 4:
            raise ValueError(f"Lobby did not advance after {step}")
        run.note(step)
        navigation_press(run, (control.x, control.y))
        run.wait(delay)

    while time.monotonic() < deadline:
        if fixed and acted:
            # Once the act is selected, look for the next launch control first. Before
            # that, the lobby reader must also handle an open selector or an early arrival.
            launch_poll += 1
            words = run.read(
                scan=lambda f, step=launch_step, poll=launch_poll: launch_scan(run, f, step, poll)
            )
        else:
            words = lobby_read(run) if fixed else run.read()
        require_clear(words)
        lobby = lobby_surface(run.frame, words)
        if lobby and run.level in PORTALS and not acted:
            if getattr(run, "positions_from", None):
                raise ValueError("Cannot resume a portal from the lobby")
            from aa_cli.modes.portal import open_portal

            open_portal(run, run.level)
            if multiplayer:
                return
            acted = visited = launched = True
            run.wait(0.8)
            continue
        may_enter = not lobby and (launched or not visited or (fixed and acted))
        if FIELD in words and may_enter:
            run.launched_match = bool(visited or launched or pair(run.frame))
            run.prestart = bool(pair(run.frame))
            mark_route(run, "Match HUD")
            run.note("Match detected from the visible game controls")
            return
        # Arrival at the initial ballot is the handoff to field setup.
        # Never answer it here, including on the legacy OCR and mask paths.
        if may_enter and ((countdown(words) and gear_visible(run.frame)) or vote_button(words, run.frame)):
            run.launched_match = True
            run.prestart = True
            return
        if not lobby and any(
            w.y < 0.34 and 0.15 < w.x < 0.85 and re.search(r"\bwave\s*[:#-]?\s*\d+", w.text, re.IGNORECASE)
            for w in words
        ):
            if visited and not (launched or (fixed and acted)):
                raise ValueError("Entered a match before the requested selection could be confirmed.")
            run.launched_match = visited or launched
            return
        if fixed and not (acted or launched):
            fixed_hall(run, words)
            mark_route(run, "Room")
            run.desktop.last_lobby_click = None
            select_fixed(run, target)
            visited = acted = True
            deadline = time.monotonic() + 210
            continue
        if fixed and acted:
            check_selection(words, target)
            control = None if label(words, "Awaiting match") else launch_control(run, words)
            if control and (
                control[0] > launch_step or (control[0] == launch_step and clock() - last_launch > 0.85)
            ):
                launch_step, point, name = control
                if (
                    target.mode == "Story"
                    and target.act == "Infinite"
                    and launch_step == 1
                    and is_reference_frame(run.frame)
                    and supports_lines(run.reader)
                ):
                    title = run.reader.line(run.frame, (388, 215, 519, 246), 0.70)
                    if (selected_act(words) or selected_act([Word(title, 0.56, 0.38)])) != "Infinite":
                        raise ValueError("Cannot verify Infinite Mode in the detail pane. Launch withheld.")
                if multiplayer:
                    if launch_step == 1:
                        restrict_room(run, private=False)
                    elif launch_step == 2 and join_public(run):
                        return
                    else:
                        raise ValueError(NO_FIND_MATCH)
                if getattr(run, "solo", False) is True and launch_step == 1:
                    restrict_room(run)
                if getattr(run, "solo", False) is True and launch_step == 3:
                    for retry in range(3):
                        if solo_host(desktop.capture(), run.reader):
                            break
                        run.wait(0.22)
                    if not desktop.confirmed_click(normalized(point), lambda f: solo_host(f, run.reader)):
                        fresh = desktop.capture()
                        if travelling(fresh, run.reader):
                            run.note("Automatic transfer detected. Waiting for solo opening vote")
                            launched = True
                            last_launch = clock()
                            continue
                        if (
                            locate(fresh, "StartStoryButton")
                            and run.reader.line(fresh, (345, 506, 456, 545), 0.75).lower() == "cancel"
                        ):
                            desktop.confirmed_click(
                                normalized((400, 526)),
                                lambda f: (
                                    bool(locate(f, "StartStoryButton"))
                                    and run.reader.line(f, (345, 506, 456, 545), 0.75).lower() == "cancel"
                                ),
                            )
                        raise ValueError("Solo requires You (Host) and 1/4. Start withheld.")
                    run.note("Solo host verified. Starting match")
                    run.wait(0.14)
                else:
                    click(Word(name, *normalized(point)), name, {1: 0.39, 2: 0.27, 3: 0.12}[launch_step])
                last_launch = clock()
                mark_route(run, name)
                launched = True
                if launch_step == 3:
                    run.note("Waiting for match controls or a start vote")
            else:
                run.wait(0.09 if launch_step >= 3 else 0.13)
            continue
        if launched:
            start = (
                label(words, "play here")
                or label(controls_in_menu(words), "start", "start game", "start match")
                or locate(run.frame, "StartStoryButton")
            )
            if start:
                click(start, "Start the selected match")
            else:
                run.wait(0.8)
            continue
        menu = controls_in_menu(words)
        cancel = label([w for w in words if 0.26 < w.x < 0.74 and w.y > 0.74], "cancel")
        heading = world_heading(words, target.name)
        if mapped and heading:
            world_verified = True
        select = selector_title(words)
        if not select and not cancel and last in ("travel", "selector"):
            cancel = locate(run.frame, "ModeCancel")
        if (
            select
            or cancel
            or (
                mapped
                and (heading or act_row(words, target.act) or label(words, "play here", "confirm", "start"))
            )
        ):
            visited = True
            last = "selector"
            if not mode_chosen and target.mode in ("Legend", "Story", "Raid"):
                tab = label(menu, target.mode, target.mode + " stages", target.mode + " mode")
                if target.mode == "Legend" and not tab and not mapped:
                    tab = Word("Legend", *normalized((701, 140)))
                if tab and not mapped:
                    click(tab, "Open " + target.mode + " stage list")
                    mode_chosen = True
                    continue
            if not mapped:
                if heading and act_row(words, target.act):
                    mapped = world_verified = True
                    continue
                row = label([w for w in words if w.x >= 0.58], target.name) or label(words, target.name)
                if row:
                    click(row, "Select " + target.name)
                    mapped = True
                    continue
                kind = "world"
                point = (0.76, 0.54)
            elif not acted:
                row = act_row(words, target.act)
                if target.act == "Infinite":
                    row = row or label(words, "Infinity", "Infinite Mode")
                if row and world_verified:
                    click(row, "Select " + target.act)
                    acted = True
                    continue
                if row and not world_verified:
                    # A stale act list can belong to the previously selected world.
                    raise ValueError(f"Cannot verify {target.name} as the selected world.")
                kind = "act"
                point = (0.35, 0.55)
            else:
                start = label(words, "play here") or label(
                    controls_in_menu(words), "start", "play", "confirm", "start game"
                )
                start = start or locate(run.frame, "StartStoryButton")
                if start:
                    click(start, "Confirm selected stage")
                    launched = True
                else:
                    run.wait(0.5)
                continue
            n = scrolls[kind]
            if n >= 21:
                raise ValueError(f"Could not find {target.name} {target.act} in the open menu.")
            # Nonstandard selectors also get a settled hover and single ticks.
            ticks = -1 if n < max(2, menu_scroll_hint(target, kind)) or n >= 6 else 1
            scroll_selector(run, point, ticks)
            scrolls[kind] += 1
            run.wait(0.35)
            continue
        if acted:
            start = label(words, "play here") or label(
                controls_in_menu(words), "start", "start game", "play", "confirm"
            )
            start = start or locate(run.frame, "StartStoryButton")
            if start:
                click(start, "Start selected stage")
                launched = True
            else:
                run.wait(0.4)
            continue
        destination = SPECIAL_AREAS.get(target.mode)
        if (
            destination
            and last is None
            and lobby
            and is_reference_frame(run.frame)
            and confirmed_lobby(run.frame, run.reader)
        ):
            travel_area(run, destination)
            visited = True
            last = "travel"
            run.wait(0.48)

            continue
        visited |= bool(label(words, "areas", "area", "play"))
        controls = [w for w in words if 0.09 < w.x < 0.91 and 0.12 < w.y < 0.88]
        room = next(
            (
                w
                for w in sorted(controls, key=lambda w: abs(w.x - 0.5))
                if re.fullmatch(
                    r"(?:empty(?: room)?(?:\s*\(?0\s*/\s*\d+\)?)?|(?:players?\s*:?\s*)?0\s*/\s*\d+(?: players?)?)",
                    w.text.strip(),
                    re.IGNORECASE,
                )
            ),
            None,
        )
        if room and last in (None, "play", "travel"):
            visited = True
            last = "travel"
            approach_count += 1
            if approach_count > 45:
                raise ValueError("The visible room never opened after approaching it.")
            # If an obstruction keeps the same doorway in view, sidestep and reacquire.
            if approach_count % 8 == 0:
                desktop.walk("D" if approach_count % 16 else "A", 0.35)
                continue
            run.note("Approaching an empty door")
            desktop.approach(room.x)
            run.wait(0.35)
            continue
        mode = label(controls, target.mode, target.mode + " Mode", target.mode + "s")
        if (
            mode
            and not (destination and last == "travel")
            and (visited or label(words, "teleport", "areas"))
        ):
            visited = True
            click(mode, "Travel to " + target.mode)
            last = "travel"
            continue
        if last in (None, "areas") and (not last or still % 4 == 0):
            button = label(words, "areas", "area") or locate(run.frame, "AreaText")
            if button:
                visited = True
                click(button, "Open " + button.text)
                last = "areas"
                still += 1
                continue
        still += 1
        if last == "travel" and still % 2 == 0 and sweeps < 12:
            desktop.walk("A" if sweeps % 4 in (0, 3) else "D", 0.28)
            sweeps += 1
        if still >= 44:
            raise ValueError("Could not locate a queue entrance or a recognized travel control.")
        run.wait(0.5)
    raise ValueError("Timed out waiting for the lobby or match to advance.")
