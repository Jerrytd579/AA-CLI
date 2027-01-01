"""Exercise Summer's handoff from a fading ballot or a stale result to the next match."""

import unittest
from unittest.mock import Mock, patch

from PIL import Image

from aa_cli.modes import summer
from aa_cli.navigation.results import advance_results
from aa_cli.vision.field import HudPending, MatchOver
from aa_cli.vision.reading import Reader, Word
from tests.support.events import EventDesktop, screen
from tests.support.files import FIXTURES, REPORTS, gameplay_image

SAVED = REPORTS / "route-repair" / "live"
LEVEL = "Summer Hunt"


def summary(mode="Summer Hunt"):
    """Only the dark panel, green Next, and two labels from the 800 × 600 summary."""
    frame = screen(
        {
            (289, 377, 375, 414): "Next",
            (567, 125, 740, 164): "XP Progress",
            (220, 215, 423, 237): mode,
        }
    )
    frame.paste("black", (112, 180, 530, 427))
    frame.paste("lime", (268, 378, 373, 414))
    return frame


def replay_row(count="0/1", *, center=312):
    """Both result layouts use the same player counter below the buttons."""
    labels = {
        (184, 15, 619, 50): "Fiend City Summer Hunt",
        (263, 151, 539, 182): f"Waiting for Players: {count}",
        (246, 101, 377, 139) if center == 312 else (349, 101, 450, 139): "Replay",
    }
    frame = screen(labels)
    for offset, color in ((-176, "lime"), (0, "yellow"), (176, "cyan")):
        frame.paste(color, (center + offset - 84, 98, center + offset + 84, 142))
    return frame


class SummerRepeat(unittest.TestCase):
    def test_defeat_retries_next_then_only_solo_replay_in_both_layouts(self):
        for x in (312, 400):
            with self.subTest(center=x):
                ui = EventDesktop(LEVEL, summary(), summary(), replay_row(center=x), screen(vote="0/1"))
                run = ui.run
                run.play_field = Mock(return_value="opening")
                with patch.object(summer, "enter") as enter:
                    self.assertEqual(summer.farm(run), "opening")
                self.assertTrue(run.prestart)
                enter.assert_not_called()
                self.assertEqual(run.completed, 0)
                self.assertEqual(ui.presses, [(356, 395), (284, 395), (x + 53, 120)])

    def test_summary_cannot_replay_in_once_or_identify_another_mode(self):
        ui = EventDesktop(LEVEL, summary(), mode="play")
        self.assertIn("results open", summer.farm(ui.run))
        self.assertFalse(summer.finished(summary("Challenge"), ui.run.reader))
        self.assertFalse(summer.finished(screen(wave=6), ui.run.reader))
        self.assertFalse(ui.presses)

    def test_ignore_replay_behind_defeat_and_old_wave_after_replay(self):
        sheet = summary()
        row = replay_row()
        sheet.paste(row.crop((0, 98, 800, 142)), (0, 98))
        sheet.info["labels"].update(row.info["labels"])
        old = screen(wave=48)
        ui = EventDesktop(LEVEL, sheet, row, old)
        run = ui.run
        run.play_field = Mock(return_value="opening")

        def transfer(seconds):
            # Keep Wave 48 on screen for one read after the Replay click.
            ui.advance(seconds)
            if ui.current is old and seconds < 1:
                ui.current = screen(vote="0/1")

        run.wait = transfer
        self.assertEqual(summer.farm(run), "opening")
        self.assertTrue(run.prestart)
        self.assertEqual(ui.presses, [(356, 395), (365, 120)])

    def test_pending_next_is_rechecked_without_clicking_into_rewards(self):
        ui = EventDesktop(LEVEL, summary())
        with patch("aa_cli.navigation.results.claim_items") as claim:
            self.assertTrue(advance_results(ui.run, ui.current))
            self.assertFalse(ui.run.result_advanced)
            self.assertEqual(len(ui.presses), 3)
            claim.assert_not_called()
            ui.hover.append(replay_row())
            self.assertTrue(advance_results(ui.run, ui.current))
            self.assertEqual(len(ui.presses), 3)
            claim.assert_not_called()

    def test_hover_requires_same_solo_button_and_count(self):
        for changed in (replay_row("0/2"), replay_row(center=400), screen(wave=9)):
            ui = EventDesktop(LEVEL, replay_row())
            ui.hover.append(changed)
            run = ui.run

            def stop_after_changed_screen(seconds):
                raise InterruptedError("hover changed")

            run.wait = stop_after_changed_screen
            with self.assertRaisesRegex(InterruptedError, "hover changed"):
                summer.farm(run)
            self.assertFalse(ui.hover)
            self.assertFalse(ui.presses)
            self.assertFalse(run.solo)

    def test_mvp_caption_can_tint_the_bottom_edge_but_needs_a_real_countdown(self):
        frame = screen({(263, 449, 537, 484): "Vote ends in 15s"})
        frame.paste("black", (184, 441, 616, 443))
        frame.paste((34, 166, 240), (184, 443, 616, 448))
        frame.paste((51, 50, 35), (184, 448, 616, 451))
        ui = EventDesktop(LEVEL, frame)
        self.assertTrue(summer.prompt(frame, ui.run.reader))
        self.assertFalse(summer.settled(frame))
        frame.paste("black", (184, 443, 616, 448))
        self.assertFalse(summer.prompt(frame, ui.run.reader))

    def test_heading_without_cards_defers_to_a_result_on_the_next_read(self):
        words = [Word("Choose", 0.46, 0.27), Word("a card...", 0.54, 0.27)]
        ui = EventDesktop(LEVEL, screen(words=words))
        ui.run.phase = "abilities"
        ui.run.visual_mode = True
        ui.run.entering = False
        ui.capture = Mock(side_effect=[ui.current, summary()])
        with self.assertRaises(MatchOver):
            ui.run.read()
        self.assertEqual(ui.capture.call_count, 2)
        self.assertFalse(ui.presses)

    def test_enlarged_placement_read_does_not_treat_a_card_as_a_fatal_menu(self):
        ui = EventDesktop(LEVEL, screen())
        ui.run.visual_mode = True
        ui.run.frame = ui.capture()
        ui.run.phase = "placing"
        with patch(
            "aa_cli.gameplay.observation.region_words", return_value=[Word("Choose a card", 0.5, 0.27)]
        ):
            with self.assertRaisesRegex(HudPending, "Summer vote opening"):
                ui.run.detail_feedback()
        self.assertFalse(ui.presses)

    @unittest.skipUnless((SAVED / "summer-fade.png").exists(), "Private wave 41 vote absent")
    def test_otherworldly_plane_mvp_fade(self):
        with Image.open(SAVED / "summer-fade.png") as frame:
            self.assertTrue(summer.prompt(frame, Reader()))
            self.assertFalse(summer.settled(frame))

    @unittest.skipUnless((SAVED / "summer-next-vote.png").exists(), "Private replay opening absent")
    def test_recorded_defeat_to_next_summer_vote(self):
        frames = []
        for path in (
            FIXTURES / "ceo-defeat.png",
            FIXTURES / "summer-results.png",
            SAVED / "summer-next-vote.png",
        ):
            with gameplay_image(path) as frame:
                frames.append(frame.convert("RGB"))
        ui = EventDesktop(LEVEL, *frames)
        ui.run.reader = Reader()
        ui.run.play_field = Mock(return_value="opening")
        self.assertEqual(summer.farm(ui.run), "opening")
        self.assertTrue(ui.run.prestart)
        self.assertEqual(ui.presses, [(356, 395), (365, 120)])
