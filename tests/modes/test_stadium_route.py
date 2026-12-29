"""Script Stadium floor selection, party permissions, opening and Repeat transitions."""

from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

from PIL import Image, ImageDraw, ImageFont

from aa_cli.desktop.viewport import analysis_frame
from aa_cli.gameplay.errors import ReplayReturn
from aa_cli.gameplay.recovery import complete_match, prepare_reentry
from aa_cli.gameplay.resume import allowed_views, read_view, stable_view
from aa_cli.gameplay.session import match_label
from aa_cli.modes import stadium
from aa_cli.navigation.party import find_match
from aa_cli.navigation.results import replay_match
from aa_cli.vision.field import MatchOver
from aa_cli.vision.reading import Reader
from aa_cli.vision.stadium import active_floor, field_floor
from tests.support.clock import navigation_clock
from tests.support.events import EventDesktop, EventReader, lobby, screen
from tests.support.screens import ability_panel, hotbar, word

LEVEL = stadium.LEVEL
FIELD_TITLE = (257, 20, 542, 49)
SHORTCUT = (739, 481, 796, 500)
TITLE = (238, 179, 464, 211)
MODE = (230, 214, 565, 260)
ELEVATOR = (280, 136, 520, 176)
RANGE = (309, 426, 490, 458)
ACTION = (346, 377, 464, 407)
ROW = (164, 245, 247, 263)
CARD = (276, 218, 340, 237)
RETRY = (430, 100, 550, 141)
LOBBY = (230, 103, 395, 141)


def selection(n):
    """Provide all three independent labels on the Climb card."""
    return screen(
        {
            SHORTCUT: "Elevator",
            TITLE: "Heaven’s Stadium",
            (360, 240, 453, 268): "Climb",
            ACTION: f"Climb Floor {n}",
            ROW: f"Climb: Floor {n}",
            CARD: f"Floor {n} (Climb)",
        }
    )


def host(n, count="1/4"):
    return screen(
        {
            (20, 233, 206, 259): "Heaven's Stadium",
            (22, 259, 172, 281): f"Climb: Floor {n}",
            (341, 444, 458, 487): "Start",
            (167, 303, 196, 324): count,
            (59, 339, 149, 362): "You (Host)",
        }
    )


def field(n, **options):
    return screen({FIELD_TITLE: f"Heaven's Stadium Climb: Floor {n}"}, **options)


def result(n, button="Next Floor", count="0/1"):
    """The previous wave remains behind the results strip."""
    frame = field(n, wave=17)
    # Model the red warning crossing both buttons on the saved Floor 11
    # and Floor 16 defeats. Only the lower padding remains uncovered.
    frame.paste("#26a20f", (228, 99, 396, 141))
    frame.paste("#db950f", (404, 99, 572, 141))
    frame.paste("#ff494c", (182, 99, 622, 112))
    frame.info["labels"].update(
        {RETRY: button, LOBBY: "Return to Lobby", (263, 151, 539, 182): f"Waiting for Players: {count}"}
    )
    return frame


def horde(n, on):
    frame = field(n, wave=1)
    frame.info["labels"].update({(327, 57, 466, 92): "Auto Hordes", (589, 58, 645, 90): "Yes"})
    if on:
        frame.putpixel((633, 84), (230, 20, 20))
    else:
        frame.putpixel((575, 84), (250, 230, 20))
    return frame


def climb(desk):
    """Run the normal entry flow on the same clock as all menu delays."""
    with navigation_clock(desk.run.clock):
        stadium.climb(desk.run)


class StadiumEntryTests(TestCase):
    def test_smaller_text_in_the_stadium_menu_with_real_recognition(self):
        try:
            font = ImageFont.truetype("arialbd.ttf", 13)
        except OSError:
            self.skipTest("Arial Bold unavailable")
        r = Reader()
        frame = screen()
        draw = ImageDraw.Draw(frame)
        for point, title in [
            ((766, 490), "Elevator"),
            ((398, 237), "Select Mode"),
            ((335, 344), "Stadium"),
        ]:
            draw.text(point, title, font=font, anchor="mm", fill="white")
        self.assertEqual(stadium.screen(r, frame), "fight")

    def test_small_menu_labels_cannot_override_different_visible_numbers(self):
        r = EventReader()
        frame = screen(
            {ELEVATOR: "Stadium Elevator", RANGE: "Go To Floors 1-10"},
            words=[word("Go To Floors 11-20", 0.5, 442 / 600)],
        )
        self.assertIsNone(stadium.menu_state(frame, r))
        room = host(12)
        room.info["words"] = [word("Climb: Floor 13", 97 / 800, 270 / 600)]
        self.assertFalse(stadium.host(r, room, 12, True))
        room.info["words"] = [word("2/4", 181 / 800, 313 / 600)]
        self.assertFalse(stadium.host(r, room, 12, True))
        room.info["labels"][(167, 303, 196, 324)] = "14"
        room.info["words"] = []
        self.assertFalse(stadium.host(r, room, 12, True))

    def test_public_queue_needs_both_controls_on_the_same_row(self):
        r = EventReader()
        for x, y, expected in ((466, 356, (465, 356)), (466, 326, None), (390, 356, None)):
            frame = screen(
                words=[word("Play Here", 337 / 800, 356 / 600), word("Find Match", x / 800, y / 600)]
            )
            self.assertEqual(find_match(frame, r, stadium=True), expected)

    def test_entrance_to_verified_solo_vote(self):
        desk = EventDesktop(
            LEVEL,
            screen({ELEVATOR: "Stadium Elevator", RANGE: "Go To Floors 11-20"}),
            screen(
                {ELEVATOR: "Stadium Elevator", MODE: "Public or Private?", (416, 332, 516, 355): "Private"}
            ),
            screen({SHORTCUT: "Elevator", (65, 300, 108, 323): "Play"}),
            screen({SHORTCUT: "Elevator", MODE: "Select Mode", (280, 332, 390, 355): "Stadium"}),
            screen(
                {SHORTCUT: "Elevator", TITLE: "Heaven's Stadium", (290, 345, 407, 373): "Enter Stadium"}
            ),
            selection(12),
            host(12),
            field(12, vote="0/1"),
            solo=True,
        )
        climb(desk)
        self.assertEqual(
            desk.presses,
            [(323, 442), (465, 307), (85, 297), (335, 307), (314, 360), (425, 397), (335, 465)],
        )
        self.assertTrue(desk.run.prestart)
        self.assertTrue(desk.run.launched_match)
        self.assertEqual(desk.run.stadium_floor, 12)
        self.assertEqual(match_label(desk.run), "Heaven's Stadium · Floor 12")
        self.assertFalse(desk.following)
        desk.walk.assert_not_called()

    def test_elevator_range_and_play_are_rechecked_on_hover(self):
        lift = screen({ELEVATOR: "Stadium Elevator", RANGE: "Go To Floors 1-10"})
        play = screen({SHORTCUT: "Elevator", (65, 300, 108, 323): "Play"})
        hidden = screen({SHORTCUT: "Elevator"})
        self.assertEqual(stadium.screen(EventReader(), hidden), "unknown")
        for before, after in (
            (lift, screen({ELEVATOR: "Stadium Elevator", RANGE: "Go To Floors 11-20"})),
            (play, hidden),
            (selection(12), selection(13)),
            (selection(12), screen(words=[word("Purchase")])),
        ):
            desk = EventDesktop(LEVEL, before)
            desk.hover.append(after)
            with self.assertRaises(ValueError):
                climb(desk)
            self.assertFalse(desk.presses)

    def test_late_elevator_after_lobby_teleport(self):
        desk = EventDesktop(LEVEL, lobby(), host(14), field(14, wave=2))
        frames = [Image.new("RGB", (800, 600)), screen(), selection(14)]

        def travel(run, destination):
            self.assertEqual(destination, "Heaven's Stadium")
            desk.current = frames[-1]
            desk.capture = Mock(side_effect=lambda: frames.pop(0) if frames else desk.current)

        with patch.object(stadium, "travel_area", side_effect=travel) as go:
            climb(desk)
        go.assert_called_once()
        self.assertEqual(desk.run.stadium_floor, 14)
        self.assertFalse(desk.run.prestart)
        self.assertEqual(desk.presses, [(425, 397), (335, 465)])

    def test_no_repeated_action_for_lingering_menu(self):
        desk = EventDesktop(LEVEL, screen({ELEVATOR: "Stadium Elevator", RANGE: "Go To Floors 1-10"}))
        with self.assertRaisesRegex(ValueError, "No duplicate press"):
            climb(desk)
        self.assertEqual(desk.presses, [(323, 442)])

    def test_clipped_button_and_conflicting_numbers(self):
        r = EventReader()
        for title, row, button, expected in (
            (12, 12, "Climb Floor 1", 12),
            (12, 12, "Climb Floor", 12),
            (12, 12, "Climb Floor 8", None),
            (12, 13, "Climb Floor 12", None),
            (12, 12, "Buy Climb Floor 12", None),
            (12, 12, "Climb Floor 120", None),
        ):
            with self.subTest(title=title, row=row, button=button):
                frame = selection(title)
                frame.info["labels"].update({ACTION: button, ROW: f"Climb: Floor {row}"})
                self.assertEqual(stadium.floor_number(r, frame), expected)

    def test_hover_spelling_requires_an_exact_second_crop_and_consistent_numbers(self):
        tight = (360, 382, 452, 405)
        for wide, other, expected in (
            ("Climb Floar 6", "Climb Floor 6", 6),
            ("Climb Floor 6", "Climb Floar 6", 6),
            ("Climb Floar 6", "Climb Floar 6", None),
            ("Climb Floar 6", "", None),
            ("Climb Floar 8", "Climb Floor 6", None),
            ("Climb Floor 6", "Climb Floor 16", None),
            ("Buy Climb Floor 6", "Climb Floor 6", None),
        ):
            with self.subTest(wide=wide, other=other):
                frame = selection(6)
                frame.info["labels"].update({ACTION: wide, tight: other})
                self.assertEqual(stadium.floor_number(EventReader(), frame), expected)

    def test_never_start_a_different_or_occupied_solo_host(self):
        for wrong in (host(6), host(5, "2/4")):
            desk = EventDesktop(LEVEL, selection(5), wrong, solo=True)
            with self.assertRaisesRegex(ValueError, "Start withheld"):
                climb(desk)
            self.assertEqual(desk.presses, [(425, 397)])

    def test_existing_floor_must_be_named_active_and_consistent(self):
        r = EventReader()
        for frame in (screen(vote="0/1"), field(0, wave=2), field(5), result(5), field(5, wave=0)):
            self.assertIsNone(active_floor(frame, r))
        self.assertIsNone(active_floor(field(5, vote="0/2"), r, solo=True))
        self.assertIsNone(active_floor(field(5, wave=6), r, solo=True))
        self.assertEqual(field_floor(screen({FIELD_TITLE: "Heaven’s Stadium Climb: Floor 23."}), r), 23)
        desk = EventDesktop(LEVEL, field(17, wave=3))
        desk.capture = Mock(side_effect=[field(16, wave=2), desk.current, desk.current])
        climb(desk)
        self.assertEqual(desk.run.stadium_floor, 17)
        self.assertFalse(desk.run.prestart)
        self.assertFalse(desk.presses)

    def test_public_find_match_never_starts_local_or_accepts_wrong_floor(self):
        prompt = screen({(278, 339, 396, 373): "Play Here", (405, 339, 528, 373): "Find Match"})
        for n in (2, 3):
            desk = EventDesktop(LEVEL, selection(2), prompt, field(n, vote="0/4"), multiplayer=True)
            if n == 2:
                climb(desk)
                self.assertEqual(desk.run.stadium_floor, 2)
            else:
                with self.assertRaisesRegex(ValueError, "instead of Floor 2"):
                    climb(desk)
                self.assertIsNone(desk.run.stadium_floor)
            self.assertEqual(desk.presses, [(425, 397), (465, 356)])
        desk = EventDesktop(LEVEL, host(2), multiplayer=True)
        with self.assertRaisesRegex(ValueError, "Find Match"):
            climb(desk)
        self.assertFalse(desk.presses)

    def test_stadium_recovery_requires_the_same_menu_or_field(self):
        desk = EventDesktop(LEVEL, selection(11))
        run = desk.run
        allowed = allowed_views(run, 0, entry=True, selector=True)
        self.assertEqual(allowed, {"lobby", "stadium"})
        self.assertEqual(stable_view(run, allowed, (800, 600)), ("stadium", ("climb", 11)))
        run.stadium_floor = 11
        self.assertIsNone(read_view(run, field(12, vote="0/1"), {"opening"}))
        self.assertEqual(read_view(run, field(11, vote="0/1"), {"opening"})[0], "opening")
        run.stadium_target = 12
        self.assertIsNone(read_view(run, field(11, vote="0/1"), {"opening"}))

    def test_opening_never_walks_off_the_central_base(self):
        desk = EventDesktop(LEVEL, field(4, vote="0/1"))
        run = desk.run
        run.stadium_floor = 4
        run.entering = False
        run.phase = "opening"
        run.setup_times["Camera"] = 0
        run.visual_mode = run.stadium_defense_checked = True
        self.assertTrue(run.handle_ballot(desk.current))
        self.assertTrue(run.walk_checked)
        self.assertFalse(run.approach_lane(None, before_vote=True, step=("W", 1)))
        desk.hover.append(field(5, vote="0/1"))
        run.handle_ballot(desk.current)
        self.assertFalse(desk.presses)
        desk.walk.assert_not_called()


class StadiumRepeatTests(TestCase):
    def test_retry_appearing_on_card_or_map_hover_preempts_purchase_at_each_size(self):
        """Exercise the last checks before mouse down on different sized game clients."""
        from aa_cli.vision.signals import visible_cards

        for size in ((800, 600), (1024, 768), (1440, 1080)):
            with self.subTest(size=size):
                before = hotbar(field(16, wave=12), (1, 4, 5))
                after = hotbar(result(16, "Retry"), (1, 4, 5))
                desk = EventDesktop(LEVEL, before)
                run = desk.run
                run.phase, run.stadium_floor, run.visual_mode = "placing", 16, True
                run.initial = visible_cards(before)
                card = run.initial[-1]
                desk.hover.append(analysis_frame(after.resize(size)))
                with self.assertRaisesRegex(MatchOver, "Defeat"):
                    run._select_card(5, card)
                self.assertFalse(desk.presses)
                desk.current = before
                self.assertTrue(run._select_card(5, card))
                desk.hover.append(analysis_frame(after.resize(size)))
                with self.assertRaisesRegex(MatchOver, "Defeat"):
                    run._commit_preview(5, card, (0.41, 0.33), before, None, None)
                self.assertEqual(len(desk.presses), 1)  # Only the hotbar selection went out.
                self.assertFalse(run.placed)
                self.assertIsNone(run.unresolved_click)

    def test_windsong_switch_uses_the_shifted_row_on_a_bound_stadium_field(self):
        """Exercise the saved Floor 8 layout without the player's portrait or display name."""
        from aa_cli.gameplay.commander import switch_offset, switch_state
        from aa_cli.vision.signals import FIELD, visible_cards

        desk = EventDesktop(LEVEL, hotbar(field(8, wave=6), (1, 2, 4, 5)))
        run = desk.run
        run.visual_mode = True
        run.initial = visible_cards(desk.current)
        self.assertEqual([card.slot for card in run.initial], [1, 2, 4, 5])
        for floor in (None, 9):
            run.stadium_floor = floor
            self.assertIsNone(run.placement_scan(desk.current))
        run.stadium_floor = 8
        self.assertIn(FIELD, run.placement_scan(desk.current))
        for state in ("off", "on"):
            slider = ability_panel(state, offset=-30)
            self.assertEqual(switch_offset(run, slider), -30)
            self.assertEqual(switch_state(run, slider), state)
        # The knob can be hidden during hover. The dim label and the
        # near-black green end of the switch remain visible on the right.
        hover = ability_panel(None)
        hover.paste((3, 23, 9), (319, 226, 348, 253))
        hover.paste((135, 135, 135), (327, 236, 340, 241))
        self.assertEqual(switch_state(run, hover), "off")

    def test_stadium_result_outranks_recovery_even_with_a_visible_roster(self):
        """Keep the real warning, hotbar and wave cues together as in the saved defeats."""
        from aa_cli.vision.signals import visible_cards

        for floor in (11, 16):
            desk = EventDesktop(LEVEL, hotbar(result(floor, "Retry"), range(1, 7)))
            run = desk.run
            run.visual_mode = True
            run.initial = visible_cards(desk.current)
            run.phase, run.stadium_floor = "recovering", floor
            self.assertEqual(len(run.initial), 6)
            self.assertEqual(read_view(run, desk.current, {"field", "result"}), ("result", "Defeat"))
            self.assertFalse(desk.presses)

    def test_field_hands_off_once_then_play_stops_or_repeat_verifies_the_retry(self):
        for mode in ("play", "repeat"):
            with self.subTest(mode=mode):
                desk = EventDesktop(LEVEL, result(11, "Retry"), field(11, vote="0/1"), mode=mode)
                run = desk.run
                run.phase = "placing"
                run.stadium_floor = 11
                # Cover one of the lower samples with the pointer as well.
                desk.current.paste("white", (240, 126, 255, 140))
                with self.assertRaisesRegex(MatchOver, "Defeat") as caught:
                    run.read(scan=run.placement_scan)
                complete_match(run, caught.exception)
                self.assertEqual((run.completed, run.progress.losses), (1, 1))
                self.assertFalse(desk.presses)
                if mode == "repeat":
                    run.reset_match()
                self.replay(desk)
                self.assertEqual(desk.presses, [(418, 120)] if mode == "repeat" else [])
                self.assertEqual(run.stadium_floor, 11)
                run.save_match.assert_called_once()

    def test_result_preempts_tower_hover_and_requires_the_bound_floor_for_credit(self):
        from aa_cli.gameplay.direct import select_panel
        from aa_cli.gameplay.squad import Tower

        desk = EventDesktop(LEVEL, field(8, wave=9))
        run = desk.run
        run.stadium_floor, run.phase = 8, "abilities"
        desk.hover.append(result(8))
        with self.assertRaisesRegex(MatchOver, "Victory"):
            select_panel(run, Tower(1, (0.5, 0.5)), spending=True)
        self.assertFalse(desk.presses)
        with self.assertRaisesRegex(MatchOver, "Stadium results"):
            run.check_match_end(result(9))
        # Identical colors on the ground are insufficient without the labels.
        desk.current.info["labels"].pop(LOBBY)
        desk.current.info["labels"].pop(RETRY)
        run.check_match_end(desk.current)

    def test_next_floor_waits_out_an_exposed_wave_from_the_last_match(self):
        desk = EventDesktop(LEVEL, result(11), field(11, wave=24))
        desk.run.last_stadium_floor = 11

        def transfer(seconds):
            desk.advance(seconds)
            if desk.time > 2:
                desk.current = field(12, wave=1)

        desk.run.wait = transfer
        self.replay(desk)
        self.assertEqual(desk.run.stadium_floor, 12)
        self.assertEqual(desk.presses, [(418, 120)])

    def test_recovery_can_recognize_the_stadium_base_without_a_green_health_bar(self):
        desk = EventDesktop(LEVEL, field(8, wave=12))
        run = desk.run
        run.stadium_floor = 8
        card = SimpleNamespace(slot=1)
        run.initial = [card]
        with (
            patch("aa_cli.gameplay.resume.field_visible", return_value=False),
            patch("aa_cli.gameplay.resume.visible_cards", return_value=[card]),
        ):
            self.assertEqual(read_view(run, desk.current, {"field"}), ("field", (1,)))
            self.assertIsNone(read_view(run, field(9, wave=12), {"field"}))
            self.assertIsNone(read_view(run, result(8), {"field"}))

    def replay(self, desk):
        """Run the shared result controller, including normal reward and lobby checks."""
        desk.run.phase = "replay"
        with navigation_clock(desk.run.clock):
            replay_match(desk.run)

    def test_several_matches_retry_next_then_stop_at_goal(self):
        desk = EventDesktop(
            LEVEL, field(8, vote="0/1"), field(8, vote="0/1"), field(9, vote="0/1"), solo=True, runs=3
        )
        climb(desk)
        run = desk.run
        for n, button, outcome in [
            (8, "Retry", "Defeat"),
            (8, "Next Floor", "Victory"),
            (9, "Next Floor", "Victory"),
        ]:
            self.assertEqual(run.stadium_floor, n)
            desk.current = run.frame = result(n, button)
            complete_match(run, MatchOver(outcome))
            self.assertEqual(run.last_stadium_floor, n)
            if run.mode == "repeat":
                run.reset_match()
                self.assertIsNone(run.stadium_floor)
                self.assertEqual(run.last_stadium_floor, n)
            self.replay(desk)
        self.assertEqual((run.completed, run.progress.wins, run.progress.losses), (3, 2, 1))
        self.assertEqual(run.save_match.call_count, 3)
        self.assertEqual(run.mode, "play")
        self.assertEqual(desk.presses, [(418, 120), (418, 120)])

    def test_result_must_match_the_last_floor_action_and_solo_count(self):
        for changed in (result(8, "Retry"), result(9), result(8, count="0/3"), screen(vote="0/1")):
            desk = EventDesktop(LEVEL, result(8), solo=True)
            desk.run.last_stadium_floor = 8
            desk.hover.append(changed)
            with self.assertRaises(ValueError):
                self.replay(desk)
            self.assertFalse(desk.presses)
        desk = EventDesktop(LEVEL, result(8))
        desk.run.last_stadium_floor = 7
        with self.assertRaisesRegex(ValueError, "completed floor"):
            self.replay(desk)
        self.assertFalse(desk.presses)

    def test_start_on_an_unrelated_map_cannot_bypass_the_floor_check(self):
        desk = EventDesktop(LEVEL, screen(vote="0/1"))
        desk.run.last_stadium_floor = 2
        wrong = desk.current
        desk.capture = Mock(side_effect=lambda: wrong if desk.time < 1 else field(3, vote="0/1"))
        self.replay(desk)
        self.assertGreaterEqual(desk.time, 1)
        self.assertEqual(desk.run.stadium_floor, 3)
        self.assertFalse(desk.presses)

    def test_wrong_next_or_retry_floor_never_arms_gameplay(self):
        for action, n in (("Next Floor", 12), ("Next Floor", 14), ("Retry", 13)):
            desk = EventDesktop(LEVEL, result(12, action), field(n, vote="0/1"))
            desk.run.last_stadium_floor = 12
            with self.assertRaisesRegex(ValueError, "Gameplay withheld"):
                self.replay(desk)
            self.assertIsNone(desk.run.stadium_floor)
            self.assertFalse(desk.run.launched_match)
            self.assertEqual(desk.presses, [(418, 120)])

    def test_retry_cannot_use_the_old_wave_after_the_strip_fades(self):
        desk = EventDesktop(LEVEL, result(3, "Retry"), field(3, wave=20))
        desk.run.last_stadium_floor = 3
        advance = desk.advance

        def delay(seconds):
            advance(seconds)
            if desk.time > 2:
                desk.current = field(3, vote="0/1")

        desk.run.wait = delay
        self.replay(desk)
        self.assertGreater(desk.time, 2)
        self.assertTrue(desk.run.prestart)
        self.assertEqual(desk.presses, [(418, 120)])

    def test_late_retry_can_attach_after_blackout(self):
        desk = EventDesktop(LEVEL, result(3, "Retry"), Image.new("RGB", (800, 600)))
        advance = desk.advance

        def delay(seconds):
            advance(seconds)
            if desk.time > 1:
                desk.current = field(3, wave=2)

        desk.run.wait = delay
        self.replay(desk)
        self.assertEqual(desk.run.stadium_floor, 3)
        self.assertFalse(desk.run.prestart)
        self.assertEqual(desk.presses, [(418, 120)])

    def test_lobby_during_transfer_preserves_just_one_result(self):
        back = lobby()
        back.info["words"] = [word("Play", 0.1, 0.5)]
        desk = EventDesktop(LEVEL, result(4), back)
        run = desk.run
        run.stadium_floor = 4
        complete_match(run, MatchOver("Victory"))
        run.reset_match()
        with self.assertRaises(ReplayReturn) as interrupted:
            self.replay(desk)
        prepare_reentry(run, interrupted.exception)
        self.assertIsNone(run.last_stadium_floor)
        self.assertIsNone(run.stadium_target)
        self.assertEqual((run.completed, run.save_match.call_count, run.lobby_retries), (1, 1, 1))
        self.assertEqual(desk.presses, [(418, 120)])

    def test_finish_prevents_another_request(self):
        desk = EventDesktop(LEVEL, result(4))
        desk.run.progress.finish_requested = True
        with self.assertRaises(InterruptedError):
            self.replay(desk)
        self.assertFalse(desk.presses)


class StadiumHordesTests(TestCase):
    def setup_hordes(self, frame, *after):
        desk = EventDesktop(LEVEL, frame, *after, hordes=True)
        run = desk.run
        run.stadium_floor = 4
        run.manager.schedule.upcoming = Mock(return_value=False)
        self.obs = SimpleNamespace(placement_hint=False, panel=False)
        self.assertFalse(run.try_hordes(self.obs))
        run.manager.towers.append(Mock())
        self.assertFalse(run.try_hordes(self.obs))
        run.placed[1] = 1
        return desk

    def test_optional_hordes_can_appear_late(self):
        desk = self.setup_hordes(screen(), horde(4, True))
        run = desk.run
        self.assertTrue(run.try_hordes(self.obs))
        self.assertFalse(run.hordes_checked)
        self.assertFalse(run.try_hordes(self.obs))
        desk.current = horde(4, False)
        desk.advance(3)
        self.assertTrue(run.try_hordes(self.obs))
        self.assertTrue(run.hordes_checked)
        self.assertFalse(run.try_hordes(self.obs))
        self.assertEqual(desk.presses, [(636, 74)])
        run.reset_match()
        self.assertEqual(run.horde_attempts, 0)
        self.assertFalse(run.hordes_checked)

    def test_toggle_already_on_or_stale_never_sends_a_press(self):
        for frame in (horde(4, True), horde(5, False), screen()):
            desk = self.setup_hordes(frame)
            for _ in range(7):
                desk.run.try_hordes(self.obs)
                desk.advance(14)
            self.assertTrue(desk.run.hordes_checked)
            self.assertLessEqual(desk.run.horde_attempts, 5)
            self.assertFalse(desk.presses)

    def test_confirmed_delivery_cannot_toggle_again_if_acknowledgment_is_late(self):
        desk = self.setup_hordes(horde(4, False))
        desk.hover.append(horde(5, False))
        desk.run.try_hordes(self.obs)
        self.assertFalse(desk.presses)
        desk.current = horde(4, False)
        for _ in range(5):
            desk.advance(14)
            desk.run.try_hordes(self.obs)
        self.assertTrue(desk.run.hordes_checked)
        self.assertEqual(desk.presses, [(636, 74)])

    def test_no_horde_click_during_a_pending_placement_or_ability(self):
        desk = self.setup_hordes(horde(4, False))
        run = desk.run
        run.unresolved_click = (1, (0.5, 0.5))
        self.assertFalse(run.try_hordes(self.obs))
        run.unresolved_click = None
        run.manager.schedule.upcoming.return_value = True
        self.assertFalse(run.try_hordes(self.obs))
        self.assertFalse(desk.presses)
        self.assertEqual(run.horde_attempts, 0)
