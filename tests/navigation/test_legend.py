"""Check the Legend selector using the layout and labels from a solo Act 2 start."""

import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from PIL import Image, ImageDraw

from aa_cli.config.fixed import LEGEND_TAB, SELECT, normalized
from aa_cli.navigation.journey import StageEntry, launch_scan
from aa_cli.navigation.selector import (
    Target,
    act_row,
    check_selection,
    legend_details,
    list_mode,
    quick_world,
    select_fixed,
    selected_act,
    selector_scan,
    selector_view,
)
from tests.support.screens import Lines, word


def menu(rows=(), *, thumb=2, color="#00edff"):
    """Draw the scrollbar, switch and text bands in reference pixels."""
    frame = Image.new("RGB", (800, 600), "#524969")
    paint = ImageDraw.Draw(frame)
    paint.rectangle((785, 203 + thumb, 787, 342 + thumb), fill="#ababab")
    paint.rectangle((655, 126, 746, 154), fill=color)
    paint.rectangle((350, 423, 449, 453), fill="#37db00")
    for y in rows:
        paint.rectangle((625, y - 4, 684, y + 4), fill="#23caff")
    return frame


class LegendSelector(unittest.TestCase):
    level = "Virtual Dungeon (Legend) Act 2"

    def setUp(self):
        self.target = Target.parse(self.level)
        self.reader = Lines()
        self.reader.line = self.caption
        self.labels = {
            610: "Select World",
            655: "Main Sages",  # Actual reading with the pointer over the button.
            232: "Virtual Dungeon (Bosses) (Unit Level: 100+)",
            247: "Legend Stage 2",
            388: "Legend Stage 3",
            358: "Select",
        }
        self.rows = {
            222: "Magic Hills (Elf Invasion)",
            275: "Spirit Invasion",
            325: "Space Center",
            376: "Fabled Kingdom (Generals)",
            428: "Ruined City (Midnight)",
            382: "Virtual Dungeon (Bosses)",
        }
        self.top = menu((222, 275, 325, 376, 428))
        self.lower = menu((382,), thumb=59)

    def caption(self, frame, box, score):
        """Return the recorded words only at the matching label or row position."""
        left, top, right, bottom = box
        if (left, right) == (655, 698):
            return "Main"
        if left == 621:
            return self.rows.get((top + bottom) // 2, "")
        return self.labels.get(left, "")

    def test_covered_switch_needs_first_word_and_color_and_a_real_list(self):
        self.assertEqual(list_mode(self.top, self.reader), "Legend")
        self.assertIsNone(list_mode(menu(color="#ffbb00"), self.reader))
        self.assertIsNone(quick_world(self.lower, self.reader, Target.parse("Virtual Dungeon Infinite")))
        self.labels[610] = "Select Mode"
        self.assertIsNone(list_mode(self.top, self.reader))
        self.labels[610] = "Select World"
        # The next party dialog still shows the list and Select behind it.
        paint = ImageDraw.Draw(self.lower)
        paint.rectangle((567, 185, 615, 225), fill="red")
        paint.line((574, 190, 608, 220), fill="white", width=9)
        self.assertIsNone(list_mode(self.lower, self.reader))

    def test_one_verified_scroll_and_no_second_toggle_for_an_open_legend_list(self):
        sends = []
        top = self.top

        class Wheel:
            def confirmed_menu_tick(self, point, sign, verify):
                sends.append(sign)
                return verify(top)

            continue_list = confirmed_menu_tick

        desktop = Wheel()
        desktop.click = Mock()
        desktop.capture = Mock(return_value=self.lower)
        run = SimpleNamespace(
            reader=self.reader,
            frame=top,
            words=selector_scan(top, self.reader, lists=True),
            desktop=desktop,
            wait=Mock(),
            note=Mock(),
        )

        def after_wheel(scan):
            run.frame = self.lower
            return scan(run.frame)

        run.read = after_wheel
        self.assertEqual(
            [w.text for w in run.words[2:]],
            ["Magic Hills", "Spirit Invasion", "Space Center", "Fabled Kingdom", "Ruined City"],
        )
        select_fixed(run, self.target)
        self.assertEqual(sends, [-1])
        self.assertEqual(
            [c.args[0] for c in desktop.click.call_args_list],
            [normalized((680, 382)), normalized((290, 274))],
        )
        self.reader.full.assert_not_called()

    def test_wait_for_a_real_list_change_before_using_a_shared_world_name(self):
        old = [word("Select World"), word("Legend Stages"), word("Virtual Dungeon", 0.85, 0.61)]
        new = selector_scan(self.lower, self.reader, lists=True)
        run = SimpleNamespace(frame=self.lower, read=Mock(side_effect=[old, new]), note=Mock(), wait=Mock())
        self.assertEqual(selector_view(run, self.target), new)
        run.wait.assert_called_once()

    def test_selected_title_controls_launch_even_when_the_requested_row_is_visible(self):
        run = SimpleNamespace(
            reader=self.reader, frame=self.lower, level=self.level, note=Mock(), desktop=Mock(), wait=Mock()
        )
        trip = StageEntry(run, self.target, False)
        rows = legend_details(self.lower, self.reader, self.target)
        self.assertIsNotNone(act_row(rows, "Act 2", "Legend"))
        self.assertIsNone(act_row(rows, "Act 2", "Story"))
        self.assertIsNone(selected_act(rows))
        self.assertIsNone(launch_scan(run, self.lower, 0, 1))
        button = word("Select", 0.5, 0.73)
        with self.assertRaisesRegex(ValueError, "Act 3 instead of Act 2"):
            trip.advance_launch([*rows, word("Legend Stage 3", 0.56, 0.38), button])
        with self.assertRaisesRegex(ValueError, "Cannot verify"):
            trip.advance_launch([*rows, button])
        with self.assertRaisesRegex(ValueError, "Cannot verify"):
            trip.advance_launch([*rows, word("Act 2", 0.13, 0.45), button])
        self.assertEqual(trip.launch_step, 0)
        run.desktop.click.assert_not_called()
        self.labels[388] = "Legend Stage 2"
        words = launch_scan(run, self.lower, 0, 2)
        self.assertEqual(selected_act(words), "Act 2")
        trip.advance_launch(words)
        run.desktop.click.assert_called_once_with(normalized(SELECT))

    def test_wrong_list_world_chapter_and_disabled_select_all_withhold_launch(self):
        with self.assertRaisesRegex(ValueError, "list is no longer open"):
            check_selection([word("Legend Stages", *normalized(LEGEND_TAB))], self.target)
        self.labels[388] = "Legend Stage 2"
        for left, text in (
            (655, "Legend Stages"),
            (232, "Ruined City (Midnight)"),
            (388, "Legend Stage 12"),
            (358, "Locked"),
        ):
            with self.subTest(text=text):
                previous = self.labels[left]
                self.labels[left] = text
                self.assertIsNone(legend_details(self.lower, self.reader, self.target, launch=True))
                self.labels[left] = previous
        self.lower.putpixel((350, 437), (80, 80, 80))
        self.assertIsNone(legend_details(self.lower, self.reader, self.target, launch=True))
