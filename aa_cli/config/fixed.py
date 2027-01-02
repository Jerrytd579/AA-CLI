"""Reference positions for controls measured in QuantumMacro v0.79 data/game.json.

The client is the part of the window that shows the game. All points here
start at its top left, with x increasing to the right and y down. For example
(400, 300) is the center. The desktop layer handles actual monitor pixels.
"""

from math import dist

SIZE = (800, 600)
# Keep adjacent towers far enough apart to select them individually.
# Both site ranking and the four-support layout use this reference distance.
MIN_TOWER_GAP = 22
PLAY = (86, 297)
# The older horizontal chooser and the current four-card picker have
# different hit areas. The gap above the lower card includes (530, 325).
REGULAR = (530, 325)
REGULAR_TILE = (495, 373)
SELECT = (400, 438)
PLAY_HERE = (335, 326)
START = (400, 465)
LEGEND_TAB = (701, 140)
VOTE_YES = (352, 104)
CHALLENGE_LOBBY = (224, 134)
PORTAL_SELECT = (331, 386)
# Green Use on the first Sky Portal with the tall Portal Analysis panel.
# Its red Delete button sits just one row lower. Always verify on hover.
PORTAL_USE = (331, 420)
# Only valid with the Areas scrollbar at the top. Aim in the card padding.
# Each entry pairs a box in which to read the label (left, top, right, bottom) with a
# separate point to click.
AREA_TILES = {
    "Infinity Mansion": ((212, 300, 397, 335), (304, 349)),
    "Challenges": ((211, 397, 397, 435), (225, 393)),
    "Raids": ((406, 397, 585, 435), (422, 393)),
}

# Screen position and wheel ticks from the top of the appropriate menu.
MAP_ROWS = {
    "Story": {
        "Planet Greenie": (696, 249, 0),
        "Walled City": (696, 303, 0),
        "Snowy Town": (696, 357, 0),
        "Sand Village": (696, 411, 0),
        "Navy Bay": (696, 363, 1),
        "Fiend City": (696, 416, 1),
        "Spirit World": (696, 369, 2),
        "Ant Kingdom": (696, 422, 2),
        "Magic Town": (696, 375, 3),
        "Haunted Academy": (696, 428, 3),
        "Magic Hills": (696, 381, 4),
        "Space Center": (696, 434, 4),
        "Alien Spaceship": (696, 388, 5),
        "Fabled Kingdom": (696, 435, 5),
        "Ruined City": (696, 395, 6),
        "Puppet Island": (696, 440, 6),
        "Virtual Dungeon": (696, 402, 7),
        "Snowy Kingdom": (696, 355, 8),
        "Dungeon Throne": (696, 408, 8),
        "Mountain Temple": (696, 362, 9),
        "Rain Village": (696, 415, 9),
        "Shibuya District": (696, 420, 10),
    },
    "Legend": {
        "Magic Hills": (696, 238, 0),
        "Spirit Invasion": (696, 290, 0),
        "Space Center": (696, 342, 0),
        "Fabled Kingdom": (696, 394, 0),
        "Ruined City": (696, 441, 0),
        "Virtual Dungeon": (696, 313, 4),
        "Dungeon Throne": (696, 365, 4),
        "Rain Village": (696, 417, 4),
    },
}

STORY_ACTS = ((288, 274, 0), (288, 308, 0), (288, 341, 0), (288, 375, 0), (288, 349, 1), (288, 383, 1))
LEGEND_ACTS = ((290, 239, 0), (290, 274, 0), (290, 309, 0), (290, 344, 0), (290, 379, 0), (290, 383, 1))


def normalized(point):
    """Convert a reference pixel into fractions of the client width and height."""
    return point[0] / SIZE[0], point[1] / SIZE[1]


def reference_pixel(point):
    """Return the nearest whole pixel in the 800 x 600 image for a crop or a marker.

    Use this inside a screen reader. Only the desktop driver can decide which
    physical pixel is clickable after applying monitor scaling and edge limits.
    """
    return round(point[0] * SIZE[0]), round(point[1] * SIZE[1])


def reference_distance(a, b):
    """Measure the gap between relative points while preserving fractions of a pixel.

    One tenth of the screen is 80 pixels across but only 60 pixels down.
    Scale the axes separately before measuring the straight-line distance.
    Rounding the endpoints first could move an ally across a range limit.
    """
    width, height = SIZE
    return dist((width * a[0], height * a[1]), (width * b[0], height * b[1]))


# A round trip through fractions can turn 44 into 44.00000000000006.
# Allow only this scale of error at inclusive placement boundaries.
# Leave raw distances unchanged for ranking and stable tie-breaking.
PIXEL_EPSILON = 1e-9


def hotbar_center(slot):
    """Locate a numbered unit in the bottom row, using the game's slots 1 through 6.

    The first portrait is centered at (239, 543). Each following slot starts
    64 pixels to the right, even if a portrait in between is missing.
    """
    return 239 + 64 * (slot - 1), 543
