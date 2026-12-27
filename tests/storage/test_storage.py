"""Exercise the real file boundary without using the operator's data folder."""

import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

from PIL import Image

from aa_cli.config.levels import Levels
from aa_cli.storage.diagnostics import diagnostic, missed_walk
from aa_cli.storage.files import atomic_writer, read_json, read_png, write_bytes, write_json, write_png


class SnapshotTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.path = self.root / "settings.json"

    def test_replace_in_same_directory_with_unicode(self):
        write_json(self.path, {"team": "old"})
        team = {"team": "Caf\u00e9", "order": [2, 1]}
        write_json(self.path, team)
        self.assertEqual(read_json(self.path), team)
        self.assertIn(team["team"], self.path.read_text(encoding="utf8"))
        self.assertEqual(list(self.root.iterdir()), [self.path])

    def test_missed_walk_keeps_only_the_last_pair_of_corners(self):
        settings = SimpleNamespace(root=self.root)
        views = [Image.new("RGB", (800, 600), "red") for _ in range(2)]
        for view, color in zip(views, ["blue", "green"]):
            view.paste(color, (640, 440, 800, 600))
        missed_walk(settings, None, views[0])
        missed_walk(settings, *views)
        path = self.root / "captures" / "last-missed-walk.png"
        pair = read_png(path, expected_size=(320, 160))
        self.assertEqual(pair.getpixel((0, 0)), (0, 0, 255))
        self.assertEqual(pair.getpixel((160, 0)), (0, 128, 0))
        self.assertEqual(list(path.parent.iterdir()), [path])
        with patch("aa_cli.storage.diagnostics.write_png", side_effect=PermissionError):
            missed_walk(settings, *views)
        self.assertEqual(read_png(path).tobytes(), pair.tobytes())

    def test_failed_rename_preserves_saved_and_in_memory_levels(self):
        levels = Levels(self.root)
        levels.add("First Training Ground")
        previous = levels.path.read_bytes()
        with patch.object(Path, "replace", autospec=True, side_effect=PermissionError) as rename:
            with self.assertRaises(PermissionError):
                levels.add("New Training Ground")
        temporary, destination = rename.call_args.args
        self.assertEqual(temporary.parent, destination.parent)
        self.assertFalse(temporary.exists())
        self.assertEqual(previous, levels.path.read_bytes())
        self.assertEqual(levels.extra, ["First Training Ground"])

    def test_invalid_json_is_reported_and_bad_input_never_overwrites(self):
        write_bytes(self.path, b"{")
        with self.assertRaises(json.JSONDecodeError):
            read_json(self.path)
        with self.assertRaises(TypeError):
            write_json(self.path, {"unsupported": object()})
        self.assertEqual(self.path.read_bytes(), b"{")
        self.assertEqual(list(self.root.iterdir()), [self.path])

    def test_failed_writer_keeps_previous_snapshot_even_during_save(self):
        write_bytes(self.path, b"previous")
        with self.assertRaisesRegex(OSError, "out of space"):
            with atomic_writer(self.path) as stream:
                stream.write(b"partial")
                stream.flush()
                self.assertEqual(self.path.read_bytes(), b"previous")
                raise OSError("out of space")
        self.assertEqual(self.path.read_bytes(), b"previous")
        self.assertEqual(list(self.root.iterdir()), [self.path])

    def test_replay_size_checked_before_decoding_but_training_size_is_free(self):
        path = self.root / "training.png"
        write_png(path, Image.new("RGBA", (24, 14), "red"))
        with patch.object(Image.Image, "convert", side_effect=AssertionError("decoded too early")):
            with self.assertRaisesRegex(ValueError, "dimensions"):
                read_png(path, expected_size=(800, 600))
        image = read_png(path)
        path.unlink()
        self.assertEqual(image.mode, "RGB")
        self.assertEqual(image.getpixel((0, 0)), (255, 0, 0))

    def test_non_png_files_are_rejected_even_with_a_png_extension(self):
        path = self.root / "fake.png"
        Image.new("RGB", (8, 8)).save(path, "BMP")
        with self.assertRaises(OSError):
            read_png(path)

    def test_preview_is_replaced_only_with_a_complete_png(self):
        path = self.root / "latest.png"
        for color in ("blue", "yellow"):
            frame = Image.new("RGB", (9, 12), color)
            write_png(path, frame, compress_level=1)
            with Image.open(path) as saved:
                self.assertEqual(saved.format, "PNG")
                self.assertEqual(saved.tobytes(), frame.tobytes())
        self.assertEqual(list(self.root.iterdir()), [path])

    def test_diagnostic_matches_the_supplied_frame(self):
        image = Image.new("RGB", (32, 24), "green")
        saved = diagnostic(SimpleNamespace(root=self.root), image, "field", {"attempt": 2})
        info = read_json(saved.with_suffix(".json"))
        self.assertEqual((info["label"], info["size"], info["attempt"]), ("field", [32, 24], 2))
        with Image.open(saved) as copy:
            self.assertEqual(copy.tobytes(), image.tobytes())
