"""A single, readable editor for time and result limits on the Run page.

All controls use the same goal names and ranges as the terminal. The
countdown is local to the GUI, while the worker handles match results.
"""

import tkinter as tk
from tkinter import ttk

from aa_cli.config.commands import GOALS, RESOURCES, goal_maximum, resource_choices

from . import theme
from .appearance import button, entry, font, label

TITLES = {
    **GOALS,
    "runs": "Completed runs",
    "loss_streak": "Consecutive losses",
    "pearls": "Summer pearls",
    "chests": "All chests",
    "rare_chests": "Rare chests",
}


class RepeatLimits(tk.Frame):
    """Retain drafts across mode changes and send only visible, applicable fields."""

    def __init__(self, parent, changed):
        """Keep one copy of each entry. No timer starts while the user is editing."""
        colors = theme.current
        super().__init__(parent, bg=colors.panel)
        self.changed = changed
        self.current = ()
        self.resources = ()
        self.resource_drafts = {}
        self.selected_resource = None
        label(self, "Stop limits", 19, colors.text, True).place(x=0, y=0, height=32)
        label(
            self,
            "Repeat stops at the first limit it reaches. Leave a field blank to ignore it.",
            13,
            colors.muted,
            wraplength=314,
            justify="left",
        ).place(x=0, y=36, width=318, height=44)
        self.targets = {}
        self.fields = {}
        self.goal_labels = {}
        self.resource_picker = ttk.Combobox(self, state="readonly", font=font(13), height=4)
        self.resource_picker.bind("<<ComboboxSelected>>", self.change_resource)
        for name, title in TITLES.items():
            self.goal_labels[name] = label(self, title, 14, colors.text)
            var = self.targets[name] = tk.StringVar(self)
            self.fields[name] = self.number(var, len(str(goal_maximum(name))))
        self.guidance = label(self, "", 13, colors.muted, wraplength=314, justify="left")
        self.timer = tk.Frame(self, bg=colors.panel)
        tk.Frame(self.timer, bg=colors.edge).place(x=0, y=0, width=318, height=1)
        label(self.timer, "Timer in minutes", 14, colors.text, True).place(x=0, y=14, height=33)
        self.minutes = tk.StringVar(self)
        self.duration = self.number(self.minutes, 4)
        self.duration.place(in_=self.timer, x=198, y=14, width=120, height=33)
        label(
            self.timer,
            "The timer stops immediately, even during a match.",
            12,
            colors.muted,
            wraplength=314,
            justify="left",
        ).place(x=0, y=52, width=318, height=43)
        self.reset_button = button(
            self.timer, "Clear all limits", self.reset, colors.field, colors.accent, 13
        )
        self.reset_button.place(x=0, y=110, width=318, height=39)

    def number(self, var, digits):
        """Limit typing to the argument's digit count. The shell still validates ranges."""
        field = entry(self, var, justify="center")
        check = field.register(lambda v: not v or (v.isascii() and v.isdecimal() and len(v) <= digits))
        field.configure(validate="key", validatecommand=(check, "%P"))
        var.trace_add("write", self.changed)
        return field

    def change_resource(self, event=None):
        """Switch between two possible rewards without losing either draft."""
        index = self.resource_picker.current()
        if 0 <= index < len(self.resources):
            self.selected_resource = self.resources[index]
            # A Gold goal must not silently become a Gems goal after a
            # trip to Summer or Dungeon. Their reward lists are independent.
            self.resource_drafts[self.resources] = self.selected_resource
            self.layout()
            self.changed()

    def configure_route(self, mode, route):
        """A key claim supports only a timer. Infinite has no win condition."""
        self.current = (
            ()
            if route == "dungeon keys"
            else ("runs", "loss_streak")
            if mode == "infinite"
            else ("runs", "wins", "loss_streak")
        )
        self.resources = resource_choices(mode) if self.current else ()
        self.selected_resource = self.resource_drafts.get(
            self.resources, self.resources[0] if self.resources else None
        )
        self.layout()

    def active(self):
        """Return the applicable end-of-match limits in display order."""
        return self.current + ((self.selected_resource,) if self.selected_resource else ())

    def layout(self):
        """Use the same positions for every mode, hiding unavailable inputs entirely."""
        self.resource_picker.place_forget()
        for name in self.targets:
            self.fields[name].place_forget()
            self.goal_labels[name].place_forget()
        for i, name in enumerate(self.active()):
            y = 93 + i * 46
            if name in RESOURCES and len(self.resources) > 1:
                control = self.resource_picker
                control.configure(values=[TITLES[r] for r in self.resources])
                control.current(self.resources.index(name))
            else:
                control = self.goal_labels[name]
            control.place(x=0, y=y, width=184, height=34)
            self.fields[name].place(x=198, y=y, width=120, height=34)
        # Keep the explanation and timer next to the last visible goal,
        # including when free key claims has no result fields at all.
        bottom = 93 + 46 * len(self.active())
        self.guidance.place(x=0, y=bottom, width=318, height=53)
        self.timer.place(x=0, y=bottom + 64, width=318, height=149)
        self.guidance.configure(
            text=(
                "Free key claims check every five minutes. Only the timer applies."
                if not self.current
                else "Choose one reward type. Rewards count at the end of each run."
                if len(self.resources) > 1
                else "AA-CLI checks these totals after each run."
            )
        )

    def values(self):
        """Give the command builder only applicable, nonempty goal arguments."""
        return {name: self.targets[name].get() for name in self.active() if self.targets[name].get()}

    def summary(self):
        """Keep all active limits visible from Run, including a GUI-only timer."""
        parts = [
            f"{GOALS[name] if name != 'rare_chests' else 'Rare chests'} {v}"
            for name, v in self.values().items()
        ]
        if int(self.minutes.get() or 0):
            parts.append(self.minutes.get() + " min")
        return "  ·  ".join(parts) or "No limits"

    def reset(self):
        """Clear hidden drafts too so changing mode cannot bring a cleared target back."""
        for value in (*self.targets.values(), self.minutes):
            if value.get():
                value.set("")
