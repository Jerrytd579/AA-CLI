"""One settings editor for the left column and compact Settings tab.

The slider previews the destination locally. Releasing it commits one new
Plan through the same validation and file writer as the terminal commands.
A run already in progress retains the plan it received at launch.
"""

import tkinter as tk

from aa_cli.config.plan import DEFAULT_LANE_PERCENT, Plan

from .appearance import EDGE, FIELD, LILAC, MINT, MUTED, PANEL, TEXT, TINT, button, label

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
            bg=PANEL,
            height=26,
            bd=0,
            highlightthickness=1,
            highlightbackground=PANEL,
            highlightcolor=LILAC,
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
        self.delete("all")
        y = self.winfo_height() // 2
        end = max(11, self.winfo_width() - 10)
        x = 10 + round((end - 10) * self.value / 100)
        color = LILAC if self.enabled else MUTED
        self.create_line(10, y, end, y, fill=EDGE, width=5, capstyle="round")
        self.create_line(10, y, x, y, fill=color, width=5, capstyle="round")
        self.create_oval(x - 7, y - 7, x + 7, y + 7, fill=color, outline=PANEL, width=2)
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
    """Edit movement choices without changing the priority editor's draft."""

    def __init__(self, parent, commit):
        """Build the controls once. Reflow only moves this frame."""
        super().__init__(parent, bg=PANEL)
        self.commit = commit
        self.plan = Plan()
        self.locked = False
        self.heading = tk.Frame(self, bg=PANEL)
        label(self.heading, "Settings", 16, TEXT, True).place(x=18, y=0, height=47)
        tk.Frame(self.heading, bg=EDGE).place(x=0, y=47, relwidth=1, height=1)
        body = self.body = tk.Frame(self, bg=PANEL)
        label(body, "TRACK TARGET", 12, MUTED, True).place(x=0, y=0, height=32)
        self.percent = label(body, "", 22, LILAC, True)
        self.percent.place(relx=1, x=0, y=0, height=32, anchor="ne")
        self.slider = TrackSlider(body, self.preview, self.set_goal)
        self.slider.place(x=32, y=39, relwidth=1, width=-64)
        self.steps = []
        for text, delta in (("−", -1), ("+", 1)):
            control = button(body, text, lambda d=delta: self.slider.step(d), FIELD, TEXT, 17)
            control.place(
                relx=int(delta > 0), y=38, anchor="nw" if delta < 0 else "ne", width=29, height=29
            )
            self.steps.append(control)
        label(body, "Heart", 12, MUTED).place(x=0, y=72)
        label(body, "Enemy entrance", 12, MUTED).place(relx=1, y=72, anchor="ne")
        tk.Frame(body, bg=EDGE).place(y=106, relwidth=1, height=1)
        label(body, "MOVEMENT", 12, MUTED, True).place(x=0, y=122)
        self.switches = {}
        for i, (key, title, hint) in enumerate(MOVEMENT):
            top = 151 + i * 59
            label(body, title, 15, TEXT, True).place(x=0, y=top)
            label(body, hint, 12, MUTED).place(x=0, y=top + 22)
            toggle = button(body, "", lambda k=key: self.toggle(k), size=13)
            toggle.place(relx=1, y=top, width=48, height=30, anchor="ne")
            self.switches[key] = toggle
        tk.Frame(body, bg=EDGE).place(y=331, relwidth=1, height=1)
        self.reset = button(body, "Reset movement", self.defaults, FIELD, TEXT, 13)
        self.reset.place(x=0, rely=1, y=-55, relwidth=1, height=32)
        self.note = label(body, "", 12, MUTED)
        self.note.config(anchor="center")
        self.note.place(x=0, rely=1, y=-20, relwidth=1, height=20)
        self.load(self.plan)

    def layout(self, side):
        """Use the tab's existing caption and margins on smaller screens."""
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
        self.load(self.plan)

    def load(self, plan):
        """Reflect a saved profile, a console edit or a rollback after a failed write."""
        self.plan = plan
        self.preview(plan.lane_percent)
        self.slider.value = plan.lane_percent
        self.slider.enabled = not self.locked and plan.walk_to_lane
        self.slider.draw()
        self.percent.config(fg=LILAC if plan.walk_to_lane else MUTED)
        for control in self.steps:
            control.config(state="normal" if self.slider.enabled else "disabled")
        for key, control in self.switches.items():
            on = getattr(plan, key.replace("-", "_"))
            enabled = not self.locked and (key != "click-to-move" or plan.walk_to_lane)
            control.config(
                text="On" if on else "Off",
                fg=MINT if on else MUTED,
                bg=TINT if on else FIELD,
                state="normal" if enabled else "disabled",
            )
        self.reset.config(state="disabled" if self.locked else "normal")
        self.note.config(text="Stop the run to edit" if self.locked else "Saved automatically")
