"""World selector checks using live Roblox frames from the Shibuya run."""

import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from PIL import Image

from aa_cli.config.levels import STORY
from aa_cli.navigation.selector import Target, fast_seek, quick_world, world_thumb
from aa_cli.vision.reading import Reader
from tests.support.files import REPORTS, gameplay_image


class WorldScroll(unittest.TestCase):
    def test_shifted_scrollbar_keeps_shibuya_on_fast_route(self):
        root = REPORTS
        target = Target.parse("Shibuya District Infinite")
        reader = Reader()
        with (
            gameplay_image(root / "shibuya-scroll.png") as mid,
            gameplay_image(root / "shibuya-selected.png") as end,
        ):
            self.assertEqual(world_thumb(mid), 84)
            self.assertGreater(world_thumb(end), world_thumb(mid))
            visible = quick_world(mid, reader, target, all_rows=True)
            self.assertIn("Magic Town", [w.text for w in visible])

            class Wheel:
                def confirmed_menu_tick(self, point, direction, verify):
                    self.direction = direction
                    return verify(mid)

                def continue_list(self, point, direction, verify):
                    return verify(end)

            run = SimpleNamespace(
                frame=mid,
                desktop=Wheel(),
                reader=reader,
                note=Mock(),
                wait=Mock(),
                read=lambda scan: scan(end),
            )
            result = fast_seek(run, target, STORY, [w.text for w in visible])
            self.assertEqual(run.desktop.direction, -1)
            self.assertEqual([w.text for w in result], ["Shibuya District"])

    def test_no_scrollbar_on_empty_or_bright_screen(self):
        for color in ("black", "white"):
            self.assertIsNone(world_thumb(Image.new("RGB", (800, 600), color)))

    def test_ant_kingdom_two_ticks_without_full_selector_scan(self):
        root = REPORTS
        target = Target.parse("Ant Kingdom Infinite")
        reader = Reader()
        with (
            gameplay_image(root / "selector-before.png") as top,
            gameplay_image(root / "ant-thumb43.png") as ant,
        ):
            visible = quick_world(top, reader, target, all_rows=True)
            self.assertIn("Navy Bay", [w.text for w in visible])
            self.assertEqual(
                [w.text for w in quick_world(ant, reader, target, all_rows=True)],
                ["Navy Bay", "Fiend City", "Spirit World", "Ant Kingdom"],
            )
            ticks = []

            class Wheel:
                def confirmed_menu_tick(self, point, direction, verify):
                    ticks.append(direction)
                    return verify(top)

                def continue_list(self, point, direction, verify):
                    ticks.append(direction)
                    return verify(ant)

            run = SimpleNamespace(
                frame=top,
                desktop=Wheel(),
                reader=reader,
                note=Mock(),
                wait=Mock(),
                read=lambda scan: scan(ant),
            )
            result = fast_seek(run, target, STORY, [w.text for w in visible])
            self.assertEqual(ticks, [-1, -1])
            self.assertEqual([w.text for w in result], ["Ant Kingdom"])
