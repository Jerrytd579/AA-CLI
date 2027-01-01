"""Run setup shared by all catalog routes."""

import tkinter as tk
from tkinter import ttk

from aa_cli.config.commands import GOALS, RESOURCES, SOLO_MODES, goal_maximum, resource_choices

from . import theme
from .appearance import MONO, button, entry, font, label
from .model import ACTIONS, MODES, PARTIES, catalog, command


class RunForm(tk.Frame):
    """Collect route options and display the exact line the shell will receive."""

    def __init__(self, parent, levels, show_priority):
        """Initialize the mode defaults and bind widget changes to the command preview."""
        colors = theme.current
        super().__init__(parent, bg=colors.panel)
        self.levels = levels
        self.catalog = catalog(levels)
        self.mode = "infinite"
        self.action = "Once"
        self.solo = {
            "summer": "Default",
            **dict.fromkeys(SOLO_MODES, "Solo"),
            **dict.fromkeys(("raid", "portal", "challenge", "daily", "mansion", "misty"), "Default"),
        }
        self.wave = tk.StringVar(self)
        self.key_limit = tk.StringVar(self, "1")
        self.hordes = False
        self.stages = {}
        self.mode_box = self.combo("Game mode", 0, 5, 318, self.change_mode)
        self.mode_box.configure(values=tuple(MODES.values()))
        self.mode_box.current(0)
        self.stage = self.combo("Stage", 0, 77, 318, self.change_stage)
        self.act = self.combo("Act", 236, 77, 82, self.update_preview)
        # Mansion supplies the current room. Use the otherwise fixed Stage
        # row for its two difficulties and keep the same underlying route.
        self.difficulty = self.combo("Difficulty", 0, 77, 318, self.update_preview)
        self.difficulty.configure(values=("Normal (Easy)", "Hard · Skip 1 room on a win"))
        self.difficulty.current(0)
        self.lobby = tk.Frame(self, bg=colors.panel)
        self.party_title = label(self.lobby, "Lobby", 13, colors.muted, True)
        self.party_title.place(x=0, y=0)
        self.party_buttons = {
            name: button(self.lobby, name, lambda n=name: self.change_party(n), size=12) for name in PARTIES
        }
        self.extra = tk.Frame(self, bg=colors.panel)
        self.actions = tk.Frame(self, bg=colors.panel)
        label(self.actions, "Run type", 13, colors.muted, True).place(x=0, y=0)
        self.minutes = tk.StringVar(self, "")
        self.time_label = label(self.actions, "Stop after (min)", 12, colors.muted)
        self.duration = entry(self.actions, self.minutes, justify="center")
        validate = self.duration.register(
            lambda v: not v or (v.isascii() and v.isdecimal() and len(v) <= 4)
        )
        self.duration.config(validate="key", validatecommand=(validate, "%P"))
        self.goals = tk.Frame(self, bg=colors.panel)
        self.targets = {}
        self.fields = {}
        self.goal_labels = {}
        self.selected_resource = None
        self.resource_picker = ttk.Combobox(self.goals, state="readonly", font=font(11), height=3)
        self.resource_picker.bind("<<ComboboxSelected>>", self.change_resource)
        for name, title in GOALS.items():
            self.goal_labels[name] = label(self.goals, title, 12, colors.muted, True)
            self.targets[name] = tk.StringVar(self)
            box = entry(self.goals, self.targets[name], justify="center")
            digits = len(str(goal_maximum(name)))
            valid = box.register(
                lambda v, n=digits: not v or (v.isascii() and v.isdecimal() and len(v) <= n)
            )
            box.config(validate="key", validatecommand=(valid, "%P"))
            self.fields[name] = box
        self.action_buttons = []
        for i, name in enumerate(ACTIONS):
            b = button(self.actions, name, lambda a=name: self.select_action(a))
            b.place(x=i * 107, y=25, width=103, height=36)
            self.action_buttons.append(b)
        self.plan_button = button(self, "", show_priority, colors.field, colors.text, 13)
        self.plan_button.configure(anchor="w", padx=12)
        self.plan_button.place(x=0, y=305, width=318, height=40)
        self.preview = tk.Frame(self, bg=colors.bg)
        self.preview.place(x=0, y=362, width=318, height=77)
        label(self.preview, "COMMAND", 11, colors.muted, True).place(x=12, y=8)
        self.line = label(self.preview, "", 14, colors.good, wraplength=295, justify="left")
        self.line.config(font=(MONO, -14))
        self.line.place(x=12, y=27, width=295, height=42)
        self.info = label(self, "", 13, colors.muted, wraplength=316, justify="left")
        self.info.place(x=0, y=445, width=318, height=53)
        for var in (self.wave, self.key_limit, *self.targets.values()):
            var.trace_add("write", self.update_preview)
        self.change_mode()

    def combo(self, text, x, y, w, fn):
        """Create a labeled dropdown with a single selection callback."""
        holder = tk.Frame(self, bg=theme.current.panel)
        holder.place(x=x, y=y, width=w, height=64)
        lbl = label(holder, text, 13, theme.current.muted, True)
        lbl.place(x=0, y=0)
        cb = ttk.Combobox(holder, state="readonly", font=font(14), height=14)
        cb.place(x=0, y=24, relwidth=1, height=36)
        cb.title = lbl
        cb.bind("<<ComboboxSelected>>", lambda e: fn())
        return cb

    def change_resource(self, event=None):
        """Select one goal while keeping the other field out of the command preview."""
        choices = resource_choices(self.mode)
        if self.resource_picker.current() in range(len(choices)):
            self.selected_resource = choices[self.resource_picker.current()]
            self.select_action(self.action)

    def select_action(self, action):
        """Switch between one run, repeat or recording and rebuild the preview."""
        colors = theme.current
        self.action = action
        limited = action == "Repeat" and self.mode != "area" and self.route() != "dungeon keys"
        if limited:
            self.goals.place(x=0, y=289, width=318, height=47)
            choices = resource_choices(self.mode)
            self.resource_picker.place_forget()
            for name in RESOURCES:
                self.goal_labels[name].place_forget()
                self.fields[name].place_forget()
            if self.selected_resource not in choices:
                self.selected_resource = choices[0] if choices else None
            step = 78 if choices else 108
            for i, name in enumerate(("runs", "wins", "loss_streak")):
                self.goal_labels[name].place(x=step * i, y=0)
                self.fields[name].place(x=step * i, y=20, width=step - 6, height=26)
            if choices:
                if len(choices) == 1:
                    self.goal_labels[self.selected_resource].place(x=234, y=0)
                else:
                    self.resource_picker.configure(values=[RESOURCES[key] for key in choices])
                    self.resource_picker.current(choices.index(self.selected_resource))
                    self.resource_picker.place(x=234, y=0, width=84, height=19)
                self.fields[self.selected_resource].place(x=234, y=20, width=84, height=26)
            self.fields["wins"].config(
                state="disabled" if self.mode == "infinite" else "normal",
                disabledbackground=colors.bg,
                disabledforeground=colors.bg,
            )
        else:
            self.goals.place_forget()
        self.plan_button.place_configure(y=344 if limited else 305, height=30 if limited else 40)
        self.preview.place_configure(y=381 if limited else 362, height=69 if limited else 77)
        self.info.place_configure(y=451 if limited else 445, height=48 if limited else 53)
        if action == "Repeat":
            self.time_label.place(x=145, y=0)
            self.duration.place(x=257, y=0, width=61, height=22)
        else:
            self.time_label.place_forget()
            self.duration.place_forget()
        for b in self.action_buttons:
            b.config(
                bg=colors.tint if b["text"] == action else colors.field,
                fg=colors.accent if b["text"] == action else colors.muted,
            )
        self.update_preview()

    def change_mode(self):
        """Repopulate the available stages and remember the selection for each mode."""
        self.mode = list(MODES)[self.mode_box.current()]
        choices = self.catalog[self.mode]
        self.stage.configure(values=tuple(choices))
        self.stage.set(self.stages.get(self.mode, next(iter(choices))))
        self.change_stage()

    def change_party(self, name):
        """Save a party choice for the current mode and update incompatible controls."""
        self.solo[self.mode] = name
        self.options()

    def change_stage(self):
        """Offer only the acts in the selected stage, hiding the act field when unnecessary."""
        stage = self.stage.get()
        self.stages[self.mode] = stage
        acts = self.catalog[self.mode][stage]
        old = self.act.get()
        self.act.configure(values=tuple(acts))
        self.act.set(old if old in acts else next(iter(acts)))
        self.act.master.place_forget()
        if "" not in acts:
            self.act.master.place(x=236, y=77, width=82, height=64)
        if self.mode == "mansion":
            self.stage.master.place_forget()
            self.difficulty.master.place(x=0, y=77, width=318, height=64)
        else:
            self.difficulty.master.place_forget()
            self.stage.master.place(x=0, y=77, width=318 if "" in acts else 225, height=64)
        self.stage.title.config(
            text={"area": "Destination", "dungeon": "Activity", "portal": "Portal", "misty": "Stage"}.get(
                self.mode, "Stage"
            )
        )
        self.options()

    def options(self):
        """Rebuild the controls that belong to the current mode and party."""
        colors = theme.current
        mode = self.mode
        self.lobby.place_forget()
        self.extra.place_forget()
        for child in self.extra.winfo_children():
            child.destroy()
        # Hidden fields can still hold old values when switching modes. Both this layout
        # and model.command filter them so a stale wave cutoff cannot leak into a different
        # run.
        wave = mode == "infinite" and self.solo[mode] != "Multiplayer"
        keys = self.route() == "dungeon"
        if mode in self.solo:
            width = 218 if wave or mode == "stadium" else 318
            self.lobby.place(x=0, y=149, width=width, height=64)
            self.party_title.config(text="Lobby")
            choices = PARTIES if mode in SOLO_MODES else ("Default", "Multiplayer")
            for widget in self.party_buttons.values():
                widget.place_forget()
            widths = (61, 49, 100) if width == 218 else ((94, 84, 132) if len(choices) == 3 else (145, 169))
            x = 0
            for name, w in zip(choices, widths):
                active = self.solo[mode] == name
                widget = self.party_buttons[name]
                widget.configure(
                    text={"Default": "Solo", "Multiplayer": "Find Match"}.get(name, name)
                    if mode == "summer"
                    else name
                )
                widget.configure(
                    bg=colors.tint if active else colors.field, fg=colors.accent if active else colors.muted
                )
                widget.place(x=x, y=24, width=w, height=36)
                x += w + 4
        if wave or keys:
            width = 92 if wave else 318
            self.extra.place(x=226 if wave else 0, y=149, width=width, height=64)
            label(
                self.extra,
                "Wave cutoff" if wave else "Key limit   ·   0 for current run only",
                13,
                colors.muted,
                True,
            ).place(x=0, y=0)
            var = self.wave if wave else self.key_limit
            self.limit = entry(self.extra, var, justify="center")
            digits = 4 if wave else 3
            validate = self.limit.register(
                lambda v: not v or (v.isascii() and v.isdecimal() and len(v) <= digits)
            )
            self.limit.config(validate="key", validatecommand=(validate, "%P"))
            self.limit.place(x=0, y=24, width=width, height=36)
        if mode == "stadium":
            self.extra.place(x=226, y=149, width=92, height=64)
            button(
                self.extra,
                ("✓  " if self.hordes else "○  ") + "Auto Hordes",
                self.toggle_hordes,
                colors.tint if self.hordes else colors.field,
                size=11,
            ).place(x=0, y=24, width=92, height=36)
        if mode == "area":
            self.actions.place_forget()
        else:
            self.actions.place(x=0, y=221 if mode in self.solo or keys else 149, width=318, height=64)
        self.select_action(self.action)

    def toggle_hordes(self):
        """Change the Stadium option and refresh the command text."""
        self.hordes = not self.hordes
        self.options()

    def route(self):
        """Look up the exact route string by mode, stage and act."""
        return self.catalog[self.mode][self.stage.get()][self.act.get()]

    def update_preview(self, *_):
        """Recompute the command and accompanying guidance on every relevant change."""
        route = self.route()
        party = self.solo.get(self.mode, "Default")
        preview = command(
            route,
            self.action,
            party,
            self.wave.get(),
            self.key_limit.get(),
            self.hordes,
            hard=self.difficulty.current() == 1,
            goals={
                k: v.get()
                for k, v in self.targets.items()
                if k not in RESOURCES or k == self.selected_resource
            },
        )
        self.line.config(text=preview, font=(MONO, -11 if len(preview) > 64 else -14))
        message = {
            "infinite": "Leave the cutoff blank to play until defeat. A cutoff votes to lose after that wave.",
            "portal": "Each portal run can consume a life. Check the selected portal before starting.",
            "raid": "Single runs may use an attempt. Repeat requires a verified Unlimited act.",
            "mansion": "Walks into the circle and checks your difficulty before starting the current room.",
            "area": "Teleport only. This does not launch a match.",
            "stadium": "Repeat checks each floor. Auto Hordes waits for a confirmed unit.",
            "misty": "Auto prefers Night. Day and Night stay on the selected stage.",
            "dungeon": "Repeat retries once with a heart. Keys count new entries. Chests wait for the final boss.",
        }.get(self.mode, "Repeat continues between matches. Record saves one run to your reports folder.")
        if party == "Multiplayer":
            message = "Uses Find Match. Stops if unavailable." + {
                "infinite": " Wave cutoff is disabled.",
                "portal": " Each run can consume a portal life.",
                "raid": " A run may use an attempt.",
            }.get(self.mode, "")
        if self.mode == "summer":
            if party == "Multiplayer":
                message = (
                    "Uses Find Match from the lobby and again at results."
                    if self.action == "Repeat"
                    else "Uses Find Match from the lobby and stops at results."
                )
            else:
                message = (
                    "Uses Replay at solo results."
                    if self.action == "Repeat"
                    else "Starts solo and stops at results."
                )
            message += " Edit Summer cards in Profiles."
        if route == "dungeon keys":
            message = "Checks free rewards only. Repeat checks every five minutes."
        elif self.action == "Repeat" and self.mode not in ("area", "portal", "dungeon", "raid", "summer"):
            message = (
                "Runs count completed matches. Infinite has no win target."
                if self.mode == "infinite"
                else "First limit reached ends Repeat. Blank limits are ignored."
            )
            message += " Minutes stop immediately."
        if (
            self.action == "Repeat"
            and route != "dungeon keys"
            and self.selected_resource
            and self.targets[self.selected_resource].get()
        ):
            if self.selected_resource == "gems":
                message = "Checks the Gem label or icon twice. Three unreadable rewards stop the run."
            elif self.selected_resource == "gold":
                message = "Counts labeled +amounts on results. Three unreadable rewards stop the run."
            elif self.selected_resource in ("chests", "rare_chests"):
                message = "Choose all chests or rare only. The current boss inventory finishes within the key limit."
        self.info.config(text=message)

    def set_plan(self, plan):
        """Summarize the current upgrade order on the priority editor button."""
        detail = "Auto" if not plan.upgrades else "  ›  ".join(map(str, plan.upgrades))
        if plan.focus:
            detail = "Focus   " + detail
        self.plan_button.config(
            text="Priorities     "
            + detail
            + ("   ·   Custom placement" if plan.placement and not plan.upgrades else "")
            + "    ↗"
        )
