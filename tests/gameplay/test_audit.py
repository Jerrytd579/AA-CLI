"""Check how overlapping pages of unit cards map back to individually placed copies."""

from unittest import TestCase
from unittest.mock import Mock, patch

from PIL import Image

from aa_cli.gameplay import audit
from aa_cli.gameplay.direct import same_unit
from aa_cli.gameplay.squad import Tower
from aa_cli.vision.field import HudPending
from tests.support.files import REPORTS


class UpgradeAudit(TestCase):
    def test_overlapping_pages_with_clipped_and_hidden_cards(self):
        # Button centers from Magic Town, including the hovered top page.
        centers = [
            (129, 217, 305, 393),
            (117, 205, 293, 381),
            (193, 281, 369),
            (181, 269, 357),
            (115, 203, 291, 379),
        ]
        pages = [
            [(x, y) for y in ys for x in (624, 754) if (p, x, y) not in {(0, 754, 305), (4, 754, 379)}]
            for p, ys in enumerate(centers)
        ]
        run = Mock(recording=None, audit_capture=False, card_counts={1: (1, 1), 2: (2, 2)})
        run.manager.towers = [Tower(3, (i / 20, 0.5)) for i in range(12)]
        run.placed = {3: 12}
        run.overview.drawer.return_value = 0
        with (
            patch.object(audit, "scroll", side_effect=[0, 1, 2, 3, 4, 4] * 3),
            patch.object(audit, "same_page", side_effect=lambda a, b: a == b),
            patch.object(audit, "rows", side_effect=pages.__getitem__),
            patch.object(audit, "available", return_value=False),
            patch.object(audit, "upgrade_cost", return_value=0) as price,
        ):
            self.assertTrue(audit.scan(run))
            self.assertEqual(price.call_count, 15)
            self.assertEqual(run.audited_max, {1: 1, 2: 2, 3: 12})
            price.side_effect = lambda p, r, x, y: None if audit.card_index(x, y, p, 15) == 4 else 0
            self.assertIsNone(audit.scan(run))
            price.side_effect = None
            pages[-1].pop()
            self.assertIsNone(audit.scan(run))

    def test_failed_scroll_cannot_dispute_confirmed_towers(self):
        run = Mock(phase="abilities", recording=None, card_counts={}, placed={1: 1})
        run.manager.towers = [Tower(1, (0.4, 0.5), maxed=True)]
        with patch.object(audit, "scroll", side_effect=HudPending("Overview scroll interrupted")):
            self.assertIsNone(audit.verify(run))
        self.assertEqual(run.phase, "abilities")
        self.assertFalse(run.final_audit)
        run.overview.drawer.assert_called_with(False)
        self.assertTrue(run.manager.towers[0].maxed)

    def test_unsettled_scroll(self):
        with self.assertRaises(HudPending):
            audit.card_index(624, 155, 1, 15)

    def test_later_bad_row_does_not_erase_an_outstanding_upgrade(self):
        run = Mock(phase="abilities", recording=None, card_counts={}, placed={1: 2})
        run.manager.towers = []
        with (
            patch.object(audit, "scroll"),
            patch.object(audit, "same_page", return_value=True),
            patch.object(audit, "rows", return_value=[(624, 129), (754, 155)]),
            patch.object(audit, "available", return_value=True),
            patch.object(audit, "buy") as buy,
            patch.object(audit, "upgrade_cost", return_value=None),
        ):
            self.assertIs(audit.verify(run), False)
        buy.assert_called_once()
        run.overview.drawer.assert_called_with(False)

    def test_live_names(self):
        self.assertTrue(same_unit("zombiorisan", "zombierisen"))
        self.assertFalse(same_unit("zombiorisan", "abyssaleel"))
        self.assertFalse(same_unit("shadowsorcererritual", "shadowsorcerer"))

    def test_available_card_prevents_completion(self):
        run = Mock(recording=None, audit_capture=False, card_counts={})
        run.manager.towers = [Tower(1, (0.4, 0.5))]
        run.placed = {1: 1}
        with (
            patch.object(audit, "scroll"),
            patch.object(audit, "same_page", return_value=True),
            patch.object(audit, "rows", return_value=[(624, 129)]),
            patch.object(audit, "available", return_value=True),
            patch.object(audit, "upgrade_cost", return_value=None),
            patch.object(audit, "buy") as buy,
        ):
            self.assertIs(audit.scan(run), False)
            buy.assert_called_once()

    def test_magic_town_captures(self):
        paths = [REPORTS / f"audit28-{n}.png" for n in range(5)]
        if not all(p.exists() for p in paths):
            self.skipTest("Local Magic Town frames unavailable")
        seen = set()
        for i, path in enumerate(paths):
            with Image.open(path) as frame:
                seen.update(audit.card_index(x, y, i, 15) for x, y in audit.rows(frame))
        self.assertEqual(seen, set(range(15)))

    def test_ritual_cyan_hover(self):
        from aa_cli.gameplay.direct import upgrade_ready

        path = REPORTS / "magic-fusion.jpg"
        if not path.exists():
            self.skipTest("Local Ritual capture unavailable")
        with Image.open(path) as frame:
            self.assertTrue(upgrade_ready(frame.crop((1, 31, 801, 631))))

    def test_magic_town_final_max_labels(self):
        from aa_cli.vision.reading import Reader

        root = REPORTS
        paths = {0: root / "verified28-32.png", 4: root / "verified28-29.png"}
        if not all(p.exists() for p in paths.values()):
            self.skipTest("Local final frames unavailable")
        # The first eight and final seven cards are disjoint for this roster.
        reader = Reader()
        seen = set()
        for page in (0, 4):
            with Image.open(paths[page]) as frame:
                for x, y in audit.rows(frame):
                    self.assertEqual(audit.upgrade_cost(frame, reader, x, y), 0)
                    seen.add(audit.card_index(x, y, page, 15))
        self.assertEqual(seen, set(range(15)))
