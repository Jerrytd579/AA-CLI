"""Exercise recovery when summons, movement or a changing overlay obscures a match."""

import unittest
from threading import Event
from unittest.mock import Mock, patch

from aa_cli.gameplay.live import Run
from aa_cli.gameplay.ritual import adapt, choice
from aa_cli.gameplay.squad import Unit
from aa_cli.modes.portal import repeat_portal
from aa_cli.vision.board import open_ground
from aa_cli.vision.reading import Word
from aa_cli.vision.results import result_button
from tests.support.files import REPORTS, gameplay_image


class Recovery(unittest.TestCase):
    def test_saved_challenges(self):
        for slot, unit in ((4, "Idol (Star)"), (6, "Bulby")):
            run = Run(None, "Challenge", Event())
            run.visual_mode = True
            run.units = {slot: Unit(unit, "ground")}
            with gameplay_image(REPORTS / f"challenge{slot}.png") as f:
                sites = open_ground(f, [], [(0.5, 0.5)])
            run.sites = sites
            run.extra_sites[slot] = sites
            run.placement_stalls[slot] = 6
            run.crowded_sites.add(sites[0])
            picks = set()
            for _ in range(12):
                p = run.next_site(slot, picks)
                self.assertIn(p, sites)
                self.assertNotIn(p, run.crowded_sites | picks)
                picks.add(p)
            run.refusal(slot, p, "funds")
            self.assertEqual(run.placement_stalls[slot], 5)

    def test_wheels(self):
        from aa_cli.vision.reading import Reader

        reader = Reader()
        root = REPORTS
        with (
            gameplay_image(root / "adaptation.png") as frame,
            gameplay_image(root / "after-adapt.png") as cleared,
        ):
            self.assertEqual(choice(frame, reader), ("Divine Wings", (183 / 800, 359 / 600)))
            self.assertIsNone(choice(cleared, reader))
            run = Run(None, "Shibuya District Infinite", Event())
            run.reader = reader
            run.refresh_priority_unit(5, frame)
            self.assertEqual(run.units[5].name, "C.E.O.")
            for stem, label in (("Heavenly", "Heavenly Force"), ("Adapted", "Adapted Slash")):
                with gameplay_image(root / f"next-{stem}.png") as later:
                    self.assertEqual(choice(later, reader)[0], label)
            run = Mock(recording=None, reader=reader)
            run.desktop.confirmed_click.side_effect = lambda p, check: check(cleared)
            self.assertFalse(adapt(run, frame))

    def test_auto_transfer(self):
        from aa_cli.navigation.party import travelling
        from aa_cli.vision.reading import Reader

        with gameplay_image(REPORTS / "transfer.png") as f:
            self.assertTrue(travelling(f, Reader()))

    def test_portal_results(self):
        words = [Word("Return to Lobby", 0.3, 0.2), Word("Pick Another Portal", 0.7, 0.2)]
        self.assertEqual(result_button(words), ("pick", (0.7, 0.2)))
        self.assertIsNone(result_button([Word("Replay", 0.5, 0.2)]))
        run = Mock(mode="play", level="Puppet Portal")
        repeat_portal(run, result_button(words))
        run.desktop.confirmed_click.assert_not_called()
        from aa_cli.modes.portal import verified_select
        from aa_cli.vision.reading import Reader
        from aa_cli.vision.results import portal_strip

        root = REPORTS
        reader = Reader()
        run.mode = "repeat"
        run.reader = reader
        run.clock.side_effect = range(0, 500, 5)
        with (
            gameplay_image(root / "portal-end.png") as end,
            gameplay_image(root / "portal-picker.png") as inventory,
            gameplay_image(root / "portal-picked.png") as picked,
            gameplay_image(root / "portal-hover.png") as hover,
        ):
            target = (331 / 800, 386 / 600)
            self.assertTrue(verified_select(picked, reader, run.level, target))
            self.assertFalse(verified_select(hover, reader, "Eclipse Portal", target))
            self.assertFalse(verified_select(inventory, reader, run.level, target))
            frames = iter([end, hover])
            run.desktop.confirmed_click.side_effect = lambda p, check: check(next(frames))
            run.desktop.capture.side_effect = [inventory, end, end]
            with (
                patch("aa_cli.modes.portal.select_portal", return_value=target) as select,
                patch("aa_cli.vision.ballot.ballot", side_effect=[None, ("start", None)]),
            ):
                repeat_portal(run, portal_strip(end, reader))
                select.assert_called_once_with(run, "Puppet Portal", next_portal=True)
                self.assertEqual(run.desktop.confirmed_click.call_count, 2)
                self.assertTrue(run.prestart)

    def test_crowded_field_requires_fixed_terrain(self):
        from PIL import ImageChops

        for n in (4, 6):
            run = Run(None, "Challenge", Event())
            run.visual_mode = True
            with gameplay_image(REPORTS / f"challenge{n}.png") as f:
                run.map_frame = f.convert("RGB")
            run.reference = None
            with patch("aa_cli.gameplay.observation.stable_preview", return_value=False):
                self.assertTrue(run.preview_stable(run.map_frame, run.map_frame.copy()))
                shifted = ImageChops.offset(run.map_frame, 22, 12)
                self.assertFalse(run.preview_stable(run.map_frame, shifted))
                self.assertFalse(run.preview_stable(shifted, shifted.copy()))
