"""Set up the checkout once for both Windows launchers using only Python's standard library.

Windows opens AA-CLI.pyw with its windowless Python interpreter. The
terminal launcher can run this module directly, even before dependencies
exist. Both compare the checkout version to the private environment and
only install when needed. The companion itself still runs via cli.main.
"""

import os
import runpy
import subprocess
import sys
from importlib.metadata import distributions
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HIDDEN = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def setup_steps(root):
    """Return ordered (description, argument list) pairs without changing the environment."""
    env = root / ".venv"
    python = env / "Scripts" / "python.exe"
    steps = []
    if not python.is_file() or not python.with_name("pythonw.exe").is_file():
        if sys.version_info < (3, 11):
            raise RuntimeError("Install Python 3.11 or newer, including Tcl/Tk, and reopen AA-CLI.")
        # pythonw can start a regular interpreter without creating a
        # console. This lets venv and pip write useful setup logs.
        base = str(Path(sys.executable).with_name("python.exe"))
        steps.append(("Creating the local environment", [base, "-I", "-m", "venv", ".venv"]))
    else:
        # Look only inside this checkout's environment. Stale .egg-info
        # in the source tree can otherwise hide an update or force a reinstall.
        site = env / "Lib" / "site-packages"
        installed = next(distributions(name="aa-observer-cli", path=[str(site)]), None)
        version = runpy.run_path(str(root / "aa_cli" / "__init__.py"))["__version__"]
        if installed is not None and installed.version == version:
            return []
    steps.append(("Installing AA-CLI and dependencies", [str(python), "-I", "-m", "pip", "install", "."]))
    return steps


def setup_window(root, steps):
    """Show installation progress without a console. Closing cancels launch after the active step."""
    import tkinter as tk
    from tkinter import ttk

    log = root / "reports" / "setup.log"
    log.parent.mkdir(parents=True, exist_ok=True)
    window = tk.Tk()
    window.title("AA-CLI setup")
    window.resizable(False, False)
    label = ttk.Label(window, anchor="center", width=50)
    label.pack(padx=24, pady=(22, 10))
    bar = ttk.Progressbar(window, mode="indeterminate")
    bar.pack(padx=24, pady=(0, 22), fill="x")
    bar.start()
    # Do not kill pip midway through installing packages. If the user
    # closes this window, finish only the running step and stay closed.
    window.protocol("WM_DELETE_WINDOW", window.withdraw)
    try:
        with log.open("wb") as stream:
            for title, command in steps:
                label.configure(text=title + "…")
                window.update()
                if window.state() == "withdrawn":
                    return False
                stream.write((title + "\n").encode("utf-8"))
                stream.flush()
                with subprocess.Popen(
                    command,
                    cwd=root,
                    creationflags=HIDDEN,
                    stdin=subprocess.DEVNULL,
                    stdout=stream,
                    stderr=subprocess.STDOUT,
                ) as process:
                    while process.poll() is None:
                        window.update()
                        try:
                            process.wait(timeout=0.12)
                        except subprocess.TimeoutExpired:
                            pass
                if window.state() == "withdrawn":
                    return False
                if process.returncode:
                    raise RuntimeError(f"{title} failed. Check the setup log at\n{log}")
        return True
    finally:
        window.destroy()


def show_error(message):
    """Report startup failures even on a Windows Python install that has no Tk or console."""
    import ctypes

    ctypes.windll.user32.MessageBoxW(None, str(message), "AA-CLI could not start", 0x10)


def open_companion(root, arguments):
    """Start the real GUI in this checkout and pass through options such as --detached."""
    try:
        steps = setup_steps(root)
        if steps and not setup_window(root, steps):
            return
        pythonw = root / ".venv" / "Scripts" / "pythonw.exe"
        subprocess.Popen(
            [str(pythonw), "-m", "aa_cli", "--gui", *arguments],
            cwd=root,
            env={**os.environ, "AA_REPORT_DIR": str(root / "reports")},
            creationflags=HIDDEN,
        )
    except Exception as error:
        show_error(error)


if __name__ == "__main__":
    # Start-AA.cmd already has a terminal. Let pip display its normal
    # output there and return any failure before trying to start a run.
    for _, command in setup_steps(ROOT):
        subprocess.run(command, cwd=ROOT, check=True)
