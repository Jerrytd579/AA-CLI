"""A six-row editor for the running Shell's immutable hotbar plan."""

import tkinter as tk

from aa_cli.config.plan import Plan

from .appearance import BG, EDGE, FIELD, LILAC, MINT, MUTED, PANEL, RED, TEXT, TINT, button, entry, label
from .model import SLOTS, Order


class PriorityEditor(tk.Frame):
    """Edit a draft of the six hotbar slots without changing a running session."""

    def __init__(self, parent, commit):
        """Connect row labels and copy limits to the unsaved-change indicator."""
        super().__init__(parent, bg=PANEL)
        self.commit = commit
        self.placing = False
        self.dirty = False
        self.drag = None
        self.suggestions = {}
        self.labels = {s: tk.StringVar(self) for s in SLOTS}
        self.caps = {s: tk.StringVar(self) for s in SLOTS}
        self.modes = []
        for i, name in enumerate(("Upgrade", "Placement")):
            b = button(self, name, lambda x=i: self.switch(bool(x)))
            b.place(x=i * 160, y=4, width=158, height=33)
            self.modes.append(b)
        self.explanation = label(self, "", 13, MUTED, wraplength=316, justify="left")
        self.explanation.place(x=0, y=41, width=320, height=43)
        self.rows = tk.Frame(self, bg=PANEL)
        self.rows.place(x=0, y=92, width=318, height=270)
        self.focus_button = button(self, "", self.toggle_focus)
        self.rules = {
            "economy_first": (
                "Max CEO and Bulby first",
                button(self, "", lambda: self.toggle_rule("economy_first"), size=13),
            ),
            "supports_last": (
                "Commander and Windsong last",
                button(self, "", lambda: self.toggle_rule("supports_last"), size=13),
            ),
        }
        self.note = label(self, "", 13, MUTED, wraplength=318, justify="left")
        self.note.place(x=0, y=402, width=318, height=47)
        self.reset = button(self, "Reset order", self.defaults, FIELD, MUTED)
        self.reset.place(x=0, y=459, width=120, height=35)
        self.save = button(self, "Save priorities", self.apply, TINT, LILAC)
        self.save.place(x=128, y=459, width=190, height=35)
        for s in SLOTS:
            self.labels[s].trace_add("write", lambda *_: self.change())
            self.caps[s].trace_add("write", lambda *_: self.change(place=True))

    def load(self, plan, labels):
        """Set the last applied plan and label values as the editing baseline."""
        self.previous = plan
        for s in SLOTS:
            self.labels[s].set(labels[s - 1])
        self.rebuild(plan)
        self.dirty = False
        self.save.config(text="Save priorities")

    def change(self, place=False):
        """Mark the draft as modified, distinguishing manual placement preferences."""
        if place and hasattr(self, "order"):
            self.order.custom_place = True
        self.dirty = True
        self.save.config(text="Save changes")

    def suggest(self, units):
        """Show recognized names as hints without overwriting user-entered labels."""
        # Use the last identified names only as hints. Never feed an alias
        # into the game's placement, ability or income classifiers.
        self.suggestions = {s: u.name for s, u in list(units.items()) if u.name}
        self.render()

    def rebuild(self, plan):
        """Expand an immutable plan into the current editable row order."""
        self.order = Order.from_plan(plan)
        for s in SLOTS:
            self.caps[s].set(self.order.caps[s])
        self.order.custom_place = bool(plan.placement)
        self.switch(self.placing)

    def defaults(self):
        """Restore default choices in the draft until Apply is pressed."""
        self.rebuild(Plan())
        self.change()

    def switch(self, placing):
        """Choose whether rows control placement or upgrading."""
        self.placing = placing
        for i, b in enumerate(self.modes):
            b.config(bg=TINT if i == placing else FIELD, fg=LILAC if i == placing else MUTED)
        self.explanation.config(
            fg=MUTED,
            text=(
                "Drag the grip to set placement order. Untick a slot to skip it. Blank cap uses the game limit."
                if placing
                else "Drag the grip or use the arrows. Top goes first within each group. Type a name to label a slot."
            ),
        )
        if placing:
            self.focus_button.place_forget()
            for _, control in self.rules.values():
                control.place_forget()
            self.note.place(x=0, width=318, y=368, height=76)
            self.note.config(
                text="Caps are 1–99. Keep at least four copies for Commander and Windsong rotations. Names are reminders only.",
                fg=MUTED,
            )
        else:
            self.note.place_forget()
            self.focus_button.place(x=0, y=363, width=318, height=29)
            for i, (_, control) in enumerate(self.rules.values()):
                control.place(x=0, y=394 + 31 * i, width=318, height=29)
        self.render()

    def toggle_rule(self, rule):
        """Flip a priority preference in the draft and redraw."""
        setattr(self.order, rule, not getattr(self.order, rule))
        self.change()
        self.render()

    def render(self):
        """Draw one row per slot in priority order while keeping its actual slot number."""
        for child in self.rows.winfo_children():
            child.destroy()
        order = self.order
        self.focus_button.config(
            text="✓  Focus one tower until Max or stalled"
            if order.focus
            else "○  Cycle through the order each pass",
            fg=MINT if order.focus else TEXT,
        )
        for rule, (title, control) in self.rules.items():
            active = getattr(order, rule)
            control.config(
                text=title + ("   ·   ON" if active else "   ·   OFF"),
                fg=MINT if active else MUTED,
                bg=TINT if active else FIELD,
            )
        self.items = []
        self.names = {}
        for i, s in enumerate(order.placement if self.placing else order.upgrades):
            row = tk.Frame(self.rows, bg=FIELD)
            row.place(x=0, y=i * 45, height=40, width=318)
            self.items.append(row)
            handle = tk.Canvas(row, bg=FIELD, bd=0, highlightthickness=0, cursor="fleur")
            handle.place(x=0, y=0, width=23, height=40)
            for x in (9, 14):
                for y in (14, 20, 26):
                    handle.create_oval(x - 1, y - 1, x + 1, y + 1, outline="", fill=MUTED)
            handle.bind("<Button-1>", lambda event, s=s: self.begin(s))
            handle.bind("<B1-Motion>", self.hover)
            handle.bind("<ButtonRelease-1>", self.drop)
            active = s in order.enabled
            if self.placing:
                button(
                    row,
                    ("✓ " if active else "○ ") + str(s),
                    lambda s=s: self.toggle_slot(s),
                    TINT if active else BG,
                    LILAC if active else MUTED,
                ).place(x=24, y=5, width=43, height=30)
            else:
                badge = label(row, str(s), 15, LILAC if active else MUTED, True)
                badge.config(anchor="center", bg=TINT if active else BG)
                badge.place(x=25, y=6, width=29, height=28)
            x = 72 if self.placing else 61
            name = entry(row, self.labels[s])
            name.config(highlightbackground=FIELD, fg=TEXT if active else MUTED)
            name.place(x=x, y=4, width=105 if self.placing else 176, height=31)
            self.names[s] = name
            if not self.labels[s].get():
                hint = label(row, self.suggestions.get(s, f"Slot {s}") if active else "Skipped", 14, MUTED)
                hint.config(cursor="xterm")
                hint.place(x=x + 4, y=7, width=93 if self.placing else 162, height=26)
                hint.bind("<Button-1>", lambda e, n=name: n.focus_set())
                name.bind("<FocusIn>", lambda e, h=hint: h.place_forget())
                name.bind(
                    "<FocusOut>",
                    lambda e, h=hint, s=s, x=x: (
                        h.place(x=x + 4, y=7, width=93 if self.placing else 162, height=26)
                        if not self.labels[s].get()
                        else None
                    ),
                )
            if self.placing:
                label(row, "Cap", 12, MUTED).place(x=181, y=10)
                cap = entry(row, self.caps[s], justify="center")
                cap.place(x=205, y=6, width=36, height=28)
                if not active:
                    cap.config(state="disabled", disabledbackground=BG)
            for direction, text in ((-1, "↑"), (1, "↓")):
                b = button(row, text, lambda s=s, n=i + direction: self.move(s, n), FIELD, TEXT, 18)
                b.place(x=247 if direction < 0 else 281, y=3, width=34, height=34)
                if not 0 <= i + direction < 6:
                    b.config(state="disabled", disabledforeground=EDGE)

    def begin(self, slot):
        """Remember the selected slot across drag events."""
        self.drag = slot

    def index(self, event):
        """Convert a desktop mouse height into a bounded destination row."""
        return max(0, min(5, (event.y_root - self.rows.winfo_rooty()) // 45))

    def hover(self, event):
        """Highlight the destination row without changing the order yet."""
        if self.drag:
            for i, row in enumerate(self.items):
                row.config(bg=LILAC if i == self.index(event) else FIELD)

    def drop(self, event):
        """Complete a drag using the original slot and the final pointer location."""
        if self.drag:
            slot, self.drag = self.drag, None
            self.move(slot, self.index(event))

    def move(self, slot, index):
        """Update the draft order and refresh the displayed rows."""
        self.order.move(self.placing, slot, index)
        self.change()
        self.render()

    def toggle_slot(self, s):
        """Include or exclude one hotbar entry from manual placement."""
        self.order.enabled.symmetric_difference_update({s})
        self.change(place=True)
        self.render()

    def toggle_focus(self):
        """Choose between following one damage tower and cycling through copies."""
        self.order.focus = not self.order.focus
        self.change()
        self.render()

    def apply(self):
        """Validate and commit the draft, keeping edits available if saving fails."""
        if not self.dirty:
            return True
        try:
            self.order.caps = {s: self.caps[s].get() for s in SLOTS}
            labels = [self.labels[s].get().strip() for s in SLOTS]
            if any(len(name) > 40 for name in labels):
                raise ValueError("Use up to 40 characters per slot name.")
            plan = self.order.plan(self.previous)
            self.commit(plan, labels)
        except (ValueError, OSError) as exc:
            (self.note if self.placing else self.explanation).config(text=str(exc), fg=RED)
            return False
        self.load(plan, labels)
        self.save.config(text="✓  Saved")
        return True
