"""Check inventory filters and require the selected portal label before use."""

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from PIL import Image

from aa_cli.config.fixed import PORTAL_USE, normalized
from aa_cli.config.levels import PORTALS, Levels
from aa_cli.config.plan import Plan
from aa_cli.config.tasks import Task, TaskBook
from aa_cli.gui.model import catalog
from aa_cli.modes.portal import (
    inventory_visible,
    obscured_inventory,
    portal_card,
    search_word,
    select_portal,
    verified_use,
)
from aa_cli.vision.reading import Reader, Word
from tests.support.files import REPORTS


class PortalSearch(unittest.TestCase):
    def test_sky_route_is_shared_with_gui_and_old_saved_queues(self):
        with TemporaryDirectory() as folder:
            levels = Levels(Path(folder))
            menu = catalog(levels)
            self.assertNotIn("Sky Portal", menu["other"])
            self.assertEqual(menu["portal"]["Sky"][""], "portal Sky")
            self.assertEqual(levels.destination("portal Sky"), "Sky Portal")
            self.assertEqual(Task.parse("repeat portal Sky", levels, Plan()).level, "Sky Portal")
            with self.assertRaises(ValueError):
                levels.destination("other Sky Portal")
            book = TaskBook(Path(folder), levels)
            old = {"command": "repeat other Sky Portal --runs 3", "plan": Plan().commands()}
            (task,) = book.decode([old])
            self.assertEqual(task.line, "repeat portal Sky --runs 3")
            self.assertEqual(task.options.runs, 3)
            self.assertEqual(old["command"], "repeat other Sky Portal --runs 3")

    def test_inventory_fragment_is_only_valid_for_an_existing_matching_search(self):
        reader = Mock()
        labels = {(168, 154, 260, 186): "Invento", (430, 161, 536, 186): "sky"}
        reader.line.side_effect = lambda _, box, threshold: labels.get(box, "")
        self.assertFalse(inventory_visible(None, reader))
        self.assertTrue(obscured_inventory(None, reader, "sky"))
        self.assertFalse(obscured_inventory(None, reader, "puppet"))
        labels.pop((168, 154, 260, 186))
        self.assertFalse(obscured_inventory(None, reader, "sky"))

    @patch("aa_cli.modes.portal.player_profile", return_value=None)
    def test_expanded_panel_requires_title_analysis_and_use(self, _):
        frame = Image.new("RGB", (800, 600), "lime")
        reader = Mock()
        labels = {0: "Sky Portal", 152: "Portal Analysis", 409: "Use"}
        reader.line.side_effect = lambda _, box, threshold: labels.get(box[1], "")
        use = normalized(PORTAL_USE)
        self.assertTrue(verified_use(frame, reader, "Sky Portal", use))
        self.assertFalse(verified_use(frame, reader, "Puppet Portal", use))
        self.assertFalse(verified_use(frame, reader, "Sky Portal", normalized((331, 445))))
        for y in tuple(labels):
            label = labels.pop(y)
            self.assertFalse(verified_use(frame, reader, "Sky Portal", use))
            labels[y] = label
        frame.putpixel((360, 420), (255, 0, 0))
        self.assertFalse(verified_use(frame, reader, "Sky Portal", use))

    def test_recorded_sky_inventory_walk_stops_before_use(self):
        folder = REPORTS / "skyportal-0963"
        if not folder.exists():
            self.skipTest("Local Sky Portal captures unavailable")

        def shot(n, name="pick1"):
            with Image.open(folder / name / f"{n}.png") as image:
                return image.convert("RGB")

        run = Mock()
        run.reader = Reader()
        run.clear_profile.side_effect = lambda f: f
        selected = shot(12, "pick2")
        run.desktop.capture.side_effect = [*(shot(i) for i in (1, 3, 5, 7, 10)), selected]
        hovers = iter(shot(i) for i in (6, 9, 11))
        run.desktop.confirmed_click.side_effect = lambda p, check: check(next(hovers))
        button = select_portal(run, "Sky Portal")
        self.assertEqual(button, normalized(PORTAL_USE))
        self.assertEqual(run.desktop.click.call_count, 2)
        run.desktop.portal_search.assert_called_once_with("sky")
        self.assertEqual(run.desktop.confirmed_click.call_count, 3)
        hovered = shot(2, "safe-hover")
        self.assertTrue(verified_use(hovered, run.reader, "Sky Portal", button))
        self.assertFalse(verified_use(hovered, run.reader, "Puppet Portal", button))
        self.assertFalse(verified_use(hovered, run.reader, "Sky Portal", normalized((331, 445))))
        run.desktop.reset_mock()
        run.desktop.capture.side_effect = [hovered]
        self.assertEqual(select_portal(run, "Sky Portal"), button)
        run.desktop.click.assert_not_called()
        run.desktop.confirmed_click.assert_not_called()

    def test_catalog_filters(self):
        queries = [search_word(name) for name in PORTALS]
        self.assertEqual(len(set(queries)), len(PORTALS))
        self.assertEqual(search_word("Shibuya Portal"), "shibuya")
        self.assertEqual(search_word("Demon Leader's Portal"), "demon")
        with self.assertRaises(ValueError):
            search_word("Shibuya District")

    def test_scrolled_labels(self):
        with patch(
            "aa_cli.modes.portal.region_words",
            return_value=[Word("Shibuya District", 0.27, 0.5), Word("ShibuyaPortal", 0.45, 0.59)],
        ):
            x, y = portal_card(None, None, "Shibuya Portal")
            self.assertAlmostEqual(x, 0.45)
            self.assertAlmostEqual(y, 0.55)

    @patch("aa_cli.modes.portal.player_profile", return_value=None)
    def test_use_requires_matching_title_and_green_button(self, _):
        frame = Image.new("RGB", (800, 600), "lime")
        reader = Mock()
        point = (332 / 800, 418 / 600)
        for gap, name in ((264, "Shibuya Portal"), (242, "Puppet Portal")):

            def line(image, box, threshold):
                return {407: "Use", 418 - gap - 11: name}.get(box[1], "")

            reader.line.side_effect = line
            self.assertTrue(verified_use(frame, reader, name, point))
            self.assertFalse(verified_use(frame, reader, "Noble Portal", point))
            self.assertFalse(verified_use(Image.new("RGB", frame.size, "red"), reader, name, point))
