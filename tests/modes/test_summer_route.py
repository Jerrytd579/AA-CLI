"""Exercise the Summer pier and the handoff to the existing party controls."""

from unittest import TestCase
from unittest.mock import Mock, patch

from PIL import Image

from aa_cli.gameplay.resume import allowed_views, enter_with_recovery, stable_view
from aa_cli.modes import summer
from aa_cli.navigation.lobby import center_modal
from aa_cli.navigation.movement import WalkBlocked
from tests.support.clock import navigation_clock
from tests.support.events import EventDesktop, EventReader, event_mode, lobby
from tests.support.windows import Machine


def pier(x=318):
    """Draw the sign rim and gold ring, with dark ground covering part of the view."""
    frame = lobby()
    frame.paste((14, 17, 24), (226, 166, 400, 419))
    frame.paste((245, 242, 192), (x - 57, 169, x + 58, 175))
    frame.paste((240, 186, 69), (x - 72, 226, x + 73, 235))
    return frame


class SummerRoute(TestCase):
    def test_dark_pier_keeps_forward_down_through_the_turn_until_a_real_panel(self):
        landing, dialog = pier(), event_mode()
        self.assertTrue(center_modal(landing))
        self.assertEqual(summer.portal_center(landing), 318)
        dialog.paste((13, 13, 13), (189, 192, 611, 408))
        m = Machine()
        m.run.level = "Summer Hunt"
        m.run.reader = EventReader()
        m.on_frame = lambda: dialog if m.time >= 4.7 else landing
        with (
            navigation_clock(lambda: m.time),
            patch("aa_cli.desktop.driver.ImageGrab.grab", side_effect=m.capture),
        ):
            summer.approach(m.run)
        self.assertFalse(m.held)
        self.assertEqual(m.d.last_walk["pressed"], ["W", "A"])
        self.assertEqual(m.d.last_walk["released"], ["A", "W"])
        self.assertGreaterEqual(m.d.last_walk["hold_ms"], 3700)
        self.assertLess(m.d.last_walk["hold_ms"], 4300)

    def test_a_badge_or_floor_alone_cannot_authorize_walking(self):
        blocked = pier()
        blocked.paste("black", (226, 260, 574, 403))
        self.assertIsNotNone(summer.portal_center(blocked))
        self.assertTrue(center_modal(blocked, on_path=True))
        for y in (169, 226):
            partial = pier()
            partial.paste("black", (185, y, 475, y + 12))
            self.assertIsNone(summer.portal_center(partial))
        desk = EventDesktop("Summer Hunt", blocked)
        desk.capture = Mock(side_effect=[Image.new("RGB", (800, 600)), blocked, partial, event_mode()])
        summer.approach(desk.run)
        desk.walk.assert_not_called()
        self.assertFalse(desk.presses)

    def test_a_short_walk_corrects_from_the_current_sign_then_stops(self):
        desk = EventDesktop("Summer Hunt", pier())
        desk.capture = Mock(side_effect=[pier(), pier(290), pier(482), event_mode()])

        def finish_steps(keys, seconds, *, next_leg, stop_when):
            if next_leg:
                while next_leg(pier(), seconds):
                    pass

        desk.walk.side_effect = finish_steps
        summer.approach(desk.run)
        self.assertEqual([c.args[0] for c in desk.walk.call_args_list], ["W", "WA", "WD"])
        self.assertFalse(desk.presses)

    def test_unconfirmed_landing_returns_to_recovery_without_a_blind_walk(self):
        desk = EventDesktop("Summer Hunt", lobby())
        with self.assertRaises(WalkBlocked):
            summer.approach(desk.run)
        self.assertLess(desk.time, 16)
        desk.walk.assert_not_called()
        self.assertFalse(desk.presses)

    def test_late_selector_needs_two_fresh_reads_and_no_second_teleport(self):
        desk = EventDesktop("Summer Hunt", event_mode(), multiplayer=True)
        run = desk.run
        allowed = allowed_views(run, 0, entry=True, selector=False)
        desk.capture = Mock(side_effect=[event_mode(), lobby()])
        self.assertIsNone(stable_view(run, allowed, desk.box[2:]))
        desk.capture = Mock(return_value=event_mode())

        def retry(session):
            if not desk.capture.called:
                raise WalkBlocked("Menu was late")
            summer.enter(session)

        with patch("aa_cli.navigation.party.join_public", return_value=True) as join:
            enter_with_recovery(run, retry)
        join.assert_called_once_with(run)
        self.assertGreaterEqual(desk.capture.call_count, 4)
        desk.walk.assert_not_called()
        self.assertFalse(desk.presses)
