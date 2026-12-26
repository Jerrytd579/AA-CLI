"""An invented HUD and private game rules, exclusively for offline tests."""

from uuid import uuid4

from PIL import Image, ImageDraw

from aa_cli.vision.templates import candidate, recognize

from .placement import Feedback, Observation, Outcome, Slot

CONTEXT = "sim:v1:training:standard"
# Portrait, deployment terrain, cost and hidden simulator rule.
RULES = {
    "Aster": ("#087e8b", "ground", 150, 2),
    "Birch": ("#ff5a5f", "hill", 225, 4),
    "Cinder": ("#6333aa", "ground", 200, 1),
    "Dune": ("#f3b318", "ground", 75, 6),
}
SLOTS = tuple(RULES)


def region(index):
    """Locate a portrait in the small training image using a zero-based index."""
    left = 12 + index * 65
    return (left, 76, left + 42, 118)


def paint(team, state="match"):
    """Draw the training screen with a state label and one simple icon per unit."""
    frame = Image.new("RGB", (280, 132), "#232831")
    draw = ImageDraw.Draw(frame)
    draw.rectangle((6, 6, 74, 29), fill="#297445" if state == "match" else "#974c35")
    draw.text((10, 10), state.upper(), fill="white")
    if state == "match":
        for index, unit in enumerate(team):
            box = region(index)
            draw.rectangle(box, fill=RULES[unit][0])
            left, top, _, _ = box
            draw.polygon(
                [(left + 5, top + 33), (left + 19, top + 5), (left + 35, top + 33)], fill="#222233"
            )
            draw.text((left + 16, top + 16), unit[0], fill="white")
    return frame


def templates():
    """Build labeled crops for the state and for each possible portrait in each slot."""
    candidates = []
    for state in ("match", "lobby"):
        candidates.append(candidate("state", state, paint(SLOTS, state), (6, 6, 74, 29)))
    for unit in SLOTS:
        frame = paint((unit,) * 4)
        for index in range(4):
            candidates.append(candidate(f"slot{index + 1}", unit, frame, region(index)))
    return candidates


class SimulatedMatch:
    """Provide a repeatable source of pictures, counts and placement responses for offline
    practice.
    """

    def __init__(self, team=SLOTS, threshold=0.93, margin=0.04):
        """Set up the starting cash, empty map and recognition thresholds for this team."""
        self.team = tuple(team)
        self.counts = [0] * len(self.team)
        self.match = uuid4().hex
        self.frame = 0
        self.cash = 550
        self.sites = set()
        self.screen = paint(self.team)
        self.templates = templates()
        self.threshold = threshold
        self.margin = margin

    def observe(self):
        """Read labels from the picture, then combine them with the simulated counts and cash."""
        readings = recognize(self.screen, self.templates, self.threshold, self.margin)
        slots = []
        for i, n in enumerate(self.counts):
            name = readings[f"slot{i + 1}"]["label"]
            rule = RULES.get(name, ("", "unknown", 0, 0))
            slots.append(Slot(i + 1, name, rule[1], rule[2], n))
        return Observation(self.match, self.frame, readings["state"]["label"], self.cash, tuple(slots))

    def wait_income(self):
        """Add one simulated payment and advance the observation number."""
        self.frame += 1
        self.cash += 400

    def place(self, slot, terrain, site):
        """Apply one attempt and change cash and unit count only on success."""
        # The player sees slot 1 first. Lists in Python start at index 0.
        i = slot - 1
        _, allowed, cost, cap = RULES[self.team[i]]
        self.frame += 1
        if self.counts[i] >= cap:
            outcome = Outcome.UNIT_CAP
        elif cost > self.cash:
            outcome = Outcome.POOR
        # Sites 0 and 3 deliberately demonstrate different rejection reasons. Neither tells
        # the controller how many copies of a unit are allowed.
        elif allowed != terrain or site == 0:
            outcome = Outcome.TERRAIN
        elif site in self.sites or site == 3:
            outcome = Outcome.OVERLAP
        else:
            self.sites.add(site)
            self.counts[i] += 1
            self.cash -= cost
            outcome = Outcome.PLACED
        return Feedback(self.match, self.frame, slot, outcome)
