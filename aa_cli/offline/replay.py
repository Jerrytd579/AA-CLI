"""Check a recording with the current controller without sending game input.

Playback answers the same calls as a desktop driver. If the controller
asks for the wrong action, the next image would describe a different game
state. Stop there and report the event, even if later pictures are present.
A long loading screen can also leave a separate, explicit match checkpoint.
"""

import math
import threading
from zipfile import BadZipFile, ZipFile

from aa_cli.config.commands import RunOptions
from aa_cli.config.fixed import SIZE
from aa_cli.config.plan import Plan
from aa_cli.storage.recording import RecordedActions, event_args, read_frame, read_manifest, walk_args


class ReplayEnd(Exception):
    """The available evidence ended or the current controller chose a different action."""

    pass


class Playback(RecordedActions):
    """No live backend. On divergence stop instead of inventing the next screen."""

    def jump(self):
        """Like nudge, this transient input leaves no action in the tape."""

    def nudge(self):
        """The recorded capture already includes the physical cursor motion."""

    def __init__(self, archive, meta):
        """Use recorded events, original client size and an independent clock for this replay
        segment.
        """
        self.archive = archive
        self.navigation_inputs = meta.get("navigation_inputs", False)
        self.steps = iter(meta["events"])
        self.n = meta.get("offset", 0)
        self.joined = meta.get("resume_joined", False)
        self.clock = 0.0
        self.last_walk = None
        self.last_lobby_click = None
        self.box = (0, 0, *(meta.get("client") or SIZE))
        self.inputs = 0
        self.frames = 0

    def guard(self):
        """No window can steal focus during offline playback."""
        pass

    def wait(self, delay):
        """Advance simulated time without sleeping or depending on the speed of this computer."""
        self.clock += delay

    def _event(self, name, args=()):
        """Match the next recorded action, its order and its arguments before returning the
        saved result.
        """
        item = next(self.steps, None)
        if not item:
            raise ReplayEnd("End of recorded sequence")
        if item["n"] != self.n + 1:
            raise ReplayEnd("End of contiguous recording. Later screenshots are included for inspection.")
        expected = item["args"]
        actual = event_args(args)
        ok = name == item["op"] and len(actual) == len(expected)
        if ok:
            for a, b in zip(actual, expected):
                if isinstance(a, list) and isinstance(b, list):
                    # Coordinates are fractions of the client. Permit a small shift from
                    # pixel rounding or text recognition. Keys and other arguments must
                    # match exactly.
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
        """Decode the picture for the accepted event and count the frames actually used."""
        if not item.get("image"):
            raise ReplayEnd(f"Missing game image at event {self.n}")
        image = read_frame(self.archive, item)
        self.frames += 1
        return image

    def capture(self):
        """Supply the image the live controller saw when it asked for its next screenshot."""
        return self._frame(self._event("capture"))

    def _check_hover(self, actual, expected):
        """Stop if today's reader would take a different action from the one recorded."""
        if actual != expected:
            raise ReplayEnd(f"Hover verification changed at event {self.n}")

    def confirmed_menu_tick(self, point, sign, verify):
        """Recheck the list against the recorded hover image when the format includes one."""
        item = self._event("menu_tick", (point, sign))
        if "image" not in item:
            return item["result"] is not False  # A 0.14 recording has no menu hover.
        result = bool(verify(self._frame(item)))
        self._check_hover(result, item["result"])
        return result

    continue_list = confirmed_menu_tick

    def confirmed_click(self, point, still_visible, *, settle=0.035, before_capture=None, right=False):
        """Run the current button check on the saved frame before accepting the recorded
        click.
        """
        if before_capture:
            before_capture()
        item = self._event("confirmed_click", (point, "right") if right else (point,))
        result = bool(still_visible(self._frame(item)))
        self._check_hover(result, item["result"])
        return result

    def walk(self, keys, seconds, **kwargs):
        """Recompute turns from saved frames. Older walks end after one event."""
        item = self._event("walk", walk_args(keys, seconds, kwargs))
        while "turn_after" in item:
            decide = kwargs.get("next_leg")
            turn = decide(self._frame(item), item["turn_after"]) if decide else None
            if not turn:
                raise ReplayEnd(f"Walk stopped before recorded turn at event {self.n}")
            keys, seconds, kwargs["lead"] = turn
            item = self._event("walk", walk_args(keys, seconds, kwargs))
        self.last_walk = item.get("keys_seen")
        return item["result"]

    def _camera(self, name):
        """Apply the same pre-movement image check the live controller uses."""
        item = self._event(name)
        if "image" in item:
            allowed = self.camera_check(self._frame(item))
            self._check_hover(allowed, item["result"] is not False)
        return item["result"]

    def top_down(self):
        """Check whether the recorded camera drag would still be allowed."""
        return self._camera("top_down")

    def zoom_out(self):
        """Check whether the recorded zoom would still be allowed."""
        return self._camera("zoom_out")

    def _send(self, name, *args):
        """Return a saved action result without connecting to the operating system."""
        # Older recordings forwarded these three calls without adding an
        # event. Their next screenshot already shows the effect of the input.
        if not self.navigation_inputs and name in ("walk_to", "scroll", "interact"):
            return None
        return self._event(name, args)["result"]

    def lobby_click(self, point, name):
        """Match both the coordinates and the intended name of the lobby button."""
        return self._send("lobby_click", point, name)


def recorded_mode(meta):
    """Recover the original Play or Repeat decision without running arbitrary commands.

    Older Summer recordings sometimes begin on a previous match's results.
    Play stops on that first capture. Only Repeat takes a second capture
    in the replay phase before opening the next match. A gap or a results
    screen later in the recording cannot establish the starting command.
    """
    if "mode" in meta:
        if meta["mode"] not in ("play", "repeat"):
            raise ValueError("Expected Play or Repeat in the recording.")
        return meta["mode"]
    opening = [(e.get("n"), e.get("op"), e.get("phase")) for e in meta["events"][:2]]
    if meta["level"] == "Summer Hunt" and opening == [(1, "capture", "entry"), (2, "capture", "replay")]:
        return "repeat"
    return "play"


def replay(path, settings, reader=None):
    """Run the usual match logic against saved evidence, reporting where the two runs diverge."""
    from aa_cli.gameplay.live import Run
    from aa_cli.vision.field import MatchOver
    from aa_cli.vision.reading import Reader

    try:
        with ZipFile(path) as archive:
            meta = read_manifest(archive)
            result = "".join(c for c in str(meta.get("outcome", "unknown"))[:300] if c.isprintable())
            if not meta["events"]:
                return f"No game frames were captured. Original result | {result}"
            # A long trip through the lobby can fill the recording budget. The recorder can
            # mark the first playable frame as a second starting point.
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
            # The opening and field checkpoint belong to the same match.
            # Validate their shared, immutable plan before loading the OCR model.
            plan = Plan.from_commands(meta.get("plan", []))
            options = RunOptions.from_recording(meta.get("options", {}))
            mode = recorded_mode(meta)
            engine = reader if reader is not None else Reader()
            reports = [f"Original result | {result}"]
            for title, section in parts:
                backend = Playback(archive, section)
                run = Run(settings, meta["level"], threading.Event(), mode=mode, options=options, plan=plan)
                run.placements_only = meta.get("placements_only") is True
                # Replace both the delay and the time source. A five-second wait advances
                # the recorded clock without blocking the person inspecting the file.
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
