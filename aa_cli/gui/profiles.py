"""Named snapshots of team priorities and the Dungeon room order."""

import tkinter as tk
from tkinter import messagebox, ttk

from aa_cli.config.plan import CARD_NAMES, CARD_ORDER, ROOM_ORDER
from aa_cli.config.profiles import PROFILE_FILE, profiles, save_profile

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
        for i, (kind, title) in enumerate((("rooms", "Dungeon rooms"), ("cards", "Summer cards"))):
            tab = button(self, title, lambda k=kind: self.switch(k), colors.field, colors.muted, 13)
            tab.place(x=i * 162, y=165, width=156, height=32)
            self.sections[kind] = tab
        self.hint = label(self, "", 12, colors.muted, wraplength=315, justify="left")
        self.hint.place(x=0, y=201, width=318, height=39)
        self.rows = tk.Frame(self, bg=colors.panel)
        self.rows.place(x=0, y=245, width=318, height=253)

    def switch(self, kind):
        """Choose whether to edit dungeon room or Summer card order."""
        self.section = kind
        self.draw()

    def draw_cards(self):
        """Show the ordered list of card categories, including the pearl divider."""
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
        items.place(x=0, y=0, width=300, height=207)
        scroll.place(x=300, y=0, width=18, height=207)
        self.cards = items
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

    def shift(self, step):
        """Move the selected card and scroll the list to keep it visible."""
        if not self.cards.curselection():
            return
        i = self.cards.curselection()[0]
        order = list(self.app.shell.live.plan.cards)
        j = max(0, min(len(order) - 1, i + step))
        order.insert(j, order.pop(i))
        self.apply(order)
        self.cards.selection_clear(0, "end")
        self.cards.selection_set(j)
        self.cards.see(j)

    def feedback(self, text, color=None):
        """Show the outcome of a profile operation in this editor."""
        self.info.config(text=text, fg=color or theme.current.muted)

    def refresh(self):
        """Reload team names from the active data directory."""
        try:
            self.name.configure(values=sorted(profiles(self.path), key=str.casefold))
            self.feedback(
                "Save a team with labels, placement, upgrades, movement, rooms and Summer cards. Select a name to load."
            )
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

    def apply(self, order):
        """Validate the new order through Plan.edit and update the active settings."""
        try:
            plan = self.app.shell.live.plan.edit([self.section, *order])
            labels = self.labels()
            self.app.save_plan(plan, labels)
            self.draw()
            self.feedback("Active order updated. Save as to update a named profile.", theme.current.good)
        except (ValueError, OSError) as exc:
            self.feedback(str(exc), theme.current.error)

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
