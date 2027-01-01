"""Navigate the three-floor Dungeon using previews from the live map.

The fitted overview is only an index. Clicking any icon pans the map and
replaces the preview, so each target is found again after Center. A single
selected preview is then responsible for all further checks up to the vote.
"""

from dataclasses import dataclass
from math import dist

from aa_cli.config.fixed import normalized, reference_pixel
from aa_cli.vision.signals import red_cross

from .collection import click, observe, settle
from .floor import Preview, coins, floor, preview, prompt, ready, shrine_offer
from .grid import outline, tiles
from .lineup import review

# Old profile names describe rewards. Keep those codes stable in saved plans.
REWARD = {"cursed": "rarechest", "vault": "chest", "battle": "hoard", "treasure": "relic"}


@dataclass(frozen=True)
class Room:
    """A card in its floor overview, with the exact preview we read after selecting it."""

    point: tuple[int, int]
    card: Preview

    def matches(self, other):
        """Match the room itself. Review Units can have cleared its crossed slots."""
        if not other or dist(self.point, other.point) >= 10:
            return False
        old, new = self.card, other.card
        return (
            old.board.number == new.board.number
            and old.room == new.room
            and old.stage == new.stage
            and old.action == new.action
            and old.limits.banned == new.limits.banned
            and (not new.limits.slots or old.limits.slots == new.limits.slots)
        )


def available(plan, balance):
    """Rank only implemented and permitted rooms, independent of which icons appear."""
    codes = {"hoard", "relic", "boss", "forge"}
    if plan.dungeon_curses:
        codes.add("rarechest")
    if plan.dungeon_shrines:
        codes.add("shrine")
    if plan.dungeon_assisted:
        codes.add("crossroads")
        if balance:
            codes.add("shop")
    return tuple(code for code in plan.rooms if code in codes)


def eligible(card, plan, balance):
    """Never infer permission to spend a key or accept a curse from a room's priority."""
    if not card or (card.limits.slots and not plan.dungeon_swaps):
        return False
    code = REWARD.get(card.room, card.room)
    action = {"shop": "enter", "shrine": "enter", "crossroads": "reveal"}.get(card.room, "battle")
    return code in available(plan, balance) and card.action == action


class Journey:
    """Carry only the current map through a scan. Match state stays on the shared Run."""

    def __init__(self, run, board):
        """Start on a verified floor and inherit both GUI and terminal preferences."""
        self.run = run
        self.reader = run.reader
        self.board = board
        self.plan = run.plan

    def visible(self, frame):
        """The Battle confirmation also leaves the floor label showing behind it."""
        current = floor(frame, self.reader)
        return bool(
            current
            and current.number == self.board.number
            and abs(current.menu - self.board.menu) <= 3
            and not prompt(frame, self.reader)
        )

    def dismiss_prompt(self, frame, dialog):
        """On restart, close only Start Battle so we can recheck the room and bans."""
        close = red_cross(frame, (514, 126, 590, 256))
        if not close:
            raise ValueError("Start Battle close button obscured. Battle withheld.")
        x, y = reference_pixel(close)
        if abs(x - 552) > 5 or abs(y + dialog.y - 576) > 6:
            raise ValueError("Start Battle moved. Battle withheld.")

        def same_prompt(f):
            """The pointer sits to the left of the X, leaving both diagonals visible."""
            return (
                prompt(f, self.reader) == dialog
                and floor(f, self.reader) == self.board
                and red_cross(f, (514, 126, 590, 256)) == close
            )

        self.run.note("Dungeon | rechecking the room behind Start Battle")
        frame = click(self.run, (x - 14, y), same_prompt, delay=0.32)
        settle(self.run, frame, self.visible, "Dungeon map still covered. Battle withheld.")

    def fitted(self, frame):
        """Recognize a readable map scale, measured in 800 × 600 reference pixels.

        Center reset the lobby view to 62 pixels per tile on a resumed
        floor. The Shop was offscreen. Saved complete views measured
        28 to 41 pixels, including the boards shown after a battle.
        """
        grid = outline(frame, self.board)
        return bool(grid and 22 <= grid.width <= 42)

    def fit(self):
        """Fit the whole map and park the mouse away from the room icons."""
        run = self.run
        frame = click(run, self.board.center, self.visible, delay=0.36)
        for _ in range(3):
            if self.fitted(frame):
                break
            frame = click(run, self.board.zoom_out, self.visible, delay=0.15)
        run.desktop.aim(normalized((479, self.board.menu - 44)))
        run.desktop.nudge()
        frame = settle(
            run,
            observe(run, 0.22),
            lambda f: self.visible(f) and self.fitted(f),
            "Dungeon map did not fit after centering and zooming out. No room entered.",
        )
        # The lobby panel can finish sliding by two pixels after opening.
        self.board = floor(frame, self.reader)
        return frame

    def select(self, frame, point):
        """Check the fitted icon again, then read the selected room after the map pans."""
        nearby = [p for p in tiles(frame, self.board) if dist(p, point) < 10]
        if len(nearby) != 1:
            return None
        run = self.run
        click(run, nearby[0], self.visible, delay=0.43)
        run.desktop.aim(normalized((479, self.board.menu - 44)))
        run.desktop.nudge()
        f = observe(run, 0.14)
        if not self.visible(f):
            raise ValueError("Dungeon map changed during the preview. No room entered.")
        selected = outline(f, self.board)
        if not selected or abs(selected.x - 330) > 6 or abs(selected.y - (self.board.menu - 153)) > 6:
            return None
        return preview(f, self.reader, self.board)

    def choose(self):
        """Scan playable icons, then select the best permitted room again before use."""
        run = self.run
        fitted = self.fit()
        balance = coins(fitted, self.reader, self.board)
        order = available(self.plan, balance)
        if not order:
            raise ValueError("No permitted rooms in this Dungeon plan.")
        points = tiles(fitted, self.board, prefer=order[0])
        if not points or len(points) > 36:
            raise ValueError("Dungeon grid unclear. No room entered.")
        wanted = getattr(run, "dungeon_room", None) if getattr(run, "dungeon_retry", False) else None
        if getattr(run, "dungeon_retry", False) and not wanted:
            raise ValueError("Retry room unknown. Reopen this floor to choose a new room.")
        best = None
        best_rank = len(order)
        current = None
        for i, point in enumerate(points):
            if wanted and dist(point, wanted.point) >= 10:
                continue
            frame = self.fit() if i else fitted
            current = self.select(frame, point)
            if not current:
                continue
            item = Room(point, current)
            title = f"{current.room} {current.stage}".strip()
            run.note(f"Dungeon | Floor {self.board.number} | {title} at {point}")
            if not eligible(current, self.plan, balance) or (wanted and not item.matches(wanted)):
                continue
            code = REWARD.get(current.room, current.room)
            rank = order.index(code)
            if rank < best_rank:
                best, best_rank = item, rank
            if not rank or wanted:
                break
        if best is None:
            raise ValueError(
                "No eligible Dungeon room confirmed. Check room access, curse settings and Coins."
            )
        if current != best.card or point != best.point:
            current = self.select(self.fit(), best.point)
        if current != best.card:
            raise ValueError("Selected Dungeon preview changed. No room entered.")
        return best

    def advance(self):
        """Take one confirmed map action. Only a successful Battle press starts teleport waiting."""
        run = self.run
        run.dungeon_floor = self.board.number
        room = self.choose()
        run.room_selection = f"Floor {self.board.number} · {room.card.room.title()}"
        frame = self.start(room)
        if room.card.action == "battle":
            return True
        if room.card.room == "shrine":
            self.trade(frame)
        elif room.card.room in ("shop", "crossroads"):
            self.handoff(room.card)
        return False

    def handoff(self, card):
        """Opt-in help for choices that cannot yet be verified from the room preview."""
        run = self.run
        task = "Finish shopping" if card.room == "shop" else "Choose a path"
        run.note(f"Dungeon | {task}, return to the floor map, then press F7")
        run.room_selection = f"{task} · F7 on map"
        # Only the live desktop owns the input controller. Offline recordings
        # already contain the player's next frame and must never wait for F7.
        if getattr(run.desktop, "control", None) is run.control:
            run.control.pause(True)
            run.control.checkpoint()

        def back_on_map(f):
            """The same offer is not a receipt, even if the panel slid a few pixels."""
            if not self.visible(f) or not outline(f, self.board):
                return False
            fresh = preview(f, self.reader, self.board)
            return not fresh or fresh.room != card.room

        settle(
            run,
            observe(run),
            back_on_map,
            "Return to the Dungeon map before resuming. No second room click.",
        )
        run.room_selection = ""

    def start(self, room):
        """Verify the selected preview, then handle the separate in-room confirmation."""
        run = self.run
        card = room.card

        def unchanged(f):
            """Movement, a new ban, or a covering popup all invalidate this click."""
            return self.visible(f) and preview(f, self.reader, self.board) == card

        f = click(run, card.point, unchanged, delay=0.49)
        if card.action != "battle":
            return f
        f = settle(
            run,
            f,
            lambda image: prompt(image, self.reader),
            "Start Battle dialog missing. No second Battle click.",
        )
        restore = any(
            original.element not in card.limits.banned
            for original, _ in getattr(run, "dungeon_lineup", {}).values()
        )
        if card.limits.slots or restore:
            f = review(run, f, card.limits)
        confirmation = prompt(f, self.reader)
        if not confirmation or not ready(f, self.reader, confirmation):
            raise ValueError("Dungeon team still restricted. Battle withheld.")
        run.note(f"Dungeon | Floor {self.board.number} | Battle verified | {card.stage}")
        run.dungeon_room = room
        return click(run, confirmation.battle, lambda a: ready(a, self.reader, confirmation), delay=0.65)

    def trade(self, frame):
        """Only a configured Shrine can accept a Super Curse, once per offer."""
        run = self.run
        deal = shrine_offer(frame, self.reader)
        if not deal or not self.plan.dungeon_shrines:
            raise ValueError("Shrine deal needs review. No curse accepted.")
        run.note(f"Dungeon | Shrine | {deal.treasure} | {deal.curse} | {deal.effect}")
        f = click(run, deal.point, lambda a: deal.matches(shrine_offer(a, self.reader)), delay=0.65)
        return settle(
            run,
            f,
            lambda a: self.visible(a) and not preview(a, self.reader, self.board),
            "Shrine trade unconfirmed. No second acceptance.",
        )
