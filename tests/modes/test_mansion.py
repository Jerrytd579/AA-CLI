"""Exercise the circle's room menu, solo confirmation and end-of-room handoff."""

import unittest

from PIL import Image, ImageDraw

from aa_cli.modes import mansion
from aa_cli.vision.reading import Reader
from tests.support.events import EventDesktop, gem_result, screen
from tests.support.files import REPORTS
from tests.support.screens import word

LEVEL = "Infinity Castle"
SAVED = REPORTS / "route-repair" / "live"


def selector(*selected, number=6):
    """Draw the green and red rims and the selected outline at reference scale."""
    frame = screen(
        {
            (226, 171, 567, 205): "Infinity Mansion (Season 13)",
            (347, 214, 558, 246): f"Infinity Mansion: Room {number}",
            (350, 418, 452, 459): "Start",
            (396, 387, 447, 407): "Normal",
        }
    )
    draw = ImageDraw.Draw(frame)
    for label, x, color in (("Normal", 418, "lime"), ("Hard", 485, "red")):
        draw.rectangle((x - 21, 358, x + 21, 400), fill="black", outline=color)
        if label in selected:
            draw.rectangle((x - 22, 357, x + 22, 401), outline="white")
    return frame


def private_prompt():
    """Model the yellow two-line option, which can remain after a missed click."""
    return screen(
        {
            (280, 218, 523, 265): "Open Portal?",
            (195, 291, 610, 323): "Portal to Infinity Mansion: Room 6?",
            (334, 332, 465, 356): "Open (Friends",
            (361, 352, 444, 374): "Only)",
        }
    )


def hosting(difficulty="Hard", count="1/4", *, words=(), number=6):
    """Provide a private lobby with the room, difficulty, roster and launch buttons."""
    frame = screen(
        {
            (28, 256, 194, 279): f"Infinity Mansion: Room {number}",
            (24, 277, 123, 300): difficulty,
            (167, 303, 196, 324): count,
            (59, 339, 149, 362): "You (Host)",
            (343, 445, 458, 485): "Start",
            (344, 506, 456, 545): "Cancel",
        },
        words=words,
    )
    frame.paste("lime", (322, 448, 480, 487))
    return frame


class Mansion(unittest.TestCase):
    def test_both_directions_use_the_same_private_launch(self):
        """Follow the real button sequence including a first missed Friends Only press."""
        for hard, wanted, other, x in ((True, "Hard", "Normal", 485), (False, "Normal", "Hard", 418)):
            with self.subTest(wanted=wanted):
                desktop = EventDesktop(
                    LEVEL,
                    selector(other),
                    selector(wanted),
                    screen({(278, 339, 396, 373): "Play Here"}),
                    private_prompt(),
                    private_prompt(),
                    hosting(wanted),
                    screen(vote="0/1"),
                    hard=hard,
                    mode="play",
                )
                mansion.enter(desktop.run)
                self.assertTrue(desktop.run.prestart)
                self.assertEqual(
                    desktop.presses,
                    [(x, 378), (359, 437), (336, 325), (354, 359), (445, 359), (464, 466)],
                )

    def test_already_selected_is_not_toggled_and_hover_rechecks_both_values(self):
        desktop = EventDesktop(LEVEL, selector("Hard"), hard=True)
        mansion.start_room(desktop.run, 6)
        self.assertEqual(desktop.presses, [(359, 437)])
        for mismatch in (selector("Normal"), selector("Hard", number=8), selector("Normal", "Hard")):
            desktop = EventDesktop(LEVEL, selector("Hard"), hard=True)
            desktop.hover.append(mismatch)
            with self.assertRaisesRegex(ValueError, "Start withheld"):
                mansion.start_room(desktop.run, 6)
            self.assertFalse(desktop.presses)

    def test_ignored_selection_never_reaches_start(self):
        desktop = EventDesktop(LEVEL, selector("Normal"), hard=True)
        with self.assertRaisesRegex(ValueError, "outline unconfirmed"):
            mansion.start_room(desktop.run, 6)
        self.assertEqual(desktop.presses, [(485, 378)])

    def test_host_requires_one_confirmed_player_and_the_original_room(self):
        for unexpected in (hosting(count="14"), hosting(count="2/4"), hosting("Normal"), hosting(number=7)):
            desktop = EventDesktop(LEVEL, hosting(), hard=True)
            desktop.hover.append(unexpected)
            with self.assertRaisesRegex(ValueError, "unverified"):
                mansion.enter(desktop.run)
            self.assertFalse(desktop.presses)

    def test_missing_slash_requires_a_second_exact_read_in_the_count_area(self):
        desktop = EventDesktop(
            LEVEL,
            hosting(count="14", words=[word("1/4", 0.228, 0.52), word("You (Host)", 0.12, 0.58)]),
            screen(vote="0/1"),
            hard=True,
        )
        mansion.enter(desktop.run)
        self.assertEqual(desktop.presses, [(464, 466)])
        self.assertTrue(desktop.run.prestart)

    def test_open_results_require_repeat_and_keep_the_exact_room(self):
        for button in ("Next Room", "Retry", "Replay"):
            result = gem_result(room=6, button=button)
            desktop = EventDesktop(LEVEL, result, screen(vote="0/1"))
            mansion.enter(desktop.run)
            self.assertTrue(desktop.run.prestart)
            self.assertEqual(desktop.presses, [(425, 120)])
            stopped = EventDesktop(LEVEL, result, mode="play")
            with self.assertRaisesRegex(ValueError, "already finished"):
                mansion.enter(stopped.run)
            self.assertFalse(stopped.presses)

    def test_missed_next_room_retries_only_the_same_action_then_waits_for_the_vote(self):
        result = gem_result(room=6)
        desktop = EventDesktop(LEVEL, result, result, screen(vote="0/1"))
        mansion.enter(desktop.run)
        self.assertEqual(desktop.presses, [(425, 120), (550, 120)])
        self.assertTrue(desktop.run.prestart)

    def test_hard_progression_accepts_the_skipped_room_and_keeps_the_request(self):
        desktop = EventDesktop(
            LEVEL,
            gem_result(room=6),
            selector("Normal", number=8),
            selector("Hard", number=8),
            screen(vote="0/1"),
            hard=True,
        )
        mansion.enter(desktop.run)
        self.assertEqual(desktop.presses, [(425, 120), (485, 378), (359, 437)])
        self.assertTrue(desktop.run.prestart)
        for button, number in (("Next Room", 6), ("Retry", 7)):
            desktop = EventDesktop(
                LEVEL, gem_result(room=6, button=button), selector("Normal", number=number)
            )
            with self.assertRaisesRegex(ValueError, "Unexpected Mansion room"):
                mansion.enter(desktop.run)
            self.assertEqual(desktop.presses, [(425, 120)])

    @unittest.skipUnless((SAVED / "host-12.png").exists(), "Local Mansion trial")
    def test_rescaled_room_and_hover(self):
        """Use the real 840 × 630 client, including the first failed host check."""
        reader = Reader()
        for name, selected in (
            ("m-walk4", "Hard"),
            ("select-normal", "Normal"),
            ("hover-hard", "Normal"),
            ("select-hard", "Hard"),
            ("hover-easy", "Hard"),
            ("select-easy", "Normal"),
            ("m-walk3", None),
        ):
            with Image.open(SAVED / (name + ".png")) as frame:
                self.assertEqual(mansion.difficulty(frame), selected, name)
                if selected:
                    self.assertEqual(mansion.room(frame, reader), 6, name)
        with Image.open(SAVED / "host-12.png") as frame:
            self.assertEqual(mansion.host_room(frame, reader, True), 6)
            self.assertIsNone(mansion.host_room(frame, reader, False))

        # Re-run the entire decision chain with the actual game images. The
        # host counter read "1V4" on hover, but the panel shows the exact 1/4.
        names = ("select-normal", "select-hard", "m-stage-start", "m-open", "host-12", "m-opening")
        frames = []
        for name in names:
            with Image.open(SAVED / (name + ".png")) as frame:
                frames.append(frame.convert("RGB"))
        desktop = EventDesktop(LEVEL, *frames, mode="play", hard=True)
        desktop.run.reader = reader
        mansion.enter(desktop.run)
        self.assertTrue(desktop.run.prestart)
        self.assertEqual(desktop.presses, [(485, 378), (359, 437), (336, 325), (354, 359), (464, 466)])

        # Play the actual Room 6 reward row into a saved opening vote
        # without touching the live Next Room button.
        with Image.open(SAVED / "m-result.png") as result:
            desktop = EventDesktop(LEVEL, result.convert("RGB"), frames[-1], hard=True)
        desktop.run.reader = reader
        mansion.enter(desktop.run)
        self.assertTrue(desktop.run.prestart)
        self.assertEqual(desktop.presses, [(425, 120)])
