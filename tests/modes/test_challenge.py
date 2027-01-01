"""Check how Challenges enter the stage and return to the lobby for another run."""

import unittest
from unittest.mock import Mock, patch

from aa_cli.modes.challenge import action, challenges, enter, room_action, walk_from_pad
from aa_cli.vision.field import MatchOver
from aa_cli.vision.reading import Word
from aa_cli.vision.results import lobby_button


class Challenges(unittest.TestCase):
    def setUp(self):
        self.now = 75
        self.run = Mock(mode="repeat", completed=0)
        self.run.clock.side_effect = lambda: self.now
        self.run.wait.side_effect = self.advance
        self.run.play_field.side_effect = MatchOver("Victory")
        self.enter = self.mock("enter")
        self.enter.side_effect = [self.now, InterruptedError("F8")]
        self.back = self.mock("return_lobby")
        self.mock("lobby_icons").return_value = True

    def mock(self, name):
        p = patch("aa_cli.modes.challenge." + name)
        self.addCleanup(p.stop)
        return p.start()

    def advance(self, seconds):
        self.now += seconds

    def test_once(self):
        self.run.mode = "play"
        self.assertEqual(challenges(self.run), "Victory")
        self.back.assert_called_once()
        self.run.wait.assert_not_called()

    def test_lost_camera_still_returns_and_reenters(self):
        from aa_cli.gameplay.errors import CameraMismatch

        self.run.play_field.side_effect = CameraMismatch()
        self.mock("await_result").side_effect = MatchOver("Victory")
        with self.assertRaises(InterruptedError):
            challenges(self.run)
        self.back.assert_called_once()
        self.assertEqual(self.enter.call_count, 2)

    def test_pad_walk(self):
        walk_from_pad(self.run, 0.474375)
        self.run.desktop.orbit.assert_not_called()
        self.run.desktop.walk.assert_called_once_with("W", 2.85)

    def test_outer_sign_uses_one_interruptible_diagonal(self):
        """Both observed landing positions missed the door with the old sidestep."""
        with patch("aa_cli.modes.challenge.walk_approach") as approach:
            for x, keys in ((0.153125, "AW"), (0.208125, "AW"), (0.83, "DW")):
                with self.subTest(x=x):
                    walk_from_pad(self.run, x)
                    approach.assert_called_once_with(self.run, [(keys, 3.45)], 0, self.run.frame)
                    approach.reset_mock()
        self.run.desktop.walk.assert_not_called()
        self.run.desktop.orbit.assert_not_called()

    def test_nearby_door_keeps_the_short_alignment(self):
        """A verified Daily sign can only use the near, straight approach."""
        from unittest.mock import call

        walk_from_pad(self.run, 0.6)
        first, second = self.run.desktop.walk.call_args_list
        self.assertEqual(first.args[0], "D")
        self.assertAlmostEqual(first.args[1], 0.36)
        self.assertEqual(second, call("W", 2.85))

    def test_teleport_tiles_cannot_supply_the_first_direction(self):
        """The first picture has the Act title but still hides the lobby controls."""
        partial, ready = object(), object()
        self.mock("travel_area")
        self.mock("capture").side_effect = [partial, ready]
        self.mock("blackout").return_value = False
        self.mock("ballot").return_value = None
        self.mock("room_action").return_value = None
        self.mock("lobby_icons").side_effect = lambda frame: frame is ready
        words = self.mock("region_words")
        words.return_value = [Word("Act 1", 0.153, 0.30)]
        walk = self.mock("walk_approach")
        walk.side_effect = InterruptedError("stopped at the door")
        with self.assertRaisesRegex(InterruptedError, "stopped at the door"):
            enter(self.run)
        words.assert_called_once_with(ready, self.run.reader, (0, 96, 800, 228))
        self.run.reader.assert_not_called()
        walk.assert_called_once_with(self.run, [("AW", 3.45)], 0, ready)

    def test_repeat_immediately_after_return(self):
        self.back.side_effect = lambda run: self.advance(420)
        with self.assertRaises(InterruptedError):
            challenges(self.run)
        self.assertEqual(self.now, 495)
        self.run.wait.assert_not_called()
        self.run.reset_match.assert_called_once()
        self.assertEqual(self.enter.call_count, 2)

    def test_overrun(self):
        self.back.side_effect = lambda run: self.advance(1900)
        with self.assertRaises(InterruptedError):
            challenges(self.run)
        self.run.wait.assert_not_called()
        self.assertEqual(self.enter.call_count, 2)

    def test_cancel_during_return(self):
        self.back.side_effect = InterruptedError("F8")
        with self.assertRaises(InterruptedError):
            challenges(self.run)
        self.enter.assert_called_once()
        self.run.desktop.jump.assert_not_called()

    def test_controls(self):
        self.assertEqual(
            action(
                [
                    Word("Time Until Daily Rewards", 0.9, 0.1),
                    Word("Walled City", 0.3, 0.22),
                    Word("Act 3", 0.31, 0.3),
                ]
            ),
            ("approach", (0.31, 0.3)),
        )
        start = Word("Start", 0.5, 0.7)
        self.assertIsNone(action([Word("Daily Challenge", 0.5, 0.2), start]))
        self.assertIsNone(action([Word("Play Here", 0.5, 0.4), Word("Act 3", 0.4, 0.2)]))
        reader = Mock()
        reader.line.side_effect = ["Play Here", "", "Start", "Cancel"]
        self.assertEqual(room_action(None, reader)[0], "playhere")
        self.assertEqual(room_action(None, reader)[0], "start")
        self.assertIsNone(lobby_button([Word("Replay", 0.5, 0.2)]))
        self.assertEqual(lobby_button([Word("Return to Lobby", 0.3, 0.2)]), (0.3, 0.2))
