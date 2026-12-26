"""Synthetic placement overlays. These tests send no game input."""
from fixture_support import gameplay_image

import threading
import unittest
from unittest.mock import MagicMock, call

from PIL import Image, ImageDraw

from aa_cli.vision.field import Card, Hud
from aa_cli.gameplay.live import Run
from aa_cli.vision.scene import moved, scene
from aa_cli.vision.preview import blocked_sites, overlay_only
from aa_cli.gameplay.squad import Unit

A, B, C = (0.31, 0.51), (0.54, 0.42), (0.67, 0.35)


def ground():
    im = Image.new("RGB", (800, 600), "#1c48d8")
    ImageDraw.Draw(im).rectangle((450, 154, 732, 312), fill="#41a052")
    return im


def tint(im, *sites):
    im = im.copy()
    for x, y in sites:
        x, y = round(x * 800), round(y * 600)
        rect = (x - 22, y - 22, x + 23, y + 23)
        im.paste(Image.blend(im.crop(rect), Image.new("RGB", (45, 45), "red"), 0.43), rect)
    return im


class Color(unittest.TestCase):
    def test_scarlet_road_on_rust_colored_ground(self):
        before = Image.new("RGB", (800, 600), (155, 84, 59))
        after = before.copy()
        ImageDraw.Draw(after).rectangle((222, 260, 285, 355), fill="red")
        self.assertEqual(blocked_sites(before, after, [A, B]), {A})

    def test_blue_and_green_ground(self):
        f = ground()
        self.assertEqual(blocked_sites(f, tint(f, A, C), [A, B, C]), {A, C})

    def test_existing_red_new_bars_and_hud(self):
        f = ground()
        d = ImageDraw.Draw(f)
        d.rectangle((222, 260, 285, 355), fill="red")
        g = tint(f, (0.5, 0.9))
        d = ImageDraw.Draw(g)
        d.rectangle((380, 249, 484, 255), fill="red")
        d.rectangle((533, 162, 539, 248), fill="red")
        self.assertFalse(blocked_sites(f, g, [A, B, C, (0.5, 0.9)]))

    def test_occluded_footprint_requires_surrounding_tint(self):
        f = ground()
        d = ImageDraw.Draw(f)
        d.rectangle((210, 300, 290, 311), fill="red")
        self.assertEqual(blocked_sites(f, tint(f, A), [A]), {A})
        g = f.copy()
        ImageDraw.Draw(g).rectangle((390, 244, 470, 259), fill="red")
        self.assertFalse(blocked_sites(f, g, [B]))

    def test_new_red_on_white(self):
        f = Image.new("RGB", (800, 600), "white")
        self.assertEqual(blocked_sites(f, tint(f, A), [A, B]), {A})

    def test_big_tint_has_to_leave_fixed_landmarks(self):
        f = ground()
        g = f.copy()
        box = (160, 137, 640, 415)
        g.paste(Image.blend(f.crop(box), Image.new("RGB", (480, 278), "red"), 0.82), box)
        g.paste(f.crop((290, 205, 485, 399)), (290, 205))
        self.assertTrue(moved(scene(f), g))
        self.assertTrue(overlay_only(scene(f), scene(f), scene(g)))
        self.assertFalse(overlay_only(scene(f), scene(f), scene(Image.new("RGB", f.size, "red"))))
        self.assertFalse(overlay_only(scene(f), scene(f), scene(Image.new("RGB", f.size, "orange"))))


class Preview(unittest.TestCase):
    def setUp(self):
        r = self.r = Run(None, "Planet Greenie Infinite", threading.Event())
        self.base = r.frame = ground()
        r.sites = [A, B, C]
        r.hills = [C, B]
        r.units = {1: Unit("Zombie", "ground")}
        r.initial = [Card(0.30, 0.90, 400, 1)]
        r.reference = scene(r.frame)
        r.wait = MagicMock()
        r.desktop = MagicMock()
        r.note = MagicMock()

    def views(self, *items):
        views = iter(items)

        def observe():
            cash, frame, feedback = next(views)
            self.r.frame = frame
            return Hud(cash, self.r.initial, feedback, False, True)

        self.r.observe = observe

    def test_reranks_then_spends_and_waits_for_cap(self):
        r = self.r
        red = tint(self.base, A, B)
        r.desktop.capture.return_value = red
        self.views(
            (900, self.base, ""),
            (900, red, ""),
            (500, self.base, ""),
            (500, self.base, ""),
            (500, self.base, "cap"),
        )
        r.place()
        self.assertEqual(r.used, {C})
        self.assertEqual(r.desktop.click.call_args_list, [call((0.3, 0.9)), call(C), call((0.3, 0.9))])
        self.assertTrue(r.deployed())
        self.assertEqual(r.placed[1], 1)
        self.assertFalse(r.rejected[1])
        self.assertEqual(r.next_site(1), A)
        self.assertIsNone(r.preview_base)

    def test_verified_walk_does_not_skip_fallback_lane(self):
        from pathlib import Path
        def capture(i):
            with gameplay_image(Path(__file__).parent/"fixtures"/f"ant-road{i}.png") as f:
                return f.convert("RGB")
        r=self.r
        r.level="Ant Kingdom Infinite"
        r.frame=capture(0)
        r.visual_mode=r.walk_checked=True
        r.path_info={"source":"Placement previews near player"}
        r.desktop.capture.side_effect=[capture(1),capture(2)]
        r.check_counter=MagicMock(return_value=False)
        r.next_site=MagicMock(side_effect=InterruptedError)
        with self.assertRaises(InterruptedError):
            r.aim_preview(1,r.initial[0],A)
        self.assertEqual(r.path_info["source"],"Placement preview road")
        self.assertGreater(len(r.lane_overlay[0]),200)
        r.desktop.walk.assert_not_called()

    def test_early_flash_passes(self):
        r = self.r
        r.desktop.capture.side_effect = [tint(self.base, A), self.base]
        self.views((1200, self.base, ""))
        self.assertEqual(r.aim_preview(1, r.initial[0], A)[0], A)
        self.assertFalse(r.red_skips)

    def test_late_red_and_hill(self):
        r = self.r
        r.units[1].terrain = "hill"
        red = tint(self.base, C)
        r.desktop.capture.return_value = self.base
        self.views((1200, red, ""), (1200, red, ""), (1200, red, ""))
        self.assertEqual(r.aim_preview(1, r.initial[0], C)[0], B)
        self.assertEqual(r.desktop.aim.call_args_list, [call(C), call(B)])

    def test_late_red_on_final_hover_cancels_spend(self):
        r = self.r
        base = self.base

        class Desktop:
            def __init__(self):
                self.aim = MagicMock()
                self.click = MagicMock()
                self.deselect = MagicMock()

            def capture(self):
                return base

            def confirmed_click(self, point, check):
                return check(tint(base, point))

        r.desktop = Desktop()
        self.views((1200, base, ""), (1200, base, ""), (1200, base, ""), (1200, base, "cap"))
        r.place()
        self.assertEqual(r.desktop.click.call_args_list, [call((0.3, 0.9)), call((0.3, 0.9))])
        self.assertFalse(r.placed)
        self.assertTrue(r.deployed())

    def test_all_red_never_counts_as_full(self):
        r = self.r
        red = tint(self.base, A, B, C)
        r.desktop.capture.return_value = red
        self.views((1200, self.base, ""), (1200, red, ""), (1200, red, ""))
        with self.assertRaisesRegex(ValueError, "red highlights"):
            r.place()
        r.desktop.click.assert_called_once_with((0.3, 0.9))
        r.desktop.deselect.assert_called_once()
        self.assertFalse(r.capped or r.placed or r.rejected[1])

    def test_late_limit_takes_precedence(self):
        red = tint(self.base, A, B, C)
        self.r.desktop.capture.return_value = red
        self.views((1200, self.base, ""), (1200, red, ""), (1200, red, "cap"))
        self.r.place()
        self.r.desktop.click.assert_called_once_with((0.3, 0.9))
        self.assertEqual(self.r.capped, {1})
