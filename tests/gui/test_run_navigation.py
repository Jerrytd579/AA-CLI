"""Opt-in Tk checks of the same buttons a new user sees. No player is attached."""

import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from aa_cli.config.plan import CARD_ORDER
from aa_cli.gui.model import MODES, load_priorities


@unittest.skipUnless(
    os.name == "nt" and os.getenv("AA_TEST_UI") == "1", "Requires Windows Tk and AA_TEST_UI=1"
)
class RunNavigation(unittest.TestCase):
    """Exercise the companion with a temporary library and no window or game controls."""

    def setUp(self):
        """Delay desktop imports until Tk checks have been requested explicitly."""
        import tkinter as tk

        from aa_cli.cli import Shell
        from aa_cli.config.settings import Settings
        from aa_cli.gui.app import Companion

        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = tk.Tk()
        root.withdraw()
        shell = Shell(Settings.load(Path(tmp.name)))
        self.addCleanup(shell.close)
        with patch.object(root, "deiconify"):
            self.app = Companion(root, shell, None)
        self.addCleanup(self.app.close)
        # Even a wrongly wired Start button must not send any input.
        self.app.execute = Mock()
        self.form = self.app.form
        self.errors = []
        root.report_callback_exception = lambda kind, error, tb: self.errors.append(error)

    def tearDown(self):
        """Fail on swallowed Tk callbacks and accidental Start actions."""
        self.assertEqual(self.errors, [])
        self.app.execute.assert_not_called()

    def mode(self, name):
        """Use the same mode selector and handler as the Run form."""
        self.form.mode_box.current(list(MODES).index(name))
        self.form.change_mode()

    def test_shortcuts_and_escape_preserve_the_draft(self):
        """One key or button should close each editor without running the command."""
        f, app = self.form, self.app
        self.mode("summer")
        f.select_action("Repeat")
        f.change_party("Multiplayer")
        cmd = "repeat summer --multiplayer"
        self.assertEqual(f.line["text"], cmd)
        f.preview_button.invoke()
        self.assertEqual(f.line.winfo_manager(), "place")
        f.mode_button.invoke()
        self.assertFalse(f.winfo_manager())
        self.assertEqual(app.action["text"], "Back to run")
        opts = app.mode_options
        self.assertIs(app.run_editor, opts)
        self.assertEqual(opts.section, "cards")
        self.assertFalse(any(t.winfo_manager() for t in opts.sections.values()))
        opts.select_rank(1)
        opts.key_move(-1)
        self.assertEqual(load_priorities(app.file)[0].cards[0], CARD_ORDER[1])
        self.assertEqual(app.return_to_run(), "break")
        self.assertFalse(opts.winfo_manager())
        self.assertEqual(f.line["text"], cmd)
        self.assertIn("Start run", app.action["text"])
        self.mode("dungeon")
        f.mode_button.invoke()
        self.assertEqual(opts.section, "rooms")
        self.assertIn("Skipped", opts.cards.get(0))
        opts.sections["reserves"].invoke()
        opts.reserve_name.insert(0, "Water Goddess")
        opts.add_reserve()
        self.assertIn("Water Goddess", opts.cards.get(0))
        app.action.invoke()
        self.assertIsNone(app.run_editor)
        f.stage.current(1)
        f.change_stage()
        self.assertEqual(f.route(), "dungeon keys")
        self.assertFalse(f.mode_button.winfo_manager())
        self.assertFalse(f.unit_button.winfo_manager())

    def test_limits_never_add_hidden_values_and_clear_resets_all(self):
        """Only the goals displayed for this mode may reach the shared command."""
        f, app = self.form, self.app
        f.select_action("Repeat")
        f.limit_button.invoke()
        opt = f.limits
        self.assertIs(app.run_editor, opt)
        self.assertFalse(opt.fields["wins"].winfo_manager())
        opt.minutes.set("11")
        opt.targets["gems"].set("1500")
        opt.targets["runs"].set("2")
        opt.targets["wins"].set("1")
        self.assertEqual(f.timer_minutes(), 11)
        self.assertIn("Runs 2", f.limit_button["text"])
        self.assertIn("Gems 1500", f.limit_button["text"])
        app.action.invoke()
        self.assertEqual(f.line["text"], "repeat infinite Planet Greenie --solo --runs 2 --gems 1500")
        self.mode("summer")
        self.assertEqual(f.line["text"], "repeat summer --runs 2 --wins 1")
        self.mode("dungeon")
        f.stage.current(1)
        f.change_stage()
        self.assertEqual(f.line["text"], "repeat dungeon keys")
        self.assertFalse(opt.active())
        f.select_action("Once")
        self.assertEqual(f.timer_minutes(), 0)
        self.assertFalse(f.limit_button.winfo_manager())
        f.select_action("Repeat")
        self.mode("area")
        self.assertEqual(f.timer_minutes(), 0)
        self.mode("infinite")
        f.limit_button.invoke()
        opt.reset_button.invoke()
        self.assertEqual(f.timer_minutes(), 0)
        self.assertTrue(all(not value.get() for value in opt.targets.values()))
        self.assertIn("No limits", f.limit_button["text"])
        self.assertEqual(f.line["text"], "repeat infinite Planet Greenie --solo")

    def test_reward_picker_remembers_each_activity_and_keeps_hidden_goals_out(self):
        """Moving between Gold, Rare chests and Pearls should preserve each explicit choice."""
        f = self.form
        f.select_action("Repeat")
        opt = f.limits
        for mode, name, amount in (("infinite", "gold", "84"), ("dungeon", "rare_chests", "7")):
            self.mode(mode)
            opt.resource_picker.current(opt.resources.index(name))
            opt.change_resource()
            opt.targets[name].set(amount)
        self.mode("summer")
        opt.targets["pearls"].set("3000")
        self.assertEqual(f.line["text"], "repeat summer --pearls 3000")
        self.mode("infinite")
        self.assertEqual(f.line["text"], "repeat infinite Planet Greenie --solo --gold 84")
        self.assertEqual(opt.resource_picker.get(), "Gold")
        self.mode("dungeon")
        self.assertEqual(f.line["text"], "repeat dungeon --keys 1 --rare-chests 7")
        self.assertEqual(opt.resource_picker.get(), "Rare chests")

    def test_preview_does_not_load_a_profile_and_save_does_not_rename_another(self):
        """Distinguish looking at a named plan from deliberately applying it."""
        app = self.app
        app.show(3)
        profiles = app.profiles
        self.assertEqual(str(profiles.load_button["state"]), "disabled")
        profiles.name.set("Summer team")
        profiles.save_button.invoke()
        app.settings.set_goal(70)
        profiles.name.set("Different target")
        profiles.save_button.invoke()
        profiles.chooser.set("Summer team")
        profiles.preview()
        self.assertIn("50%", profiles.summary["text"])
        self.assertIn("Battle Room", profiles.summary["text"])
        self.assertEqual(app.shell.live.plan.lane_percent, 70)
        profiles.load_button.invoke()
        self.assertEqual(app.shell.live.plan.lane_percent, 50)
        self.assertEqual(profiles.name.get(), "Summer team")
        self.assertEqual(len(profiles.library), 2)

    def test_team_rules_and_mode_drafts_survive_layout_changes(self):
        """The unit shortcut and game options stay usable at both panel widths."""
        f, app = self.form, self.app
        f.unit_button.invoke()
        self.assertEqual(app.tab, 1)
        rule = app.priority.unit_editor
        rule.name.set("Water Goddess")
        rule.select()
        self.assertIn("green platforms", rule.status["text"])
        rule.terrain.set("Hill")
        rule.save()
        self.assertIn("1", f.unit_button["text"])
        app.action.invoke()
        self.assertEqual(app.tab, 0)
        f.plan_button.invoke()
        self.assertFalse(rule.winfo_manager())
        app.show(0)
        self.mode("summer")
        f.mode_button.invoke()
        for gap, head, foot, sw, sh, width in [(8, 36, 0, 808, 636, 1280), (16, 66, 72, 818, 654, 1920)]:
            app.arrange(gap, head, foot, sw, sh, available=width)
            self.assertIs(app.run_editor, app.mode_options)
            self.assertEqual(app.action["text"], "Back to run")
            self.assertTrue(app.mode_options.winfo_manager())
            self.assertFalse(f.winfo_manager())
        app.show(3)
        self.assertIsNone(app.run_editor)
        self.assertFalse(app.mode_options.winfo_manager())
