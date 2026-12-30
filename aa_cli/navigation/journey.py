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
from aa_cli.desktop.control import active_time
from aa_cli.gameplay.resume import enter_with_recovery
from aa_cli.navigation.lobby import (
    fixed_hall,
    lobby_read,
    mark_route,
    navigation_press,
    travel_area,
)
from aa_cli.navigation.movement import WalkBlocked, checked_movement, checked_walk
from aa_cli.navigation.party import (
    NO_FIND_MATCH,
    find_match,
    fixed_start,
    join_public,
    play_here_visible,
    public,
    restrict_room,
    start_solo,
)
from aa_cli.navigation.selector import (
    Target,
    act_row,
    cancel_control,
    check_selection,
    controls_in_menu,
    empty_room,
    label,
    legend_details,
    list_mode,
    require_clear,
    room_menu,
    scroll_selector,
    select_enabled,
    select_fixed,
    selected_act,
    selector_covered,
    selector_title,
    vote_button,
    world_heading,
    world_labels,
    world_thumb,
)
from aa_cli.vision.ballot import pair
from aa_cli.vision.reading import Word, is_reference_frame, supports_lines
from aa_cli.vision.ryn import STORY_CONFIRM, STORY_PLAY_HERE, locate, menu_scroll_hint
from aa_cli.vision.signals import FIELD, confirmed_lobby, invitation, lobby_surface

from .spawn import countdown, field_wave, gear_visible

# These numbers describe how far the launch dialog has advanced. The game
# can skip a step, so compare the observed stage with the last one sent.
CONFIRM_STAGE = 1
CHOOSE_PARTY = 2
START_ROOM = 3
LAUNCH_DELAYS = {CONFIRM_STAGE: 0.39, CHOOSE_PARTY: 0.27, START_ROOM: 0.12}


def launch_control(run, words):
    """Follow Select → Play Here → Start, including clients that skip a step."""
    menu = controls_in_menu(words)
    if public(run):
        point = find_match(run.frame, run.reader)
        if point:
            return CHOOSE_PARTY, point, "Find Match"
        if label(menu, "play here", "find match", "find a match", "start"):
            return None
    play_here = label(menu, "play here")
    if play_here:
        return (
            CHOOSE_PARTY,
            STORY_PLAY_HERE if getattr(run, "ryn_selector", False) is True else PLAY_HERE,
            "Play Here",
        )
    # launch_scan emits the exact host position after checking Start and Cancel.
    button = label(menu, "start", "start game", "start match")
    if (
        button
        and is_reference_frame(run.frame)
        and abs(button.x * 800 - 400) < 45
        and abs(button.y * 600 - 465) < 18
    ):
        return START_ROOM, START, "Start the selected match"
    start = locate(run.frame, "StartStoryButton")
    if start:
        # Our masks already report client coordinates, without window chrome.
        return START_ROOM, reference_pixel((start.x, start.y)), "Start the selected match"
    if button:
        return START_ROOM, START, "Start the selected match"
    if room_menu(words, run.frame) or label(menu, "confirm", "select", "select stage"):
        return (
            CONFIRM_STAGE,
            STORY_CONFIRM if getattr(run, "ryn_selector", False) is True else SELECT,
            "Confirm selected stage",
        )
    return None


def launch_scan(run, frame, step, poll):
    """Small action labels while the launch dialog advances. No guessed clicks."""
    reader = run.reader
    if not is_reference_frame(frame) or not supports_lines(reader):
        return None
    if step == 0 and isinstance(getattr(run, "level", None), str) and " (Legend) Act " in run.level:
        return legend_details(frame, reader, Target.parse(run.level), launch=True)
    if step == 0 and isinstance(getattr(run, "level", None), str) and run.level.endswith(" Infinite"):
        # Read the selected detail pane only when its title, act, enabled
        # Select control, and side list independently agree.
        target = Target.parse(run.level)
        if world_thumb(frame) is not None and not invitation(frame):
            title = reader.line(frame, (232, 174, 568, 201), 0.78).split("(")[0].strip()
            mode = reader.line(frame, (388, 215, 519, 246), 0.75)
            if (
                title.casefold() == target.name.casefold()
                and mode.lower().replace(" ", "") == "infinitemode"
                and select_enabled(frame, reader)
            ):
                return [Word(title, 0.45, 0.31), Word(mode, 0.56, 0.38), Word("Select", 0.5, 0.73)]
    if (
        step == CONFIRM_STAGE
        and reader.line(frame, (278, 339, 396, 373), 0.75).lower().replace(" ", "") == "playhere"
    ):
        return [Word("Play Here", 0.42, 0.54)]
    if step == CHOOSE_PARTY and (fixed_start(frame, reader) or locate(frame, "StartStoryButton")):
        return [Word("Start", 0.50, 0.775)]
    if lobby_surface(frame) or locate(frame, "ModeCancel"):
        return None
    field = field_wave(frame, reader)
    if field:
        return field
    if pair(frame) and (locate(frame, "VoteStart") or locate(frame, "VoteStartLaptop")):
        return [Word("Vote start", 0.5, 0.09)]
    # CHOOSE_PARTY already checked the Start marker near the top of this
    # function. Searching the identical pixels again cannot change the result.
    if step and step != CHOOSE_PARTY and locate(frame, "StartStoryButton"):
        return [Word("Start", 0.50, 0.775)]
    if step >= START_ROOM and poll % 7:
        # The HUD disappears during transfer. Use the full reader every
        # seventh frame to catch errors while keeping routine checks cheap.
        return [Word("Awaiting match", 0.5, 0.5)]
    if step == CONFIRM_STAGE and play_here_visible(frame, reader):
        return [Word("Play Here", 0.42, 0.54)]
    # The first confirmation still checks the chosen world, act and lock.
    return None


# Preserve legacy recording names while matching the live Areas labels.
SPECIAL_AREAS = {"Infinity Castle": "Infinity Mansion", "Raid": "Raids"}


def enter_match(run):
    """Route a level request through the observed menu stages until the field takes over."""
    return enter_with_recovery(run, _enter_match, selector=True)


def _enter_match(run):
    """Start a fresh trip from the current screen, with no remembered launch clicks."""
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
    if target.mode == "Raid" and getattr(run, "lobby_retries", 0) and run.mode == "repeat":
        # Generic navigation cannot read Unlimited twice before Select.
        raise ValueError(
            "Raid re-entry needs the 800 x 600 selector to verify Unlimited. Attempt withheld."
        )
    return StageEntry(run, target, multiplayer).enter()


class StageEntry:
    """Keep the requests and observations for just one lobby-to-match trip.

    A repeated run creates a fresh entry on its next visit to the lobby. A
    request to open a world can precede the change of heading by several
    frames, so remember those two events separately.
    """

    def __init__(self, run, target, multiplayer):
        """Start with no menu assumptions, even if a previous trip used this stage."""
        self.run = run
        self.target = target
        self.multiplayer = multiplayer
        self.fixed = target.name in MAP_ROWS.get(target.mode, {})
        self.clock = getattr(run, "clock", time.monotonic)

        # A selector read from text needs evidence for the world and the act.
        # A known list position goes through select_fixed, which checks both.
        self.world_requested = self.world_verified = self.act_requested = False
        self.mode_chosen = self.visited = self.launched = False
        self.repeats = {}
        self.scrolls = {"world": 0, "act": 0}

        # Travel attempts are independent of launch retries. A long walk
        # should never consume the time allowed for checking a Start button.
        self.last_menu = None
        self.still = self.sweeps = self.approach_count = 0
        self.launch_step = self.launch_poll = 0
        self.last_launch = 0.0

    def enter(self):
        """Read one screen per decision and hand a detected field back to Run.play_field."""
        run = self.run
        deadline = active_time(run, time.monotonic()) + 210
        while active_time(run, time.monotonic()) < deadline:
            words = self.read_screen()
            require_clear(words)
            lobby = lobby_surface(run.frame, words)
            if lobby and run.level in PORTALS and not self.act_requested:
                if getattr(run, "positions_from", None):
                    raise ValueError("Cannot resume a portal from the lobby")
                from aa_cli.modes.portal import open_portal

                open_portal(run, run.level)
                if self.multiplayer:
                    return
                self.act_requested = self.visited = self.launched = True
                run.wait(0.8)
                continue
            if self.arrived(words, lobby):
                return
            if self.fixed and not (self.act_requested or self.launched):
                fixed_hall(run, words)
                mark_route(run, "Room")
                run.desktop.last_lobby_click = None
                select_fixed(run, self.target)
                self.visited = self.act_requested = True
                deadline = active_time(run, time.monotonic()) + 210
            elif self.fixed and self.act_requested:
                if self.advance_launch(words):
                    return
            elif self.launched:
                self.press_start(words, "Start the selected match", delay=0.8, allow_confirm=False)
            elif self.selector_visible(words):
                self.choose_stage(words)
            elif self.act_requested:
                self.press_start(words, "Start selected stage", delay=0.4)
            else:
                self.seek_room(words, lobby)
        raise ValueError("Timed out waiting for the lobby or match to advance.")

    def read_screen(self):
        """Use a narrower scan once we know which launch controls can appear next."""
        if self.fixed and self.act_requested:
            self.launch_poll += 1
            return self.run.read(
                scan=lambda f, step=self.launch_step, poll=self.launch_poll: launch_scan(
                    self.run, f, step, poll
                )
            )
        return lobby_read(self.run) if self.fixed else self.run.read()

    def click(self, control, step, delay=0.65):
        """Limit attempts per named control so a stale frame cannot trigger endless retries."""
        self.repeats[step] = self.repeats.get(step, 0) + 1
        if self.repeats[step] > 4:
            raise ValueError(f"Lobby did not advance after {step}")
        self.run.note(step)
        navigation_press(self.run, (control.x, control.y))
        self.run.wait(delay)

    def arrived(self, words, lobby):
        """Recognize an opening vote or a running match without answering the ballot."""
        if lobby:
            return False
        run = self.run
        # A user can attach to a match already in progress. Once we have
        # visited the lobby, require our stage selection before accepting it.
        may_enter = self.launched or not self.visited or (self.fixed and self.act_requested)
        if FIELD in words and may_enter:
            has_vote = bool(pair(run.frame))
            run.launched_match = bool(self.visited or self.launched or has_vote)
            run.prestart = has_vote
            mark_route(run, "Match HUD")
            run.note("Match detected from the visible game controls")
            return True
        if may_enter and ((countdown(words) and gear_visible(run.frame)) or vote_button(words, run.frame)):
            run.launched_match = True
            run.prestart = True
            return True
        if any(
            w.y < 0.34 and 0.15 < w.x < 0.85 and re.search(r"\bwave\s*[:#-]?\s*\d+", w.text, re.IGNORECASE)
            for w in words
        ):
            if not may_enter:
                raise ValueError("Entered a match before the requested selection could be confirmed.")
            run.launched_match = self.visited or self.launched
            return True
        return False

    def verify_details(self, words):
        """A visible row does not mean the selected chapter changed."""
        run = self.run
        if not is_reference_frame(run.frame) or not supports_lines(run.reader):
            return
        if self.target.mode == "Legend":
            # A full-screen read can see Select behind a locked or moving
            # panel. Confirm the chosen title and act even on this fallback.
            if not (
                world_heading(words, self.target.name, self.target.mode)
                and selected_act(words, detail_only=True) == self.target.act
                and label(words, "Select")
                and select_enabled(run.frame, run.reader, caption_known=True)
                and not selector_covered(run.frame)
                and (label(words, "Main Stages") or list_mode(run.frame, run.reader) == "Legend")
            ):
                raise ValueError("Cannot verify the selected Legend stage. Launch withheld.")
        elif self.target.mode == "Story" and self.target.act == "Infinite":
            title = run.reader.line(run.frame, (388, 215, 519, 246), 0.70)
            if (selected_act(words) or selected_act([Word(title, 0.56, 0.38)])) != "Infinite":
                raise ValueError("Cannot verify Infinite Mode in the detail pane. Launch withheld.")

    def advance_launch(self, words):
        """Advance a known dialog. Only a completed public queue can finish entry here."""
        run = self.run
        check_selection(words, self.target)
        control = None if label(words, "Awaiting match") else launch_control(run, words)
        # An animation can leave an earlier button visible. Never go back a
        # step or press the current button twice in quick succession.
        if not control or not (
            control[0] > self.launch_step
            or (control[0] == self.launch_step and self.clock() - self.last_launch > 0.85)
        ):
            run.wait(0.09 if self.launch_step >= START_ROOM else 0.13)
            return False

        if control[0] == CONFIRM_STAGE:
            self.verify_details(words)
        self.launch_step, point, name = control
        if self.multiplayer:
            if self.launch_step == CONFIRM_STAGE:
                restrict_room(run, private=False)
            elif self.launch_step == CHOOSE_PARTY and join_public(run):
                return True
            else:
                raise ValueError(NO_FIND_MATCH)
        solo = getattr(run, "solo", False) is True
        if solo and self.launch_step == CONFIRM_STAGE:
            restrict_room(run)
        if solo and self.launch_step == START_ROOM:
            if not start_solo(run, point):
                # The game transferred automatically. No Start click to log.
                self.launched = True
                self.last_launch = self.clock()
                return False
        else:
            self.click(Word(name, *normalized(point)), name, LAUNCH_DELAYS[self.launch_step])
        self.last_launch = self.clock()
        mark_route(run, name)
        self.launched = True
        if self.launch_step == START_ROOM:
            run.note("Waiting for match controls or a start vote")
        return False

    def press_start(self, words, description, delay, *, allow_confirm=True):
        """Handle text-based starts. After launch only explicit Start controls are safe."""
        names = ("start", "start game", "start match")
        if allow_confirm:
            names = ("start", "start game", "play", "confirm")
        start = (
            label(words, "play here")
            or label(controls_in_menu(words), *names)
            or locate(self.run.frame, "StartStoryButton")
        )
        if start:
            self.click(start, description)
            self.launched = True
        else:
            self.run.wait(delay)

    def selector_visible(self, words):
        """Check the list title and controls and remember a verified world heading."""
        cancel = cancel_control(words)
        heading = self.world_requested and world_heading(words, self.target.name, self.target.mode)
        if heading:
            self.world_verified = True
        select = selector_title(words)
        if not select and not cancel and self.last_menu in ("travel", "selector"):
            cancel = locate(self.run.frame, "ModeCancel")
        return bool(
            select
            or cancel
            or (
                self.world_requested
                and (
                    heading
                    or act_row(words, self.target.act, self.target.mode)
                    or label(words, "play here", "confirm", "start")
                )
            )
        )

    def choose_stage(self, words):
        """For a list without fixed rows, request one change and then read a fresh frame."""
        target = self.target
        self.visited = True
        self.last_menu = "selector"
        if not self.mode_chosen and not self.world_requested and target.mode in ("Legend", "Story", "Raid"):
            tab = label(
                controls_in_menu(words), target.mode, target.mode + " stages", target.mode + " mode"
            )
            if target.mode == "Legend" and not tab:
                tab = Word("Legend", *normalized((701, 140)))
            if tab:
                self.click(tab, "Open " + target.mode + " stage list")
                self.mode_chosen = True
                return
        if not self.world_requested:
            if world_heading(words, target.name, target.mode) and act_row(words, target.act, target.mode):
                self.world_requested = self.world_verified = True
                return
            names = world_labels(target.name, target.mode)
            row = label([w for w in words if w.x >= 0.58], *names) or label(words, *names)
            if row:
                self.click(row, "Select " + target.name)
                self.world_requested = True
                return
            self.scroll_list("world", (0.76, 0.54))
        elif not self.act_requested:
            row = act_row(words, target.act, target.mode)
            if target.act == "Infinite":
                row = row or label(words, "Infinity", "Infinite Mode")
            if not row:
                self.scroll_list("act", (0.35, 0.55))
            elif self.world_verified:
                self.click(row, "Select " + target.act)
                self.act_requested = True
            else:
                # A stale act list can belong to the previously selected world.
                raise ValueError(f"Cannot verify {target.name} as the selected world.")
        else:
            self.press_start(words, "Confirm selected stage", delay=0.5)

    def scroll_list(self, kind, point):
        """Keep separate scroll budgets for the world list and its chapter list."""
        n = self.scrolls[kind]
        if n >= 21:
            raise ValueError(f"Could not find {self.target.name} {self.target.act} in the open menu.")
        # Step down to the expected row, check just above it, then continue down.
        ticks = -1 if n < max(2, menu_scroll_hint(self.target, kind)) or n >= 6 else 1
        scroll_selector(self.run, point, ticks)
        self.scrolls[kind] += 1
        self.run.wait(0.35)

    def seek_room(self, words, lobby):
        """Find an empty doorway or an Areas control before the selector is visible."""
        run, target = self.run, self.target
        destination = SPECIAL_AREAS.get(target.mode)
        if (
            destination
            and self.last_menu is None
            and lobby
            and is_reference_frame(run.frame)
            and confirmed_lobby(run.frame, run.reader)
        ):
            travel_area(run, destination)
            self.visited = True
            self.last_menu = "travel"
            run.wait(0.48)
            return
        self.visited |= bool(label(words, "areas", "area", "play"))
        controls = [w for w in words if 0.09 < w.x < 0.91 and 0.12 < w.y < 0.88]
        room = empty_room(controls)
        if room and self.last_menu in (None, "play", "travel"):
            self.visited = True
            self.last_menu = "travel"
            self.approach_count += 1
            if self.approach_count > 45:
                raise WalkBlocked("The visible room never opened after approaching it.")
            # If an obstruction keeps the same doorway in view, sidestep and reacquire.
            if self.approach_count % 8 == 0:
                checked_walk(run, "D" if self.approach_count % 16 else "A", 0.35)
                return
            run.note("Approaching an empty door")
            checked_movement(run, run.desktop.approach, room.x)
            run.wait(0.35)
            return
        mode = label(controls, target.mode, target.mode + " Mode", target.mode + "s")
        if (
            mode
            and not (destination and self.last_menu == "travel")
            and (self.visited or label(words, "teleport", "areas"))
        ):
            self.visited = True
            self.click(mode, "Travel to " + target.mode)
            self.last_menu = "travel"
            return
        if self.last_menu in (None, "areas") and (not self.last_menu or self.still % 4 == 0):
            button = label(words, "areas", "area") or locate(run.frame, "AreaText")
            if button:
                self.visited = True
                self.click(button, "Open " + button.text)
                self.last_menu = "areas"
                self.still += 1
                return
        self.still += 1
        if self.last_menu == "travel" and self.still % 2 == 0 and self.sweeps < 12:
            checked_walk(run, "A" if self.sweeps % 4 in (0, 3) else "D", 0.28)
            self.sweeps += 1
        if self.still >= 44:
            raise ValueError("Could not locate a queue entrance or a recognized travel control.")
        run.wait(0.5)
