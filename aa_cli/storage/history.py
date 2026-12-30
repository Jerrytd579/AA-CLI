"""Local summaries. No screenshots, player names or saved mouse coordinates."""

import json
from collections import deque
from datetime import datetime, timezone
from io import TextIOWrapper

from aa_cli import __version__
from aa_cli.storage.files import log_tail
from aa_cli.storage.performance import snapshot


def outcome_kind(result):
    """Only explicit result titles establish a win or a defeat."""
    name = str(result).strip().casefold().rstrip("!.")
    if name in ("victory", "win", "won"):
        return "Victory"
    if name in ("defeat", "loss", "lost"):
        return "Defeat"
    return "Unknown"


def match_record(run, result):
    """Summarize confirmed unit copies and the final outcome in one line of local history."""
    towers = run.manager.towers
    slots = {}
    for tower in towers:
        slot = getattr(tower, "slot", None)
        if slot is None:
            continue
        counts = slots.setdefault(str(slot), {"tracked": 0, "maxed": 0})
        counts["tracked"] += 1
        counts["maxed"] += int(bool(tower.maxed))
    entry = dict(
        version=__version__,
        performance=snapshot(run),
        setup=dict(getattr(run, "setup_times", {}) or {}),
        slots=slots,
        session=getattr(run, "session_id", ""),
        complete=getattr(run, "result_confirmed", None),
        time=datetime.now(timezone.utc).isoformat(timespec="seconds"),
        level="Infinity Mansion" if run.level == "Infinity Castle" else run.level,
        outcome=str(result).split("|")[0].strip()[:80],
        seconds=round(run.clock() - run.match_started, 1),
        placements=sum(run.placed.values()),
        attempts=sum(run.attempts.values()),
        maxed=sum(bool(t.maxed) for t in towers),
        tracked=len(towers),
        wave=(
            run.wave_goal
            if getattr(run, "loss_confirmed", False)
            else getattr(run, "last_wave_number", None)
        ),
        path=run.path_info.get("source", "unknown"),
        approach=getattr(run, "lane_summary", ""),
        camera_recoveries=run.camera_recoveries,
    )
    gains = getattr(run, "currency_gains", None)
    if entry["complete"] and isinstance(gains, dict):
        entry.update({name: gains[name] for name in ("gems", "gold") if name in gains})
    schedule = getattr(run.manager, "schedule", None)
    if schedule and isinstance(schedule.chains, tuple):
        entry["supports"] = {c.name: c.activations for c in schedule.chains if c.activations}
    if run.level == "Dungeon":
        entry["dungeon"] = dict(
            depth=getattr(run, "dungeon_depth", None),
            attempt=2 if getattr(run, "dungeon_retry_played", False) else 1,
            keys=getattr(run, "dungeon_keys_used", 0),
            purchases=getattr(run, "dungeon_purchases", 0),
            coins=getattr(run, "dungeon_spent", 0),
            chests=getattr(run, "chest_counts", None),
        )
    return entry


def save_match(run, result):
    """Write one ordinary result immediately, before resetting the field."""
    append_match(run.settings.root, match_record(run, result))


def append_match(root, entry):
    """One document per line keeps earlier matches readable after an interrupted final write."""
    with (root / "matches.jsonl").open("a", encoding="utf8") as stream:
        stream.write(json.dumps(entry) + "\n")


def save_chest(run, rare):
    """Store a verified opening on its own timeline row after the last battle was saved."""
    append_match(
        run.settings.root,
        {
            "time": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "session": run.session_id,
            "level": "Dungeon",
            "type": "chest",
            "chest": "rare" if rare else "regular",
        },
    )


def recent(root):
    """Format the last ten records, tolerating missing fields in older entries."""
    path = root / "matches.jsonl"
    if not path.exists():
        return "No saved matches yet."
    lines = []
    with path.open("rb") as stream:
        rows, complete = log_tail(stream)
        if not complete and len(rows) < 10:
            # A detailed support timeline can span the whole window.
            stream.seek(0)
            with TextIOWrapper(stream, encoding="utf8", errors="replace") as text:
                rows = list(deque(text, maxlen=10))
        for raw in rows[-10:]:
            try:
                row = json.loads(raw)
                if not isinstance(row, dict):
                    continue
                if row.get("type") == "chest":
                    if row.get("level") == "Dungeon" and row.get("chest") in ("rare", "regular"):
                        lines.append(f"{row['time']} | Dungeon | Opened one {row['chest']} chest")
                    continue
                row["wave"] = row.get("wave") or "?"
                row.setdefault("camera_recoveries", 0)
                slots = row.get("slots")
                detail = ""
                if isinstance(slots, dict) and slots:
                    detail = " | Max by slot " + ", ".join(
                        f"{slot}={counts['maxed']}/{counts['tracked']}"
                        for slot, counts in sorted(slots.items())
                    )
                supports = row.get("supports")
                for name, events in supports.items() if isinstance(supports, dict) else ():
                    if events and isinstance(events, list) and isinstance(events[-1], dict):
                        # An ability restart begins a new group. Count only confirmations
                        # for that group so a reset cannot make four units look like eight.
                        latest = [
                            e
                            for e in events
                            if isinstance(e, dict) and e.get("restart") == events[-1].get("restart")
                        ]
                        detail += f" | {name} Auto {sum(bool(e.get('confirmed')) for e in latest)}/4"
                        if events[-1].get("restart"):
                            detail += " after reset"
                if type(row.get("pearls")) is int:
                    detail += f" | +{row['pearls']:,} pearls"
                for name in ("gems", "gold"):
                    if type(row.get(name)) is int:
                        detail += f" | +{row[name]:,} {name}"
                dungeon = row.get("dungeon")
                if isinstance(dungeon, dict):
                    detail += (
                        " | Dungeon session | {purchases} purchases, {coins} coins spent, "
                        "{keys} key requests"
                    ).format(**dungeon)
                lines.append(
                    "{time} | {level} | {outcome} | {seconds}s | {placements} placed "
                    "in {attempts} attempts | Max {maxed}/{tracked} | Wave {wave} | Camera resets {camera_recoveries} | {path}".format(
                        **row
                    )
                    + detail
                )
            except (KeyError, ValueError, TypeError, RecursionError):
                continue
    return "\n".join(lines) or "No readable matches."
