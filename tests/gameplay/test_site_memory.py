"""Check placement preferences across real Run resets without touching Roblox."""

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from unittest.mock import patch

from aa_cli.cli import Shell
from aa_cli.config.fixed import normalized
from aa_cli.config.settings import Settings
from aa_cli.gameplay.live import Run
from aa_cli.gameplay.recovery import complete_match
from aa_cli.gameplay.squad import Tower, Unit
from aa_cli.storage.site_memory import MAX_BOARDS, SiteMemory, lane_mask, manage_sites
from aa_cli.vision.board import LaneCoverage
from aa_cli.vision.field import MatchOver

LEVEL = "Snowy Town Infinite"
LEFT, RIGHT = (normalized((x, 300)) for x in (300, 500))
LANE = {(x, 39) for x in range(22, 84)}


class PlacementHistory(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.memory = SiteMemory.load(self.root)
        self.run = Run(Settings.load(self.root), LEVEL, Event(), mode="repeat")
        self.run.site_memory = self.memory
        self.board()

    def board(self, lane=LANE):
        run = self.run
        run.visual_mode = True
        run.sites = [LEFT, RIGHT]
        run.units = {1: Unit("Zombie", "ground")}
        run.coverage = LaneCoverage(lane, (104, 78), run.sites)

    def remember(self):
        self.run.record_tower(1, RIGHT)
        complete_match(self.run, MatchOver("Victory"))
        self.run.reset_match()
        self.board()

    def test_result_biases_a_fresh_legal_shortlist_after_replay_and_restart(self):
        run = self.run
        self.assertEqual(run.next_site(1), LEFT)
        self.remember()
        self.assertEqual(run.next_site(1), RIGHT)
        run.site_memory = SiteMemory.load(self.root)
        run.units = {3: Unit("Zombie (Shiny)", "ground")}
        self.assertEqual(run.next_site(3), RIGHT)
        self.assertFalse(run.used or run.manager.towers or run.placed)
        run.sites[1] = normalized((506, 300))
        self.assertEqual(run.next_site(3), run.sites[1])
        run.sites[1] = normalized((536, 300))
        self.assertEqual(run.next_site(3), LEFT)

    def test_memory_does_not_bypass_rejections_spacing_or_coverage(self):
        self.remember()
        run = self.run
        self.assertEqual(run.next_site(1, {RIGHT}), LEFT)
        run.rejected[1].add(RIGHT)
        self.assertEqual(run.next_site(1), LEFT)
        run.rejected[1].clear()
        run.used.add(RIGHT)
        self.assertEqual(run.next_site(1), LEFT)
        run.used.clear()
        run.coverage.confirm(RIGHT)
        self.assertEqual(run.next_site(1), LEFT)
        run.coverage.covered.clear()
        run.placement_stalls[1] = 2
        self.assertEqual(run.next_site(1), LEFT)

    def test_disallow_different_stage_terrain_card_and_camera(self):
        self.remember()
        run = self.run
        run.level = "Ant Kingdom Infinite"
        self.assertEqual(run.next_site(1), LEFT)
        run.level = LEVEL
        run.units[1].name = "Zombie (Evolved)"
        self.assertEqual(run.next_site(1), LEFT)
        run.units[1] = Unit("Zombie", "hybrid")
        self.assertEqual(run.next_site(1), LEFT)
        self.board({(x, 40) for x, _ in LANE})
        self.assertEqual(run.next_site(1), LEFT)
        self.board(LANE - {(23, 39), (71, 39)})
        # Removing a cell within reach of RIGHT costs 1/18 of its score.
        self.assertEqual(run.next_site(1), LEFT)
        self.board(LANE - {(23, 39), (82, 39)})
        self.assertEqual(run.next_site(1), RIGHT)

    def test_only_verified_hill_platforms_are_candidates(self):
        self.run.units[1].terrain = "hill"
        self.remember()
        self.run.units[1].terrain = "hill"
        self.assertIsNone(self.run.next_site(1))
        self.run.platforms[1] = [LEFT]
        self.assertEqual(self.run.next_site(1), LEFT)
        self.run.platforms[1].append(RIGHT)
        self.assertEqual(self.run.next_site(1), RIGHT)

    def test_no_training_from_ambiguous_interrupted_or_unreadable_placements(self):
        run = self.run
        run._remember_press(1, RIGHT, None)
        run.save_match("Interrupted")
        self.assertFalse(self.memory.path.exists())
        complete_match(run, MatchOver("Defeat"))
        self.assertFalse(self.memory.path.exists())
        self.assertEqual(lane_mask(None), 0)
        for unit in (Unit(), Unit("unknown"), Unit("Commander")):
            self.memory.remember(LEVEL, run.coverage, [Tower(1, RIGHT)], {1: unit})
        self.assertFalse(self.memory.path.exists())

    def test_limit_boards_and_persist_preferences(self):
        with patch.object(self.memory, "save"):
            for i in range(MAX_BOARDS + 3):
                self.memory.remember(str(i), self.run.coverage, [Tower(1, RIGHT)], self.run.units)
        self.memory.save()
        data = SiteMemory.load(self.root)
        self.assertEqual(len(data.boards), MAX_BOARDS)
        self.assertIsNone(data.match("0", self.run.coverage))
        self.assertIsNotNone(data.match(str(MAX_BOARDS), self.run.coverage))

    def test_damaged_or_unwritable_history_never_stops_play(self):
        self.memory.path.write_text('{"version": 1, "boards": 3}')
        with self.assertLogs("aa_cli.storage.site_memory", level="WARNING"):
            memory = SiteMemory.load(self.root)
            self.assertFalse(memory.enabled)
            with patch.object(self.memory, "save", side_effect=OSError):
                self.remember()
        self.assertEqual(self.run.completed, 1)
        self.assertEqual(self.memory.path.read_text(), '{"version": 1, "boards": 3}')

    def test_commands_disable_without_erasing_and_clear_only_sites(self):
        self.remember()
        shell = Shell(self.run.settings)
        self.addCleanup(shell.close)
        self.assertIn("1 site", shell.execute(["sites"]))
        self.assertIn("off", shell.execute(["sites", "off"]))
        self.run.site_memory = SiteMemory.load(self.root)
        self.assertEqual(self.run.next_site(1), LEFT)
        self.assertIn("1 site", shell.execute(["sites", "on"]))
        self.assertIn("0 sites", shell.execute(["sites", "clear"]))
        self.assertTrue((self.root / "config.toml").exists())
        with self.assertRaises(ValueError):
            manage_sites(self.root, ["unknown"])
