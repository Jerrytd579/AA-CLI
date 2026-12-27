"""Repeat safeguards and captured-screen regressions."""

from queue import Queue
from unittest import TestCase
from unittest.mock import Mock, patch

from aa_cli.gameplay import direct
from aa_cli.modes import misty, stadium
from aa_cli.modes.dungeon import keys as dungeon_keys
from aa_cli.modes.dungeon import run as dungeon
from aa_cli.vision.reading import Reader, Word
from tests.support.files import FIXTURES, REPORTS, gameplay_image


class RepeatRecovery(TestCase):
    def test_reconnect_preserves_keys(self):
        from aa_cli.gameplay.errors import LobbyReturn

        run = Mock(
            mode="repeat",
            completed=0,
            frame=None,
            recording=None,
            lobby_retries=0,
            dungeon_keys_used=1,
            dungeon_resume_only=False,
        )
        run.play_field.side_effect = LobbyReturn("reconnected")
        with patch.object(dungeon, "enter_room", side_effect=[None, "complete"]):
            dungeon.farm(run)
        self.assertTrue(run.dungeon_resume_only)
        self.assertEqual(run.dungeon_keys_used, 1)
        run.reset_match.assert_called_once()

    def test_unresolved_audit_revisits_without_recursion(self):
        run = Mock()
        tower = Mock(maxed=True, max_probe=(0, 0))
        run.manager.towers = [tower]
        with patch.object(
            direct, "direct_cycle", side_effect=[direct.RECHECK, direct.RECHECK, "done"]
        ) as visit:
            self.assertEqual(direct.manage(run), "done")
        self.assertEqual([c.kwargs["audit_done"] for c in visit.call_args_list], [False, True, True])
        self.assertFalse(tower.maxed)
        self.assertIsNone(tower.max_probe)

    def test_incomplete_audit_hands_control_back_to_manager(self):
        from aa_cli.gameplay.squad import Tower, Unit

        tower = Tower(1, (0.4, 0.5), maxed=True)
        run = Mock(
            units={1: Unit("Zombie")},
            visual_mode=True,
            placement_retries={},
            card_counts={1: (1, 1)},
            placed={1: 1},
            reported_limits={},
            capped=set(),
        )
        run.manager.towers = [tower]
        with (
            patch.object(direct, "close_selected"),
            patch("aa_cli.gameplay.audit.verify", return_value=False),
        ):
            self.assertIs(direct.direct_cycle(run, audit_done=False), direct.RECHECK)
        # The caller owns clearing all flags together before its next pass.
        self.assertTrue(tower.maxed)

    def test_two_free_key_rows(self):
        labels = [Word("Quests", 0.5, 0.2)]
        for y in (0.65, 0.45):
            labels.extend([Word("Dungeon Key", 0.35, y), Word("Claim", 0.7, y)])
        self.assertEqual(dungeon_keys.claim(labels), (0.7, 0.45))
        self.assertEqual(dungeon_keys.claim(labels + [Word("Buy", 0.55, 0.45)]), (0.7, 0.65))

    def test_timed_repeat_stops_once(self):
        from aa_cli.gui.app import Companion

        app = Mock(events=Queue(), was_live=True, started=10, stop_at=70, dock=None)
        app.shell.live.active = True
        with patch("aa_cli.gui.app.time.monotonic", side_effect=[69, 70, 71]):
            Companion.refresh(app)
            app.stop.assert_not_called()
            Companion.refresh(app)
            Companion.refresh(app)
        app.stop.assert_called_once()

    def test_captured_active_maps(self):
        reader = Reader()
        for filename, fn in (("misty-field", misty.enter), ("stad-wave11", stadium.wait_vote)):
            image = REPORTS / (filename + ".png")
            if not image.exists():
                self.skipTest("Local stage captures unavailable")
            with gameplay_image(image) as f:
                run = Mock(reader=reader, level="Misty Village Day Stage")
                run.desktop.capture.side_effect = [f] * 3
                fn(run)
                self.assertIs(run.prestart, False)
                run.desktop.confirmed_click.assert_not_called()

    def test_summon_yields_to_support_or_retries_once(self):
        from aa_cli.gameplay.squad import Tower, Unit

        for busy in [True, False]:
            run = Mock(units={3: Unit("Shadow Sorcerer (Ritual)")})
            run.manager.schedule.upcoming.return_value = busy
            tower = Tower(3, (0.4, 0.5))
            with (
                patch.object(direct, "select_panel") as select,
                patch.object(direct, "close_selected"),
                patch.object(direct, "read_identity", return_value="Abyssal Eel"),
            ):
                direct.upgrade(run, tower)
            self.assertEqual(select.call_count, 1 if busy else 2)
            self.assertFalse(tower.maxed)
            run.desktop.confirmed_click.assert_not_called()

    def test_post_boss_uses_lobby_button_without_returning_to_lobby(self):
        from types import SimpleNamespace

        root = FIXTURES
        reader = Reader()

        def load(name):
            with gameplay_image(root / f"repeat-{name}.png") as image:
                return image.copy()

        empty, finish, entry, lobby = map(load, ("empty", "finish", "entry", "lobby"))
        expected = ("startdungeon", (0.5, 386 / 600))
        self.assertEqual(dungeon.entry_menu(lobby, reader), expected)
        self.assertEqual(dungeon.entry_menu(entry, reader), expected)

        class NextBoard(Exception):
            pass

        for limit in (1, 2):
            run = SimpleNamespace(
                mode="repeat",
                reader=reader,
                desktop=Mock(),
                clock=lambda: 1,
                wait=Mock(),
                note=Mock(),
                dungeon_keys_used=1,
                key_limit=limit,
                dungeon_clears=0,
                chest_counts=None,
            )
            frames = iter([empty, finish, finish, entry, entry])
            pressed = []

            def capture():
                nonlocal frame
                frame = next(frames, None)
                if frame is None:
                    raise NextBoard
                return frame

            frame = None

            def click(point, check):
                self.assertTrue(check(frame))
                pressed.append(point)
                return True

            run.desktop.capture.side_effect = capture
            run.desktop.confirmed_click.side_effect = click
            if limit == 1:
                self.assertEqual(dungeon.enter_room(run, True), "complete")
            else:
                with self.assertRaises(NextBoard):
                    dungeon.enter_room(run, True)
            self.assertEqual(
                pressed, [(553 / 800, 407 / 600), (0.4, 344 / 600)] + [expected[1]] * (limit - 1)
            )
            self.assertEqual(run.dungeon_clears, 1)
            self.assertEqual(run.dungeon_keys_used, limit)
