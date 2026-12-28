"""End a queued task without treating a partial match or a failure as success."""

from aa_cli.navigation.results import capture, return_lobby
from aa_cli.vision.signals import confirmed_lobby


def ready_for_next(run):
    """Authorize a new destination only after the original player is back in the lobby."""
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
    if not confirmed_lobby(capture(run), run.reader):
        raise ValueError("Lobby changed during the queue transition. Next task withheld.")
    return not progress.finish_requested and not run.cancel.is_set()
