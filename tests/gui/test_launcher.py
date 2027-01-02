"""Check the GUI entry point without launching Roblox, pip or a desktop window."""

import runpy
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from aa_cli import launcher


class LauncherTests(unittest.TestCase):
    def test_checkout_script_passes_options_to_gui_only(self):
        args = ["--detached", "--data-dir", "a path with spaces"]
        with (
            patch.object(launcher, "open_companion") as start,
            patch.object(sys, "argv", ["AA-CLI.pyw", *args]),
        ):
            runpy.run_path(str(launcher.ROOT / "AA-CLI.pyw"), run_name="__main__")
        start.assert_called_once_with(launcher.ROOT, args)

    def test_clean_environment_installs_before_starting_without_a_shell(self):
        with tempfile.TemporaryDirectory(prefix="GUI & tests ") as folder:
            root = Path(folder)
            python = root / ".venv" / "Scripts" / "python.exe"
            steps = launcher.setup_steps(root)
            self.assertEqual(steps[0][1][1:], ["-I", "-m", "venv", ".venv"])
            self.assertEqual(steps[1][1], [str(python), "-I", "-m", "pip", "install", "."])
            with (
                patch.object(launcher, "setup_window", return_value=True) as progress,
                patch.object(subprocess, "Popen") as start,
            ):
                launcher.open_companion(root, ["--detached"])
            progress.assert_called_once_with(root, steps)
            (command,) = start.call_args.args
            params = start.call_args.kwargs
            self.assertEqual(
                command, [str(python.with_name("pythonw.exe")), "-m", "aa_cli", "--gui", "--detached"]
            )
            self.assertEqual(params["cwd"], root)
            self.assertEqual(params["env"]["AA_REPORT_DIR"], str(root / "reports"))
            self.assertEqual(params["creationflags"], getattr(subprocess, "CREATE_NO_WINDOW", 0))
            self.assertFalse(params.get("shell"))

    def test_ready_install_needs_no_setup_window(self):
        with (
            patch.object(launcher, "setup_steps", return_value=[]),
            patch.object(launcher, "setup_window") as progress,
            patch.object(subprocess, "Popen") as start,
        ):
            launcher.open_companion(launcher.ROOT, [])
        progress.assert_not_called()
        start.assert_called_once()

    def test_setup_failure_or_cancel_does_not_start_the_companion(self):
        with (
            patch.object(launcher, "setup_steps", return_value=[("setup", [])]),
            patch.object(launcher, "setup_window", side_effect=[False, RuntimeError("install failed")]),
            patch.object(launcher, "show_error") as warning,
            patch.object(subprocess, "Popen") as start,
        ):
            launcher.open_companion(launcher.ROOT, [])
            warning.assert_not_called()
            launcher.open_companion(launcher.ROOT, [])
            self.assertIn("install failed", str(warning.call_args.args[0]))
            start.assert_not_called()

    def test_setup_keeps_output_in_a_file_and_stops_at_first_error(self):
        with (
            tempfile.TemporaryDirectory() as folder,
            patch.dict(sys.modules, {"tkinter": MagicMock()}),
            patch.object(subprocess, "Popen") as start,
        ):
            process = start.return_value.__enter__.return_value
            process.returncode = 1
            process.poll.side_effect = [None, 1]
            process.wait.side_effect = subprocess.TimeoutExpired("python", 0.12)
            steps = [("Creating environment", ["python"]), ("Installing packages", ["pip"])]
            with self.assertRaisesRegex(RuntimeError, "setup.log"):
                launcher.setup_window(Path(folder), steps)
            start.assert_called_once()
            params = start.call_args.kwargs
            self.assertEqual(params["creationflags"], getattr(subprocess, "CREATE_NO_WINDOW", 0))
            self.assertEqual(params["stderr"], subprocess.STDOUT)
            self.assertEqual(params["stdin"], subprocess.DEVNULL)
            log = Path(folder) / "reports" / "setup.log"
            self.assertEqual(Path(params["stdout"].name), log)
            self.assertTrue(params["stdout"].closed)
            self.assertIn("Creating environment", log.read_text())
