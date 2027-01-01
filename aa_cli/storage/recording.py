"""Save selected game images and inputs without taking any extra screenshots.

RecordDesktop sits between a live Run and its Windows driver. Each recorded
operation adds an event to Recording. Some also have a picture, for example
the image used to decide whether to click a button. At the end of a run,
save() writes run.json and the retained PNGs into a local ZIP. Offline replay
and same-match recovery share the readers at the end of this file.
"""

import io
import json
import re
import time
from abc import ABC, abstractmethod
from collections import deque
from dataclasses import asdict
from datetime import datetime
from pathlib import Path
from zipfile import ZIP_STORED, ZipFile

from aa_cli import __version__
from aa_cli.config.fixed import SIZE
from aa_cli.storage.files import atomic_writer, read_png
from aa_cli.storage.performance import snapshot

# Pixel-exact PNGs allow the detector to see the actual colors and small text.
# Keep memory bounded even during a long match. Do not compress on the input path.
EARLY_EVENTS = 320
LATE_EVENTS = 32
FIRST = 64
LAST = 12
FORMAT = "aa-client-v1"


def frame_name(number):
    """Tie each picture to one numbered event so a different frame cannot be substituted by
    name.
    """
    return f"frames/{number:05d}.png"


def event_args(args):
    """Match the lists JSON produces when it saves a coordinate tuple."""
    return [list(a) if isinstance(a, tuple) else a for a in args]


def walk_args(keys, seconds, kwargs):
    """Store the movement details that both recording and replay can compare exactly."""
    return (keys, round(seconds, 2), kwargs.get("lead", 0), kwargs.get("mode", "scan"))


class Recording:
    """Keep a small sequence of observations and the actions the controller chose between
    them.
    """

    def __init__(self, run, folder):
        """Keep the opening, a rolling tail and a few examples of important outcomes
        separately.
        """
        self.run = run
        # Capture the command at the start. A supervised test can switch
        # Repeat to Play after one opening, before the archive is saved.
        self.mode = run.mode
        self.folder = Path(folder)
        self.start = time.monotonic()
        self.early = []
        self.tail = deque(maxlen=LATE_EVENTS)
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
        if frame is None or frame.size != SIZE:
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
        """Give an operation a sequence number, elapsed milliseconds and an optional image."""
        self.number += 1
        item = dict(
            n=self.number,
            ms=round(1000 * (time.monotonic() - self.start)),
            op=action,
            args=event_args(args),
            result=result,
            step=self.run.message[:180],
            phase=self.run.phase,
            **extra,
        )
        if frame is not None:
            if frame.size != SIZE:
                item["size"] = list(frame.size)
                frame = None
            else:
                self.pictures += 1
                item["image"] = frame_name(self.number)
        # Keep early decisions in sequence. Later, remove the oldest tail entries until
        # both the number of events and the more expensive picture count fit their limits.
        if self.pictures <= self.limit and len(self.early) < EARLY_EVENTS:
            self.early.append((item, frame))
        else:
            self.tail.append((item, frame))
            while sum(f is not None for _, f in self.tail) > LAST:
                self.tail.popleft()
        if not self.history or item["step"] != self.history[-1]["step"] or action != "capture":
            self.history.append({k: item[k] for k in ("n", "ms", "phase", "op", "step", "args", "result")})
        return item

    def save(self, outcome):
        """Write metadata and lossless screenshots to a temporary file, then publish the
        complete ZIP.
        """
        self.folder.mkdir(parents=True, exist_ok=True)
        name = datetime.now().strftime("AA-Run-%Y%m%d-%H%M%S-%f.zip")
        path = self.folder / name
        entries = self.early + list(self.tail)
        meta = dict(
            format=FORMAT,
            version=__version__,
            performance=snapshot(self.run),
            navigation_inputs=True,
            level=self.run.level,
            mode=self.mode,
            options=asdict(self.run.start_options),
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
            towers=[
                dict(slot=t.slot, point=t.point, maxed=t.maxed, automatic=t.automatic)
                for t in self.run.manager.towers
            ],
            farm_upgrades=dict(self.run.overview.farm_upgrades),
            team_upgrades=dict(self.run.overview.team_upgrades),
            popup_count=self.run.invites_closed,
        )
        try:
            # PNG already compresses the pixels. Store ZIP members directly so the reader
            # can limit the number of bytes it loads.
            # Close the ZIP first so its list of files is written before publication.
            with atomic_writer(path) as stream, ZipFile(stream, "w", compression=ZIP_STORED) as archive:
                archive.writestr("run.json", json.dumps(meta, indent=2))
                for item, frame in entries + list(self.evidence.values()):
                    if frame is not None:
                        with archive.open(item["image"], "w") as out:
                            frame.save(out, "PNG", compress_level=1)
        finally:
            self.early.clear()
            self.tail.clear()
            self.evidence.clear()
        return path


class RecordedActions(ABC):
    """Name each simple action once so recording and playback use identical argument order."""

    @abstractmethod
    def _send(self, name, *args):
        """Implement the action by either recording a real result or looking up a saved one."""
        ...

    def aim(self, point):
        """Move the pointer without pressing, using a fraction of the window for each axis."""
        return self._send("aim", point)

    def click(self, point):
        """Press at one point without a separate image check."""
        return self._send("click", point)

    def anchor(self):
        """Get the pointer location relative to the game window."""
        return self._send("anchor")

    def deselect(self):
        """Cancel the current unit preview."""
        return self._send("deselect")

    def portal_search(self, query):
        """Replace the search text in the active portal inventory filter."""
        return self._send("portal_search", query)

    def orbit(self, x, y):
        """Request a camera drag over the specified horizontal and vertical distances."""
        return self._send("orbit", x, y)

    def approach(self, x):
        """Request one short step toward a door seen at this horizontal fraction."""
        return self._send("approach", x)

    def menu_tick(self, point, sign):
        """Request one scroll step on a list."""
        return self._send("menu_tick", point, sign)

    def upgrade(self):
        """Request one upgrade for the selected tower."""
        return self._send("upgrade")

    def scroll(self, point, ticks):
        """Turn the wheel by a specified number of ticks at the given point."""
        return self._send("scroll", point, ticks)

    def walk_to(self, point):
        """Send a destination while Click to Move is active."""
        return self._send("walk_to", point)

    def interact(self):
        """Use the interaction key near a character in the game."""
        return self._send("interact")


class RecordDesktop(RecordedActions):
    """Record only observations already made by the live controller."""

    def __init__(self, backend, tape):
        """Wrap the live driver and record the original size before images are scaled for
        analysis.
        """
        self.backend = backend
        self.tape = tape
        self.tape.client = list(backend.box[2:])

    def __getattr__(self, name):
        """Forward the remaining driver features that have no individual event in the
        recording.
        """
        return getattr(self.backend, name)

    @property
    def last_lobby_click(self):
        """Read the hover details captured by the actual driver."""
        return self.backend.last_lobby_click

    @last_lobby_click.setter
    def last_lobby_click(self, value):
        """Clear or replace the same trace the next recorded click will read."""
        self.backend.last_lobby_click = value

    def capture(self):
        """Save the same image the worker receives, avoiding a second, slightly later
        screenshot.
        """
        frame = self.backend.capture()
        self.tape.event("capture", frame=frame)
        return frame

    def _send(self, name, *args):
        """Call the live driver once and save its result, including any camera check image."""
        value = getattr(self.backend, name)(*args)
        hover = (
            getattr(self.backend, "last_camera_frame", None) if name in ("top_down", "zoom_out") else None
        )
        self.tape.event(name, args, value, frame=hover)
        return value

    def nudge(self):
        """Let the live driver refresh hover state without recording a separate pointer
        movement.
        """
        # Physical motion at the aim target, like the nudge inside click().
        if hasattr(type(self.backend), "nudge"):
            self.backend.nudge()

    def top_down(self):
        """Request a downward camera angle and save the hover check used to allow it."""
        return self._send("top_down")

    def zoom_out(self):
        """Request a wider view and save the hover check used to allow it."""
        return self._send("zoom_out")

    def continue_list(self, point, sign, verify):
        """Record a verified scroll when the cursor is already inside the world list."""
        return self._verified_tick(self.backend.continue_list, point, sign, verify)

    def confirmed_menu_tick(self, point, sign, verify):
        """Record a scroll that checks the list after moving the pointer."""
        return self._verified_tick(self.backend.confirmed_menu_tick, point, sign, verify)

    def _verified_tick(self, send, point, sign, verify):
        """Save both the frame seen by the scroll decision and whether the scroll went ahead."""
        hover = None

        def check(image):
            """Remember the image before passing it to the original list check."""
            nonlocal hover
            hover = image
            return verify(image)

        result = send(point, sign, check)
        self.tape.event("menu_tick", (point, sign), bool(result), frame=hover)
        return result

    def confirmed_click(self, point, still_visible, *, settle=0.035, before_capture=None, right=False):
        """Preserve the image just before the button press so replay can test the same
        decision.
        """
        hover = None

        def check(f):
            """Save the hover image even when the button disappeared and the click is
            cancelled.
            """
            nonlocal hover
            hover = f
            return still_visible(f)

        options = {"before_capture": before_capture} if before_capture else {}
        if right:
            options["right"] = True
        result = self.backend.confirmed_click(point, check, settle=settle, **options)
        # Keep the original one-argument format for all existing left clicks.
        args = (point, "right") if right else (point,)
        self.tape.event("confirmed_click", args, bool(result), frame=hover)
        return result

    def lobby_click(self, point, name):
        """Keep the name of the intended control and any visible change when hovering over it."""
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
        """Save each accepted turn as a logical walk without lifting the keys.

        Only decision frames are kept. The tape holds references in memory
        and encodes pictures later, after the live movement has ended.
        """
        args = walk_args(keys, seconds, kwargs)
        if decide := kwargs.get("next_leg"):

            def record_turn(frame, elapsed):
                """Save the observation which led to the next direction."""
                nonlocal args
                turn = decide(frame, elapsed)
                if turn:
                    self.tape.event("walk", args, frame=frame, turn_after=elapsed)
                    new_keys, duration, lead = turn
                    args = walk_args(new_keys, duration, {**kwargs, "lead": lead})
                return turn

            kwargs["next_leg"] = record_turn
        result = self.backend.walk(keys, seconds, **kwargs)
        self.tape.event("walk", args, result, keys_seen=self.backend.last_walk)
        return result


def read_member(archive, name, limit):
    """Accept only a bounded, uncompressed ZIP entry and read it directly in memory."""
    info = archive.getinfo(name)
    if info.file_size > limit or info.compress_type != ZIP_STORED:
        raise ValueError("Unsupported recording member")
    return archive.read(info)


def read_manifest(archive):
    """Check the file format and the maximum event count shared by restore and replay."""
    meta = json.loads(read_member(archive, "run.json", 1_000_000))
    if (
        not isinstance(meta, dict)
        or meta.get("format") != FORMAT
        or not isinstance(meta.get("events"), list)
        or len(meta["events"]) > EARLY_EVENTS + LATE_EVENTS
    ):
        raise ValueError("Expected an AA-CLI run with recorded events.")
    return meta


def read_frame(archive, item):
    """Require the named event's own PNG at the reference size and return a standalone RGB
    image.
    """
    name = frame_name(item["n"])
    if item.get("image") != name:
        raise ValueError(f"Missing game image at event {item['n']}")
    data = read_member(archive, name, 2_000_000)
    return read_png(io.BytesIO(data), expected_size=SIZE)
