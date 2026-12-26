"""Regression checks for lobby, stage selection and the first opening vote."""

import threading
import unittest
from unittest.mock import MagicMock, patch

from PIL import Image, ImageDraw

from aa_cli.config.fixed import normalized
from aa_cli.gameplay.live import Run
from aa_cli.navigation.journey import enter_match
from aa_cli.navigation.party import wait_for_public_match
from aa_cli.navigation.selector import Target, scroll_selector
from aa_cli.vision.signals import (
    FIELD,
    field_visible,
    lobby_surface,
    minimap_frame,
    visible_cards,
)
from tests.support.screens import Lines, marker, prompt, word
from tests.support.terrain import field
from tests.support.transitions import Screens


def bright_lobby():
    # Make the gear, hotbar and all four areas of the old rim detector
    # positive. The broad sky and the Play / Servers tiles are lobby cues.
    f = field()
    d = ImageDraw.Draw(f)
    d.rectangle((640, 435, 799, 599), fill="#1ceafa")
    d.rectangle((62, 274, 110, 321), fill="#18faff")
    for y in (306, 411):
        d.rectangle((65, y, 106, y + 12), fill="black")
        d.rectangle((70, y + 1, 94, y + 5), fill="white")
    d.rectangle((215, 518, 239, 525), fill="white")
    d.rectangle((218, 562, 250, 569), fill="white")
    return f


class EntryCamera(unittest.TestCase):
    def test_public_entry_accepts_independent_match_controls_without_gear(self):
        r = self.r
        match = field()
        draw = ImageDraw.Draw(match)
        draw.rectangle((0, 546, 50, 599), fill="black")
        draw.rectangle((231, 43, 558, 49), fill="lime")
        match.paste(prompt().crop((298, 30, 502, 126)), (298, 30))
        draw.rectangle((761, 285, 777, 303), fill="gold")
        draw.rectangle((766, 289, 772, 297), fill="white")
        r.desktop.capture.side_effect = [bright_lobby(), match]
        wait_for_public_match(r)
        self.assertIs(r.frame, match)
        self.assertTrue(r.launched_match)
        self.assertTrue(r.prestart)
        r.desktop.click.assert_not_called()

    def setUp(self):
        self.r = Run(None, "Planet Greenie Infinite", threading.Event())
        self.r.reader = Lines()
        self.r.desktop = MagicMock()
        self.r.wait = MagicMock()

    def test_shared_gear_portraits_and_cyan_do_not_create_match(self):
        f = bright_lobby()
        self.assertTrue(visible_cards(f))
        self.assertTrue(lobby_surface(f))
        self.assertFalse(minimap_frame(f))
        self.assertFalse(field_visible(f, True))
        # Removing the sidebar alone must not make solid cyan into a map.
        ImageDraw.Draw(f).rectangle((0, 230, 120, 430), fill="black")
        self.assertFalse(lobby_surface(f))
        self.assertFalse(field_visible(f, True))

    def test_lobby_beats_stale_wave_and_field_tokens(self):
        r = self.r
        r.frame = bright_lobby()
        r.words = [FIELD, word("Wave 1", 0.25, 0.1), word("Play", 0.1), word("Areas", 0.95)]
        r.read = MagicMock(return_value=r.words)
        with patch("aa_cli.navigation.journey.fixed_hall", side_effect=InterruptedError("hall")) as route:
            self.assertRaises(InterruptedError, enter_match, r)
        route.assert_called_once()
        self.assertFalse(r.launched_match)
        r.prepare_view()
        r.entering = False
        r.phase = "opening"
        self.assertFalse(r.widen_view())
        self.assertFalse(r.camera_screen(r.frame))
        r.desktop.zoom_out.assert_not_called()
        r.desktop.top_down.assert_not_called()
        r.desktop.menu_tick.assert_not_called()
        r.desktop.click.assert_not_called()

    def test_dropped_settings_still_zooms_before_yes_with_fresh_prompt(self):
        r = self.r
        f = prompt()
        r.reader.wave = ""
        r.phase = "opening"
        r.entering = False
        r.setup_start = r.clock()
        r.frame = f
        r.words = [word("Starts in: 3", 0.5, 0.22)]
        events = []
        r.desktop.top_down.side_effect = lambda: events.append("top_down")

        def yes(p, verify):
            self.assertTrue(verify(f))
            events.append("yes")
            return True

        r.desktop.confirmed_click.side_effect = yes
        self.assertFalse(r.handle_ballot(f))
        self.assertTrue(r.widen_view())
        self.assertTrue(r.handle_ballot(f))
        self.assertEqual(events, ["top_down", "yes"])
        self.assertFalse(r.widen_view())
        r.reset_match()
        self.assertFalse(r.camera_screen(f))
        self.assertFalse(r.handle_ballot(f))

    def test_declined_zoom_does_not_unlock_start(self):
        r = self.r
        r.frame = prompt()
        r.entering = False
        r.phase = "opening"
        r.setup_start = r.clock()
        r.words = [word("Starts in: 3", 0.5, 0.22)]
        r.desktop.top_down.return_value = False
        r.widen_view()
        self.assertNotIn("Camera", r.setup_times)
        self.assertFalse(r.handle_ballot(r.frame))
        self.assertFalse(r.zoom_tried)
        r.desktop.confirmed_click.assert_not_called()

    def test_camera_confirmation_rejects_lobby_fade_and_entry(self):
        r = self.r
        self.assertFalse(r.camera_screen(prompt()))
        r.entering = False
        r.phase = "setup"
        self.assertFalse(r.camera_screen(bright_lobby()))
        self.assertFalse(r.camera_screen(Image.new("RGB", (800, 600))))
        self.assertTrue(r.camera_screen(prompt()))

    def test_verified_ryn_first_page_through_vote_has_no_wheel(self):
        ui = Screens()
        ui.run.level = self.r.level
        room = marker("ModeCancel")
        ui.add(word("Select World"), word("Planet Greenie", 0.81, 0.414), frame=room)
        ui.add(word("Planet Greenie", 0.31, 0.24), word("Infinity", 0.35, 0.39), frame=room)
        ui.add(word("Select Stage"), frame=room)
        ui.add(word("Play Here")).add(word("Start")).fade(4).add(frame=marker("VoteStart"), count=2)
        ui.enter()
        self.assertEqual(
            [c.args[0] for c in ui.desktop.click.call_args_list],
            [normalized(p) for p in ((630, 250), (285, 235), (400, 435), (330, 325), (400, 465))],
        )
        ui.desktop.menu_tick.assert_not_called()
        ui.desktop.zoom_out.assert_not_called()
        ui.desktop.top_down.assert_not_called()
        ui.desktop.confirmed_click.assert_not_called()
        self.assertTrue(ui.run.prestart)

    def test_unreadable_top_label_never_scrolls_over_the_default_first_page(self):
        ui = Screens()
        ui.run.level = self.r.level
        ui.add(word("Select World"), word("Walled City", 0.81, 0.50), count=3)
        ui.add(word("Planet Greenie", 0.31, 0.24), word("Act 1", 0.35, 0.45), count=2)
        ui.add(word("Start")).add(word("Wave 1", 0.26, 0.11))
        ui.enter()
        ui.desktop.menu_tick.assert_not_called()
        self.assertEqual(
            [c.args[0] for c in ui.desktop.click.call_args_list[:2]],
            [normalized((630, 250)), normalized((285, 235))],
        )

    def test_menu_vanishes_during_hover(self):
        class Mouse:
            def confirmed_menu_tick(self, point, direction, check):
                return check(bright_lobby())

        r = self.r
        r.desktop = Mouse()
        r.reader = lambda frame: [word("Play", 0.1), word("Areas", 0.95)]
        with self.assertRaisesRegex(ValueError, "No wheel input"):
            scroll_selector(
                r,
                (0.80, 0.50),
                -1,
                rows={"Walled City": word("Walled City", 0.8, 0.5)},
                target=Target.parse("Magic Town Infinite"),
            )

    def test_fixed_route_ignores_an_opposite_door_label(self):
        ui = Screens()
        ui.run.level = self.r.level
        ui.add(word("Empty", 0.23, 0.30), count=2)
        ui.add(word("Select World"), word("Planet Greenie", 0.86, 0.415))
        ui.add(word("Planet Greenie", 0.32, 0.21), word("Infinite", 0.35, 0.39))
        ui.add(word("Start")).add(word("Wave 1", 0.26, 0.11))
        ui.enter()
        self.assertEqual(ui.desktop.walk.call_args.args, ("WD", 4.8))
        self.assertEqual(ui.desktop.walk.call_args.kwargs["lead"], 0.3)
