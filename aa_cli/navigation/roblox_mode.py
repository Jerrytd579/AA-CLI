"""Temporary Roblox Click to Move, using only the visible controls."""

from aa_cli.config.fixed import normalized
from aa_cli.vision.reading import read_key
from aa_cli.vision.text import key


def read_mode(label):
    """Recognize the movement option even when the crop clips an outer letter."""
    mode = key(label)
    return "clicktomove" if mode in ("licktomove", "clicktomov") else mode


def movement_mode(run, click):
    """Select Click to Move for a walk or the keyboard setting afterward."""
    desktop = run.desktop

    def press(x, y, delay=0.18):
        """Convert a reference pixel to a relative click and allow the menu to animate."""
        desktop.click(normalized((x, y)))
        run.wait(delay)

    def line(box):
        """Read a label from a new frame so scrolling cannot leave an old row in use."""
        value = read_key(run.reader, desktop.capture(), box, 0.42)
        return value

    def menu():
        """Check for the Resume button that identifies the player menu."""
        return "resume" in line((661, 505, 726, 530))

    if not menu():
        press(37, 36, 0.62)
    if not menu():
        run.wait(0.25)
    if not menu():
        raise ValueError("Roblox menu not verified")
    try:
        if "settings" not in line((223, 79, 292, 103)):
            raise ValueError("Roblox Settings tab not found")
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
                raise ValueError("Roblox menu closed")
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
            raise ValueError(f"Movement Mode row not found {names}")
        for _ in range(3):
            if "movementmode" not in line((15, row - 15, 149, row + 15)):
                raise ValueError("Movement Mode row shifted")
            mode = read_mode(line((478, row - 13, 635, row + 13)))
            if mode not in ("defaultkeyboard", "keyboardmouse", "clicktomove"):
                run.wait(0.2)
                mode = read_mode(line((459, row - 15, 653, row + 15)))
            run.note(f"Roblox movement | {mode}")
            if mode == ("clicktomove" if click else "defaultkeyboard"):
                return
            if mode not in ("defaultkeyboard", "keyboardmouse", "clicktomove"):
                raise ValueError(f"Unknown movement mode {mode}")
            press(770 if click else 338, row)
        raise ValueError("Movement Mode change unconfirmed")
    finally:
        if menu():
            press(689, 518, 0.27)
