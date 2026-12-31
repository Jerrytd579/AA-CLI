"""Exercise stage choice, party handoff, travel and Repeat without Roblox input."""

from unittest import TestCase
from unittest.mock import Mock, patch

from PIL import Image, ImageDraw, ImageFont

from aa_cli.config.levels import MISTY_ROUTES
from aa_cli.gameplay.resume import allowed_views, enter_with_recovery, read_view, stable_view
from aa_cli.gameplay.session import match_label
from aa_cli.modes import misty
from aa_cli.navigation.movement import WalkBlocked
from aa_cli.vision.field import MatchOver
from aa_cli.vision.reading import Reader
from tests.support.clock import navigation_clock
from tests.support.events import EventDesktop, EventReader, lobby, screen
from tests.support.events import event_mode as prompt
from tests.support.screens import word
from tests.support.windows import Machine

AUTO, DAY, NIGHT = (MISTY_ROUTES[name] for name in ("misty", "misty day", "misty night"))


def stages(*labels, locked=False):
    """Use the two fixed cards, with an optional Night lock icon."""
    frame = screen({(211, 214, 581, 261): "Misty Village Stages"}, words=[word(text) for text in labels])
    if locked:
        frame.paste("white", (450, 300, 470, 316))
    return frame


def selection(stage, private=True):
    """Create the confirmation step with the selected party option."""
    return screen(
        {
            (232, 174, 568, 201): "Misty Village",
            (388, 215, 519, 246): stage + " Stage",
            (358, 420, 443, 456): "Select",
        },
        private=private,
    )


def portal(stage):
    return screen(
        {
            (276, 215, 529, 265): "Open Portal",
            (277, 293, 522, 323): f"Portal to {stage} Stage",
            (335, 333, 465, 353): "Open Friends",
            (352, 351, 452, 372): "Only",
        }
    )


def room(stage, count="1/6"):
    return screen(
        {
            (167, 303, 196, 324): count,
            (59, 339, 149, 362): "You (Host)",
            (21, 230, 157, 262): "Misty Village",
            (340, 445, 460, 483): "Start",
            (24, 260, 114, 281): stage + " Stage",
        }
    )


def field(title, **options):
    """Attach an explicit title to a Start vote or a running wave."""
    return screen({(268, 20, 535, 46): title}, **options)


class MistyRouteTests(TestCase):
    def test_small_find_match_must_be_in_the_middle(self):
        from aa_cli.navigation.party import find_match

        labels = [word("Select Mode", 407 / 800, 238 / 600), word("Play Here", 287 / 800, 360 / 600)]
        for x, point in ((400, (400, 326)), (520, None), (180, None)):
            frame = screen(words=[*labels, word("Find Match", x / 800, 360 / 600)])
            self.assertEqual(find_match(frame, EventReader(), misty=True), point)
        self.assertIsNone(find_match(screen(words=labels), EventReader(), misty=True))

    def test_small_menu_labels_use_exact_word_centers_once(self):
        frame = screen(
            words=[
                word("Misty Village", 400 / 800, 187 / 600),
                word("Night Stage", 453 / 800, 230 / 600),
                word("Select", 400 / 800, 438 / 600),
                word("Day Stage", 0.2, 0.5),
            ]
        )
        reader = Mock(wraps=EventReader())
        self.assertEqual(misty.menu_state(frame, reader), ("selector", "nightstage"))
        reader.assert_called_once_with(frame)
        frame.info["words"].append(word("Day Stage", 448 / 800, 229 / 600))
        self.assertIsNone(misty.selector(frame, reader))
        frame.info["words"] = [word("Misty Village Stages", 0.35, 0.1)]
        self.assertFalse(misty.stage_menu(frame, reader))
        frame.info["words"] = [word("Misty Village Stage", 0.49, 0.39)]
        self.assertFalse(misty.stage_menu(frame, reader))

    def test_unit_level_suffix_does_not_choose_or_change_the_stage(self):
        reader = EventReader()
        box = (232, 174, 568, 201)
        for stage in ("Day", "Night"):
            frame = selection(stage)
            frame.info["labels"][box] = "Misty Village (Unit Level: 100+)"
            expected = ("selector", stage.lower() + "stage")
            self.assertEqual(misty.menu_state(frame, reader), expected)
            del frame.info["labels"][box]
            frame.info["words"] = [word("MistyVillage(Unit Level:80+)", 360 / 800, 187 / 600)]
            self.assertEqual(misty.menu_state(frame, reader), expected)
            # The Day hover capture used a wide opening bracket. A second,
            # shorter crop also rescued the title when the border glowed.
            frame.info["words"] = [word("Misty Village（Unit Level:100+)", 0.45, 0.31)]
            self.assertEqual(misty.selector(frame, reader), expected[1])
            frame.info["words"] = []
            frame.info["labels"][(232, 174, 491, 201)] = "Misty Village (Unit Level: 100+)"
            self.assertEqual(misty.selector(frame, reader), expected[1])
        for title in ("Misty Village Shop", "Misty Village (Unit Level: 100+) Buy", "Unit Level: 100+"):
            frame = selection("Day")
            frame.info["labels"][box] = title
            self.assertIsNone(misty.selector(frame, reader))

    def test_dismiss_only_a_misty_mode_dialog_then_verify_the_underlying_stage(self):
        frame = prompt()
        world = (626, 207, 732, 235)
        frame.info["labels"].update(
            {
                (225, 171, 490, 196): "Misty Villaae (Unit Level: 100+)",
                (634, 169, 768, 206): "Select World",
                world: "Misty Village",
                (358, 420, 443, 456): "Select",
            }
        )
        desk = EventDesktop(DAY, frame, selection("Night"))
        with self.assertRaisesRegex(ValueError, "Wrong Misty stage"):
            misty.enter(desk.run)
        self.assertEqual(desk.presses, [(591, 206)])
        desk = EventDesktop(DAY, frame)
        changed = prompt()
        changed.info["labels"].update(frame.info["labels"])
        changed.info["labels"][world] = "Another Village"
        desk.hover.append(changed)
        with self.assertRaisesRegex(ValueError, "Unverified"):
            misty.enter(desk.run)
        self.assertFalse(desk.presses)

    def test_room_fraction_cannot_be_guessed_from_digits_or_other_players(self):
        for count in ("16", "0/6", "2/6", "1/4", "1/6"):
            frame = room("Day")
            frame.info["labels"].pop((167, 303, 196, 324))
            frame.info["words"] = [word(count, 181 / 800, 313 / 600)]
            self.assertEqual(misty.host_mode(frame, EventReader()), "daystage" if count == "1/6" else None)
        frame = room("Day", "2/6")
        frame.info["words"] = [word("1/6", 181 / 800, 313 / 600)]
        self.assertIsNone(misty.host_mode(frame, EventReader()))

    def test_small_reference_text_with_real_recognition(self):
        try:
            font = ImageFont.truetype("arialbd.ttf", 16)
        except OSError:
            self.skipTest("Arial Bold unavailable")
        reader = Reader()
        frame = screen()
        draw = ImageDraw.Draw(frame)
        draw.text((396, 237), "Misty Village Stages", font=font, anchor="mm", fill="white")
        self.assertTrue(misty.stage_menu(frame, reader))
        frame = screen()
        draw = ImageDraw.Draw(frame)
        for point, caption in [
            ((400, 187), "Misty Village"),
            ((453, 230), "Day Stage"),
            ((400, 438), "Select"),
        ]:
            draw.text(point, caption, font=font, anchor="mm", fill="white")
        self.assertEqual(misty.selector(frame, reader), "daystage")

    def test_auto_display_and_recovery_follow_the_observed_stage(self):
        desk = EventDesktop(AUTO, field(DAY, vote="0/1"))
        misty.enter(desk.run)
        self.assertEqual(match_label(desk.run), DAY)
        self.assertEqual(desk.run.level, AUTO)
        self.assertIsNone(read_view(desk.run, field(NIGHT, vote="0/1"), {"opening"}))
        self.assertEqual(read_view(desk.run, desk.current, {"opening"})[0], "opening")
        desk.run.reset_match()
        self.assertEqual(match_label(desk.run), AUTO)

    def test_moved_window_during_release_does_not_repeat_select(self):
        from aa_cli.desktop.driver import WindowChanged

        desk = EventDesktop(DAY, stages(), room("Day"), field(DAY, vote="0/1"))
        send = desk.confirmed_click

        def move(point, verify):
            delivered = send(point, verify)
            if len(desk.presses) == 1:
                error = WindowChanged("moved", "Player moved during release")
                error.press_sent = True
                raise error
            return delivered

        desk.run.recover_window = Mock()
        desk.confirmed_click = move
        misty.enter(desk.run)
        desk.run.recover_window.assert_called_once()
        self.assertEqual(desk.presses, [(335, 336), (466, 465)])

    def test_whole_private_route(self):
        for level, stage, locked in (
            (AUTO, "Night", False),
            (AUTO, "Day", True),
            (DAY, "Day", False),
            (NIGHT, "Night", False),
        ):
            with self.subTest(level=level, stage=stage):
                ready = field(f"Misty Village {stage} Stage", vote="0/1")
                desk = EventDesktop(
                    level,
                    stages(locked=locked),
                    selection(stage, False),
                    selection(stage),
                    prompt(),
                    portal(stage),
                    room(stage),
                    ready,
                )
                misty.enter(desk.run)
                x = 335 if stage == "Day" else 465
                self.assertEqual(
                    desk.presses, [(x, 336), (475, 438), (436, 443), (286, 326), (450, 361), (466, 465)]
                )
                self.assertTrue(desk.run.prestart)
                self.assertIs(desk.run.frame, ready)
                self.assertEqual(desk.run.misty_stage, stage.lower() + "stage")
                self.assertFalse(desk.following)

    def test_late_locks_and_ambiguous_hover(self):
        for locked in (
            stages(locked=True),
            stages("Night Stage Locked"),
            stages("Night unavailable"),
            stages("Night falls in", "16:42"),
            stages("Night falls in 16:42"),
            stages("Clear the Day Stage first"),
        ):
            with self.subTest(labels=locked.info["words"]):
                desk = EventDesktop(NIGHT, locked)
                with self.assertRaisesRegex(ValueError, "unavailable"):
                    misty.enter(desk.run)
                self.assertFalse(desk.presses)
                self.assertEqual(misty.stage_choice(locked, desk.run.reader, AUTO)[0], "daystage")
                desk = EventDesktop(AUTO, stages())
                desk.hover.append(locked)
                choice = misty.stage_choice(desk.current, desk.run.reader, AUTO)
                self.assertFalse(misty.select_stage(desk.run, choice))
                self.assertFalse(desk.presses)

    def test_unrelated_countdown_does_not_lock_the_night_stage(self):
        self.assertEqual(
            misty.stage_choice(stages("Daily rewards", "16:42"), EventReader(), AUTO)[0],
            "nightstage",
        )

    def test_wrong_menu_or_purchase_never_authorizes_a_selection(self):
        desk = EventDesktop(DAY, stages("Purchase"))
        with self.assertRaisesRegex(ValueError, "purchase"):
            misty.enter(desk.run)
        self.assertFalse(desk.presses)
        for label in ("Shop", "Locked", "Regular Stages", "Confirm"):
            self.assertIsNone(misty.stage_choice(stages(label), desk.run.reader, DAY))
        desk.current = prompt()
        with self.assertRaisesRegex(ValueError, "Unverified"):
            misty.enter(desk.run)
        self.assertFalse(desk.presses)

    def test_misty_invitation_uses_only_the_small_close_badge_then_reads_day(self):
        frame = selection("Day")
        draw = ImageDraw.Draw(frame)
        draw.rectangle((590, 208, 771, 330), fill="#202020")
        draw.rectangle((608, 222, 729, 230), fill="yellow")
        draw.rectangle((617, 295, 743, 320), fill="lime")
        draw.rectangle((747, 204, 774, 228), fill="#ff1010")
        for y1, y2 in ((209, 223), (223, 209)):
            draw.line((753, y1, 767, y2), fill="white", width=5)
        desk = EventDesktop(DAY, frame, selection("Day"))
        clean = misty.entry_frame(desk.run)
        self.assertEqual(desk.presses, [(760, 216)])
        self.assertEqual(desk.run.invites_closed, 1)
        self.assertEqual(misty.selector(clean, desk.run.reader), "daystage")

    def test_dimmed_checkmark_still_needs_its_red_background(self):
        frame = selection("Day")
        draw = ImageDraw.Draw(frame)
        for fill, expected in (("#a00f1d", True), ("#14101a", None)):
            draw.rectangle((466, 429, 483, 446), fill=fill)
            draw.line([(469, 438), (474, 443), (481, 432)], fill="white", width=3)
            self.assertIs(misty.friends_only(frame, EventReader()), expected)

    def test_selector_and_party_must_survive_hover(self):
        for changed in (selection("Night"), selection("Day", None), selection("Day", False)):
            desk = EventDesktop(DAY, selection("Day"))
            desk.hover.append(changed)
            with self.assertRaisesRegex(ValueError, "Select withheld"):
                misty.enter(desk.run)
            self.assertFalse(desk.presses)

    def test_no_duplicate_press_or_stage_switch_while_loading(self):
        for after in (stages(), selection("Day"), portal("Day"), room("Day")):
            desk = EventDesktop(AUTO, stages(), after)
            with self.assertRaisesRegex(ValueError, "No second press|disagree"):
                misty.enter(desk.run)
            self.assertEqual(desk.presses, [(465, 336)])

    def test_private_host_and_portal_must_match_the_chosen_stage(self):
        for after in (portal("Night"), room("Night"), room("Day", "2/6")):
            desk = EventDesktop(DAY, selection("Day"), after)
            with self.assertRaisesRegex(ValueError, "stage changed|host unconfirmed"):
                misty.enter(desk.run)
            self.assertEqual(desk.presses, [(436, 443)])

    def test_public_queue_requires_named_arrival_and_never_opens_a_portal(self):
        for title in (NIGHT, DAY):
            desk = EventDesktop(
                NIGHT, selection("Night", False), prompt(), field(title, vote="0/4"), multiplayer=True
            )
            with navigation_clock(desk.run.clock):
                if title == NIGHT:
                    misty.enter(desk.run)
                    self.assertEqual(desk.run.misty_stage, "nightstage")
                else:
                    with self.assertRaisesRegex(ValueError, "Wrong Misty stage"):
                        misty.enter(desk.run)
            self.assertEqual(desk.presses, [(436, 443), (400, 326)])

    def test_hidden_title_only_after_verified_launch_with_two_misty_start_votes(self):
        panel = {(15, 391, 161, 419): "Village Defenses"}
        for level, stage, multiplayer, count in (
            (DAY, "daystage", False, "0/1"),
            (NIGHT, "nightstage", True, "0/4"),
        ):
            opening = screen(panel, vote=count)
            desk = EventDesktop(level, opening, multiplayer=multiplayer)
            self.assertFalse(misty.confirm_field(desk.run, opening, []))
            for other in (screen(vote=count), screen(panel, wave=1), screen(panel)):
                desk.current = other
                self.assertFalse(misty.confirm_field(desk.run, opening, [], stage))
            desk.current = opening
            self.assertTrue(misty.confirm_field(desk.run, opening, [], stage))
            self.assertTrue(desk.run.prestart)
            self.assertEqual(desk.run.misty_stage, stage)
            self.assertFalse(desk.presses)

    def test_named_launch_skips_full_reads_during_loading_and_two_start_votes(self):
        class TitleReader(EventReader):
            def __call__(self, frame):
                raise AssertionError("A full-frame read would waste the opening countdown")

        opening = screen({(15, 391, 161, 419): "Village Defenses"}, vote="0/1")
        desk = EventDesktop(DAY, opening)
        desk.run.reader = TitleReader()
        desk.capture = Mock(side_effect=[screen(), screen(), opening, opening])
        misty.wait_stage(desk.run, "daystage")
        self.assertEqual(desk.capture.call_count, 4)
        self.assertTrue(desk.run.prestart)
        self.assertEqual(desk.run.misty_stage, "daystage")
        self.assertFalse(desk.presses)

    def test_wide_night_title_overrides_day_launch_even_with_village_defenses(self):
        other = screen({(134, 15, 666, 49): NIGHT, (15, 391, 161, 419): "Village Defenses"}, vote="0/1")
        desk = EventDesktop(DAY, other)
        with self.assertRaisesRegex(ValueError, "Wrong Misty stage"):
            misty.wait_stage(desk.run, "daystage")
        self.assertFalse(desk.presses)

    def test_two_readings_before_attaching_to_an_existing_wave(self):
        first = field(DAY, wave=3)
        desk = EventDesktop(AUTO, first)
        for other in (field(NIGHT, wave=3), field(AUTO, wave=3), field(DAY, vote="0/4"), screen(wave=3)):
            desk.current = other
            self.assertFalse(misty.confirm_field(desk.run, first, desk.run.reader(first)))
            self.assertIsNone(desk.run.misty_stage)
            self.assertIsNone(desk.run.frame)
        desk.current = first
        misty.enter(desk.run)
        self.assertEqual(desk.run.misty_stage, "daystage")
        self.assertFalse(desk.run.prestart)
        self.assertFalse(desk.presses)
        self.assertIsNone(misty.field_title(first, desk.run.reader, [word(NIGHT, 0.5, 0.05)]))
        self.assertIsNone(misty.field_title(first, desk.run.reader, [word("Blood Moon", 0.5, 0.05)]))

    def test_tree_and_night_scenery_keep_the_walk_continuous_until_the_menu(self):
        """Dark scenery at the clock is safe. A neutral panel still releases every key."""
        landing = lobby()
        landing.paste((171, 100, 38), (16, 62, 85, 132))
        landing.paste((30, 48, 77), (25, 72, 78, 123))
        landing.paste("white", (37, 90, 61, 97))
        self.assertTrue(misty.village_clock(landing))
        tree, night, menu = (landing.copy() for _ in range(3))
        tree.paste((0, 9, 0), (226, 166, 574, 419))
        night.paste((7, 15, 26), (226, 166, 574, 419))
        menu.paste((14, 14, 14), (226, 166, 574, 419))
        menu.info["labels"] = stages().info["labels"]
        m = Machine()
        m.run.level, m.run.reader = AUTO, EventReader()
        m.on_frame = lambda: tree if m.time < 0.7 else night if m.time < 2.15 else menu
        with (
            navigation_clock(lambda: m.time),
            patch("aa_cli.desktop.driver.ImageGrab.grab", side_effect=m.capture),
            patch.object(m.d, "walk", wraps=m.d.walk) as walk,
        ):
            misty.approach_event(m.run)
        walk.assert_called_once()
        self.assertEqual(m.d.last_walk["pressed"], ["S", "D"])
        self.assertEqual(m.d.last_walk["released"], ["S", "D"])
        self.assertTrue(2150 <= m.d.last_walk["hold_ms"] <= 2350)
        self.assertEqual(m.run.walk_monitor.events[-1]["outcome"], "selector")
        self.assertFalse(m.held)

    def test_teleport_fade_heading_and_early_stop(self):
        dark = Image.new("RGB", (800, 600))
        desk = EventDesktop(AUTO, dark)
        forward = screen()
        forward.paste("orange", (565, 90, 615, 130))
        desk.capture = Mock(side_effect=[dark, screen(words=[word("Loading")]), forward, dark, stages()])
        misty.approach_event(desk.run)
        desk.walk.assert_called_once()
        self.assertEqual(desk.walk.call_args.args, ("WD", 1.3))
        self.assertTrue(desk.walk.call_args.kwargs["stop_when"](dark))
        self.assertIsNone(desk.walk.call_args.kwargs["next_leg"](dark, 1.3))
        self.assertFalse(desk.presses)

    def test_late_event_room_resumes_after_walk_failure(self):
        desk = EventDesktop(NIGHT, room("Night"), field(NIGHT, vote="0/1"))
        run = desk.run
        allowed = allowed_views(run, 0, entry=True, selector=False)
        self.assertEqual(allowed, {"lobby", "misty"})
        self.assertEqual(stable_view(run, allowed, (800, 600)), ("misty", ("host", "nightstage")))
        attempts = 0

        def enter(farm):
            nonlocal attempts
            attempts += 1
            if attempts == 1:
                raise WalkBlocked("Interrupted walk")
            misty.enter(farm)

        enter_with_recovery(run, enter)
        self.assertEqual(attempts, 2)
        self.assertEqual(desk.presses, [(466, 465)])
        self.assertEqual(run.misty_stage, "nightstage")

    def test_repeat_resets_auto_but_stops_at_goal(self):
        desk = EventDesktop(
            AUTO,
            stages(locked=True),
            room("Day"),
            field(DAY, wave=2),
            room("Night"),
            field(NIGHT, wave=1),
            runs=2,
        )
        run = desk.run
        seen = []

        def play():
            seen.append(run.misty_stage)
            desk.current = lobby()
            raise MatchOver("Victory")

        def pick(farm):
            self.assertIsNone(farm.misty_stage)
            desk.current = stages()

        run.play_field = play
        with patch.object(misty, "click_play", side_effect=pick) as play_button:
            self.assertEqual(misty.farm(run), "Victory")
        self.assertEqual(play_button.call_count, 1)
        self.assertEqual(seen, ["daystage", "nightstage"])
        self.assertEqual(run.completed, 2)
        self.assertEqual(run.save_match.call_count, 2)
        self.assertEqual(desk.presses, [(335, 336), (466, 465), (465, 336), (466, 465)])

    def test_finish_on_lobby_return_never_launches_again(self):
        desk = EventDesktop(NIGHT, field(NIGHT, wave=2))
        run = desk.run
        run.play_field = Mock(side_effect=MatchOver("Victory"))

        def finish(farm):
            farm.progress.finish_requested = True

        with patch("aa_cli.navigation.results.return_lobby", side_effect=finish):
            self.assertEqual(misty.farm(run), "Victory")
        self.assertEqual(run.completed, 1)
        self.assertFalse(desk.presses)
