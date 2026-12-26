from fixture_support import gameplay_image
import threading
import unittest
from unittest.mock import Mock

from aa_cli.gameplay.live import Run
from aa_cli.gameplay.roster import printed_unit
from aa_cli.modes.stadium import LEVEL, base_sites, defend_center, continue_climb, result_action
from PIL import Image


class StadiumTests(unittest.TestCase):
    def test_windsong_over_move(self):
        from pathlib import Path
        from PIL import Image
        from aa_cli.vision.field import Reader
        from aa_cli.gameplay.commander import switch_state, switch_offset
        run = Run(None, LEVEL, threading.Event())
        run.reader = Reader()
        run.visual_mode = True
        run.initial = [object()]
        with gameplay_image(Path(__file__).parents[1]/"reports"/"wind-covered.png") as f:
            self.assertEqual(switch_offset(run,f), -30)
            self.assertEqual(switch_state(run,f), "off")
            self.assertTrue(run.placement_scan(f))
        with gameplay_image(Path(__file__).parents[1]/"reports"/"wind-hover.png") as f:
            self.assertEqual(switch_state(run,f), "off")
        with gameplay_image(Path(__file__).parents[1]/"reports"/"wind-on.png") as f:
            self.assertEqual(switch_state(run,f), "on")
        with gameplay_image(Path(__file__).parents[1]/"reports"/"retry11.png") as f:
            self.assertEqual(result_action(f,run.reader), (11,"retry"))


        with gameplay_image(Path(__file__).parents[1]/"reports"/"retry16.png") as f:
            self.assertEqual(result_action(f,run.reader), (16,"retry"))

    def test_coverage_before_supports(self):
        r = Run(None, LEVEL, threading.Event())
        r.visual_mode = True
        r.initial = [Mock(slot=s) for s in range(1,6)]
        r.units = {i: printed_unit(name) for i,name in enumerate(
            ("Zombie","Windsong","Bulby","Shadow Sorcerer","C.E.O."),1)}
        r.capped.add(1)
        self.assertEqual(r.remaining_slots()[0],4)
        r.placed[4] = 1
        self.assertEqual(r.remaining_slots()[0],2)
        r.unresolved_click = (4,(.5,.5),(0,1))
        self.assertEqual(r.remaining_slots()[0],4)

    def test_windsong_arrow(self):
        from pathlib import Path
        from aa_cli.gameplay.commander import windsong_portrait
        for name, expected in (("wind-arrow", True), ("wind-on", True), ("stadium-upgrade-hover", False)):
            with gameplay_image(Path(__file__).parents[1]/"reports"/(name + ".png")) as f:
                self.assertEqual(windsong_portrait(f), expected)

    def test_stadium_upgrade_hover(self):
        from pathlib import Path
        from aa_cli.gameplay.direct import panel, upgrade_ready
        with gameplay_image(Path(__file__).parents[1]/"reports"/"stadium-gold.png") as f:
            self.assertTrue(panel(f) and upgrade_ready(f))
        with gameplay_image(Path(__file__).parents[1]/"reports"/"stadium-upgrade-hover.png") as f:
            self.assertTrue(panel(f))
            self.assertTrue(upgrade_ready(f))
            f.paste((48,48,48),(150,366,268,402))
            self.assertFalse(upgrade_ready(f))

    def test_live_floor_six_hover(self):
        from pathlib import Path
        from PIL import Image
        from aa_cli.vision.field import Reader
        from aa_cli.modes.stadium import floor_number, screen
        reader = Reader()
        for state in ("plain", "old", "edge", "inside"):
            with gameplay_image(Path(__file__).parents[1]/"reports"/f"floor6-{state}.png") as f:
                self.assertEqual(screen(reader, f), "climb")
                self.assertEqual(floor_number(reader, f), 6)

    def test_climb_button_missing_digit_needs_matching_heading_and_row(self):
        from aa_cli.modes.stadium import floor_number
        from aa_cli.vision.field import Word
        from unittest.mock import patch
        reader = Mock()
        reader.line.return_value = "Climb Floor"
        labels = [Word("Floor4(Climb)",303/800,228/600),
                  Word("climb:Floor4",203/800,255/600),
                  Word("ClimbFloor4",406/800,394/600)]
        with patch("aa_cli.modes.stadium.region_words", return_value=labels):
            self.assertEqual(floor_number(reader,None),4)
            labels[1] = Word("climb:Floor5",203/800,255/600)
            self.assertIsNone(floor_number(reader,None))

    def test_every_team_finishes_placement_before_upgrading(self):
        from aa_cli.gameplay.direct import upgrade
        from aa_cli.gameplay.squad import Tower
        from unittest.mock import patch
        for level in (LEVEL, "Shibuya District Infinite", "Walled City Act 1"):
            for slots in ((1,2,3,4,5,6), (2,4,5)):
                run = Run(None, level, threading.Event())
                run.desktop = Mock()
                run.initial = [Mock(slot=s) for s in slots]
                run.capped.update(slots[:-1])
                run.placement_stalls[slots[-1]] = 20
                tower = Tower(slots[0],(.45,.55))
                with patch("aa_cli.gameplay.direct.select_panel", return_value=None) as select:
                    run.phase = "placing"
                    upgrade(run,tower)
                    run.phase = "abilities"
                    upgrade(run,tower)
                    select.assert_not_called()
                    run.capped.add(slots[-1])
                    upgrade(run,tower)
                    select.assert_called_once_with(run,tower,spending=True)

    def test_retry_checks_mode_and_fresh_solo_count(self):
        run = Run(None, LEVEL, threading.Event())
        run.solo = True
        run.desktop = Mock()
        frame = Image.new("RGB", (800,600))
        run.reader = Mock()
        run.reader.line.side_effect = ["Heaven's Stadium Climb: Floor 12","Retry","Return to lobby"]
        self.assertEqual(result_action(frame,run.reader),(12,"retry"))
        with self.assertRaises(ValueError):
            continue_climb(run,(12,"retry"))
        run.desktop.confirmed_click.assert_not_called()
        run.mode = "repeat"
        run.reader.line.side_effect = ["Heaven's Stadium Climb: Floor 12","Retry","Return to lobby","Waiting for Players: 0/2"]
        run.desktop.confirmed_click.side_effect = lambda point, guard, **kw: guard(frame)
        with self.assertRaises(ValueError):
            continue_climb(run,(12,"retry"))

    def test_hill_unit_never_uses_ground_fallback(self):
        for level in (LEVEL, "Shibuya District Infinite"):
            run = Run(None, level, threading.Event())
            run.visual_mode = True
            run.sites = base_sites()
            run.hills = [(.5,.47)]
            run.units[2] = printed_unit("Carrot (Ultra)")
            run.placement_stalls[2] = 8
            self.assertEqual(run.units[2].terrain, "hill")
            self.assertEqual(printed_unit("Cerret (ultra)").terrain, "hill")
            self.assertIsNone(run.next_site(2))
            pad = (.525,.32)
            run.platforms[2] = [pad]
            self.assertEqual(run.next_site(2), pad)
            self.assertIsNone(run.next_site(2, {pad}))
            run.used.add(pad)
            self.assertIsNone(run.next_site(2))

    def test_center_spacing(self):
        sites = base_sites()
        p = defend_center(sites, [])
        q = defend_center(sites, [Mock(point=p)])
        self.assertLess((p[0]-.5)*(q[0]-.5)+(p[1]-.5)*(q[1]-.5), 0)
