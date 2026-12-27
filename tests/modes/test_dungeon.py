"""Check room choices, purchases, deferred chests and the transition to the next Dungeon."""

from unittest import TestCase

from aa_cli.config.levels import run_catalog
from aa_cli.modes.dungeon.run import decision
from aa_cli.vision.reading import Word
from tests.support.files import FIXTURES, REPORTS, gameplay_image


class DungeonTests(TestCase):
    def test_camera_wait_reads_saved_result_without_clicking(self):
        from unittest.mock import Mock

        from aa_cli.modes.dungeon.run import wait_for_room_result
        from aa_cli.vision.field import MatchOver
        from aa_cli.vision.reading import Reader

        path = REPORTS / "d29finish3.jpg"
        if not path.exists():
            self.skipTest("Dungeon result capture unavailable")
        run = Mock()
        run.clock.side_effect = [0, 1, 601]
        run.reader = Reader()
        with gameplay_image(path) as im:
            run.desktop.capture.return_value = im.crop((1, 31, 801, 631))
            with self.assertRaises(MatchOver):
                wait_for_room_result(run)
            run.desktop.confirmed_click.assert_not_called()
            run.desktop.click.assert_not_called()

    def test_chest_progress(self):
        from aa_cli.modes.dungeon.rewards import chest_progress

        self.assertFalse(chest_progress("open-rare-x3", "open-rare-3"))
        self.assertFalse(chest_progress("open-rare-x3", "open-rare-x8"))
        self.assertFalse(chest_progress("open-rare-x3", "open-rare-x1"))
        self.assertFalse(chest_progress("open-rare-x2", "open-treasure-x7"))
        self.assertFalse(chest_progress("open-treasure-x5", "finishchests"))
        self.assertTrue(chest_progress("open-rare-x3", "open-rare-x2"))
        self.assertTrue(chest_progress("open-rare-x1", "open-treasure-x7"))
        self.assertFalse(chest_progress("open-treasure-x2", "open-rare-x1"))
        self.assertTrue(chest_progress("open-treasure-x1", "finishchests"))

    def test_unexpected_change_of_other_counter_preserves_inventory(self):
        from types import SimpleNamespace
        from unittest.mock import Mock

        from aa_cli.modes.dungeon.rewards import chest_action_ready

        run = SimpleNamespace(chest_counts=(1, 7), note=Mock())
        for action in ("open-treasure-x6", "finishchests"):
            self.assertFalse(chest_action_ready(run, None, action, "open-rare-x1"))
            self.assertEqual(run.chest_counts, (1, 7))
        self.assertTrue(chest_action_ready(run, None, "open-treasure-x7", "open-rare-x1"))
        self.assertEqual(run.chest_counts, (0, 7))

    def test_unique_route(self):
        self.assertEqual([k for k, v in run_catalog().items() if v == "Dungeon"], ["dungeon"])

    def test_combat_before_boss(self):
        words = [
            Word("Dungeon Map", 0.5, 0.2),
            Word("Boss Room", 0.7, 0.4),
            Word("Combat Room", 0.4, 0.5),
            Word("Curse", 0.3, 0.3),
        ]
        self.assertEqual(decision(words), ("combatroom", (0.4, 0.5)))
        self.assertIsNone(decision(words[1:]))
        for block in ("Buy", "Use Dungeon Key", "Revive", "Defeat"):
            self.assertIsNone(decision(words + [Word(block, 0.5, 0.5)]))

    def test_defeat_returns_only_to_board(self):
        words = [Word("Defeat", 0.5, 0.25), Word("Return to Dungeon", 0.4, 0.6), Word("Revive", 0.65, 0.6)]
        self.assertEqual(decision(words, True), ("returntodungeon", (0.4, 0.6)))
        self.assertIsNone(decision(words))
        self.assertIsNone(decision(words + [Word("Confirm", 0.5, 0.54)], True))

    def test_next_requires_result(self):
        words = [Word("Next Room", 0.5, 0.6)]
        self.assertIsNone(decision(words, True))
        words.append(Word("Victory", 0.5, 0.2))
        self.assertIsNone(decision(words))
        self.assertEqual(decision(words, True)[0], "nextroom")

    def test_first_board(self):
        from aa_cli.modes.dungeon.run import route
        from aa_cli.vision.reading import Reader

        root = REPORTS
        reader = Reader()
        for name, expected in [("entry", "chest+hoard"), ("room", "enterroom")]:
            path = root / f"d29{name}.jpg"
            if not path.exists():
                self.skipTest("Local Dungeon board missing")
            with gameplay_image(path) as raw:
                hit = route(raw.crop((1, 31, 801, 631)), reader, False)
                self.assertEqual(hit[0], expected)

    def test_special_rooms(self):
        from aa_cli.modes.dungeon.rewards import special

        def action(*labels):
            return special([Word(label, 0.5, 0.5) for label in labels])

        self.assertIsNone(action("Dungeon", "Keys 0", "Use Key"))
        self.assertIsNone(action("Dungeon Shop", "Buy 50 Hoard", "Hoard 10"))
        self.assertIsNone(action("Dungeon Shop", "Buy 50 Gems", "Hoard 100"))
        self.assertEqual(action("Dungeon", "Keys 2", "Use Key")[0], "usekey")
        self.assertEqual(action("Dungeon Shop", "Buy 50 Hoard", "Hoard 60")[0], "buy 50 hoard")
        self.assertEqual(action("Shrine", "Curse", "Accept", "Decline")[0], "decline")

    def test_misty_split_title(self):
        from aa_cli.modes.misty import choose

        words = [Word(label, 0.5, 0.5) for label in ("Misty", "Village", "Night Stage")]
        self.assertEqual(choose(words, "Misty Village")[0], "nightstage")
        self.assertIsNone(choose(words + [Word("Pick Teleport", 0.5, 0.3)], "Misty Village"))

    def test_misty(self):
        from aa_cli.modes.misty import choose

        words = [Word(label, 0.5, 0.5) for label in ("Misty Village", "Day Stage", "Night Stage")]
        self.assertEqual(choose(words, "Misty Village")[0], "nightstage")
        self.assertEqual(choose(words, "Misty Village Day Stage")[0], "daystage")
        self.assertEqual(choose(words + [Word("Night locked", 0.5, 0.4)], "Misty Village")[0], "daystage")
        self.assertIsNone(choose(words[1:], "Misty Village"))

    def test_key_option(self):
        from aa_cli.config.commands import words

        self.assertEqual(words("repeat dungeon --keys 12"), ["repeat", "dungeon", "--keys", "12"])
        self.assertEqual(words("dungeon --keys 0"), ["dungeon", "--keys", "0"])

    def test_live_transitions(self):
        from aa_cli.modes.dungeon.run import route
        from aa_cli.vision.reading import Reader

        root = REPORTS
        reader = Reader()
        for name, action in (
            ("finish3", "next"),
            ("next", "opendungeon"),
            ("depth2", "chest+hoard"),
            ("right", "enterroom"),
        ):
            path = root / f"d29{name}.jpg"
            if not path.exists():
                self.skipTest("Local Dungeon frames unavailable")
            with gameplay_image(path) as image:
                result = route(image.crop((1, 31, 801, 631)), reader, True)
                self.assertEqual(result[0], action)
                if name == "depth2":
                    self.assertAlmostEqual(result[1][0], 555 / 800)

    def test_live_shop_shrine_and_board(self):
        from aa_cli.modes.dungeon.run import route
        from aa_cli.vision.reading import Reader

        root = REPORTS
        reader = Reader()
        for name, expected in [
            ("empty", "emptyroom"),
            ("retry", "emptyroom"),
            ("blankpreview", "enterroom"),
            ("third", "hoard+shop"),
            ("shop", "shop100"),
            ("shrine", "denyshrine"),
            ("open", "openchest"),
            ("chests", "savechests"),
            ("six", "chest+curse+hoard+rarechest"),
            ("curse", "enterroom"),
        ]:
            path = root / f"d29{name}.png"
            if not path.exists():
                self.skipTest("Local Dungeon frames unavailable")
            with gameplay_image(path) as frame:
                self.assertEqual(route(frame, reader, True)[0], expected)

    def test_claim_key_only(self):
        from aa_cli.modes.dungeon.keys import claim

        words = [Word("Quests", 0.4, 0.15), Word("Dungeon Key", 0.4, 0.45), Word("Claim", 0.7, 0.45)]
        self.assertEqual(claim(words), (0.7, 0.45))
        self.assertIsNone(claim(words + [Word("Buy", 0.5, 0.45)]))
        self.assertIsNone(claim(words[1:]))
        self.assertIsNone(claim(words[:2] + [Word("Claim", 0.7, 0.6)]))

    def test_split_key_reward(self):
        from aa_cli.modes.dungeon.keys import claim

        words = [
            Word("Daily Rewards", 0.5, 0.2),
            Word("Dungeon", 0.32, 0.46),
            Word("Key", 0.4, 0.46),
            Word("Collect", 0.72, 0.46),
        ]
        self.assertEqual(claim(words), (0.72, 0.46))
        self.assertIsNone(claim(words + [Word("Gems", 0.45, 0.46)]))
        self.assertIsNone(claim(words + [Word("Claim", 0.55, 0.46)]))

    def test_misty_opening_vote(self):
        from types import SimpleNamespace
        from unittest.mock import patch

        from aa_cli.modes.misty import in_stage

        run = SimpleNamespace(level="Misty Village Night Stage", reader=None)
        title = [Word("Misty", 0.32, 0.05), Word("Village", 0.4, 0.05)]
        with patch("aa_cli.modes.misty.solo_vote", return_value=True):
            self.assertFalse(in_stage(run, None, title + [Word("Day Stage", 0.5, 0.05)]))
            self.assertTrue(in_stage(run, None, title))
            self.assertTrue(run.prestart)

    def test_popup_covers_room_title(self):
        from unittest.mock import Mock, patch

        from aa_cli.modes.dungeon.rooms import room_choice

        reader = Mock()
        reader.line.side_effect = lambda frame, box, threshold: {
            (290, 182, 408, 201): "Dungeon Depth",
            (497, 434, 581, 461): "Enter",
        }.get(box, "")
        with patch("aa_cli.modes.dungeon.rooms.green", return_value=True):
            self.assertEqual(room_choice(Mock(), reader), ("enterroom", (539 / 800, 448 / 600)))

    def test_locked_hoard_and_retry_hearts(self):
        from PIL import Image

        from aa_cli.modes.dungeon.rooms import active_card, room_choice
        from aa_cli.vision.reading import Reader

        root = REPORTS
        reader = Reader()
        for name in ("room-check.png", "room-hover.png"):
            if not (root / name).exists():
                self.skipTest("Local Mountain Temple capture unavailable")
            with gameplay_image(root / name) as raw:
                frame = Image.new("RGB", (800, 600))
                frame.paste(raw, (140, 180) if name == "room-hover.png" else (0, 0))
                self.assertTrue(active_card(frame, 322))
                self.assertFalse(active_card(frame, 477))
                action, point = room_choice(frame, reader)
                self.assertIn("rarechest", action)
                self.assertEqual(point[0], 322 / 800)

    def test_combined_room_priorities(self):
        from aa_cli.modes.dungeon.rooms import room_rank

        self.assertGreater(room_rank({"rarechest", "curse"}), room_rank({"shop", "chest", "hoard"}))
        self.assertGreater(room_rank({"shop", "curse"}), room_rank({"chest", "hoard"}))
        self.assertGreater(room_rank({"chest", "hoard"}), room_rank({"chest", "curse"}))

    def test_shop_routing(self):
        from aa_cli.modes.dungeon.rooms import ROOM_VALUES as scores

        self.assertGreater(scores["rarechest"], scores["shop"])
        self.assertGreater(scores["shop"], scores["chest"] + scores["hoard"])

    def test_shop_saved_offers(self):
        from unittest.mock import patch

        from aa_cli.modes.dungeon.shop import shop
        from aa_cli.vision.reading import Reader

        path = REPORTS / "d29shop.png"
        if not path.exists():
            self.skipTest("Local shop capture unavailable")
        reader = Reader()
        with gameplay_image(path) as frame:
            self.assertEqual(shop(frame, reader, {227})[0], "shop80")
            with patch("aa_cli.modes.dungeon.shop.coin_amount", side_effect=[310, 500, 300]):
                self.assertEqual(shop(frame, reader, {227})[0], "shop60")
            with patch("aa_cli.modes.dungeon.shop.coin_amount", return_value=None):
                self.assertEqual(shop(frame, reader)[0], "leaveshop")

    def test_navy_bay_buffs_without_names(self):
        from aa_cli.modes.dungeon.shop import buff_priority

        for text, rank in [("777truedamage", 110), ("20attackcooldoun", 98), ("7attackcooldoun", 88)]:
            self.assertEqual(buff_priority("", text, 17), rank)

    def test_purchase_requires_exact_deduction(self):
        from unittest.mock import Mock, patch

        from aa_cli.modes.dungeon.shop import verify_purchase

        run = Mock()
        run.reader.line.return_value = "Shop"
        with patch("aa_cli.modes.dungeon.shop.coin_amount", side_effect=[2781, None, 1781]):
            verify_purchase(run, 2781, 1000)
        with patch("aa_cli.modes.dungeon.shop.coin_amount", return_value=2781):
            with self.assertRaises(ValueError):
                verify_purchase(run, 2781, 1000)

    def test_shop_buffs(self):
        from aa_cli.modes.dungeon.shop import buff_priority as rank

        self.assertGreater(rank("speedyboots", "", 16), rank("dagger", "", 16))
        self.assertGreater(rank("dagger", "", 16), rank("longbow", "", 16))
        self.assertGreater(rank("longbow", "", 16), 0)
        self.assertGreater(rank("fishhook", "", 3), rank("glacialaxo", "", 3))
        self.assertGreater(rank("glacialaxo", "", 3), rank("roaperscythe", "", 3))
        self.assertGreater(rank("roaperscythe", "", 19), rank("glacialaxe", "", 19))
        self.assertEqual(rank("unknown", "enemy damage", 5), 0)
        self.assertGreater(rank("unknown", "upgradeallchests", 5), 100)

    def test_save_until_boss(self):
        from unittest.mock import Mock, patch

        from aa_cli.modes.dungeon.rewards import chests

        frame, reader = Mock(), Mock()
        with patch("aa_cli.modes.dungeon.rewards.green", return_value=True):
            for depth in (5, 10, 15):
                reader.line.side_effect = ["Open Chests", f"Dungeon Room (Depth {depth})"]
                self.assertEqual(chests(frame, reader)[0], "savechests")
            reader.line.side_effect = ["Open Chests", "Unreadable"]
            self.assertIsNone(chests(frame, reader))
            for counts, action in [
                (["x2"], "open-rare-x2"),
                (["x0", "x5"], "open-treasure-x5"),
                (["x0", "x0"], "finishchests"),
            ]:
                reader.line.side_effect = ["Open Chests", "Dungeon Room (Depth 20)", *counts]
                self.assertEqual(chests(frame, reader)[0], action)

    def test_storm_edge_match(self):
        from PIL import ImageChops

        from aa_cli.vision.preview import dim_edge_match

        root = REPORTS
        paths = [root / name for name in ("storm31.png", "storm31b.png")]
        if not all(p.exists() for p in paths):
            self.skipTest("Storm wave 6/7 frames unavailable")
        with gameplay_image(paths[0]) as a, gameplay_image(paths[1]) as b:
            self.assertTrue(dim_edge_match(a, b))
            for dx, dy in ((3, 0), (0, 8), (12, 0)):
                self.assertFalse(dim_edge_match(a, ImageChops.offset(b, dx, dy)))

    def test_dark_map(self):
        from PIL import ImageChops

        from aa_cli.vision.preview import dark_landmarks

        root = REPORTS
        if not all((root / f"d29storm{i}.png").exists() for i in (2, 3)):
            self.skipTest("Local Storm Hideout frames unavailable")
        with gameplay_image(root / "d29storm2.png") as a, gameplay_image(root / "d29storm3.png") as b:
            self.assertTrue(dark_landmarks(a, b))
            self.assertFalse(dark_landmarks(a, ImageChops.offset(b, 8, 0)))

    def test_dim_storm_road(self):
        from aa_cli.vision.board import detect_board

        path = REPORTS / "d30fail.png"
        if not path.exists():
            self.skipTest("Local Storm Hideout capture unavailable")
        with gameplay_image(path) as f:
            report = {}
            sites, _, lane, _ = detect_board([f, f], report=report)
            self.assertTrue(sites)
            self.assertIn((61, 20), lane)
            self.assertIn((25, 37), lane)

    def test_shop_magic_hat(self):
        from aa_cli.modes.dungeon.shop import buff_priority

        self.assertEqual(buff_priority("magecoat", "50hagicdamage", 13), 84)
        for effect in ("250magicdamage", "250hagicdamage"):
            self.assertEqual(buff_priority("", effect, 10), 109)
        self.assertEqual(buff_priority("", "250hagicdamagecurse", 10), 0)

    def test_short_balance_next_to_chest(self):
        from PIL import Image

        from aa_cli.modes.dungeon.shop import BALANCE_BOX, coin_amount
        from aa_cli.vision.reading import Reader

        frame = Image.new("RGB", (800, 600))
        with gameplay_image(FIXTURES / "balance35.png") as crop:
            frame.paste(crop, BALANCE_BOX)
        self.assertEqual(coin_amount(frame, Reader(), BALANCE_BOX), 35)

    def test_red_final_room(self):
        from aa_cli.modes.dungeon.rooms import room_choice
        from aa_cli.vision.reading import Reader

        with gameplay_image(FIXTURES / "dungeon-final.png") as frame:
            reader = Reader()
            self.assertEqual(room_choice(frame, reader), ("openchest", (0.5, 339 / 600)))
            frame.paste("black", (423, 180, 485, 200))
            self.assertIsNone(room_choice(frame, reader))

    def test_final_shop_offers(self):
        from aa_cli.modes.dungeon.shop import buff_priority

        for effect in ("13splacementuparade", "15placementupgradecost", "20enemyspood", "50physcritchance"):
            self.assertGreater(buff_priority("", effect, 19), 0)

    def test_retry_requires_matching_depth_and_hearts(self):
        from aa_cli.modes.dungeon.rooms import retry_allowed
        from aa_cli.vision.reading import Reader

        r = Reader()
        with gameplay_image(FIXTURES / "dungeon-retry.png") as f:
            self.assertTrue(retry_allowed(f, r, 13))
            self.assertFalse(retry_allowed(f, r, 12))
            f.paste("black", (285, 393, 360, 412))
            self.assertFalse(retry_allowed(f, r, 13))

    def test_retry_recovers_missing_depth_from_board(self):
        from unittest.mock import Mock

        from aa_cli.modes.dungeon.run import enter_room
        from aa_cli.vision.reading import Reader

        run = Mock(reader=Reader(), dungeon_retry=True, dungeon_depth=None, dungeon_retry_played=False)
        run.clock.side_effect = iter(range(200))
        run.desktop.confirmed_click.side_effect = InterruptedError
        with gameplay_image(FIXTURES / "dungeon-retry.png") as frame:
            run.desktop.capture.return_value = frame
            with self.assertRaises(InterruptedError):
                enter_room(run, True)
        self.assertEqual(run.dungeon_depth, 13)
        self.assertEqual(run.desktop.confirmed_click.call_args.args[0], (322 / 800, 341 / 600))

    def test_dungeon_loss_budget(self):
        from unittest.mock import Mock, patch

        from aa_cli.modes.dungeon.run import farm
        from aa_cli.vision.field import MatchOver

        run = Mock(
            mode="repeat", completed=0, frame=None, recording=None, dungeon_depth=13, dungeon_retry=False
        )
        run.play_field.side_effect = MatchOver("Defeat")
        with patch("aa_cli.modes.dungeon.run.enter_room", return_value=None):
            self.assertIn("No further retries", farm(run))
        self.assertEqual(run.play_field.call_count, 2)

    def test_remnant_reward_ahead_of_mushroom_and_coat(self):
        from aa_cli.modes.dungeon.shop import shop
        from aa_cli.vision.reading import Reader

        with gameplay_image(FIXTURES / "dungeon-remnant.png") as frame:
            reader = Reader()
            self.assertEqual(shop(frame, reader), ("shop115", (583 / 800, 281 / 600)))
            self.assertEqual(shop(frame, reader, {281}), ("shop99", (583 / 800, 335 / 600)))
