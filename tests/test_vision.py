import tempfile
import unittest
from pathlib import Path
from PIL import Image
from aa_cli.cli import read_png
from aa_cli.vision.hotbar import layout, add_portrait, portrait_templates
from aa_cli.offline.simulation import templates, region, SLOTS
from aa_cli.vision.templates import candidate, teach, load_templates, recognize

FIX = Path(__file__).parent / "fixtures"


class VisionTests(unittest.TestCase):
    def setUp(self):
        self.train = read_png(FIX / "sim-match.png")
        self.test = read_png(FIX / "sim-swapped.png")
        self.templates = templates()
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def test_second_image_swapped_team_with_brightness_shift(self):
        result = recognize(self.test, self.templates)
        self.assertEqual([result[f"slot{i}"]["label"] for i in range(1,5)], list(reversed(SLOTS)))

    def test_lobby_has_no_hotbar(self):
        result = recognize(read_png(FIX/"sim-lobby.png"), self.templates)
        self.assertEqual(result["state"]["label"], "lobby")
        self.assertEqual(result["slot1"]["label"], "unknown")

    def test_scaled_and_mismatched_aspects(self):
        self.assertEqual(recognize(self.test.resize((560,264)), self.templates)["state"]["label"], "match")
        self.assertEqual(recognize(self.test.resize((500,250)), self.templates)["state"]["label"], "unknown")

    def test_ambiguous_and_blank_frames(self):
        refs = [candidate("r", label, self.train, region(0)) for label in ["one","two"]]
        self.assertEqual(recognize(self.train, refs)["r"]["label"], "unknown")
        self.assertEqual(recognize(Image.new("RGB", self.train.size), refs)["r"]["label"], "unknown")

    def test_calibrate_once_identifies_reordered_team(self):
        layout(self.root/"hotbar.json", self.train, 4, region(0), region(3))
        for i, name in enumerate(SLOTS, 1):
            add_portrait(self.root, self.train, i, name)
        refs = portrait_templates(self.root)
        result = recognize(self.test, refs)
        self.assertEqual([result[f"slot{i}"]["label"] for i in range(1,5)], list(reversed(SLOTS)))

    def test_bad_template_rejected(self):
        with self.assertRaises(ValueError):
            candidate("unit", "example", self.train, (-2,0,5,10))
        with self.assertRaises(ValueError):
            candidate("unit", "example", Image.new("RGB",(20,20)), (0,0,20,20))
        (self.root/"bad.json").write_text("{")
        with self.assertRaisesRegex(ValueError, "bad.json"):
            load_templates(self.root)

    def test_repeated_identical_sample_is_idempotent(self):
        for _ in range(2):
            teach(self.root, "state","match", self.train, (6,6,74,29))
        self.assertEqual(len(load_templates(self.root)), 1)
