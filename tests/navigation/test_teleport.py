"""Exercise navigation with synthetic screenshots and the real transition reader."""

import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, call, patch

from PIL import Image, ImageDraw

from aa_cli.config.fixed import PLAY, PLAY_HERE, REGULAR, REGULAR_TILE, SELECT, START, normalized
from aa_cli.desktop.driver import Desktop
from aa_cli.gameplay.live import Run
from aa_cli.navigation.journey import CHOOSE_PARTY, StageEntry, launch_scan
from aa_cli.navigation.lobby import LobbyScan, doorway, enter_hall, fixed_hall, regular_destination
from aa_cli.navigation.results import replay_match
from aa_cli.navigation.selector import Target, check_selection, seek_row, selected_act, world_heading
from aa_cli.vision.field import blackout
from tests.support.screens import Lines, marker, word
from tests.support.transitions import Screens


class Teleport(unittest.TestCase):
    def test_oversized_and_closing_picker_use_small_crops_without_a_full_read(self):
        ui = Screens()
        scan = LobbyScan()
        reader = Lines()
        for phase, rect, y in (
            ("chooser", (421, 421, 643, 463), 442),
            ("hall", (410, 345, 496, 366), 356),
        ):
            with self.subTest(phase=phase):
                scan.expect = phase
                reader.line = lambda f, box, score: "Regular Stages" if box == rect else ""
                (tile,) = scan.read(ui.scene, reader)
                self.assertAlmostEqual(tile.y * 600, y, delta=1)
                reader.full.assert_not_called()

    def test_expanding_regular_stages_card_uses_the_settled_tile_on_first_press(self):
        # In the recorded miss, the title was at y=359 while the picker
        # grew. By mouse-down the card began at y=330, below the old click.
        ui = Screens()
        run = ui.run
        run.reader = Lines()
        run.frame = ui.add().capture()
        run.words = [word("Regular Stages", *normalized((454, 359)))]
        settled = [word("Regular Stages", *normalized((512, 421)))]
        with patch("aa_cli.navigation.lobby.lobby_read", side_effect=[settled, [word("0/4")]]):
            enter_hall(run)
        ui.desktop.lobby_click.assert_called_once_with(normalized(REGULAR_TILE), "Regular Stages")

    def test_small_picker_uses_title_only_and_never_clicks_a_missing_card(self):
        ui = Screens()
        scan = LobbyScan()
        scan.expect = "chooser"
        reader = Lines()
        reader.line = lambda f, box, score: "Pick Teleport" if box[1] == 221 else ""
        words = scan.read(ui.scene, reader)
        self.assertEqual([w.text for w in words], ["Pick Teleport"])
        reader.full.assert_not_called()
        ui.run.reader, ui.run.frame, ui.run.words = reader, ui.scene, words
        with patch("aa_cli.navigation.lobby.lobby_read", return_value=words):
            with self.assertRaisesRegex(ValueError, "did not settle"):
                enter_hall(ui.run)
        ui.desktop.lobby_click.assert_not_called()

    def test_original_picker_requires_a_stable_row(self):
        ui = Screens()
        ui.run.frame, ui.run.reader = ui.scene, Lines()
        ui.run.words = [word("Regular Stages", *normalized(REGULAR))]
        with patch("aa_cli.navigation.lobby.lobby_read", return_value=ui.run.words) as read:
            self.assertEqual(regular_destination(ui.run), REGULAR)
        read.assert_called_once()

    def test_legend_titles_from_the_scrolled_virtual_dungeon_list(self):
        # These five labels appeared together in the blocked recording.
        # A row authorizes a world click, never the subsequent act click.
        words = [
            word(text, 0.87, y / 600)
            for text, y in (
                ("Space Center", 228),
                ("Fabled Kingdom(Generals)", 280),
                ("Ruined City (Midnight)", 332),
                ("Virtual Dungeon(Bosses)", 383),
                ("Dungeon Throne", 435),
            )
        ]
        run = SimpleNamespace(frame=Image.new("RGB", (800, 600)))
        for title, y in (("Fabled Kingdom", 280), ("Ruined City", 332), ("Virtual Dungeon", 383)):
            with self.subTest(title=title):
                target = Target(title, "Legend", "Act 1")
                self.assertEqual(seek_row(run, target, True, words), (0.87, y / 600))
                self.assertFalse(world_heading(words, title, "Legend"))
        details = [word("Virtual Dungeon（Bosses） (Unit Level: 100+)", 0.45, 0.31)]
        self.assertTrue(world_heading(details, "Virtual Dungeon", "Legend"))
        self.assertFalse(world_heading(details, "Virtual Dungeon", "Story"))
        other = [word("Virtual Dungeon (Shop)", 0.45, 0.31)]
        self.assertFalse(world_heading(other, "Virtual Dungeon", "Legend"))

    def test_launch_ignores_an_old_dialog_and_immediate_duplicate(self):
        ui = Screens()
        ui.run.clock = lambda: ui.time
        ui.run.frame = ui.scene
        ui.desktop.click = MagicMock()
        target = Target.parse(ui.run.level)
        trip = StageEntry(ui.run, target, multiplayer=False)
        for label in ("Play Here", "Play Here", "Select", "Start"):
            trip.advance_launch([word(label)])
        self.assertEqual(
            ui.desktop.click.call_args_list, [call(normalized(PLAY_HERE)), call(normalized(START))]
        )
        # Another trip gets its own launch history, even on the same Run.
        next_trip = StageEntry(ui.run, target, multiplayer=False)
        next_trip.advance_launch([word("Play Here")])
        self.assertEqual(ui.desktop.click.call_args_list[-1], call(normalized(PLAY_HERE)))

    def test_loading_frame_scans_start_marker_only_once(self):
        frame = Image.new("RGB", (800, 600), "black")
        run = SimpleNamespace(reader=Lines())
        with patch("aa_cli.navigation.journey.locate", return_value=None) as locate:
            launch_scan(run, frame, CHOOSE_PARTY, 1)
        self.assertEqual(locate.call_args_list.count(call(frame, "StartStoryButton")), 1)

    def test_custom_stage_approaches_the_nearest_empty_door_instead_of_a_quest(self):
        # A custom world has no saved menu row. Its route has to read the
        # same doorway signs as the standard hall before choosing the act.
        ui = Screens()
        ui.run.level = "Faraway World Act 2"
        ui.add(word("0/100", 0.5), word("Players: 0/4", 0.23), word("Empty Room (0/4)", 0.62))
        ui.add(word("Select World"), word("Faraway World", 0.81))
        ui.add(word("Select Act"), word("Faraway World", 0.32, 0.24), word("Act 2", 0.34, 0.51))
        ui.add(word("Confirm")).add(word("Start")).add(word("Wave 1", 0.5, 0.08))
        ui.enter()
        ui.desktop.approach.assert_called_once_with(0.62)
        self.assertTrue(ui.run.launched_match)
        self.assertEqual(ui.desktop.click.call_count, 4)

    def test_custom_stage_ignores_quest_counters_and_occupied_doors(self):
        ui = Screens()
        ui.run.level = "Faraway World Act 2"
        ui.add(word("0/100"), word("Players: 1/4"), word("Empty", 0.02))
        ui.add(word("Wave 3", 0.5, 0.08))
        ui.enter()
        ui.desktop.approach.assert_not_called()
        ui.desktop.click.assert_not_called()

    def test_infinite_list_row_does_not_verify_the_selected_act(self):
        target = Target.parse("Planet Greenie Infinite")
        choices = [word("Infinite Mode", 0.36, 0.42), word("Start", 0.5, 0.7)]
        self.assertIsNone(selected_act(choices))
        with self.assertRaisesRegex(ValueError, "Act 1"):
            check_selection(choices + [word("Act 1", 0.56, 0.41)], target)
        self.assertEqual(selected_act([word("Infinite Mode", 0.13, 0.45)]), "Infinite")

    def test_two_teleports_to_wave_with_delayed_room_and_stale_act_list(self):
        ui = Screens()
        ui.add(word("Play", 0.1)).add(word("Regular Stages"))
        ui.fade(45).add(word("Play", 0.1)).fade(7).add(word("Loading server..."), count=5)
        # The hall has no readable room signs. An empty OCR result during the
        # actual walk and a delayed Cancel glyph must not cause a second Play.
        ui.add(count=3).add(count=2).add(count=4)
        ui.add(frame=marker("ModeCancel"))
        ui.add(word("Select World"), word("Magic Town", 0.87, 0.625), count=2)
        ui.add(word("Planet Greenie", 0.3), word("Act 2", 0.35), count=3)
        ui.add(word("Magic Town (Unit Level 10)", 0.3, 0.22), word("Act 2", 0.35, 0.51), count=2)
        ui.add(word("Select Act"), word("Cancel", 0.5, 0.92)).add(word("Play Here"))
        ui.add(word("Start")).fade(38).add(word("Joining server..."))
        ui.add(frame=marker("VoteStartLaptop"), count=2).add(word("Wave 1", 0.5, 0.08))
        ui.enter()
        self.assertTrue(ui.run.prestart)
        self.assertEqual(ui.index, len(ui.frames) - 1)
        self.assertEqual(ui.run.transitions, 2)
        self.assertGreater(ui.time, 20)
        self.assertEqual(
            ui.desktop.lobby_click.call_args_list,
            [call(normalized(PLAY), "Play"), call(normalized(REGULAR), "Regular Stages")],
        )
        self.assertEqual(ui.desktop.walk.call_args_list, [call("WD", 4.8, stop_when=doorway, lead=0.3)])
        ui.desktop.menu_tick.assert_not_called()
        ui.desktop.scroll.assert_not_called()
        self.assertEqual(
            ui.desktop.click.call_args_list,
            [call(normalized(p)) for p in [(696, 375), (288, 308), SELECT, PLAY_HERE, START]],
        )
        self.assertGreater(ui.inputs[2][0], 59)
        ui.desktop.orbit.assert_not_called()

    def test_open_room_after_fade_skips_movement_and_uses_visible_shifted_rows(self):
        ui = Screens()
        ui.add(word("Regular Stages")).fade(20)
        ui.add(word("Select a World"), word("Magic Town", 0.83, 0.46), count=4)
        ui.add(word("Magic Town", 0.32), word("Act 2", 0.33, 0.62), count=2)
        ui.add(word("Start")).add(word("Wave 1", 0.5, 0.1))
        ui.enter()
        ui.desktop.walk.assert_not_called()
        ui.desktop.lobby_click.assert_called_once_with(normalized(REGULAR), "Regular Stages")
        self.assertEqual(
            ui.desktop.click.call_args_list,
            [call((0.83, 0.46)), call((0.33, 0.62)), call(normalized(START))],
        )

    def test_scrolled_list_moves_up_from_later_world_without_clicking_wrong_row(self):
        ui = Screens()
        ui.add(word("Select World"), count=2)
        ui.add(word("Select World"), word("Magic Hills", 0.86, 0.62))
        ui.add(word("Select World"), word("Magic Town", 0.79, 0.625))
        ui.add(word("Magic Town", 0.32), word("Act 2", 0.36, 0.51), count=2)
        ui.add(word("Start")).add(word("Wave 1", 0.5, 0.1))
        ui.enter()
        ui.desktop.menu_tick.assert_called_once_with(normalized((688, 372)), 1)
        ui.desktop.scroll.assert_not_called()
        self.assertEqual(
            ui.desktop.click.call_args_list,
            [call((0.79, 0.625)), call(normalized((288, 308))), call(normalized(START))],
        )
        ui.desktop.lobby_click.assert_not_called()

    def test_offscreen_world_then_infinite_in_separate_panes(self):
        ui = Screens()
        ui.run.level = "Magic Town Infinite"
        title = word("Select World")
        ui.add(title, word("Walled City", 0.80, 0.53), count=3)
        ui.add(title, word("Navy Bay", 0.80, 0.42), word("Fiend City", 0.81, 0.55))
        ui.add(title, word("Magic Town", 0.8, 0.61))
        ui.add(word("Magic Town", 0.3, 0.235), word("Act 3", 0.35, 0.48), count=2)
        ui.add(word("Magic Town", 0.3, 0.235), word("Infinity", 0.34, 0.37))
        ui.add(word("Start")).add(word("Wave 1", 0.5, 0.10))
        ui.enter()
        self.assertEqual(
            ui.desktop.menu_tick.call_args_list,
            [call((0.8, 0.53), -1), call((0.81, 0.55), -1), call((0.35, 0.48), 1)],
        )
        self.assertEqual(
            ui.desktop.click.call_args_list,
            [call((0.8, 0.61)), call((0.34, 0.37)), call(normalized(START))],
        )
        ui.desktop.scroll.assert_not_called()

    def test_same_list_rehovers_once_and_does_not_click_wrong_level(self):
        ui = Screens()
        ui.add(word("Select World"), word("Walled City", 0.84, 0.54), count=5)
        with self.assertRaisesRegex(ValueError, "list did not move"):
            ui.enter()
        attempts = ui.desktop.menu_tick.call_args_list
        self.assertEqual(len(attempts), 2)
        self.assertNotEqual(attempts[0].args[0], attempts[1].args[0])
        ui.desktop.click.assert_not_called()
        ui.desktop.scroll.assert_not_called()

    def test_background_only_motion_stops_after_one_tick(self):
        ui = Screens()
        initial = (word("Select World"), word("Walled City", 0.83, 0.54))
        ui.add(*initial, count=3)
        zoom = ui.scene.copy()
        ImageDraw.Draw(zoom).rectangle((0, 65, 460, 200), fill="white")
        ui.add(*initial, frame=zoom)
        with self.assertRaisesRegex(ValueError, "avoid camera zoom"):
            ui.enter()
        ui.desktop.menu_tick.assert_called_once()
        ui.desktop.click.assert_not_called()

    def test_legend_and_infinite_select_their_own_rows(self):
        for level, world, act, world_pos, act_pos in [
            ("Magic Hills (Legend) Act 3", "Magic Hills", "Act 3", (696, 238), (290, 309)),
            ("Planet Greenie Infinite", "Planet Greenie", "Infinity", (696, 249), (288, 239)),
        ]:
            with self.subTest(level=level):
                ui = Screens()
                ui.run.level = level
                ui.add(word("Select Stage"), count=4 if "Legend" in level else 3)
                ui.add(word(world, 0.32, 0.25), word(act, *normalized(act_pos)), count=2)
                ui.add(word("Start")).add(word("Wave 1", 0.5, 0.1))
                ui.enter()
                self.assertEqual(
                    ui.desktop.click.call_args_list[-3:],
                    [call(normalized(p)) for p in [world_pos, act_pos, START]],
                )
                if "Legend" in level:
                    self.assertEqual(ui.desktop.click.call_args_list[0], call(normalized((701, 140))))

    def test_wrong_visible_act_blocks_the_coordinate_click(self):
        ui = Screens()
        ui.add(word("Select World"), word("Magic Town", 0.87, 0.625), count=3)
        ui.add(
            word("Magic Town", 0.36, 0.22), word("Act 1", 0.36, 0.45), word("Act 4", 0.36, 0.51), count=2
        )
        with self.assertRaisesRegex(ValueError, "Cannot read Act 2"):
            ui.enter()
        ui.desktop.click.assert_called_once_with(normalized((696, 375)))

    def test_direct_play_fade_to_hall_without_signs(self):
        ui = Screens()
        ui.add(word("Play", 0.1), word("0/100", 0.4)).fade(15).add(count=10)
        ui.add(word("Select Stage"), word("Magic Town", 0.87, 0.625), count=3)
        ui.add(word("Magic Town", 0.32), word("Act 2", 0.36, 0.51), count=2)
        ui.add(word("Start")).add(word("Wave 1", 0.5, 0.1))
        ui.enter()
        ui.desktop.lobby_click.assert_called_once_with(normalized(PLAY), "Play")
        ui.desktop.walk.assert_called_once_with("WD", 4.8, stop_when=doorway, lead=0.3)

    def test_hud_waits_for_cards_and_starts_new_samples_after_fade(self):
        ui = Screens()
        wave = word("Wave 1", 0.5, 0.10)
        complete = [wave, word("900", 0.5, 0.8), word("400", 0.4, 0.95), word("500", 0.59, 0.95)]
        ui.add(wave, count=2).add(*complete).fade(18).add(*complete, count=4)
        lane = {(x, 40) for x in range(20, 70)}
        with patch(
            "aa_cli.gameplay.positioning.detect_board", return_value=([(0.4, 0.3)], [], lane, (100, 80))
        ) as detect:
            ui.run.board()
        (frames,) = detect.call_args.args
        self.assertEqual(len(frames), 3)
        self.assertFalse(any(blackout(image) for image in frames))
        self.assertEqual(ui.run.transitions, 1)
        ui.desktop.orbit.assert_not_called()

    def test_alternate_route_resets_at_play_once(self):
        ui = Screens()
        ui.add(word("0/4"), count=14)
        ui.add(word("Regular Stages")).add(word("0/4"), count=3)
        ui.add(word("Select Stage"))
        fixed_hall(ui.run, [word("0/4")])
        self.assertEqual([c.args[0] for c in ui.desktop.walk.call_args_list], ["WD", "SD"])
        self.assertEqual(ui.desktop.lobby_click.call_count, 2)

    def test_permanent_blackout_times_out_in_place(self):
        ui = Screens()
        ui.add(word("Regular Stages")).fade(460)
        with self.assertRaisesRegex(ValueError, "90 seconds during Waiting for the Regular Stages"):
            ui.enter()
        self.assertAlmostEqual(ui.time, 90, delta=0.4)
        ui.desktop.lobby_click.assert_called_once()
        ui.desktop.walk.assert_not_called()
        ui.desktop.click.assert_not_called()

    def test_cancel_while_black_interrupts_wait(self):
        ui = Screens()
        ui.fade()
        ui.run.wait = Run.wait.__get__(ui.run)
        ui.run.cancel.set()
        self.assertRaises(InterruptedError, ui.run.read)
        self.assertEqual(ui.index, 1)
        self.assertFalse(ui.inputs)

    def test_hall_unknown_does_not_reclick_play(self):
        ui = Screens()
        ui.add(word("Regular Stages")).fade(18)
        ui.add(frame=Image.new("RGB", (800, 600), "#777777"), count=55)
        with (
            patch("aa_cli.navigation.lobby.locate", return_value=None),
            self.assertRaisesRegex(ValueError, "hall never became visible"),
        ):
            ui.enter()
        ui.desktop.lobby_click.assert_called_once()
        ui.desktop.walk.assert_not_called()

    def test_replay_fade_and_vote_marker(self):
        ui = Screens()
        ui.run.mode = "repeat"
        ui.add(word("Replay", 0.42)).fade(20).add(frame=marker("VoteStart"), count=2)
        ui.add(word("Wave 1", 0.5, 0.1))
        replay_match(ui.run)
        self.assertEqual(ui.desktop.click.call_args_list, [call((0.42, 0.5))])

    def test_wrong_act_and_wrong_world_do_not_launch(self):
        target = Target.parse("Magic Town Act 2")
        for title in ("Selected Act 3", "Selected Act: 6", "Planet Greenie"):
            with self.subTest(title=title), self.assertRaises(ValueError):
                check_selection([word(title, 0.3)], target)

    def test_purchase_screen_after_fade_blocks_movement(self):
        ui = Screens()
        ui.add(word("Regular Stages")).fade().add(word("Purchase"), word("0/4"), count=2)
        with self.assertRaisesRegex(ValueError, "purchase"):
            ui.enter()
        ui.desktop.walk.assert_not_called()
        ui.desktop.click.assert_not_called()

    def test_key_release_during_walk_for_fade_marker_or_stop(self):
        ui = Screens()
        self.assertTrue(blackout(ui.dark))
        self.assertFalse(blackout(ui.scene))
        self.assertFalse(doorway(ui.scene))
        for screen in (ui.dark, marker("ModeCancel"), None):
            d = object.__new__(Desktop)
            d.guard = MagicMock()
            d.user = MagicMock()
            d.user.GetAsyncKeyState.return_value = 0
            d.user.SendInput.return_value = 1
            d.user.MapVirtualKeyW.return_value = 0
            d.cancel = MagicMock()
            d.capture = MagicMock(return_value=screen)
            ui.time = 0.0

            def wait(delay, stop=screen is None):
                ui.advance(delay)
                return stop

            d.cancel.wait.side_effect = wait
            with patch("aa_cli.desktop.driver.time", SimpleNamespace(monotonic=lambda: ui.time)):
                if screen is None:
                    self.assertRaises(InterruptedError, d.walk, "WD", 4.5, doorway)
                else:
                    d.walk("WD", 4.5, doorway)
            self.assertLess(ui.time, 0.4)
            self.assertEqual(
                [
                    (c.args[1]._obj.ki.wScan, c.args[1]._obj.ki.dwFlags)
                    for c in d.user.SendInput.call_args_list
                ],
                [(0x11, 8), (0x20, 8), (0x20, 10), (0x11, 10)],
            )


if __name__ == "__main__":
    unittest.main()
