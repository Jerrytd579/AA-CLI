"""Exercise Summer's handoff from a fading ballot or a stale result to the next match."""

import unittest
from unittest.mock import Mock, patch

from PIL import Image

from aa_cli.modes import summer
from aa_cli.navigation.results import advance_results
from aa_cli.vision.field import HudPending, MatchOver
from aa_cli.vision.reading import Reader, Word
from tests.support.events import EventDesktop, replay_row, screen, with_pearls
from tests.support.events import summer_summary as summary
from tests.support.files import FIXTURES, REPORTS, gameplay_image

SAVED = REPORTS / "route-repair" / "live"
LEVEL = "Summer Hunt"


class SummerRepeat(unittest.TestCase):
    def test_finish_after_a_replay_advances_the_new_summary_once(self):
        """The previous Next must not block the payout of the match we finish on."""
        payout = with_pearls(replay_row(), "+4,947")
        ui = EventDesktop(LEVEL, summary(), replay_row(), screen(vote="0/1"), payout)
        run = ui.run

        def finish():
            run.progress.finish_requested = True
            ui.current = run.frame = summary()
            raise MatchOver("Defeat")

        run.play_field = finish
        self.assertEqual(summer.farm(run), "Defeat")
        self.assertEqual(ui.presses, [(356, 395), (365, 120), (356, 395)])
        self.assertEqual(run.completed, 1)
        self.assertEqual(run.progress.pearls, 4947)
        self.assertLess(ui.time, 10)

    def test_target_reached_on_summary_cleans_up_and_never_replays(self):
        # A stale payout at launch must never count toward this match.
        previous = with_pearls(summary(), "+8888", beside_xp="+8888")
        final = with_pearls(summary(), "+5,001", beside_xp="+5001")
        ui = EventDesktop(LEVEL, previous, replay_row(), screen(vote="0/1"), replay_row(), pearls=5000)
        run = ui.run

        def finish():
            ui.current = run.frame = final
            raise MatchOver("Victory")

        run.play_field = finish
        self.assertEqual(summer.farm(run), "Victory")
        self.assertEqual(ui.presses, [(356, 395), (365, 120), (356, 395)])
        self.assertEqual(run.completed, 1)
        self.assertEqual(run.progress.pearls, 5001)
        self.assertTrue(run.task_complete)
        self.assertLess(ui.time, 10)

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
