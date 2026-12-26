"""Round-trip the GUI's team, room and card priorities through local profiles."""

from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from PIL import Image

from aa_cli.config.plan import ROOM_ORDER, Plan
from aa_cli.gameplay.direct import read_identity, same_unit
from aa_cli.gui.model import Order, load_priorities, profiles, save_priorities, save_profile
from aa_cli.modes.dungeon.rewards import chest_inventory
from aa_cli.modes.dungeon.rooms import room_rank
from aa_cli.modes.dungeon.shop import buff_priority
from aa_cli.vision.reading import Reader
from aa_cli.vision.scene import balance_changed
from aa_cli.vision.text import key
from tests.support.files import REPORTS


class ProfilesTest(TestCase):
    def test_roundtrip(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "teams.json"
            plan = Plan(((2, 3), (1, None)), (1, 2), True, False, False).edit(["rooms", "shop"])
            names = ["Carry", "Farm", "", "", "", ""]
            self.assertEqual(save_profile(path, " Team ", plan, names), "Team")
            with self.assertRaises(FileExistsError):
                save_profile(path, "team", Plan(), names)
            self.assertEqual(profiles(path)["Team"], (plan, names))
            self.assertEqual(Order.from_plan(plan).plan(plan), plan)
            save_profile(path, "Other", Plan(), names)
            save_profile(path, "team", Plan(), names, overwrite=True)
            self.assertEqual(len(profiles(path)), 2)
            self.assertEqual(profiles(path)["Team"][0], Plan())
            path = Path(tmp) / "priorities.json"
            save_priorities(path, plan, names)
            self.assertEqual(load_priorities(path), (plan, names))

    def test_room_order(self):
        order = Plan().edit(["rooms", "shop", "chest"]).rooms
        self.assertGreater(room_rank({"shop", "curse"}, order), room_rank({"rarechest"}, order))
        self.assertEqual(Plan(rooms=order).edit(["rooms", "reset"]).rooms, ROOM_ORDER)
        for args in (["shop", "shop"], ["invalid"], []):
            with self.assertRaises(ValueError):
                Plan().edit(["rooms", *args])

    def test_zombie(self):
        self.assertFalse(same_unit("shadowsorcererritual", "zombierisen"))
        self.assertTrue(same_unit("zombiorison", "zombierisen"))
        if not (REPORTS / "zombie35.png").exists():
            self.skipTest("Local Zombie capture missing")
        with Image.open(REPORTS / "zombie35.png") as f:
            self.assertTrue(same_unit("zombiorison", key(read_identity(Reader(), f, "zombiorison"))))

    def test_hoard_receipt(self):
        from unittest.mock import Mock

        from aa_cli.modes.dungeon.shop import verify_purchase
        from aa_cli.vision.reading import Word

        run = Mock()
        run.reader.return_value = [Word("Dungeon Shop", 0.4, 0.4), Word("Hoard 25", 0.5, 0.5)]
        verify_purchase(run, 75, 50, hoard=True)
        with self.assertRaises(ValueError):
            verify_purchase(run, 75, 10, hoard=True)

    def test_offer_text(self):
        self.assertEqual(buff_priority("", "20chostluck", 3), 100)
        self.assertEqual(buff_priority("", "30enemyspood", 3), 80)
        self.assertEqual(buff_priority("", "curse20chostluck", 3), 0)

    def test_animated_reward(self):
        from aa_cli.vision.results import reward_prompt

        frames = list(REPORTS.glob("d35-179791622*.png"))
        if not frames:
            self.skipTest("Local reward frames unavailable")
        reader = Reader()
        for path in frames:
            with Image.open(path) as frame:
                self.assertTrue(reward_prompt(frame, reader), path.name)

    def test_future_city_is_a_field(self):
        from aa_cli.vision.signals import field_visible, lobby_surface

        if not (REPORTS / "future35.png").exists():
            self.skipTest("Local Future City capture missing")
        with Image.open(REPORTS / "future35.png") as frame:
            self.assertFalse(lobby_surface(frame))
            self.assertTrue(field_visible(frame))

    def test_checkpoint_multi_reward(self):
        from aa_cli.modes.dungeon.run import route

        path = REPORTS / "green35.png"
        if not path.exists():
            self.skipTest("Live checkpoint missing")
        with Image.open(path) as frame:
            self.assertEqual(route(frame, Reader(), True)[0], "openchest")

        with Image.open(REPORTS / "preview35.png") as frame:
            self.assertEqual(route(frame, Reader(), True), ("enterroom", (539 / 800, 409 / 600)))

    def test_saved_chests(self):
        if not (REPORTS / "d29chests.png").exists():
            self.skipTest("Local checkpoint missing")
        with Image.open(REPORTS / "d29chests.png") as f:
            self.assertEqual(chest_inventory(f, Reader()), (0, 2))

    def test_narrow_full_counter(self):
        from aa_cli.vision.signals import selection_count

        if not (REPORTS / "bulby35.png").exists():
            self.skipTest("Local Bulby capture missing")
        from threading import Event
        from unittest.mock import Mock

        from aa_cli.gameplay.live import Run
        from aa_cli.gameplay.squad import Unit

        run = Run(None, "Dungeon", Event())
        run.visual_mode = True
        run.reader = Reader()
        run.desktop = Mock()
        run.units = {6: Unit("Bulby", "ground")}
        run.phase = "placing"
        run.entering = False
        with Image.open(REPORTS / "future35.png") as before, Image.open(REPORTS / "bulby35.png") as frame:
            self.assertEqual(selection_count(frame, run.reader, 6), (1, 1))
            run.desktop.capture.return_value = frame
            run.unresolved_click = (6, (0.735, 0.55333), (0, 1))
            self.assertTrue(run.check_counter(6, (0.4, 0.4), before, frame))
            self.assertEqual(run.placed[6], 1)
            self.assertEqual(run.reported_limits[6], 1)
            run.desktop.click.assert_not_called()
            run.desktop.confirmed_click.assert_not_called()

    def test_cash_gate(self):
        if not all((REPORTS / n).exists() for n in ("misty-field.png", "zombie35.png")):
            self.skipTest("Local currency captures missing")
        with Image.open(REPORTS / "misty-field.png") as a, Image.open(REPORTS / "zombie35.png") as b:
            box = (365, 489, 436, 508)
            self.assertFalse(balance_changed(a.crop(box), a.crop(box)))
            self.assertTrue(balance_changed(a.crop(box), b.crop(box)))
