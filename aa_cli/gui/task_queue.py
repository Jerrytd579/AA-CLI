"""Edit saved runs without creating a second source of gameplay commands."""

import tkinter as tk
from tkinter import ttk

from aa_cli.config.tasks import validate_queue

from . import theme
from .appearance import button, font, label


class QueuePanel(tk.Frame):
    """The Run tab owns command construction. This page saves the exact preview and plan."""

    def __init__(self, parent, app):
        colors = theme.current
        super().__init__(parent, bg=colors.panel)
        self.app = app
        self.rows = []
        label(self, "CURRENT RUN", 12, colors.accent, True).place(x=0, y=3)
        button(self, "Edit on Run", lambda: app.show(0), size=12).place(x=217, y=0, width=101, height=26)
        self.preview = label(self, "", 13, wraplength=313, justify="left")
        self.preview.place(x=0, y=28, width=318, height=54)
        self.add = button(self, "+  Add run", lambda: self.edit("add"), colors.tint, colors.accent)
        self.add.place(x=0, y=88, width=152, height=32)
        self.replace = button(self, "Replace selected", lambda: self.edit("replace"), size=13)
        self.replace.place(x=160, y=88, width=158, height=32)
        self.heading = label(self, "SAVED TASKS", 12, colors.accent, True)
        self.heading.place(x=0, y=136)
        self.listing = tk.Listbox(
            self,
            font=font(13),
            bg=colors.field,
            fg=colors.text,
            bd=0,
            highlightthickness=0,
            exportselection=False,
            activestyle="none",
            selectbackground=colors.tint,
            selectforeground=colors.accent,
        )
        scroll = ttk.Scrollbar(self, orient="vertical", command=self.listing.yview)
        self.listing.configure(yscrollcommand=scroll.set)
        self.listing.place(x=0, y=162, width=301, height=149)
        scroll.place(x=301, y=162, width=17, height=149)
        self.listing.bind("<<ListboxSelect>>", self.detail)
        self.actions = []
        for i, (text, verb) in enumerate((("↑  Up", "up"), ("↓  Down", "down"), ("Remove", "remove"))):
            action = button(self, text, lambda v=verb: self.edit(v), size=13)
            action.place(x=108 * i, y=319, width=102, height=30)
            self.actions.append(action)
        self.info = label(self, "", 12, colors.muted, wraplength=313, justify="left")
        self.info.place(x=0, y=356, width=318, height=74)
        self.status = label(self, "", 13, wraplength=313, justify="left")
        self.status.place(x=0, y=433, width=318, height=64)

    def refresh(self, index=0):
        """Read the saved list only on entry or edit, never on each gameplay frame."""
        self.preview.configure(text=self.app.form.line["text"])
        self.listing.delete(0, "end")
        self.rows = []
        try:
            self.rows = self.app.shell.tasks.load()
            for number, task in enumerate(self.rows, 1):
                kind = "Once" if task.mode == "play" else "Repeat"
                self.listing.insert("end", f"  {number}.   {kind}   ·   {task.level}")
            if self.rows:
                index = min(index, len(self.rows) - 1)
                self.listing.selection_set(index)
                self.listing.see(index)
            validate_queue(self.rows)
            self.status.configure(
                text="Ready. Each task uses its saved priorities. F8 stops the queue.",
                fg=theme.current.good,
            )
        except (ValueError, OSError) as exc:
            self.status.configure(
                text=str(exc), fg=theme.current.error if self.rows else theme.current.muted
            )
        self.heading.configure(text=f"SAVED TASKS    {len(self.rows)}")
        self.detail()

    def detail(self, event=None):
        """Show modifiers that may not fit in the list, including the saved route target."""
        selected = self.listing.curselection()
        text = ""
        index = selected[0] if selected else -1
        if selected:
            task = self.rows[index]
            walk = f"Walk {task.plan.lane_percent}%" if task.plan.walk_to_lane else "Walk off"
            text = f"{task.line}\n{walk}   ·   {len(task.plan.commands())} custom plan settings"
        self.info.configure(text=text)
        for control, enabled in zip(
            (*self.actions, self.replace), (index > 0, 0 <= index < len(self.rows) - 1, selected, selected)
        ):
            control.configure(state="normal" if enabled else "disabled")

    def edit(self, verb):
        """Route every mutation through the shell so GUI and console validation agree."""
        chosen = self.listing.curselection()
        if not chosen and verb != "add":
            return
        index = chosen[0] if chosen else 0
        args = [verb, str(index + 1)]
        if verb in ("add", "replace"):
            form = self.app.form
            if form.action == "Repeat" and int(form.minutes.get() or 0):
                self.app.error("Clear the Run timer. Use a match goal for queued tasks.")
                return
            if verb == "add":
                args = [verb]
                index = len(self.rows)
            args.append(form.line["text"])
        elif verb in ("up", "down"):
            index += 1 if verb == "down" else -1
            args = ["move", args[1], str(index + 1)]
        try:
            self.app.respond(self.app.shell.execute(["queue", *args]))
            self.refresh(index)
        except (OSError, ValueError) as exc:
            self.app.error(str(exc))
