"""Set a destination for each Explosion Mage using the regular mouse worker.

This ability has no ordinary Auto switch. The game hides the unit panel,
attaches Place and Cancel to the cursor, then reopens the panel with a
green confirmation. A regular tower preview has Rotate between those two
labels. Only the two-line cursor can authorize the second click.
"""

import numpy as np

from aa_cli.config.fixed import normalized, reference_pixel
from aa_cli.vision.reading import read_key
from aa_cli.vision.signals import invitation, minimap_frame
from aa_cli.vision.text import key

from .commander import switch_offset

# Relative to the Roblox client, independent of desktop size or docking.
# The blast covers most of the visible map. It does not need a tower site.
CENTER = (0.5, 0.5)
RETRY_SECONDS = 12.0
TITLES = {"explosionmage", "explosionmagearchdemon"}


def request(tower, name):
    """Schedule one confirmed copy. Rechecking Max never resets a successful target."""
    if tower.explosion_target is None and tower.explosion_due is None and key(name) in TITLES:
        tower.explosion_due = 0.0


def just_placed(run):
    """A newly confirmed Mage must get a turn before another world press."""
    towers = run.manager.towers
    return bool(towers) and towers[-1].explosion_due == 0.0


def clear_field(run, frame):
    """Let results, votes, invitations and time-sensitive buffs interrupt either click."""
    from .direct import tower_input_clear

    run.check_match_end(frame)
    return (
        tower_input_clear(run, frame)
        and minimap_frame(frame)
        and not invitation(frame)
        and not run.manager.schedule.upcoming(run, 1.5)
    )


def ready(run, tower, frame, offset):
    """Check the title, copy, and both words on an available Set Target button."""
    if not selected_mage(run, tower, frame):
        return False
    # The cooldown also says Set Target, but the orange artwork goes dark.
    rgb = np.asarray(frame.crop((290, 288 + offset, 349, 344 + offset)).convert("RGB"), dtype=int)
    if np.count_nonzero((rgb[:, :, 0] > 190) & (rgb[:, :, 0] > rgb[:, :, 1] + 30)) < 100:
        return False
    return (
        read_key(run.reader, frame, (290, 295 + offset, 349, 317 + offset), 0.55) == "set"
        and read_key(run.reader, frame, (290, 313 + offset, 349, 336 + offset), 0.55) == "target"
    )


def selected_mage(run, tower, frame):
    """Require the same unit family before the action and on the returning panel."""
    from .direct import panel, read_identity, wrong_copy

    if not panel(frame) or wrong_copy(run, tower, frame):
        return False
    expected = key(run.units[tower.slot].name)
    title = key(read_identity(run.reader, frame, expected))
    return title in TITLES and (not expected or title == expected)


def cursor(frame, reader, point):
    """Require both cursor labels at the new position, in reference pixels."""
    from .direct import selected_panel

    if selected_panel(frame):
        return False
    x, y = reference_pixel(point)
    return all(
        read_key(reader, frame, (x + 28, y + dy - 11, x + 99, y + dy + 10), 0.55) == label
        for dy, label in ((40, "place"), (61, "cancel"))
    )


def receipt(frame, reader):
    """Only the game's explicit message acknowledges a ground press."""
    return read_key(reader, frame, (274, 446, 527, 482), 0.55) == "explosiontargetset"


def assign(run, tower, frame):
    """Use an already selected panel. Retry on a later turn if any evidence is missing."""
    from .direct import selected_panel, summer_timer

    if tower.explosion_due is None or run.clock() < tower.explosion_due:
        return
    tower.explosion_due = run.clock() + RETRY_SECONDS
    offset = switch_offset(run, frame)
    button = normalized((299, 334 + offset))
    desktop = run.desktop

    def available(fresh):
        """A timed interruption keeps this copy first in line on the next clear turn."""
        if clear_field(run, fresh):
            return True
        if summer_timer(run, fresh) or run.manager.schedule.upcoming(run, 1.5):
            tower.explosion_due = 0.0
        return False

    prior_notice = False

    def can_start(fresh):
        """Require the same available button and a clear area for the next confirmation."""
        nonlocal prior_notice
        prior_notice = False
        if not available(fresh) or not ready(run, tower, fresh, offset):
            return False
        prior_notice = receipt(fresh, run.reader)
        return not prior_notice

    # Two copies can be placed close enough together that the first one's
    # notice still covers the second. Only that notice merits another look
    # on this visit. Keep captures outside the hover callback so recordings
    # replay them in the same order. A clear first frame adds no delay.
    for delay in (0, 0.16, 0.26, 0.38):
        if delay:
            run.wait(delay)
            frame = desktop.capture()
        if can_start(frame) and desktop.confirmed_click(button, can_start, settle=0.08):
            break
        if not prior_notice:
            return
    else:
        return

    run.wait(0.26)
    opened = desktop.capture()
    if not available(opened) or not cursor(opened, run.reader, button):
        if not selected_panel(opened):
            desktop.deselect()
        return

    def can_place(fresh):
        """Confirm that the two targeting labels followed the cursor to the center."""
        return available(fresh) and cursor(fresh, run.reader, CENTER)

    if not desktop.confirmed_click(CENTER, can_place, settle=0.16):
        # We entered target selection. Release it before placement or
        # another ability can use the mouse. Q never confirms a target.
        desktop.deselect()
        return
    for delay in (0.28, 0.18, 0.22):
        run.wait(delay)
        fresh = desktop.capture()
        run.check_match_end(fresh)
        if receipt(fresh, run.reader) and selected_mage(run, tower, fresh):
            tower.explosion_target = CENTER
            tower.explosion_due = None
            run.note(f"Explosion Mage | slot {tower.slot} at {tower.point} | center target confirmed")
            return
    if cursor(fresh, run.reader, CENTER):
        desktop.deselect()
    run.note(f"Explosion Mage | slot {tower.slot} at {tower.point} | target unconfirmed, will retry")


def service(run, obs):
    """Give one pending copy a turn between other actions, including after Max."""
    from .direct import close_selected, select_panel, selected_panel

    if (
        run.visual_mode is not True
        or run.placements_only
        or obs.panel
        or obs.placement_hint
        or obs.feedback
        or run.unresolved_click
        or run.pending_attempt
    ):
        return False
    for tower in reversed(run.manager.towers):
        if tower.explosion_due is None or run.clock() < tower.explosion_due:
            continue
        if run.manager.schedule.upcoming(run, 3.0):
            return False
        vote = getattr(run, "last_summer_vote", None)
        frame = select_panel(run, tower, guard=lambda f: clear_field(run, f) and not selected_panel(f))
        if frame is None:
            if vote is getattr(run, "last_summer_vote", None) and not run.manager.schedule.upcoming(
                run, 1.5
            ):
                tower.explosion_due = run.clock() + RETRY_SECONDS
        else:
            assign(run, tower, frame)
            if tower.explosion_target is None and tower.explosion_due != 0.0:
                # A neighboring panel can obscure the saved center.
                # Let the next visit start at a different click offset.
                tower.ability_probe += 1
            close_selected(run, frame)
        return True
    return False
