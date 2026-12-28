"""Edit per-card placement and upgrade choices inside the Priority tab."""

import tkinter as tk
from tkinter import ttk

from aa_cli.config.unit_rules import TERRAINS, find_rule
from aa_cli.gameplay.roster import PRINTED_UNITS
from aa_cli.gameplay.squad import KNOWN_TERRAIN

from . import theme
from .appearance import button, entry, font, label


class UnitEditor(tk.Frame):
    """Use hotbar names as suggestions. This editor cannot equip units or rename a slot."""

    def __init__(self, editor):
        colors = theme.current
        super().__init__(editor, bg=colors.panel)
        self.editor = editor
        label(self, "UNIT NAME", 12, colors.accent, True).place(x=0, y=3)
        self.count = label(self, "", 12, colors.muted)
        self.count.configure(anchor="e")
        self.count.place(x=141, y=3, width=177)
        self.name = ttk.Combobox(self, font=font(14), height=9)
        self.name.place(x=0, y=27, width=318, height=33)
        self.name.bind("<<ComboboxSelected>>", self.select)
        self.name.bind("<Return>", self.select)
        label(
            self,
            "Choose a saved or recently detected card, or type its full hotbar name and press Enter.",
            12,
            colors.muted,
            wraplength=311,
            justify="left",
        ).place(x=0, y=65, width=318, height=41)
        self.terrain = ttk.Combobox(
            self, font=font(13), state="readonly", values=[v.title() for v in TERRAINS]
        )
        self.cap = tk.StringVar(self)
        self.place_rank = ttk.Combobox(
            self, font=font(13), state="readonly", values=["Default", *range(1, 7)]
        )
        self.upgrade_rank = ttk.Combobox(
            self, font=font(13), state="readonly", values=["Default", *range(1, 7)]
        )
        for i, (name, control) in enumerate(
            (
                ("Starting terrain", self.terrain),
                ("Copy limit   ·   1–99", entry(self, self.cap)),
                ("Placement rank", self.place_rank),
                ("Upgrade rank", self.upgrade_rank),
            )
        ):
            y = 114 + 41 * i
            label(self, name, 13, colors.text, True).place(x=0, y=y, width=167, height=31)
            control.place(x=177, y=y, width=141, height=31)
        label(
            self,
            "Rank 1 goes first. Economy and support groups still apply. A blank limit keeps the slot and game limits.",
            12,
            colors.muted,
            wraplength=311,
            justify="left",
        ).place(x=0, y=279, width=318, height=61)
        self.status = label(self, "", 13, wraplength=311, justify="left")
        self.status.place(x=0, y=342, width=318, height=54)
        self.remove = button(self, "Remove rule", lambda: self.save(remove=True), size=13)
        self.remove.place(x=0, y=409, width=125, height=35)
        button(self, "Save unit rule", self.save, colors.tint, colors.accent).place(
            x=133, y=409, width=185, height=35
        )

    def open(self):
        """Commit pending slot edits before showing rules from that same plan."""
        if not self.editor.apply():
            return
        colors = theme.current
        self.place(x=0, y=45, width=318, height=455)
        self.tkraise()
        for tab in self.editor.modes:
            tab.configure(bg=colors.field, fg=colors.muted)
        self.editor.unit_tab.configure(bg=colors.tint, fg=colors.accent)
        rules = self.editor.previous.unit_rules
        names = [r.name for r in rules]
        names.extend(self.editor.suggestions.values())
        known = set(PRINTED_UNITS.values()) | {n.title() for n in KNOWN_TERRAIN}
        names.extend(sorted(known))
        self.name.configure(values=list(dict.fromkeys(names)))
        self.count.configure(text=f"{len(rules)} saved rules")
        if not self.name.get() and names:
            self.name.current(0)
        self.select()

    def select(self, event=None):
        """Load the exact selected rule or a clean set of fields for a new name."""
        rule = find_rule(self.editor.previous.unit_rules, self.name.get())
        self.terrain.current(TERRAINS.index(rule.terrain) if rule else 0)
        self.cap.set(str(rule.cap) if rule and rule.cap else "")
        self.place_rank.current((rule.place or 0) if rule else 0)
        self.upgrade_rank.current((rule.upgrade or 0) if rule else 0)
        self.remove.configure(state="normal" if rule else "disabled")
        self.status.configure(
            text="Editing " + rule.name if rule else "New rule. Other units keep their current settings.",
            fg=theme.current.muted,
        )

    def save(self, remove=False):
        """Write through the shared plan parser, leaving unsaved fields visible on error."""
        name = self.name.get().strip()
        tokens = ["unit", "remove", name] if remove else ["unit", name]
        if not remove:
            if self.terrain.current() > 0:
                tokens.extend(["--terrain", self.terrain.get().lower()])
            for flag, value in (
                ("--cap", self.cap.get().strip()),
                ("--place", self.place_rank.current()),
                ("--upgrade", self.upgrade_rank.current()),
            ):
                if value:
                    tokens.extend([flag, str(value)])
        try:
            plan = self.editor.previous.edit(tokens)
            self.editor.commit(plan, [label.get() for label in self.editor.labels.values()])
        except (ValueError, OSError) as exc:
            self.status.configure(text=str(exc), fg=theme.current.error)
            return
        self.open()
        self.status.configure(text=("Removed " if remove else "Saved ") + name, fg=theme.current.good)
