"""Exercise the live controller with non-interactive test frames and no Windows input."""

import json
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
from zipfile import ZipFile

from PIL import Image, ImageDraw

from aa_cli.config.commands import words
from aa_cli.config.plan import Plan
from aa_cli.config.settings import Settings
from aa_cli.gameplay.live import Run
from aa_cli.gameplay.session import Live
from aa_cli.offline.replay import Playback, ReplayEnd, replay
from aa_cli.storage.recording import (
    FIRST,
    LAST,
    RecordDesktop,
    Recording,
)
from aa_cli.vision.field import Card, Hud, HudPending, hud, placement_feedback
from aa_cli.vision.signals import FIELD, feedback_lines, field_visible
from tests.support.screens import Lines
from tests.support.terrain import field

LEVEL = "Planet Greenie Infinite"


def start_image():
    image = field()
    ImageDraw.Draw(image).rectangle((225, 44, 575, 50), fill="lime")
    return image


class Screen:
    box = (80, 125, 1200, 900)

    def capture(self):
        return start_image()

    def confirmed_click(self, point, check, *, settle, right=False):
        self.right = right
        return check(self.capture())


class ReplayTests(unittest.TestCase):
    def test_same_match_restore_remembers_max_per_position(self):
        from aa_cli.gameplay.direct import restore
        from aa_cli.gameplay.squad import Tower
        from aa_cli.vision.scene import scene

        self.run.phase = "placing"
        reference = self.source.capture()
        self.run.manager.towers.extend([Tower(2, (0.4, 0.4), maxed=True), Tower(2, (0.5, 0.5))])
        path = self.tape.save("Stopped")
        resumed = Run(self.settings, LEVEL, threading.Event())
        resumed.reference = scene(reference)
        resumed.capped = {2}
        resumed.reported_limits = {2: 2}
        restore(resumed, path)
        self.assertEqual([t.maxed for t in resumed.manager.towers], [True, False])
        resumed.reset_match()
        self.assertFalse(resumed.manager.towers)

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.settings = Settings.load(self.folder)
        self.run = Run(self.settings, LEVEL, threading.Event())
        self.tape = Recording(self.run, self.folder)
        self.source = RecordDesktop(Screen(), self.tape)

    def test_failed_frame_write_leaves_no_broken_archive_or_retained_images(self):
        self.source.capture()
        before = set(self.folder.iterdir())
        with patch.object(Image.Image, "save", side_effect=OSError("out of space")):
            with self.assertRaisesRegex(OSError, "out of space"):
                self.tape.save("Stopped")
        self.assertEqual(set(self.folder.iterdir()), before)
        self.assertFalse(self.tape.early)
        self.assertFalse(self.tape.tail)
        self.assertFalse(self.tape.evidence)

    def test_lossless_pixels_hover_revalidation_and_changed_target(self):
        shot = self.source.capture()
        point = (0.55, 0.32)
        self.source.confirmed_click(point, lambda f: f == shot)
        path = self.tape.save(r"Blocked | C:\Users\test\example.png")
        with ZipFile(path) as z:
            meta = json.loads(z.read("run.json"))
            self.assertEqual(meta["client"], [1200, 900])
            self.assertEqual(meta["outcome"], "Blocked")
            backend = Playback(z, meta)
            self.assertEqual(backend.capture(), shot)
            self.assertTrue(backend.confirmed_click(point, lambda f: f == shot))
            with self.assertRaisesRegex(ReplayEnd, "End of recorded"):
                backend.capture()
            backend = Playback(z, meta)
            backend.capture()
            with self.assertRaisesRegex(ReplayEnd, "Hover verification"):
                backend.confirmed_click(point, lambda f: False)
            backend = Playback(z, meta)
            backend.capture()
            with self.assertRaisesRegex(ReplayEnd, "Difference at event 2"):
                backend.confirmed_click((0.6, 0.52), lambda f: True)

    def test_right_click_cannot_be_replayed_as_a_left_click(self):
        point = (0.43, 0.61)
        self.source.confirmed_click(point, lambda f: True, right=True)
        self.assertTrue(self.source.backend.right)
        path = self.tape.save("Stopped")
        with ZipFile(path) as archive:
            meta = json.loads(archive.read("run.json"))
            self.assertTrue(Playback(archive, meta).confirmed_click(point, lambda f: True, right=True))
            with self.assertRaisesRegex(ReplayEnd, "Difference at event 1"):
                Playback(archive, meta).confirmed_click(point, lambda f: True)

    def test_restore_and_replay_reject_a_frame_from_another_event(self):
        from aa_cli.gameplay.direct import restore
        from aa_cli.vision.scene import scene

        self.run.phase = "placing"
        self.run.reference = scene(self.source.capture())
        self.source.capture()
        path = self.tape.save("Stopped")
        redirected = self.folder / "redirected.zip"
        with ZipFile(path) as original, ZipFile(redirected, "w") as altered:
            meta = json.loads(original.read("run.json"))
            # Even identical pixels cannot turn event 2 into the image for event 1.
            meta["events"][0]["image"] = meta["events"][1]["image"]
            altered.writestr("run.json", json.dumps(meta))
            altered.writestr("frames/00002.png", original.read("frames/00002.png"))
        with self.assertRaisesRegex(ValueError, "Missing game image at event 1"):
            restore(self.run, redirected)
        self.assertFalse(self.run.manager.towers)
        with ZipFile(redirected) as archive:
            with self.assertRaisesRegex(ValueError, "Missing game image at event 1"):
                Playback(archive, meta).capture()

    def test_navigation_actions_round_trip_without_real_input(self):
        # The fake driver receives each action once. Playback consumes the log.
        device = Mock(box=Screen.box)
        device.walk_to.return_value = device.scroll.return_value = device.interact.return_value = None
        source = RecordDesktop(device, self.tape)
        point = (0.42, 0.53)
        source.walk_to(point)
        source.scroll(point, -1)
        source.interact()
        path = self.tape.save("Stopped")
        with ZipFile(path) as archive:
            meta = json.loads(archive.read("run.json"))
            backend = Playback(archive, meta)
            backend.walk_to(point)
            backend.scroll(point, -1)
            backend.interact()
            self.assertEqual(backend.inputs, 3)
            with self.assertRaisesRegex(ReplayEnd, "Difference at event 1"):
                Playback(archive, meta).scroll(point, 1)
        device.walk_to.assert_called_once_with(point)
        device.scroll.assert_called_once_with(point, -1)
        device.interact.assert_called_once_with()

    def test_walk_replays_turn_frame_before_the_next_leg_and_keeps_old_tapes(self):
        device = Mock(box=Screen.box, last_walk={"pressed": ["S", "D"]})
        source = RecordDesktop(device, self.tape)
        marker = start_image()

        def walk(keys, seconds, next_leg):
            self.assertEqual(next_leg(marker, 1.6), ("D", 0.95, 0))

        def steer(frame, elapsed):
            self.assertEqual(elapsed, 1.6)
            self.assertEqual(frame.tobytes(), marker.tobytes())
            return "D", 0.95, 0

        device.walk.side_effect = walk
        source.walk("SD", 1.8, next_leg=steer)
        device.walk.side_effect = None
        device.walk.return_value = None
        source.walk("W", 0.5)
        with ZipFile(self.tape.save("Stopped")) as archive:
            meta = json.loads(archive.read("run.json"))
            backend = Playback(archive, meta)
            backend.walk("SD", 1.8, next_leg=steer)
            self.assertEqual(backend.last_walk, device.last_walk)
            backend.walk("W", 0.5, next_leg=self.fail)
            self.assertEqual(backend.inputs, 3)
            with self.assertRaisesRegex(ReplayEnd, "before recorded turn"):
                Playback(archive, meta).walk("SD", 1.8)

    def test_older_archives_skip_only_previously_unrecorded_inputs(self):
        self.source.capture()
        path = self.tape.save("Stopped")
        with ZipFile(path) as archive:
            meta = json.loads(archive.read("run.json"))
            del meta["navigation_inputs"]
            backend = Playback(archive, meta)
            backend.walk_to((0.4, 0.6))
            backend.scroll((0.5, 0.5), 1)
            backend.interact()
            self.assertEqual(backend.n, 0)
            self.assertEqual(backend.capture(), start_image())

    def test_replay_runs_production_reader_path_without_any_live_backend(self):
        self.source.capture()
        self.tape.event("click", ((0.82, 0.11),))
        path = self.tape.save("stopped")
        with patch("aa_cli.gameplay.live.Desktop", side_effect=AssertionError("real inputs forbidden")):
            text = replay(path, self.settings, Lines())
        self.assertIn("1 frames", text)
        self.assertIn("Difference at event 2", text)

    def test_replay_restores_every_priority_the_gui_can_save(self):
        # A profile can change all groups. A short recording still needs
        # the full plan to reproduce why the next unit or room was chosen.
        for args in (
            ["place", "3:1", "1"],
            ["upgrade", "--focus", "1", "3"],
            ["economy-first", "off"],
            ["supports-last", "off"],
            ["lane", "71"],
            ["commander-spa", "0"],
            ["windsong-spa", "-1.25"],
            ["elfy-spa", "+5.5"],
            ["walk-to-lane", "off"],
            ["click-to-move", "off"],
            ["teleport-spawn", "off"],
            ["rooms", "shop", "rarechest"],
            ["cards", "speed", "pearls"],
        ):
            self.run.plan = self.run.plan.edit(args)
        self.assertEqual(len(self.run.plan.commands()), 13)
        self.source.capture()
        path = self.tape.save("Stopped")
        with patch.object(Run, "run", autospec=True, return_value="Stopped") as start:
            replay(path, self.settings, Lines())
        restored = start.call_args.args[0]
        self.assertEqual(restored.plan, self.run.plan)
        self.assertEqual(restored.manager.commander.offsets, (0, 5, 30, 35))
        self.assertEqual(restored.manager.windsong.offsets, (0, 5, 29.625, 34.625))
        self.assertEqual(restored.manager.elfy.offsets, (0, 5.3, 31.65, 36.95))
        self.assertIsInstance(start.call_args.kwargs["offline"], Playback)

    def test_saved_plan_reader_accepts_old_commands_and_rejects_malformed_data(self):
        self.assertEqual(Plan.from_commands([]), Plan())
        commands = [["place", "1:2"], ["upgrade", "1"]]
        self.assertEqual(Plan.from_commands(commands).commands(), commands)
        for invalid in (None, "place", ["place"], [["place", 1]], [["place", "8"]], [["reset"]] * 7):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                Plan.from_commands(invalid)

    def test_replay_keeps_original_route_options_even_if_the_mode_changes_solo(self):
        # Keep the real command-to-session handoff. Suppress the worker so
        # this check can never operate a game window.
        for level, options in (
            ("Snowy Town Infinite", {"solo": True, "wave_goal": 50}),
            ("Summer Hunt", {"multiplayer": True}),
            ("Heaven's Stadium Climb", {"hordes": True}),
            ("Dungeon", {"key_limit": 0}),
        ):
            with self.subTest(level=level):
                live = Live(self.settings)
                with patch.object(threading.Thread, "start"):
                    live.start(level, "play", record_folder=self.folder, **options)
                session = live.session
                session.recording.event("capture", frame=start_image())
                session.solo = not session.solo
                path = session.recording.save("Stopped")
                with patch.object(Run, "run", autospec=True, return_value="Stopped") as start:
                    replay(path, self.settings, Lines())
                restored = start.call_args.args[0]
                self.assertEqual(restored.solo, options.get("solo", False))
                for name, value in options.items():
                    self.assertEqual(getattr(restored, name), value)

    def test_repeat_is_saved_before_switching_to_play_and_restored_offline(self):
        run = Run(self.settings, "Summer Hunt", threading.Event(), "repeat")
        tape = Recording(run, self.folder)
        tape.event("capture", frame=start_image())
        run.mode = "play"
        path = tape.save("Stopped")
        with (
            patch("aa_cli.gameplay.live.Desktop", side_effect=AssertionError("real inputs forbidden")),
            patch.object(Run, "run", autospec=True, return_value="Stopped") as start,
        ):
            replay(path, self.settings, Lines())
        self.assertEqual(start.call_args.args[0].mode, "repeat")
        self.assertIsInstance(start.call_args.kwargs["offline"], Playback)

    def test_old_summer_results_start_requires_the_two_recorded_phases(self):
        from aa_cli.offline.replay import recorded_mode

        entry = dict(n=1, op="capture", phase="entry")
        replaying = dict(n=2, op="capture", phase="replay")
        meta = dict(level="Summer Hunt", events=[entry, replaying])
        self.assertEqual(recorded_mode(meta), "repeat")
        self.assertEqual(recorded_mode(dict(meta, mode="play")), "play")
        self.assertEqual(recorded_mode(dict(meta, level=LEVEL)), "play")
        for second in (dict(replaying, n=3), dict(replaying, op="click"), dict(replaying, phase="setup")):
            self.assertEqual(recorded_mode(dict(meta, events=[entry, second])), "play")
        self.assertEqual(recorded_mode(dict(meta, events=[entry])), "play")
        for invalid in (None, ["repeat"], "area", "pick"):
            with self.assertRaisesRegex(ValueError, "Play or Repeat"):
                recorded_mode(dict(meta, mode=invalid))

    def test_long_fade_leaves_room_for_separate_field_replay(self):
        black = Image.new("RGB", (800, 600))
        for _ in range(87):
            self.tape.event("capture", frame=black)
        self.run.frame = self.source.capture()
        self.run.launched_match = True
        self.tape.field_start()
        path = self.tape.save("Stopped")
        with patch("aa_cli.gameplay.live.Desktop", side_effect=AssertionError("real inputs forbidden")):
            text = replay(path, self.settings, Lines())
        self.assertIn("End of contiguous recording", text)
        self.assertIn("Match checkpoint", text)
        self.assertIn("1 events matched", text)
        self.assertNotIn("Difference", text)

    def test_report_keeps_recent_evidence_and_limits_storage(self):
        sample = Image.new("RGB", (800, 600))
        for _ in range(180):
            self.tape.event("capture", frame=sample)
        self.assertEqual(len(self.tape.early), FIRST)
        self.assertEqual(len(self.tape.tail), LAST)
        self.assertEqual(self.tape.tail[-1][0]["n"], 180)
        for i in range(360):
            self.tape.remember("slot-2-preview", sample, counter=(i, 400))
        self.assertEqual(len(self.tape.evidence), 1)
        self.assertEqual(len(self.tape.placement_history), 320)
        self.assertEqual(self.tape.placement_history[-2]["counter"], (358, 400))

    def test_windows_paths_and_live_levels_keep_spaces(self):
        self.assertEqual(words(r'replay "D:\User Data\AA-Run.zip"'), ["replay", r"D:\User Data\AA-Run.zip"])
        self.assertEqual(words("record " + LEVEL), ["record", LEVEL])

    def test_invalid_archive_never_falls_through_to_live_play(self):
        path = self.folder / "invalid.zip"
        path.write_bytes(b"no recording")
        with patch("aa_cli.gameplay.live.Desktop", side_effect=AssertionError("real inputs forbidden")):
            with self.assertRaisesRegex(ValueError, "Invalid"):
                replay(path, self.settings, Lines())


class LiveFrameTests(unittest.TestCase):
    def test_match_handoff_before_hotbar_still_waits_for_portraits(self):
        self.assertTrue(field_visible(start_image(), True))
        self.assertFalse(field_visible(field(), True))
        with self.assertRaises(HudPending):
            hud([FIELD], visual_cards=[])

    def test_notice_is_read_before_q_and_cash_is_optional(self):
        r = Run(None, LEVEL, threading.Event())
        r.wait = lambda _: None
        r.visual_mode = True
        r.initial = [Card(0.30, 0.9, None, 1), Card(0.4, 0.9, None, 2)]
        r.desktop = Mock()
        calls = []
        r.desktop.deselect.side_effect = lambda: calls.append("Q")
        selected = Hud(None, r.initial, "", False, True)

        def see():
            calls.append("read")
            return Hud(None, r.initial, "terrain", False)

        r.observe = see
        site = (0.44, 0.35)
        r.confirm_attempt(1, r.initial[0], site, field(), selected)
        self.assertEqual(calls, ["read", "Q"])
        self.assertIn(site, r.rejected[1])
        self.assertFalse(r.capped)
        self.assertFalse(r.placed)

    def test_temporary_white_and_gold_notices(self):
        base = field()
        reader = Mock()
        reader.line.return_value = "You have reached the limit for this unit!"
        for color in ("white", "gold"):
            shot = base.copy()
            d = ImageDraw.Draw(shot)
            for x in range(296, 504, 8):
                d.rectangle((x, 139, x + 5, 152), fill=color)
            notice = feedback_lines(shot, reader, base)
            self.assertEqual(placement_feedback(notice[0].text), "cap")
            self.assertEqual(feedback_lines(shot, reader, shot), [])
        self.assertEqual(placement_feedback("Maximum placement reached"), "cap")
        self.assertEqual(placement_feedback("Not enough ¥"), "funds")
        self.assertEqual(placement_feedback("Max Upgrade"), "")

    def test_split_red_badge_at_laptop_scale_needs_the_matching_ad(self):
        from aa_cli.desktop.viewport import analysis_frame
        from aa_cli.vision.signals import invitation, invitation_hover

        img = Image.new("RGB", (800, 600), "#4a5cb1")
        dr = ImageDraw.Draw(img)
        dr.rectangle((590, 208, 771, 330), fill="#202020")
        dr.rectangle((608, 222, 729, 230), fill="yellow")
        dr.rectangle((747, 204, 774, 228), fill="#ff1010")
        for y1, y2 in ((209, 223), (223, 209)):
            dr.line((753, y1, 767, y2), fill="white", width=5)
        self.assertIsNone(invitation(img))
        dr.rectangle((617, 295, 743, 320), fill="lime")
        for size in [(800, 600), (960, 720), (1280, 960)]:
            normalized = analysis_frame(img.resize(size, Image.Resampling.BICUBIC))
            self.assertEqual(invitation(normalized), (0.95, 0.36))
        hover = img.copy()
        ImageDraw.Draw(hover).rectangle((761, 216, 773, 229), fill="black")
        self.assertTrue(invitation_hover(img, hover, invitation(img)))
        ImageDraw.Draw(hover).rectangle((617, 295, 743, 320), fill="black")
        self.assertFalse(invitation_hover(img, hover, invitation(img)))
        dr.rectangle((747, 204, 774, 228), fill="red")
        self.assertIsNone(invitation(img))

    def test_currency_rows_are_checked_when_placement_receipts_are_obscured(self):
        from tests.support.overview import setup_game

        r, drawer = setup_game(True)
        r.placed.clear()
        r.overview.upgrade()
        self.assertEqual(drawer.actions, ["open", "off", 2, 2, 3, "on", "close"])

    def test_only_explicit_cap_text_can_supply_an_overview_count(self):
        from aa_cli.vision.field import reported_limit
        from aa_cli.vision.reading import Word

        self.assertEqual(reported_limit([Word("You can only place 4 of this unit!", 0.5, 0.3)]), 4)
        self.assertIsNone(reported_limit([Word("Wave 4", 0.5, 0.2), Word("Max 3", 0.5, 0.4)]))
        self.assertIsNone(reported_limit([Word("You can only place 4 of this unit!", 0.1, 0.3)]))
