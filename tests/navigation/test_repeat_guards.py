"""Avoid repeating actions when a summary changes between recognition and the click."""

import unittest
from threading import Event
from types import SimpleNamespace
from unittest.mock import Mock, patch

from PIL import Image

from aa_cli.gameplay.live import Run
from aa_cli.modes.wave_goal import check_goal
from aa_cli.navigation.party import solo_replay
from aa_cli.navigation.results import advance_results, claim_items, replay_match
from aa_cli.vision.field import MatchOver
from aa_cli.vision.reading import Reader, Word
from aa_cli.vision.results import replay_colors
from tests.support.events import EventDesktop, EventReader, replay_row, screen
from tests.support.files import REPORTS, gameplay_image


class RepeatGuards(unittest.TestCase):
    def test_solo_replay_reads_a_separate_counter_over_bright_effects(self):
        for count in ("0/1", "0/2", "1/1", "01", "O/1", "0/10", "", "0/1-"):
            with self.subTest(count=count):
                frame = replay_row("0/1-", center=400)
                frame.info["labels"].update(
                    {
                        (252, 148, 550, 185): "Waiting for Players: O/1-",
                        (263, 151, 493, 182): "Waiting for Players:",
                        (490, 151, 536, 178): count,
                    }
                )
                self.assertEqual(solo_replay(frame, EventReader()), count == "0/1")
                frame.info["labels"][(263, 151, 493, 182)] = "Another count"
                self.assertFalse(solo_replay(frame, EventReader()))
        other = replay_row("0/2", center=400)
        other.info["labels"].update(
            {(263, 151, 493, 182): "Waiting for Players:", (490, 151, 536, 178): "0/1"}
        )
        self.assertFalse(solo_replay(other, EventReader()))

    def test_infinite_waits_for_solo_counter_and_never_resubmits_a_counted_vote(self):
        def row(count):
            return replay_row(count, center=400, title="Walled City Infinite Mode")

        loading, ready, pending = row(""), row("0/1"), row("1/1")
        ui = EventDesktop("Walled City Infinite", loading, pending, solo=True)
        ui.run.phase = "replay"

        def after_wait(seconds):
            # First only the buttons are present. After our replay, the
            # old row can remain for another read with our vote at 1/1.
            ui.advance(seconds)
            if ui.current is loading:
                ui.current = ready
            elif ui.current is pending and seconds < 1:
                ui.current = screen(vote="0/1")

        ui.run.wait = after_wait
        replay_match(ui.run)
        self.assertTrue(ui.run.prestart)
        self.assertEqual(ui.presses, [(456, 120)])

    def test_solo_rechecks_the_counter_after_hover(self):
        ui = EventDesktop("Walled City Infinite", replay_row(center=400), solo=True)
        ui.hover.append(replay_row("0/2", center=400))
        ui.run.phase = "replay"
        with self.assertRaisesRegex(ValueError, "0/2"):
            replay_match(ui.run)
        self.assertFalse(ui.presses)
        self.assertFalse(ui.hover)

    def test_infinite_never_clicks_an_unreadable_count_or_waits_forever(self):
        ui = EventDesktop("Walled City Infinite", replay_row("O/1", center=400), solo=True)
        ui.run.phase = "replay"
        # Jump to the deadline after two reads, without delaying the test.
        with (
            patch("aa_cli.navigation.results.time") as timer,
            self.assertRaisesRegex(ValueError, "verified 0/1"),
        ):
            timer.monotonic.side_effect = (0, 0, 1, 121)
            replay_match(ui.run)
        self.assertFalse(ui.presses)
        self.assertGreaterEqual(ui.reads, 2)

    @unittest.skipUnless(
        (REPORTS / "infinite-0933" / "wave59.png").is_file()
        and (REPORTS / "infinite-0933" / "walled-opening.png").is_file(),
        "Private Walled City result or solo vote missing",
    )
    def test_saved_walled_city_defeat_replays_once(self):
        """Pair the wave 59 result with an earlier Walled City solo opening."""
        with gameplay_image(REPORTS / "infinite-0933" / "wave59.png") as f:
            result = f.convert("RGB")
        with gameplay_image(REPORTS / "infinite-0933" / "walled-opening.png") as f:
            opening = f.convert("RGB")
        reader = Reader()
        for resumed in (False, True):
            with self.subTest(resumed=resumed):
                first = result if resumed else opening
                ui = EventDesktop("Walled City Infinite", first, opening, solo=True)
                run = ui.run

                def field():
                    """Skip combat but use the worker's real result and replay transitions."""
                    run.confirm_solo_opening()
                    if not resumed and not run.completed:
                        run.phase = "upgrades"
                        ui.current = run.frame = result
                        raise MatchOver("Defeat")

                run.play_field = field
                run.run(offline=ui, reader=reader)
                self.assertEqual(ui.presses, [(456, 120)])
                self.assertEqual(run.completed, 0 if resumed else 1)
                self.assertTrue(run.prestart)

    def test_summary_changes_between_detection_and_click(self):
        summary, changed = object(), object()
        run = Mock(result_advanced=False)
        run.desktop.confirmed_click.side_effect = lambda point, verify: verify(changed)
        with (
            patch("aa_cli.navigation.results.result_sheet", side_effect=lambda f, r: f is summary),
            patch("aa_cli.navigation.results.next_label", return_value=True),
            patch("aa_cli.navigation.results.claim_items") as claim,
        ):
            self.assertTrue(advance_results(run, summary))
            self.assertFalse(run.result_advanced)
            claim.assert_not_called()
            self.assertFalse(advance_results(run, changed))
            run.desktop.confirmed_click.assert_called_once()

    def test_next_and_claim_happen_only_once_per_summary(self):
        run = Mock(result_advanced=False)
        run.desktop.confirmed_click.side_effect = lambda point, verify: verify(run.frame)
        with (
            patch("aa_cli.navigation.results.result_sheet", return_value="Victory"),
            patch("aa_cli.navigation.results.next_label", side_effect=[False, True, True]),
            patch("aa_cli.navigation.results.claim_items") as claim,
        ):
            self.assertTrue(advance_results(run, run.frame))
            run.desktop.confirmed_click.assert_not_called()
            self.assertTrue(advance_results(run, run.frame))
            self.assertTrue(advance_results(run, run.frame))
            self.assertTrue(run.result_advanced)
            claim.assert_called_once_with(run)
            run.desktop.confirmed_click.assert_called_once()

    def test_blue_map_does_not_count_as_lobby(self):
        from aa_cli.vision.signals import confirmed_lobby

        frame = Image.new("RGB", (800, 600), "cyan")
        reader = Mock()
        reader.line.return_value = ""
        self.assertFalse(confirmed_lobby(frame, reader))
        reader.line.return_value = "Areas"
        self.assertTrue(confirmed_lobby(frame, reader))

    def test_claim_stops_even_if_buttons_appear_during_hover(self):
        drop = Image.new("RGB", (800, 600), "white")
        buttons = drop.copy()
        for x, color in ((160, (0, 255, 0)), (340, (255, 255, 0)), (510, (0, 255, 255))):
            buttons.putpixel((x, 107), color)
        run = Mock(reader=SimpleNamespace(line=lambda *args: ""))
        run.desktop.capture.side_effect = [drop, drop, buttons]
        fresh = iter([drop, buttons])
        decisions = []

        def confirm(point, verify):
            decisions.append(verify(next(fresh)))
            return decisions[-1]

        run.desktop.confirmed_click.side_effect = confirm
        claim_items(run)
        self.assertEqual(decisions, [True, False])
        run.desktop.click.assert_not_called()

    def test_single_run_clears_multiple_drops_then_stops(self):
        frame = Image.new("RGB", (800, 600))

        class Reader:
            def line(self, image, box, score):
                return "(Click anywhere to continue)" if image.getpixel((0, 0))[0] else ""

        run = SimpleNamespace(
            mode="play", frame=frame, reader=Reader(), desktop=Mock(), note=Mock(), wait=Mock()
        )
        drops = iter((1, 2, 0))

        def read():
            frame.putpixel((0, 0), (next(drops), 0, 0))
            return [Word("Replay", 0.5, 0.2)]

        run.read = read
        run.desktop.confirmed_click.side_effect = lambda point, verify: verify(frame)
        replay_match(run)
        self.assertEqual(run.desktop.confirmed_click.call_count, 2)
        run.desktop.click.assert_not_called()

    def test_goal_requires_completed_wave_and_two_matching_reads(self):
        run = SimpleNamespace(
            wave_goal=None,
            frame=object(),
            reader=None,
            preview_base=None,
            clock=lambda: 10,
            goal_next=0,
            goal_attempts=0,
            loss_sent=False,
            wait=Mock(),
            desktop=Mock(),
        )
        obs = SimpleNamespace(panel=False, feedback=False, placement_hint=False)
        with (
            patch("aa_cli.modes.wave_goal.vote", return_value=True) as vote,
            patch("aa_cli.modes.wave_goal.gear_visible", return_value=True),
            patch("aa_cli.modes.wave_goal.wave", side_effect=[50, 51, 50, 51, 51]),
        ):
            self.assertFalse(check_goal(run, obs))
            run.wave_goal = 50
            self.assertFalse(check_goal(run, obs))
            run.goal_next = 0
            self.assertFalse(check_goal(run, obs))
            vote.assert_not_called()
            run.goal_next = 0
            self.assertTrue(check_goal(run, obs))
            vote.assert_called_once()

    def test_rejoin_at_verified_start(self):
        run = SimpleNamespace(frame=Image.new("RGB", (800, 600)), read=lambda: [], prestart=False)
        run.mode = "repeat"
        run.reader = type("Reader", (), {"line": Mock(return_value="")})()
        with (
            patch("aa_cli.navigation.results.pair", return_value=(350, 105)),
            patch("aa_cli.navigation.results.ballot", return_value=("start", None)),
        ):
            replay_match(run)
        self.assertTrue(run.prestart)

    def test_yellow_alone_cannot_confirm_hover(self):
        frame = Image.new("RGB", (800, 600), "yellow")
        self.assertFalse(replay_colors(frame))
        frame.putpixel((160, 107), (50, 255, 0))
        frame.putpixel((510, 107), (0, 255, 255))
        self.assertTrue(replay_colors(frame))

    def test_repeat_jump_waits_for_clear_input(self):
        run = Run(None, "Virtual Dungeon (Legend) Act 1", Event(), "repeat")
        run.desktop = Mock()
        run.wait = Mock()
        run.phase = "abilities"
        run.deployed = Mock(return_value=True)
        run.control.stall_limit = 720
        run.clock = Mock(return_value=605)
        obs = SimpleNamespace(panel=False, placement_hint=False, feedback=False)
        run.manager.schedule.upcoming = Mock(return_value=True)
        self.assertFalse(run.jump_due(obs))
        run.manager.schedule.upcoming.return_value = False
        self.assertFalse(run.jump_due(obs))
        run.clock.return_value += 600
        self.assertTrue(run.jump_due(obs))
        self.assertFalse(run.jump_due(obs))
        run.desktop.jump.assert_called_once()
        run.wait.assert_called_once_with(1.5)
