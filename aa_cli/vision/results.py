"""Recognize match summaries and reward controls without sending input.

A summary is the large Victory or Defeat panel. The horizontal row of
buttons can appear later, after the player has collected the drops.
Read both layouts separately so even an unreadable button can stop a
reward click. Navigation decides which of the visible actions is allowed.
"""

import re

from aa_cli.config.fixed import CHALLENGE_LOBBY, SIZE, normalized
from aa_cli.vision.reading import is_reference_frame, read_key, read_letters, supports_lines
from aa_cli.vision.text import letters


def result_sheet(frame, reader):
    """Identify Victory, Defeat or a partly covered summary using independent landmarks."""
    if not is_reference_frame(frame) or not supports_lines(reader):
        return None
    # A selected unit can cover the title and left half of Waves Completed.
    # Require both exposed result controls before handing off to rewards.
    if max(frame.getpixel((475, 304))[:3]) <= 65 and (
        max(frame.getpixel((172, 302))[:3]) > 65 or frame.getpixel((362, 392))[1] > 115
    ):
        if reader.line(
            frame, (289, 377, 375, 414), 0.75
        ).strip().lower() == "next" and "xpprogress" in reader.line(
            frame, (567, 125, 740, 164), 0.65
        ).lower().replace(" ", ""):
            return "Match results"
    if any(max(frame.getpixel(p)[:3]) > 65 for p in ((172, 302), (475, 304))):
        return None
    if "waves completed" not in reader.line(frame, (183, 293, 460, 326), 0.6).casefold():
        climb = reader.line(frame, (202, 214, 440, 240), 0.7).lower().replace(" ", "")
        if not re.search(r"climb:floor\d+[.!]*$", climb):
            return None
    title = reader.line(frame, (145, 150, 495, 220), 0.55).casefold()
    if "victory" in title:
        return "Victory"
    if "defeat" in title or "lost" in title:
        return "Defeat"
    if "xp progress" in reader.line(frame, (567, 125, 740, 164), 0.6).casefold():
        return "Match results"


def next_label(frame, reader):
    """Look for Next at either known offset on an already identified summary."""
    return any(
        reader.line(frame, (left, 377, 375, 414), 0.75).strip().lower() == "next" for left in (268, 289)
    )


def replay_colors(frame):
    """Check the green, yellow and cyan button backgrounds before trying to read text."""
    if getattr(frame, "size", None) != SIZE:
        return False
    left, middle, right = [frame.getpixel((x, 107))[:3] for x in (160, 340, 510)]
    return (
        left[1] > 170
        and left[2] < 110
        and middle[0] > 160
        and middle[1] > 150
        and middle[2] < 110
        and right[0] < 110
        and min(right[1:]) > 160
    )


def replay_strip(frame, reader):
    """Confirm the yellow control is labeled Replay."""
    if getattr(frame, "size", None) != SIZE or not supports_lines(reader):
        return False
    r, g, b = frame.getpixel((340, 119))[:3]
    if r < 180 or g < 170 or b > 100:
        return False
    return reader.line(frame, (349, 101, 450, 139), 0.6).strip().lower() == "replay"


def mansion_heading(frame, reader):
    """Read the stage and room printed above a Mansion summary or its result row."""
    title = read_key(reader, frame, (188, 19, 600, 49), 0.55)
    return title if re.search(r"infinitymansionroom[1-9][0-9]*$", title) else None


def mansion_controls(frame, reader):
    """Return the exact room heading and action together, for both rewards and navigation."""
    if not is_reference_frame(frame) or not supports_lines(reader):
        return None
    button = read_key(reader, frame, (406, 102, 570, 139), 0.6)
    if button not in ("nextroom", "retry", "replay"):
        return None
    if read_key(reader, frame, (230, 103, 395, 141), 0.6) != "returntolobby":
        return None
    if title := mansion_heading(frame, reader):
        return title, button
    return None


def result_strip_hint(frame):
    """Decide whether to spend time reading the two-button row, never whether to click.

    In the 800 × 600 view, Auto Hordes can cover the entire top of Return to
    Lobby. Sample the lower padding on both sides of each label as well so
    a warning or the pointer cannot hide the only sample.
    """
    if not is_reference_frame(frame):
        return False
    red, green, blue = frame.getpixel((241, 107))[:3]
    if red < 115 and green > 160 and blue < 110:
        return True
    for x in (246, 378):
        red, green, blue = frame.getpixel((x, 134))[:3]
        if green > 105 and green > max(red, blue) + 60:
            for right in (418, 557):
                red, green, blue = frame.getpixel((right, 134))[:3]
                if red > 150 and green > 105 and blue < 110:
                    return True
            break
    return False


def reward_prompt(frame, reader):
    """Look for the dismissal instruction at the known heights of item cards."""
    if getattr(frame, "size", None) != SIZE or not supports_lines(reader):
        return False
    for box in (
        (300, 494, 501, 517),
        (295, 492, 506, 522),
        (295, 482, 508, 514),
        (285, 474, 515, 526),
        (301, 486, 501, 507),
    ):
        text = reader.line(frame, box, 0.60)
        if letters(text) == "clickanywheretocontinue":
            return True
    return False


def results_controls(frame, reader):
    """Stop reward collection as soon as any recognized results layout appears."""
    if replay_colors(frame) or replay_strip(frame, reader):
        return True
    if not is_reference_frame(frame) or not supports_lines(reader):
        return False
    if portal_strip(frame, reader):
        return True
    for box in ((140, 100, 310, 141), (230, 103, 395, 141), (430, 100, 550, 141)):
        label = read_letters(reader, frame, box, 0.60)
        if label in (
            "pickanotherportal",
            "chooseanotherportal",
            "selectanotherportal",
            "nextportal",
            "returntolobby",
            "backtolobby",
            "retry",
            "nextfloor",
            "nextroom",
            "replay",
        ):
            return True
    return False


PICK_LABELS = {
    "picknextportal",
    "pickanotherportal",
    "selectanotherportal",
    "chooseanotherportal",
    "nextportal",
}


def portal_strip(frame, reader):
    """Read the special pick-another-portal action along the top of the results."""
    if getattr(frame, "size", None) != SIZE:
        return None
    r, g, b = frame.getpixel((567, 109))[:3]
    if (
        r > 155
        and g > 155
        and b < 120
        and read_letters(reader, frame, (410, 105, 575, 137), 0.68) in PICK_LABELS
    ):
        # Hover in the bottom padding so the pointer leaves the text clear.
        return "pick", normalized((490, 135))


def result_button(words):
    """Identify portal results independently of the normal Replay strip."""
    for action, names in (
        ("pick", PICK_LABELS),
        ("lobby", {"returntolobby", "backtolobby"}),
    ):
        hits = [
            (w.x, w.y) for w in words if 0.08 < w.x < 0.92 and 0.1 < w.y < 0.88 and letters(w.text) in names
        ]
        if len(hits) == 1:
            return action, hits[0]


def lobby_button(words):
    """Return the center of a unique lobby action away from the screen edges."""
    hits = [
        w
        for w in words
        if letters(w.text) in ("returntolobby", "backtolobby", "lobby")
        and 0.1 < w.x < 0.9
        and 0.12 < w.y < 0.9
    ]
    if len(hits) == 1:
        return hits[0].x, hits[0].y


def result_lobby(frame, reader):
    """Try both result row layouts before falling back to text across the frame."""
    # The two-button strip is also used by Mansion and Stadium.
    if supports_lines(reader) and not replay_colors(frame):
        title = reader.line(frame, (230, 103, 395, 141), 0.70)
        if letters(title) in ("returntolobby", "backtolobby"):
            return normalized((311, 120))
    if replay_colors(frame) and supports_lines(reader):
        title = reader.line(frame, (142, 104, 307, 137), 0.65)
        if letters(title) in ("returntolobby", "backtolobby"):
            return normalized(CHALLENGE_LOBBY)
    return lobby_button(reader(frame))
