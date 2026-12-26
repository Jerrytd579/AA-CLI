"""Simulate the Unit Overview panel, including toggles, prices and the next screen."""

import threading
from unittest.mock import MagicMock

from PIL import ImageDraw

from aa_cli.gameplay.live import Run
from aa_cli.gameplay.overview import AUTO, TITLE, rows
from aa_cli.gameplay.squad import Unit
from aa_cli.vision.field import Card
from aa_cli.vision.reading import Word
from tests.support.screens import game


class Drawer:
    """Keep one model of the roster and use it for both controls and text answers."""

    def __init__(self, active):
        """Begin with a closed panel, four example prices and a known auto-upgrade state."""
        self.active = active
        self.prices = [2000, 5000, 800, 900]
        self.opened = False
        self.actions = []
        self.cash = 10000

    def capture(self):
        """Render the drawer arrow and any visible upgrade buttons."""
        f = game()
        d = ImageDraw.Draw(f)
        x = 493 if self.opened else 775
        d.polygon([(x - 12, 282), (x + 12, 300), (x - 12, 318)], fill="yellow")
        d.rectangle((x - 6, 294, x, 305), fill="white")
        if self.opened:
            for i, price in enumerate(self.prices):
                x = 624 + (i % 2) * 130
                y = 129 + (i // 2) * 88
                d.rectangle((x - 91, y - 29, x - 69, y - 12), fill="red")
                d.rectangle((x - 83, y - 24, x - 78, y - 16), fill="white")
                d.rectangle((x - 4, y + 14, x + 26, y + 33), fill="cyan")
                d.rectangle((x - 26, y - 10, x + 26, y + 10), fill="lime" if price else "gray")
        return f

    def __call__(self, frame):
        """Return a wave label for a full-screen read."""
        return [Word("Wave 4", 0.24, 0.11)]

    def line(self, f, box, threshold):
        """Supply a name, current price, remaining cash or toggle label for the requested
        crop.
        """
        if box == TITLE:
            return "Unit Overview"
        if box[0] == 359:
            return str(self.cash)
        if box[1] > 440 or box[0] == 0:
            return "Auto Upg: Active" if self.active else "Auto Upg: Inactive"
        x, y = (box[0] + box[2]) // 2, (box[1] + box[3]) // 2
        i = int(x > 660) + 2 * int(y > 190)
        if x in (569, 699):
            return ["Zombie", "Commander", "Bulby", "CEO"][i]
        return "Upg:" + str(self.prices[i]) if self.prices[i] else "Max"

    def confirmed_click(self, p, check, **kwargs):
        """Recheck the control, change the simulated state and remember the action."""
        assert check(self.capture())
        if p == AUTO:
            self.active = not self.active
            self.actions.append("on" if self.active else "off")
        elif p[1] == 0.5:
            self.opened = not self.opened
            self.actions.append("open" if self.opened else "close")
        else:
            assert not self.active
            x, y = round(p[0] * 800), round(p[1] * 600)
            (i,) = [
                index
                for index, (cx, cy) in enumerate(rows(self.capture()))
                if abs(cx - x) <= 25 and abs(cy - y) <= 9
            ]
            assert i >= 2 and self.prices[i] > 0
            self.actions.append(i)
            self.cash -= self.prices[i]
            self.prices[i] = 1200 if self.prices[i] == 800 else 0
        return True

    def guard(self):
        """No foreground window is required for this test device."""
        pass


def setup_game(active=False):
    """Give a run four confirmed units and the same drawer as both reader and input device."""
    d = Drawer(active)
    r = Run(None, "Planet Greenie Infinite", threading.Event())
    r.phase = "overview"
    r.entering = False
    r.reader = r.desktop = d
    r.wait = MagicMock()
    r.units = {1: Unit("Commander"), 2: Unit("Zombie"), 5: Unit("Bulby"), 6: Unit("CEO")}
    r.initial = [Card(0.2 + 0.06 * i, 0.905, 400, i) for i in r.units]
    r.capped = set(r.units)
    r.placed.update(r.units.keys())
    return r, d
