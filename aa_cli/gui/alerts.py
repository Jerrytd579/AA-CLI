"""Optional run notifications, laid out for both widths of the Settings panel."""

import tkinter as tk
from tkinter import ttk

from aa_cli.config.alerts import CHANNELS, EVENTS, VARIABLE, Alerts, webhook_path

from . import theme
from .appearance import MONO, button, font, label


class AlertSettings(tk.Frame):
    """Only the delivery choice and trigger are editable. Never display a webhook URL."""

    def __init__(self, body, shell):
        colors = theme.current
        super().__init__(body, bg=colors.panel)
        self.shell = shell
        label(self, "Run alerts", 17, colors.text, True).place(y=2)
        button(self, "Back", self.place_forget, size=12).place(relx=1, anchor="ne", width=60, height=30)
        label(self, "DELIVERY", 12, colors.muted, True).place(y=50)
        self.channel = ttk.Combobox(self, font=font(13), state="readonly", values=list(CHANNELS.values()))
        self.channel.place(y=74, relwidth=1, height=32)
        self.channel.bind("<<ComboboxSelected>>", self.explain)
        label(self, "WHEN TO ALERT", 12, colors.muted, True).place(y=121)
        self.events = ttk.Combobox(self, font=font(13), state="readonly", values=list(EVENTS.values()))
        self.events.place(y=144, relwidth=1, height=32)
        self.events.bind("<<ComboboxSelected>>", self.explain)
        self.description = label(self, "", 13, colors.muted, wraplength=214, justify="left")
        self.description.place(y=189, relwidth=1, height=78)
        self.destination = label(self, "", 13, colors.text, wraplength=214, justify="left")
        self.destination.place(y=271, relwidth=1, height=81)
        self.variable = label(self, "", 12, colors.accent, True)
        self.variable.configure(font=(MONO, -12))
        self.variable.place(y=355, relwidth=1, height=20)
        self.status = label(self, "", 12, wraplength=214, justify="left")
        self.status.place(y=377, relwidth=1, height=65)
        self.apply = button(self, "Save alerts", self.save, colors.tint, colors.accent)
        self.apply.place(rely=1, y=-51, relwidth=1, height=34)

    def open(self):
        """Load on demand, so terminal changes are visible too."""
        self.place(x=0, y=0, relwidth=1, relheight=1)
        self.tkraise()
        try:
            options = Alerts.load(self.shell.settings.root)
            self.status.configure(text="", fg=theme.current.muted)
        except (OSError, ValueError):
            options = Alerts()
            self.status.configure(text="Unreadable settings. Save Off to reset.", fg=theme.current.error)
        self.channel.current(list(CHANNELS).index(options.channel))
        self.events.current(list(EVENTS).index(options.events))
        self.explain()

    def options(self):
        """Translate the two selection indexes into the same values used by the console."""
        return Alerts(list(CHANNELS)[self.channel.current()], list(EVENTS)[self.events.current()])

    def explain(self, event=None):
        """Show exactly what leaving the local computer would mean before enabling it."""
        options = self.options()
        enabled = options.channel != "off"
        self.events.configure(state="readonly" if enabled else "disabled")
        info = {
            "issues": "Blocked runs, safety limits and failed queue transitions only.",
            "finish": "Alerts when a run or the entire queue finishes or needs attention.",
            "matches": "Also includes completed matches during Repeat and task changes.",
        }
        self.description.configure(
            text=info[options.events] if enabled else "Alerts are off. No sound or external delivery."
        )
        if options.discord:
            text = (
                "Shares stage, task number, match counts and reward progress. Pictures and logs stay local."
            )
            hint = (
                "Webhook available"
                if webhook_path()
                else "Set this environment variable and restart AA-CLI."
            )
            self.status.configure(text=hint, fg=theme.current.muted)
        else:
            text = "Uses a Windows system sound. F8 stops silently." if enabled else ""
            if event:
                self.status.configure(text="")
        self.destination.configure(text=text)
        self.variable.configure(text=VARIABLE if options.discord else "")

    def save(self):
        """Apply preferences through the shell. Saving does not send a test message."""
        options = self.options()
        args = ["alerts", options.channel]
        if options.channel != "off":
            args.append(options.events)
        try:
            reply = self.shell.execute(args)
            self.status.configure(text=reply, fg=theme.current.good)
        except (OSError, ValueError) as exc:
            self.status.configure(text=str(exc), fg=theme.current.error)
