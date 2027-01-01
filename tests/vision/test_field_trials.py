"""Recheck visual decisions against local matches and the history written after them."""

from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase, skipUnless

from PIL import Image

from aa_cli.storage.history import recent, save_match
from aa_cli.vision.board import detect_board
from aa_cli.vision.pose import stable_offset
from tests.support.files import REPORTS


class FieldOffsets(TestCase):
    def test_one_pixel_jitter_requires_a_third_independent_capture(self):
        history = []
        opening, first, second = object(), object(), object()
        self.assertFalse(stable_offset(history, opening, first, (12, -3)))
        self.assertFalse(stable_offset(history, opening, first, (12, -3)))
        self.assertFalse(stable_offset(history, opening, second, (13, -4)))
        self.assertFalse(stable_offset(history, opening, first, (12, -3)))
        self.assertTrue(stable_offset(history, opening, object(), (12, -3)))
        self.assertEqual(len(history), 2)

    def test_drift_zero_and_separate_reference_images_cannot_vote_together(self):
        opening, backup = object(), object()
        for values in (
            [(12, 0), (13, 0), (14, 0)],
            [(0, 0), (1, 0), (0, 0)],
            [(12, 0), (14, 0), (12, 0)],
            [(12, 0), None, (12, 0)],
        ):
            history = []
            for delta in values:
                self.assertFalse(stable_offset(history, opening, object(), delta))
        self.assertFalse(stable_offset(history, backup, object(), (12, 0)))
        self.assertTrue(stable_offset(history, backup, object(), (12, 0)))


class LiveEvidence(TestCase):
    def test_session_history(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            run = SimpleNamespace(
                level="Sand Village Infinite",
                settings=SimpleNamespace(root=root),
                manager=SimpleNamespace(towers=[SimpleNamespace(maxed=True, slot=1)]),
                clock=lambda: 120,
                match_started=10,
                camera_recoveries=0,
                placed={1: 1},
                attempts={1: 2},
                path_info={"source": "Opening arrows"},
            )
            save_match(run, "Victory")
            self.assertIn("Max by slot 1=1/1", recent(root))
            self.assertIn("Max 1/1", recent(root))
            self.assertIn("1 placed in 2 attempts", recent(root))

    def route(self, name):
        base = REPORTS / ("trial-" + name)
        frame = Image.open(str(base) + ".png").convert("RGB")
        arrows = [Image.open(str(base) + str(i) + ".jpg").convert("RGB") for i in range(8)]
        report = {}
        sites, _, lane, (w, h) = detect_board([frame, frame], arrows=arrows, report=report)
        self.assertGreaterEqual(len(sites), 4)
        self.assertTrue(report["source"].startswith("Opening arrows"))
        return [(round(x * 800), round(y * 600)) for x, y in sites[:4]]

    @skipUnless((REPORTS / "trial-Snowy-Town7.jpg").exists(), "Local Snowy Town trial")
    def test_short_right_hand_lane(self):
        self.assertTrue(all(x > 550 and 145 < y < 253 for x, y in self.route("Snowy-Town")))

    @skipUnless((REPORTS / "trial-Sand-Village7.jpg").exists(), "Local Sand Village trial")
    def test_bright_glow_around_arrows(self):
        self.assertTrue(
            all(x > 360 and 300 < y < 446 and abs(y - 396) > 15 for x, y in self.route("Sand-Village"))
        )

    def test_reconnect_requires_both_controls_and_heading(self):
        from aa_cli.gameplay.recovery import reconnect_target
        from aa_cli.vision.reading import Word

        words = [Word("Disconnected", 0.5, 0.35), Word("Leave", 0.38, 0.64), Word("Reconnect", 0.62, 0.64)]
        self.assertEqual(reconnect_target(words), (0.62, 0.64))
        for i in range(3):
            self.assertIsNone(reconnect_target(words[:i] + words[i + 1 :]))
        self.assertIsNone(reconnect_target(words + [words[-1]]))

    def test_portal_strip_matches_replay_labels(self):
        from aa_cli.vision.results import portal_strip

        frame = Image.new("RGB", (800, 600), "yellow")
        for label in ("Pick Next Portal", "Pick Another Portal", "Select Another Portal"):
            reader = SimpleNamespace(line=lambda *args: label)
            self.assertEqual(portal_strip(frame, reader)[0], "pick")
        self.assertIsNone(portal_strip(frame, SimpleNamespace(line=lambda *args: "Replay")))

    def test_special_area_labels(self):
        from aa_cli.navigation.journey import SPECIAL_AREAS
        from aa_cli.navigation.selector import Target

        self.assertEqual(SPECIAL_AREAS[Target.parse("Infinity Castle").mode], "Infinity Mansion")
        self.assertEqual(SPECIAL_AREAS[Target.parse("Sand Village (Raid) Act 2").mode], "Raids")
        self.assertNotIn(Target.parse("Sand Village Infinite").mode, SPECIAL_AREAS)

    @skipUnless((REPORTS / "green-preview.png").exists(), "Local Planet Greenie trial")
    def test_preview_road_rejects_stairs(self):
        from aa_cli.vision.board import preview_road

        base, preview = [
            Image.open(REPORTS / ("green-" + name + ".png")).convert("RGB")
            for name in ("before", "preview")
        ]
        sites, _, lane, _ = preview_road(base, preview)
        self.assertTrue(lane)
        self.assertTrue(all(x < 0.55 for x, _ in sites[:4]))
        self.assertIsNone(preview_road(base, base))

    def test_solo_count_refuses_other_party_sizes(self):
        from aa_cli.navigation.party import solo_replay

        for count in ("0/2", "1/1", "0/4", ""):
            self.assertFalse(
                solo_replay(None, SimpleNamespace(line=lambda *args: "Waiting for Players: " + count))
            )

    @skipUnless((REPORTS / "replay-settings.png").exists(), "Local replay overlay")
    def test_replay_over_settings(self):
        from aa_cli.navigation.party import solo_replay
        from aa_cli.vision.reading import Reader

        self.assertTrue(solo_replay(Image.open(REPORTS / "replay-settings.png"), Reader()))

    @skipUnless(
        all(
            (REPORTS / ("mansion-" + part + ".png")).exists()
            for part in ("menu", "stage", "play", "open", "result")
        ),
        "Local Mansion trial",
    )
    def test_mansion_transitions(self):
        from aa_cli.modes import mansion
        from aa_cli.navigation.party import play_here_visible
        from aa_cli.vision.reading import Reader

        reader = Reader()
        checks = (mansion.dialogue, mansion.room, play_here_visible, mansion.friends, mansion.result)
        for i, part in enumerate(("menu", "stage", "play", "open", "result")):
            frame = Image.open(REPORTS / ("mansion-" + part + ".png")).convert("RGB")
            self.assertTrue(checks[i](frame, reader), part)
            if part != "result":
                self.assertFalse(mansion.result(frame, reader))
            if part != "open":
                self.assertFalse(mansion.friends(frame, reader))

    @skipUnless(
        (REPORTS / "raid-act.png").exists() and (REPORTS / "raid-detail.png").exists(), "Local Raid trial"
    )
    def test_raid_row_highlight(self):
        from aa_cli.modes.raids import act_rows, selected

        for name, expected in (("raid-act", 1), ("raid-detail", 5)):
            f = Image.open(REPORTS / (name + ".png")).convert("RGB")
            rows = act_rows(f)
            self.assertEqual(len(rows), 5)
            self.assertEqual([i for i, y in enumerate(rows, 1) if selected(f, y)], [expected])

    @skipUnless((REPORTS / "Raids0.png").exists(), "Local Raid landing")
    def test_raid_landing(self):
        from aa_cli.modes.raids import alignment

        self.assertEqual(alignment(Image.open(REPORTS / "Raids0.png")), 0)
        self.assertIsNone(alignment(Image.new("RGB", (800, 600), "red")))

    def test_mansion_canonical_command(self):
        from aa_cli.config.levels import run_catalog

        self.assertEqual(
            [cmd for cmd, name in run_catalog([]).items() if name == "Infinity Castle"], ["mansion"]
        )

    def test_cluster_avoids_isolated_first_buff(self):
        from aa_cli.gameplay.commander import cluster_options

        group = [(0.5, 0.5), (0.54, 0.5), (0.5, 0.56), (0.54, 0.56)]
        self.assertEqual(cluster_options([(0.2, 0.3)] + group, 3), group)
        self.assertEqual(cluster_options(group[:2], 3), group[:2])

    @skipUnless((REPORTS / "open4.png").exists(), "Room 4 confirmation")
    def test_mansion_room_four_confirmation(self):
        from aa_cli.modes.mansion import friends
        from aa_cli.vision.reading import Reader

        self.assertTrue(friends(Image.open(REPORTS / "open4.png"), Reader()))

    def test_distributed_hill_candidates(self):
        from PIL import ImageDraw

        from aa_cli.vision.preview import highlighted_sites

        base = Image.new("RGB", (800, 600), "black")
        selected = base.copy()
        draw = ImageDraw.Draw(selected)
        draw.rectangle((150, 170, 360, 398), fill="lime")
        draw.rectangle((543, 313, 575, 345), fill="lime")
        pads = highlighted_sites(base, selected)
        self.assertTrue(any(x * 800 > 535 for x, y in pads))
        self.assertLessEqual(len(pads), 18)

    def test_keyboard_only_mansion(self):
        from unittest.mock import Mock, patch

        from aa_cli.modes.mansion import walk_to_nakimo

        run = Mock()
        with (
            patch("aa_cli.navigation.lobby.travel_area"),
            patch("aa_cli.vision.signals.confirmed_lobby", return_value=True),
            patch("aa_cli.modes.mansion.entry_frame", return_value=run.frame),
            patch("aa_cli.modes.mansion.room", return_value=6),
        ):
            walk_to_nakimo(run)
        run.desktop.walk.assert_called_once()
        walk = run.desktop.walk.call_args
        self.assertEqual(walk.args, ("AW", 3.54))
        self.assertEqual(walk.kwargs["lead"], 2.68)
        self.assertTrue(callable(walk.kwargs["stop_when"]))
        run.desktop.interact.assert_not_called()
        run.desktop.orbit.assert_not_called()
        run.desktop.zoom_out.assert_not_called()

    @skipUnless(
        (REPORTS / "gold27.png").exists() and (REPORTS / "dstep4.png").exists(), "Live Challenge entrances"
    )
    def test_daily_gold_frame_behind_room_prompt(self):
        from aa_cli.modes.challenge import gold_door

        self.assertTrue(gold_door(Image.open(REPORTS / "gold27.png")))
        self.assertFalse(gold_door(Image.open(REPORTS / "dstep4.png")))
