"""Save and load named snapshots of the active team and preferences."""

import tkinter as tk
from tkinter import messagebox, ttk

from aa_cli.config.plan import CARD_NAMES, ROOM_NAMES
from aa_cli.config.profiles import PROFILE_FILE, profiles, save_profile
from aa_cli.modes.dungeon.journey import available

from . import theme
from .appearance import button, entry, font, label


class Profiles(tk.Frame):
    """Preview a saved plan before replacing any active settings."""

    def __init__(self, parent, app):
        """Keep the name to save independent from the team being previewed."""
        colors = theme.current
        super().__init__(parent, bg=colors.panel)
        self.app = app
        self.path = app.file.with_name(PROFILE_FILE)
        self.library = {}
        label(self, "Team profiles", 19, colors.text, True).place(x=0, y=0, height=31)
        label(
            self,
            "Profiles include team priorities, movement, ability timings and mode preferences.",
            13,
            colors.muted,
            wraplength=315,
            justify="left",
        ).place(x=0, y=33, width=318, height=46)

        label(self, "Save current settings", 14, colors.text, True).place(x=0, y=94)
        self.name = tk.StringVar(self)
        self.input = entry(self, self.name)
        self.input.place(x=0, y=120, width=215, height=36)
        self.input.bind("<Return>", lambda event: self.save())
        self.save_button = button(self, "Save as", self.save, colors.tint, colors.accent, 13)
        self.save_button.place(x=223, y=120, width=95, height=36)
        label(self, "Type a name, such as Summer team.", 12, colors.muted).place(x=0, y=164)
        tk.Frame(self, bg=colors.edge).place(x=0, y=196, width=318, height=1)

        label(self, "Load a saved team", 14, colors.text, True).place(x=0, y=213)
        self.chooser = ttk.Combobox(self, font=font(14), state="readonly", height=8)
        self.chooser.place(x=0, y=240, width=318, height=36)
        self.chooser.bind("<<ComboboxSelected>>", self.preview)
        box = tk.Frame(self, bg=colors.bg)
        box.place(x=0, y=287, width=318, height=101)
        self.summary = label(box, "", 13, colors.caption, wraplength=293, justify="left")
        self.summary.place(x=12, y=4, width=294, height=93)
        self.load_button = button(self, "Load profile", self.load, colors.tint, colors.accent, 14)
        self.load_button.place(x=0, y=398, width=318, height=36)
        self.info = label(self, "", 13, colors.muted, wraplength=315, justify="left")
        self.info.place(x=0, y=442, width=318, height=56)

    def feedback(self, text, color=None):
        """Show validation or save results near the control that changes the active plan."""
        self.info.config(text=text, fg=color or theme.current.muted)

    def refresh(self):
        """Keep the previous selection when possible. An empty library needs no setup."""
        try:
            self.library = profiles(self.path)
        except (ValueError, OSError) as exc:
            self.library = {}
            self.feedback(str(exc), theme.current.error)
        else:
            self.feedback(
                "Loading leaves your stage, key limit and theme unchanged."
                if self.library
                else "Your current settings already save automatically."
            )
        selected = self.chooser.get()
        names = sorted(self.library, key=str.casefold)
        self.chooser.configure(values=names, state="readonly" if names else "disabled")
        self.chooser.set(
            selected if selected in self.library else (names[0] if names else "No profiles yet")
        )
        self.load_button.configure(state="normal" if names else "disabled")
        self.preview()

    def preview(self, event=None):
        """A selection shows the stored settings. Only Load replaces the active plan."""
        team = self.library.get(self.chooser.get())
        if team is None:
            self.summary.configure(
                text="You can start a run without a profile. Save one when you want to switch between different teams."
            )
            return
        plan, _ = team
        order = " › ".join(map(str, plan.upgrades)) or "Automatic"
        rules = len(plan.unit_rules)
        # Mirror the route's permission checks. A highly ranked but
        # disabled Cursed Room is not the team's first usable choice.
        rooms = available(plan, balance=True)
        room = ROOM_NAMES[rooms[0]].split(" · ")[0] if rooms else "None"
        self.summary.configure(
            text=(
                f"Upgrade order    {order}\n"
                f"Track target    {plan.lane_percent}%      Unit rules    {rules}\n"
                f"Summer priority    {CARD_NAMES[plan.cards[0]]}\n"
                f"Dungeon priority    {room}"
            )
        )
        if event is not None:
            self.feedback("Preview only. Choose Load profile to apply these settings.")

    def load(self):
        """Apply a named team without changing the stage or key budget."""
        try:
            plan, names = profiles(self.path)[self.chooser.get()]
            self.app.save_plan(plan, names)
            # Loading a named team replaces the active plan, even when its
            # percentages equal the previous saved values. Retire an older
            # draft so that Start cannot silently overwrite the loaded team.
            self.app.settings.spa.place_forget()
            self.name.set(self.chooser.get())
            self.feedback("Loaded team priorities. Stage and key limit unchanged.", theme.current.good)
        except KeyError:
            self.feedback("Select an existing profile first.", theme.current.error)
        except (ValueError, OSError) as exc:
            self.feedback(str(exc), theme.current.error)

    def save(self):
        """Save a named copy and handle collisions with existing profile names."""
        if not self.app.settings.spa.save():
            return
        args = (self.path, self.name.get(), self.app.shell.live.plan, self.app.saved_names)
        try:
            try:
                saved = save_profile(*args)
            except FileExistsError as exc:
                if not messagebox.askyesno(
                    "Update profile", f"Replace {exc} with the active priorities?", parent=self
                ):
                    return
                saved = save_profile(*args, overwrite=True)
            self.name.set(saved)
            self.chooser.set(saved)
            self.refresh()
            self.feedback(f"Saved {saved}.", theme.current.good)
        except (ValueError, OSError) as exc:
            self.feedback(str(exc), theme.current.error)
