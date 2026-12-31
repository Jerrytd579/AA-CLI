"""Exercise the Dungeon worker from the first picture after a restart."""

from threading import Event
from unittest import TestCase
from unittest.mock import Mock, patch

from PIL import ImageDraw

from aa_cli.config.commands import RunOptions
from aa_cli.config.fixed import normalized, reference_pixel
from aa_cli.desktop.driver import WindowChanged
from aa_cli.gameplay.live import Run
from aa_cli.modes.dungeon import rooms
from aa_cli.modes.dungeon import run as dungeon
from aa_cli.modes.dungeon.shop import Purchase
from aa_cli.vision.field import MatchOver
from aa_cli.vision.reading import Reader, Word
from tests.support.files import REPORTS, gameplay_image
from tests.support.screens import boss_tile, dungeon_tile, game


class DungeonEntry(TestCase):
    def setUp(self):
        self.run_aa = Run(None, "Dungeon", Event(), "repeat", options=RunOptions(key_limit=0))
        self.run_aa.desktop = Mock()
        self.run_aa.reader = Mock()
        self.run_aa.wait = Mock()
        self.run_aa.note = Mock()

    def saved_screens(self, *stamps, series="d38"):
        """Restore elapsed recording time, including the loading gaps between pictures."""
        screens = []
        times = [0.0]
        for stamp in stamps:
            with gameplay_image(REPORTS / f"{series}-{stamp}.png") as image:
                screens.append(image.copy())
            times.append((int(stamp) - int(stamps[0])) / 1e9)
        run = self.run_aa
        run.clock = lambda: times[run.desktop.capture.call_count]
        return screens

    def play_screens(self, screens, after_battle=False):
        """Send the worker screenshots in order. A hover sees the most recent screenshot."""
        run = self.run_aa
        frames = iter(screens)
        frame = None
        self.pressed = []

        def capture():
            nonlocal frame
            frame = next(frames)
            return frame

        def confirm(point, verify):
            self.assertTrue(verify(frame))
            self.pressed.append(reference_pixel(point))
            return True

        run.desktop.capture.side_effect = capture
        run.desktop.confirmed_click.side_effect = confirm
        return dungeon.enter_room(run, after_battle)

    def board_labels(self, depth=13):
        """Supply only the two texts needed for an otherwise empty board."""
        self.run_aa.reader.line.side_effect = lambda image, box, score: {
            (290, 182, 408, 201): "Dungeon Depth",
            (423, 180, 485, 200): f"{depth}/20",
        }.get(box, "")

    def entry_screen(self, *, lobby=True):
        """The same Dungeon menu can sit over a finished room or the lobby."""
        frame = game()
        frame.paste("lime", (330, 372, 471, 403))
        pen = ImageDraw.Draw(frame)
        pen.rectangle((641, 123, 694, 166), fill="red")
        pen.line((660, 139, 676, 155), fill="white", width=4)
        pen.line((660, 155, 676, 139), fill="white", width=4)
        if lobby:
            frame.paste("cyan", (62, 278, 104, 320))
            frame.paste("cyan", (741, 452, 790, 493))
        self.run_aa.reader.return_value = []
        self.run_aa.reader.line.side_effect = lambda image, box, score: {
            (84, 122, 378, 184): "Dungeon Run",
            (313, 370, 489, 406): "Enter Dungeon",
            (741, 478, 792, 501): "Areas",
            (155, 15, 650, 50): "Dungeon Room (Depth 20)",
        }.get(box, "")
        return frame

    def test_heart_belongs_to_the_chosen_room_including_checkpoints(self):
        card = ("emptyroom", normalized((322, 341)))
        preview = ("enterroom", normalized((461, 409)))
        other_preview = ("enterroom", normalized((337, 409)))
        red = (169, 0, 0)
        self.assertFalse(rooms.has_heart(dungeon_tile(heart=(156, 43, 13)), 13, card))
        self.assertTrue(rooms.has_heart(dungeon_tile(heart=red), 13, preview))
        self.assertFalse(rooms.has_heart(dungeon_tile(heart=red), 13, other_preview))
        self.assertFalse(rooms.has_heart(dungeon_tile(477, red), 13, card))
        green = dungeon_tile(heart=red, checkpoint=True)
        self.assertTrue(rooms.has_heart(green, 5, ("openchest", card[1])))
        self.assertFalse(rooms.has_heart(green, 13, card))

    def test_same_depth_checks_the_life_at_hover_and_withholds_a_third_attempt(self):
        run = self.run_aa
        self.board_labels()
        run.dungeon_depth = 13
        frame = dungeon_tile(heart=(169, 0, 0))
        run.desktop.capture.side_effect = [dungeon_tile(), frame, frame]
        run.desktop.confirmed_click.side_effect = InterruptedError
        with self.assertRaises(InterruptedError):
            dungeon.enter_room(run, True)
        self.assertTrue(run.dungeon_retry)
        self.assertEqual(run.desktop.capture.call_count, 3)
        _, verify = run.desktop.confirmed_click.call_args.args
        self.assertTrue(verify(frame))
        self.assertFalse(verify(dungeon_tile()))
        self.board_labels(14)
        self.assertFalse(verify(frame))

        self.board_labels()
        run.completed = 2
        run.dungeon_retry = False
        run.dungeon_retry_played = True
        run.desktop.capture.side_effect = [frame]
        run.desktop.confirmed_click.reset_mock()
        self.assertEqual(dungeon.farm(run), "Defeat at depth 13. No further retries.")
        run.desktop.confirmed_click.assert_not_called()
        self.assertEqual(run.dungeon_keys_used, 0)

    def test_next_room_preview_is_not_a_loss_even_after_a_retry(self):
        run = self.run_aa
        run.dungeon_depth = 15
        run.dungeon_retry_played = True
        self.board_labels(16)
        tile = dungeon_tile()
        preview = dungeon_tile(heart=(169, 0, 0))
        preview.paste("lime", (395, 395, 528, 423))
        preview.paste("lime", (292, 308, 352, 316))
        labels = run.reader.line.side_effect
        run.reader.line.side_effect = lambda frame, box, score: (
            "Dungeon Room" if box == (389, 284, 535, 315) else labels(frame, box, score)
        )
        with self.assertRaises(StopIteration):
            self.play_screens([tile, tile, preview], after_battle=True)
        self.assertEqual(self.pressed, [(322, 341), (461, 409)])
        self.assertFalse(getattr(run, "dungeon_retry", False))

    def test_boss_with_shop_pins_preview_then_enters_on_the_original_key(self):
        """Hover reveals a temporary Enter. Only selecting the card pins it open."""
        run = self.run_aa
        run.dungeon_depth = 19
        run.dungeon_retry_played = True
        run.dungeon_keys_used = run.key_limit = 1
        self.board_labels(20)
        labels = run.reader.line.side_effect
        run.reader.line.side_effect = lambda frame, box, score: (
            "Enter" if box == (497, 394, 581, 424) else labels(frame, box, score)
        )
        preview, pinned = boss_tile(preview=True), boss_tile(preview=True)
        with self.assertRaises(StopIteration):
            self.play_screens([boss_tile(), preview, pinned], after_battle=True)
        self.assertEqual(self.pressed, [(400, 339), (539, 409)])
        self.assertIs(run.frame, pinned)
        self.assertEqual((run.dungeon_depth, run.dungeon_keys_used), (20, 1))
        self.assertFalse(getattr(run, "dungeon_retry", False))

    def test_obscured_enter_gets_one_verified_hover_clear_of_the_text(self):
        """A notice clips the heading and the cursor covers Enter on the first hover."""
        run = self.run_aa
        run.dungeon_keys_used = run.key_limit = 1
        self.board_labels(20)
        labels = run.reader.line.side_effect

        def read(frame, box, score):
            if box == (497, 394, 581, 424):
                return frame.info.get("button", "Enter")
            if box == (467, 284, 613, 315):
                return "Dungeon Roo"
            if box == (423, 180, 485, 200) and frame.info.get("changed"):
                return "19/20"
            return labels(frame, box, score)

        run.reader.line.side_effect = read
        pinned = boss_tile(preview=True)
        covered = pinned.copy()
        covered.info["button"] = "Entar"
        changed = pinned.copy()
        changed.info["changed"] = True
        missing = pinned.copy()
        missing.paste("black", (477, 397, 506, 422))
        no_glow = covered.copy()
        no_glow.paste("black", (372, 307, 428, 316))
        for first, second, expected in (
            (covered, pinned, [(492, 409)]),
            (covered, covered, []),
            (covered, changed, []),
            (covered, missing, []),
            (no_glow, pinned, []),
        ):
            run.dungeon_depth = 19
            run.desktop.capture.side_effect = [pinned]
            hovers = iter((first, second))
            attempted, pressed = [], []

            def confirm(point, verify):
                attempted.append(reference_pixel(point))
                if verify(next(hovers)):
                    pressed.append(attempted[-1])
                    return True
                return False

            run.desktop.confirmed_click.side_effect = confirm
            with self.assertRaises(StopIteration):
                dungeon.enter_room(run, True)
            self.assertEqual(attempted, [(539, 409)] + ([] if first is no_glow else [(492, 409)]))
            self.assertEqual(pressed, expected)
            self.assertEqual(run.dungeon_keys_used, 1)

    def test_boss_needs_both_edges_and_a_readable_final_depth(self):
        """A red icon, an earlier depth and a loading board must not select a boss."""
        reader = self.run_aa.reader
        tile = boss_tile()
        for depth in (19, ""):
            self.board_labels(depth)
            self.assertIsNone(rooms.room_choice(tile, reader))
        self.board_labels(20)
        one_side = tile.copy()
        one_side.paste("black", (360, 326, 370, 392))
        self.assertIsNone(rooms.room_choice(one_side, reader))
        labels = reader.line.side_effect
        reader.line.side_effect = lambda frame, box, score: (
            "Room selected!" if box == (310, 409, 490, 442) else labels(frame, box, score)
        )
        self.assertIsNone(rooms.room_choice(tile, reader))

    def test_focus_recovery_retains_the_new_board_and_rechecks_the_hover(self):
        """A recovered capture must not authorize a stale preview or keep the old victory."""
        run = self.run_aa
        run.dungeon_depth = 19
        run.frame = game()
        self.board_labels(20)
        run.recover_window = Mock()
        lost = WindowChanged("focus", "Roblox lost focus")
        changed = dungeon_tile()
        run.desktop.capture.side_effect = [boss_tile(), lost, changed]
        with self.assertRaises(StopIteration):
            dungeon.enter_room(run, True)
        run.recover_window.assert_called_once_with(lost)
        self.assertIs(run.frame, changed)
        run.desktop.confirmed_click.assert_not_called()
        self.assertEqual(run.dungeon_keys_used, 0)

    def test_saved_preview_and_teleport_do_not_consume_a_retry(self):
        run = self.run_aa
        run.reader = Reader()
        run.dungeon_depth = 15
        run.dungeon_retry_played = True
        screens = self.saved_screens(
            "1797996886559453100",
            "1797996887423233300",  # board and hover
            "1797996888133677500",  # orange multiplier on the preview
            "1797996891581007900",  # full hearts during teleport
            "1797996904625976400",  # next combat
        )
        self.assertFalse(rooms.retry_allowed(screens[2], run.reader, 16))
        self.assertFalse(rooms.retry_allowed(screens[3], run.reader, 16))
        self.assertIsNone(dungeon.route(screens[3], run.reader, True))
        self.assertIsNone(self.play_screens(screens, after_battle=True))
        self.assertEqual(self.pressed, [(477, 341), (337, 448)])
        self.assertEqual(run.dungeon_depth, 16)
        self.assertFalse(getattr(run, "dungeon_retry", False))
        self.assertIs(run.frame, screens[-1])

    def test_dungeon_result_records_the_visible_title(self):
        run = self.run_aa
        run.mode = "play"
        run.frame = game()
        run.reader.line.return_value = "Victory!"
        run.play_field = Mock(side_effect=MatchOver("Match results"))
        run.save_match = Mock()
        with patch.object(dungeon, "enter_room", return_value=None):
            self.assertEqual(dungeon.farm(run), "Victory")
        self.assertEqual(str(run.save_match.call_args.args[0]), "Victory")

    def test_saved_enter_stays_open_beyond_the_original_timeout(self):
        run = self.run_aa
        run.reader = Reader()
        run.dungeon_depth = 4
        screens = self.saved_screens(
            "1797916892027117800",  # Enter
            "1797916893604600900",  # only 1.6 seconds later
            "1797916896565170900",  # still visible after 4.5 seconds
            "1797916991084719700",  # last sample with Enter
            "1797917006255741000",  # room selected 114 seconds after the first press
            "1797917030653054200",  # playable field
            series="d35",
        )
        self.assertIsNone(self.play_screens(screens, after_battle=True))
        self.assertEqual(self.pressed, [(539, 409)] * 3)
        self.assertIs(run.frame, screens[-1])
        self.assertEqual((run.dungeon_depth, run.dungeon_keys_used), (5, 0))

    def test_menu_wins_over_wave_and_key_limit_still_applies(self):
        run = self.run_aa
        frame = self.entry_screen(lobby=False)
        run.desktop.capture.side_effect = [frame, frame]
        run.reader.return_value = [Word("Dungeon Room (Depth 20)", 0.5, 0.05)]
        with patch.object(dungeon, "field_wave", return_value=True):
            self.assertEqual(dungeon.enter_room(run, False), "complete")
        self.assertEqual(run.dungeon_keys_used, 0)
        run.desktop.confirmed_click.assert_not_called()

    def test_post_boss_restart_must_observe_lobby_before_using_a_key(self):
        run = self.run_aa
        run.key_limit = 2
        run.dungeon_keys_used = 1
        finished = self.entry_screen(lobby=False)
        opened = self.entry_screen()
        lobby, results = opened.copy(), game()
        lobby.paste("black", (330, 372, 471, 403))
        labels = run.reader.line.side_effect

        def read(image, box, score):
            if box == (8, 415, 64, 433) and image is lobby:
                return "Dungeon"
            return labels(image, box, score)

        run.reader.line.side_effect = read
        run.reader.side_effect = lambda image: (
            [Word("Return to Lobby", 311 / 800, 120 / 600)] if image is results else []
        )
        with self.assertRaises(StopIteration):
            self.play_screens([finished, results, results, lobby, lobby, opened])
        self.assertEqual(self.pressed, [(650, 148), (311, 120), (35, 403), (400, 386)])
        self.assertEqual(run.dungeon_keys_used, 2)
        # A stale lobby view cannot authorize the completed-room copy.
        _, verify = run.desktop.confirmed_click.call_args.args
        self.assertFalse(verify(finished))

    def test_saved_boss_returns_via_results_and_reopens_dungeon_from_lobby(self):
        run = self.run_aa
        run.reader = Reader()
        run.key_limit = 2
        run.dungeon_keys_used = 1
        # The boss and lobby were captured separately. Use a saved common
        # result strip for the missing step, without assuming Enter worked.
        screens = []
        for name in (
            "d38-1797999360313293100",  # both empty
            "d38-1797999362244962500",  # Finish
            "d38-1797999362244962500",  # old dialog still visible
            "d38-1797999441279629600",  # broken menu
            "challenge_after",  # shared Return to Lobby strip
            "d38-1797999802175141900",  # arrival
            "d38-1797999803748630100",  # Dungeon sidebar
            "d38-1797999810204385400",  # fresh menu
        ):
            with gameplay_image(REPORTS / f"{name}.png") as image:
                screens.append(image.copy())
        with self.assertRaises(StopIteration):
            self.play_screens(screens, after_battle=True)
        self.assertEqual(
            self.pressed,
            [(553, 407), (320, 344), (650, 148), (224, 134), (35, 403), (400, 386)],
        )
        self.assertEqual((run.dungeon_clears, run.dungeon_keys_used), (1, 2))

    def test_navigation_retry_cannot_repeat_an_unconfirmed_key_request(self):
        run = self.run_aa
        run.key_limit = 2
        run.dungeon_depth = 1
        run.dungeon_retry = True
        run.dungeon_retry_played = True
        run.clock = lambda: (0, 0, 4, 13)[run.desktop.capture.call_count]
        frame = self.entry_screen()
        with self.assertRaisesRegex(ValueError, "No second key requested"):
            self.play_screens([frame] * 3, after_battle=True)
        self.assertEqual(self.pressed, [(400, 386)])
        self.assertEqual(run.dungeon_keys_used, 1)
        self.assertIsNone(run.dungeon_depth)
        self.assertFalse(run.dungeon_retry or run.dungeon_retry_played)

    def test_uninterrupted_field_can_still_attach_after_a_transient_frame(self):
        run = self.run_aa
        first, moving, clear = game(), game(), game()
        run.desktop.capture.side_effect = [first, moving, clear, clear]
        run.reader.line.side_effect = lambda f, box, score: (
            "Open Chests" if f is moving and box == (84, 122, 378, 184) else ""
        )
        run.reader.return_value = [Word("Dungeon Room (Depth 6)", 0.5, 0.05)]
        with patch.object(dungeon, "field_wave", return_value=True):
            dungeon.enter_room(run, False)
        self.assertIs(run.frame, clear)
        self.assertEqual(run.desktop.capture.call_count, 4)
        run.desktop.confirmed_click.assert_not_called()

    def test_leave_prompt_without_verified_counts_must_cancel(self):
        run = self.run_aa
        frame = game()
        frame.paste("lime", (249, 326, 394, 362))
        run.desktop.capture.side_effect = [frame]
        run.reader.line.side_effect = lambda image, box, score: {
            (84, 122, 378, 184): "Dungeon Run",
            (272, 237, 521, 279): "Leave Dungeon?",
            (265, 326, 375, 361): "Finish",
            (155, 15, 650, 50): "Dungeon Room (Depth 20)",
        }.get(box, "")
        run.desktop.confirmed_click.side_effect = InterruptedError
        with self.assertRaises(InterruptedError):
            dungeon.enter_room(run, False)
        point, verify = run.desktop.confirmed_click.call_args.args
        self.assertEqual(point, normalized((480, 344)))
        self.assertTrue(verify(frame))
        self.assertFalse(verify(game()))

    def test_saved_transitions_keep_the_old_wave_behind_the_dialog(self):
        run = self.run_aa
        run.reader = Reader()
        # The archived full frames include the old hotbar and Wave 15.
        # Stop at the first verified action so no live desktop is needed.
        for stamp, point in (
            ("1797989516224038200", (336, 450)),  # money drop
            ("1797989518207232300", (336, 450)),  # large rare chest drop
            ("1797999325844789000", (336, 450)),  # reward over Open Dungeon
            ("1797992032333757100", (553, 407)),  # depth 10, preserve
            ("1797995268851072300", (583, 335)),  # shop
            ("1797995276463070100", (557, 408)),  # shop already sold out
            ("1797995711857837500", (464, 411)),  # shrine
            ("1797999283054346200", (583, 319)),  # two rare, seven regular
            ("1797999360910518700", (553, 407)),  # zero of both
            ("1797999435949479200", (480, 344)),  # cancel unverified Finish
        ):
            with self.subTest(stamp=stamp), gameplay_image(REPORTS / f"d38-{stamp}.png") as frame:
                run.desktop.capture.side_effect = [frame, frame]
                run.desktop.confirmed_click.side_effect = InterruptedError
                with self.assertRaises(InterruptedError):
                    dungeon.enter_room(run, False)
                target, verify = run.desktop.confirmed_click.call_args.args
                self.assertEqual(target, normalized(point))
                self.assertTrue(verify(frame))
        self.assertEqual(run.dungeon_keys_used, 0)

    def test_second_offer_with_same_rank_and_position_after_verified_debit(self):
        # The sale slides the other two rows up. Both new top offers can
        # have the same benefit even though their prices differ.
        run = self.run_aa
        frame = game()
        run.desktop.capture.side_effect = [frame, frame, InterruptedError]
        run.reader.line.return_value = ""
        run.desktop.confirmed_click.side_effect = lambda point, verify: verify(frame)
        choice = ("shop95", normalized((583, 227)))
        with (
            patch.object(dungeon, "route", return_value=choice),
            patch.object(Purchase, "read", side_effect=[Purchase(600, 300, ()), Purchase(300, 200, ())]),
            patch.object(Purchase, "unchanged", return_value=True),
            patch("aa_cli.modes.dungeon.shop.verify_purchase") as receipt,
            self.assertRaises(InterruptedError),
        ):
            dungeon.enter_room(run, True)
        self.assertEqual(receipt.call_count, 2)
        self.assertEqual((run.dungeon_purchases, run.dungeon_spent), (2, 500))

    def test_saved_shop_animation_cannot_skip_an_affordable_shop(self):
        reader = Reader()
        with gameplay_image(REPORTS / "d38-1797992021612018900.png") as moving:
            self.assertIsNone(dungeon.route(moving, reader, True))
        with gameplay_image(REPORTS / "d38-1797992022161057500.png") as clear:
            self.assertEqual(dungeon.route(clear, reader, True), ("shop109", normalized((583, 335))))

    def test_saved_final_chests_through_return_to_entry(self):
        # Use one real frame per change of inventory plus one moving panel.
        # Ending the sequence at the entry menu must consume no key.
        run = self.run_aa
        run.reader = Reader()
        screens = self.saved_screens(
            "1797999283054346200",
            "1797999324768636100",  # rare 2 and 1
            "1797999327983584100",
            "1797999333385827100",  # regular 7 and 6
            "1797999336556297700",  # moving panel reads x0 as 80
            "1797999337746489100",
            "1797999342266475600",
            "1797999346670911500",
            "1797999351097645000",
            "1797999355760118300",
            "1797999360313293100",
            "1797999362244962500",
            "1797999441279629600",
        )
        self.assertEqual(self.play_screens(screens), "complete")
        self.assertEqual(self.pressed, [(583, 319)] * 2 + [(583, 258)] * 7 + [(553, 407), (320, 344)])
        self.assertEqual(run.chest_counts, (0, 0))
        self.assertEqual((run.dungeon_clears, run.dungeon_keys_used), (1, 0))
