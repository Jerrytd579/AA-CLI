"""Check which commands the terminal accepts and what it passes to the match worker."""

import json
import os
import tempfile
import time
import unittest
from pathlib import Path

from PIL import Image

from aa_cli.cli import Shell
from aa_cli.config.commands import words
from aa_cli.config.settings import Settings
from aa_cli.desktop.windows import WindowsCapture


class CliTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        (self.root / "config.toml").write_text("tick_seconds = 0.02")
        self.shell = Shell(Settings.load(self.root))
        self.addCleanup(self.shell.close)

    def cmd(self, command):
        return self.shell.execute(words(command))

    def test_pause_resume_share_one_live_worker_and_leave_simulation_alone(self):
        from unittest.mock import patch

        from aa_cli.gameplay.live import Run

        def wait_for_stop(run):
            run.cancel.wait(5)
            return "Stopped"

        live = self.shell.live
        with patch.object(Run, "run", wait_for_stop):
            live.start("Summer Hunt", "play")
            worker, session = live.thread, live.session
            session.placed[4] = 3
            for _ in range(2):
                self.assertIn("Paused", self.cmd("pause"))
            self.assertIn("Paused", self.cmd("status"))
            self.assertEqual(self.shell.controller.state, "idle")
            for _ in range(2):
                self.cmd("resume")
            self.assertFalse(session.control.paused)
            self.assertEqual(session.control.generation, 1)
            self.assertIs(worker, live.thread)
            self.assertEqual(live.session.placed[4], 3)
            live.pause()
            self.cmd("stop")
            worker.join(1)
            self.assertFalse(live.active)

    def test_plan_controls(self):
        self.cmd("plan place 2:1 4 1")
        self.cmd("plan upgrade 1 2")
        plan = self.shell.live.plan
        self.assertEqual(plan.pending({1, 2, 3, 4}, set(), {}), [2, 4, 1])
        self.assertEqual(plan.pending({1, 2, 3}, set(), {2: 1}), [1])
        self.assertEqual(plan.pending({1, 2, 4}, {4}, {2: 1}), [1])
        self.assertEqual(sorted([5, 4, 2, 1], key=plan.rank), [1, 2, 5, 4])
        for invalid in ("plan place 2 2", "plan place 7", "plan place 1:0", "plan upgrade 3:1"):
            with self.assertRaises(ValueError):
                self.cmd(invalid)
        self.assertEqual(self.shell.live.plan, plan)
        self.cmd("plan reset")
        self.assertEqual(self.shell.live.plan.pending({2, 1, 5}, set(), {}), [1, 2, 5])

    def test_lane_options_use_one_plan_and_validate_before_replacing_it(self):
        from prompt_toolkit.document import Document

        from aa_cli.terminal import Menu

        menu = Menu(self.shell.levels)
        options = menu.get_completions(Document("plan walk-to-lane "), None)
        self.assertEqual([c.text for c in options], ["walk-to-lane on", "walk-to-lane off"])
        for goal in (0, 100, 63):
            self.assertIn(f"walk to {goal}% from heart", self.cmd(f"plan lane {goal}"))
        self.cmd("plan click-to-move off")
        self.cmd("plan teleport-spawn off")
        self.assertIn("walking off", self.cmd("plan walk-to-lane off"))
        plan = self.shell.live.plan
        self.assertFalse(plan.click_to_move or plan.teleport_spawn or plan.walk_to_lane)
        self.assertEqual(plan.lane_percent, 63)
        for invalid in (
            "lane -1",
            "lane",
            "lane 101",
            "lane 50%",
            "lane 2.1",
            "lane 10 30",
            "walk-to-lane 1",
        ):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                self.cmd("plan " + invalid)
        self.assertIs(self.shell.live.plan, plan)
        self.assertIn("walk to 50% from heart", self.cmd("plan reset"))
        self.assertEqual(self.shell.live.plan.commands(), [])

    def test_independent_spa_commands_preserve_defaults_and_report_exact_deadlines(self):
        from prompt_toolkit.document import Document

        from aa_cli.config.plan import Plan
        from aa_cli.terminal import Menu

        options = Menu(self.shell.levels).get_completions(Document("plan commander-spa "), None)
        self.assertEqual(
            [c.text for c in options], ["commander-spa +6.4", "commander-spa 0", "commander-spa reset"]
        )
        default = Plan.from_commands([])
        self.assertEqual(default.commander_spa.offsets, (0, 5.84, 31.92, 37.76))
        self.assertEqual(default.windsong_spa.offsets, (0, 6.02, 32.01, 38.03))
        self.assertEqual(default.elfy_spa.offsets, (0, 5, 30, 35))
        self.assertEqual(default.commands(), [])
        self.cmd("plan lane 34")
        self.cmd("plan commander-spa -2.5%")
        description = self.cmd("plan windsong-spa +7.25")
        self.assertIn("Commander SPA -2.5% | cooldown 58.50s", description)
        self.assertIn("Windsong SPA +7.25% | cooldown 64.35s", description)
        self.assertIn("32.175", description)
        self.assertIn("Elfy (Sylph) SPA 0% | cooldown 60.00s", description)
        self.cmd("plan elfy-spa +5.5")
        plan = self.shell.live.plan
        self.assertEqual(plan.elfy_spa.offsets, (0, 5.3, 31.65, 36.95))
        self.assertEqual(plan.commander_spa.offsets, (0, 5, 29.25, 34.25))
        self.assertEqual(plan.windsong_spa.offsets, (0, 6.35, 32.175, 38.525))
        self.assertEqual(plan, Plan.from_commands(plan.commands()))
        self.cmd("plan commander-spa reset")
        self.assertEqual(self.shell.live.plan.elfy_spa, plan.elfy_spa)
        self.cmd("plan elfy-spa reset")
        self.assertEqual(self.shell.live.plan.elfy_spa, default.elfy_spa)
        self.assertEqual(self.shell.live.plan.commander_spa, default.commander_spa)
        self.assertEqual(self.shell.live.plan.windsong_spa, plan.windsong_spa)
        self.cmd("plan windsong-spa 0")
        self.assertEqual(self.shell.live.plan.windsong_spa.offsets, (0, 5, 30, 35))
        self.assertEqual(self.shell.live.plan.commands(), [["lane", "34"], ["windsong-spa", "0"]])
        self.cmd("plan reset")
        self.assertEqual(self.shell.live.plan, default)

    def test_spa_rejects_incomplete_or_invalid_curses_without_changing_the_plan(self):
        from aa_cli.config.plan import Plan

        self.cmd("plan commander-spa −1,25%")
        self.cmd("plan windsong-spa .5")
        before = self.shell.live.plan
        self.assertEqual(before.commander_spa.spa, -1.25)
        self.assertEqual(before.windsong_spa.spa, 0.5)
        for value in ("", "+", "--4", "%", "5 6", "-100", "-84", "NaN", "inf", "4e2", "1.234", "4%%"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                self.cmd("plan commander-spa " + value)
        with self.assertRaisesRegex(ValueError, "Repeated setting"):
            Plan.from_commands([["windsong-spa", "0"], ["windsong-spa", "5"]])
        self.assertIs(self.shell.live.plan, before)

    def test_canonical_modes(self):
        from unittest.mock import patch

        from prompt_toolkit.document import Document

        from aa_cli.terminal import Menu

        self.assertIn("Puppet", self.cmd("portal"))
        self.assertNotIn("Puppet Portal", self.cmd("story"))
        menu = Menu(self.shell.levels)
        self.assertEqual(
            [c.text for c in menu.get_completions(Document("repeat portal Pup"), None)], ["Puppet"]
        )
        with (
            patch.object(self.shell.live, "start") as start,
            patch("aa_cli.cli.os.name", "nt"),
            patch.object(self.shell.stopkey, "active", True),
        ):
            for command, level, action in (
                ("story Walled City 2", "Walled City Act 2", "play"),
                ("area mansion", "Infinity Mansion", "area"),
                ("repeat infinity mansion", "Infinity Castle", "repeat"),
                ("area stadium", "Heaven's Stadium", "area"),
                ("challenge", "Challenge", "play"),
                ("daily challenge", "Daily Challenge", "play"),
                ("repeat challenge", "Challenge", "repeat"),
                ("repeat infinite Snowy Town", "Snowy Town Infinite", "repeat"),
                ("portal Demon Leader's", "Demon Leader's Portal", "play"),
                ("raid Sand Village 2", "Sand Village (Raid) Act 2", "play"),
                ("legend Magic Hills 3", "Magic Hills (Legend) Act 3", "play"),
                ("portal Puppet", "Puppet Portal", "play"),
            ):
                self.cmd(command)
                start.assert_called_with(level, action)
            self.cmd("infinite Walled City --wave 50")
            start.assert_called_with("Walled City Infinite", "play", wave_goal=50)
            self.cmd("repeat Infinity Mansion --hard --runs 2")
            start.assert_called_with("Infinity Castle", "repeat", hard=True, runs=2)
            self.cmd("story Walled City 2 --solo")
            start.assert_called_with("Walled City Act 2", "play", solo=True)
            self.cmd("repeat stadium climb --solo")
            start.assert_called_with("Heaven's Stadium Climb", "repeat", solo=True)
            self.cmd("repeat stadium climb --solo --hordes")
            start.assert_called_with("Heaven's Stadium Climb", "repeat", solo=True, hordes=True)
            with self.assertRaises(ValueError):
                self.cmd("repeat infinite Snowy Town --hordes")
            self.cmd("stadium climb")
            start.assert_called_with("Heaven's Stadium Climb", "play")
            self.cmd("infinite Shibuya District --solo --wave 50")
            start.assert_called_with("Shibuya District Infinite", "play", solo=True, wave_goal=50)
            self.cmd("repeat infinite Snowy Town --wave 10 --solo")
            start.assert_called_with("Snowy Town Infinite", "repeat", solo=True, wave_goal=10)
            self.cmd("repeat infinite Snowy Town --wave 10")
            start.assert_called_with("Snowy Town Infinite", "repeat", wave_goal=10)
            for invalid in (
                "story Walled City 2 --wave 50",
                "infinite Snowy Town --wave 0",
                "infinite Snowy Town --wave",
                "infinite Snowy Town --wave ten",
            ):
                with self.assertRaises(ValueError):
                    self.cmd(invalid)
            with self.assertRaises(ValueError):
                self.cmd("story Walled City Infinite")

    def test_only_canonical_routes_launch(self):
        from unittest.mock import patch

        from prompt_toolkit.document import Document

        from aa_cli.terminal import Menu

        menu = Menu(self.shell.levels)
        self.assertFalse(list(menu.get_completions(Document("play "), None)))
        self.assertEqual(
            [c.text for c in menu.get_completions(Document("story Walled City "), None)],
            [f"Walled City {i}" for i in range(1, 7)],
        )
        self.cmd("levels add Tester's Island")
        routes = self.shell.levels.routes()
        self.assertEqual(len(routes), len({v.casefold() for v in routes.values()}))
        self.assertEqual(self.cmd("levels").splitlines(), list(routes))
        with (
            patch.object(self.shell.live, "start") as start,
            patch("aa_cli.cli.os.name", "nt"),
            patch.object(self.shell.stopkey, "active", True),
        ):
            for alias in (
                "play challenge",
                "play stadium climb",
                "play infinite Snowy Town",
                "play Puppet Portal",
                "repeat Puppet Portal",
                "record Walled City Infinite",
                "infinite Snowy Town Infinite",
                "portal Puppet Portal",
                "story Walled City",
                "legend Magic Hills Act 3",
                "raid Sand Village (Raid)",
                "area Infinity Castle",
                "other Puppet Portal",
                "repeat story Walled City Act 1",
                "play Tester's Island",
            ):
                with self.subTest(alias=alias), self.assertRaises(ValueError):
                    self.cmd(alias)
            start.assert_not_called()
            for route, label in routes.items():
                with self.subTest(route=route):
                    self.cmd(route)
                    start.assert_called_with(label, "play")
                    self.cmd("repeat " + route)
                    start.assert_called_with(label, "repeat")
                    self.cmd("record " + route)
                    self.assertEqual(start.call_args.args, (label, "play"))
                    self.assertIn("record_folder", start.call_args.kwargs)

    def test_quoted_windows_paths(self):
        self.assertEqual(words(r'inspect "C:\AA Clips\frame.png"'), ["inspect", r"C:\AA Clips\frame.png"])

    def test_stop_latches_resume_requires_pause(self):
        self.cmd("demo manual")
        self.cmd("step")
        self.cmd("stop")
        with self.assertRaises(ValueError):
            self.cmd("resume")
        with self.assertRaises(ValueError):
            self.cmd("step")
        self.assertIn("stopped", self.cmd("status"))

    def test_pause_resume_worker(self):
        self.cmd("demo strategy")
        self.cmd("pause")
        frame = self.shell.controller.session.backend.frame
        time.sleep(0.07)
        self.assertEqual(self.shell.controller.session.backend.frame, frame)
        self.cmd("resume")
        until = time.monotonic() + 5
        while time.monotonic() < until and "completed" not in self.cmd("status"):
            time.sleep(0.03)
        self.assertIn("completed", self.cmd("status"))

    def test_unknown_state_writes_evidence_and_blocks(self):
        self.cmd("demo manual")
        self.shell.controller.session.backend.screen = Image.new("RGB", (280, 132))
        with self.assertLogs(level="ERROR"):
            self.cmd("step")
        self.assertIn("blocked", self.cmd("status"))
        (path,) = (self.root / "captures").glob("*.json")
        self.assertEqual(json.loads(path.read_text())["source"], "simulation")
        self.assertTrue(path.with_suffix(".png").is_file())
        with self.assertRaises(ValueError):
            self.cmd("resume")

    def test_catalog_is_not_learned_cap(self):
        self.assertIn("community report", self.cmd("lookup Honey"))
        self.assertIn("none yet", self.cmd("limits"))
        self.assertIn("No sourced record", self.cmd("lookup Missing"))

    def test_unknown_config_or_invalid_settings_rejected(self):
        for config in ["timeout = 2", "min_margin = nan", 'tick_seconds = "1"']:
            (self.root / "config.toml").write_text(config)
            with self.assertRaises(ValueError):
                Settings.load(self.root)

    def test_irreversible_actions_unavailable(self):
        for action in ["sell", "purchase", "evolve"]:
            with self.assertRaises(ValueError):
                self.cmd(action)

    @unittest.skipIf(os.name == "nt", "Platform guard is specific to non-Windows hosts")
    def test_capture_requires_windows(self):
        with self.assertRaisesRegex(OSError, "Windows"):
            WindowsCapture()
