"""Play an ordered sequence of pictures and text while advancing a virtual clock."""

import threading
from unittest.mock import MagicMock

from PIL import Image, ImageDraw

from aa_cli.gameplay.live import Run
from aa_cli.navigation.journey import enter_match
from tests.support.clock import navigation_clock


class Screens:
    """Advance a scripted UI with each captured frame, using a virtual clock."""

    def __init__(self):
        """Connect the match controller to queued images, text answers and simulated delays."""
        self.time = 0.0
        self.scene = Image.new("RGB", (800, 600), "#416f32")
        ImageDraw.Draw(self.scene).rectangle((225, 210, 405, 380), "#d1a38b")
        self.dark = Image.new("RGB", (800, 600), "#030303")
        ImageDraw.Draw(self.dark).ellipse((675, 494, 748, 567), fill="white")
        self.frames = []
        self.index = 0
        self.active = None
        self.inputs = []
        self.desktop = MagicMock()
        self.desktop.capture.side_effect = self.capture
        for method in ("scroll", "menu_tick", "lobby_click", "walk", "click"):
            getattr(self.desktop, method).side_effect = self.sent
        self.run = Run(None, "Magic Town Act 2", threading.Event())
        self.run.desktop = self.desktop
        self.run.reader = self.ocr
        self.run.wait = self.advance

    def add(self, *words, frame=None, count=1):
        """Queue an image and its text together for a chosen number of screen reads."""
        self.frames.extend([(self.scene if frame is None else frame, list(words))] * count)
        return self

    def fade(self, count=30):
        """Queue dark loading frames with no readable controls."""
        return self.add(frame=self.dark, count=count)

    def capture(self):
        """Give the controller exactly one queued frame and fail if it runs out."""
        if self.index >= len(self.frames):
            raise AssertionError(f"Unexpected read after {self.index} frames during {self.run.message}")
        self.active = self.frames[self.index]
        self.index += 1
        return self.active[0]

    def ocr(self, image):
        """Return the text belonging to the current picture and reject a read during a fade."""
        assert self.active[0] is not self.dark, "OCR ran on a black frame"
        return self.active[1] if image is self.active[0] else []

    def advance(self, delay):
        """Add a requested delay to the simulated clock."""
        self.time += delay

    def sent(self, *args, **kwargs):
        """Record input with its source frame and forbid input during a transition."""
        assert self.active[0] is not self.dark, "sent input while black"
        assert not any("Loading" in w.text for w in self.active[1])
        self.inputs.append((self.index, args))

    def enter(self):
        """Run the normal navigation code against the queued frames and virtual time."""
        with navigation_clock(lambda: self.time):
            enter_match(self.run)
