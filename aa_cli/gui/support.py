"""Edit the signed SPA changes and preview the same deadlines the worker uses."""

import tkinter as tk

from aa_cli.config.plan import Plan
from aa_cli.config.support import BUFF_DURATION, SPA_DEFAULTS, SPA_LABELS, seconds

from . import theme
from .appearance import button, entry, label


class SupportSettings(tk.Frame):
    """A small editor shared by the left settings column and the compact Settings tab."""

    def __init__(self, parent, settings):
        """Lay out all previews in the narrowest available settings column."""
        colors = theme.current
        super().__init__(parent, bg=colors.panel)
        self.settings = settings
        label(self, "SPA curses", 17, colors.text, True).place(y=2)
        self.cancel = button(self, "Cancel", self.place_forget, size=12)
        self.cancel.place(relx=1, anchor="ne", width=60, height=30)
        label(
            self,
            "Enter the SPA change with its sign. Use 0 for no curse.",
            13,
            colors.muted,
            wraplength=214,
            justify="left",
        ).place(y=36, relwidth=1, height=44)
        self.values = {}
        self.fields = {}
        self.previews = {}
        for i, key in enumerate(SPA_DEFAULTS):
            top = 79 + 92 * i
            tk.Frame(self, bg=colors.edge).place(y=top, relwidth=1, height=1)
            name = SPA_LABELS[key]
            label(self, name, 15, colors.text, True).place(y=top + 5, height=29)
            value = self.values[key] = tk.StringVar(self)
            field = self.fields[key] = entry(self, value, justify="center")
            field.place(relx=1, x=-19, anchor="ne", y=top + 5, width=78, height=31)
            label(self, "%", 13, colors.muted).place(relx=1, y=top + 5, height=31, anchor="ne")
            field.bind("<Return>", lambda event: self.save())
            field.bind("<Escape>", lambda event: self.place_forget())
            value.trace_add("write", self.preview)
            cooldown = label(self, "", 13, colors.muted)
            cooldown.place(y=top + 37, relwidth=1, height=20)
            targets = label(self, "", 13, colors.accent, True)
            targets.configure(anchor="center", bg=colors.tint)
            targets.place(y=top + 58, relwidth=1, height=27)
            self.previews[key] = cooldown, targets
        tk.Frame(self, bg=colors.edge).place(y=top + 92, relwidth=1, height=1)
        self.hint = label(self, "", 13, colors.muted, wraplength=214, justify="left")
        self.hint.place(y=top + 96, relwidth=1, height=70)
        self.defaults = button(self, "Defaults", lambda: self.fill(Plan()), size=13)
        self.defaults.place(rely=1, y=-51, relwidth=0.42, width=-4, height=35)
        self.apply = button(self, "Save timings", self.save, colors.tint, colors.accent, 13)
        self.apply.place(relx=0.42, x=4, rely=1, y=-51, relwidth=0.58, width=-4, height=35)

    def open(self):
        """Read the active plan on every visit. Cancel discards an unsaved draft."""
        if self.settings.locked:
            return
        self.fill(self.settings.plan)
        self.place(x=0, y=0, relwidth=1, relheight=1)
        self.tkraise()

    def fill(self, plan):
        """Show signed percentages without writing any field back during a refresh."""
        for key, value in self.values.items():
            timing = getattr(plan, key.replace("-", "_"))
            value.set(timing.signed)

    def preview(self, *_):
        """Build a temporary plan for all fields. A half-typed number never reaches disk."""
        plan = self.settings.plan
        error = ""
        long_cycle = False
        for key, value in self.values.items():
            cooldown, targets = self.previews[key]
            field = self.fields[key]
            try:
                plan = plan.edit([key, value.get()])
            except ValueError as exc:
                error = error or str(exc)
                field.configure(highlightbackground=theme.current.error)
                cooldown.configure(text="Check the SPA value")
                targets.configure(text="—")
                continue
            timing = getattr(plan, key.replace("-", "_"))
            long_cycle |= timing.cooldown / 2 > BUFF_DURATION
            field.configure(highlightbackground=theme.current.edge)
            cooldown.configure(text=f"Cooldown {seconds(timing.cooldown)}s   •   Auto (s)")
            targets.configure(text=timing.targets())
        info = "Four nearby copies per unit."
        if long_cycle:
            info += " The pair delay uses SPA. Late casts can still cause gaps."
        else:
            info += " A positive SPA curse helps sustain the buff."
        self.hint.configure(text=error or info, fg=theme.current.error if error else theme.current.muted)
        self.apply.configure(state="disabled" if error else "normal")
        return None if error else plan

    def save(self):
        """Save all changes together, leaving the draft visible if the write fails."""
        if not self.winfo_manager():
            return True
        if self.settings.locked:
            return False
        plan = self.preview()
        if plan is None:
            return False
        if plan != self.settings.plan and not self.settings.commit(plan, "SPA timings"):
            self.hint.configure(
                text="Could not save timings. Check the activity message.", fg=theme.current.error
            )
            return False
        self.place_forget()
        return True
