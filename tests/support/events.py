"""Drive real event navigation using scripted frames, verified presses and a virtual clock."""

from collections import deque
from threading import Event
from types import SimpleNamespace
from unittest.mock import Mock

from PIL import ImageDraw

from aa_cli.config.commands import RunOptions
from aa_cli.gameplay.live import Run
from aa_cli.vision.ballot import pair
from tests.support.screens import ability_panel, game, prompt, word


def screen(labels=None, *, words=(), vote=None, wave=None, private=None):
    """Draw a reference frame and attach text to exact rectangles in 800 × 600 pixels."""
    frame = prompt() if vote else game()
    answers = dict(labels or {})
    if vote:
        x, y = pair(frame)
        answers[(348, y - 63, 454, y - 39)] = "Vote start:"
        answers[(x - 35, y - 9, x + 36, y + 10)] = "Yes"
        answers[(375, 64, 425, 88)] = vote
    if wave is not None:
        answers[(153, 55, 232, 81)] = f"Wave {wave}"
        words = (*words, word(f"Wave {wave}", 0.24, 0.11))
    if private is not None:
        answers[(484, 426, 565, 451)] = answers[(487, 426, 565, 451)] = "Friends Only"
        draw = ImageDraw.Draw(frame)
        draw.rectangle((466, 429, 483, 446), fill="red" if private else "black", outline="red")
        if private:
            draw.line([(469, 438), (474, 443), (481, 432)], fill="white", width=3)
    frame.info.update(labels=answers, words=list(words))
    return frame


def lobby():
    """Show two lobby icons and the Play label."""
    frame = screen({(65, 300, 108, 323): "Play"})
    frame.paste("cyan", (58, 270, 114, 325))
    frame.paste("cyan", (735, 446, 793, 504))
    return frame


def event_mode():
    """Display the shared Select Mode heading and the two party choices."""
    return screen(
        {
            (278, 211, 536, 265): "Select Mode",
            (236, 344, 337, 377): "Play Here",
            (236, 343, 337, 377): "Play Here",
            (350, 343, 450, 377): "Find Match",
        }
    )


def replay_row(count="0/1", *, center=312, title="Fiend City Summer Hunt"):
    """Both result layouts use the same player counter below the buttons."""
    labels = {
        (184, 15, 619, 50): title,
        (263, 151, 539, 182): f"Waiting for Players: {count}",
        (246, 101, 377, 139) if center == 312 else (349, 101, 450, 139): "Replay",
    }
    frame = screen(labels)
    for offset, color in ((-176, "lime"), (0, "yellow"), (176, "cyan")):
        frame.paste(color, (center + offset - 84, 98, center + offset + 84, 142))
    return frame


def with_pearls(frame, amount, *, beside_xp=None):
    """Draw the pink digits and icon used to locate each printed reward on a result."""
    frame.paste((245, 150, 255), (136, 86, 194, 97))
    frame.paste((240, 151, 235), (201, 83, 220, 96))
    frame.info["labels"][132, 80, 197, 99] = amount
    if beside_xp is not None:
        frame.info["labels"][132, 80, 197, 106] = amount
        frame.paste((245, 150, 255), (340, 345, 404, 364))
        frame.paste((240, 151, 235), (415, 345, 431, 361))
        frame.info["labels"][336, 337, 410, 370] = beside_xp
    return frame


def summer_summary(mode="Summer Hunt"):
    """Only the dark panel, green Next, and two labels from the 800 × 600 summary."""
    frame = screen(
        {
            (289, 377, 375, 414): "Next",
            (567, 125, 740, 164): "XP Progress",
            (220, 215, 423, 237): mode,
        }
    )
    frame.paste("black", (112, 180, 530, 427))
    frame.paste("lime", (268, 378, 373, 414))
    return frame


def gem_result(amount="+150", *, wave=15, room=1, button="Next Room"):
    """Draw only the reference-color swatches and result labels needed to test a payout.

    The icon stays under Wave during combat, so removing both buttons must
    also remove permission to count it. No player image or name is stored.
    """
    labels = {
        (149, 52, 258, 81): f"Wave {wave}",
        (135, 80, 197, 99): amount,
        (188, 19, 600, 49): f"Planet Greenie Infinity Mansion: Room {room}",
    }
    if button:
        labels.update(
            {
                (406, 102, 570, 139): button,
                (230, 103, 395, 141): "Return to Lobby",
            }
        )
    frame = screen(labels)
    if button:
        frame.paste("#4df300", (228, 99, 396, 141))
        frame.paste("#db950f", (404, 99, 572, 141))
    frame.paste("white", (204, 84, 217, 88))
    frame.paste("cyan", (200, 89, 207, 96))
    frame.paste("magenta", (211, 89, 218, 96))
    return frame


def support_panel(name, state):
    """Pair the slider pixels with the support title the worker reads from this panel."""
    frame = ability_panel(state)
    frame.info["labels"] = {(10, 228, 139, 249): name}
    return frame


def summer_ballot(frame=None, *, selected=False):
    """Overlay a settled, three-card vote on a field or an open tower panel."""
    if frame is None:
        frame = game()
    frame.paste("black", (184, 441, 616, 451))
    frame.paste("white", (330, 156, 450, 164))
    labels = frame.info.setdefault("labels", {})
    for x, name in zip((222, 400, 578), ("Enemy Shield", "Enemy Health", "Enemy Speed")):
        frame.paste("white", (x - 3, 418, x + 3, 431))
        labels[x - 74, 210, x + 74, 243] = name
        labels[x - 74, 246, x + 74, 273] = "+30% Summer Pearls"
    if selected:
        frame.paste((65, 220, 0), (281, 483, 397, 511))
        frame.paste((220, 0, 0), (412, 483, 528, 511))
    return frame


class EventReader:
    """Supply the labels visible on the specific frame passed by the caller."""

    def __call__(self, frame):
        return frame.info.get("words", [])

    def line(self, frame, box, score):
        return frame.info.get("labels", {}).get(tuple(box), "")


class EventDesktop:
    """Each delivered press advances one screen. Hover and capture calls send no input."""

    def __init__(self, level, initial, *following, mode="repeat", **options):
        self.current = initial
        self.following = deque(following)
        self.hover = deque()
        self.presses = []
        self.time = 0
        self.reads = 0
        self.window = SimpleNamespace(hwnd=10, pid=42)
        self.box = (0, 0, 800, 600)
        self.walk = Mock()
        self.aim = Mock()
        self.nudge = Mock()
        self.guard = Mock()
        self.run = Run(None, level, Event(), mode, options=RunOptions(**options))
        self.run.control.watch_input(120)
        self.run.desktop = self
        self.run.reader = EventReader()
        self.run.wait = self.advance
        self.run.clock = lambda: self.time
        self.run.note = Mock()
        self.run.save_match = Mock()

    def advance(self, seconds):
        """Keep a runaway simulated search from waiting indefinitely."""
        self.time += seconds
        if self.time > 1000:
            raise AssertionError("Event did not settle")

    def capture(self):
        """Capture the current frame and count reads independently of hover checks."""
        self.reads += 1
        return self.current

    def confirmed_click(self, point, verify, **kwargs):
        """Verify the hover picture before accepting a press, recorded in reference pixels."""
        if before_capture := kwargs.get("before_capture"):
            before_capture()
        if self.hover:
            self.current = self.hover.popleft()
        if not verify(self.capture()):
            return False
        self.presses.append((round(point[0] * 800), round(point[1] * 600)))
        if self.following:
            self.current = self.following.popleft()
        return True

    def window_pid(self, hwnd):
        return self.window.pid

    def controls_released(self):
        return True
