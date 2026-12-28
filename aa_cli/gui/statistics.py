"""A compact, local session dashboard inside the companion's Console tab."""

import tkinter as tk
from tkinter import ttk

from aa_cli.storage.statistics import PERIODS, duration, report

from . import theme
from .appearance import button, font, label


class StatsPanel(tk.Frame):
    """Read on open or period change. Changing the level only selects an in-memory group."""

    def __init__(self, parent, root):
        colors = theme.current
        super().__init__(parent, bg=colors.panel)
        self.directory = root
        self.summary = None
        label(self, "Farming stats", 17, colors.text, True).place(x=0, y=6)
        button(self, "Close", self.place_forget, size=12).place(x=251, y=3, width=67, height=29)
        self.period = ttk.Combobox(self, font=font(12), values=list(PERIODS.values()), state="readonly")
        self.period.current(list(PERIODS).index("all"))
        self.period.place(x=0, y=44, width=113, height=32)
        self.period.bind("<<ComboboxSelected>>", self.refresh)
        self.level = ttk.Combobox(self, font=font(12), state="readonly", height=11)
        self.level.place(x=120, y=44, width=198, height=32)
        self.level.bind("<<ComboboxSelected>>", self.draw)
        self.chips = []
        for i, (title, ink) in enumerate(
            (
                ("Results", colors.text),
                ("Wins", colors.good),
                ("Losses", colors.error),
                ("Unknown", colors.muted),
            )
        ):
            chip = tk.Frame(self, bg=colors.field)
            chip.place(x=81 * i, y=89, width=75, height=63)
            value = label(chip, "0", 20, ink, True)
            value.place(x=8, y=3)
            label(chip, title, 12, colors.muted).place(x=8, y=35)
            self.chips.append(value)
        self.rate = label(self, "", 13, colors.text, True)
        self.rate.place(x=0, y=164, width=318)
        self.bar = tk.Canvas(self, bg=colors.panel, bd=0, highlightthickness=0)
        self.bar.place(x=0, y=195, width=318, height=13)
        self.trend = label(self, "", 12, colors.muted)
        self.trend.place(x=0, y=215, width=318)
        self.metrics = []
        for i in range(7):
            y = 240 + 23 * i
            title = label(self, "", 13, colors.muted)
            title.place(x=0, y=y, width=179)
            value = label(self, "", 13, colors.text, True)
            value.configure(anchor="e")
            value.place(x=181, y=y, width=137)
            self.metrics.append((title, value))
        self.export = button(self, "Export all levels to CSV", self.save, colors.tint, colors.accent, 13)
        self.export.place(x=0, y=406, width=318, height=33)
        self.status = label(self, "", 12, colors.muted, wraplength=313, justify="left")
        self.status.place(x=0, y=444, width=318, height=55)

    def open(self):
        """Display the newest local summaries without modifying any command or game state."""
        self.place(x=0, y=0, width=318, height=500)
        self.tkraise()
        self.focus_set()
        self.refresh()

    def refresh(self, event=None):
        """Read the chosen calendar period once and keep a valid destination selected."""
        period = list(PERIODS)[self.period.current()]
        previous = self.level.get()
        try:
            self.summary = report(self.directory, period)
        except OSError as exc:
            self.summary = None
            self.status.configure(text=str(exc), fg=theme.current.error)
            self.export.configure(state="disabled")
            self.level.configure(values=[])
            self.level.set("")
            self.draw()
            return
        names = ["All levels", *self.summary.names]
        self.level.configure(values=names)
        self.level.current(names.index(previous) if previous in names else 0)
        self.export.configure(state="normal" if self.summary.levels else "disabled")
        self.draw()

    def draw(self, event=None):
        """Render at most twenty recent results. The bar follows the colors of the counters."""
        if not self.summary:
            for chip in self.chips:
                chip.configure(text="—")
            for name, value in self.metrics:
                name.configure(text="")
                value.configure(text="")
            self.rate.configure(text="History unavailable")
            self.trend.configure(text="")
            self.bar.delete("all")
            return
        total = self.summary.levels.get(self.level.get(), self.summary.total)
        for chip, count in zip(self.chips, (total.completed, total.wins, total.defeats, total.unknown)):
            chip.configure(text=str(count))
        known = total.wins + total.defeats
        self.rate.configure(
            text=f"Win rate   {total.win_rate}    ·    {known} known results"
            if known
            else "Win rate unavailable   ·   No known outcomes"
        )
        self.bar.delete("all")
        colors = theme.current
        palette = {"Victory": colors.good, "Defeat": colors.error, "Unknown": colors.muted}
        for i in range(20):
            ink = palette[total.recent[i]] if i < len(total.recent) else colors.field
            self.bar.create_rectangle(i * 16, 0, i * 16 + 13, 12, fill=ink, outline="")
        self.trend.configure(
            text=f"Last {len(total.recent)} results    ·    Newest on the right"
            if total.recent
            else "No completed matches in this view"
        )
        metrics = [
            ("Interrupted attempts", total.interrupted),
            ("Time in completed runs", duration(total.seconds)),
            ("Average duration", duration(total.seconds / total.completed) if total.completed else "—"),
            ("Placed / attempts", f"{total.placements} / {total.attempts}"),
            ("Maxed / tracked", f"{total.maxed} / {total.tracked}"),
            ("Highest wave read", total.wave or "—"),
            (
                f"Pearls · {total.pearl_receipts} rewards" if total.pearl_receipts else "Confirmed pearls",
                (f"{total.pearls:,}" if total.pearl_receipts else "—")
                + (f" · {total.pearls_per_hour:,}/h" if total.pearls_per_hour else ""),
            ),
        ]
        for (title, value), (name, number) in zip(self.metrics, metrics):
            title.configure(text=name)
            value.configure(text=number)
        message = "Unknown results and interruptions are excluded from the win rate."
        if not self.summary.levels:
            message = (
                "No session recorded yet. Try All time for older matches."
                if self.summary.period == "session"
                else "No records in this period."
            )
        elif self.summary.skipped:
            message = f"Skipped {self.summary.skipped} unreadable local records."
        self.status.configure(text=message, fg=colors.muted)

    def save(self):
        """Export the period shown, with one row per level, using the same report as the CLI."""
        try:
            path = self.summary.export(self.directory)
            self.status.configure(text=f"Saved {path}", fg=theme.current.good)
        except (OSError, ValueError) as exc:
            self.status.configure(text=str(exc), fg=theme.current.error)
