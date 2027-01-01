"""Independent end-of-upgrade check using the visible Unit Overview."""

import numpy as np

from aa_cli.vision.field import HudPending

from .overview import (
    LIST,
    DrawerUnavailable,
    green_button,
    normalized,
    overview_visible,
    portrait,
    rows,
    same_page,
    upgrade_cost,
)
from .squad import confirmed_copies


def card_index(x, y, page, count):
    """Index the two-column list independently of clipped or obscured cards."""
    # The normalized drawer moves 100 px per notch, not one 88 px row.
    # At the bottom the last row's button is centered at y=379.
    last = (count - 1) // 2
    offset = min(page * 100, max(0, 129 + last * 88 - 379))
    distance = y + offset - 129
    row = round(distance / 88)
    if abs(distance - row * 88) > 5:
        raise HudPending("Overview still moving or unexpected row spacing")
    return 2 * row + int(x > 700)


def scroll(run, direction):
    """Request one verified menu tick, then move off the cards before reading the page."""
    if not run.desktop.confirmed_menu_tick(LIST, direction, lambda f: overview_visible(f, run.reader)):
        raise HudPending("Overview scroll interrupted")
    # Hovering over the right column hides a card landmark.
    run.desktop.aim((0.57, 0.30))
    run.desktop.nudge()
    run.wait(0.32)
    fresh = run.overview.read()
    if not rows(fresh):
        raise HudPending("Waiting for visible unit cards")
    return fresh


def available(frame, reader, x, y):
    """Recognize ordinary upgrades and colored unlocks while excluding targeting buttons."""
    if green_button(frame, x, y):
        return True
    # Ability unlocks can be gold. Do not mistake a dark unaffordable
    # button for an unlock, or click on the targeting control below it.
    area = frame.crop((x - 24, y - 9, x + 24, y + 9)).convert("RGB")
    red, green, blue = np.asarray(area, dtype=int).transpose(2, 0, 1)
    gold = (red > 160) & (green > 100) & (green > blue + 60) & (red >= green)
    cyan = (red < 110) & (green > 135) & (blue > 180) & (blue > red + 95)
    if max(gold.mean(), cyan.mean()) < 0.25:
        return False
    label = reader.line(frame, (x - 27, y - 10, x + 27, y + 10), 0.72)
    return label.lower().startswith("upg")


def buy(run, frame, x, y):
    """Try an outstanding upgrade and let the caller re-read the row afterward."""
    ref = portrait(frame, x - 56, y + 11, 22)

    def valid(f):
        """Require the same portrait at the same location in the still-open drawer."""
        return (
            overview_visible(f, run.reader)
            and (x, y) in rows(f)
            and available(f, run.reader, x, y)
            and float(ref @ portrait(f, x - 56, y + 11, 22)) > 0.85
        )

    for _ in range(8):
        if not run.desktop.confirmed_click(normalized((x + 12, y + 3)), valid, settle=0.04):
            break
        run.wait(0.12)
    run.desktop.aim((0.57, 0.30))
    run.desktop.nudge()
    run.wait(0.25)


def read_pages(run, expected, cards):
    """Collect per-card Max evidence while crossing overlapping pages of the drawer."""
    drawer = run.overview
    frame = drawer.drawer(True)
    for _ in range(24):
        fresh = scroll(run, 1)
        if same_page(frame, fresh):
            frame = fresh
            break
        frame = fresh
    else:
        raise HudPending("Overview top unconfirmed")
    for page in range(24):
        visible = rows(frame)
        if run.recording is not None:
            run.recording.remember(f"overview-{page}", frame)
        for x, y in visible:
            # Successive pages may overlap. Remember each card by its inferred list
            # position, since two copies of the same unit can have identical pictures.
            index = card_index(x, y, page, expected)
            if cards.get(index):
                continue
            if available(frame, run.reader, x, y):
                # Keep the contradiction until this same card shows Max,
                # even if a later scroll or purchase is interrupted.
                cards[index] = False
                run.note(f"Recovering upgrade on card {index + 1}")
                buy(run, frame, x, y)
                frame = drawer.read()
                if (x, y) not in rows(frame):
                    raise HudPending("Overview card moved after an upgrade")
            price = upgrade_cost(frame, run.reader, x, y)
            if price == 0:
                cards[index] = True
            elif price is not None:
                cards[index] = False
            else:
                cards.setdefault(index, None)
        fresh = scroll(run, -1)
        if same_page(frame, fresh):
            return
        frame = fresh
    raise HudPending("Overview bottom unconfirmed")


def scan(run) -> bool | None:
    """Return True for a full Max count, False for an outstanding upgrade, or None if unclear.

    Direct checks already confirmed the saved positions. A missing row or
    unreadable label cannot contradict them. A visible upgrade can.
    """
    # A hotbar counter may include copies with no saved click position.
    copies = confirmed_copies(run)
    expected = sum(copies.values())
    cards: dict[int, bool | None] = {}
    try:
        read_pages(run, expected, cards)
        finished = True
    except (HudPending, DrawerUnavailable) as exc:
        run.note(str(exc))
        finished = False
    count = sum(state is True for state in cards.values())
    run.note(f"Overview verified {count}/{expected} Max")
    if False in cards.values():
        return False
    if finished and expected > 0 and count == expected and set(cards) == set(range(expected)):
        # We can report a verified total without inventing a click point
        # or enabling a support ability on an unidentified unit.
        run.audited_max = copies
        return True
    return None


def verify(run) -> bool | None:
    """Close the drawer even if its geometry or labels prevent an independent count."""
    prior = run.phase
    run.phase = "overview"
    run.final_audit = True
    result = None
    try:
        try:
            result = scan(run)
        finally:
            run.overview.drawer(False)
    except (HudPending, DrawerUnavailable) as exc:
        run.note(str(exc))
    finally:
        run.final_audit = False
        run.phase = prior
    return result
