"""Check the logo Windows requests from the companion, independently of Roblox."""

import os
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from aa_cli.desktop.dock import (
    GA_ROOT,
    GWL_EXSTYLE,
    TASKBAR_ID,
    WS_EX_APPWINDOW,
    WS_EX_TOOLWINDOW,
    Dock,
    set_taskbar_identity,
)


class TaskbarTests(unittest.TestCase):
    def test_application_group_is_stable_across_releases(self):
        """Windows should group this GUI under AA-CLI, separately from other Python windows."""
        with patch("aa_cli.desktop.dock.ct.WinDLL", create=True) as library:
            identify = library.return_value.SetCurrentProcessExplicitAppUserModelID
            identify.return_value = 0
            set_taskbar_identity()
            identify.assert_called_once_with(TASKBAR_ID)
            self.assertEqual(TASKBAR_ID, "Jerrytd579.AACLI.Companion")

    def test_borderless_style_only_updates_the_new_companion_handle(self):
        """Preserve existing flags such as transparency, and never touch the player."""
        user = Mock()
        user.GetAncestor.return_value = 42
        user.GetWindowLongW.return_value = WS_EX_TOOLWINDOW | 0x80000
        root = Mock()
        root.state.return_value = "normal"
        root.winfo_id.return_value = 17
        dock = SimpleNamespace(root=root, api=SimpleNamespace(user=user), link=SimpleNamespace())
        self.assertEqual(Dock.change_frame(dock, True), 42)
        user.GetAncestor.assert_called_once_with(17, GA_ROOT)
        user.SetWindowLongW.assert_called_once_with(42, GWL_EXSTYLE, WS_EX_APPWINDOW | 0x80000)
        self.assertEqual(dock.link.host, 42)
        root.withdraw.assert_called_once()
        root.deiconify.assert_called_once()
        user.GetAncestor.return_value = 43
        self.assertEqual(Dock.change_frame(dock, False), 43)
        self.assertEqual(dock.link.host, 43)
        user.SetWindowLongW.assert_called_once()

    @unittest.skipUnless(os.name == "nt" and os.getenv("AA_TEST_UI") == "1", "Requires Windows Tk")
    def test_windows_receives_both_icons_on_start_and_theme_change(self):
        """Ask the invisible native window for the icons Windows uses in the taskbar."""
        import ctypes as ct
        import tkinter as tk
        from ctypes import wintypes as w

        from aa_cli.desktop.dock import Native
        from aa_cli.gui import theme
        from aa_cli.gui.appearance import icon_art, set_window_icons

        user = Native().user
        user.SendMessageW.argtypes = [w.HWND, w.UINT, w.WPARAM, w.LPARAM]
        user.SendMessageW.restype = ct.c_ssize_t
        root = tk.Tk()
        root.withdraw()
        self.addCleanup(root.destroy)
        root.update_idletasks()
        dock = SimpleNamespace(root=root, api=SimpleNamespace(user=user), link=SimpleNamespace())
        self.addCleanup(setattr, theme, "current", theme.current)
        previous = ()
        for i, name in enumerate(theme.PALETTES):
            theme.select(name)
            set_window_icons(root)
            hwnd = Dock.change_frame(dock, bool(i % 2))
            # WM_GETICON asks the individual window, while a class default
            # alone would leave both these requests without a response.
            handles = tuple(user.SendMessageW(hwnd, 0x007F, kind, 0) for kind in (0, 1))
            self.assertTrue(all(handles))
            self.assertNotEqual(*handles)
            self.assertNotEqual(handles, previous)
            previous = handles
            self.assertFalse(user.GetWindowLongW(hwnd, GWL_EXSTYLE) & WS_EX_TOOLWINDOW)
            self.assertEqual(root.state(), "withdrawn")
            image = icon_art()
            colors = {rgb[:3] for _, rgb in image.getcolors()}
            for color in (theme.current.accent, theme.current.good):
                self.assertIn(tuple(bytes.fromhex(color[1:])), colors)
