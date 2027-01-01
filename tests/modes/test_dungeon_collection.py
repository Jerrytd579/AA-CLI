"""Small shape checks and optional private Roblox captures for Dungeon team changes."""

from unittest import TestCase
from unittest.mock import Mock

from PIL import Image, ImageDraw

from aa_cli.config.fixed import normalized
from aa_cli.desktop.viewport import analysis_frame
from aa_cli.modes.dungeon.cards import COMPACT, hover_card, layout
from aa_cli.modes.dungeon.collection import (
    active_filters,
    can_clear,
    collection,
    filter_open,
    has_query,
    picker,
    pinned_team,
    search_word,
)
from aa_cli.modes.dungeon.elements import HOTBAR, crossed_slots, restrictions
from aa_cli.modes.dungeon.team import Restrictions
from aa_cli.vision.reading import Reader
from aa_cli.vision.signals import invitation, player_profile
from tests.support.files import REPORTS

LIVE = REPORTS / "dungeon-rework" / "live"


class Marks(TestCase):
    def test_hotbar_height_can_change_independently_of_the_preview(self):
        frame = Image.new("RGB", (800, 600))
        draw = ImageDraw.Draw(frame)
        for x in (HOTBAR[0], HOTBAR[2]):
            draw.line((x - 17, 524, x + 17, 558), fill="#ea3947", width=5)
        self.assertEqual(crossed_slots(frame), (1, 3))
        draw.rectangle((HOTBAR[2] - 17, 524, HOTBAR[2] + 17, 558), fill="red")
        with self.assertRaisesRegex(ValueError, "unclear"):
            crossed_slots(frame)

    def test_name_search_never_types_punctuation(self):
        self.assertEqual(search_word("Shadow Sorcerer (Ritual)"), "sorcer")
        self.assertEqual(search_word("Zombie (Risen)"), "zombie")
        self.assertEqual(search_word("C.E.O."), "")

    def test_strikes_and_red_boxes_are_different(self):
        frame = Image.new("RGB", (800, 600))
        draw = ImageDraw.Draw(frame)
        for x in HOTBAR:
            draw.rectangle((x - 27, 518, x + 27, 574), outline="red", width=3)
        for i in (0, 2):
            x = HOTBAR[i]
            draw.line((x - 17, 529, x + 17, 563), fill="#ef3748", width=3)
        self.assertEqual(crossed_slots(frame), (1, 3))
        with self.assertRaisesRegex(ValueError, "obscured"):
            restrictions(frame, Mock())

    def test_bonus_colors_are_not_bans(self):
        frame = Image.new("RGB", (800, 600))
        draw = ImageDraw.Draw(frame)
        for x, color in ((525, "blue"), (562, "green"), (600, "pink")):
            draw.ellipse((x - 8, 301, x + 8, 318), fill=color)
        self.assertEqual(restrictions(frame, Mock()), Restrictions())


class CollectionCapture(TestCase):
    @classmethod
    def setUpClass(cls):
        if LIVE.is_dir():
            cls.reader = Reader()

    def load(self, name):
        """A 1200 x 900 player was captured with its Windows title bar and borders."""
        if name.startswith("jan-"):
            path = LIVE / (name + ".png")
            if not path.exists():
                self.skipTest("Private compact Collection captures unavailable")
            with Image.open(path) as image:
                return image.convert("RGB")
        path = LIVE / (name + ".jpg")
        if not path.exists():
            self.skipTest("Private Collection captures unavailable")
        with Image.open(path) as image:
            return analysis_frame(image.convert("RGB").crop((1, 31, 1201, 931)))

    def test_ban_list_and_crossed_slots_must_agree(self):
        frame = self.load("forge")
        self.assertEqual(
            restrictions(frame, self.reader), Restrictions(frozenset({"lightning", "dark"}), (1, 3))
        )
        self.assertEqual(restrictions(self.load("cursed"), self.reader), Restrictions())
        frame.paste((0, 0, 0), (493, 332, 550, 356))
        with self.assertRaises(ValueError):
            restrictions(frame, self.reader)

    def test_filter_vs_pinned_vs_replace(self):
        wind = self.load("wind")
        self.assertTrue(collection(wind, self.reader))
        self.assertTrue(filter_open(wind, self.reader))
        self.assertTrue(can_clear(wind))
        self.assertEqual(active_filters(wind), {"wind"})
        self.assertTrue(pinned_team(wind))
        self.assertFalse(pinned_team(self.load("filter-active")))
        self.assertFalse(picker(wind, self.reader))
        self.assertTrue(picker(self.load("right-click"), self.reader))
        self.assertTrue(picker(self.load("replace"), self.reader))
        self.assertTrue(has_query(self.load("shad")))
        self.assertFalse(has_query(wind))

    def test_right_side_obstructions(self):
        self.assertEqual(invitation(self.load("start")), normalized((734, 254)))
        self.assertIsNone(invitation(self.load("forge")))
        self.assertEqual(
            player_profile(self.load("profile-interrupt"), self.reader), normalized((718, 176))
        )
        self.assertFalse(player_profile(self.load("wind"), self.reader))

    def test_compact_bans_and_hover_labels(self):
        self.assertEqual(
            restrictions(self.load("jan-forge"), self.reader),
            Restrictions(frozenset(("lightning", "dark")), (1, 3)),
        )
        for x, y, element, name, level in (
            (215, 282, "dark", "ShadowSorcerer(Ritual)", 100),
            (366, 282, "lightning", "Zombie(Risen)", 100),
            (215, 368, "water", "Paradox(DivineSight)", 100),
            (215, 368, "fire", "Berserker(Rage)", 110),
        ):
            frame = self.load(f"jan-hover-{x}" if y == 282 else f"jan-{element}")
            self.assertIs(layout(frame), COMPACT)
            self.assertTrue(collection(frame, self.reader))
            unit = hover_card(frame, self.reader, x, y, element)
            self.assertEqual((unit.name.replace(" ", ""), unit.level), (name, level))
        self.assertTrue(picker(self.load("jan-picker"), self.reader))
        self.assertFalse(has_query(self.load("jan-team")))
        self.assertEqual(active_filters(self.load("jan-water")), {"water"})
