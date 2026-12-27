"""Read and verify a Dungeon shop offer before accounting for a purchase.

The visible menu can contain three rows of name, effect and price, or a
text-only Dungeon Hoard dialog. shop() ranks the rows. A Purchase keeps
the price and balance from before the hover. The room loop verifies them
before allowing the click. Only a matching debit updates the run totals.
"""

import re
from dataclasses import dataclass

import numpy as np

from aa_cli.config.fixed import normalized, reference_pixel
from aa_cli.vision.reading import read_key
from aa_cli.vision.text import key

from .rooms import green, panel_heading, room_depth

# Each row is identified by its vertical center in the reference picture.
OFFER_ROWS = (227, 281, 335)
BALANCE_BOX = (175, 415, 217, 434)
SHOP_EXIT = ("leaveshop", normalized((557, 408)))


def price_box(y):
    """Locate the price for a row, stopping before the coin icon."""
    return (538, y - 10, 570, y + 10)


def buff_priority(name, effect, depth):
    """Score a recognized benefit by item name or effect, considering the current depth."""
    effect = key(effect).replace("cooldoun", "cooldown").replace("cooldovn", "cooldown")
    effect = effect.replace("chostluck", "chestluck").replace("enemyspood", "enemyspeed")
    # Only rank known benefits. Boss damage moves up before the last room.
    if any(t in effect for t in ("curse", "sacrifice", "lose", "regen", "revive")):
        return 0
    if "upgradeallchests" in effect or "convertalltreasurechests" in effect:
        return 120
    # +1 Star Remnant per opened chest, including the observed low-resolution reading.
    if re.fullmatch(r"1starre[ma]nanttoeachche(?:st|af)(?:you|wou)open", effect):
        return 115
    if re.fullmatch(r"30s?placementup(?:grade|arade)(?:cost)?", effect):
        return 99
    magic = re.fullmatch(r"(50|250)[mh]agicdamage", effect)
    if magic:
        return 109 if magic[1] == "250" else 84
    if re.fullmatch(r"[0-9]{1,4}truedamage", effect):
        return 110
    if re.fullmatch(r"[0-9]{1,2}attackcooldown", effect):
        return 98 if effect.startswith("20") else 88
    if re.fullmatch(r"[0-9]{1,3}bossdamage", effect):
        return 90 if depth == 19 else 60
    if re.fullmatch(r"1[35]s?placementup(?:grade|arade)(?:cost)?", effect) or name in (
        "goldenbranch",
        "goldendranch",
    ):
        return 96
    if effect == "50physcritchance":
        return 70
    if effect == "20enemyspeed":
        return 78
    if effect == "30enemyspeed":
        return 80
    if re.fullmatch(r"[0-9]{1,2}(attack|unitdamage|alldamage)", effect):
        return 95
    if re.fullmatch(r"[0-9]{1,2}range", effect):
        return 85
    if name.startswith("speedyboot") or "20attackcooldown" in effect:
        return 98
    if name == "dagger" or effect.startswith("15attack"):
        return 95
    if name == "longbow" or effect.startswith("30range"):
        return 85
    if name == "fishhook" or "chestluck" in effect:
        return 100
    if name.startswith("glacialax") or "reduceenemyspeed" in effect:
        return 80
    if name.endswith("scythe") and name.startswith(("reaper", "roaper", "roapor")):
        return 90 if depth == 19 else 60
    if "increaseunitdamage" in effect or "increasealldamage" in effect:
        return 70
    return 0


def coin_amount(frame, reader, box):
    """Read one amount in dungeon currency from the requested rectangle."""
    crop = frame.crop(box)
    if box == BALANCE_BOX:
        # The chest slides left as the balance shrinks. Its rim can read as 0.
        rgb = np.asarray(crop)
        gold = (rgb[:, :, 0] > 210) & (rgb[:, :, 1] > 150) & (rgb[:, :, 2] < 130)
        cols = np.flatnonzero(gold.any(axis=0))
        if not cols.size:
            return None
        crop = crop.crop((0, 0, min(crop.width, int(cols[-1]) + 5), crop.height))
    large = crop.resize((crop.width * 4, crop.height * 4))
    digits = reader.line(large, (0, 0, *large.size), 0.60).strip().replace(",", "")
    return int(digits) if re.fullmatch(r"[0-9]{1,6}", digits) else None


def hoard_balance(words):
    """Accept a single balance from a clearly identified hoard prompt."""
    names = {key(w.text) for w in words if 0.13 < w.x < 0.88 and 0.12 < w.y < 0.90}
    if not names & {"dungeonshop", "blessingshop"}:
        return None
    amounts = [int(n[5:]) for n in names if re.fullmatch(r"hoard[0-9]{1,6}", n)]
    return amounts[0] if len(amounts) == 1 else None


def verify_purchase(run, before, price, *, hoard=False):
    """Wait for the expected balance change before permitting another purchase."""
    for delay in (0.35, 0.45, 0.65, 1, 1):
        run.wait(delay)
        frame = run.desktop.capture()
        if hoard:
            after = hoard_balance(run.reader(frame))
        elif read_key(run.reader, frame, (190, 175, 316, 216), 0.75) == "shop":
            after = coin_amount(frame, run.reader, BALANCE_BOX)
        else:
            continue
        if after == before - price:
            run.note(f"Dungeon Shop | purchase confirmed | {before} -> {after} (-{price})")
            return
    raise ValueError("Shop purchase unconfirmed. Leaving the panel open for review.")


def offer_visible(frame, y):
    """Check whether the orange price area of a shop row is still visible."""
    red, g, b = np.asarray(frame.crop((535, y - 10, 590, y + 10))).transpose(2, 0, 1)
    return ((red > 210) & (g > 130) & (b < 90)).mean() >= 0.48


def empty_shelf(frame):
    """Distinguish a sold-out shop from a row whose price failed to read.

    In the 800 × 600 menu the sold-out panel is dark except for the
    scrollbar on its right. Even a single item adds a bright icon, text
    and a coin button. Ignore a few stray pixels from the pointer.
    """
    shelf = np.asarray(frame.crop((381, 202, 598, 366)).convert("RGB"))
    return (shelf.max(axis=2) > 135).mean() < 0.01


def shop(frame, reader, skipped=(), note=None, *, title=None):
    """Rank readable affordable offers and propose the best remaining row or the exit."""
    if title is None:
        title = read_key(reader, frame, (190, 175, 316, 216), 0.75)
    if title != "shop" or panel_heading(frame, reader) != "dungeonrun":
        return None
    depth = room_depth(frame, reader)
    balance = coin_amount(frame, reader, BALANCE_BOX)
    if note:
        note(f"Dungeon Shop | coins {balance}")
    options = []
    for y in OFFER_ROWS:
        if not offer_visible(frame, y):
            continue
        if y in skipped or balance is None:
            continue
        price = coin_amount(frame, reader, price_box(y))
        if not price or price > balance:
            continue
        name = read_key(reader, frame, (425, y - 21, 532, y - 5), 0.53)
        effect = read_key(reader, frame, (425, y - 8, 534, y + 9), 0.50)
        effect += read_key(reader, frame, (425, y + 4, 534, y + 19), 0.50)
        rank = buff_priority(name, effect, depth)
        if not rank and not any(t in effect for t in ("curse", "sacrifice", "lose", "regen", "revive")):
            # Retry the entire description enlarged when split rows overlap.
            desc = frame.crop((422, y - 7, 535, y + 20)).resize((452, 108))
            retry = read_key(reader, desc, (0, 0, 452, 108), 0.55)
            rank = buff_priority("", retry, depth)
            if rank:
                effect = retry
            elif not any(t in retry for t in ("curse", "sacrifice", "lose", "regen", "revive")):
                # Multi-line offers sometimes merge into a single illegible string.
                lines = []
                for top in (y - 8, y + 4):
                    part = frame.crop((425, top, 534, top + 15)).resize((436, 60))
                    lines.append(read_key(reader, part, (0, 0, 436, 60), 0.55))
                effect = "".join(lines)
                rank = buff_priority("", effect, depth)
        if note:
            note(f"Dungeon Shop | row {y} | {name} {effect} | price {price} | rank {rank}")
        if rank:
            options.append((rank, y))
    if options:
        rank, y = max(options)
        return f"shop{rank}", normalized((583, y))
    if green(frame, 495, 407):
        return SHOP_EXIT


def is_purchase(action):
    """Only two action formats represent in-run spending. Entry keys are separate."""
    return (action.startswith("shop") and action[4:].isdigit()) or (
        action.startswith("buy ") and action.endswith(" hoard")
    )


@dataclass(frozen=True)
class Purchase:
    """The amounts that must still match when the pointer arrives at a shop button."""

    balance: int
    price: int
    box: tuple | None  # Hoard prices are part of the button label, with no separate price crop.

    @classmethod
    def read(cls, frame, reader, choice):
        """Read the selected row again and return None if the price cannot be afforded."""
        action, point = choice
        if action.startswith("buy "):
            balance = hoard_balance(reader(frame))
            price = int(action.split()[1])
            box = None
        else:
            _, y = reference_pixel(point)
            box = price_box(y)
            balance = coin_amount(frame, reader, BALANCE_BOX)
            price = coin_amount(frame, reader, box)
        if not price or balance is None or price > balance:
            return None
        return cls(balance, price, box)

    def unchanged(self, frame, reader):
        """Require the same funds and row price. The route check also compares button text."""
        if self.box is None:
            return hoard_balance(reader(frame)) == self.balance
        return (
            coin_amount(frame, reader, BALANCE_BOX) == self.balance
            and coin_amount(frame, reader, self.box) == self.price
        )

    def confirm(self, run, skipped):
        """Wait for the debit, then total it once and retire the last visible shop row."""
        verify_purchase(run, self.balance, self.price, hoard=self.box is None)
        run.dungeon_spent = getattr(run, "dungeon_spent", 0) + self.price
        run.dungeon_purchases = getattr(run, "dungeon_purchases", 0) + 1
        run.room_selection = f"Shop | spent {self.price} coins | {self.balance - self.price} remaining"
        if self.box is not None:
            # After a sale, rows slide upward. The clicked row can now hold
            # another item. Only the row at the bottom has disappeared.
            skipped.add(max(set(OFFER_ROWS) - skipped))


def check_exit(frame, reader, skipped, checks, note, *, hover=False):
    """Return whether to leave and the number of ambiguous checks on this shop visit.

    An unreadable or affordable price is a reason to wait for another
    picture. After repeated ambiguous reads, keep a shop with no confirmed
    purchases open for inspection.
    """
    balance = coin_amount(frame, reader, BALANCE_BOX)
    prices = [
        coin_amount(frame, reader, price_box(y))
        for y in OFFER_ROWS
        if y not in skipped and offer_visible(frame, y)
    ]
    # A sliding panel can hide the prices and the balance together.
    # Missing evidence is never a reason to abandon a shop on entry.
    uncertain = balance is None or (not prices and not skipped and not empty_shelf(frame))
    if uncertain or (prices and (not all(prices) or min(prices) <= balance)):
        if hover:
            # Returning False restarts the regular checks on a fresh
            # frame. Only a confirmed sale can justify passing over an
            # unrecognized offer after the three normal checks.
            return not uncertain and bool(skipped) and checks >= 3, checks
        checks += 1
        if checks < 3:
            note("Shop | checking remaining offers after the animation")
            return False, checks
        if not skipped or balance is None:
            raise ValueError("No reliable remaining offer. Shop left open for review.")
        note("Shop | verified purchase, no other recognized upgrade")
    return True, checks
