"""Optional Infinite mission cut-off. Only a completed wave counts."""

import re

from aa_cli.config.fixed import normalized
from aa_cli.navigation.spawn import (
    GEAR,
    close_settings,
    fast_panel,
    gear_visible,
    gray_actions,
    has_settings,
    panel_visible,
    settings_step,
    settings_words,
)
from aa_cli.vision.ballot import pair
from aa_cli.vision.reading import read_letters
from aa_cli.vision.text import letters


def wave(frame, reader, alternate=False):
    """Read the current wave number. A second, slightly shifted box checks the first reading."""
    rect = (153, 55, 252, 81) if alternate else (150, 52, 252, 80)
    match = re.fullmatch(r"wave\s*[:#-]?\s*(\d{1,4})", reader.line(frame, rect, 0.8).strip(), re.I)
    return int(match[1]) if match else None


def settings(frame, reader):
    """Require both the panel outline and a recognizable settings title."""
    return panel_visible(frame) and has_settings(fast_panel(frame, reader, closing=True) or [])


def lose_title(frame, reader, y):
    """Confirm the text beside a possible menu action."""
    return (
        settings(frame, reader)
        and read_letters(reader, frame, (238, y - 17, 370, y + 6), 0.75) == "votetolose"
    )


def lose_row(frame, reader):
    """Accept exactly one visible row with the requested label."""
    rows = [y for y in gray_actions(frame) if 190 < y < 404 and lose_title(frame, reader, y)]
    return rows[0] if len(rows) == 1 else None


def loss_dialog(frame, reader):
    """Require the heading and both options before selecting Vote."""
    return (
        read_letters(reader, frame, (290, 237, 510, 277), 0.8) == "votetolose"
        and read_letters(reader, frame, (268, 325, 379, 365), 0.8) == "vote"
        and read_letters(reader, frame, (418, 324, 542, 364), 0.8) == "cancel"
    )


def lose_ballot(frame, reader):
    """Return the Yes position only for the loss vote, never a wave skip or start."""
    center = pair(frame)
    if center:
        x, y = center
        title = reader.line(frame, (302, y - 65, 498, y - 39), 0.78)
        yes = reader.line(frame, (x - 35, y - 10, x + 36, y + 10), 0.78)
        if letters(title) in ("votetolose", "votelose") and yes.strip().lower() == "yes":
            return center


def vote(run):
    """Locate the setting and open its ballot, leaving the actual vote to check_goal()."""
    d, reader = run.desktop, run.reader
    run.note(f"Wave {run.wave_goal} complete. Looking for Vote to Lose")
    # Hover enlarges the gear, whose unhovered outline was checked just before aiming.
    if not d.confirmed_click(
        GEAR, lambda f: not panel_visible(f) and (wave(f, reader, True) or 0) > run.wave_goal
    ):
        run.note("Wave changed or disappeared while aiming at Settings")
        return False
    run.wait(0.85)
    direction = None
    for tick in range(20):
        words = settings_words(run)
        if not settings(run.frame, reader):
            run.note("Settings header unavailable")
            return False
        y = lose_row(run.frame, reader)
        run.note(f"Settings scan {tick + 1} | actions {gray_actions(run.frame)} | loss row {y}")
        if y:

            def still_loss(f):
                """Recheck the same row after the cursor moves and the menu settles."""
                if not settings(f, reader):
                    return False
                # The menu slides a few pixels while opening. A neighboring
                # action is a full row away and must never authorize a click.
                for offset in (0, -4, 4, -8, 8):
                    text = reader.line(f, (238, y + offset - 17, 370, y + offset + 6), 0.75)
                    if letters(text) == "votetolose":
                        return True
                return False

            if not d.confirmed_click(normalized((521, y)), still_loss):
                break
            run.note("Vote to Lose selected. Checking for a loss ballot or results")
            run.loss_sent = True
            run.wait(0.55)
            return True
        direction = direction or settings_step(run.frame, target=48)
        if tick == 19 or not d.confirmed_menu_tick(
            normalized((400, 273)), direction, lambda f: settings(f, reader)
        ):
            break
        run.wait(0.35)
    if panel_visible(run.frame):
        close_settings(run, words)
    return False


def check_goal(run, obs):
    """Advance one step of an optional stop request without interrupting a placement."""
    if (
        not run.wave_goal
        or obs.panel
        or obs.feedback
        or obs.placement_hint
        or run.preview_base is not None
        or run.clock() < run.goal_next
    ):
        return False
    if run.loss_sent:
        if not run.loss_confirmed and loss_dialog(run.frame, run.reader):
            run.loss_confirmed = run.desktop.confirmed_click(
                normalized((266, 344)), lambda f: loss_dialog(f, run.reader)
            )
            if run.loss_confirmed:
                run.note("Vote to Lose dialog confirmed")
            run.wait(0.55)
            return True
        center = lose_ballot(run.frame, run.reader)
        if center and not run.loss_yes:
            run.loss_yes = run.desktop.confirmed_click(
                normalized(center), lambda f: lose_ballot(f, run.reader) == center
            )
            if run.loss_yes:
                run.note("Confirmed Vote to Lose. Waiting for results")
        run.wait(0.4)
        return True
    run.goal_next = run.clock() + 2
    value = wave(run.frame, run.reader)
    # The displayed wave is in progress. Seeing wave 51 proves the requested wave 50
    # finished. Seeing 50 alone would end the run too soon.
    if value is None or value <= run.wave_goal:
        return False
    if not gear_visible(run.frame):
        run.desktop.aim((0.54, 0.30))
        run.desktop.nudge()
    run.wait(0.3)
    fresh = run.desktop.capture()
    if wave(fresh, run.reader, True) != value or not gear_visible(fresh):
        return False
    run.goal_attempts += 1
    if not vote(run):
        if run.goal_attempts >= 3:
            raise ValueError("Could not verify Vote to Lose after three attempts. Match left running.")
        run.note("Vote to Lose not confirmed. Checking again in five seconds")
        run.goal_next = run.clock() + 5
    else:
        run.goal_next = 0
    return True
