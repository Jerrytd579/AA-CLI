"""Recovery for an interrupted field or a disconnected Infinite run."""

from math import dist

from aa_cli.desktop.driver import WindowChanged
from aa_cli.vision.signals import confirmed_lobby


def wait_for_field_focus(run, change):
    """Keep tower receipts through a short application switch without taking focus.

    The desktop driver has already released any held keys. Only the same
    Roblox window with the same dimensions may resume. The caller starts
    a new observation, never a replay of the interrupted mouse press.
    """
    if change.kind != "focus" or run.visual_mode is not True:
        raise change
    run.note("Waiting for Roblox focus. Keeping confirmed tower positions")
    deadline = run.clock() + 90
    stable = 0
    while stable < 2:
        if run.clock() >= deadline:
            raise change
        run.wait(0.25)
        try:
            run.desktop.guard()
            stable += 1
        except WindowChanged as latest:
            if latest.kind != "focus":
                raise
            stable = 0
    run.rescan = True
    run.words = []
    run.preview_base = None
    run.note("Roblox ready. Reading the field again")


def reconnect_target(words):
    """Identify the full Disconnected dialog and return its Reconnect point."""

    def find(label):
        """Require one matching label in the central dialog region."""
        matches = [
            w
            for w in words
            if w.text.strip().casefold() == label and 0.15 < w.x < 0.85 and 0.16 < w.y < 0.84
        ]
        return matches[0] if len(matches) == 1 else None

    title, leave, reconnect = map(find, ("disconnected", "leave", "reconnect"))
    if not (title and leave and reconnect):
        return None
    if (
        abs(title.x - 0.5) < 0.14
        and title.y + 0.08 < reconnect.y
        and abs(leave.y - reconnect.y) < 0.03
        and leave.x < 0.5 < reconnect.x
    ):
        return reconnect.x, reconnect.y


def reconnect(run, point):
    """Send a single verified request and wait for the lobby before discarding the old field."""

    def verify(frame):
        """Re-read the dialog under the cursor and reject a moved control."""
        fresh = reconnect_target(run.reader(frame))
        return fresh is not None and dist(fresh, point) < 0.018

    run.note("Disconnected. Checking Reconnect and Leave controls")
    if not run.desktop.confirmed_click(point, verify):
        raise ValueError("Reconnect dialog changed. Click withheld.")
    deadline = run.clock() + 90
    confirmed = 0
    while run.clock() < deadline:
        run.wait(0.75)
        frame = run.desktop.capture()
        confirmed = confirmed + 1 if confirmed_lobby(frame, run.reader) else 0
        if confirmed == 2:
            return
    raise ValueError("Reconnect sent once. Lobby not confirmed, old coordinates discarded.")
