"""Opt-in desktop checks use only a disposable stand-in, never a Roblox client."""

import os
import time
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch


@unittest.skipUnless(
    os.name == "nt" and os.getenv("AA_TEST_UI") == "1", "Set AA_TEST_UI=1 on a visible Windows desktop"
)
class DesktopTest(unittest.TestCase):
    def test_rewards_show_exact_amount_and_only_completed_summer_matches(self):
        """Keep the reward total visible on the narrow dashboard through view changes."""
        import json
        import tkinter as tk

        from aa_cli.gui.statistics import StatsPanel

        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        folder = Path(directory.name)
        rows = [
            {"level": "Summer Hunt", "outcome": "Victory", "pearls": 133894},
            {"level": "Summer Hunt", "outcome": "Defeat", "pearls": None},
            {"level": "Summer Hunt", "outcome": "Stopped"},
            {"level": "Challenge", "outcome": "Victory"},
        ]
        (folder / "matches.jsonl").write_text("\n".join(map(json.dumps, rows)), encoding="utf8")
        root = tk.Tk()
        root.withdraw()
        self.addCleanup(root.destroy)
        panel = StatsPanel(root, folder)
        panel.switch("Rewards")
        root.update_idletasks()
        self.assertEqual(panel.chips[2]["text"], "133,894")
        self.assertLessEqual(panel.chips[2].winfo_reqwidth(), 67)
        self.assertEqual(panel.metrics[4][1]["text"], "1 / 2")
        panel.switch("Farming")
        self.assertIn("1/2", panel.metrics[6][0]["text"])
        self.assertIn("133,894", panel.metrics[6][1]["text"])
        self.assertIn("1 of 2", panel.status["text"])

    def test_live_panel_updates_changes_and_console_preserves_order(self):
        """Use hidden widgets to count writes and inspect the actual on-screen values."""
        import tkinter as tk
        from queue import SimpleQueue
        from threading import Event

        from aa_cli.gameplay.live import Run
        from aa_cli.gameplay.squad import Tower, Unit
        from aa_cli.gui.app import LivePanel, console_events

        root = tk.Tk()
        root.withdraw()
        self.addCleanup(root.destroy)
        panel = LivePanel(root)
        run = Run(None, "Summer Hunt", Event(), "repeat")
        run.units = {1: Unit("Zombie")}
        run.plan = run.plan.edit(["unit", "Zombie", "--cap", "2"])
        run.manager.towers.append(Tower(1, (0.4, 0.5)))
        panel.refresh(run)
        _, name, placed, maxed = panel.items[0]
        self.assertEqual(placed["text"], "1/2")
        with (
            patch.object(panel.level, "place_configure") as layout,
            patch.object(tk.Label, "config", side_effect=AssertionError("Unchanged label rewritten")),
        ):
            panel.refresh(run)
            layout.assert_not_called()
        run.units[1].name = "Windsong"
        run.manager.towers[0].maxed = True
        run.queue_position = (2, 3)
        run.last_wave_number = 12
        panel.refresh(run)
        self.assertEqual((name["text"], placed["text"], str(maxed["text"])), ("Windsong", "1/4", "1"))
        self.assertIn("Wave 12", panel.summary["text"])
        self.assertEqual(panel.finish["text"], "Finish queue")
        run.progress.finish_requested = True
        panel.refresh(run)
        self.assertEqual(str(panel.finish["state"]), "disabled")
        panel.refresh(Run(None, "Summer Hunt", Event()))
        self.assertFalse(panel.finish.winfo_manager())
        self.assertEqual((name["text"], placed["text"]), ("-", "0"))

        queue = SimpleQueue()
        for i in range(62):
            queue.put(("log", str(i)))
        queue.put(("result", "done"))
        queue.put(("log", "later"))
        self.assertEqual(list(console_events(queue)), [("log", "\n".join(map(str, range(60))))])
        self.assertEqual(
            list(console_events(queue)), [("log", "60\n61"), ("result", "done"), ("log", "later")]
        )

    def test_spa_editor_preview_save_rollback_and_next_launch(self):
        """Exercise real controls in an unshown window without connecting to a game."""
        import tkinter as tk

        from aa_cli.cli import Shell
        from aa_cli.config.settings import Settings
        from aa_cli.gui.app import Companion
        from aa_cli.gui.model import load_priorities

        with TemporaryDirectory() as path:
            root = tk.Tk()
            root.withdraw()
            shell = Shell(Settings.load(Path(path)))
            with patch.object(root, "deiconify"):
                app = Companion(root, shell, None)
            errors = []
            root.report_callback_exception = lambda kind, error, tb: errors.append(error)
            panel = app.settings
            spa = panel.spa
            try:
                app.show(5)
                panel.spa_button.invoke()
                commander = spa.values["commander-spa"]
                windsong = spa.values["windsong-spa"]
                elfy = spa.values["elfy-spa"]
                self.assertEqual(elfy.get(), "0")
                self.assertEqual(spa.previews["elfy-spa"][1]["text"], "0.00 / 5.00 / 30.00 / 35.00")
                self.assertEqual((commander.get(), windsong.get()), ("+6.4", "+6.7"))
                self.assertEqual(spa.previews["commander-spa"][1]["text"], "0.00 / 5.84 / 31.92 / 37.76")
                self.assertEqual(spa.previews["windsong-spa"][1]["text"], "0.00 / 6.02 / 32.01 / 38.03")
                elfy.set("8")
                self.assertEqual(spa.previews["elfy-spa"][1]["text"], "0.00 / 6.80 / 32.40 / 39.20")
                elfy.set("0")
                self.assertIn("gaps", spa.hint["text"])
                commander.set("-4.25")
                windsong.set("0")
                self.assertNotIn("gaps", spa.hint["text"])
                self.assertIn("28.725", spa.previews["commander-spa"][1]["text"])
                self.assertEqual(shell.live.plan.commander_spa.spa, 6.4)
                windsong.set("+")
                self.assertEqual(spa.apply["state"], "disabled")
                app.show(0)
                self.assertEqual(app.tab, 5)
                self.assertFalse(app.file.exists())
                windsong.set("+7.25%")
                elfy.set("+3")
                self.assertIn("30.90", spa.previews["elfy-spa"][1]["text"])
                with patch("aa_cli.gui.app.save_priorities", side_effect=OSError("disk full")):
                    spa.apply.invoke()
                self.assertIn("disk full", app.status["text"])
                self.assertTrue(spa.winfo_manager())
                self.assertEqual(windsong.get(), "+7.25%")
                self.assertEqual(shell.live.plan.windsong_spa.spa, 6.7)
                self.assertEqual(shell.live.plan.elfy_spa.spa, 0)
                spa.apply.invoke()
                self.assertFalse(spa.winfo_manager())
                saved, _ = load_priorities(app.file)
                self.assertEqual(saved, shell.live.plan)
                self.assertEqual(saved.commander_spa.cooldown, 57.45)
                self.assertEqual(saved.windsong_spa.cooldown, 64.35)
                self.assertEqual(saved.elfy_spa.cooldown, 61.8)
                panel.reset.invoke()
                self.assertEqual(shell.live.plan, saved)

                # Switch from the compact Settings tab to the 216 pixel editor body.
                app.arrange(2, 0, 0, 800, 626, available=1600)
                app.show(1)
                app.priority.labels[1].set("Draft")
                panel.spa_button.invoke()
                commander.set("-")
                app.arrange(2, 0, 0, 800, 626, available=1200)
                self.assertEqual(app.tab, 5)
                self.assertEqual(panel.winfo_manager(), "place")
                self.assertEqual(commander.get(), "-")
                self.assertTrue(app.priority.dirty)
                self.assertEqual(load_priorities(app.file)[1][0], "")
                app.arrange(2, 0, 0, 800, 626, available=1600)
                self.assertEqual(app.tab, 1)
                self.assertEqual(app.priority.labels[1].get(), "Draft")
                commander.set("-4.25")
                root.update_idletasks()
                self.assertEqual(panel.body.winfo_width(), 216)
                self.assertLessEqual(panel.spa_button.winfo_reqwidth(), 216)
                for pair in spa.previews.values():
                    for widget in pair:
                        self.assertLessEqual(widget.winfo_reqwidth(), 216)
                self.assertLessEqual(spa.hint.winfo_reqheight(), spa.hint.winfo_height())
                # A withdrawn Tk root may give the editor a nominal height of
                # one pixel. Use the tighter of the two actual body heights.
                cutoff = min(500, 626 - 84) + int(spa.apply.place_info()["y"])
                self.assertLessEqual(spa.hint.winfo_y() + spa.hint.winfo_height(), cutoff)
                spa.defaults.invoke()
                self.assertEqual(elfy.get(), "0")
                self.assertEqual((commander.get(), windsong.get()), ("+6.4", "+6.7"))
                spa.cancel.invoke()
                self.assertEqual(shell.live.plan, saved)
                panel.spa_button.invoke()
                commander.set("0")
                spa.apply.invoke()
                self.assertEqual(load_priorities(app.file)[1][0], "")
                self.assertEqual(app.priority.labels[1].get(), "Draft")
                self.assertTrue(app.priority.dirty)
                app.show(0)
                self.assertEqual(load_priorities(app.file)[1][0], "Draft")
                self.assertEqual(shell.live.plan.commander_spa.spa, 0)
                self.assertEqual(shell.live.plan.windsong_spa.spa, 7.25)

                # Both input paths must validate the open draft before a run starts.
                with patch.object(shell, "execute", return_value="Checked") as launch:
                    panel.spa_button.invoke()
                    commander.set("")
                    app.execute("repeat summer")
                    launch.assert_not_called()
                    commander.set("3")
                    app.start()
                    launch.assert_called_once()
                    self.assertEqual(shell.live.plan.commander_spa.cooldown, 61.8)
                panel.lock(True)
                panel.spa_button.invoke()
                self.assertFalse(spa.winfo_manager())
                panel.lock(False)
                app.execute("plan windsong-spa -2")
                panel.spa_button.invoke()
                self.assertEqual((commander.get(), windsong.get()), ("+3", "-2"))
                # A move between monitors keeps the unsaved percentages in view.
                commander.set("+")
                app.arrange(2, 0, 0, 800, 626, available=1200)
                self.assertEqual(app.tab, 5)
                self.assertEqual(commander.get(), "+")
                spa.cancel.invoke()
                app.arrange(2, 0, 0, 800, 626, available=1600)

                app.show(3)
                app.profiles.name.set("Curse test")
                panel.spa_button.invoke()
                commander.set("-5")
                app.profiles.save()
                app.show(4)
                panel.spa_button.invoke()
                commander.set("+2")
                app.tasks.add.invoke()
                self.assertEqual(shell.tasks.load()[0].plan.commander_spa.spa, 2)
                app.show(3)
                app.profiles.name.set("Curse test")
                app.profiles.load()
                self.assertEqual(shell.live.plan.commander_spa.spa, -5)
                self.assertEqual(shell.tasks.load()[0].plan.commander_spa.spa, 2)
                panel.spa_button.invoke()
                commander.set("7")
                app.profiles.load()
                self.assertFalse(spa.winfo_manager())
                self.assertEqual(load_priorities(app.file)[0].commander_spa.spa, -5)
                self.assertFalse(errors, errors)
            finally:
                spa.place_forget()
                app.close()
                shell.close()

    def test_dungeon_room_controls_and_saved_plan(self):
        """Exercise the real room editor in a hidden window and a disposable data folder."""
        import tkinter as tk

        from aa_cli.cli import Shell
        from aa_cli.config.plan import ROOM_ORDER
        from aa_cli.config.settings import Settings
        from aa_cli.gui.app import Companion
        from aa_cli.gui.model import load_priorities

        with TemporaryDirectory() as path:
            root = tk.Tk()
            root.withdraw()
            shell = Shell(Settings.load(Path(path)))
            with patch.object(root, "deiconify"):
                app = Companion(root, shell, None)
            try:
                options = app.mode_options
                options.switch("rooms")
                self.assertEqual(options.cards.size(), len(ROOM_ORDER))
                options.select_rank(ROOM_ORDER.index("boss"))
                options.shift(-999)
                self.assertEqual(shell.live.plan.rooms[0], "boss")
                for label in ("Shrine deals", "Cursed rooms", "Pause for Shop"):
                    control = next(
                        widget
                        for widget in options.rows.winfo_children()
                        if isinstance(widget, tk.Button) and widget["text"].startswith(label)
                    )
                    self.assertIn("OFF", control["text"])
                    control.invoke()
                plan = load_priorities(app.file)[0]
                self.assertTrue(plan.dungeon_shrines and plan.dungeon_curses and plan.dungeon_assisted)
                self.assertEqual(plan, shell.live.plan)
                self.assertEqual(plan.rooms[0], "boss")
                options.switch("cards")
                options.shift(1)
                self.assertEqual(shell.live.plan.rooms, plan.rooms)
            finally:
                app.close()
                shell.close()

    def test_follow_and_session(self):
        import tkinter as tk
        from ctypes import wintypes

        from aa_cli.cli import Shell
        from aa_cli.config.settings import Settings
        from aa_cli.desktop.dock import GA_ROOT, Native
        from aa_cli.desktop.windows import Window
        from aa_cli.gameplay.live import Run
        from aa_cli.gameplay.squad import Unit
        from aa_cli.gui.app import Companion
        from aa_cli.gui.model import load_priorities

        class StandIn(Native):
            candidate = None

            def windows(self):
                return [self.candidate] if self.candidate else []

        api = StandIn()
        root = tk.Tk()
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        shell = Shell(Settings.load(Path(tmp.name)))
        self.addCleanup(shell.close)
        app = Companion(root, shell, api)
        self.addCleanup(app.close)
        self.addCleanup(shell.stop)
        app.form.select_action("Repeat")
        self.assertEqual(app.form.limit_button.winfo_manager(), "place")
        app.form.limits.minutes.set("12")
        app.form.select_action("Once")
        self.assertFalse(app.form.limit_button.winfo_manager())
        callbacks = []
        root.report_callback_exception = lambda kind, error, tb: callbacks.append(error)

        def pump(seconds=0.42):
            end = time.monotonic() + seconds
            while time.monotonic() < end:
                root.update()
                time.sleep(0.01)
            if callbacks:
                raise callbacks.pop(0)

        pump()
        app.show(1)
        editor = app.priority
        editor.labels[1].set("Elyssia")
        from aa_cli.gui import theme

        # A theme change must retain drafts and recolor widgets that were
        # already on screen as well as ones built later by the editor.
        scene_items = len(app.idle.find_all())
        app.settings.choices["Forest"].invoke()
        pump(0.04)
        self.assertEqual(editor.items[0]["bg"], theme.current.field)
        self.assertEqual(len(app.idle.find_all()), scene_items)
        self.assertEqual(app.idle.itemcget(app.idle_note, "fill"), theme.current.caption)
        self.assertEqual(app.settings.selected["text"], "✓  Forest")
        self.assertEqual(editor.labels[1].get(), "Elyssia")
        # Changing the movement target on a wide screen must not silently
        # save or discard an unfinished hotbar edit.
        app.settings.set_goal(66)
        self.assertTrue(editor.dirty)
        self.assertEqual(load_priorities(app.file)[1][0], "")
        self.assertEqual(editor.labels[1].get(), "Elyssia")
        pump(0.1)
        grip = editor.items[3].winfo_children()[0]
        grip.event_generate("<ButtonPress-1>", x=8, y=14)
        grip.event_generate("<B1-Motion>", x=8, y=-119)
        grip.event_generate("<ButtonRelease-1>", x=8, y=-119)
        self.assertEqual(editor.order.upgrades[0], 4)
        editor.toggle_focus()
        editor.switch(True)
        self.assertEqual(editor.items[0]["bg"], theme.PALETTES["Forest"].field)
        editor.caps[2].set("2")
        editor.toggle_slot(6)
        app.show(0)
        plan, labels = load_priorities(app.file)
        self.assertEqual(plan, shell.live.plan)
        self.assertEqual(plan.lane_percent, 66)
        self.assertTrue(plan.focus)
        self.assertEqual(plan.upgrades[0], 4)
        self.assertEqual(dict(plan.placement)[2], 2)
        self.assertNotIn(6, dict(plan.placement))
        self.assertEqual(labels[0], "Elyssia")
        app.show(3)
        from aa_cli.gui.model import MODES

        app.form.mode_box.current(list(MODES).index("summer"))
        app.form.change_mode()
        app.form.select_action("Repeat")
        app.form.change_party("Multiplayer")
        self.assertEqual(app.form.line["text"], "repeat summer --multiplayer")
        self.assertIn("Find Match from the lobby and again at results", app.form.info["text"])
        app.form.limits.targets["runs"].set("8")
        app.form.limits.targets["wins"].set("3")
        self.assertEqual(app.form.line["text"], "repeat summer --multiplayer --runs 8 --wins 3")
        self.assertTrue(app.form.limit_button.winfo_manager())
        app.form.select_action("Once")
        self.assertFalse(app.form.limit_button.winfo_manager())
        for target in app.form.limits.targets.values():
            target.set("")
        self.assertEqual(app.form.line["text"], "summer --multiplayer")
        self.assertEqual(app.form.lobby.winfo_manager(), "place")
        self.assertIn("Find Match from the lobby and stops at results", app.form.info["text"])
        app.form.party_buttons["Default"].invoke()
        self.assertEqual(app.form.line["text"], "summer")
        app.form.change_party("Multiplayer")
        app.mode_options.switch("rooms")
        app.mode_options.move(1, -1)
        from aa_cli.config.plan import CARD_ORDER

        app.mode_options.switch("cards")
        app.mode_options.cards.selection_clear(0, "end")
        app.mode_options.cards.selection_set(2)
        app.mode_options.shift(-999)
        self.assertEqual(shell.live.plan.cards[0], CARD_ORDER[2])
        self.assertEqual(load_priorities(app.file)[0], shell.live.plan)
        app.mode_options.apply(CARD_ORDER)
        app.mode_options.switch("rooms")
        app.profiles.name.set("Dungeon test")
        app.profiles.save()
        app.settings.choices["Ember"].invoke()
        app.mode_options.move(0, 1)
        self.assertEqual(shell.live.plan, plan)
        app.settings.reset.invoke()
        self.assertEqual(shell.live.plan.lane_percent, 50)
        self.assertEqual(shell.live.plan.placement, plan.placement)
        app.profiles.load()
        self.assertEqual(app.settings.percent["text"], "66%")
        self.assertEqual(app.theme_name, "Ember")
        self.assertEqual(shell.live.plan, plan.edit(["rooms", "shop"]))
        self.assertEqual(load_priorities(app.file), (shell.live.plan, labels))
        app.show(2)
        from aa_cli.storage.recoveries import append_recovery

        append_recovery(
            Path(tmp.name),
            "sample",
            "Walled City Act 4",
            kind="Movement",
            outcome="Resumed",
            retries=2,
            seconds=67,
        )
        stats = app.console.dashboard
        stats.open()
        stats.views["Recovery"].invoke()
        pump(0.08)
        self.assertEqual([item["text"] for item in stats.chips], ["1", "1", "0", "2"])
        self.assertIn("100.0%", stats.rate["text"])
        self.assertIn("1m 07s", stats.rate["text"])
        self.assertEqual(stats.metrics[3][0]["text"], "Movement")
        self.assertEqual(len(stats.bar.find_all()), 20)
        self.assertLessEqual(stats.rate.winfo_reqwidth(), stats.rate.winfo_width())
        stats.export.invoke()
        self.assertTrue((Path(tmp.name) / "recovery-all.csv").exists())
        stats.views["Farming"].invoke()
        self.assertEqual(stats.titles[0]["text"], "Results")
        self.assertEqual(stats.chips[0]["text"], "0")
        from aa_cli.storage.history import append_match

        append_match(
            Path(tmp.name),
            {
                "level": "Walled City Act 4",
                "complete": True,
                "outcome": "Victory",
                "gems": 1234,
                "gold": 50,
            },
        )
        append_match(Path(tmp.name), {"level": "Dungeon", "type": "chest", "chest": "rare"})
        stats.views["Rewards"].invoke()
        pump(0.08)
        self.assertEqual([item["text"] for item in stats.chips], ["1234", "50", "—", "1"])
        self.assertEqual(stats.metrics[0][1]["text"], "1,234")
        self.assertEqual(stats.metrics[5][0]["text"], "Rare chests opened")
        self.assertEqual(str(stats.metrics[5][1]["text"]), "1")
        for tab in stats.views.values():
            self.assertLessEqual(tab.winfo_reqwidth(), tab.winfo_width())
        stats.level.set("Dungeon")
        stats.draw()
        self.assertEqual(stats.chips[0]["text"], "—")
        self.assertEqual(stats.chips[3]["text"], "1")
        stats.views["Recovery"].invoke()
        self.assertEqual(stats.level.get(), "All levels")
        self.assertIn("100.0%", stats.rate["text"])
        stats.place_forget()
        app.execute("plan lane 35")
        self.assertEqual(app.settings.percent["text"], "35%")
        app.execute("plan upgrade --focus 1 2")
        self.assertEqual(shell.live.plan.upgrades, (1, 2))
        app.execute("demo manual")
        self.assertEqual(shell.controller.state, "paused")
        root.focus_force()
        pump(0.08)
        root.event_generate("<F8>")
        pump(0.15)
        self.assertEqual(shell.controller.state, "stopped")
        app.show(0)
        for i, mode in enumerate(app.form.catalog):
            app.form.mode_box.current(i)
            app.form.change_mode()
            self.assertTrue(app.form.line["text"].startswith(mode))
            if mode == "mansion":
                self.assertFalse(app.form.stage.master.winfo_manager())
                self.assertEqual(app.form.difficulty.master.winfo_manager(), "place")
                self.assertEqual(app.form.line["text"], "mansion")
                app.form.difficulty.current(1)
                app.form.update_preview()
                self.assertEqual(app.form.line["text"], "mansion --hard")
            else:
                self.assertFalse(app.form.difficulty.master.winfo_manager())
                if mode == "summer":
                    self.assertEqual(app.form.mode_button.winfo_manager(), "place")
                else:
                    self.assertEqual(app.form.stage.master.winfo_manager(), "place")
                self.assertNotIn("--hard", app.form.line["text"])
        app.form.mode_box.current(0)
        app.form.change_mode()
        app.form.wave.set("50")
        app.form.select_action("Repeat")
        self.assertEqual(app.form.line["text"], "repeat infinite Planet Greenie --solo --wave 50")
        form = app.form
        form.limits.targets["gems"].set("1500")
        self.assertTrue(form.line["text"].endswith("--gems 1500"))
        form.limits.resource_picker.current(1)
        form.limits.change_resource()
        form.limits.targets["gold"].set("2300")
        self.assertIn("--gold 2300", form.line["text"])
        self.assertNotIn("--gems", form.line["text"])
        self.assertFalse(form.limits.fields["gems"].winfo_manager())
        self.assertEqual(form.limits.fields["gold"].winfo_manager(), "place")
        form.mode_box.current(list(MODES).index("dungeon"))
        form.change_mode()
        self.assertNotIn("--gold", form.line["text"])
        form.limits.resource_picker.current(1)
        form.limits.change_resource()
        form.limits.targets["rare_chests"].set("4")
        self.assertTrue(form.line["text"].endswith("--rare-chests 4"))
        for name in ("rare_chests", "gold", "gems"):
            form.limits.targets[name].set("")
        form.mode_box.current(0)
        form.change_mode()
        app.form.party_buttons["Multiplayer"].invoke()
        self.assertEqual(app.form.line["text"], "repeat infinite Planet Greenie --multiplayer")
        self.assertFalse(app.form.extra.winfo_manager())
        app.form.party_buttons["Solo"].invoke()
        self.assertEqual(app.form.line["text"], "repeat infinite Planet Greenie --solo --wave 50")
        if not app.dock:
            self.skipTest("Desktop too small for a paired window")
        window = tk.Toplevel(root)
        window.title("AA desktop test window")
        window.geometry("830x615+30+40")
        window.configure(bg="#195aa7")
        tk.Frame(window, bg="#ed7032").place(x=0, y=0, relwidth=1, height=120)
        pump()
        u = api.user
        h = u.GetAncestor(window.winfo_id(), GA_ROOT)
        before = api.rects(h)
        api.candidate = Window(h, api.window_pid(h), "test-window")
        app.update_dock(False)
        pump()
        self.assertEqual(api.rects(h)[2], (800, 600))
        real_work = api.work
        original, monitor = real_work(h)
        for width, height in ((1366, 720), (1920, 1032), (1280, 680), (2560, 1392)):
            with patch.object(api, "work", return_value=((*original[:2], width, height), monitor)):
                app.update_dock(False)
                pump(0.15)
                self.assertTrue(app.dock.enabled)
                self.assertIsNotNone(
                    app.dock.opening,
                    (
                        width,
                        height,
                        app.dock.message,
                        app.layout_key,
                        api.rects(app.dock.host),
                        api.rects(h),
                    ),
                )
                left, top, w, ht = app.dock.opening
                self.assertGreaterEqual(min(left, top), 0)
                self.assertLessEqual(left + w, app.stage.winfo_width())
                self.assertLessEqual(top + ht, app.stage.winfo_height())
                self.assertEqual(api.rects(h)[2], (800, 600))
                self.assertLessEqual(api.rects(app.dock.host)[0][2], width)
                self.assertLessEqual(api.rects(app.dock.host)[0][3], height)
                if width < 1500:
                    self.assertEqual(app.tab_count, 6)
                    app.tabs[4].invoke()
                    self.assertIn("Start queue", app.action["text"])
                    # The global Run timer cannot apply to just one queued task.
                    app.form.limits.minutes.set("12")
                    app.tasks.add.invoke()
                    self.assertFalse(app.tasks.rows)
                    self.assertIn("timer", app.last_message[0])
                    app.form.limits.minutes.set("")
                    app.tasks.add.invoke()
                    self.assertEqual(app.tasks.rows[-1].line, app.form.line["text"])
                    app.tasks.actions[2].invoke()
                    self.assertFalse(app.tasks.rows)
                    app.tabs[-1].invoke()
                    pump(0.05)
                    self.assertEqual(app.tab, 5)
                    self.assertGreater(app.settings.winfo_rootx(), app.stage.winfo_rootx())
                    self.assertLessEqual(
                        app.settings.winfo_y() + app.settings.winfo_height(),
                        app.action.winfo_rooty() - root.winfo_rooty(),
                    )
                else:
                    self.assertEqual(app.tab_count, 5)
                    self.assertEqual(app.tab, 0)
                    self.assertLessEqual(
                        app.settings.winfo_rootx() + app.settings.winfo_width(), app.stage.winfo_rootx()
                    )
                self.assertTrue(app.settings.winfo_ismapped())
                self.assertEqual(app.settings.percent["text"], "35%")
                before_theme = (app.dock.opening, api.client_box(h))
                app.settings.choices["Rose" if width < 1500 else "Midnight"].invoke()
                pump(0.04)
                self.assertEqual((app.dock.opening, api.client_box(h)), before_theme)
                self.assertEqual(str(root.attributes("-transparentcolor")), app.dock.hole["bg"])
        with patch.object(api, "work", return_value=((*original[:2], 1920, 1032), monitor)):
            window.minsize(960, 600)
            pump(0.6)
            app.update_dock(False)
            self.assertEqual(api.rects(h)[2], (960, 720))
            self.assertIsNotNone(app.dock.opening)
            self.assertGreaterEqual(app.stage.winfo_width(), 960)
            window.minsize(1, 1)
        app.dock.display = None
        app.update_dock(False)
        root.geometry("+4+4")
        pump(0.25)
        self.assertLessEqual(root.winfo_x(), 10)
        pump(0.75)
        left, top, width, height = api.rects(h)[1]
        stage = app.dock.stage
        self.assertEqual(
            app.dock.opening, (left - stage.winfo_rootx(), top - stage.winfo_rooty(), width, height)
        )
        u.WindowFromPoint.argtypes = [wintypes.POINT]
        u.WindowFromPoint.restype = wintypes.HWND
        # When a different app owns focus it can legitimately cover this test.
        # Always check the transparent opening. Hit-test the composed desktop
        # only while one of the two test windows actually owns the foreground.
        self.assertTrue(app.dock.hole.winfo_ismapped())
        self.assertEqual(str(root.attributes("-transparentcolor")), app.dock.hole["bg"])
        self.assertEqual(app.dock.link.target, (api.candidate, api.client_box(h)))
        if u.GetForegroundWindow() in (app.dock.host, h):
            for x, y in ((400, 330), (4, 40), (793, 598)):
                point = wintypes.POINT(left + x, top + y)
                self.assertEqual(u.GetAncestor(u.WindowFromPoint(point), GA_ROOT), h)
            from aa_cli.desktop.windows import ClientPixels

            client = ClientPixels(u)
            sample = client.grab(api.client_box(h))
            self.assertEqual(sample.size, (800, 600))
            self.assertEqual(sample.getpixel((400, 40)), (237, 112, 50))
            self.assertEqual(sample.getpixel((400, 460)), (25, 90, 167))
        root.iconify()
        pump(0.65)
        self.assertTrue(u.IsIconic(h))
        root.deiconify()
        pump(0.65)
        self.assertFalse(u.IsIconic(h))

        def fake_match(run):
            run.units = {1: Unit(), 2: Unit("Zombie")}
            run.units[1].panel_name = "Elyssia (Abyssal)"
            run.last_wave_number = 7
            run.placed[1] = 2
            run.note("Testing the read-only live panel")
            run.cancel.wait(5)
            return "Stopped"

        with (
            patch.object(Run, "run", fake_match),
            patch.object(u, "SetForegroundWindow", wraps=u.SetForegroundWindow) as activate,
        ):
            app.start()
            pump()
            self.assertTrue(shell.live.active)
            self.assertTrue(app.settings.locked)
            app.settings.choices["Rose"].invoke()
            self.assertEqual(app.theme_name, "Midnight")
            app.settings.steps[0].invoke()
            self.assertEqual(shell.live.session.plan.lane_percent, 35)
            activate.assert_called_once_with(h)
            self.assertIs(shell.live.session.dock_link, app.dock.link)
            initial_target = app.dock.link.target
            # Simulate a display move during an action, and the game changing
            # size on load. The UI must never wait on a held button or key.
            with app.dock.link.lock:
                root.geometry("+95+35")
                pump(0.12)
                self.assertTrue(app.dock.link.pending)
                self.assertEqual(api.client_box(h), initial_target[1])
            pump(0.38)
            self.assertNotEqual(app.dock.link.target, initial_target)
            self.assertEqual(app.dock.link.target, (api.candidate, api.client_box(h)))
            window.geometry("925x715+24+30")
            pump(0.72)
            self.assertEqual(api.client_box(h)[2:], (800, 600))
            self.assertEqual(app.dock.link.target, (api.candidate, api.client_box(h)))
            self.assertFalse(app.dock.link.pending)
            self.assertEqual(shell.live.session.plan, shell.live.plan)
            self.assertEqual(app.live.items[0][1]["text"], "Elyssia (Abyssal)")
            self.assertEqual(app.live.items[1][1]["text"], "Zombie")
            self.assertIn("Wave 7", app.live.summary["text"])
            shell.live.session.phase = "recovering"
            from aa_cli.gameplay.errors import PlacementBlocked

            shell.live.session.recovery_stats.begin(shell.live.session, PlacementBlocked("stuck"))
            shell.live.session.recovery_stats.retry()
            shell.live.session.note("Recovery | Checking every 15s without moving | Placement failed")
            pump(0.18)
            self.assertIn("Recovering", app.live.summary["text"])
            self.assertIn("F7 pauses checks", app.live.activity["text"])
            self.assertIn("without moving", app.live.detail["text"])
            self.assertIn("Placement", app.live.stats["text"])
            self.assertIn("Retries 1", app.live.stats["text"])
            self.assertIn("Placement failed", app.live.detail["text"])
            worker = shell.live.thread
            for expected in ("Resume", "Pause", "Resume"):
                app.action.invoke()
                pump(0.13)
                self.assertIn(expected, app.action["text"])
                self.assertIs(shell.live.thread, worker)
                self.assertEqual(shell.live.session.control.paused, expected == "Resume")
            app.stop_button.invoke()
            pump()
            self.assertFalse(shell.live.active)
            self.assertFalse(app.settings.locked)
            self.assertIn("Start run", app.action["text"])
            self.assertFalse(app.live.winfo_ismapped())
        app.toggle_dock()
        pump()
        self.assertEqual(api.rects(h), before)
        app.toggle_dock()
        pump(0.7)
        self.assertEqual(api.rects(h)[2], (800, 600))
        app.dock.detach()
        self.assertEqual(api.rects(h), before)

    def test_compact_settings_drag_save_failure_and_reopen(self):
        """All edits use the temporary data directory, including the second startup."""
        import tkinter as tk

        from aa_cli.cli import Shell
        from aa_cli.config.settings import Settings
        from aa_cli.gui import theme
        from aa_cli.gui.app import Companion
        from aa_cli.gui.model import load_priorities

        with TemporaryDirectory() as path:
            for reopening in (False, True):
                root = tk.Tk()
                shell = Shell(Settings.load(Path(path)))
                app = Companion(root, shell, None)
                try:
                    app.tabs[-1].invoke()
                    root.update()
                    panel = app.settings
                    slider = panel.slider
                    self.assertTrue(slider.winfo_ismapped())
                    if reopening:
                        self.assertEqual(app.theme_name, "Forest")
                        self.assertEqual(app.action["bg"], theme.PALETTES["Forest"].accent)
                        self.assertEqual(panel.percent["text"], "76%")
                        self.assertFalse(shell.live.plan.click_to_move)
                        self.assertFalse(shell.live.plan.teleport_spawn)
                        app.action.invoke()
                        self.assertEqual(app.tab, 0)
                        self.assertFalse(shell.live.active)
                        continue

                    from tkinter import ttk

                    # Tk caches this list the first time a combobox opens.
                    # Exercise that case without posting a real interactive menu.
                    box = app.form.mode_box
                    popup = root.tk.call("ttk::combobox::PopdownWindow", str(box))
                    listing = f"{popup}.f.l"
                    app.console.write("Keep this line.", "command")
                    contents = app.console.output.get("1.0", "end")
                    for name in ("Forest", "Ember", "Rose", "Midnight", "Forest"):
                        panel.choices[name].invoke()
                        root.update()
                        colors = theme.PALETTES[name]
                        self.assertEqual(app.theme_name, name)
                        self.assertEqual(app.action["bg"], colors.accent)
                        self.assertEqual(app.stop_button["bg"], colors.stop)
                        self.assertEqual(panel["bg"], colors.panel)
                        self.assertEqual(root.tk.call(listing, "cget", "-background"), colors.field)
                        self.assertEqual(ttk.Style(root).lookup("TCombobox", "background"), colors.field)
                        self.assertEqual(app.console.output.get("1.0", "end"), contents)
                        self.assertEqual(app.console.output.tag_cget("error", "foreground"), colors.error)
                    with patch("aa_cli.gui.theme.write_json", side_effect=OSError("disk full")):
                        panel.choices["Rose"].invoke()
                    self.assertEqual(theme.preference(app.theme_file), "Forest")
                    self.assertEqual(app.theme_name, "Forest")

                    x = 10 + round((slider.winfo_width() - 20) * 0.75)
                    slider.event_generate("<ButtonPress-1>", x=50, y=13)
                    slider.event_generate("<B1-Motion>", x=x, y=13)
                    self.assertEqual(panel.percent["text"], "75%")
                    self.assertEqual(shell.live.plan.lane_percent, 50)
                    slider.event_generate("<ButtonRelease-1>", x=x, y=13)
                    self.assertEqual(load_priorities(app.file)[0].lane_percent, 75)
                    panel.steps[1].invoke()
                    self.assertEqual(panel.percent["text"], "76%")
                    panel.switches["walk-to-lane"].invoke()
                    self.assertFalse(slider.enabled)
                    panel.steps[0].invoke()
                    self.assertEqual(panel.percent["text"], "76%")
                    self.assertEqual(panel.switches["click-to-move"]["state"], "disabled")
                    panel.switches["walk-to-lane"].invoke()
                    panel.switches["click-to-move"].invoke()
                    panel.switches["teleport-spawn"].invoke()
                    with patch("aa_cli.gui.app.save_priorities", side_effect=OSError("disk full")):
                        panel.steps[0].invoke()
                        self.assertEqual(panel.percent["text"], "76%")
                        self.assertIn("disk full", app.status["text"])
                        app.execute("plan lane 25")
                        self.assertEqual(shell.live.plan.lane_percent, 76)
                    self.assertEqual(load_priorities(app.file)[0], shell.live.plan)
                finally:
                    app.close()
                    shell.close()
