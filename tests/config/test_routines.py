"""Named routines are snapshots that must survive later profile and editor changes."""

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from aa_cli.config.commands import words
from aa_cli.config.levels import Levels
from aa_cli.config.plan import Plan
from aa_cli.config.profiles import save_profile
from aa_cli.config.tasks import TaskBook
from aa_cli.storage.files import write_json


class Routines(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        root = Path(directory.name)
        self.book = TaskBook(root, Levels(root))
        self.active = Plan(lane_percent=61)
        self.edit("add daily challenge")
        self.edit("add repeat summer --runs 2")

    def edit(self, command):
        return self.book.edit(words("queue " + command)[1:], self.active)

    def test_copy_named_plan_without_replacing_destination_or_reading_it_again(self):
        special = Plan(lane_percent=38, upgrades=(4, 2))
        save_profile(self.book.teams, "Pearl team", special, [""] * 6)
        self.edit("profile 2 pearl TEAM")
        self.edit("save Mia's weekend")
        self.edit("clear")
        save_profile(self.book.teams, "Pearl team", self.active, [""] * 6, overwrite=True)
        self.edit("load MIA's Weekend")
        first, second = self.book.load()
        self.assertEqual(first.plan, self.active)
        self.assertEqual(second.plan, special)
        self.assertEqual(second.options.runs, 2)
        self.assertIn("[Pearl team]", self.book.edit([], self.active))
        self.edit("profile 2")
        self.assertEqual(self.book.load()[1].plan, self.active)
        self.assertFalse(self.book.load()[1].profile)

    def test_distinct_update_and_delete(self):
        self.edit("save Daily")
        self.edit("remove 1")
        with self.assertRaisesRegex(ValueError, "queue update"):
            self.edit("save DAILY")
        self.edit("update daily")
        self.assertEqual(self.edit("list"), "Daily")
        self.edit("load daily")
        self.assertEqual(len(self.book.load()), 1)
        self.edit("delete DAILY")
        self.assertFalse(self.book.routines())
        self.assertEqual(len(self.book.load()), 1)

    def test_invalid_named_data_leaves_editor_intact(self):
        original = self.book.path.read_bytes()
        rows = self.book.encode(self.book.load())
        rows[-1]["command"] = "quit"
        write_json(self.book.library, {"bad": rows})
        for command in ("load bad", "load missing", "profile 2 Missing", "save " + "x" * 33):
            with self.subTest(command=command), self.assertRaises(ValueError):
                self.edit(command)
            self.assertEqual(self.book.path.read_bytes(), original)
        self.edit("delete bad")

    def test_unbounded_intermediate_repeat_cannot_be_saved(self):
        self.edit("save complete")
        self.edit("replace 1 repeat challenge")
        with self.assertRaises(ValueError):
            self.edit("update complete")
        self.edit("load complete")
        self.assertEqual(self.book.load()[0].level, "Daily Challenge")
