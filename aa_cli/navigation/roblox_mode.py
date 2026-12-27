"""Temporary Roblox Click to Move, using only the visible controls."""

import re

from aa_cli.config.fixed import normalized
from aa_cli.vision.reading import read_key
from aa_cli.vision.text import key

KEYBOARD = "defaultkeyboard"
CLICK = "clicktomove"
MODES = (KEYBOARD, "keyboardmouse", CLICK)


class MovementUnavailable(ValueError):
    """The optional movement setting could not be read or changed with confidence."""


def read_mode(label):
    """Match only distinctive parts of the three English movement labels.

    The small white lettering can lose an edge on each side. On bright maps
    the thin T between Click and Move can disappear too, yielding 'lickomov'.
    Neither 'click' nor 'keyboard' alone distinguishes a menu option.
    """
    mode = key(label)
    if mode in MODES:
        return mode
    if re.fullmatch("c?lickt?omove?", mode):
        return CLICK
    if re.fullmatch("d?efaultkeyboard?", mode):
        return KEYBOARD
    if re.fullmatch("k?eyboardmouse?", mode):
        return "keyboardmouse"
    return mode


def _read_row(reader, frame, row):
    """Read the name and value from the same frame at the measured row height."""
    if read_key(reader, frame, (15, row - 15, 149, row + 15), 0.42) != "movementmode":
        return None
    # Usually the central crop is enough. Widen it only when necessary.
    for left, right, dy in ((478, 635, 13), (459, 653, 15)):
        mode = read_mode(read_key(reader, frame, (left, row - dy, right, row + dy), 0.42))
        if mode in MODES:
            return mode
    return None


def _select_mode(run, row, click):
    """Step through adjacent choices and verify the destination, including after the last click."""
    desired = CLICK if click else KEYBOARD
    point = normalized((770 if click else 338, row))
    desktop = run.desktop
    previous = None
    presses = 0
    for _ in range(7):
        frame = desktop.capture()
        mode = _read_row(run.reader, frame, row)
        if mode is None:
            # The background keeps animating behind the translucent dialog.
            # Wait for another view without advancing an unreadable option.
            run.wait(0.16)
            continue
        run.note(f"Roblox movement | {mode}")
        if mode == desired:
            run.keyboard_pending = click
            return
        if mode == previous:
            # The text sometimes lags one frame behind the press. Never
            # send another arrow from the first unchanged reading.
            previous = None
            run.wait(0.18)
            continue
        if presses >= 3:
            break

        def same_choice(fresh):
            """A moving settings list must not redirect a click to a different setting."""
            return _read_row(run.reader, fresh, row) == mode

        if desktop.confirmed_click(point, same_choice):
            # A later read can fail after the arrow press has taken effect.
            # Remember the obligation to restore controls even in that case.
            run.keyboard_pending = True
            previous = mode
            presses += 1
        run.wait(0.18)
    raise MovementUnavailable(f"Could not confirm {desired} on the Movement Mode row")


def movement_mode(run, click):
    """Select Click to Move for a walk or the keyboard setting afterward."""
    desktop = run.desktop

    def press(x, y, delay=0.18):
        """Convert a reference pixel to a relative click and allow the menu to animate."""
        desktop.click(normalized((x, y)))
        run.wait(delay)

    def line(box):
        """Read a label from a new frame so scrolling cannot leave an old row in use."""
        return read_key(run.reader, desktop.capture(), box, 0.42)

    def menu():
        """Check for the Resume button that identifies the player menu."""
        return "resume" in line((661, 505, 726, 530))

    if not menu():
        press(37, 36, 0.62)
        if not menu():
            run.wait(0.25)
            if not menu():
                raise MovementUnavailable("Roblox menu not verified")
    try:
        if "settings" not in line((223, 79, 292, 103)):
            raise MovementUnavailable("Roblox Settings tab not found")
        press(247, 90, 0.23)
        for n in range(7):
            frame = desktop.capture()
            if n == 1 and read_key(run.reader, frame, (15, 292, 149, 322), 0.60) == "movementmode":
                row = 307
                break
            labels = run.reader(frame.crop((8, 138, 190, 476))) if n else []
            # The text reader returns positions relative to this cropped list. Multiply the
            # height fraction by the crop height, then add the top edge to recover the row
            # in the full frame.
            names = [(key(w.text), round(138 + w.y * 338)) for w in labels]
            row = next((y for name, y in names if name == "movementmode" and 150 < y < 466), None)
            if row:
                run.note(f"Movement Mode row {row} after {n} scrolls")
                break
            if not menu():
                raise MovementUnavailable("Roblox menu closed")
            if any(name in ("shiftlockswitch", "camerainverted") for name, y in names) and n > 1:
                ticks = 1 if any(name == "shiftlockswitch" for name, y in names) else -1
            else:
                ticks = -15 if n == 0 else -2
            desktop.aim((0.53, 0.52))
            desktop.nudge()
            for _ in range(abs(ticks)):
                desktop.scroll((0.53, 0.52), 1 if ticks > 0 else -1)
                run.wait(0.027)
            run.wait(0.24)
        else:
            raise MovementUnavailable("Movement Mode row not found")
        _select_mode(run, row, click)
    finally:
        if not run.cancel.is_set() and menu():
            press(689, 518, 0.27)
            if menu():
                # The menu sometimes ignores the first click while the row
                # is moving. Only retry if Resume is still visible.
                press(689, 518, 0.32)
                if menu():
                    raise MovementUnavailable("Roblox Settings still open")


def restore_keyboard(run):
    """Reopen a misread row once, preserving the pending state until verified.

    An optional walk should not end a match because the label was obscured.
    Only a confirmed Default reading enables subsequent keyboard movement.
    Window changes and stop requests still propagate through this handler.
    """
    for attempt in range(2):
        if run.cancel.is_set():
            return False
        try:
            movement_mode(run, False)
            return True
        except MovementUnavailable as error:
            run.keyboard_pending = True
            run.note(f"Lane | {error}")
            if not attempt:
                run.note("Lane | reopening Movement Mode to restore keyboard controls")
                run.wait(0.25)
    run.note("Lane | keyboard setting unconfirmed. Skipping further walks this match")
    return False
