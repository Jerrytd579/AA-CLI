"""Keep ownership of the movement keys across a sequence of short turns.

The controller asks for W, A, S or D in camera coordinates. Windows sends
a separate down and up for each physical key. Keeping the common key down
when turning from SD to D lets Roblox keep walking between observations.
"""

from math import isfinite

from .control import MovementHeld

# Windows scan set 1. These numbers identify the physical key positions.
WALK_SCANS = {"W": 0x11, "A": 0x1E, "S": 0x1F, "D": 0x20}
OPPOSITE = {"W": "S", "S": "W", "A": "D", "D": "A"}


class WalkKeys:
    """Own only accepted key presses for one guarded desktop action."""

    def __init__(self, desktop, mode):
        if mode not in ("scan", "virtual"):
            raise ValueError("Unknown movement input mode.")
        self.desktop, self.mode = desktop, mode
        self.held = []
        self.states = {}
        self.trace = desktop.last_walk = {
            "mode": mode,
            "scans": {},
            "pressed": [],
            "released": [],
            "state_samples": 0,
            "seen_down": [],
            "all_down": False,
            "hold_ms": 0,
        }

    def prepare(self, keys, seconds, lead):
        """Validate a complete leg, including the second key of a delayed diagonal."""
        if (
            not keys
            or any(k not in WALK_SCANS or OPPOSITE[k] in keys for k in keys)
            or len(set(keys)) != len(keys)
            or not isfinite(seconds)
            or seconds <= 0
        ):
            raise ValueError("Invalid movement combination.")
        if lead and (len(keys) != 2 or not 0 < lead < seconds):
            raise ValueError("Invalid diagonal lead time.")
        self.desktop.guard()
        user = self.desktop.user
        for k in keys:
            if k not in self.states:
                scan = WALK_SCANS[k]
                if self.mode == "virtual":
                    scan = user.MapVirtualKeyW(ord(k), 0) or scan
                self.trace["scans"][k] = scan
                self.states[k] = (user.MapVirtualKeyW(scan, 3) or ord(k)) if self.mode == "scan" else ord(k)
            if k not in self.held and self.down(k):
                raise MovementHeld(f"Release {k} before the macro starts moving.")
        leg = dict(keys=keys, requested_ms=round(seconds * 1000), lead_ms=round(lead * 1000))
        if "keys" not in self.trace:
            self.trace.update(leg)
        else:
            self.trace.setdefault("turns", []).append(leg)
        self.trace["all_down"] = False
        self.transition(keys[:1] if lead else keys)

    def down(self, key):
        """Read Windows' high bit, which indicates a key is currently down."""
        return self.desktop.user.GetAsyncKeyState(self.states[key]) & 0x8000

    def sample(self, keys):
        """Record operating system key state separately from visible movement."""
        down = [k for k in keys if self.down(k)]
        self.trace["state_samples"] += 1
        self.trace["seen_down"] = sorted(set(self.trace["seen_down"]).union(down))
        self.trace["all_down"] = len(down) == len(keys)

    def transition(self, target):
        """Preserve shared keys and overlap perpendicular ones, never opposing ones."""
        for key in target:
            if key in self.held:
                continue
            if self.down(key):
                raise MovementHeld(f"Release {key} before the turn.")
            if OPPOSITE[key] in self.held:
                self.release(OPPOSITE[key])
            self.desktop.guard()
            self.desktop.send_walk_key(key, self.trace["scans"][key], release=False, mode=self.mode)
            self.held.append(key)
            self.trace["pressed"].append(key)
        for key in self.held[::-1]:
            if key not in target:
                self.release(key)

    def release(self, key):
        """Forget a key only once Windows has accepted its release."""
        self.desktop.release_walk_key(key, self.trace["scans"][key], self.mode)
        self.held.remove(key)
        self.trace["released"].append(key)

    def finish(self):
        """Always try every release, even after a cancelled or partially delivered turn."""
        failure = None
        for key in self.held[::-1]:
            try:
                self.release(key)
            except OSError as error:
                failure = failure or error
        if failure:
            raise failure
