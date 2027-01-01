"""Exercise the boundary between form options, suggestions and submitted text."""

import unittest
from tempfile import TemporaryDirectory

from prompt_toolkit.document import Document

from aa_cli.config.commands import RunOptions, parse_run, words
from aa_cli.config.levels import Levels
from aa_cli.gui.model import command
from aa_cli.terminal import Menu


class CommandFlow(unittest.TestCase):
    def test_route_validation_distinguishes_dungeon_mode_from_dungeon_throne(self):
        # Dungeon Throne is a world name and can be played as a normal
        # Infinite match. Only the separate Dungeon routes are local here.
        options = RunOptions(multiplayer=True)
        options.validate("Dungeon Throne Infinite", "play")
        for level in ("Dungeon", "Dungeon Keys"):
            with self.subTest(level=level), self.assertRaisesRegex(ValueError, "multiplayer"):
                options.validate(level, "play")

    def test_recording_options_are_limited_to_typed_route_choices(self):
        self.assertEqual(RunOptions.from_recording({}), RunOptions())
        for invalid in (
            None,
            {"mode": "repeat"},
            {"positions_from": "unrelated.zip"},
            {"key_limit": True},
            {"key_limit": 1000},
            {"wave_goal": False},
            {"wave_goal": 9999},
            {"solo": "False"},
            {"solo": True, "multiplayer": True},
            {"hordes": True},
        ):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                RunOptions.from_recording(invalid).validate("Snowy Town Infinite", "play")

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

    def test_repeat_suggestions_match_the_selected_resource_and_route(self):
        from pathlib import Path

        with TemporaryDirectory() as folder:
            menu = Menu(Levels(Path(folder)))
            resources = {"--gems", "--gold", "--pearls", "--chests", "--rare-chests"}
            for stage, expected in (
                ("story Walled City 2", {"--gems", "--gold"}),
                ("infinite Navy Bay --gems 200", set()),
                ("summer", {"--pearls"}),
                ("dungeon --keys 0", {"--chests", "--rare-chests"}),
                ("dungeon keys", set()),
                ("portal Puppet", set()),
                ("challenge", set()),
            ):
                hints = {c.text.strip() for c in menu.get_completions(Document(f"repeat {stage} "), None)}
                self.assertEqual(hints & resources, expected, stage)
            for line, expected in (("sites ", "clear"), ("routes ", "off"), ("recovery ", "export 7d")):
                self.assertIn(expected, {c.text for c in menu.get_completions(Document(line), None)})

    def test_incompatible_flags_still_fail_when_typed_manually(self):
        with self.assertRaisesRegex(ValueError, "--multiplayer"):
            parse_run("repeat", ["infinite Snowy Town", "--solo", "--multiplayer"])

    def test_dungeon_zero_keys_is_a_real_limit(self):
        action, *args = words(command("dungeon", "Repeat", keys="0"))
        self.assertEqual(parse_run(action, args), ("repeat", "dungeon", {"key_limit": 0}))

    def test_mansion_hard_is_shared_by_the_form_queue_recording_and_terminal(self):
        """One route keeps its difficulty across repeat limits and saved tasks."""
        from pathlib import Path

        from aa_cli.config.plan import Plan
        from aa_cli.config.tasks import Task

        self.assertEqual(command("mansion"), "mansion")
        self.assertEqual(command("challenge", hard=True), "challenge")
        self.assertFalse(RunOptions.from_recording({}).hard)
        self.assertTrue(RunOptions.from_recording({"hard": True}).hard)
        with TemporaryDirectory() as folder:
            levels = Levels(Path(folder))
            line = command("mansion", "Repeat", hard=True, goals={"runs": "2"})
            self.assertEqual(line, "repeat mansion --hard --runs 2")
            task = Task.parse(line, levels, Plan())
            self.assertEqual(task.level, "Infinity Castle")
            self.assertEqual(task.options, RunOptions(hard=True, runs=2))
            menu = Menu(levels)
            full = Task.parse("repeat Infinity Mansion --hard --runs 2", levels, Plan())
            self.assertEqual((full.level, full.mode, full.options), (task.level, task.mode, task.options))
            for start in ("mansion ", "record mansion ", "repeat mansion ", "repeat infinity mansion "):
                hints = {c.text for c in menu.get_completions(Document(start), None)}
                self.assertIn("--hard", hints)
                hints = {c.text for c in menu.get_completions(Document(start + "--hard "), None)}
                self.assertNotIn("--hard", hints)
        with self.assertRaisesRegex(ValueError, "--hard"):
            parse_run("challenge", ["--hard"])
        with self.assertRaisesRegex(ValueError, "--hard"):
            RunOptions(hard=True).validate("Challenge", "play")
        with self.assertRaisesRegex(ValueError, "--hard"):
            RunOptions(hard="False").validate("Infinity Castle", "play")

    def test_repeat_limits_share_the_existing_command(self):
        goals = dict(runs="8", wins="2", loss_streak="3")
        for stage, extra in (("summer", {}), ("dungeon", {"key_limit": 0})):
            line = command(stage, "Repeat", keys="0", goals=goals)
            action, *args = words(line)
            self.assertEqual(
                parse_run(action, args),
                ("repeat", stage, {**extra, "runs": 8, "wins": 2, "loss_streak": 3}),
            )
        self.assertEqual(command("summer", "Once", goals=goals), "summer")
        self.assertEqual(command("dungeon keys", "Repeat", goals=goals), "repeat dungeon keys")
        self.assertEqual(
            command("infinite Snowy Town", "Repeat", wave="50", goals=goals),
            "repeat infinite Snowy Town --wave 50 --runs 8 --loss-streak 3",
        )

    def test_bad_or_inapplicable_limits_cannot_start_an_unbounded_session(self):
        for line in (
            "summer --wins 2",
            "repeat summer --runs 0",
            "repeat challenge --wins",
            "repeat summer --wins 2 --wins 3",
            "repeat dungeon --runs 10000",
        ):
            verb, *args = words(line)
            with self.subTest(line=line), self.assertRaises(ValueError):
                parse_run(verb, args)
        for opt, level in (
            (RunOptions(wins=1), "Snowy Town Infinite"),
            (RunOptions(runs=2), "Dungeon Keys"),
            (RunOptions(loss_streak=True), "Challenge"),
        ):
            with self.assertRaises(ValueError):
                opt.validate(level, "repeat")
