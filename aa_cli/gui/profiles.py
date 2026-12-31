"""Named snapshots of team priorities and the Dungeon room order."""

import tkinter as tk
from tkinter import messagebox, ttk

from aa_cli.config.plan import CARD_NAMES, CARD_ORDER, ROOM_ORDER
from aa_cli.config.profiles import PROFILE_FILE, profiles, save_profile
from aa_cli.config.reserves import ELEMENTS

from . import theme
from .appearance import button, font, label
from .model import SLOTS


class Profiles(tk.Frame):
    """Manage named teams and the active dungeon and event priority lists."""

    def __init__(self, parent, app):
        """Build the saved profile controls and a shared area for priority rows."""
        colors = theme.current
        super().__init__(parent, bg=colors.panel)
        self.app = app
        self.path = app.file.with_name(PROFILE_FILE)
        label(self, "Team profiles", 16, colors.text, True).place(x=0, y=4)
        self.name = ttk.Combobox(self, font=font(14), height=8)
        self.name.place(x=0, y=35, width=318, height=34)
        button(self, "Load", self.load, colors.field, colors.accent).place(x=0, y=76, width=154, height=33)
        button(self, "Save as", self.save, colors.tint, colors.accent).place(
            x=164, y=76, width=154, height=33
        )
        self.info = label(self, "", 13, colors.muted, wraplength=314, justify="left")
        self.info.place(x=0, y=112, width=318, height=50)
        self.reset_rooms = button(
            self, "Reset order", lambda: self.apply(ROOM_ORDER), colors.field, colors.muted, 12
        )
        self.section = "rooms"
        self.sections = {}
        sections = (("rooms", "Rooms"), ("reserves", "Reserves"), ("cards", "Summer cards"))
        for i, (kind, title) in enumerate(sections):
            tab = button(self, title, lambda k=kind: self.switch(k), colors.field, colors.muted, 13)
            tab.place(x=i * 108, y=165, width=102, height=32)
            self.sections[kind] = tab
        self.hint = label(self, "", 12, colors.muted, wraplength=315, justify="left")
        self.hint.place(x=0, y=201, width=318, height=39)
        self.rows = tk.Frame(self, bg=colors.panel)
        self.rows.place(x=0, y=245, width=318, height=253)

    def switch(self, kind):
        """Switch between room, reserve unit and Summer card preferences."""
        self.section = kind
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
        items.place(x=0, y=y, width=300, height=height)
        scroll.place(x=300, y=y, width=18, height=height)
        self.cards = items
        return items

    def draw_cards(self):
        """Show the ordered list of card categories, including the pearl divider."""
        colors = theme.current
        items = self.ranking(0, 207)
        for i, code in enumerate(self.app.shell.live.plan.cards):
            items.insert("end", f"  {i + 1:2}    {CARD_NAMES[code]}")
            if code == "pearls":
                items.itemconfig(i, fg=colors.good)
        items.select_set(0)
        for x, w, title, fn in [
            (0, 66, "↑ Up", lambda: self.shift(-1)),
            (71, 80, "↓ Down", lambda: self.shift(1)),
            (156, 62, "Top", lambda: self.shift(-999)),
            (223, 95, "Default", lambda: self.apply(CARD_ORDER)),
        ]:
            button(self.rows, title, fn, colors.tint, colors.accent, 12).place(
                x=x, y=214, width=w, height=34
            )

    def draw_reserves(self):
        """Edit preferred substitutes, one Collection name and optional element per row."""
        colors = theme.current
        plan = self.app.shell.live.plan
        self.element = ttk.Combobox(
            self.rows, state="readonly", font=font(13), values=["Any", *(e.title() for e in ELEMENTS)]
        )
        self.element.current(0)
        self.element.place(x=0, y=0, width=93, height=30)
        self.reserve_name = ttk.Entry(self.rows, font=font(13))
        self.reserve_name.place(x=98, y=0, width=164, height=30)
        self.reserve_name.bind("<Return>", lambda event: self.add_reserve())
        button(self.rows, "Add", self.add_reserve, colors.tint, colors.accent, 12).place(
            x=267, y=0, width=51, height=30
        )
        items = self.ranking(36, 135)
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
                x=x, y=177, width=width, height=31
            )
        state = "ON" if plan.dungeon_swaps else "OFF"
        button(
            self.rows,
            f"Auto-replace banned units   {state}",
            self.toggle_swaps,
            colors.tint,
            colors.good if plan.dungeon_swaps else colors.muted,
            13,
        ).place(x=0, y=214, width=318, height=34)

    def toggle_swaps(self):
        """Disable team changes without losing a saved ranking."""
        enabled = self.app.shell.live.plan.dungeon_swaps
        self.apply(["off" if enabled else "on"], setting="dungeon-swaps")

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

    def shift(self, step):
        """Move a row or remove a reserve. Empty lists restore the random fallback."""
        if not self.cards.curselection():
            return
        i = self.cards.curselection()[0]
        plan = self.app.shell.live.plan
        order = list(plan.cards) if self.section == "cards" else [r.token() for r in plan.reserves]
        selected = order.pop(i)
        j = max(0, min(len(order), i + (step or 0)))
        if step is not None:
            order.insert(j, selected)
        if self.apply(order or ["reset"]) and order:
            self.select_rank(min(j, len(order) - 1))

    def feedback(self, text, color=None):
        """Show the outcome of a profile operation in this editor."""
        self.info.config(text=text, fg=color or theme.current.muted)

    def refresh(self):
        """Reload team names from the active data directory."""
        try:
            self.name.configure(values=sorted(profiles(self.path), key=str.casefold))
            self.feedback("Profiles save your team, movement, Dungeon rooms, reserves and Summer cards.")
        except (ValueError, OSError) as exc:
            self.feedback(str(exc), theme.current.error)
        self.draw()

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
            self.reset_rooms.place_forget()
            self.hint.config(
                text="Dungeon • Add unit names in priority order. Empty slots use random allowed elements."
            )
            return self.draw_reserves()
        if self.section == "cards":
            self.reset_rooms.place_forget()
            self.hint.config(
                text="Cards above Highest pearl bonus take priority. Cards below it break ties."
            )
            return self.draw_cards()
        self.hint.config(text="First choice at the top.")
        self.reset_rooms.place(x=214, y=205, width=104, height=30)
        self.reset_rooms.lift()
        order = self.app.shell.live.plan.rooms
        for i, item in enumerate(order):
            row = tk.Frame(self.rows, bg=colors.field)
            row.place(x=0, y=42 * i, width=318, height=39)
            label(row, str(i + 1), 13, colors.accent, True).place(x=12, y=9)
            title = "Rare chest" if item == "rarechest" else item.title()
            label(row, title, 14, colors.text, True).place(x=43, y=8)
            for step, x, arrow in ((-1, 228, "↑"), (1, 273, "↓")):
                if 0 <= i + step < len(order):
                    button(
                        row, arrow, lambda n=i, d=step: self.move(n, d), colors.tint, colors.accent, 17
                    ).place(x=x, y=3, width=41, height=33)

    def move(self, i, step):
        """Swap adjacent room choices and apply the new ordering."""
        order = list(self.app.shell.live.plan.rooms)
        order[i], order[i + step] = order[i + step], order[i]
        self.apply(order)

    def labels(self):
        """Read the six editable names in slot order."""
        return [self.app.priority.labels[s].get() for s in SLOTS]

    def apply(self, order, *, setting=None):
        """Validate the new order through Plan.edit and update the active settings."""
        try:
            plan = self.app.shell.live.plan.edit([setting or self.section, *order])
            labels = self.labels()
            self.app.save_plan(plan, labels)
            self.draw()
            self.feedback("Active order updated. Save as to update a named profile.", theme.current.good)
            return True
        except (ValueError, OSError) as exc:
            self.feedback(str(exc), theme.current.error)
            return False

    def load(self):
        """Apply a named team without changing the stage or key budget."""
        try:
            plan, names = profiles(self.path)[self.name.get().strip()]
            self.app.save_plan(plan, names)
            # Loading a named team replaces the active plan, even when its
            # percentages equal the previous saved values. Retire an older
            # draft so that Start cannot silently overwrite the loaded team.
            self.app.settings.spa.place_forget()
            self.draw()
            self.feedback("Loaded team priorities. Stage and key limit unchanged.", theme.current.good)
        except KeyError:
            self.feedback("Select an existing profile first.", theme.current.error)
        except (ValueError, OSError) as exc:
            self.feedback(str(exc), theme.current.error)

    def save(self):
        """Save a named copy and handle collisions with existing profile names."""
        if not self.app.settings.spa.save():
            return
        args = (self.path, self.name.get(), self.app.shell.live.plan, self.labels())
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
            self.refresh()
            self.feedback(f"Saved {saved}.", theme.current.good)
        except (ValueError, OSError) as exc:
            self.feedback(str(exc), theme.current.error)
