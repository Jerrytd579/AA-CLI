"""One settings editor for the left column and compact Settings tab.

The slider previews a destination until release. The support editor previews
both rotations before committing them together. The shared plan validator
also serves terminal commands. A running match keeps its original plan.
"""

import tkinter as tk

from aa_cli.config.plan import DEFAULT_LANE_PERCENT, Plan

from . import theme
from .alerts import AlertSettings
from .appearance import button, label
from .support import SupportSettings

MOVEMENT = (
    ("teleport-spawn", "Teleport to Spawn", "Use the map's starting point"),
    ("walk-to-lane", "Walk to target", "Move before placing units"),
    ("click-to-move", "Click to Move", "Fallback for blocked walks"),
)


class TrackSlider(tk.Canvas):
    """Show 0–100% with keyboard steps and an absolute click or drag."""

    def __init__(self, parent, preview, commit):
        """Keep percentage calculations in widget pixels, independent of the game window."""
        super().__init__(
            parent,
            bg=theme.current.panel,
            height=26,
            bd=0,
            highlightthickness=1,
            highlightbackground=theme.current.panel,
            highlightcolor=theme.current.accent,
            takefocus=True,
        )
        self.preview = preview
        self.commit = commit
        self.value = DEFAULT_LANE_PERCENT
        self.enabled = True
        self.bind("<Configure>", lambda event: self.draw())
        self.bind("<Button-1>", self.drag)
        self.bind("<B1-Motion>", self.drag)
        self.bind("<ButtonRelease-1>", self.release)
        for key, delta in (("Left", -1), ("Right", 1)):
            self.bind("<" + key + ">", lambda event, d=delta: self.step(d))

    def draw(self):
        """Size the colored portion to the actual available width after a display change."""
        colors = theme.current
        self.delete("all")
        y = self.winfo_height() // 2
        end = max(11, self.winfo_width() - 10)
        x = 10 + round((end - 10) * self.value / 100)
        color = colors.accent if self.enabled else colors.muted
        self.create_line(10, y, end, y, fill=colors.edge, width=5, capstyle="round")
        self.create_line(10, y, x, y, fill=color, width=5, capstyle="round")
        self.create_oval(x - 7, y - 7, x + 7, y + 7, fill=color, outline=colors.panel, width=2)
        self.config(cursor="hand2" if self.enabled else "", takefocus=self.enabled)

    def drag(self, event):
        """Preview during the drag without writing a file for every pixel."""
        if self.enabled:
            self.focus_set()
            value = round(100 * (event.x - 10) / max(1, self.winfo_width() - 20))
            self.value = max(0, min(100, value))
            self.preview(self.value)
            self.draw()

    def release(self, event):
        """Commit the last position even if the pointer left the track."""
        if self.enabled:
            self.drag(event)
            self.commit(self.value)

    def step(self, delta):
        """Fine tune by a single percentage point with the buttons or arrow keys."""
        if self.enabled:
            self.commit(max(0, min(100, self.value + delta)))


class SettingsPanel(tk.Frame):
    """Edit movement, support timing and appearance without touching hotbar drafts."""

    def __init__(self, parent, commit, select_theme, shell):
        """Build the controls once. Reflow only moves this frame."""
        colors = theme.current
        super().__init__(parent, bg=colors.panel)
        self.commit = commit
        self.plan = Plan()
        self.locked = False
        self.heading = tk.Frame(self, bg=colors.panel)
        label(self.heading, "Settings", 16, colors.text, True).place(x=18, y=0, height=47)
        tk.Frame(self.heading, bg=colors.edge).place(x=0, y=47, relwidth=1, height=1)
        body = self.body = tk.Frame(self, bg=colors.panel)
        label(body, "TRACK TARGET", 12, colors.muted, True).place(x=0, y=0, height=32)
        self.percent = label(body, "", 22, colors.accent, True)
        self.percent.place(relx=1, x=0, y=0, height=32, anchor="ne")
        self.slider = TrackSlider(body, self.preview, self.set_goal)
        self.slider.place(x=32, y=39, relwidth=1, width=-64)
        self.steps = []
        for text, delta in (("−", -1), ("+", 1)):
            control = button(body, text, lambda d=delta: self.slider.step(d), colors.field, colors.text, 17)
            control.place(
                relx=int(delta > 0), y=38, anchor="nw" if delta < 0 else "ne", width=29, height=29
            )
            self.steps.append(control)
        label(body, "Heart", 12, colors.muted).place(x=0, y=72)
        label(body, "Enemy entrance", 12, colors.muted).place(relx=1, y=72, anchor="ne")
        tk.Frame(body, bg=colors.edge).place(y=98, relwidth=1, height=1)
        label(body, "MOVEMENT", 12, colors.muted, True).place(x=0, y=109)
        self.switches = {}
        for i, (key, title, hint) in enumerate(MOVEMENT):
            top = 137 + i * 52
            label(body, title, 15, colors.text, True).place(x=0, y=top)
            label(body, hint, 12, colors.muted).place(x=0, y=top + 22)
            toggle = button(body, "", lambda k=key: self.toggle(k), size=13)
            toggle.place(relx=1, y=top, width=48, height=30, anchor="ne")
            self.switches[key] = toggle
        tk.Frame(body, bg=colors.edge).place(y=294, relwidth=1, height=1)
        self.themes = tk.Frame(body, bg=colors.panel)
        label(self.themes, "THEME", 12, colors.muted, True).place(x=0, y=0)
        self.selected = label(self.themes, "", 12, colors.accent, True)
        self.selected.place(relx=1, y=0, anchor="ne")
        self.choices = {}
        for i, (name, palette) in enumerate(theme.PALETTES.items()):
            # The preview belongs to its own choice, so its two colors stay
            # constant even when every other widget changes color.
            swatch = tk.PhotoImage(master=self, width=19, height=12)
            swatch.put(palette.accent, to=(0, 0, 7, 12))
            swatch.put(palette.good, to=(7, 0, 13, 12))
            control = button(self.themes, name, lambda n=name: select_theme(n), size=13)
            control.swatch = swatch
            control.config(image=swatch, compound="left", highlightthickness=1)
            control.place(
                relx=0.5 * (i % 2), x=4 * (i % 2), y=23 + 36 * (i // 2), relwidth=0.5, width=-4, height=31
            )
            self.choices[name] = control
        self.spa = SupportSettings(body, self)
        self.spa_button = button(body, "SPA curses", self.spa.open, colors.tint, colors.accent, 13)
        self.spa_button.place(x=0, rely=1, y=-94, relwidth=1, height=32)
        self.reset = button(body, "Reset movement", self.defaults, colors.field, colors.text, 13)
        self.reset.place(x=0, rely=1, y=-55, relwidth=0.61, width=-4, height=32)
        self.alerts = AlertSettings(body, shell)
        self.alert_button = button(body, "Alerts", self.alerts.open, size=13)
        self.alert_button.place(relx=0.61, x=4, rely=1, y=-55, relwidth=0.39, width=-4, height=32)
        self.note = label(body, "", 12, colors.muted)
        self.note.config(anchor="center")
        self.note.place(x=0, rely=1, y=-20, relwidth=1, height=20)
        self.load(self.plan)

    def layout(self, side):
        """Use the tab's existing caption and margins on smaller screens."""
        self.themes.place(x=0, y=324 if side else 305, relwidth=1, height=92)
        if side:
            self.heading.place(x=0, y=0, relwidth=1, height=48)
            self.body.place(x=18, y=66, relwidth=1, width=-36, relheight=1, height=-84)
        else:
            self.heading.place_forget()
            self.body.place(x=0, y=0, relwidth=1, width=0, relheight=1, height=0)

    def preview(self, value):
        """Show the exact destination while the slider moves."""
        self.percent.config(text=f"{value}%")

    def set_goal(self, value):
        """Persist only an actual change, using the same validation as plan lane."""
        if not self.locked and self.plan.walk_to_lane and value != self.plan.lane_percent:
            self.commit(self.plan.edit(["lane", str(value)]))

    def toggle(self, key):
        """A switch can be edited only between runs."""
        if not self.locked:
            on = getattr(self.plan, key.replace("-", "_"))
            self.commit(self.plan.edit([key, "off" if on else "on"]))

    def defaults(self):
        """Reset just this section. Keep hotbar choices, room order and card preferences."""
        if not self.locked:
            plan = self.plan.edit(["lane", str(DEFAULT_LANE_PERCENT)])
            for key, _, _ in MOVEMENT:
                plan = plan.edit([key, "on"])
            self.commit(plan)

    def lock(self, active):
        """Prevent changes to a live match and restore preferences when it finishes."""
        self.locked = active
        if active:
            self.alerts.place_forget()
            self.spa.place_forget()
        self.spa_button.configure(state="disabled" if active else "normal")
        self.alert_button.configure(state="disabled" if active else "normal")
        for control in self.choices.values():
            control.config(state="disabled" if active else "normal")
        self.load(self.plan)

    def mark_theme(self, selected):
        """Identify the choice in text so color alone never indicates selection."""
        colors = theme.current
        self.selected.config(text=f"✓  {selected}")
        for name, control in self.choices.items():
            active = selected == name
            control.config(
                bg=colors.tint if active else colors.field,
                fg=colors.accent if active else colors.text,
                highlightbackground=colors.accent if active else colors.field,
                highlightcolor=colors.accent,
            )

    def load(self, plan):
        """Reflect a saved profile, a console edit or a rollback after a failed write."""
        colors = theme.current
        previous = self.plan
        self.plan = plan
        if self.spa.winfo_manager() and (plan.commander_spa, plan.windsong_spa) != (
            previous.commander_spa,
            previous.windsong_spa,
        ):
            self.spa.fill(plan)
        self.spa_button.configure(
            text=f"SPA curses   {plan.commander_spa.signed}% / {plan.windsong_spa.signed}%"
        )
        self.preview(plan.lane_percent)
        self.slider.value = plan.lane_percent
        self.slider.enabled = not self.locked and plan.walk_to_lane
        self.slider.draw()
        self.percent.config(fg=colors.accent if plan.walk_to_lane else colors.muted)
        for control in self.steps:
            control.config(state="normal" if self.slider.enabled else "disabled")
        for key, control in self.switches.items():
            on = getattr(plan, key.replace("-", "_"))
            enabled = not self.locked and (key != "click-to-move" or plan.walk_to_lane)
            control.config(
                text="On" if on else "Off",
                fg=colors.good if on else colors.muted,
                bg=colors.tint if on else colors.field,
                state="normal" if enabled else "disabled",
            )
        self.reset.config(state="disabled" if self.locked else "normal")
        self.note.config(text="Stop the run to edit" if self.locked else "Saved automatically")
