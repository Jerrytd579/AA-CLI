"""Exercise the Summer pier and the handoff to the existing party controls."""

from unittest import TestCase
from unittest.mock import Mock, patch

from PIL import Image, ImageDraw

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


def near_ring(x=400):
    """Show the gold circle lower in the 800 × 600 view, with the sign above the camera."""
    frame = lobby()
    frame.paste((14, 17, 24), (226, 166, 400, 419))
    ImageDraw.Draw(frame).ellipse((x - 126, 280, x + 126, 359), outline=(250, 200, 40), width=12)
    return frame


def circle_at_sign():
    """Hide the center of the pad and leave gold arcs on both sides of a wide sign."""
    frame = lobby()
    frame.info["labels"][(184, 15, 619, 50)] = "Summer Hunt"
    frame.paste((250, 240, 196), (260, 148, 556, 155))
    frame.paste((242, 182, 59), (142, 240, 237, 288))
    frame.paste((242, 182, 59), (563, 240, 655, 288))
    return frame


class SummerRoute(TestCase):
    def test_lobby_sign_is_not_a_battle_and_resumes_at_the_circle(self):
        """The avatar blocks the middle of the pad. Skip the long diagonal from spawn."""
        frame = circle_at_sign()
        desk = EventDesktop("Summer Hunt", frame, multiplayer=True)
        run = desk.run
        self.assertFalse(summer.active(frame, run.reader))
        self.assertEqual(summer.portal_view(frame), (407, True))
        allowed = allowed_views(run, 0, entry=True, selector=False)
        self.assertEqual(stable_view(run, allowed, desk.box[2:]), ("summer", "circle"))
        desk.capture = Mock(side_effect=[frame, frame, event_mode(), event_mode()])
        with patch("aa_cli.navigation.party.join_public", return_value=True) as join:
            summer.enter(run)
        join.assert_called_once_with(run)
        desk.walk.assert_called_once()
        self.assertEqual(desk.walk.call_args.args, ("W", 0.5))
        self.assertFalse(desk.presses)

    def test_one_arc_an_unnamed_sign_and_a_menu_cannot_restart_the_walk(self):
        reader = EventReader()
        partial = circle_at_sign()
        partial.paste("black", (563, 240, 655, 288))
        self.assertFalse(summer.at_circle(partial, reader))
        unnamed = circle_at_sign()
        del unnamed.info["labels"][(184, 15, 619, 50)]
        self.assertFalse(summer.at_circle(unnamed, reader))
        menu = circle_at_sign()
        menu.info["labels"].update(event_mode().info["labels"])
        desk = EventDesktop("Summer Hunt", menu, multiplayer=True)
        with patch("aa_cli.navigation.party.join_public", return_value=True) as join:
            summer.enter(desk.run)
        join.assert_called_once_with(desk.run)
        desk.walk.assert_not_called()

    def walk_to_menu(self, scene, distance):
        """Advance the avatar only while W is down. Keep text reads outside the hold."""
        m = Machine()
        m.run.level = "Summer Hunt"
        reader, dialog = EventReader(), event_mode()
        traveled = previous = 0.0

        def advance():
            nonlocal traveled, previous
            if "W" in m.held:
                traveled += m.time - previous
            previous = m.time

        def read(*args):
            self.assertFalse(m.held)
            return reader.line(*args)

        m.run.reader.line.side_effect = read
        m.on_tick = advance
        m.on_frame = lambda: dialog if traveled >= distance else scene(traveled)
        with (
            navigation_clock(lambda: m.time),
            patch("aa_cli.desktop.driver.ImageGrab.grab", side_effect=m.capture),
            patch.object(m.d, "walk", wraps=m.d.walk) as walk,
        ):
            summer.approach(m.run)
        walk.assert_called_once()
        self.assertFalse(m.held)
        self.assertEqual(m.d.last_walk["pressed"].count("W"), 1)
        self.assertEqual(m.d.last_walk["released"].count("W"), 1)
        self.assertGreaterEqual(traveled, distance)
        self.assertLessEqual(traveled, distance + 0.201)
        self.assertAlmostEqual(m.time, 1 + traveled)
        return m.d.last_walk

    def test_slow_arrival_steers_without_stopping_at_the_old_endpoint(self):
        left, right, ahead = pier(290), pier(482), pier(400)

        def scene(distance):
            if distance < 4.6:
                return left
            return right if distance < 5.1 else ahead

        walk = self.walk_to_menu(scene, 6.25)
        self.assertEqual(walk["pressed"], ["W", "A", "A", "D"])
        self.assertEqual(walk["released"], ["A", "A", "D", "W"])

    def test_circle_stays_in_view_when_the_sign_scrolls_off_the_top(self):
        landing, circle = pier(400), near_ring()
        self.assertIsNone(summer.portal_center(circle))
        self.assertTrue(center_modal(circle))
        walk = self.walk_to_menu(lambda distance: landing if distance < 3.6 else circle, 5.15)
        self.assertEqual(walk["pressed"], ["W", "A"])

    def test_one_obscured_sign_on_the_dark_pier_does_not_split_the_diagonal(self):
        landing, obscured = pier(), lobby()
        obscured.paste((14, 17, 24), (226, 166, 400, 419))
        self.assertTrue(center_modal(obscured))
        self.assertIsNone(summer.portal_center(obscured, near=318))
        walk = self.walk_to_menu(lambda d: obscured if 1.55 < d < 1.7 else landing, 3.85)
        self.assertEqual(walk["pressed"], ["W", "A"])

    def test_menu_during_extra_distance_releases_even_with_sign_and_icons_visible(self):
        landing = pier(400)
        overlay = landing.copy()
        overlay.paste("black", (226, 260, 574, 403))
        m = Machine()
        m.run.reader = EventReader()
        m.on_frame = lambda: landing if m.time < 6 else overlay if m.held else event_mode()
        with (
            navigation_clock(lambda: m.time),
            patch("aa_cli.desktop.driver.ImageGrab.grab", side_effect=m.capture),
        ):
            summer.approach(m.run)
        self.assertEqual(m.d.last_walk["hold_ms"], 5000)
        self.assertFalse(m.held)

    def test_stuck_at_a_visible_sign_has_one_bounded_hold(self):
        m = Machine()
        m.frame = pier(400)
        m.run.reader = EventReader()
        with (
            navigation_clock(lambda: m.time),
            patch("aa_cli.desktop.driver.ImageGrab.grab", side_effect=m.capture),
            patch.object(m.d, "walk", wraps=m.d.walk) as walk,
            self.assertRaises(WalkBlocked),
        ):
            summer.approach(m.run)
        walk.assert_called_once()
        self.assertLessEqual(m.time, 15)
        self.assertFalse(m.held)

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
        self.assertIsNone(summer.portal_center(near_ring(545), near=290))
        desk = EventDesktop("Summer Hunt", blocked)
        desk.capture = Mock(
            side_effect=[Image.new("RGB", (800, 600)), blocked, partial, near_ring(), event_mode()]
        )
        summer.approach(desk.run)
        desk.walk.assert_not_called()
        self.assertFalse(desk.presses)

    def test_interrupted_holds_resume_from_the_current_sign(self):
        desk = EventDesktop("Summer Hunt", pier())
        desk.capture = Mock(side_effect=[pier(), pier(290), pier(482), event_mode()])
        obscured = lobby()
        obscured.paste((14, 17, 24), (226, 166, 400, 419))

        def finish_steps(keys, seconds, *, next_leg, stop_when):
            # A recording keeps only accepted turns, even if a player
            # briefly crossed the sign at two different waypoints.
            if seconds == 1.4:
                for frame in (obscured, obscured, pier()):
                    keys, seconds, _lead = next_leg(frame, seconds)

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
