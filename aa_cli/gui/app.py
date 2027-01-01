"""Desktop companion for the shared command shell.

Tk requires all widget changes on its event thread. The form and console
submit commands to the same shell. A live session owns the gameplay worker,
and slower file operations use a background task. Results and log lines
return through a queue drained by Companion.refresh(). Docking follows the
window layout independently of the match logic.
"""

import logging
import os
import queue
import threading
import time
import tkinter as tk
from collections import Counter
from tkinter import messagebox, ttk

from PIL import Image, ImageTk
from prompt_toolkit.document import Document

from aa_cli import __version__
from aa_cli.config.commands import words
from aa_cli.config.levels import RUN_MODES
from aa_cli.desktop.dock import GA_ROOT, Dock, Native, layout, on_display, panel_widths
from aa_cli.gameplay.session import match_label
from aa_cli.gameplay.squad import confirmed_copies
from aa_cli.terminal import Menu

from . import theme
from .appearance import MONO, button, entry, font, label, landscape, logo, repaint, setup
from .mode_options import ModeOptions
from .model import SLOTS, catalog, load_priorities, save_priorities
from .priority import PriorityEditor
from .profiles import Profiles
from .run_form import RunForm
from .settings_panel import SettingsPanel
from .statistics import StatsPanel
from .task_queue import QueuePanel


class LogFeed(logging.Handler):
    """Forward log records from workers to the GUI event queue."""

    def __init__(self, events):
        """Attach the queue and accept messages at INFO level or higher."""
        super().__init__(logging.INFO)
        self.events = events

    def emit(self, record):
        """Store formatted text so the GUI thread can draw it later."""
        self.events.put(("log", self.format(record)))


def console_events(events):
    """Group consecutive log lines into one insert, keeping replies in order.

    Limit each refresh to 60 original messages so an active worker cannot
    keep Tk from checking the timer, handling Stop or moving the window.
    """
    logs = []
    for _ in range(60):
        try:
            tag, value = events.get_nowait()
        except queue.Empty:
            break
        if tag == "log":
            logs.append(value)
            continue
        if logs:
            yield "log", "\n".join(logs)
            logs.clear()
        yield tag, value
    if logs:
        yield "log", "\n".join(logs)


class Console(tk.Frame):
    """Maintain local input history around the same shell used in terminal mode."""

    def __init__(self, parent, shell, execute):
        """Build the read-only output, command field and keyboard bindings."""
        colors = theme.current
        super().__init__(parent, bg=colors.panel)
        self.menu = Menu(shell.levels)
        self.execute = execute
        self.history = []
        self.position = 0
        self.matches = []
        self.dashboard = StatsPanel(self, shell.settings.root)
        for i, cmd in enumerate(("help", "stats", "status", "team")):
            action = self.dashboard.open if cmd == "stats" else lambda c=cmd: execute(c)
            button(self, cmd.capitalize(), action, colors.field, colors.muted, 13).place(
                x=i * 81, y=4, width=75, height=30
            )
        self.output = tk.Text(
            self,
            wrap="word",
            font=(MONO, -13),
            bg=colors.bg,
            fg=colors.text,
            bd=0,
            highlightthickness=0,
            padx=9,
            pady=9,
            state="disabled",
            selectbackground=colors.tint,
            cursor="arrow",
        )
        self.output.place(x=0, y=44, width=303, height=373)
        scroll = ttk.Scrollbar(self, command=self.output.yview)
        scroll.place(x=303, y=44, width=15, height=373)
        self.output.configure(yscrollcommand=scroll.set)
        for tag, color in (("command", colors.good), ("error", colors.error), ("log", colors.muted)):
            self.output.tag_configure(tag, foreground=color)
        label(self, "Command    ·    Tab completes    ·    ↑ history", 12, colors.muted).place(x=0, y=427)
        self.var = tk.StringVar(self)
        self.prompt = entry(self, self.var)
        self.prompt.place(x=0, y=451, width=318, height=42)
        self.prompt.bind("<Return>", lambda e: self.submit())
        self.prompt.bind("<Up>", lambda e: self.recall(-1))
        self.prompt.bind("<Down>", lambda e: self.recall(1))
        self.prompt.bind("<Tab>", self.complete)
        self.write("Type help for all commands. F7 pauses or resumes live play. F8 stops.")

    def write(self, line, tag=""):
        """Append colored output without moving a reader who scrolled back."""
        at_end = self.output.yview()[1] >= 0.995
        self.output.config(state="normal")
        self.output.insert("end", line + "\n", tag)
        extra = int(self.output.index("end-1c").split(".")[0]) - 1800
        if extra > 0:
            # The previous trim from line 1 to line 300 removed 299
            # lines. One batch can cross more than one such boundary.
            blocks = (extra + 298) // 299
            self.output.delete("1.0", f"{1 + blocks * 299}.0")
        if at_end or tag != "log":
            self.output.see("end")
        self.output.config(state="disabled")

    def submit(self):
        """Store the submitted line and hand it to the companion command handler."""
        line = self.var.get().strip()
        if line:
            self.history.append(line)
            self.position = len(self.history)
            self.var.set("")
            self.execute(line)

    def recall(self, step):
        """Move through previously submitted commands without executing them."""
        self.position = min(len(self.history), max(0, self.position + step))
        self.var.set(self.history[self.position] if self.position < len(self.history) else "")
        self.prompt.icursor("end")
        return "break"

    def complete(self, event):
        """Request suggestions from the shared terminal completion menu."""
        line = self.var.get()
        if not self.matches or self.matches[0] != line:
            self.matches = [
                line[: len(line) + c.start_position] + c.text
                for c in self.menu.get_completions(Document(line), None)
            ]
        else:
            self.matches.append(self.matches.pop(0))
        if self.matches:
            self.var.set(self.matches[0])
            self.prompt.icursor("end")
        return "break"


class LivePanel(tk.Frame):
    """Only read state published by Live. Never ask for a second capture or move the mouse."""

    def __init__(self, parent, finish=None):
        """Build the status view that occupies the form area during a match."""
        colors = theme.current
        super().__init__(parent, bg=colors.panel)
        self.displayed = {}
        self.finish_visible = None
        self.team = None
        self.level = label(self, "", 19, colors.text, True, wraplength=318, justify="left")
        self.level.place(x=20, y=12, width=318, height=54)
        self.summary = label(self, "", 14, colors.good, True)
        self.summary.place(x=20, y=69)
        self.finish = button(self, "Finish run", finish, size=12)
        self.goal = label(self, "", 11, colors.accent, True)
        self.goal.place(x=20, y=88, width=234)
        self.remaining = label(self, "", 12, colors.accent, True)
        self.remaining.place(x=254, y=88, width=84)
        for text, x in (("HOTBAR", 20), ("PLACED", 223), ("MAX", 302)):
            label(self, text, 11, colors.muted, True).place(x=x, y=108)
        self.items = []
        for i in range(6):
            row = tk.Frame(self, bg=colors.field)
            row.place(x=20, y=132 + i * 49, width=318, height=44)
            cells = []
            for x, width, color in (
                (10, 20, colors.accent),
                (35, 160, colors.text),
                (218, 40, colors.text),
                (289, 28, colors.good),
            ):
                cell = label(row, "", 14, color, True)
                cell.place(x=x, y=10, width=width, height=23)
                cells.append(cell)
            self.items.append(cells)
        self.detail = label(self, "", 14, colors.muted, wraplength=318, justify="left")
        self.activity = label(self, "", 13, colors.accent, True, wraplength=318, justify="left")
        self.activity.place(x=20, y=426, width=318, height=37)
        self.detail.place(x=20, y=465, width=318, height=51)
        self.stats = label(self, "", 13, colors.good, True)
        self.stats.place(x=20, y=518, width=318)
        self.earned = label(self, "", 12, colors.accent, True)
        self.earned.place(x=20, y=535, width=318, height=16)

    def display(self, widget, **values):
        """Send only changed values across the Python to Tk boundary.

        Each widget here has one owner and one complete set of dynamic
        options. Compare values in Python without asking Tk for them
        every 120 milliseconds. A failed write is eligible for retry.
        """
        if self.displayed.get(widget) != values:
            widget.config(**values)
            self.displayed[widget] = values

    def refresh(self, session):
        """Update progress from a session snapshot without issuing game inputs."""
        progress = getattr(session, "progress", None)
        self.display(
            self.goal, text=progress.summary(session.completed, include_pearls=False) if progress else ""
        )
        self.display(self.earned, text=progress.earnings(session.level) if progress else "")
        position = getattr(session, "queue_position", None)
        show = bool((session.mode == "repeat" or position) and session.level != "Dungeon Keys" and progress)
        width = 215 if show else 318
        self.display(
            self.level,
            text=match_label(session).replace("Infinity Castle", "Infinity Mansion"),
            wraplength=width,
        )
        if show != self.finish_visible:
            self.level.place_configure(width=width)
            if show:
                self.finish.place(x=240, y=20, width=98, height=32)
            else:
                self.finish.place_forget()
            self.finish_visible = show
        if show:
            self.display(
                self.finish,
                text="Finishing…"
                if progress.finish_requested
                else ("Finish queue" if position else "Finish run"),
                state="disabled" if progress.finish_requested else "normal",
            )
        wave = getattr(session, "last_wave_number", None)
        mode = f"Task {position[0]}/{position[1]}" if position else session.mode.title()
        self.display(
            self.summary, text=f"{mode}    /    {session.phase.title()}    /    Wave {wave or '–'}"
        )
        # Take one snapshot for all six rows. The worker can confirm a
        # placement or upgrade while the GUI paints the next row.
        manager = session.manager
        towers = list(manager.towers)
        maxed = Counter(t.slot for t in towers if t.maxed)
        maxed |= getattr(session, "audited_max", Counter())
        copies = confirmed_copies(session, towers=towers)
        units = dict(session.units)
        # The worker can improve a card name in place. Remember the
        # actual names, never a reference to the mutable Unit objects.
        team = session.plan, tuple((slot, unit.name) for slot, unit in units.items())
        if team != self.team:
            self.limits = dict(session.plan.for_team(units).placement)
            self.team = team
        for s, cells in zip(SLOTS, self.items):
            unit = units.get(s)
            count = copies[s]
            known = [n for n in (self.limits.get(s), session.reported_limits.get(s)) if n]
            target = min(known) if known else None
            if unit and unit.rotation:
                target = min(target or 4, 4)
            placed = f"{count}/{target}" if target else str(count)
            name = unit.display_name if unit else ""
            for cell, value in zip(cells, (s, name or "-", placed, min(count, maxed[s]))):
                self.display(cell, text=value)
        active = [c for c in manager.schedule.chains if c.group]
        stats = f"Runs {session.completed}    •    Attempts {sum(session.attempts.values())}"
        if session.level == "Dungeon":
            floor = getattr(session, "dungeon_floor", None)
            location = (
                f"Floor {floor}/3" if floor else f"Depth {getattr(session, 'dungeon_depth', None) or '?'}"
            )
            attempt = 2 if getattr(session, "dungeon_retry", False) else 1
            stats = (
                f"{location}   •   Try {attempt}/2   •   Keys {session.dungeon_keys_used}/{session.key_limit}"
                f"   •   Buys {getattr(session, 'dungeon_purchases', 0)}"
            )
        if session.level == "Dungeon" and session.phase == "entry" and session.chest_counts is not None:
            rare, regular = session.chest_counts
            stats = f"Chests {rare} rare, {regular} regular  |  Spent {session.dungeon_spent}"
        colors = theme.current
        tracker = getattr(session, "recovery_stats", None)
        if tracker and tracker.pending:
            self.display(self.stats, text=tracker.current(session), fg=colors.accent)
        else:
            self.display(self.stats, text=stats, fg=colors.good)
        if session.phase == "recovering":
            activity = "Checking for recovery without moving. F7 pauses checks. F8 stops."
        elif session.phase == "entry":
            activity = getattr(session, "room_selection", "")
        elif active:
            activity = " / ".join(
                c.status.split(" | monotonic")[0][: 87 // len(active) - 3] for c in active
            )
        else:
            activity = getattr(session, "lane_summary", "")
        self.display(self.activity, text=activity[:84])
        self.display(self.detail, text=session.message[:118])


# Keep the same page IDs when Settings moves between the sidebar and
# the tabs. Create buttons in their visible order for keyboard navigation.
TAB_ORDER = (0, 1, 3, 4, 2, 5)


class Companion:
    """Own Tk widgets, the docking relationship and the worker-to-UI event queue."""

    def __init__(self, root, shell, api, *, detached=False):
        """Connect the shell to its forms, stop controls and periodic status updates."""
        self.root, self.shell = root, shell
        self.file = shell.settings.root / "gui-priorities.json"
        self.theme_file = shell.settings.root / "gui-appearance.json"
        self.theme_name = theme.preference(self.theme_file)
        theme.select(self.theme_name)
        colors = theme.current
        self.events = queue.SimpleQueue()
        self.log = LogFeed(self.events)
        logging.getLogger().addHandler(self.log)
        self.busy = self.was_live = self.closing = False
        self.tab = 0
        self.run_editor = None
        self.dock = None
        self.last_sync = 0
        self.drag_origin = None
        self.move_callback = None
        self.refresh_callback = None
        self.constrain = True
        self.borderless = False
        self.native_border = (0, 0)
        self.last_message = None
        self.last_dock_display = None
        self.stop_at = None
        self.started = None
        self.elapsed = 0
        root.withdraw()
        root.title("Anime Adventures   •   Macro")
        root.configure(bg=colors.bg)
        root.resizable(False, False)
        setup(root)
        root.update_idletasks()
        work = (
            api.work(api.user.GetAncestor(root.winfo_id(), GA_ROOT))[0]
            if api
            else (0, 0, root.winfo_screenwidth(), root.winfo_screenheight())
        )
        if api and not detached:
            players = api.windows()
            if len(players) == 1:
                # Start beside the existing player, even on a display above
                # or to the left of the primary Windows desktop.
                work = api.work(players[0].hwnd)[0]
        wide = bool(api)
        compact = work[3] < 866 or work[2] < 1240
        gap = 8 if compact else 16
        head = (36 if work[3] >= 720 else 0) if compact else 66
        foot = 0 if compact else 72
        sh = 636 if compact else 654
        sw = 808 if compact else 818
        width, _ = panel_widths(sw if wide else 0, gap, work[2])
        height = head + sh + gap + foot
        x = max(0, (work[2] - width) // 2)
        y = max(0, (work[3] - height - 40) // 2)
        root.geometry(f"{width}x{height}+{x}+{y}")
        self.header(width, head, wide, gap)
        self.scene_size = None
        if wide:
            stage = tk.Frame(root, bg=colors.panel, bd=0)
            stage.place(x=gap, y=head, width=sw, height=sh)
            self.idle = tk.Canvas(stage, bg=colors.bg, bd=0, highlightthickness=0)
            self.idle.place(x=0, y=0, relheight=1, relwidth=1)
            self.idle_title = self.idle.create_text(
                sw // 2, sh - 94, text="Waiting for Roblox", font=font(25, True), fill=colors.text
            )
            self.idle_note = self.idle.create_text(
                sw // 2,
                sh - 60,
                text="Open the desktop player in windowed mode to dock it here.",
                font=font(15),
                fill=colors.caption,
            )
        pane = tk.Frame(root, bg=colors.panel)
        pane.place(x=width - gap - 358, y=head, width=358, height=sh)
        names = ("Run", "Team", "Console", "Profiles", "Queue", "Settings")
        self.tabs = [None] * len(names)
        for i in TAB_ORDER:
            self.tabs[i] = button(pane, names[i], lambda n=i: self.show(n), colors.panel, colors.muted, 15)
        tk.Frame(pane, bg=colors.edge).place(x=0, y=47, width=358, height=1)
        self.underline = tk.Frame(pane, bg=colors.accent)
        self.form = RunForm(pane, shell.levels, self.open_editor)
        self.mode_options = ModeOptions(pane, self)
        self.priority = PriorityEditor(pane, self.save_plan)
        self.console = Console(pane, shell, self.execute)
        self.console.dashboard.bind("<Map>", lambda event: self.action.configure(text="Back to console"))
        self.console.dashboard.bind(
            "<Unmap>",
            lambda event: (
                self.place_pages() if self.tab == 2 and not self.was_live and not self.closing else None
            ),
        )
        self.profiles = Profiles(pane, self)
        self.tasks = QueuePanel(pane, self)
        # A child of the root can also be placed inside the command pane.
        # Both layouts edit exactly the same controls and preferences.
        self.settings = SettingsPanel(root, self.save_settings, self.change_theme, shell)
        self.settings.mark_theme(self.theme_name)
        self.pages = (self.form, self.priority, self.console, self.profiles, self.tasks, self.settings)
        self.live = LivePanel(pane, self.finish_match)
        self.action = button(pane, "▶    Start run", self.start, colors.accent, colors.bg, 16)
        self.action.place(x=20, y=sh - 63, width=194, height=45)
        self.stop_button = button(pane, "Stop   F8", self.stop, colors.stop, colors.error, 15)
        self.stop_button.place(x=222, y=sh - 63, width=116, height=45)
        self.compact = compact
        self.status = label(root, "", 14, colors.text)
        self.timer = label(root, "00:00", 16, colors.good, True)
        self.pane = pane
        self.caption = label(root, "ACTIVITY", 11, colors.accent, True)
        self.small_status = label(pane, "", 12, colors.muted)
        self.small_status.bind("<ButtonPress-1>", self.begin_drag)
        self.small_status.bind("<B1-Motion>", self.drag)
        self.small_status.bind("<ButtonRelease-1>", self.end_drag)
        self.small_close = button(pane, "×", self.close, colors.field, colors.error, 16)
        self.large_status = self.status
        self.small_attach = button(pane, "Detach", self.toggle_dock, colors.field, colors.accent, 12)
        self.large_attach = self.attach
        self.stage = stage if wide else None
        self.layout_key = None
        self.arrange(gap, head, foot, sw if wide else 0, sh, available=work[2])
        self.show(0)
        self.say(
            "Ready. F7 pauses. F8 stops."
            if compact
            else "Set your stage and priorities, then start a run. F7 pauses or resumes. F8 stops."
        )
        try:
            plan, names = load_priorities(self.file)
        except (OSError, ValueError) as exc:
            plan, names = shell.live.plan, [""] * 6
            self.error(f"Saved priorities unreadable. Using defaults. {exc}")
        self.set_plan(plan, names)
        root.protocol("WM_DELETE_WINDOW", self.close)
        root.bind("<F8>", lambda e: self.stop())
        root.bind("<Escape>", self.return_to_run, add="+")
        root.deiconify()
        root.update_idletasks()
        if wide:
            self.dock = Dock(root, stage, api)
            self.dock.reflow = self.reflow
            host = self.dock.host
            api.place(host, on_display(work, api.rects(host)[0][2:]))
            root.update_idletasks()
            if detached:
                self.dock.enabled = False
                self.dock.message = "Detached"
            shell.prepare_player = self.dock.focus
            shell.live.dock_link = self.dock.link if self.dock.enabled else None
            root.bind("<Configure>", self.moved, add="+")
            root.bind("<Map>", self.visibility, add="+")
            root.bind("<Unmap>", self.visibility, add="+")
            root.bind("<FocusIn>", self.visibility, add="+")
        self.tick()

    def header(self, width, head, wide, gap):
        """Draw the window controls for the chosen width and title bar height."""
        colors = theme.current
        self.banner = header = tk.Frame(self.root, bg=colors.bg)
        if head:
            header.place(x=0, y=0, width=width, height=head)
        icon = tk.Canvas(header, bg=colors.bg, width=45, height=36, highlightthickness=0)
        icon.place(x=gap + 1, y=(head - 36) // 2)
        logo(icon)
        title = label(header, "Anime Adventures", 20, colors.text, True)
        title.place(x=gap + 57, y=head // 2 - 15)
        for widget in (header, icon, title):
            widget.bind("<ButtonPress-1>", self.begin_drag)
            widget.bind("<B1-Motion>", self.drag)
            widget.bind("<ButtonRelease-1>", self.end_drag)
        if wide:
            label(header, f"v{__version__}", 13, colors.muted, True).place(x=gap + 244, y=head // 2 - 9)
        self.connection = label(header, "●   Standalone", 14, colors.muted, True)
        self.connection.config(anchor="e")
        if wide:
            self.connection.place(x=width - gap - 399, y=head // 2 - 12, width=281, height=24)
        self.attach = button(header, "Detach", self.toggle_dock, colors.field, colors.text, 13)
        if wide:
            self.attach.place(x=width - gap - 102, y=head // 2 - 16, width=102, height=32)
        elif head:
            self.connection.place(x=width - gap - 120, y=head // 2 - 12, width=120, height=24)
        self.draw_icon()

    def draw_icon(self):
        """Use the same mark on the taskbar and the standard Windows title bar."""
        from PIL import ImageDraw

        img = Image.new("RGBA", (48, 48), theme.current.bg)
        pen = ImageDraw.Draw(img)
        pen.polygon((2, 39, 18, 9, 23, 18, 12, 39), fill=theme.current.accent)
        pen.polygon((16, 39, 30, 9, 45, 39, 35, 39, 30, 27, 25, 39), fill=theme.current.good)
        self.icon = ImageTk.PhotoImage(img, master=self.root)
        self.root.iconphoto(True, self.icon)

    def paint_idle(self, width, height):
        """Refresh the landscape when its size or palette changes. Keep the dock message."""
        self.scene_size = width, height
        self.idle.delete("scene")
        landscape(self.idle, width, height)
        self.idle.tag_lower("scene")
        self.idle.coords(self.idle_title, width // 2, height - 94)
        self.idle.coords(self.idle_note, width // 2, height - 60)
        self.idle.itemconfig(self.idle_title, fill=theme.current.text)
        self.idle.itemconfig(self.idle_note, fill=theme.current.caption)

    def change_theme(self, name):
        """Change the whole companion in place, independently of the current team."""
        if self.settings.locked or self.theme_name == name:
            return
        try:
            theme.save(self.theme_file, name)
        except (OSError, ValueError) as exc:
            self.error(f"Theme was not saved. {exc}")
            return
        self.theme_name = name
        repaint(self.root, theme.select(name), self.idle if self.stage else None)
        self.settings.mark_theme(name)
        self.settings.slider.draw()
        self.draw_icon()
        if self.scene_size:
            self.paint_idle(*self.scene_size)
        self.say(f"{name} theme saved.")

    def arrange(self, gap, head, foot, sw, sh, *, available):
        """Position the game area, command pane and status controls for a measured layout."""
        width, side = panel_widths(sw, gap, available)
        height = head + sh + gap + foot
        self.expected_client = width, height
        self.root.geometry(f"{width}x{height}")
        self.compact = not foot
        self.banner.place_forget()
        if head:
            self.banner.place(x=0, y=0, width=width, height=head)
            if sw:
                self.connection.place(x=width - gap - 399, y=head // 2 - 12, width=281, height=24)
                self.large_attach.place(x=width - gap - 102, y=head // 2 - 16, width=102, height=32)
        if self.stage:
            if sw:
                self.stage.place(x=width - 2 * gap - 358 - sw, y=head, width=sw, height=sh)
                if self.scene_size != (sw, sh):
                    self.paint_idle(sw, sh)
            else:
                self.stage.place_forget()
        self.pane.place(x=width - gap - 358, y=head, width=358, height=sh)
        self.settings.layout(side)
        self.tab_count = len(self.pages) - bool(side)
        if side:
            self.settings.place(in_=self.root, x=gap, y=head, width=side, height=sh)
            # Return to a pending hotbar edit if the Settings tab was covering
            # it. Resizing alone must never commit either draft.
            if self.tab >= self.tab_count:
                self.tab = 1 if self.priority.dirty else 0
        elif self.settings.spa.winfo_manager():
            # Preserve an open editor when a display change removes the sidebar.
            # Otherwise an invalid value could block Start without showing why.
            self.tab = self.pages.index(self.settings)
        self.place_pages()
        self.action.place_configure(y=max(580, sh - 63))
        self.stop_button.place_configure(y=sh - 63)
        old = self.status["text"]
        for widget in (
            self.caption,
            self.large_status,
            self.small_status,
            self.timer,
            self.small_attach,
            self.small_close,
        ):
            widget.place_forget()
        self.attach = self.large_attach
        if foot:
            self.status = self.large_status
            self.caption.place(x=gap + 2, y=head + sh + 13)
            self.status.place(x=gap + 2, y=head + sh + 33, width=width - 147, height=24)
            self.timer.place(x=width - 95, y=head + sh + 23)
        else:
            self.status = self.small_status
            self.status.place(
                x=20, y=max(558, sh - 86), width=222 if not head and self.stage else 318, height=20
            )
            if not head and self.stage:
                self.attach = self.small_attach
                self.attach.place(
                    x=248, y=max(558, sh - 88), width=64 if self.borderless else 90, height=22
                )
                if self.borderless:
                    self.small_close.place(x=316, y=max(558, sh - 88), width=24, height=22)
        self.small_status.config(cursor="fleur" if self.borderless else "")
        self.last_message = None
        self.say(old)

    def reflow(self, work, required):
        """Recompute the layout from the current monitor work area and required game size."""
        api, h = self.dock.api, self.dock.host
        outer, _, client = api.rects(h)
        if not self.borderless:
            self.native_border = tuple(outer[i + 2] - client[i] for i in range(2))
        available = tuple(work[i + 2] - self.native_border[i] for i in range(2))
        # The work area excludes the taskbar. Subtract the companion border before fitting
        # its contents so a move to a smaller screen does not clip the player.
        spec = layout(available, required)
        borderless = False
        if not spec and self.dock.enabled and self.dock.valid():
            # Reclaim only the companion's title bar on short, high-DPI
            # displays. Keep the game window and its borders unchanged.
            bare = layout(work[2:], required)
            if bare:
                gap, _, _, sw, sh = bare
                spec = (gap, 0, 0, sw, sh)
                available = work[2:]
                borderless = True
        if self.borderless != borderless:
            self.root.overrideredirect(borderless)
            self.root.update_idletasks()
            self.borderless = borderless
            # Tk on Windows may replace the outer wrapper when changing style.
            h = self.dock.host = api.user.GetAncestor(self.root.winfo_id(), GA_ROOT)
            self.dock.link.host = h
            outer, _, client = api.rects(h)
            self.layout_key = None
        params = spec or (4, 0, 0, 0, 646)
        key = (work, available, params)
        if self.layout_key != key or client != self.expected_client:
            self.layout_key = key
            self.arrange(*params, available=available[0])
            self.root.update_idletasks()
            # Tk may reinterpret a negative coordinate as an offset from
            # the primary monitor's right edge when changing the size.
            previous = outer[:2]
            outer, _, _ = api.rects(h)
            if not self.drag_origin and api.work(h)[0] != work:
                api.place(h, on_display(work, outer[2:], previous))
                self.root.update_idletasks()
                outer, _, _ = api.rects(h)
            self.constrain = True
        if self.constrain and not self.drag_origin:
            self.constrain = False
            pos = on_display(work, outer[2:], outer[:2])
            if pos != outer:
                api.place(h, pos)
                self.root.update_idletasks()
        return spec is not None

    def begin_drag(self, event):
        """Remember the pointer offset so dragging a borderless window does not jump."""
        if self.dock and not self.busy:
            rect = self.dock.api.rects(self.dock.host)[0]
            self.drag_origin = (event.x_root, event.y_root, rect)
            if self.dock.enabled:
                self.dock.link.pending = True
                self.dock.return_focus = self.shell.live.active

    def drag(self, event):
        """Move the companion by the pointer displacement in desktop coordinates."""
        if self.drag_origin:
            x, y, (left, top, _, _) = self.drag_origin
            width, height = self.dock.api.rects(self.dock.host)[0][2:]
            self.dock.api.place(
                self.dock.host, (left + event.x_root - x, top + event.y_root - y, width, height)
            )

    def end_drag(self, event):
        """Release the drag and request a fresh monitor and docking check."""
        self.drag_origin = None
        self.constrain = True
        self.last_sync = 0

    def set_plan(self, plan, names, *, keep_draft=False):
        """Update every view of the same plan, retaining unsaved hotbar edits when needed."""
        self.shell.live.plan = plan
        self.saved_names = names
        self.form.set_plan(plan)
        self.settings.load(plan)
        if keep_draft:
            self.priority.previous = plan
        else:
            self.priority.load(plan, names)

    def save_plan(self, plan, names, *, keep_draft=False):
        """Store the active team choices while idle, independently of a named profile."""
        if self.shell.live.active:
            raise ValueError("Stop the run before changing your priorities.")
        try:
            save_priorities(self.file, plan, names)
        except (OSError, ValueError):
            # A console command has already updated the shell. On write
            # failure, keep it in step with the last successful GUI save.
            self.shell.live.plan = self.settings.plan
            raise
        self.set_plan(plan, names, keep_draft=keep_draft)
        if not keep_draft:
            self.say("Priorities saved for this hotbar. " + plan.describe().splitlines()[0])

    def save_settings(self, plan, section="Movement"):
        """Persist the last applied labels, even if a different name is being typed."""
        try:
            self.save_plan(plan, self.saved_names, keep_draft=True)
        except (OSError, ValueError) as exc:
            self.settings.load(self.shell.live.plan)
            self.error(f"Could not save {section.lower()}. {exc}")
            return False
        self.say(f"{section} saved for the next run.")
        return True

    def place_pages(self):
        """Fit tabs without disturbing a live overlay or unsaved input."""
        # Group the everyday tasks first, then the console and settings.
        # Keep the page indices used by the queue, monitor and live worker.
        order = TAB_ORDER[: self.tab_count]
        if self.run_editor is not None:
            self.run_editor.place_forget()
        for i, (control, page) in enumerate(zip(self.tabs, self.pages)):
            if i >= self.tab_count:
                control.place_forget()
                continue
            column = order.index(i)
            left = 1 + 356 * column // self.tab_count
            width = 356 * (column + 1) // self.tab_count - left
            control.place(x=left, y=0, width=width, height=47)
            control.configure(
                fg=theme.current.accent if i == self.tab else theme.current.muted,
                font=font(13 if self.tab_count == 5 else 12, True),
            )
            if i == self.tab:
                self.underline.place(x=left, y=46, width=width, height=3)
                if not i and self.run_editor is not None:
                    page.place_forget()
                    page = self.run_editor
                page.place(in_=self.pane, x=20, y=58, width=318, height=500)
            else:
                page.place_forget()
        if not self.was_live:
            action = {0: "▶    Start run", 2: "Run command", 4: "▶    Start queue"}.get(
                self.tab, "Back to run"
            )
            self.action.config(
                text="Back to run" if self.tab == 0 and self.run_editor is not None else action
            )

    def open_editor(self, kind):
        """Send Run shortcuts to the existing team editor or an activity-specific page."""
        if self.shell.live.active or self.busy or self.tab != 0 or self.run_editor is not None:
            return
        if kind in ("team", "units"):
            self.show(1)
            if self.tab == 1:
                if kind == "units":
                    self.priority.unit_editor.open()
                else:
                    self.priority.switch(self.priority.placing)
            return
        if kind == "limits":
            self.run_editor = self.form.limits
        elif kind in ("summer", "dungeon"):
            self.mode_options.switch("cards" if kind == "summer" else "rooms")
            self.run_editor = self.mode_options
        else:
            return
        self.place_pages()
        if kind == "limits":
            limits = self.form.limits
            (limits.fields[limits.current[0]] if limits.current else limits.duration).focus_set()
        else:
            self.mode_options.cards.focus_set()

    def return_to_run(self, event=None):
        """Escape and the footer both close the editor without submitting the form."""
        if self.tab == 0 and self.run_editor is not None:
            self.show(0)
            return "break"

    def show(self, index):
        """Switch tabs after handling pending edits and active-worker restrictions."""
        if self.shell.live.active or self.busy or not 0 <= index < self.tab_count:
            return
        if index != self.tab and not self.settings.spa.save():
            return
        # A monitor change can put Settings in front of a priority draft.
        # Reveal that editor if it needs a correction before we can leave.
        if index != 1 and self.priority.dirty and not self.priority.apply():
            self.tab = 1
            self.place_pages()
            return
        if self.run_editor is not None:
            self.run_editor.place_forget()
            self.run_editor = None
        if index == 1 and self.shell.live.session:
            self.priority.suggest(self.shell.live.session.units)
        if index == 3:
            self.profiles.refresh()
        if index == 4:
            self.tasks.refresh()
        self.tab = index
        self.place_pages()
        if index == 2:
            self.console.dashboard.place_forget()
            self.console.prompt.focus_set()
        else:
            self.root.focus_set()

    def say(self, text, color=None):
        """Fit a status message to the active layout and avoid redrawing unchanged text."""
        color = color or theme.current.text
        if self.last_message == (text, color):
            return
        self.last_message = (text, color)
        message = "  ·  ".join(str(text).splitlines())
        width = int(self.status.place_info()["width"])
        if len(message) * 14 > width:
            from tkinter.font import Font

            face = Font(root=self.root, font=self.status["font"])
            if face.measure(message) > width - 4:
                low, high = 0, min(len(message), width)
                while low < high:
                    mid = (low + high + 1) // 2
                    if face.measure(message[:mid] + "…") <= width - 4:
                        low = mid
                    else:
                        high = mid - 1
                message = message[:low] + "…"
        self.status.config(text=message, fg=color)

    def error(self, text):
        """Show a short error in the status bar and retain its full text in the console."""
        self.say(text, theme.current.error)
        self.console.write(str(text), "error")

    def start(self):
        """Submit the active form or console line and arm a requested repeat time limit."""
        if self.tab == 0 and self.run_editor is not None:
            self.return_to_run()
        elif self.tab == 4:
            if self.tasks.library.winfo_manager():
                self.tasks.close_library()
            else:
                self.tasks.start_over()
        elif self.tab in (1, 3, 5):
            self.show(0)
        elif self.tab == 2:
            if self.console.dashboard.winfo_manager():
                self.console.dashboard.place_forget()
            else:
                self.console.submit()
        else:
            minutes = self.form.timer_minutes()
            # Only start the timer if this exact submission created a new worker. A
            # validation error or menu command leaves the previous thread unchanged.
            prior = self.shell.live.thread
            self.execute(self.form.line["text"])
            if minutes and self.shell.live.thread is not prior:
                self.stop_at = self.started + 60 * minutes
                self.console.write(f"Repeat will stop in {minutes} minutes, even during a match.")

    def finish_match(self):
        """End at results. Return focus just like the existing Pause button."""
        try:
            self.console.write(self.shell.live.finish())
        except ValueError as exc:
            self.error(str(exc))
        if self.dock and self.dock.enabled and self.shell.live.active:
            self.dock.return_focus = True
            self.last_sync = 0

    def pause(self):
        """Share the F7 toggle and keep Tk updates on the window thread."""
        self.shell.live.pause()
        self.refresh()

    def stop(self):
        """Signal the same cancellation path as the keyboard stop control."""
        self.shell.stop()
        self.say("Stop requested." if self.shell.live.active else "Stopped.", theme.current.error)

    def execute(self, line):
        """Dispatch one command, leaving time-consuming work off the Tk event loop."""
        if self.busy or self.shell.live.active or self.closing:
            return
        self.console.write("› " + line, "command")
        try:
            args = words(line)
            if not args:
                return
            cmd = args[0].lower()
            # A wide display can show the timing editor and a run command together.
            # Both the Run button and the console reach this point before launch.
            if cmd in (*RUN_MODES, "repeat", "record", "queue") and not self.settings.spa.save():
                return
            if cmd in ("quit", "exit"):
                self.close()
                return
            if self.dock and cmd == "capture":
                self.dock.focus()
            if cmd in ("capture", "replay", "inspect", "teach", "hotbar", "portrait"):
                self.busy = True
                self.say("Running " + cmd + "…")
                self.action.config(state="disabled")
                threading.Thread(target=self.slow, args=(args,), daemon=True).start()
                return
            previous = self.shell.live.thread
            reply = self.shell.execute(args)
            if self.shell.live.thread is not previous:
                # Even a connection failure can finish before the next UI tick.
                self.begin_live()
            if cmd == "plan" and len(args) > 1:
                self.save_plan(self.shell.live.plan, self.saved_names)
            if cmd == "levels":
                self.form.catalog = catalog(self.shell.levels)
                self.form.change_mode()
            self.respond(reply)
        except Exception as exc:
            self.error(str(exc))

    def slow(self, args):
        """Put a background command result or error into the thread-safe queue."""
        try:
            self.events.put(("result", self.shell.execute(args)))
        except Exception as exc:
            self.events.put(("error", str(exc)))

    def respond(self, reply):
        """Write the full reply to the console and summarize it in the status bar."""
        if reply:
            self.console.write(reply)
            self.say(reply.splitlines()[0])

    def moved(self, event):
        """Combine rapid window movement notifications into a scheduled docking update."""
        if (
            event.widget is self.root
            and self.dock.enabled
            and not self.dock.adjusting
            and not self.busy
            and not self.closing
        ):
            self.dock.link.pending = True
            self.dock.return_focus = self.shell.live.active
            if self.move_callback is None:
                self.move_callback = self.root.after(25, self.follow)

    def follow(self):
        """Realign the player once the queued movement callback runs."""
        self.move_callback = None
        if not self.closing and not self.busy:
            self.update_dock(self.shell.live.active)

    def visibility(self, event):
        """Request a fresh alignment after window visibility changes."""
        if event.widget is self.root or event.type == tk.EventType.FocusIn:
            self.last_sync = 0

    def toggle_dock(self):
        """Change the player attachment only while the session is idle."""
        if self.shell.live.active or self.busy:
            return
        try:
            if self.dock.enabled:
                self.dock.detach()
            self.dock.enabled = not self.dock.enabled
            self.shell.live.dock_link = self.dock.link if self.dock.enabled else None
            self.last_sync = 0
        except OSError as exc:
            self.error(str(exc))

    def dock_error(self, exc):
        """Present an alignment failure without hiding the rest of the application."""
        self.error(str(exc))
        self.dock.opening = None
        self.dock.hole.place_forget()
        self.dock.message = str(exc)

    def update_dock(self, active):
        """Synchronize the companion and player and report their current relationship."""
        dock = self.dock
        try:
            if not active and (not dock.enabled or not dock.valid()) and self.root.winfo_viewable():
                self.reflow(dock.api.work(dock.host)[0], (802, 632))
            dock.sync(active, self.drag_origin is not None)
        except (OSError, ValueError) as exc:
            self.dock_error(exc)
        # Always synchronize the actual player above. Only the companion
        # labels and idle picture can be left alone when nothing changed.
        state = self.attach, active, dock.enabled, bool(dock.opening), dock.message, theme.current
        if state == self.last_dock_display:
            return
        if dock.opening:
            self.idle.place_forget()
        elif not self.idle.winfo_manager():
            self.idle.place(x=0, y=0, relwidth=1, relheight=1)
        self.attach.config(
            text="Detach" if dock.enabled else "Dock player", state="disabled" if active else "normal"
        )
        self.connection.config(
            text="●   " + dock.message, fg=theme.current.good if dock.opening else theme.current.muted
        )
        self.idle.itemconfig(self.idle_title, text=dock.message)
        self.idle.itemconfig(
            self.idle_note,
            text=(
                "Open the desktop player in windowed mode to dock it here."
                if dock.enabled
                else "Roblox moves independently. Select Dock player to link it again."
            ),
        )
        self.last_dock_display = state

    def tick(self):
        """Run one scheduled GUI refresh and arrange the next one."""
        if self.closing:
            return
        try:
            self.refresh()
        except Exception as exc:
            logging.exception("GUI update failed")
            self.error(str(exc))
        if not self.closing:
            self.refresh_callback = self.root.after(120, self.tick)

    def begin_live(self):
        """Reuse Start for Pause and Resume so Stop stays visible on compact displays."""
        self.settings.lock(True)
        self.live.place(x=0, y=0, width=358, height=552)
        self.live.lift()
        self.action.config(text="Pause   F7", command=self.pause, state="normal")
        self.was_paused = False
        self.stop_at = None
        self.started = time.monotonic()
        self.was_live = True

    def refresh(self):
        """Drain queued messages, update elapsed time and follow pending window moves."""
        colors = theme.current
        for tag, value in console_events(self.events):
            if tag == "log":
                self.console.write(value, tag)
            else:
                self.busy = False
                self.action.config(state="normal")
                if tag == "error":
                    self.error(value)
                else:
                    self.respond(value)
        live = self.shell.live
        active = live.active
        now = time.monotonic()
        if active and not self.was_live:
            self.begin_live()
        elif self.was_live and not active:
            self.live.place_forget()
            self.settings.lock(False)
            self.was_live = False
            self.action.config(state="normal", command=self.start)
            self.show(self.tab)
            self.console.write(live.status())
            self.say(
                live.session.message,
                colors.error if live.session.message.startswith("Blocked") else colors.text,
            )
        self.was_live = active
        if active:
            paused = live.session.control.paused
            if paused != self.was_paused:
                self.was_paused = paused
                self.action.config(text="Resume   F7" if paused else "Pause   F7")
                if self.dock and self.dock.enabled:
                    # A click on the GUI transfers focus to this window.
                    # Return it only from here, never from another app.
                    self.dock.return_focus = not paused
                    self.last_sync = 0
            self.live.refresh(live.session)
            self.say(live.message, colors.accent if paused else colors.text)
            self.elapsed = int(now - self.started)
            seconds = self.elapsed
            if self.stop_at is not None:
                seconds = max(0, int(self.stop_at - now + 0.999))
                if now >= self.stop_at:
                    self.stop_at = None
                    self.console.write("Repeat timer expired.")
                    self.stop()
            clock = f"{seconds // 60:02}:{seconds % 60:02}"
            self.live.display(self.timer, text=clock)
            self.live.display(self.live.remaining, text=f"{clock} left" if self.stop_at else "")
        if self.dock and (self.dock.link.pending or now - self.last_sync > 0.36):
            self.update_dock(active or self.busy)
            self.last_sync = now

    def close(self):
        """Finish pending edits and request cancellation before destroying the window."""
        if self.closing:
            return
        if not self.settings.spa.save():
            if not messagebox.askyesno(
                "Unsaved SPA timings", "Close without saving these changes?", parent=self.root
            ):
                return
        if self.priority.dirty and not self.priority.apply():
            if not messagebox.askyesno(
                "Unsaved priorities", "Close without saving these changes?", parent=self.root
            ):
                return
        self.closing = True
        # Tk keeps scheduled calls after the widgets they refer to have
        # gone away. A second GUI in this process must start with a clean queue.
        for callback in (self.move_callback, self.refresh_callback):
            if callback is not None:
                self.root.after_cancel(callback)
        self.move_callback = self.refresh_callback = None
        self.shell.stop()
        self.finish()

    def finish(self):
        """Wait for worker cleanup without freezing Tk, then release application resources."""
        if self.shell.live.active:
            self.say("Stopping the run and finishing any recording…")
            self.root.after(100, self.finish)
            return
        logging.getLogger().removeHandler(self.log)
        self.shell.prepare_player = None
        self.shell.live.dock_link = None
        try:
            if self.dock:
                self.dock.detach()
        finally:
            self.root.destroy()


def run_gui(shell, *, detached=False):
    """Create the platform window adapter and run the Tk event loop."""
    api = Native() if os.name == "nt" else None
    root = tk.Tk()
    ui = Companion(root, shell, api, detached=detached)
    try:
        root.mainloop()
    finally:
        if not ui.closing:
            ui.close()
    return 0
