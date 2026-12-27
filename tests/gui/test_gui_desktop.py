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
        self.assertEqual(app.form.duration.winfo_manager(), "place")
        app.form.minutes.set("12")
        app.form.select_action("Once")
        self.assertFalse(app.form.duration.winfo_manager())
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
        pump(0.1)
        grip = editor.items[3].winfo_children()[0]
        grip.event_generate("<ButtonPress-1>", x=8, y=14)
        grip.event_generate("<B1-Motion>", x=8, y=-119)
        grip.event_generate("<ButtonRelease-1>", x=8, y=-119)
        self.assertEqual(editor.order.upgrades[0], 4)
        editor.toggle_focus()
        editor.switch(True)
        editor.caps[2].set("2")
        editor.toggle_slot(6)
        app.show(0)
        plan, labels = load_priorities(app.file)
        self.assertEqual(plan, shell.live.plan)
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
        app.form.select_action("Once")
        self.assertEqual(app.form.line["text"], "summer --multiplayer")
        self.assertEqual(app.form.lobby.winfo_manager(), "place")
        self.assertIn("Find Match from the lobby and stops at results", app.form.info["text"])
        app.form.party_buttons["Default"].invoke()
        self.assertEqual(app.form.line["text"], "summer")
        app.form.change_party("Multiplayer")
        app.profiles.move(1, -1)
        from aa_cli.config.plan import CARD_ORDER

        app.profiles.switch("cards")
        app.profiles.cards.selection_clear(0, "end")
        app.profiles.cards.selection_set(2)
        app.profiles.shift(-999)
        self.assertEqual(shell.live.plan.cards[0], CARD_ORDER[2])
        self.assertEqual(load_priorities(app.file)[0], shell.live.plan)
        app.profiles.apply(CARD_ORDER)
        app.profiles.switch("rooms")
        app.profiles.name.set("Dungeon test")
        app.profiles.save()
        app.profiles.move(0, 1)
        self.assertEqual(shell.live.plan, plan)
        app.profiles.load()
        self.assertEqual(shell.live.plan, plan.edit(["rooms", "shop"]))
        self.assertEqual(load_priorities(app.file), (shell.live.plan, labels))
        app.show(2)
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
        app.form.mode_box.current(0)
        app.form.change_mode()
        app.form.wave.set("50")
        app.form.select_action("Repeat")
        self.assertEqual(app.form.line["text"], "repeat infinite Planet Greenie --solo --wave 50")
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
                self.assertLessEqual(api.rects(app.dock.host)[0][3], height)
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
            self.assertFalse(app.live.winfo_ismapped())
        app.toggle_dock()
        pump()
        self.assertEqual(api.rects(h), before)
        app.toggle_dock()
        pump(0.7)
        self.assertEqual(api.rects(h)[2], (800, 600))
        app.dock.detach()
        self.assertEqual(api.rects(h), before)
