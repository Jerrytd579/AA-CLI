"""Single-action transaction with explicit evidence; independent of the UI transport."""
from dataclasses import dataclass
from enum import StrEnum
from typing import Protocol


class Outcome(StrEnum):
    PLACED = "placed"
    UNIT_CAP = "unit-specific cap"
    POOR = "insufficient funds"
    TERRAIN = "invalid terrain"
    OVERLAP = "overlap"
    RESTRICTED = "placement restriction"
    UNKNOWN = "unverified"


@dataclass(frozen=True)
class Slot:
    number: int
    unit: str
    terrain: str
    price: int
    count: int


@dataclass(frozen=True)
class Observation:
    match: str
    frame: int
    state: str
    cash: int
    team: tuple[Slot, ...]


@dataclass(frozen=True)
class Feedback:
    match: str
    frame: int
    slot: int
    outcome: Outcome


class Backend(Protocol):
    def observe(self) -> Observation: ...
    def place(self, slot: int, terrain: str, site: int) -> Feedback: ...
    def wait_income(self) -> None: ...


class Uncertain(RuntimeError):
    pass


class PlacementSession:
    def __init__(self, backend: Backend, store, context, targets, discover=False):
        self.backend = backend
        self.store = store
        self.context = context
        self.discover = discover
        self.targets = dict(targets)
        self.caps = {} if discover else store.limits(context)
        self.complete = False
        self.slot_index = 0
        self.next_site = 0
        self.site_failures = self.waits = self.steps = 0
        self.start = backend.observe()
        self.identity = self.roster(self.start)
        self.last = self.start

    @staticmethod
    def roster(view):
        return tuple((s.number, s.unit, s.price, s.terrain) for s in view.team)

    def check(self, view):
        if view.state != "match" or view.match != self.start.match or self.roster(view) != self.identity:
            raise Uncertain("Match or team identity changed, or the match screen is unknown")
        if not view.team or any(s.unit == "unknown" or s.price <= 0 or s.count < 0 for s in view.team):
            raise Uncertain("Missing unit identity, price or count")
        if len({s.unit for s in view.team}) != len(view.team) or len({s.number for s in view.team}) != len(view.team):
            raise Uncertain("Cannot attribute placements to distinct equipped units")

    def advance(self, message):
        self.slot_index += 1
        self.site_failures = self.waits = 0
        self.complete = self.slot_index >= len(self.start.team)
        return message

    def step(self):
        if self.complete:
            return "Complete"
        self.steps += 1
        if self.steps > 100:
            raise Uncertain("Session action budget exhausted")
        before = self.backend.observe()
        self.check(before)
        if before.frame < self.last.frame:
            raise Uncertain("Frame sequence moved backwards")
        if tuple(s.count for s in before.team) != tuple(s.count for s in self.last.team):
            raise Uncertain("Unit counts changed outside the placement transaction")
        slot = before.team[self.slot_index]
        # A strategic target is independent of a unit's observed legal maximum.
        desired = self.targets.get(slot.unit, 1)
        target = None if self.discover else min(desired, self.caps.get(slot.unit, desired))
        if target is not None and slot.count >= target:
            return self.advance(f"{slot.unit}: strategy target {target} reached")
        if before.cash < slot.price:
            self.waits += 1
            if self.waits > 4:
                raise Uncertain(f"{slot.unit}: funds did not recover within four income checks")
            self.backend.wait_income()
            return f"{slot.unit}: waiting for income ({before.cash}/{slot.price})"

        receipt = self.backend.place(slot.number, slot.terrain, self.next_site)
        self.next_site += 1
        after = self.backend.observe()
        self.check(after)
        if (receipt.match != before.match or receipt.slot != slot.number or
                not before.frame < receipt.frame <= after.frame):
            raise Uncertain("Stale or mismatched placement feedback")
        changes = [new.count - old.count for old, new in zip(before.team, after.team)]
        expected_changes = [0] * len(changes)
        if receipt.outcome == Outcome.PLACED:
            expected_changes[self.slot_index] = 1
        if changes != expected_changes:
            raise Uncertain("Feedback disagrees with observed unit counts")
        self.last = after
        if receipt.outcome == Outcome.PLACED:
            self.site_failures = self.waits = 0
            return f"{slot.unit}: verified placement {slot.count + 1}"
        if receipt.outcome == Outcome.UNIT_CAP and slot.count > 0:
            self.store.remember(self.context, slot.unit, slot.count)
            self.caps[slot.unit] = slot.count
            return self.advance(f"{slot.unit}: confirmed cap {slot.count}")
        if receipt.outcome in (Outcome.TERRAIN, Outcome.OVERLAP):
            self.site_failures += 1
            if self.site_failures < 3:
                return f"{slot.unit}: {receipt.outcome}, trying a different site"
        raise Uncertain(f"{slot.unit}: {receipt.outcome}; no limit inferred")
