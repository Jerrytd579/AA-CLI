"""Exercise the boundary between form options, suggestions and submitted text."""

import unittest
from tempfile import TemporaryDirectory

from prompt_toolkit.document import Document

from aa_cli.config.commands import parse_run, words
from aa_cli.config.levels import Levels
from aa_cli.gui.model import command
from aa_cli.terminal import Menu


class CommandFlow(unittest.TestCase):
    def test_form_preserves_route_and_filters_stale_fields(self):
        for party, expected in (
            ("Solo", {"solo": True, "wave_goal": 50}),
            ("Multiplayer", {"multiplayer": True}),
        ):
            text = command("infinite Snowy Town", "Repeat", party, "50", "1", True)
            action, *args = words(text)
            original = list(args)
            self.assertEqual(parse_run(action, args), ("repeat", "infinite Snowy Town", expected))
            self.assertEqual(args, original)

    def test_party_suggestions_do_not_contradict_existing_flags(self):
        from pathlib import Path

        with TemporaryDirectory() as folder:
            menu = Menu(Levels(Path(folder)))
            for chosen, excluded in (
                ("--multiplayer", {"--solo", "--wave"}),
                ("--solo", {"--multiplayer"}),
            ):
                line = f"infinite Snowy Town {chosen} "
                hints = {c.text.strip() for c in menu.get_completions(Document(line), None)}
                self.assertTrue(hints.isdisjoint(excluded))
                if chosen == "--solo":
                    self.assertIn("--wave", hints)

    def test_incompatible_flags_still_fail_when_typed_manually(self):
        with self.assertRaisesRegex(ValueError, "--multiplayer"):
            parse_run("repeat", ["infinite Snowy Town", "--solo", "--multiplayer"])

    def test_dungeon_zero_keys_is_a_real_limit(self):
        action, *args = words(command("dungeon", "Repeat", keys="0"))
        self.assertEqual(parse_run(action, args), ("repeat", "dungeon", {"key_limit": 0}))
