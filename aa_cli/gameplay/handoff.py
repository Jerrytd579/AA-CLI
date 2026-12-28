"""End a queued task without treating a partial match or a failure as success."""

from aa_cli.gameplay.checkpoints import save_progress
from aa_cli.navigation.results import capture, return_lobby
from aa_cli.vision.reading import is_reference_frame
from aa_cli.vision.signals import confirmed_lobby, mode_dialog


def clear_lobby(run):
    """Lobby sidebars can remain visible behind the Dungeon and event mode dialogs."""
    return lobby_ready(run, capture(run))


def lobby_ready(run, frame):
    """Check one supplied view without taking another screenshot or operating a dialog."""
    from aa_cli.modes.dungeon.run import entry_menu

    if not confirmed_lobby(frame, run.reader):
        return False
    if is_reference_frame(frame) and (entry_menu(frame, run.reader) or mode_dialog(frame, run.reader)):
        raise ValueError("Close the open mode or Dungeon menu before resuming from the lobby.")
    return True


def verify_resume_lobby(run):
    """Before re-entry require two lobby views without clicking any result or modal."""
    run.note("Resume | checking the lobby before entering a task")
    for _ in range(2):
        run.wait(0.3)
        if not clear_lobby(run):
            raise ValueError("Resume needs a visible Roblox lobby. Progress kept.")


def ready_for_next(run):
    """Authorize a new destination only after the original player is back in the lobby."""
    # A cleared Daily or a completed Dungeon can finish without a new battle.
    save_progress(run)
    progress = run.progress
    if run.cancel.is_set() or progress.finish_requested:
        return False
    if run.start_options.loss_streak and progress.loss_streak >= run.start_options.loss_streak:
        return False
    if not run.task_complete:
        # A blocked route, exhausted Dungeon hearts or a placement failure
        # must not advance a queue, even if an earlier match succeeded.
        return False
    current, total = run.queue_position
    if current == total:
        return True
    run.note(f"Task {current}/{total} finished. Verifying the lobby")
    dismiss = None
    if run.level == "Dungeon":
        # The post-boss Enter Dungeon panel is broken. This only closes
        # that panel so the result screen can expose Return to lobby.
        from aa_cli.modes.dungeon.run import dismiss_completed_menu

        dismiss = dismiss_completed_menu
    return_lobby(run, dismiss=dismiss)
    run.wait(0.35)
    if not clear_lobby(run):
        raise ValueError("Lobby changed during the queue transition. Next task withheld.")
    return not progress.finish_requested and not run.cancel.is_set()
