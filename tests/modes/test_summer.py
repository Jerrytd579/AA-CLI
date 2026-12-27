"""Exercise card voting, interruptions and returning to play across Summer Hunt layouts."""

import unittest

from PIL import Image

from aa_cli.config.plan import Plan
from aa_cli.modes.summer import offers, pick, prompt, settled
from aa_cli.vision.reading import Reader
from tests.support.files import FIXTURES, REPORTS, gameplay_image


class SummerCards(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.reader = Reader()

    def ballot(self, name):
        with gameplay_image(FIXTURES / f"summer-{name}.png") as image:
            frame = image.convert("RGB")
        self.assertTrue(prompt(frame, self.reader))
        self.assertEqual(settled(frame), name != "sliding")
        return frame

    def test_wait_for_final_card(self):
        self.ballot("sliding")

    def test_rescaled_navy_vote_waits_for_cards_then_returns_to_field(self):
        from unittest.mock import Mock

        from aa_cli.modes.summer import timer_visible, vote

        with gameplay_image(FIXTURES / "summer-navy-opening.png") as f:
            opening = f.convert("RGB")
        self.assertTrue(timer_visible(opening))
        self.assertTrue(prompt(opening, self.reader))
        self.assertFalse(settled(opening))
        clear = self.ballot("mountain")
        blank = Image.new("RGB", opening.size, (20, 20, 20))
        self.assertFalse(timer_visible(blank))
        run = Mock(reader=self.reader, plan=Plan(), preview_base=None)
        run.clock.return_value = 0
        run.desktop.capture.side_effect = [opening, clear, blank, blank, blank, blank]

        def choose(point, verify):
            self.assertEqual(run.desktop.capture.call_count, 2)
            self.assertFalse(verify(opening))
            return verify(clear)

        run.desktop.confirmed_click.side_effect = choose
        self.assertTrue(vote(run, opening))
        run.desktop.confirmed_click.assert_called_once()
        self.assertEqual(run.desktop.confirmed_click.call_args.args[0], (578 / 800, 0.59))

    def test_live_ballots(self):
        for name, expected in [
            ("arcane", ("arcane", 50, 578)),
            ("mana", ("mana", 50, 222)),
            ("tie", ("regen", 30, 578)),
            ("spellproof", ("range", 0, 578)),
        ]:
            with self.subTest(name=name):
                self.assertEqual(pick(offers(self.ballot(name), self.reader))[:3], expected)

    def test_override_and_restore(self):
        rows = offers(self.ballot("mana"), self.reader)
        plan = Plan().edit(["cards", "leyline"])
        self.assertEqual(pick(rows, plan.cards)[0], "leyline")
        self.assertEqual(Plan().edit(plan.commands()[0]), plan)
        self.assertEqual(plan.edit(["cards", "reset"]), Plan())
        self.assertEqual(pick(rows, Plan().edit(["cards", "pearls", "leyline"]).cards)[0], "mana")
        for tokens in [["unknown"], ["mana", "mana"]]:
            with self.assertRaises(ValueError):
                plan.edit(["cards", *tokens])

    def test_two_arcane_cards(self):
        rows = offers(self.ballot("storm"), self.reader)
        self.assertEqual(pick(rows)[:3], ("storm", 100, 222))
        self.assertEqual(pick(rows, Plan().edit(["cards", "arcane"]).cards)[:3], ("arcane", 50, 578))

    def test_starfall(self):
        rows = offers(self.ballot("starfall"), self.reader)
        self.assertEqual([row[0] for row in rows], ["wish", "stardust", "doomsday"])
        self.assertEqual(pick(rows)[:3], ("doomsday", 100, 578))
        self.assertEqual(pick(rows, Plan().edit(["cards", "stardust"]).cards)[2], 400)

    def test_multiple_tiers(self):
        rows = offers(self.ballot("tiers"), self.reader)
        self.assertEqual([row[1] for row in rows], [30, 70, 30])
        self.assertEqual(pick(rows)[:3], ("health", 30, 222))

    def test_live_three_button_victory(self):
        from aa_cli.modes.summer import find_point, replay_point

        with gameplay_image(REPORTS / "route49-victory.png") as window:
            frame = window.crop((1, 31, 801, 631)).convert("RGB")
        self.assertEqual(replay_point(frame, self.reader), (400, 120))
        self.assertEqual(find_point(frame, self.reader), (576, 120))
        frame.paste("black", (490, 96, 665, 144))
        self.assertIsNone(find_point(frame, self.reader))

    def test_four_button_results(self):
        from aa_cli.modes.summer import find_point, replay_point
        from aa_cli.navigation.party import solo_replay

        with gameplay_image(FIXTURES / "summer-results.png") as frame:
            self.assertEqual(replay_point(frame, self.reader), (312, 120))
            self.assertTrue(solo_replay(frame, self.reader))
            self.assertEqual(find_point(frame, self.reader), (488, 120))
            frame.paste("black", (402, 96, 570, 144))
            self.assertIsNone(find_point(frame, self.reader))
            frame.paste("black", (226, 96, 397, 143))
            self.assertIsNone(replay_point(frame, self.reader))

    def test_bulby_numbered_max_header(self):
        from aa_cli.gameplay.direct import maximum

        with gameplay_image(FIXTURES / "summer-bulby.png") as frame:
            self.assertTrue(maximum(frame, self.reader))
            frame.paste("black", (144, 232, 233, 255))
            self.assertFalse(maximum(frame, self.reader))

    def test_compressed_middle_card(self):
        rows = offers(self.ballot("small"), self.reader)
        self.assertEqual([row[0] for row in rows], ["yen", "attack", "regen"])
        self.assertEqual(pick(rows)[:3], ("regen", 30, 578))

    def test_result_action_commands(self):
        from aa_cli.gui.model import command

        self.assertEqual(command("summer", "Repeat", "Multiplayer"), "repeat summer --multiplayer")
        self.assertEqual(command("summer", "Once", "Multiplayer"), "summer --multiplayer")
        self.assertEqual(command("summer", "Repeat"), "repeat summer")

    def test_select_mode_prompt_from_pc(self):
        from aa_cli.navigation.party import find_match
        from aa_cli.vision.signals import mode_dialog

        with gameplay_image(FIXTURES / "summer-select-mode.png") as frame:
            self.assertTrue(mode_dialog(frame, self.reader))
            self.assertEqual(find_match(frame, self.reader), (400, 326))

    def test_solo_hover_keeps_friends_only_readable_and_rechecks_host(self):
        from unittest.mock import Mock, patch

        from aa_cli.config.fixed import reference_pixel
        from aa_cli.modes import summer

        run = Mock(multiplayer=False)
        run.clock.side_effect = range(12)
        prompt, host, playing = object(), object(), object()
        run.desktop.capture.side_effect = [prompt, prompt, host, playing]
        run.reader.return_value = []
        sent = []

        def click(point, verify):
            # Moving to the center used to conceal the lower word of
            # "Friends Only" on the hover frame in Navy Bay.
            x, y = reference_pixel(point)
            if not sent:
                self.assertTrue(341 <= x <= 365 and 356 <= y <= 365)
                self.assertFalse(verify(host))
                self.assertTrue(verify(prompt))
            else:
                self.assertFalse(verify(prompt))
                self.assertTrue(verify(host))
            sent.append((x, y))
            return True

        run.desktop.confirmed_click.side_effect = click
        with patch.multiple(
            summer,
            private=lambda f, r: f is prompt,
            host=lambda f, r: f is host,
            active=lambda f, r: f is playing,
            solo_vote=lambda f, r: f is playing,
        ):
            summer.enter(run)
        self.assertEqual(len(sent), 2)
        self.assertEqual(sent[-1], (400, 465))

    def test_public_entry_uses_find_match(self):
        from unittest import mock

        from aa_cli.modes import summer
        from aa_cli.navigation import party
        from aa_cli.vision import signals

        run = mock.Mock(multiplayer=True)
        run.clock.return_value = 0
        no = mock.patch.multiple(
            summer,
            host=mock.Mock(return_value=False),
            private=mock.Mock(return_value=False),
            active=mock.Mock(return_value=False),
        )
        with (
            no,
            mock.patch.object(signals, "mode_dialog", return_value=True),
            mock.patch.object(party, "join_public", return_value=True) as join,
        ):
            summer.enter(run)
        join.assert_called_once_with(run)
        run.desktop.confirmed_click.assert_not_called()

    def test_mountain_multiplayer_preview(self):
        from unittest.mock import Mock

        from aa_cli.modes.summer import vote

        frame = self.ballot("mountain")
        self.assertEqual(pick(offers(frame, self.reader))[:3], ("health", 30, 578))
        run = Mock(reader=self.reader, plan=Plan(), preview_base=frame)
        run.clock.return_value = 0
        run.desktop.confirmed_click.side_effect = lambda point, predicate: predicate(frame)
        blank = Image.new("RGB", frame.size)
        run.desktop.capture.side_effect = [frame, blank, blank, blank, blank]
        self.assertTrue(vote(run, frame))
        run.desktop.deselect.assert_called_once()
        self.assertEqual(run.desktop.confirmed_click.call_args.args[0], (578 / 800, 0.59))

    def test_close_zombie_before_reading_left_card(self):
        from unittest.mock import Mock

        from aa_cli.gameplay.direct import CLOSE, panel
        from aa_cli.modes.summer import vote

        frame = self.ballot("zombie")
        self.assertTrue(panel(frame))
        clear = self.ballot("starfall")
        blank = Image.new("RGB", frame.size)
        run = Mock(reader=self.reader, plan=Plan(), preview_base=None)
        run.clock.return_value = 0
        run.desktop.capture.side_effect = [clear, clear, blank, blank, blank, blank]
        run.desktop.confirmed_click.side_effect = lambda pt, valid, **kw: valid(
            frame if pt == CLOSE else clear
        )
        self.assertTrue(vote(run, frame))
        self.assertEqual(
            [c.args[0] for c in run.desktop.confirmed_click.call_args_list], [CLOSE, (578 / 800, 0.59)]
        )

    def test_bulby_hiding_the_first_offer_gets_a_second_close_before_voting(self):
        from unittest.mock import Mock

        from aa_cli.gameplay.direct import CLOSE, panel, selected_panel
        from aa_cli.modes.summer import CONFIRM_VOTE, vote

        clear = self.ballot("boss")
        covered = clear.copy()
        with gameplay_image(FIXTURES / "summer-bulby.png") as unit:
            covered.paste(unit.crop((0, 180, 296, 411)), (0, 180))
        # A targeting arrow can hide the red X. This can justify clearing
        # the panel but must never qualify the unit for an upgrade.
        covered.paste("black", (261, 213, 295, 241))
        self.assertFalse(panel(covered))
        self.assertTrue(selected_panel(covered))
        selected = self.ballot("boss-selected")
        blank = Image.new("RGB", clear.size)
        run = Mock(reader=self.reader, plan=Plan(), preview_base=None)
        run.clock.return_value = 0
        run.desktop.capture.side_effect = [covered, covered, clear, clear, selected, blank, blank]
        hovers = iter([covered, covered, clear, selected])

        def click(point, verify, **kwargs):
            if point == CLOSE:
                self.assertFalse(verify(clear))
            return verify(next(hovers))

        run.desktop.confirmed_click.side_effect = click
        self.assertTrue(vote(run, covered))
        points = [c.args[0] for c in run.desktop.confirmed_click.call_args_list]
        self.assertEqual(points, [CLOSE, (271 / 800, 230 / 600), (222 / 800, 0.59), CONFIRM_VOTE])

    def test_unresponsive_panel_leaves_two_usable_offers(self):
        from unittest.mock import Mock

        from aa_cli.modes.summer import timer_visible, vote

        covered = self.ballot("zombie")
        self.assertTrue(timer_visible(covered))
        blank = Image.new("RGB", covered.size)
        run = Mock(reader=self.reader, plan=Plan(), preview_base=None)
        run.clock.return_value = 0
        run.desktop.capture.side_effect = [covered] * 5 + [blank] * 3
        run.desktop.confirmed_click.side_effect = lambda pt, verify, **kw: verify(covered)
        self.assertTrue(vote(run, covered))
        points = [c.args[0] for c in run.desktop.confirmed_click.call_args_list]
        self.assertEqual(len(points), 3)
        self.assertEqual(points[-1], (400 / 800, 0.59))

    def test_vote_button_padding_is_bound_to_a_summer_prompt(self):
        from unittest.mock import Mock

        from aa_cli.modes.summer import CONFIRM_VOTE, timer_visible, vote_ready

        frame = Image.new("RGB", (800, 600))
        frame.paste((65, 220, 0), (281, 483, 397, 511))
        frame.paste((220, 0, 0), (412, 483, 528, 511))
        reader = Mock()
        self.assertFalse(vote_ready(frame, reader))
        # Black countdown, white heading, then three settled counters.
        frame.paste("white", (330, 156, 450, 164))
        for x in (222, 400, 578):
            frame.paste("white", (x - 3, 418, x + 3, 431))
        self.assertTrue(timer_visible(frame))
        self.assertTrue(vote_ready(frame, reader))
        self.assertTrue(285 < CONFIRM_VOTE[0] * 800 < 303 and 488 < CONFIRM_VOTE[1] * 600 < 507)
        frame.paste("black", (412, 483, 528, 511))
        self.assertFalse(vote_ready(frame, reader))
        reader.line.assert_not_called()

    def test_vote_retries_only_if_confirmation_persists(self):
        from unittest.mock import Mock

        from aa_cli.modes.summer import CONFIRM_VOTE, vote, vote_ready

        clear, selected = self.ballot("boss"), self.ballot("boss-selected")
        self.assertFalse(vote_ready(clear, self.reader))
        # Block both words as if the hand cursor or a game effect covers
        # them. The paired edges are sufficient only on the ballot.
        selected.paste("black", (314, 484, 366, 510))
        selected.paste("black", (434, 484, 509, 510))
        self.assertTrue(vote_ready(selected, self.reader))
        missing_cancel = selected.copy()
        missing_cancel.paste("black", (410, 480, 530, 514))
        self.assertFalse(vote_ready(missing_cancel, self.reader))
        blank = Image.new("RGB", clear.size)
        for frames, expected in [(1, 1), (2, 1), (4, 2)]:
            with self.subTest(frames=frames):
                run = Mock(reader=self.reader, plan=Plan(), preview_base=None)
                run.clock.return_value = 0
                run.desktop.capture.side_effect = [selected] * frames + [blank, blank]
                run.desktop.confirmed_click.side_effect = lambda pt, check: check(
                    selected if pt == CONFIRM_VOTE else clear
                )
                self.assertTrue(vote(run, clear))
                points = [c.args[0] for c in run.desktop.confirmed_click.call_args_list]
                self.assertEqual(points, [(222 / 800, 0.59)] + [CONFIRM_VOTE] * expected)

    def test_boss_bar_and_cosmic_override(self):
        rows = offers(self.ballot("boss"), self.reader)
        self.assertEqual(pick(rows)[:3], ("regen", 30, 222))
        rows = offers(self.ballot("cosmic"), self.reader)
        self.assertEqual(rows[0][:3], ("cosmic", 50, 222))
        self.assertEqual(pick(rows)[:3], ("starforged", 50, 400))
        custom = Plan().edit(["cards", "cosmic"])
        self.assertEqual(pick(rows, custom.cards)[2], 222)
        self.assertEqual(Plan().edit(custom.commands()[0]), custom)

    def test_portal_buttons_are_not_cards(self):
        from aa_cli.modes.summer import timer_visible

        with gameplay_image(FIXTURES / "summer-portal-negative.png") as f:
            self.assertTrue(settled(f))
            self.assertFalse(timer_visible(f))
            self.assertFalse(prompt(f, self.reader))

    def test_ghost_reward_is_reread_before_choosing(self):
        from unittest.mock import Mock

        from aa_cli.modes.summer import vote

        ghost = self.ballot("ghost")
        clear = self.ballot("tie")
        blank = Image.new("RGB", clear.size)
        run = Mock(reader=self.reader, plan=Plan().edit(["cards", "speed"]), preview_base=ghost)
        run.clock.return_value = 0
        run.desktop.capture.side_effect = [clear, blank, blank, blank, blank]
        run.desktop.confirmed_click.side_effect = lambda pt, check: check(clear)
        self.assertTrue(vote(run, ghost))
        run.desktop.deselect.assert_called_once()
        self.assertEqual(run.desktop.confirmed_click.call_count, 1)
        run.note.assert_any_call("Summer | selected Enemy Speed (+30% pearls)")
        run.note.assert_called_with("Summer | no Vote press before ballot closed")

    def test_upgrade_burst_yields_to_fading_ballot(self):
        from collections import Counter
        from unittest.mock import MagicMock

        from aa_cli.gameplay.direct import CLOSE, UPGRADE, panel, upgrade, upgrade_ready
        from aa_cli.gameplay.squad import Tower, Unit
        from aa_cli.modes.summer import timer_visible

        def saved(name):
            with gameplay_image(FIXTURES / f"summer-{name}.png") as f:
                return f.convert("RGB")

        before, opening = saved("zombie-before"), saved("zombie-start")
        self.assertTrue(panel(opening) and upgrade_ready(opening))
        self.assertFalse(timer_visible(before))
        self.assertTrue(prompt(opening, self.reader))
        self.assertFalse(settled(opening))
        clear = self.ballot("small")
        blank = Image.new("RGB", clear.size)
        run = MagicMock(
            level="Summer Hunt",
            phase="abilities",
            reader=self.reader,
            plan=Plan(),
            preview_base=None,
            recording=None,
        )
        run.clock.return_value = 0
        run.manager.schedule.upcoming.return_value = False
        run.overview.team_upgrades = Counter()
        run.units = {3: Unit("Zombie (Risen)")}
        tower = Tower(3, (0.52, 0.59))
        run.manager.towers = [tower]
        run.desktop.capture.side_effect = [before, opening, clear, clear, blank, blank, blank, blank]
        hovers = iter([before, before, opening, opening, clear])
        delivered = []

        def press(pt, check, **kwargs):
            if check(next(hovers)):
                delivered.append(pt)
                return True
            return False

        run.desktop.confirmed_click.side_effect = press
        upgrade(run, tower)
        self.assertEqual(delivered, [tower.point, UPGRADE, CLOSE, (578 / 800, 0.59)])
        self.assertEqual(tower.upgrades, 1)
        self.assertEqual(run.overview.team_upgrades[3], 1)
        self.assertFalse(tower.maxed)

    def test_ryn_priority(self):
        from aa_cli.config.plan import CARD_ORDER
        from aa_cli.modes.summer import category

        titles = (
            "Shield",
            "Regen",
            "Health",
            "Speed",
            "Range",
            "Cooldown",
            "Attack",
            "Yen",
            "Explosive",
            "Resistant",
            "Spellproof",
            "Plated",
            "Random Curses",
            "Random Blessings",
            "Active Cooldown",
            "Boss Damage",
        )
        self.assertEqual(tuple(map(category, titles)), CARD_ORDER[:16])

    def test_unknown_bonus(self):
        self.assertIsNone(pick([("other", 0, 400, "")]))
        rows = [("other", 100, 222, "?"), ("health", 30, 400, "")]
        self.assertEqual(pick(rows)[2], 400)
        self.assertEqual(pick(rows, Plan().edit(["cards", "pearls"]).cards)[2], 222)
