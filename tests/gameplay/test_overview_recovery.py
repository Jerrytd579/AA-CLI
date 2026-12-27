"""Exercise drawer recovery when combat effects hide the F or the first press is missed."""

import unittest
from unittest.mock import Mock, patch

from PIL import ImageDraw

from aa_cli.gameplay import audit
from aa_cli.gameplay.overview import arrow, overview_visible, rows
from aa_cli.vision.field import MatchOver
from tests.support.overview import setup_game


class CloseOverview(unittest.TestCase):
    def setUp(self):
        self.run, self.ui = setup_game()
        self.ui.opened = True
        self.visible = self.ui.capture()
        self.ui.opened = False
        self.closed = self.ui.capture()

    def obscured(self):
        frame = self.visible.copy()
        draw = ImageDraw.Draw(frame)
        draw.rectangle((473, 275, 513, 325), fill="#79e9ff")
        draw.rectangle((550, 49, 774, 88), fill="black")
        for x in range(560, 762, 8):
            draw.rectangle((x, 58, x + 5, 80), fill="#ffb900")
        return frame

    def test_covered_f_still_requires_the_title_and_cards(self):
        frame = self.obscured()
        self.assertIsNone(arrow(frame, True))
        self.assertTrue(overview_visible(frame, self.ui))
        self.assertEqual(len(rows(frame)), 4)
        with patch.object(self.ui, "line", return_value="Other menu"):
            self.assertFalse(overview_visible(frame, self.ui))
        frame.paste("black", (518, 94, 800, 438))
        self.assertFalse(overview_visible(frame, self.ui))

    def test_missed_first_click_rechecks_then_targets_the_center_only(self):
        frame = self.obscured()
        clicks = []

        def click(point, verify, **options):
            self.assertTrue(verify(frame))
            clicks.append(point)
            return True

        self.ui.confirmed_click = click
        self.ui.capture = lambda: frame if len(clicks) < 2 else self.closed
        self.assertIs(self.run.overview.close(), self.closed)
        self.assertEqual(clicks, [(501 / 800, 0.5), (493 / 800, 0.5)])

    def test_delayed_close_during_hover_cannot_reopen(self):
        def click(point, verify, **options):
            self.assertFalse(verify(self.closed))
            return False

        self.ui.confirmed_click = Mock(side_effect=click)
        self.run.overview.close(self.visible)
        self.ui.confirmed_click.assert_called_once()

    def test_unexpected_overview_returns_to_field_in_same_phase(self):
        self.run.phase = "abilities"
        self.ui.opened = True
        self.run.read()
        self.assertEqual(self.ui.actions, ["close"])
        self.assertEqual(self.run.phase, "abilities")

    def test_results_interrupt_closing_without_clicking(self):
        self.ui.confirmed_click = Mock()
        self.run.check_match_end = Mock(side_effect=MatchOver("Victory"))
        with self.assertRaises(MatchOver):
            self.run.overview.close(self.visible)
        self.ui.confirmed_click.assert_not_called()

    def test_audit_cleanup_preserves_maxed_copies_and_prior_phase(self):
        self.ui.opened = True
        self.ui.aim = self.ui.nudge = Mock()
        self.run.phase = "abilities"
        self.run.manager.towers = [Mock(maxed=True)]
        with patch.object(audit, "scan", return_value=True):
            self.assertTrue(audit.verify(self.run))
        self.assertEqual(self.ui.actions, ["close"])
        self.assertTrue(self.run.manager.towers[0].maxed)
        self.assertEqual(self.run.phase, "abilities")
        self.assertFalse(self.run.final_audit)
