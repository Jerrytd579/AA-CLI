"""Handle a match ending, from the summary through the next destination.

The readers in vision.results only inspect screenshots. These routines
own the clicks. Next reveals a stack of item cards. The moment action
buttons appear, reward clicks stop. Only a repeat run may request another
match, and each mode chooses its own way back into play.
"""

import re
import time
from math import dist

from aa_cli.config.fixed import normalized
from aa_cli.config.levels import PORTALS
from aa_cli.desktop.control import active_time
from aa_cli.desktop.driver import WindowChanged
from aa_cli.navigation.lobby import navigation_press
from aa_cli.navigation.party import public, replay_count, solo_replay
from aa_cli.navigation.selector import label, vote_button
from aa_cli.vision.ballot import ballot, pair
from aa_cli.vision.field import blackout
from aa_cli.vision.reading import Word, is_reference_frame, supports_lines
from aa_cli.vision.results import (
    mansion_controls,
    next_label,
    portal_strip,
    replay_colors,
    replay_strip,
    result_button,
    result_lobby,
    result_sheet,
    results_controls,
    reward_prompt,
)
from aa_cli.vision.signals import FIELD, confirmed_lobby, lobby_surface

from .popup import locate_popup, solve_popup
from .spawn import countdown, gear_visible


def capture(run):
    """Retry a read once after the game window moves or is replaced."""
    try:
        return run.desktop.capture()
    except WindowChanged as change:
        run.recover_window(change)
        return run.desktop.capture()


def advance_results(run, frame):
    """Handle one summary frame, returning True even while Next is animating.

    The caller must wait when a summary is still visible. Checking the same
    frame here keeps other buttons behind the sheet from receiving clicks.
    """
    if not result_sheet(frame, run.reader):
        return False
    if run.result_advanced or not next_label(frame, run.reader):
        return True

    def still_ready(fresh):
        """Check the panel again after moving the cursor, just before clicking."""
        return bool(result_sheet(fresh, run.reader)) and next_label(fresh, run.reader)

    summer = getattr(run, "level", None) == "Summer Hunt"
    # Next contracts on hover. Use the padding inside its smaller shape
    # so the pointer neither covers the word nor lands outside the button.
    for attempt, x in enumerate((356, 284, 354) if summer else (362,)):
        if not run.desktop.confirmed_click(normalized((x, 395)), still_ready):
            return True
        if summer:
            if attempt:
                run.note("Summer | Next still visible, retried summary")
            # A delivered click can leave Defeat open. Recheck the panel
            # after the animation. Do not mark it complete or send reward
            # clicks while it remains visible, even after a missed retry.
            run.wait(0.65)
            fresh = capture(run)
            if result_sheet(fresh, run.reader):
                if not next_label(fresh, run.reader):
                    return True
                continue
        run.result_advanced = True
        claim_items(run)
        break
    return True


def return_lobby(run, *, first=None, dismiss=None):
    """Reach a confirmed lobby using the result controls, never a replay button.

    A mode may pass the picture it just recognized and a function that
    handles its own overlay before the shared controls become visible.
    """
    run.phase = "replay"
    run.navigating = True
    deadline = active_time(run) + 150
    sent = False
    while active_time(run) < deadline:
        if first is None:
            run.wait(0.45)
            frame = capture(run)
        else:
            frame, first = first, None
        run.frame = frame
        if blackout(frame):
            continue
        if confirmed_lobby(frame, run.reader):
            run.note(f"{run.level} | lobby confirmed")
            return
        if sent:
            continue
        if dismiss and dismiss(run, frame):
            continue
        if advance_results(run, frame):
            continue
        if not results_controls(frame, run.reader) and reward_prompt(frame, run.reader):
            claim_items(run)
            continue
        point = result_lobby(frame, run.reader)
        if point:

            def verify(fresh):
                """Reject the lobby click if its position changed by more than the allowed
                fraction.
                """
                again = result_lobby(fresh, run.reader)
                return again and dist(point, again) < 0.025

            sent = run.desktop.confirmed_click(point, verify)
    raise ValueError(f"{run.level} lobby return unconfirmed. No Replay sent.")


def claim_items(run):
    """Claim a stack after Next. Never select a result action here."""

    def clear(frame):
        """Check the fresh frame for anything that must stop a reward click."""
        return (
            is_reference_frame(frame)
            and not blackout(frame)
            and not confirmed_lobby(frame, run.reader)
            and not results_controls(frame, run.reader)
            and not pair(frame)
            and not result_sheet(frame, run.reader)
            and not portal_finished(frame)
        )

    run.note("Claiming rewards until results controls appear")
    portal = getattr(run, "level", None) in PORTALS

    def portal_finished(frame):
        """Include the portal-specific choice that can replace the normal result row."""
        if not portal:
            return False
        return bool(result_button(run.reader(frame)))

    # The inventory can show a stack of reward cards in rapid succession. Allow a bounded
    # burst in the empty lower part of the panel and recheck after every hover.
    for _ in range(100):
        run.wait(0.09)
        run.frame = frame = run.desktop.capture()
        if (
            results_controls(frame, run.reader)
            or confirmed_lobby(frame, run.reader)
            or pair(frame)
            or portal_finished(frame)
        ):
            return
        if not blackout(frame) and not result_sheet(frame, run.reader):
            run.desktop.confirmed_click((0.33, 0.825), clear)


def continuing(run):
    """Check Finish both before replay selection and in the final hover check."""
    return getattr(getattr(run, "progress", None), "finish_requested", False) is not True


def replay_match(run):
    """Collect drops in both modes. Only Repeat can send a Replay click."""
    from aa_cli.gameplay.errors import PlacementBlocked
    from aa_cli.gameplay.resume import replay_eligible, replay_interrupted, wait_for_view

    repeat = getattr(run, "mode", None) == "repeat"
    portal = getattr(run, "level", None) in PORTALS
    stadium = getattr(run, "level", None) == "Heaven's Stadium Climb"
    summer = getattr(run, "level", None) == "Summer Hunt"
    deadline = active_time(run, time.monotonic()) + (120 if repeat else 30)
    waiting_for_count = False
    clicks = 0
    rewards = 0
    popups = 0
    submitted = False
    while active_time(run, time.monotonic()) < deadline:
        try:
            words = run.read(scan=lambda f: [FIELD]) if stadium else run.read()
        except PlacementBlocked as error:
            if submitted and replay_eligible(run):
                return wait_for_view(run, error, 0, replay=True)
            raise
        if repeat and not continuing(run):
            raise InterruptedError("Finished before the next replay")
        if repeat and replay_interrupted(run, run.frame):
            run.wait(0.35)
            continue
        if getattr(run, "level", None) == "Infinity Castle":
            from aa_cli.modes.mansion import advance

            if controls := mansion_controls(run.frame, run.reader):
                return advance(run, controls)
        if portal:
            from aa_cli.modes.portal import repeat_portal

            button = portal_strip(run.frame, run.reader) or result_button(run.reader(run.frame))
            if button:
                if repeat:
                    repeat_portal(run, button)
                return
        if (
            not clicks
            and reward_prompt(run.frame, getattr(run, "reader", None))
            and not results_controls(run.frame, run.reader)
        ):
            if rewards >= 24:
                raise ValueError("Reward prompt persisted. Stopped before further clicks.")
            if run.desktop.confirmed_click(
                normalized((262, 495)),
                lambda f: not results_controls(f, run.reader) and reward_prompt(f, run.reader),
            ):
                rewards += 1
                deadline = max(deadline, active_time(run, time.monotonic()) + 15)
                run.note(f"Dismissed item reward {rewards}")
            run.wait(0.6)
            continue
        if not stadium and pair(run.frame) and supports_lines(getattr(run, "reader", None)):
            prompt = ballot(run.frame, run.reader)
            if prompt and prompt[0] == "start":
                run.words = [Word("Vote start", 0.5, 0.09)]
                run.prestart = True
                return
        if summer:
            from aa_cli.modes.summer import find_point, replay_point

            # The summary owns Next even if text from a button behind it
            # is visible. Never target Replay through the sheet.
            if not clicks and advance_results(run, run.frame):
                run.wait(0.5)
                continue
            point = replay_point(run.frame, run.reader)
            if point and not clicks:
                from aa_cli.modes.summer_rewards import check_reward

                if check_reward(run, point):
                    return
            if repeat and public(run):
                if clicks and locate_popup(run.frame):
                    if popups >= 3:
                        raise ValueError("Number popup still open after 3 attempts.")
                    popups += solve_popup(run, run.frame)
                    continue
                if not clicks and point:
                    target = find_point(run.frame, run.reader, replay=point)
                    if target and run.desktop.confirmed_click(
                        normalized(target),
                        lambda f: continuing(run) and find_point(f, run.reader) == target,
                    ):
                        clicks = 1
                        submitted = True
                        # Matchmaking can take as long as a first join.
                        deadline = active_time(run, time.monotonic()) + 600
                        run.note("Summer | Find Match selected. Waiting for the start vote")
                        run.desktop.aim((0.51, 0.32))
                if clicks or point:
                    run.wait(0.4)
                    continue
            if point:
                if not repeat:
                    return
                if (
                    clicks < 4
                    and solo_replay(run.frame, run.reader)
                    and run.desktop.confirmed_click(
                        normalized((point[0] + 53, point[1])),
                        lambda f: (
                            continuing(run)
                            and replay_point(f, run.reader) == point
                            and solo_replay(f, run.reader)
                        ),
                    )
                ):
                    clicks += 1
                    submitted = True
                    run.note(f"Summer | requested solo replay ({clicks}/4)")
                    run.desktop.aim((0.51, 0.32))
                    run.wait(2)
                else:
                    run.wait(0.4)
                continue
            if clicks:
                # The last wave stays visible after the buttons fade. A
                # solo Summer replay opens a fresh Start vote, checked above.
                # Do not remap the old field during this gap.
                run.wait(0.22)
                continue
        elif not portal and not stadium and replay_strip(run.frame, getattr(run, "reader", None)):
            if not repeat:
                return
            solo = getattr(run, "solo", False) is True or (
                not public(run) and "(Raid)" in str(getattr(run, "level", ""))
            )
            if solo:
                count = replay_count(run.frame, run.reader)
                if not count or (submitted and count == "1/1"):
                    # The buttons may appear before the digits, or linger
                    # with our vote already counted. Never resend on 1/1.
                    if not waiting_for_count:
                        run.note("Waiting for the solo Replay count or the next opening")
                    waiting_for_count = True
                    run.wait(0.35)
                    continue
                if count != "0/1":
                    raise ValueError(f"Solo replay requires 0/1 players. Found {count}.")
                waiting_for_count = False
            if clicks < 4 and run.desktop.confirmed_click(
                normalized((456, 120)),
                lambda f: (
                    continuing(run)
                    and (replay_colors(f) or replay_strip(f, run.reader))
                    and (not solo or solo_replay(f, run.reader))
                ),
            ):
                clicks += 1
                submitted = True
                run.note(f"Replay selected, awaiting new match ({clicks}/4)")
                run.desktop.aim((0.51, 0.32))
            run.wait(2)
            continue
        if stadium:
            from aa_cli.modes.stadium import continue_climb, result_action, wait_vote
            from aa_cli.vision.stadium import active_floor

            action = result_action(run.frame, run.reader)
            if action:
                if repeat:
                    continue_climb(run, action)
                return
            if advance_results(run, run.frame):
                run.wait(0.5)
                continue
            # Some parties advance before the result strip is captured.
            # Only a named new opening or the next floor can take over.
            if repeat and run.last_stadium_floor:
                view = active_floor(run.frame, run.reader, solo=run.solo)
                previous = run.last_stadium_floor
                if view and (view[0] == previous + 1 or view == (previous, 0)):
                    return wait_vote(run, view[0], first=run.frame)
            run.wait(0.35)
            continue
        if clicks and replay_colors(run.frame):
            # The previous wave remains visible behind the replay controls.
            run.wait(0.4)
            continue
        center = [w for w in words if 0.12 < w.x < 0.88]
        replay = None if portal else label(center, "replay", "retry", "play again", "replay stage")
        if replay and not repeat:
            return
        result = label(center, "victory", "defeat", "match results", "results")
        if not summer and not replay and getattr(run, "phase", "") == "replay":
            advanced = getattr(run, "result_advanced", False)
            if advance_results(run, run.frame):
                if not advanced and run.result_advanced:
                    deadline = max(deadline, active_time(run, time.monotonic()) + 15)
                run.wait(0.5)
                continue
        # A wave label from the previous match often survives behind the buttons. Only
        # accept a new field once those controls have disappeared.
        if clicks and not (replay or result or lobby_surface(run.frame, words)):
            if FIELD in words:
                run.prestart = bool(pair(run.frame))
                return
            if (countdown(words) and gear_visible(run.frame)) or vote_button(center, run.frame):
                run.prestart = True
                return
            if any(
                w.y < 0.34 and re.search(r"\bwave\s*[:#-]?\s*\d+", w.text, re.IGNORECASE) for w in center
            ):
                return
        elif repeat and replay and clicks < 4:
            if summer:
                run.wait(0.3)
                continue
            if getattr(run, "solo", False) is True or (
                not public(run) and "(Raid)" in str(getattr(run, "level", ""))
            ):
                run.wait(0.3)
                continue
            navigation_press(run, (replay.x, replay.y))
            clicks += 1
        run.wait(0.22 if clicks else 0.60)
    if repeat:
        if waiting_for_count and not submitted:
            raise ValueError("Solo replay requires a verified 0/1 player count.")
        if submitted and replay_eligible(run):
            return wait_for_view(run, PlacementBlocked("Replay loading timed out."), 0, replay=True)
        raise ValueError("Replay did not reach a fresh wave.")
    run.note("Match ended. Reward dismissal unconfirmed. Replay withheld.")
