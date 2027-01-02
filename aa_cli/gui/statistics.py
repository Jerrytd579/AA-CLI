"""A compact, local session dashboard inside the companion's Console tab."""

import tkinter as tk
from tkinter import ttk

from aa_cli.storage.recoveries import recovery_report
from aa_cli.storage.statistics import PERIODS, duration, report

from . import theme
from .appearance import button, font, label


def reward_chip(amount):
    """Fit the exact amount in a 75-pixel counter. Mark any billion-scale estimate explicitly."""
    if amount >= 1_000_000_000:
        return f"≈{amount / 1_000_000_000:.3g}B", 13
    text = f"{amount:,}" if amount else "—"
    return text, min(20, 110 // len(text))


class StatsPanel(tk.Frame):
    """Read on open or period change. Changing the level only selects an in-memory group."""

    def __init__(self, parent, root):
        colors = theme.current
        super().__init__(parent, bg=colors.panel)
        self.directory = root
        self.summary = None
        self.view = "Farming"
        self.views = {}
        for i, name in enumerate(("Farming", "Recovery", "Rewards")):
            tab = button(self, name, lambda key=name: self.switch(key), size=12)
            tab.place(x=i * 83, y=3, width=78, height=29)
            self.views[name] = tab
        button(self, "Close", self.place_forget, size=12).place(x=251, y=3, width=67, height=29)
        self.period = ttk.Combobox(self, font=font(12), values=list(PERIODS.values()), state="readonly")
        self.period.current(list(PERIODS).index("all"))
        self.period.place(x=0, y=44, width=113, height=32)
        self.period.bind("<<ComboboxSelected>>", self.refresh)
        self.level = ttk.Combobox(self, font=font(12), state="readonly", height=11)
        self.level.place(x=120, y=44, width=198, height=32)
        self.level.bind("<<ComboboxSelected>>", self.draw)
        self.chips = []
        self.titles = []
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
            caption = label(chip, title, 12, colors.muted)
            caption.place(x=8, y=35)
            self.titles.append(caption)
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
        self.switch(self.view)

    def switch(self, view):
        """Change reports while keeping the chosen period and any matching level."""
        self.view = view
        colors = theme.current
        for name, tab in self.views.items():
            active = name == view
            tab.configure(
                bg=colors.tint if active else colors.field, fg=colors.accent if active else colors.muted
            )
        captions = {
            "Farming": ("Results", "Wins", "Losses", "Unknown"),
            "Recovery": ("Failures", "Resumed", "Blocked", "Retries"),
            "Rewards": ("Gems", "Gold", "Pearls", "Chests"),
        }[view]
        for chip, ink in zip(
            self.chips,
            (colors.text, colors.good, colors.accent if view == "Rewards" else colors.error, colors.muted),
        ):
            chip.configure(fg=ink, font=font(20, True))
        for widget, text in zip(self.titles, captions):
            widget.configure(text=text)
        self.refresh()

    def refresh(self, event=None):
        """Read the chosen calendar period once and keep a valid destination selected."""
        period = list(PERIODS)[self.period.current()]
        previous = self.level.get()
        try:
            reader = recovery_report if self.view == "Recovery" else report
            self.summary = reader(self.directory, period)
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
        if self.view == "Recovery":
            self.draw_recovery(total)
            return
        if self.view == "Rewards":
            self.draw_rewards(total)
            return
        for chip, count in zip(self.chips, (total.completed, total.wins, total.defeats, total.unknown)):
            chip.configure(text=str(count))
        known = total.wins + total.defeats
        self.rate.configure(
            text=f"Win rate   {total.win_rate}    ·    {known} known results"
            if known
            else "Win rate unavailable   ·   No known outcomes"
        )
        colors = theme.current
        palette = {"Victory": colors.good, "Defeat": colors.error, "Unknown": colors.muted}
        self.draw_recent(total.recent, palette, "results")
        metrics = [
            ("Interrupted attempts", total.interrupted),
            ("Time in completed runs", duration(total.seconds)),
            ("Average duration", duration(total.seconds / total.completed) if total.completed else "—"),
            ("Placed / attempts", f"{total.placements} / {total.attempts}"),
            ("Maxed / tracked", f"{total.maxed} / {total.tracked}"),
            ("Highest wave read", total.wave or "—"),
            (
                f"Pearls · {total.pearl_receipts}/{total.summer_results} read"
                if total.summer_results
                else "Confirmed pearls",
                (f"{total.pearls:,}" if total.pearl_receipts else "—")
                + (f" · {total.pearls_per_hour:,}/h" if total.pearls_per_hour else ""),
            ),
        ]
        for (title, value), (name, number) in zip(self.metrics, metrics):
            title.configure(text=name)
            value.configure(text=number)
        message = "Unknown results and interruptions are excluded from the win rate."
        if total.missing_pearls:
            message = (
                f"Only {total.pearl_receipts} of {total.summer_results} Summer payouts were readable. "
                "The hourly rate uses only timed matches with confirmed payouts."
            )
        if not self.summary.levels:
            message = (
                "No session recorded yet. Try All time for older matches."
                if self.summary.period == "session"
                else "No records in this period."
            )
        elif self.summary.skipped:
            message = f"Skipped {self.summary.skipped} unreadable local records."
        self.status.configure(text=message, fg=colors.muted)

    def draw_recent(self, recent, palette, noun):
        """Use one small cell per closed incident or completed match."""
        self.bar.delete("all")
        for i in range(20):
            ink = palette[recent[i]] if i < len(recent) else theme.current.field
            self.bar.create_rectangle(i * 16, 0, i * 16 + 13, 12, fill=ink, outline="")
        self.trend.configure(
            text=f"Last {len(recent)} {noun}    ·    Newest on the right"
            if recent
            else f"No {noun} in this view"
        )

    def draw_recovery(self, total):
        """Show the initial cause, elapsed time and outcome without reading the log again."""
        colors = theme.current
        events, causes = total.outcomes, total.causes
        for widget, value in zip(
            self.chips, (total.incidents, events["Resumed"], events["Blocked"], total.retries)
        ):
            widget.configure(text=str(value))
        self.rate.configure(text=f"Recovery rate   {total.rate}    ·    Down {duration(total.seconds)}")
        palette = {
            "Resumed": colors.good,
            "Blocked": colors.error,
            "Stopped": colors.muted,
            "Result": colors.accent,
        }
        self.draw_recent(total.recent, palette, "incidents")
        metrics = [
            ("Average downtime", duration(total.seconds / total.incidents) if total.incidents else "—"),
            ("Stopped / at results", f"{events['Stopped']} / {events['Result']}"),
            ("Placement", causes["Placement"]),
            ("Movement", causes["Movement"]),
            ("Camera / game view", causes["View"]),
            ("Disconnect / lobby", f"{causes['Disconnect']} / {causes['Lobby']}"),
            ("Input stall / other", f"{causes['Stall']} / {causes['Other']}"),
        ]
        for (title, value), (name, number) in zip(self.metrics, metrics):
            title.configure(text=name)
            value.configure(text=number)
        message = (
            "Recovery rate uses resumed and blocked incidents. Manual stops and match results are excluded."
        )
        if self.summary.skipped:
            message = f"Skipped {self.summary.skipped} unreadable recovery records."
        elif not total.incidents:
            message = "No recovery incidents recorded in this period."
        self.status.configure(text=message, fg=colors.muted)

    def draw_rewards(self, total):
        """Show exact amounts and counts below compact totals for each resource."""
        colors = theme.current
        chests = total.rare_chests + total.regular_chests
        for chip, amount in zip(self.chips, (total.gems, total.gold, total.pearls, chests)):
            text, size = reward_chip(amount)
            chip.configure(text=text, font=font(size, True))
        receipts = total.gem_receipts + total.gold_receipts + total.pearl_receipts
        self.rate.configure(text=f"{receipts} currency rewards    ·    {chests} chests opened")
        palette = {
            "Gems": colors.text,
            "Gold": colors.good,
            "Pearls": colors.accent,
            "Rare": colors.muted,
            "Regular": colors.muted,
        }
        self.draw_recent(total.recent_rewards, palette, "rewards")
        metrics = [
            ("Confirmed gems", f"{total.gems:,}" if total.gem_receipts else "—"),
            ("Confirmed gold", f"{total.gold:,}" if total.gold_receipts else "—"),
            ("Confirmed pearls", f"{total.pearls:,}" if total.pearl_receipts else "—"),
            ("Gem / gold payouts", f"{total.gem_receipts} / {total.gold_receipts}"),
            (
                "Pearl payouts read",
                f"{total.pearl_receipts} / {total.summer_results}" if total.summer_results else "—",
            ),
            ("Rare chests opened", total.rare_chests),
            ("Regular chests opened", total.regular_chests),
        ]
        for (title, value), (name, number) in zip(self.metrics, metrics):
            title.configure(text=name)
            value.configure(text=number)
        message = "Only confirmed gains and openings count. A dash means no verified amount."
        if total.missing_pearls:
            message = (
                f"Only {total.pearl_receipts} of {total.summer_results} Summer payouts were readable. "
                "The total includes only confirmed amounts."
            )
        if self.summary.skipped:
            message = f"Skipped {self.summary.skipped} unreadable local records."
        self.status.configure(text=message, fg=colors.muted)

    def save(self):
        """Export the period shown, with one row per level, using the same report as the CLI."""
        try:
            path = self.summary.export(self.directory)
            self.status.configure(text=f"Saved {path}", fg=theme.current.good)
        except (OSError, ValueError) as exc:
            self.status.configure(text=str(exc), fg=theme.current.error)
