"""Edit saved runs without creating a second source of gameplay commands."""

import tkinter as tk
from tkinter import messagebox, ttk

from aa_cli.config.profiles import profiles, saved_name
from aa_cli.config.tasks import validate_queue
from aa_cli.gameplay.checkpoints import QueueCheckpoint

from . import theme
from .appearance import button, font, label


def plan_summary(task):
    """Describe the snapshot in both the queue and the routine preview."""
    walk = f"Walk {task.plan.lane_percent}%" if task.plan.walk_to_lane else "Walk off"
    return f"{task.profile or 'Saved plan'}   ·   {walk}"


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
        button(self, "Routines…", self.open_library, size=12).place(x=216, y=129, width=102, height=27)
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
        self.listing.place(x=0, y=162, width=301, height=119)
        scroll.place(x=301, y=162, width=17, height=119)
        self.listing.bind("<<ListboxSelect>>", self.detail)
        self.actions = []
        for i, (text, verb) in enumerate((("↑  Up", "up"), ("↓  Down", "down"), ("Remove", "remove"))):
            action = button(self, text, lambda v=verb: self.edit(v), size=13)
            action.place(x=108 * i, y=289, width=102, height=30)
            self.actions.append(action)
        self.info = label(self, "", 12, colors.muted, wraplength=313, justify="left")
        self.info.place(x=0, y=323, width=318, height=63)
        self.team = ttk.Combobox(self, font=font(12), state="readonly", height=7)
        self.team.place(x=0, y=391, width=201, height=31)
        self.assign = button(self, "Set task plan", lambda: self.edit("profile"), size=12)
        self.assign.place(x=207, y=391, width=111, height=31)
        self.status = label(self, "", 13, wraplength=313, justify="left")
        self.status.place(x=0, y=427, width=318, height=70)
        self.resume = button(
            self, "Resume", lambda: app.execute("queue resume"), colors.tint, colors.accent, 13
        )
        self.library = RoutineLibrary(self)

    def start_over(self):
        """Keep a fresh start distinct from restoring work in the current data directory."""
        if self.progress_saved and not messagebox.askyesno(
            "Start again",
            "Starting from task 1 replaces the last queue checkpoint. Start again?",
            parent=self,
        ):
            return
        self.app.execute("queue start")

    def show_progress(self, checkpoint):
        """Offer Resume only if commands, plans and all stored counts still agree."""
        if self.progress_saved:
            position = checkpoint.read()
            self.status.configure(
                text=position.describe(self.rows) + "\nResume from the lobby.", fg=theme.current.good
            )
            self.status.place_configure(width=217)
            self.resume.place(x=222, y=443, width=96, height=36)
        else:
            self.status.configure(
                text="Ready. Each task uses its saved priorities. F8 stops the queue.",
                fg=theme.current.good,
            )

    def open_library(self):
        """Cover the task controls with a preview. Starting remains a separate action."""
        self.library.place(x=0, y=0, width=318, height=500)
        self.library.tkraise()
        self.library.refresh()
        self.app.action.configure(text="Back to queue")

    def close_library(self):
        """Restore the normal action even when the user leaves through another tab."""
        self.library.place_forget()
        self.app.action.configure(text="▶    Start queue")

    def refresh(self, index=0):
        """Read the saved list only on entry or edit, never on each gameplay frame."""
        self.close_library()
        self.preview.configure(text=self.app.form.line["text"])
        self.teams = []
        try:
            self.teams = sorted(profiles(self.app.shell.tasks.teams), key=str.casefold)
        except (OSError, ValueError) as exc:
            self.app.error(f"Team profiles unavailable. {exc}")
        self.team.configure(values=["Use current plan", *(f"Profile · {n}" for n in self.teams)])
        self.listing.delete(0, "end")
        self.rows = []
        self.progress_saved = False
        self.resume.place_forget()
        self.status.place_configure(width=318)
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
            checkpoint = QueueCheckpoint(self.app.shell.settings.root, self.rows)
            self.progress_saved = checkpoint.path.exists()
            self.show_progress(checkpoint)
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
            text = f"{task.line}\n{plan_summary(task)}"
        self.team.current(
            self.teams.index(task.profile) + 1 if selected and task.profile in self.teams else 0
        )
        self.assign.configure(state="normal" if selected else "disabled")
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
        elif verb == "profile" and self.team.current() > 0:
            args.append(self.teams[self.team.current() - 1])
        elif verb in ("up", "down"):
            index += 1 if verb == "down" else -1
            args = ["move", args[1], str(index + 1)]
        # Only actions that copy the active team need a pending sidebar edit.
        if verb in ("add", "replace") or (verb == "profile" and self.team.current() <= 0):
            if not self.app.settings.spa.save():
                return
        try:
            self.app.respond(self.app.shell.execute(["queue", *args]))
            self.refresh(index)
        except (OSError, ValueError) as exc:
            self.app.error(str(exc))


class RoutineLibrary(tk.Frame):
    """Save and inspect complete queues from the existing companion without a second window."""

    def __init__(self, panel):
        colors = theme.current
        super().__init__(panel, bg=colors.panel)
        self.panel = panel
        self.saved = {}
        label(self, "Farming routines", 17, colors.text, True).place(x=0, y=0)
        label(self, "Name a new routine or select one to preview.", 13, colors.muted).place(x=0, y=33)
        self.name = ttk.Combobox(self, font=font(14), height=8)
        self.name.place(x=0, y=61, width=318, height=33)
        self.name.bind("<<ComboboxSelected>>", self.preview)
        self.name.bind("<KeyRelease>", self.preview)
        button(self, "Save current queue", lambda: self.edit("save"), colors.tint, colors.accent, 13).place(
            x=0, y=103, width=171, height=32
        )
        button(self, "Delete routine", lambda: self.edit("delete"), size=13).place(
            x=178, y=103, width=140, height=32
        )
        self.caption = label(self, "SAVED ROUTINE", 12, colors.accent, True)
        self.caption.place(x=0, y=155)
        self.details = tk.Text(
            self,
            bg=colors.field,
            fg=colors.text,
            wrap="word",
            bd=0,
            font=font(13),
            padx=7,
            pady=6,
            highlightthickness=0,
            state="disabled",
        )
        scroll = ttk.Scrollbar(self, orient="vertical", command=self.details.yview)
        self.details.configure(yscrollcommand=scroll.set)
        self.details.place(x=0, y=182, width=301, height=185)
        scroll.place(x=301, y=182, width=17, height=185)
        self.load = button(self, "Load into queue", lambda: self.edit("load"), colors.tint, colors.accent)
        self.load.place(x=0, y=378, width=318, height=36)
        self.status = label(self, "", 13, wraplength=313, justify="left")
        self.status.place(x=0, y=423, width=318, height=74)

    def refresh(self):
        """Read only when the library opens or a write succeeds."""
        try:
            self.saved = self.panel.app.shell.tasks.routines()
            self.name.configure(values=sorted(self.saved, key=str.casefold))
            self.preview()
        except (ValueError, OSError) as exc:
            self.load.configure(state="disabled")
            self.status.configure(text=str(exc), fg=theme.current.error)

    def preview(self, event=None):
        """Keep typed text and selected content in sync without changing the active queue."""
        match = saved_name(self.saved, self.name.get().strip())
        lines = []
        message = "Loading changes the editor. Start queue is a separate step."
        try:
            if match:
                rows = self.panel.app.shell.tasks.decode(self.saved[match])
                validate_queue(rows)
                for i, t in enumerate(rows, 1):
                    lines.append(f"{i}.  {t.line}\n     {plan_summary(t)}")
        except (OSError, ValueError) as exc:
            message = str(exc)
        self.caption.configure(text=f"SAVED ROUTINE    {len(lines)} tasks" if match else "SAVED ROUTINE")
        self.details.configure(state="normal")
        self.details.delete("1.0", "end")
        self.details.insert("end", "\n\n".join(lines) or "Select a saved routine to see its tasks here.")
        self.details.configure(state="disabled")
        self.load.configure(state="normal" if lines else "disabled")
        self.status.configure(text=message, fg=theme.current.muted)

    def edit(self, verb):
        """Confirm replacement of either the working list or a named copy before an edit."""
        name = self.name.get().strip()
        match = saved_name(self.saved, name)
        if verb == "save" and match:
            verb = "update"
        question = {
            "update": f"Replace the saved routine {name} with the current queue?",
            "delete": f"Delete the saved routine {name}?",
            "load": f"Replace the current queue with {name}?" if self.panel.rows else "",
        }.get(verb)
        if question and not messagebox.askyesno("Farming routines", question, parent=self):
            return
        try:
            app = self.panel.app
            reply = app.shell.execute(["queue", verb, name])
            app.respond(reply)
            if verb == "load":
                self.panel.refresh()
                return
            if verb == "delete":
                self.name.set("")
            self.refresh()
            self.status.configure(text=reply, fg=theme.current.good)
        except (ValueError, OSError) as exc:
            self.status.configure(text=str(exc), fg=theme.current.error)
