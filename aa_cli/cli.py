"""Application entry point shared by the command line and desktop interface.

Follow main() for startup and Shell.execute() for a submitted command.
A live command returns after launching a worker. The shell remains available
to read status or request a stop while the worker handles game input.
"""

import argparse
import json
import logging
import os
import re
import sqlite3
import sys
import threading
from logging.handlers import RotatingFileHandler
from pathlib import Path

from aa_cli.config.commands import STANDALONE, parse_run, words
from aa_cli.config.levels import RUN_MODES, Levels, area_name
from aa_cli.config.settings import Settings
from aa_cli.config.tasks import TaskBook
from aa_cli.desktop.hotkey import StopKey
from aa_cli.desktop.windows import WindowsCapture
from aa_cli.gameplay.session import Live
from aa_cli.gui.selection import select_box
from aa_cli.offline.controller import Controller
from aa_cli.offline.simulation import CONTEXT
from aa_cli.offline.store import Store
from aa_cli.storage.diagnostics import diagnostic
from aa_cli.storage.files import read_png, write_png
from aa_cli.vision.hotbar import add_portrait, layout, portrait_templates
from aa_cli.vision.templates import load_templates, recognize, teach

from . import __version__
from .terminal import interactive_prompt

logger = logging.getLogger(__name__)

HELP = """Level selection and live match placement (Windows)
  modes                              Browse game categories
  levels [FILTER]                    List exact commands for one run
  repeat COMMAND                     Repeat until F8
  record COMMAND                     Play once and save frames and actions
  plan place 2:1 1 4 5               Place one slot 2, then fill 1, 4 and 5 only
  plan unit Carrot --terrain hill    Follow a card by name, also accepts --cap, --place and --upgrade
  plan unit remove Carrot            Remove its rule, plan unit reset clears all unit rules
  plan upgrade 2 1                   Order within groups. Income first, supports last
  plan upgrade --focus 2 1           Prioritize one damage tower until Max or stalled
  plan economy-first on|off          Max CEO and Bulby before other upgrades
  plan supports-last on|off          Upgrade Commander, Windsong and Elfy (Sylph) last
  plan commander-spa +6.4            Set Commander SPA change in percent, or use reset
  plan windsong-spa +6.7             Set Windsong SPA change in percent, or use reset
  plan elfy-spa 0                    Set Elfy (Sylph) SPA change in percent, or use reset
  plan lane 50                       Target 0–100% along the track from the heart
  plan walk-to-lane on|off           Walk before placement when the lane is visible
  plan click-to-move on|off          Allow Roblox's movement setting as a fallback
  plan teleport-spawn on|off         Use Teleport to Spawn on entry
  plan | plan reset                  View or clear this terminal's plan
  area mansion                       Teleport only (also challenges, raids, stadium)
  repeat daily challenge             Retry losses until cleared
  daily challenge                    Enter the gold Daily Challenge once unless cleared
  challenge                          Run the current Challenge once
  repeat challenge                   Return to lobby and re-enter immediately (F8 stops)
  stadium climb --solo               Play the next Stadium Climb once
  repeat stadium climb --solo        Verify Retry or Next Floor after each match
  stadium climb --solo --hordes      Enable Auto Hordes after a confirmed placement
  story Walled City 2                Play Act 2 (act number required)
  infinite Snowy Town                Start Infinite
  infinite Walled City --wave 50     Finish wave 50, then vote to lose
  infinite Ant Kingdom --multiplayer  Queue with Find Match
  infinite Shibuya District --solo   Friends Only and a one-player host check
  legend Magic Hills 1               Start Legend Act 1
  misty [day|night]                  Lock Day or Night, or let Auto prefer Night
  dungeon keys                       Collect available free Dungeon Keys
  dungeon                            One Dungeon combat room
  repeat dungeon                     Saved room priorities, optional --keys N
  summer | repeat summer             Solo Summer Hunt with pearl priorities
  repeat summer --multiplayer       Find Match to join and rejoin
  repeat summer --wins 3 --runs 8    Stop after three victories or eight matches
  repeat summer --pearls 50000       Stop after 50,000 confirmed new pearls
  repeat infinite Navy Bay --gems 500   Count verified Gem gains on results
  repeat story Magic Hills 1 --gold 500  Count labeled Gold gains on results
  repeat dungeon --chests 10         Finish after ten verified openings, including rare
  repeat dungeon --rare-chests 2     Count rare openings only, within the key limit
  repeat challenge --loss-streak 2   Stop on two consecutive confirmed defeats
  finish                             End Repeat at the next match result
  queue add repeat summer --runs 4   Save the current plan and a destination
  queue | queue start                Review tasks or start again at task one
  queue progress | queue resume      Inspect or continue saved progress from the lobby
  queue move 3 1 | queue remove 2    Reorder or remove saved tasks
  queue profile 2 [NAME]             Copy a named or active plan into task 2
  queue list | queue load NAME       Browse or restore a saved routine
  queue save NAME | update NAME      Save or explicitly replace a routine
  queue delete NAME                  Delete a routine without clearing tasks
  plan cards health speed pearls     Force top picks, then maximize pearls
  plan rooms shop rarechest chest    Rank rooms, plan rooms reset restores defaults
  plan reserves wind=Windsong "Dark Mage"   Rank Dungeon substitutes, then random legal types
  plan reserves reset                Use random allowed elements only
  plan dungeon-swaps off             Keep the equipped team when a room bans units
  plan dungeon-shrines on            Allow Shrine trades with a lasting Super Curse
  plan dungeon-curses on             Allow Cursed Room fights with a lasting Curse
  plan dungeon-assisted on           Pause for Shop purchases or Crossroads choices
  mansion                            Current Infinity Mansion room on Normal
  mansion --hard                     Hard difficulty, with the room skip on a win
  repeat infinity mansion            Advance on Next Room, retry on defeat
  raid Sand Village 2                Start Raid Act 2
  portal Sky                         Search for a Sky Portal (Friends Only)
  checkplay                          Test one lobby Play click and save the result
  checkwalk                          Test W once in Regular Stages and save the result
  pick LEVEL                         Click a visible map in the open Select World menu
  other NAME                         Run a custom or uncategorized level
  replay ZIP                         Check recorded decisions offline without Roblox
  preview LEVEL                      Save a placement preview without clicking
  levels add NAME                    Remember a new level for other NAME
  Type a mode and a space for the level menu. Arrows browse, Tab accepts, Enter runs.
Offline simulation
  demo [discover|strategy] [manual]   Start a new simulated match
  status | team | limits              Inspect the session and remembered caps
  pause | resume | stop               Control live play or simulation
  step                                Advance the paused simulator
  lookup "Unit Name"                  Look up a sourced community record
Windows observation
  window                             List visible desktop Roblox windows
  capture LABEL [COUNT]               In 4 seconds, capture 1–20 frames (0.4s apart)
Screenshot recognition, any platform
  teach PNG REGION LABEL [L T R B]    Drag a crop, or supply pixel edges
  hotbar PNG N [8 pixel edges]        Select first/last portrait regions once
  portrait PNG SLOT "Unit Name"        Learn an icon for every calibrated slot
  inspect PNG                         Recognize regions on a separate screenshot
  alerts [CHANNEL] [EVENTS]          off, sound, discord or both. Choose issues, finish or matches
  stats                              Last ten local match summaries
  stats [session|today|7d|30d|all]   Local totals by destination
  stats export [PERIOD]              Save a CSV of the totals in your data folder
  recovery [export] [PERIOD]         Recovery rate, retries and active downtime
  sites [on|off|clear]               Inspect or manage local placement memory
  routes [on|off|clear]              Inspect or manage local movement preferences
  paths | help | quit                 Show data directory, commands, or exit
F7 pauses or resumes live play on Windows. F8 stops even while paused. Ctrl+C stops in the terminal.
Quote paths or names containing spaces. Use status for the last live result or diagnostic path."""


class Shell:
    """Own the catalog, simulator, live session and stop key for either interface."""

    def __init__(self, settings):
        """Construct the command services once for the selected data directory."""
        self.settings = settings
        self.store = Store(settings.root / "knowledge.sqlite3")
        self.controller = Controller(settings, self.store)
        self.levels = Levels(settings.root)
        self.tasks = TaskBook(settings.root, self.levels)
        self.live = Live(settings)
        self.prepare_player = None
        self.cancel = threading.Event()
        self.stopkey = StopKey(self.stop, self.live.pause)

    def stop(self):
        """Signal a running worker through its cancellation event."""
        self.cancel.set()
        self.live.stop()
        return self.controller.control("stop")

    def close(self):
        """Let workers finish and release the hotkey before the interface exits."""
        self.live.close()
        self.stopkey.close()
        self.controller.close()

    def inspect(self, frame):
        """Compare the supplied image to the saved templates and calibrated portraits."""
        templates = load_templates(self.settings.root / "templates") + portrait_templates(
            self.settings.root
        )
        readings = recognize(frame, templates, self.settings.min_similarity, self.settings.min_margin)
        return {"state": {"label": "unknown", "score": 0}, **readings}

    def prepare_live(self, *, preview=False):
        """Check the same platform, stop key and player for standalone and queued play."""
        if os.name != "nt":
            raise ValueError("Live placement and preview need desktop Roblox on Windows.")
        if not preview and not self.stopkey.active:
            raise ValueError("F8 is unavailable. Close any other macro using F8 and reopen AA CLI.")
        if self.controller.state in ("running", "paused"):
            raise ValueError("Stop the simulator before starting a live session.")
        if getattr(self, "prepare_player", None):
            self.prepare_player()

    def execute(self, args):
        """Dispatch parsed arguments and return a message for the terminal or GUI."""
        if not args:
            return ""
        cmd, *rest = args
        cmd = cmd.lower()
        if cmd == "finish" and not rest:
            return self.live.finish()
        if cmd == "routes":
            from aa_cli.storage.route_memory import manage_routes

            if rest and self.live.active:
                raise ValueError("Stop live play before changing route memory.")
            return manage_routes(self.settings.root, rest)
        if cmd == "sites":
            from aa_cli.storage.site_memory import manage_sites

            if rest and self.live.active:
                raise ValueError("Stop live play before changing placement memory.")
            return manage_sites(self.settings.root, rest)
        if cmd == "queue":
            if rest == ["progress"]:
                from aa_cli.gameplay.checkpoints import QueueCheckpoint

                tasks = self.tasks.load()
                return QueueCheckpoint(self.settings.root, tasks).read().describe(tasks)
            if rest and self.live.active:
                raise ValueError("Stop live play before changing or starting the queue.")
            if rest in (["start"], ["resume"]):
                return self.live.start_queue(
                    self.tasks.load(), resume=rest == ["resume"], prepare=self.prepare_live
                )
            return self.tasks.edit(rest, self.live.plan)
        if cmd == "alerts":
            from aa_cli.config.alerts import configure

            if rest and self.live.active:
                raise ValueError("Stop live play before changing alerts.")
            return configure(self.settings.root, rest)
        if cmd == "recovery":
            from aa_cli.storage.recoveries import recovery_command

            report = recovery_command(self.settings.root, rest)
            if not rest and self.live.active and self.live.session:
                run = self.live.session
                if current := run.recovery_stats.current(run):
                    return f"Current | {current}\n{report}"
            return report
        if cmd == "stats":
            from aa_cli.storage.statistics import stats_command

            return stats_command(self.settings.root, rest)
        if cmd == "plan":
            if rest and self.live.active:
                raise ValueError("Stop live play before changing the plan.")
            self.live.plan = self.live.plan.edit(rest)
            return self.live.plan.describe()
        if cmd == "play":
            raise ValueError(
                "Start with the mode, for example infinite Planet Greenie. Type levels for commands."
            )
        if cmd == "modes":
            return "Run once by typing a destination. Prefix it with repeat or record.\n" + "\n".join(
                RUN_MODES
            )
        if cmd == "levels":
            if rest and rest[0].lower() == "add" and len(rest) > 1:
                return "In level menu: " + self.levels.add(" ".join(rest[1:]))
            query = " ".join(rest).casefold()
            return (
                "\n".join(k for k in self.levels.routes() if query in k.casefold()) or "No matching levels"
            )
        options = {}
        if cmd in RUN_MODES or cmd in ("repeat", "record"):
            # Both interfaces use this parser. A category such as story can list
            # destinations, while a complete route resolves to the label expected by the
            # match worker.
            cmd, selection, options = parse_run(cmd, rest)
            mode = selection.casefold()
            if not options and mode in RUN_MODES and mode not in STANDALONE:
                return "\n".join(k for k in self.levels.routes() if k.startswith(mode + " "))
            try:
                level = self.levels.destination(selection)
            except ValueError:
                # Invalid destinations never reach the live log. Keep the
                # category for diagnosis without copying custom stage names.
                category = mode.partition(" ")[0]
                if category in RUN_MODES:
                    logging.getLogger(__name__).warning("Unknown destination in %s", category)
                raise
        if cmd == "replay" and len(rest) == 1:
            if self.live.active:
                raise ValueError("Stop live play before replaying a recording.")
            from aa_cli.offline.replay import replay

            return replay(Path(rest[0]), self.settings)
        if cmd in ("area", "play", "repeat", "record", "preview", "pick", "checkplay", "checkwalk"):
            checks = {"checkplay": "Play button", "checkwalk": "Movement test"}
            if cmd in checks and rest:
                raise ValueError(f"Use {cmd} with no level name.")
            if cmd == "area":
                level = area_name(" ".join(rest))
            elif cmd in checks:
                level = checks[cmd]
            elif cmd in ("pick", "preview"):
                level = self.levels.resolve(" ".join(rest))
            self.prepare_live(preview=cmd == "preview")
            # Recording follows the normal single-play route. Passing a folder attaches a
            # recorder without maintaining a separate gameplay implementation.
            if cmd == "record":
                folder = Path(os.environ.get("AA_REPORT_DIR", self.settings.root / "reports"))
                return (
                    self.live.start(level, "play", record_folder=folder, **options)
                    + f" Recording local game frames in {folder}."
                )
            return self.live.start(level, cmd, **options)
        if (
            cmd == "team"
            and not rest
            and self.live.session
            and self.controller.state not in ("running", "paused")
        ):
            return self.live.status()
        if cmd == "status" and not rest and self.live.session:
            if self.live.active or self.controller.state == "idle":
                return self.live.status()
            return self.live.status() + "\n" + self.controller.status()
        if self.live.active and cmd in ("demo", "capture"):
            raise ValueError("Stop the live session before starting another session.")
        if cmd == "demo":
            mode = rest.pop(0) if rest and rest[0] in ("discover", "strategy") else "discover"
            if rest not in ([], ["manual"]):
                raise ValueError("Use demo [discover|strategy] [manual]")
            return self.controller.start(mode == "discover", bool(rest))
        if cmd == "capture" and len(rest) in (1, 2):
            label = rest[0]
            count = int(rest[1]) if len(rest) == 2 else 1
            if not re.fullmatch(r"[a-zA-Z0-9_-]{1,32}", label) or not 1 <= count <= 20:
                raise ValueError("Use a short alphanumeric label and 1 to 20 frames")
            self.cancel.clear()
            capture = WindowsCapture()
            print("Focus Roblox now. Capture starts in 4 seconds.", flush=True)
            if self.cancel.wait(4):
                return "Capture cancelled"
            paths = []
            for i in range(count):
                if self.cancel.is_set() or (i and self.cancel.wait(0.4)):
                    break
                frame = capture.capture()
                if self.cancel.is_set():
                    break
                info = {"source": "windows", "regions": self.inspect(frame)}
                path = diagnostic(self.settings, frame, label, info)
                logger.info("observed window %s %s", path.name, info["regions"])
                paths.append(str(path))
            return "\n".join(paths) or "Capture cancelled"
        if cmd == "teach" and len(rest) in (3, 7):
            path, region, label, *coords = rest
            frame = read_png(path)
            box = tuple(map(int, coords)) if coords else select_box(frame, f"Select {label} in {region}")
            teach(self.settings.root / "templates", region, label, frame, box)
            return f"Saved local reference for {region}: {label}"
        if cmd == "hotbar" and len(rest) in (2, 10):
            path, n, *edges = rest
            coords = list(map(int, edges))
            frame = read_png(path)
            if coords:
                first, last = coords[:4], coords[4:]
            else:
                first = select_box(frame, "Select the first portrait, excluding cost and slot number")
                end = select_box(frame, "Select the same area of the last portrait")
                left = round((end[0] + end[2] - first[2] + first[0]) / 2)
                last = (left, first[1], left + first[2] - first[0], first[3])
            layout(self.settings.root / "hotbar.json", frame, int(n), first, last)
            return f"Calibrated {n} hotbar regions"
        if cmd == "portrait" and len(rest) == 3:
            path, slot, label = rest
            add_portrait(self.settings.root, read_png(path), int(slot), label)
            return f"Saved {label} for recognition in any calibrated slot"
        if cmd == "inspect" and len(rest) == 1:
            return json.dumps(self.inspect(read_png(rest[0])), indent=2)
        if cmd == "lookup" and rest:
            row = self.store.lookup(" ".join(rest))
            if not row:
                return "No sourced record for that unit"
            name, terrain, cost, cap, url, date, confidence = row
            return f"{name} | {terrain} | placement cost {cost} | reported cap {cap}\n{confidence}, checked {date}\n{url}"
        if rest:
            raise ValueError(f"Unsupported arguments. Use help for the syntax of {cmd}")
        if cmd == "limits":
            caps = self.store.limits(CONTEXT)
            return "Verified simulator caps: " + (
                ", ".join(f"{k}={v}" for k, v in sorted(caps.items())) or "none yet"
            )
        if cmd == "window":
            windows = WindowsCapture().windows()
            return (
                "\n".join(f"{w.exe} | PID {w.pid} | HWND {w.hwnd}" for w in windows)
                or "No visible supported Roblox window"
            )
        if cmd == "paths":
            return str(self.settings.root)
        if cmd in ("pause", "resume"):
            if self.live.active:
                return self.live.pause(cmd == "pause")
            return self.controller.control(cmd)
        actions = {
            "help": lambda: HELP,
            "status": self.controller.status,
            "step": self.controller.step_once,
            "team": self.controller.team,
            "stop": self.stop,
        }
        if cmd not in actions:
            raise ValueError(f"Unknown command: {cmd}. Type help.")
        return actions[cmd]()


def main(argv=None):
    """Read process options, create the shell and run the chosen interface or one-shot
    operation.
    """
    parser = argparse.ArgumentParser(description="AA CLI | level picker and live placement")
    parser.add_argument("--data-dir", type=Path, help="override the local settings and evidence directory")
    parser.add_argument(
        "--demo", choices=("discover", "strategy"), help="run an offline demo to completion and exit"
    )
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--gui", action="store_true", help="Open the desktop companion and hotbar editor")
    parser.add_argument("--detached", action="store_true", help="Start the GUI without moving Roblox")
    group.add_argument(
        "--test-live", metavar="LEVEL", help="Run a single live match with a local diagnostic recording"
    )
    group.add_argument("--replay", type=Path, metavar="ZIP", help="Verify a local recording offline")
    parser.add_argument(
        "--monitor",
        action="store_true",
        help="During --test-live, refresh reports/latest.png and watch for reports/STOP",
    )
    parser.add_argument(
        "--placements-only",
        action="store_true",
        help="Stop --test-live after all slots reach their limits and before upgrades",
    )
    parser.add_argument(
        "--positions-from",
        type=Path,
        metavar="ZIP",
        help="Resume the same live match with its recorded tower positions",
    )
    args = parser.parse_args(argv)
    if args.gui and args.demo:
        parser.error("Use the GUI console for demo, or run --demo separately.")
    if args.detached and not args.gui:
        parser.error("--detached requires --gui")
    if args.positions_from and (not args.test_live or args.placements_only):
        parser.error("--positions-from requires --test-live with upgrades")
    if (args.monitor or args.placements_only) and not args.test_live:
        parser.error("--monitor and --placements-only require --test-live")
    try:
        settings = Settings.load(args.data_dir)
        logging.basicConfig(
            level=logging.INFO,
            format="%(asctime)s %(levelname)s %(message)s",
            handlers=[
                RotatingFileHandler(
                    settings.root / "aa.log", maxBytes=1_000_000, backupCount=2, encoding="utf-8"
                )
            ],
        )
        # Finish offline work before constructing a shell. A saved input event must only be
        # compared with the recording, never sent to a player window.
        if args.replay:
            from aa_cli.offline.replay import replay

            print(replay(args.replay, settings))
            return 0
        shell = Shell(settings)
    except (ValueError, OSError, ImportError, sqlite3.Error) as exc:
        if args.gui and sys.stderr is None:
            from tkinter import messagebox

            messagebox.showerror("Anime Adventures", f"Startup error: {exc}")
        print(f"Startup error: {exc}", file=sys.stderr)
        return 2
    try:
        if args.gui:
            from aa_cli.gui.app import run_gui

            try:
                return run_gui(shell, detached=args.detached)
            except Exception as exc:
                logger.exception("GUI startup failed")
                if sys.stderr is not None:
                    raise
                from tkinter import messagebox

                messagebox.showerror("Anime Adventures", str(exc))
                return 2
        if args.test_live:
            if os.name != "nt" or not shell.stopkey.active:
                print("This test requires Windows and an available F8 stop key.", file=sys.stderr)
                return 2
            folder = Path(os.environ.get("AA_REPORT_DIR", Path.cwd() / "reports"))
            folder.mkdir(parents=True, exist_ok=True)
            level = shell.levels.resolve(args.test_live)
            print("Switch to Roblox now. Starting in five seconds. F8 cancels.", flush=True)
            if shell.cancel.wait(5) or (args.monitor and (folder / "STOP").exists()):
                print("Cancelled before the first input.")
                return 0
            print(
                shell.live.start(
                    level,
                    "play",
                    record_folder=folder,
                    placements_only=args.placements_only,
                    positions_from=args.positions_from,
                ),
                flush=True,
            )
            progress = None
            updated = 0
            while shell.live.active:
                if args.monitor:
                    if (folder / "STOP").exists():
                        shell.live.stop()
                    frame = shell.live.session.frame
                    if frame is not None and shell.live.session.clock() >= updated:
                        updated = shell.live.session.clock() + 0.75
                        try:
                            # A monitor can read the last complete frame while the next one is saved.
                            write_png(folder / "latest.png", frame, compress_level=1)
                        except OSError:
                            logger.warning("Could not refresh local preview")
                step = shell.live.session.message
                if step != progress:
                    print(step, flush=True)
                    progress = step
                shell.live.thread.join(0.15)
            print(shell.live.status())
            return 0 if shell.live.session.report_path else 1
        if args.demo:
            print(shell.execute(["demo", args.demo, "manual"]))
            while shell.controller.state == "paused":
                print(shell.execute(["step"]))
            print(shell.execute(["team"]))
            return 0 if shell.controller.state == "completed" else 1
        key = "F7 pause/resume · F8 stop" if shell.stopkey.active else "terminal stop / Ctrl+C available"
        print(
            f"AA CLI {__version__} | {key}\nStory · Infinite · Legend · Raid · Portal · Stadium · Challenge · Other\n"
            "Type levels for exact commands. Add repeat or record before a destination.\n"
            "Infinite accepts --wave 50. Only repeat replays. Use area for lobby teleports."
        )

        def live_bar():
            """Read the latest session message without interrupting the command prompt."""
            session = shell.live.session
            if not session:
                return ""
            goal = f" through wave {session.wave_goal}" if session.wave_goal else ""
            return f" {session.level}{goal} | {shell.live.message}"

        prompt = (
            interactive_prompt(shell.levels, live_bar)
            if sys.stdin.isatty() and sys.stdout.isatty()
            else lambda: input("aa> ")
        )
        while True:
            try:
                tokens = words(prompt())
                if tokens in (["quit"], ["exit"]):
                    break
                response = shell.execute(tokens)
                if response:
                    print(response)
            except EOFError:
                break
            except KeyboardInterrupt:
                print("\n" + shell.stop())
            except (OSError, ValueError, sqlite3.Error) as exc:
                logger.warning("%s", exc)
                print(f"Error: {exc}")
    except KeyboardInterrupt:
        shell.stop()
        return 130
    finally:
        shell.close()
    return 0
