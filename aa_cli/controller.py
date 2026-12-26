import json
import logging
import threading
from datetime import datetime, timezone
from uuid import uuid4
from .placement import PlacementSession
from .simulation import CONTEXT, SimulatedMatch

TARGETS = {"Aster": 3, "Birch": 1, "Cinder": 1, "Dune": 2}


def diagnostic(settings, frame, label, info):
    folder = settings.root / "captures"
    folder.mkdir(exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S_%fZ")
    path = folder / f"{stamp}_{label}_{uuid4().hex[:6]}.png"
    frame.save(path)
    data = {"label": label, "utc": stamp, "size": frame.size, **info}
    path.with_suffix(".json").write_text(json.dumps(data, indent=2), encoding="utf-8")
    return path


class Controller:
    """Lock serializes each offline engine transaction with user control commands."""
    def __init__(self, settings, store):
        self.settings = settings
        self.store = store
        self.lock = threading.RLock()
        self.closed = threading.Event()
        self.state = "idle"
        self.message = "No simulation started"
        self.session = None
        self.thread = threading.Thread(target=self._loop, name="aa-simulator", daemon=True)
        self.thread.start()

    def start(self, discover, manual=False):
        with self.lock:
            if self.state in ("running", "paused"):
                raise ValueError("Stop the current session before starting a new one")
            backend = SimulatedMatch(threshold=self.settings.min_similarity, margin=self.settings.min_margin)
            self.session = PlacementSession(backend, self.store, CONTEXT, TARGETS, discover)
            self.state = "paused" if manual else "running"
            self.message = "Started simulated placement " + ("discovery" if discover else "strategy")
            logging.info(self.message)
            return self.message

    def control(self, action):
        with self.lock:
            if action == "stop":
                self.state, self.message = "stopped", "Stopped by operator"
            elif action == "pause" and self.state == "running":
                self.state = "paused"
            elif action == "resume" and self.state == "paused":
                self.state = "running"
            else:
                raise ValueError(f"Cannot {action} while {self.state}")
            logging.info("control %s -> %s", action, self.state)
            return self.state

    def _step(self):
        try:
            self.message = self.session.step()
            if self.session.complete:
                self.state = "completed"
            logging.info("simulation %s", self.message)
        except Exception as exc:
            self.state, self.message = "blocked", str(exc)
            logging.exception("Simulation halted")
            try:
                path = diagnostic(self.settings, self.session.backend.screen, "sim-blocked", {"reason": str(exc), "source": "simulation"})
                self.message += f" | {path}"
            except OSError:
                logging.exception("Unable to save diagnostic")

    def step_once(self):
        with self.lock:
            if self.state != "paused":
                raise ValueError("Use demo manual or pause before step")
            self._step()
            return self.message

    def _loop(self):
        while not self.closed.wait(self.settings.tick_seconds):
            with self.lock:
                if self.state == "running":
                    self._step()

    def status(self):
        with self.lock:
            return f"Simulation: {self.state} | {self.message}"

    def team(self):
        with self.lock:
            if self.session is None:
                return "Start a demo to inspect its equipped units"
            view = self.session.backend.observe()
            rows = [f"Simulated match | cash {view.cash}"]
            for s in view.team:
                cap = self.session.caps.get(s.unit, "?")
                rows.append(f"Slot {s.number}: {s.unit:<8} {s.terrain:<6} cost {s.price:<4} placed {s.count}  cap {cap}  strategy target {TARGETS.get(s.unit, 1)}")
            return "\n".join(rows)

    def close(self):
        self.closed.set()
        self.thread.join()
