"""Run setup shared by all catalog routes."""

import tkinter as tk
from tkinter import ttk
from tkinter.font import Font

from aa_cli.config.commands import SOLO_MODES
from aa_cli.config.plan import CARD_NAMES

from . import theme
from .appearance import MONO, button, entry, font, label
from .limits import RepeatLimits
from .model import ACTIONS, MODES, PARTIES, catalog, command


class RunForm(tk.Frame):
    """Collect route options and display the exact line the shell will receive."""

    def __init__(self, parent, levels, show_editor):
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
        self.party_title = label(self.lobby, "Party", 13, colors.muted, True)
        self.party_title.place(x=0, y=0)
        self.party_buttons = {
            name: button(self.lobby, name, lambda n=name: self.change_party(n), size=12) for name in PARTIES
        }
        self.extra = tk.Frame(self, bg=colors.panel)
        self.actions = tk.Frame(self, bg=colors.panel)
        label(self.actions, "Run type", 13, colors.muted, True).place(x=0, y=0)
        self.limits = RepeatLimits(parent, self.update_preview)
        self.limit_button = button(self, "", lambda: show_editor("limits"), colors.field, colors.text, 13)
        self.limit_button.configure(anchor="w", padx=10, justify="left", wraplength=294)
        self.mode_button = button(self, "", lambda: show_editor(self.mode), colors.tint, colors.accent, 13)
        self.card_order = label(self, "", 12, colors.muted)
        self.action_buttons = []
        for i, name in enumerate(ACTIONS):
            b = button(self.actions, name, lambda a=name: self.select_action(a))
            b.place(x=i * 107, y=25, width=103, height=36)
            self.action_buttons.append(b)
        # Keep common team edits one click from the stage. Event rankings
        # appear only beside the mode that actually uses them.
        self.plan_button = button(
            self, "Team order  ›", lambda: show_editor("team"), colors.field, colors.text, 13
        )
        self.unit_button = button(
            self, "Unit rules  ›", lambda: show_editor("units"), colors.field, colors.text, 13
        )
        self.preview = tk.Frame(self, bg=colors.bg)
        self.preview_title = label(self.preview, "How this runs", 13, colors.text, True)
        self.preview_title.place(x=12, y=6, width=148, height=27)
        self.command_visible = False
        self.preview_button = button(
            self.preview, "View command", self.toggle_preview, colors.bg, colors.accent, 12
        )
        self.preview_button.place(x=186, y=5, width=122, height=28)
        self.line = label(self.preview, "", 14, colors.good, wraplength=294, justify="left")
        self.info = label(self.preview, "", 13, colors.muted, wraplength=294, justify="left")
        self.show_preview()
        for var in (self.wave, self.key_limit):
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

    def toggle_preview(self):
        """Let new users read plain instructions and expose the exact command on request."""
        self.command_visible = not self.command_visible
        self.show_preview()

    def show_preview(self):
        """Toggle just the display. Start and Queue always read the same validated line."""
        active = self.command_visible
        self.preview_title.configure(text="Command" if active else "How this runs")
        self.preview_button.configure(text="View guidance" if active else "View command")
        hidden, visible = (self.info, self.line) if active else (self.line, self.info)
        hidden.place_forget()
        visible.place(x=12, y=34, width=294, relheight=1, height=-40)

    def select_action(self, action):
        """Give Repeat one clear entry point to the optional stopping conditions."""
        colors = theme.current
        self.action = action
        self.limits.configure_route(self.mode, self.route())
        # A teleport has no Run type and a key check has no team.
        # Close the gaps so the guidance stays beside the relevant choice.
        route = self.route()
        repeat = action == "Repeat" and self.mode != "area"
        top = 149
        if self.mode != "area":
            if self.mode in self.solo or route == "dungeon":
                top += 72
            self.actions.place(x=0, y=top, width=318, height=64)
            top += 70
        else:
            self.actions.place_forget()
        if repeat:
            self.limit_button.place(x=0, y=top, width=318, height=46)
            top += 55
        else:
            self.limit_button.place_forget()
        if self.mode == "area" or route == "dungeon keys":
            self.plan_button.place_forget()
            self.unit_button.place_forget()
        else:
            if not repeat:
                top += 10
            self.plan_button.place(x=0, y=top, width=156, height=36)
            self.unit_button.place(x=162, y=top, width=156, height=36)
            top += 36
        top += 11 if repeat else 20
        self.preview.place(x=0, y=top, width=318, height=min(138, 495 - top))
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
        self.mode_button.place_forget()
        self.card_order.place_forget()
        if self.mode == "mansion":
            self.stage.master.place_forget()
            self.difficulty.master.place(x=0, y=77, width=318, height=64)
        elif self.mode == "summer":
            # Summer has one stage, so a one-item dropdown adds a step
            # without a choice. Put the event's priorities here instead.
            self.stage.master.place_forget()
            self.difficulty.master.place_forget()
            self.mode_button.configure(text="Summer card priority  ›")
            self.mode_button.place(x=0, y=77, width=318, height=36)
            self.card_order.place(x=0, y=118, width=318, height=21)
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
            width = 92 if wave else 119
            self.extra.place(x=226 if wave else 0, y=149, width=width, height=64)
            label(
                self.extra,
                "Wave cutoff" if wave else "New key limit",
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
        if keys:
            self.mode_button.configure(text="Dungeon options  ›")
            self.mode_button.place(x=129, y=173, width=189, height=36)
        if mode == "stadium":
            self.extra.place(x=226, y=149, width=92, height=64)
            button(
                self.extra,
                ("✓  " if self.hordes else "○  ") + "Auto Hordes",
                self.toggle_hordes,
                colors.tint if self.hordes else colors.field,
                size=11,
            ).place(x=0, y=24, width=92, height=36)
        self.select_action(self.action)

    def toggle_hordes(self):
        """Change the Stadium option and refresh the command text."""
        self.hordes = not self.hordes
        self.options()

    def route(self):
        """Look up the exact route string by mode, stage and act."""
        return self.catalog[self.mode][self.stage.get()][self.act.get()]

    def timer_minutes(self):
        """Never apply a hidden timer to a single match, recording or lobby walk."""
        if self.action == "Repeat" and self.mode != "area":
            return int(self.limits.minutes.get() or 0)
        return 0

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
            goals=self.limits.values(),
        )
        summary = "Stop limits  ›    " + self.limits.summary()
        self.limit_button.configure(text=summary, font=font(12 if len(summary) > 43 else 13, True))
        self.line.config(text=preview, font=(MONO, -11 if len(preview) > 64 else -13))
        message = {
            "infinite": "Leave the cutoff blank to play until defeat. A cutoff votes to lose after that wave.",
            "portal": "Each portal run can consume a life. Check the selected portal before starting.",
            "raid": "Single runs may use an attempt. Repeat requires a verified Unlimited act.",
            "mansion": "Walks into the circle and checks your difficulty before starting the current room.",
            "area": "Teleport only. This does not launch a match.",
            "stadium": "Repeat checks each floor. Auto Hordes waits for a confirmed unit.",
            "misty": "Auto prefers Night. Day and Night stay on the selected stage.",
            "dungeon": "Set the key limit to 0 to resume only. Each new run uses one key. Choose rooms and reserve units in Dungeon options.",
        }.get(self.mode, "Once stops at results. Choose Repeat to continue between matches.")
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

        if route == "dungeon keys":
            message = "Checks free rewards only. Repeat checks every five minutes."
        elif self.action == "Repeat" and self.mode not in ("area", "portal", "dungeon", "raid", "summer"):
            message = (
                "Runs count completed matches. Infinite has no win target."
                if self.mode == "infinite"
                else "First limit reached ends Repeat. Blank limits are ignored."
            )
            message += " The timer can stop mid-match."
        if (
            self.action == "Repeat"
            and route != "dungeon keys"
            and self.limits.selected_resource
            and self.limits.targets[self.limits.selected_resource].get()
        ):
            if self.limits.selected_resource == "gems":
                message = "Checks the Gem label or icon twice. Three unreadable rewards stop the run."
            elif self.limits.selected_resource == "gold":
                message = "Counts labeled +amounts on results. Three unreadable rewards stop the run."
            elif self.limits.selected_resource in ("chests", "rare_chests"):
                message = "Choose all chests or rare only. The current boss inventory finishes within the key limit."
        if self.action == "Record" and self.mode != "area":
            message = "Records one run in your reports folder. " + message
        self.info.config(text=message)

    def set_plan(self, plan):
        """Show the first event picks and flag custom team settings without exposing syntax."""
        # Show only complete names, even if several long cards were
        # promoted or a different Windows font is in use.
        face = Font(root=self, font=self.card_order["font"])
        picks = ""
        for code in plan.cards[:3]:
            title = CARD_NAMES[code].removeprefix("Enemy ")
            line = f"{picks}   ›   {title}" if picks else f"First picks    {title}"
            if face.measure(line) > 314:
                break
            picks = line
        self.card_order.configure(text=picks)
        self.unit_button.configure(
            text=f"Unit rules ({len(plan.unit_rules)})  ›" if plan.unit_rules else "Unit rules  ›"
        )
        custom = plan.placement or plan.upgrades
        self.plan_button.configure(text="Team order · Custom  ›" if custom else "Team order  ›")
