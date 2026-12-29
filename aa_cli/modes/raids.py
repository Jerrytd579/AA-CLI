"""Locate the Raid landing by the pillar, two door signs and arrow."""

import numpy as np

from aa_cli.config.fixed import normalized
from aa_cli.navigation.movement import WalkBlocked
from aa_cli.vision.reading import is_reference_frame, read_key
from aa_cli.vision.text import key

PROFILE = np.array(
    [
        0.82,
        0.69,
        0.69,
        0.64,
        0.67,
        0.4,
        0,
        0.23,
        0.12,
        0.09,
        0.49,
        0.46,
        0.22,
        0,
        0,
        0.02,
        0.07,
        0.37,
        0.49,
        0.15,
        0.03,
        0,
        0,
        0,
        0,
        0,
        0,
        0,
        0,
        0.03,
        0.14,
        0.46,
        0.92,
        0.86,
    ]
)


def alignment(frame):
    """Compare the distribution of red signs to the expected view of the landing."""
    if not is_reference_frame(frame):
        return None
    r, g, b = np.asarray(frame.crop((0, 94, 800, 211)).convert("RGB"), int).transpose(2, 0, 1)
    red = (r > 190) & (g < 180) & (b < 190) & (r > g + 65)
    # Divide the upper part of the image into 20-pixel strips. The fraction of red in each
    # strip gives a compact description of where the signs are.
    profile = red.reshape(117, 40, 20).mean((0, 2))
    errors = []
    for shift in range(-5, 7):
        start = max(0, -shift)
        err = profile[start + shift : 34 + shift] - PROFILE[start:]
        errors.append((float(np.mean(err**2)), shift))
    error, shift = min(errors)
    if error < 0.029:
        return shift


def selector(f, r):
    """Require the raid picker heading before searching its list."""
    return r.line(f, (612, 171, 789, 204), 0.65).lower().replace(" ", "") == "selectworld"


def approach(run):
    """Walk from the verified landing until the raid selector opens."""
    from aa_cli.navigation.lobby import travel_area, walk_approach
    from aa_cli.vision.signals import confirmed_lobby

    d, r = run.desktop, run.reader
    if selector(d.capture(), r):
        return
    travel_area(run, "Raids")
    run.wait(0.9)
    for _ in range(6):
        frame = d.capture()
        if confirmed_lobby(frame, r) and alignment(frame) in (-1, 0, 1):
            break
        run.wait(0.27)
    else:
        raise ValueError("Raid landing not recognized at the initial lobby angle. Camera unchanged.")
    run.note("Raid entrance aligned. Approaching the right door")
    steps = (("W", 1.58), ("WA", 0.79), ("W", 0.79), ("W", 0.79), ("W", 0.79), ("W", 0.45))
    index = 0
    while index < len(steps):
        f = d.capture()
        if selector(f, r):
            return
        if not confirmed_lobby(f, r):
            break
        index = walk_approach(run, steps, index, f)
        run.wait(0.3)
    run.wait(0.55)
    if not selector(d.capture(), r):
        raise WalkBlocked("Raid room did not open. No stage selected.")


def act_rows(f):
    """Group edge pixels into the vertical centers of visible act buttons."""
    # The right edge is clear of two-line names and green Clear! badges.
    r, g, b = np.asarray(f.crop((329, 211, 333, 409)).convert("RGB"), int).transpose(2, 0, 1)
    rows = np.where(((r > 180) & (g > 65) & (b < 115)).mean(axis=1) >= 0.75)[0]
    groups = np.split(rows, np.where(np.diff(rows) > 1)[0] + 1)
    return [211 + int((a[0] + a[-1]) / 2) for a in groups if len(a) > 0 and 26 <= a[-1] - a[0] <= 36]


def selected(f, y):
    """Check for a highlighted border above and below the requested act."""
    a = np.asarray(f.crop((251, y - 20, 332, y + 21)).convert("RGB"), int)
    border = ((a[:, :, 0] > 205) & (a[:, :, 1] > 160) & (a[:, :, 2] > 110)).mean(axis=1)
    return max(border[:6]) > 0.6 and max(border[-6:]) > 0.6


def choose(run, target):
    """Select one raid and chapter, then hand launch to the shared room flow."""
    from aa_cli.navigation.party import await_public, public, restrict_room
    from aa_cli.navigation.selector import scroll_selector
    from aa_cli.vision.reading import region_words

    d, r = run.desktop, run.reader

    def title(f):
        """Match the displayed raid title while ignoring its level suffix."""
        return read_key(r, f, (232, 170, 571, 204), 0.55).split("unitlevel")[0] == key(target.name)

    def row(f):
        """Find one matching world in the scrollable list."""
        matches = [
            w
            for w in region_words(f, r, (609, 204, 782, 460))
            if key(w.text) == key(target.name) and 214 < w.y * 600 < 450
        ]
        return matches[0] if len(matches) == 1 else None

    for _ in range(8):
        f = d.capture()
        if title(f):
            break
        if not selector(f, r):
            raise ValueError("Raid selector closed.")
        w = row(f)
        if w:
            if not d.confirmed_click(
                (w.x, min(0.744, w.y + 0.016)),
                lambda f: bool((other := row(f)) and abs(other.y - w.y) < 0.012),
            ):
                raise ValueError("Raid row changed.")
            run.wait(0.55)
            break
        scroll_selector(run, (0.86, 0.54), -1)
        run.wait(0.3)
    f = d.capture()
    if not title(f):
        raise ValueError("Requested Raid not confirmed.")
    rows = act_rows(f)
    n = int(target.act.split()[-1])
    if not 1 <= n <= len(rows) or any(abs(y - (240 + 35 * i)) > 4 for i, y in enumerate(rows)):
        raise ValueError(f"Raid Act {n} unavailable. Found {len(rows)} rows.")
    y = rows[n - 1]
    if not d.confirmed_click(normalized((291, y)), lambda f: title(f) and selector(f, r)):
        raise ValueError("Raid acts changed.")
    d.aim((0.55, 0.56))
    d.nudge()
    run.wait(0.55)

    def ready(f):
        """Require the intended raid, highlighted act and launch controls together."""
        return (
            title(f)
            and selected(f, y)
            and read_key(r, f, (345, 418, 453, 457), 0.55) == "select"
            and read_key(r, f, (358, 213, 559, 247), 0.55).startswith("raid")
        )

    f = d.capture()
    if not ready(f):
        raise ValueError("Raid Act selection could not be confirmed.")
    run.note(f"Raid | {target.name} Act {n} | verified highlighted row")
    if run.mode == "repeat" and read_key(r, f, (351, 353, 557, 383), 0.55) != "raidsavailableunlimited":
        raise ValueError("Unlimited Raid availability not confirmed. Attempt withheld.")
    restrict_room(run, private=not public(run))
    from aa_cli.navigation.party import friends_only

    def launch_ready(f):
        """Also check room privacy and the remaining entry condition before launch."""
        return (
            ready(f)
            and friends_only(f, r) is (not public(run))
            and (
                run.mode != "repeat"
                or read_key(r, f, (351, 353, 557, 383), 0.55) == "raidsavailableunlimited"
            )
        )

    if not d.confirmed_click(normalized((400, 438)), launch_ready):
        raise ValueError("Raid changed before Select.")
    if public(run):
        return await_public(run)
    from .mansion import launch

    launch(run)
