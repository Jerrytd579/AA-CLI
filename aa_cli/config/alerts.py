"""Local notification preferences. No webhook URL belongs in a plan or saved recording."""

import os
import re
from dataclasses import asdict, dataclass

from aa_cli.storage.files import read_json, write_json

CHANNELS = {"off": "Off", "sound": "Local sound", "discord": "Discord", "both": "Sound and Discord"}
EVENTS = {
    "issues": "Needs attention",
    "finish": "Run ends or needs attention",
    "matches": "Each match and run end",
}
VARIABLE = "AA_CLI_DISCORD_WEBHOOK"


def webhook_path():
    """Allow only a copied Discord webhook, with a fixed host and no user query or redirect."""
    raw = os.environ.get(VARIABLE, "").strip()
    match = re.fullmatch(
        r"https://discord\.com/api/(?:v10/)?webhooks/([0-9]{15,22})/([A-Za-z0-9._-]{30,200})", raw
    )
    if match:
        return f"/api/v10/webhooks/{match[1]}/{match[2]}?wait=true"
    return None


@dataclass(frozen=True)
class Alerts:
    """Keep delivery and event selection independent of the equipped team."""

    channel: str = "off"
    events: str = "finish"

    def __post_init__(self):
        if (
            not isinstance(self.channel, str)
            or self.channel not in CHANNELS
            or not isinstance(self.events, str)
            or self.events not in EVENTS
        ):
            raise ValueError(
                "Use alerts off, sound, discord or both, followed by issues, finish or matches."
            )

    @property
    def discord(self):
        """A Discord URL in the environment alone never enables external delivery."""
        return self.channel in ("discord", "both")

    @classmethod
    def load(cls, root):
        """Older installations start with all delivery disabled."""
        path = root / "alerts.json"
        if not path.exists():
            return cls()
        data = read_json(path)
        if not isinstance(data, dict) or set(data) != {"channel", "events"}:
            raise ValueError("Unreadable alerts. Use alerts off to reset.")
        return cls(**data)

    def describe(self):
        """Summarize the choices without logging a URL or token."""
        if self.channel == "off":
            return "Alerts off."
        suffix = f" | Set {VARIABLE} before starting AA-CLI." if self.discord and not webhook_path() else ""
        return f"Alerts | {CHANNELS[self.channel]} | {EVENTS[self.events]}" + suffix

    def save(self, root):
        """Require both explicit consent and a valid address before turning on Discord."""
        if self.discord and not webhook_path():
            raise ValueError(f"Set {VARIABLE} to a Discord webhook and reopen AA-CLI.")
        write_json(root / "alerts.json", asdict(self))
        return self.describe()


def configure(root, args):
    """Handle the same choices from the terminal and the Settings editor."""
    if not args:
        return Alerts.load(root).describe()
    if len(args) > 2 or (args[0] == "off" and len(args) > 1):
        raise ValueError("Use alerts CHANNEL [issues|finish|matches] or alerts off.")
    return Alerts(*args).save(root)
