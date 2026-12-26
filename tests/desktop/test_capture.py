"""Reject frames from the wrong window or a player that lost focus during capture."""

import unittest
from unittest.mock import Mock, patch

from PIL import Image

from aa_cli.desktop.windows import Window, WindowsCapture


class WindowCaptureContracts(unittest.TestCase):
    def setUp(self):
        # Simulate Win32 responses. These tests do not bind native Windows libraries.
        self.capture = object.__new__(WindowsCapture)
        self.window = Window(901, 2, "RobloxPlayerBeta.exe")
        self.capture.user = Mock()
        self.capture.identify = Mock(return_value=self.window)

    @patch("aa_cli.desktop.windows.ImageGrab.grab")
    def test_refuses_unrecognized_window_before_capture(self, grab):
        self.capture.identify.return_value = None
        with self.assertRaisesRegex(OSError, "Focus"):
            self.capture.capture()
        grab.assert_not_called()

    @patch("aa_cli.desktop.windows.ImageGrab.grab")
    def test_discards_frames_after_focus_change(self, grab):
        grab.return_value = Image.new("RGB", (128, 128))
        self.capture.identify.side_effect = [self.window, None]
        with self.assertRaisesRegex(OSError, "changed"):
            self.capture.capture()
        grab.assert_called_once_with(window=901)

    @patch("aa_cli.desktop.windows.ImageGrab.grab")
    def test_rejects_black_capture(self, grab):
        grab.return_value = Image.new("RGB", (128, 128))
        with self.assertRaisesRegex(OSError, "Blank"):
            self.capture.capture()

    @patch("aa_cli.desktop.windows.ImageGrab.grab")
    def test_returns_only_selected_window_image(self, grab):
        grab.return_value = Image.effect_noise((160, 90), 64)
        self.assertEqual(self.capture.capture().size, (160, 90))
        grab.assert_called_once_with(window=901)
