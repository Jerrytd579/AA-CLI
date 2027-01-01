"""Mode-specific rankings opened directly from Run.

The editor writes to the same active plan as Team. Users can save a
snapshot later in Profiles. Opening a ranking never loads a saved team.
"""

import tkinter as tk
from tkinter import ttk

from aa_cli.config.plan import CARD_NAMES, CARD_ORDER, ROOM_NAMES, ROOM_ORDER
from aa_cli.config.reserves import ELEMENTS
from aa_cli.modes.dungeon.journey import available

from . import theme
from .appearance import button, entry, font, label


class ModeOptions(tk.Frame):
    """Show only the controls for the selected activity in the Run pane."""

    def __init__(self, parent, app):
        """Reserve the full Run page for one ranking at a time."""
        colors = theme.current
        super().__init__(parent, bg=colors.panel)
        self.app = app
        self.heading = label(self, "", 18, colors.text, True)
        self.heading.place(x=0, y=0, width=318, height=31)
        self.section = "rooms"
        self.sections = {}
        for kind, title in (("rooms", "Room order"), ("reserves", "Reserve units")):
            tab = button(self, title, lambda k=kind: self.switch(k), colors.field, colors.muted, 13)
            self.sections[kind] = tab
        self.hint = label(self, "", 13, colors.muted, wraplength=315, justify="left")
        self.info = label(self, "", 12, colors.muted, wraplength=315, justify="left")
        self.info.place(x=0, y=455, width=318, height=44)
        self.rows = tk.Frame(self, bg=colors.panel)

    def switch(self, kind):
        """Summer opens one list. Dungeon offers room order and reserve units."""
        self.section = kind
        summer = kind == "cards"
        self.heading.configure(text="Summer card priority" if summer else "Dungeon options")
        for i, tab in enumerate(self.sections.values()):
            if summer:
                tab.place_forget()
            else:
                tab.place(x=i * 162, y=40, width=156, height=34)
        self.hint.place(x=0, y=36 if summer else 79, width=318, height=49)
        self.rows.place(x=0, y=94 if summer else 132, width=318, height=356 if summer else 318)
        self.feedback("Changes save automatically for the next run.")
        self.draw()

    def ranking(self, y, height):
        """Use one scrollable priority list for both Summer and Dungeon edits."""
        colors = theme.current
        items = tk.Listbox(
            self.rows,
            bg=colors.field,
            fg=colors.text,
            font=font(14),
            borderwidth=0,
            selectbackground=colors.tint,
            selectforeground=colors.accent,
            highlightthickness=0,
            activestyle="none",
            exportselection=False,
        )
        scroll = ttk.Scrollbar(self.rows, command=items.yview)
        items.configure(yscrollcommand=scroll.set)
        # Listbox height is in text rows, place() takes pixels. Round down
        # so the last visible entry is readable on all monitor scales.
        row_height = max(1, items.winfo_reqheight() // int(items.cget("height")))
        height -= height % row_height
        items.place(x=0, y=y, width=300, height=height)
        scroll.place(x=300, y=y, width=18, height=height)
        # Keep keyboard, mouse and scrollbar navigation on the same list.
        items.bind("<Alt-Up>", lambda event: self.key_move(-1))
        items.bind("<Alt-Down>", lambda event: self.key_move(1))
        self.cards = items
        return items

    def draw_ranking(self, order, titles, defaults, *, rooms=False):
        """Share reordering between Summer cards and the longer Dungeon room list."""
        colors = theme.current
        y = 200 if rooms else 317
        items = self.ranking(0, y - 7)
        allowed = available(self.app.shell.live.plan, balance=True) if rooms else order
        for i, code in enumerate(order):
            skipped = code not in allowed
            items.insert("end", f"  {i + 1:2}    {titles[code]}" + ("   ·   Skipped" if skipped else ""))
            if skipped:
                items.itemconfig(i, fg=colors.muted)
            if code == "pearls":
                items.itemconfig(i, fg=colors.good)
        items.select_set(0)
        for x, w, title, fn in [
            (0, 66, "↑ Up", lambda: self.shift(-1)),
            (71, 80, "↓ Down", lambda: self.shift(1)),
            (156, 62, "Top", lambda: self.shift(-999)),
            (223, 95, "Default", lambda: self.apply(defaults)),
        ]:
            button(self.rows, title, fn, colors.tint, colors.accent, 12).place(x=x, y=y, width=w, height=34)
        if rooms:
            for i, (setting, title) in enumerate(
                (
                    ("dungeon-shrines", "Shrine deals"),
                    ("dungeon-curses", "Cursed rooms"),
                    ("dungeon-assisted", "Pause for Shop and Crossroads"),
                )
            ):
                enabled = getattr(self.app.shell.live.plan, setting.replace("-", "_"))
                button(
                    self.rows,
                    f"{title}  {'ON' if enabled else 'OFF'}",
                    lambda k=setting: self.toggle(k),
                    colors.tint,
                    colors.good if enabled else colors.muted,
                    12,
                ).place(x=i % 2 * 161, y=242 + 39 * (i // 2), width=318 if i == 2 else 157, height=35)

    def draw_reserves(self):
        """Edit preferred substitutes, one Collection name and optional element per row."""
        colors = theme.current
        plan = self.app.shell.live.plan
        self.element = ttk.Combobox(
            self.rows, state="readonly", font=font(13), values=["Any", *(e.title() for e in ELEMENTS)]
        )
        self.element.current(0)
        self.element.place(x=0, y=0, width=93, height=30)
        self.reserve_name = entry(self.rows, None)
        self.reserve_name.place(x=98, y=0, width=164, height=30)
        self.reserve_name.bind("<Return>", lambda event: self.add_reserve())
        button(self.rows, "Add", self.add_reserve, colors.tint, colors.accent, 12).place(
            x=267, y=0, width=51, height=30
        )
        items = self.ranking(43, 184)
        for i, reserve in enumerate(plan.reserves, 1):
            items.insert("end", f" {i:2}   {reserve.element.title() or 'Any'}   {reserve.name}")
        if plan.reserves:
            items.selection_set(0)
        for x, width, text, action in (
            (0, 90, "↑ Up", lambda: self.shift(-1)),
            (95, 103, "↓ Down", lambda: self.shift(1)),
            (203, 115, "Remove", lambda: self.shift(None)),
        ):
            button(self.rows, text, action, colors.field, colors.accent, 12).place(
                x=x, y=235, width=width, height=31
            )
        state = "ON" if plan.dungeon_swaps else "OFF"
        button(
            self.rows,
            f"Auto-replace banned units   {state}",
            lambda: self.toggle("dungeon-swaps"),
            colors.tint,
            colors.good if plan.dungeon_swaps else colors.muted,
            13,
        ).place(x=0, y=276, width=318, height=34)

    def toggle(self, setting):
        """Change one Dungeon permission without losing the saved order."""
        enabled = getattr(self.app.shell.live.plan, setting.replace("-", "_"))
        self.apply(["off" if enabled else "on"], setting=setting)

    def add_reserve(self):
        """Append a checked name. Keep an invalid draft visible for correction."""
        element = self.element.get().casefold()
        name = self.reserve_name.get().strip()
        token = name if element == "any" else f"{element}={name}"
        if not name or "=" in name or name.casefold() == "reset":
            return self.feedback("Type a unit name from Collection.", theme.current.error)
        order = [r.token() for r in self.app.shell.live.plan.reserves]
        if self.apply([*order, token]):
            self.select_rank(len(order))

    def select_rank(self, index):
        """Keep the row visible after rebuilding the controls."""
        self.cards.selection_clear(0, "end")
        self.cards.selection_set(index)
        self.cards.see(index)

    def key_move(self, step):
        """Move one rank and keep focus on the rebuilt list."""
        self.shift(step)
        self.cards.focus_set()
        return "break"

    def shift(self, step):
        """Use the selected index in the active room, card or reserve list."""
        if selected := self.cards.curselection():
            self.move(selected[0], step)

    def move(self, i, step):
        """Move a row or remove a reserve. Empty lists restore the random fallback."""
        plan = self.app.shell.live.plan
        if self.section == "reserves":
            order = [r.token() for r in plan.reserves]
        else:
            order = list(getattr(plan, self.section))
        selected = order.pop(i)
        j = max(0, min(len(order), i + (step or 0)))
        if step is not None:
            order.insert(j, selected)
        if self.apply(order or ["reset"]) and order:
            self.select_rank(min(j, len(order) - 1))

    def feedback(self, text, color=None):
        """Report an edit or a validation error on this page."""
        self.info.config(text=text, fg=color or theme.current.muted)

    def draw(self):
        """Replace the current priority rows with the selected section."""
        colors = theme.current
        for child in self.rows.winfo_children():
            child.destroy()
        for k, tab in self.sections.items():
            tab.configure(
                bg=colors.tint if k == self.section else colors.field,
                fg=colors.accent if k == self.section else colors.muted,
            )
        if self.section == "reserves":
            self.hint.config(
                text="Add Collection names in order. Leave this list empty to allow random eligible elements."
            )
            return self.draw_reserves()
        if self.section == "cards":
            self.hint.config(
                text="Choose a card and move it up to prefer it. Below Highest pearl bonus, the order breaks ties."
            )
            return self.draw_ranking(self.app.shell.live.plan.cards, CARD_NAMES, CARD_ORDER)
        self.hint.config(
            text="The first available room wins. Shrine and Cursed Room penalties last for the run."
        )
        self.draw_ranking(self.app.shell.live.plan.rooms, ROOM_NAMES, ROOM_ORDER, rooms=True)

    def apply(self, order, *, setting=None):
        """Validate the new order through Plan.edit and update the active settings."""
        try:
            plan = self.app.shell.live.plan.edit([setting or self.section, *order])
            self.app.save_plan(plan, self.app.saved_names)
            self.draw()
            self.feedback("Saved for the next run. Named profiles stay unchanged.", theme.current.good)
            return True
        except (ValueError, OSError) as exc:
            self.feedback(str(exc), theme.current.error)
            return False
