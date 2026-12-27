"""Run theme persistence and visual contrast checks without a display or Roblox."""

from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from aa_cli.gui import theme
from aa_cli.storage.files import write_json


def brightness(color):
    """Convert each sRGB component into a linear value for a text contrast check."""

    def linear(byte):
        value = byte / 255
        return value / 12.92 if value < 0.04045 else ((value + 0.055) / 1.055) ** 2.4

    red, green, blue = map(linear, bytes.fromhex(color[1:]))
    return 0.2126 * red + 0.7152 * green + 0.0722 * blue


class ThemeTests(TestCase):
    def test_known_names_survive_restart_and_bad_data_falls_back(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "gui-appearance.json"
            self.assertEqual(theme.preference(path), theme.DEFAULT)
            for name in theme.PALETTES:
                theme.save(path, name)
                self.assertEqual(theme.preference(path), name)
            with self.assertRaises(ValueError):
                theme.save(path, "unknown")
            self.assertEqual(theme.preference(path), name)
            for bad in ([], {}, {"theme": []}, {"theme": "missing"}):
                write_json(path, bad)
                self.assertEqual(theme.preference(path), theme.DEFAULT)
            path.write_text("{", encoding="utf-8")
            self.assertEqual(theme.preference(path), theme.DEFAULT)

    def test_unchanged_widget_colors_can_be_mapped_back_and_forth(self):
        # A shared value for two roles would lose information on the next switch.
        for name, colors in theme.PALETTES.items():
            with self.subTest(theme=name):
                self.assertEqual(len(colors), len(set(colors)))
                for fg, bg in (
                    (colors.text, colors.field),
                    (colors.muted, colors.field),
                    (colors.accent, colors.tint),
                    (colors.good, colors.tint),
                    (colors.error, colors.stop),
                    (colors.accent, colors.bg),
                ):
                    self.assertGreaterEqual((brightness(fg) + 0.05) / (brightness(bg) + 0.05), 4.5)
