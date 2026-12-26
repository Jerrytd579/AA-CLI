"""Bounded input/output recording for one opt-in match. No network or desktop imports."""

import io
import json
import math
import re
import threading
import time
from collections import deque
from datetime import datetime
from pathlib import Path
from zipfile import ZIP_STORED, BadZipFile, ZipFile

from PIL import Image

# Pixel-exact PNGs allow the detector to see the actual colors and small text.
# Keep memory bounded even during a long match. Do not compress on the input path.
FIRST = 64
LAST = 12
FORMAT = "aa-client-v1"


def _values(args):
    return [list(a) if isinstance(a, tuple) else a for a in args]


class Recording:
    def __init__(self, run, folder):
        self.run = run
        self.folder = Path(folder)
        self.start = time.monotonic()
        self.early = []
        self.tail = deque(maxlen=32)
        self.history = deque(maxlen=220)
        self.number = 0
        self.pictures = 0
        self.client = None
        self.match_at = None
        self.joined = False
        self.limit = FIRST
        self.evidence = {}
        self.placement_history = deque(maxlen=320)

    def remember(self, key, frame, **details):
        """Keep a bounded sample per outcome even across gaps in replay."""
        if frame is None or frame.size != (800, 600):
            return
        # Preserve readings from the middle of a long match even when the
        # image for this outcome is replaced by a more recent sample.
        if key.startswith("slot-"):
            self.placement_history.append(dict(n=self.number, label=key, **details))
        if key not in self.evidence and len(self.evidence) >= 48:
            return
        self.evidence[key] = (dict(n=self.number, image=f"evidence/{key}.png", **details), frame)

    def field_start(self):
        """A long teleport must not crowd out the opening match decisions."""
        if self.pictures <= 32 and self.number < 145:
            return
        # Reserve space for the match even if most lobby frames were fades.
        # Re-enter the controller on the exact image that triggered setup.
        kept = []
        count = 0
        for item, frame in self.early:
            if count >= 32 or len(kept) >= 144 or item["n"] == self.number:
                break
            kept.append((item, frame))
            count += int(frame is not None)
        self.early = kept
        self.tail.clear()
        self.limit = count + 48
        self.pictures = count
        self.match_at = self.number + 1
        self.joined = self.run.launched_match
        self.event("capture", frame=self.run.frame)

    def event(self, action, args=(), result=None, frame=None, **extra):
        self.number += 1
        item = dict(
            n=self.number,
            ms=round(1000 * (time.monotonic() - self.start)),
            op=action,
            args=_values(args),
            result=result,
            step=self.run.message[:180],
            phase=self.run.phase,
            **extra,
        )
        if frame is not None:
            if frame.size != (800, 600):
                item["size"] = list(frame.size)
                frame = None
            else:
                self.pictures += 1
                item["image"] = f"frames/{self.number:05d}.png"
        if self.pictures <= self.limit and len(self.early) < 320:
            self.early.append((item, frame))
        else:
            self.tail.append((item, frame))
            while sum(f is not None for _, f in self.tail) > LAST:
                self.tail.popleft()
        if not self.history or item["step"] != self.history[-1]["step"] or action != "capture":
            self.history.append({k: item[k] for k in ("n", "ms", "phase", "op", "step", "args", "result")})
        return item

    def save(self, outcome):
        self.folder.mkdir(parents=True, exist_ok=True)
        name = datetime.now().strftime("AA-Run-%Y%m%d-%H%M%S-%f.zip")
        path = self.folder / name
        pending = path.with_suffix(".part")
        entries = self.early + list(self.tail)
        meta = dict(
            format=FORMAT,
            level=self.run.level,
            plan=self.run.plan.commands() if hasattr(self.run, "plan") else [],
            placements_only=self.run.placements_only,
            client=self.client,
            outcome=re.split(r" \| (?:[a-zA-Z]:[\\/]|/)", outcome)[0][:300],
            match_at=self.match_at,
            joined=self.joined,
            event_count=self.number,
            events=[e for e, _ in entries],
            recent_steps=list(self.history),
            path=self.run.path_info,
            setup=self.run.setup_times,
            lobby=self.run.lobby_scan.times,
            attempts=dict(self.run.attempts),
            red_skips=dict(self.run.red_skips),
            placed=dict(self.run.placed),
            caps=sorted(self.run.capped),
            placement_limits=dict(self.run.reported_limits),
            camera_checks=self.run.camera_checks,
            card_counts=self.run.card_counts,
            placement_history=list(self.placement_history),
            evidence=[item for item, _ in self.evidence.values()],
            towers=[dict(slot=t.slot, point=t.point, maxed=t.maxed, automatic=t.automatic)
                    for t in self.run.manager.towers],
            farm_upgrades=dict(self.run.overview.farm_upgrades),
            team_upgrades=dict(self.run.overview.team_upgrades),
            popup_count=self.run.invites_closed,
        )
        try:
            with ZipFile(pending, "x", compression=ZIP_STORED) as archive:
                archive.writestr("run.json", json.dumps(meta, indent=2))
                for item, frame in entries + list(self.evidence.values()):
                    if frame is not None:
                        with archive.open(item["image"], "w") as out:
                            frame.save(out, "PNG", compress_level=1)
            pending.replace(path)
        finally:
            pending.unlink(missing_ok=True)
            self.early.clear()
            self.tail.clear()
            self.evidence.clear()
        return path


class RecordDesktop:
    """Record only observations already made by the live controller."""

    def __init__(self, backend, tape):
        self.backend = backend
        self.tape = tape
        self.tape.client = list(backend.box[2:])

    def __getattr__(self, name):
        return getattr(self.backend, name)

    @property
    def last_lobby_click(self):
        return self.backend.last_lobby_click

    @last_lobby_click.setter
    def last_lobby_click(self, value):
        self.backend.last_lobby_click = value

    def capture(self):
        frame = self.backend.capture()
        self.tape.event("capture", frame=frame)
        return frame

    def _send(self, name, *args):
        value = getattr(self.backend, name)(*args)
        hover = (
            getattr(self.backend, "last_camera_frame", None) if name in ("top_down", "zoom_out") else None
        )
        self.tape.event(name, args, value, frame=hover)
        return value

    def aim(self, point):
        return self._send("aim", point)

    def nudge(self):
        # Physical motion at the aim target, like the nudge inside click().
        if hasattr(type(self.backend), "nudge"):
            self.backend.nudge()

    def click(self, point):
        return self._send("click", point)

    def anchor(self):
        return self._send("anchor")

    def deselect(self):
        return self._send("deselect")

    def portal_search(self, query):
        return self._send("portal_search", query)

    def top_down(self):
        return self._send("top_down")

    def zoom_out(self):
        return self._send("zoom_out")

    def orbit(self, x, y):
        return self._send("orbit", x, y)

    def approach(self, x):
        return self._send("approach", x)

    def menu_tick(self, point, sign):
        return self._send("menu_tick", point, sign)

    def upgrade(self):
        return self._send("upgrade")

    def continue_list(self, point, sign, verify):
        return self._verified_tick(self.backend.continue_list, point, sign, verify)

    def confirmed_menu_tick(self, point, sign, verify):
        return self._verified_tick(self.backend.confirmed_menu_tick, point, sign, verify)

    def _verified_tick(self, send, point, sign, verify):
        hover = None

        def check(image):
            nonlocal hover
            hover = image
            return verify(image)

        result = send(point, sign, check)
        self.tape.event("menu_tick", (point, sign), bool(result), frame=hover)
        return result

    def confirmed_click(self, point, still_visible, *, settle=0.035, before_capture=None):
        hover = None

        def check(f):
            nonlocal hover
            hover = f
            return still_visible(f)

        options = {"before_capture": before_capture} if before_capture else {}
        result = self.backend.confirmed_click(point, check, settle=settle, **options)
        self.tape.event("confirmed_click", (point,), bool(result), frame=hover)
        return result

    def lobby_click(self, point, name):
        result = self.backend.lobby_click(point, name)
        trace = self.backend.last_lobby_click or {}
        self.tape.event(
            "lobby_click",
            (point, name),
            result,
            frame=trace.get("hover"),
            changed=trace.get("hover_changed_percent"),
        )
        return result

    def walk(self, keys, seconds, **kwargs):
        result = self.backend.walk(keys, seconds, **kwargs)
        self.tape.event(
            "walk",
            (keys, round(seconds, 2), kwargs.get("lead", 0), kwargs.get("mode", "scan")),
            result,
            keys_seen=self.backend.last_walk,
        )
        return result


class ReplayEnd(Exception):
    pass


class Playback:
    """No live backend. On divergence stop instead of inventing the next screen."""

    def jump(self):
        """Like nudge, this transient input leaves no action in the tape."""

    def nudge(self):
        """The recorded capture already includes the physical cursor motion."""

    def __init__(self, archive, meta):
        self.archive = archive
        self.steps = iter(meta["events"])
        self.n = meta.get("offset", 0)
        self.joined = meta.get("resume_joined", False)
        self.clock = 0.0
        self.last_walk = None
        self.last_lobby_click = None
        self.box = (0, 0, *(meta.get("client") or [800, 600]))
        self.inputs = 0
        self.frames = 0

    def guard(self):
        pass

    def wait(self, delay):
        self.clock += delay

    def _event(self, name, args=()):
        item = next(self.steps, None)
        if not item:
            raise ReplayEnd("End of recorded sequence")
        if item["n"] != self.n + 1:
            raise ReplayEnd("End of contiguous recording. Later screenshots are included for inspection.")
        expected = item["args"]
        actual = _values(args)
        ok = name == item["op"] and len(actual) == len(expected)
        if ok:
            for a, b in zip(actual, expected):
                if isinstance(a, list) and isinstance(b, list):
                    ok = ok and len(a) == len(b) == 2 and math.dist(a, b) < 0.008
                else:
                    ok = ok and a == b
        if not ok:
            raise ReplayEnd(
                f"Difference at event {item['n']} | recorded {item['op']} {expected} | requested {name} {actual}"
            )
        self.n += 1
        self.clock = max(self.clock, item["ms"] / 1000)
        self.inputs += name not in ("capture", "anchor", "aim")
        return item

    def _frame(self, item):
        name = f"frames/{self.n:05d}.png"
        if item.get("image") != name:
            raise ReplayEnd(f"Missing game image at event {self.n}")
        data = read_member(self.archive, name, 2_000_000)
        with Image.open(io.BytesIO(data), formats=["PNG"]) as image:
            if image.size != (800, 600):
                raise ValueError("Unexpected replay frame dimensions")
            self.frames += 1
            return image.convert("RGB")

    def capture(self):
        return self._frame(self._event("capture"))

    def confirmed_menu_tick(self, point, sign, verify):
        item = self._event("menu_tick", (point, sign))
        if "image" not in item:
            return item["result"] is not False  # A 0.14 recording has no menu hover.
        result = bool(verify(self._frame(item)))
        if result != item["result"]:
            raise ReplayEnd(f"Hover verification changed at event {self.n}")
        return result

    continue_list = confirmed_menu_tick

    def confirmed_click(self, point, still_visible, *, settle=0.035, before_capture=None):
        if before_capture:
            before_capture()
        item = self._event("confirmed_click", (point,))
        result = bool(still_visible(self._frame(item)))
        if result != item["result"]:
            raise ReplayEnd(f"Hover verification changed at event {self.n}")
        return result

    def walk(self, keys, seconds, **kwargs):
        item = self._event(
            "walk", (keys, round(seconds, 2), kwargs.get("lead", 0), kwargs.get("mode", "scan"))
        )
        self.last_walk = item.get("keys_seen")
        return item["result"]

    def _camera(self, name):
        item = self._event(name)
        if "image" in item:
            allowed = self.camera_check(self._frame(item))
            if allowed != (item["result"] is not False):
                raise ReplayEnd(f"Hover verification changed at event {self.n}")
        return item["result"]

    def top_down(self):
        return self._camera("top_down")

    def zoom_out(self):
        return self._camera("zoom_out")

    def __getattr__(self, name):
        if name in {
            "aim",
            "anchor",
            "click",
            "deselect",
            "portal_search",
            "orbit",
            "approach",
            "menu_tick",
            "lobby_click",
            "upgrade",
        }:
            return lambda *args: self._event(name, args)["result"]
        raise AttributeError(name)


def read_member(archive, name, limit):
    info = archive.getinfo(name)
    if info.file_size > limit or info.compress_type != ZIP_STORED:
        raise ValueError("Unsupported recording member")
    return archive.read(info)


def replay(path, settings, reader=None):
    from aa_cli.vision.field import MatchOver, Reader
    from aa_cli.gameplay.live import Run

    try:
        with ZipFile(path) as archive:
            meta = json.loads(read_member(archive, "run.json", 1_000_000))
            if (
                meta["format"] != FORMAT
                or not isinstance(meta["events"], list)
                or len(meta["events"]) > 352
            ):
                raise ValueError("Expected an AA-CLI run with recorded events.")
            result = "".join(c for c in str(meta.get("outcome", "unknown"))[:300] if c.isprintable())
            if not meta["events"]:
                return f"No game frames were captured. Original result | {result}"
            parts = [("Offline replay", meta)]
            at = meta.get("match_at")
            if at is not None:
                after = [event for event in meta["events"] if event["n"] >= at]
                if not after or after[0]["n"] != at or after[0]["op"] != "capture":
                    raise ValueError("Invalid match checkpoint.")
                parts.append(
                    (
                        "Match checkpoint",
                        dict(meta, events=after, offset=at - 1, resume_joined=bool(meta["joined"])),
                    )
                )
            engine = reader if reader is not None else Reader()
            reports = [f"Original result | {result}"]
            for title, section in parts:
                backend = Playback(archive, section)
                run = Run(settings, meta["level"], threading.Event())
                commands = meta.get("plan", [])
                if not isinstance(commands, list) or len(commands) > 2:
                    raise ValueError("Invalid recording plan")
                for args in commands:
                    if not isinstance(args, list) or not all(isinstance(s, str) for s in args):
                        raise ValueError("Invalid recording plan arguments")
                    run.plan = run.plan.edit(args)
                run.placements_only = meta.get("placements_only") is True
                run.wait = backend.wait
                run.clock = lambda backend=backend: backend.clock
                try:
                    outcome = run.run(offline=backend, reader=engine)
                except (ReplayEnd, MatchOver, ValueError) as exc:
                    outcome = str(exc)
                reports.append(
                    (
                        f"{title} | {run.level} | {backend.frames} frames | "
                        f"{backend.n - section.get('offset', 0)} events matched\n"
                        f"Last step | {run.message}\n{outcome}\n{run.path_status()}"
                    ).rstrip()
                )
                if str(outcome).startswith(("Difference", "Hover verification changed")):
                    break
            return "\n".join(reports)
    except (KeyError, TypeError, BadZipFile, AttributeError, IndexError) as exc:
        raise ValueError(f"Invalid or incomplete AA-CLI recording ({exc})") from exc
