"""Read offers and verify dungeon purchases, shrine choices and chest counts.

The shop can display an unreadable item name next to a readable effect.
Rank the recognized benefit and check its price against the current room
balance. A proposed choice is separate from a verified purchase. The
caller in run.py owns the input and checks what happened afterward.
"""

import re

import numpy as np

from aa_cli.vision.text import key

from .rooms import green, room_depth
from aa_cli.vision.reading import read_key
from aa_cli.config.fixed import normalized


def special(words):
    """Only spend clearly labeled Dungeon Hoard. Never buy entry keys."""
    labels = [(key(w.text),w) for w in words if .13<w.x<.88 and .12<w.y<.90]
    names = {n for n,_ in labels}
    def button(*options):
        """Find an allowed action in the current reward dialog."""
        for option in options:
            hits = [(w.x,w.y) for name,w in labels if name==option]
            if len(hits)==1:
                return option,hits[0]
    if any(any(t in n for t in ("robux","gems","revive","buykeys","quitdungeon"))
           for n in names):
        return None
    if names & {"dungeonshop","blessingshop"}:
        balances = [int(n[5:]) for n in names if re.fullmatch(r"hoard[0-9]{1,6}",n)]
        offers = []
        if len(balances)==1:
            for n,w in labels:
                price = re.fullmatch(r"buy([0-9]{1,6})hoard",n)
                if price and 0<int(price[1])<=balances[0]:
                    offers.append((int(price[1]),w.x,w.y))
        if offers:
            cost,x,y = min(offers)
            return f"buy {cost} hoard",(x,y)
        return button("leaveshop","exitshop","skip","continue")
    if names & {"shrine","dungeonshrine","relicshrine","dungeonrelic"}:
        if not any(t in n for n in names for t in ("curse","sacrifice","cost","lose")):
            action = button("rarechest","chest","claim","take","accept")
            if action:
                return action
        return button("decline","refuse","skip","leave")
    if names & {"dungeonrewards","dungeoncomplete","dungeoncleared"}:
        return button("claimall","claim","returntolobby","continue")
    if names & {"dungeon","dungeonrun","startdungeon"}:
        counts = [int(m[1]) for n in names
                  if (m:=re.fullmatch(r"(?:dungeon)?keys?([0-9]{1,4})",n))]
        if len(counts)==1 and counts[0]>0:
            return button("usedungeonkey","usekey","startdungeon")
    return None


def buff_priority(name, effect, depth):
    """Score a recognized benefit by item name or effect, considering the current depth."""
    effect = key(effect).replace("cooldoun","cooldown").replace("cooldovn","cooldown")
    effect = effect.replace("chostluck","chestluck").replace("enemyspood","enemyspeed")
    # Only rank known benefits. Boss damage moves up before the last room.
    if any(t in effect for t in ("curse", "sacrifice", "lose", "regen", "revive")):
        return 0
    if "upgradeallchests" in effect or "convertalltreasurechests" in effect:
        return 120
    # +1 Star Remnant per opened chest, including the observed low-resolution reading.
    if re.fullmatch(r"1starre[ma]nanttoeachche(?:st|af)(?:you|wou)open",effect):
        return 115
    if re.fullmatch(r"30s?placementup(?:grade|arade)(?:cost)?",effect):
        return 99
    magic = re.fullmatch(r"(50|250)[mh]agicdamage", effect)
    if magic:
        return 109 if magic[1] == "250" else 84
    if re.fullmatch(r"[0-9]{1,4}truedamage",effect):
        return 110
    if re.fullmatch(r"[0-9]{1,2}attackcooldown",effect):
        return 98 if effect.startswith("20") else 88
    if re.fullmatch(r"[0-9]{1,3}bossdamage",effect):
        return 90 if depth == 19 else 60
    if re.fullmatch(r"1[35]s?placementup(?:grade|arade)(?:cost)?", effect) or name in ("goldenbranch","goldendranch"):
        return 96
    if effect == "50physcritchance":
        return 70
    if effect == "20enemyspeed":
        return 78
    if effect == "30enemyspeed":
        return 80
    if re.fullmatch(r"[0-9]{1,2}(attack|unitdamage|alldamage)",effect):
        return 95
    if re.fullmatch(r"[0-9]{1,2}range",effect):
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
        gold = (rgb[:,:,0]>210) & (rgb[:,:,1]>150) & (rgb[:,:,2]<130)
        cols = np.flatnonzero(gold.any(axis=0))
        if not cols.size:
            return None
        crop = crop.crop((0,0,min(crop.width,int(cols[-1])+5),crop.height))
    large = crop.resize((crop.width*4,crop.height*4))
    digits = reader.line(large,(0,0,*large.size),.60).strip().replace(",", "")
    return int(digits) if re.fullmatch(r"[0-9]{1,6}", digits) else None


BALANCE_BOX = (175,415,217,434)


def hoard_balance(words):
    """Accept a single balance from a clearly identified hoard prompt."""
    names = {key(w.text) for w in words if .13<w.x<.88 and .12<w.y<.90}
    if not names & {"dungeonshop","blessingshop"}:
        return None
    amounts = [int(n[5:]) for n in names if re.fullmatch(r"hoard[0-9]{1,6}",n)]
    return amounts[0] if len(amounts)==1 else None


def verify_purchase(run,before,price,*,hoard=False):
    """Wait for the expected balance change before permitting another purchase."""
    for delay in (.35,.45,.65,1,1):
        run.wait(delay)
        frame = run.desktop.capture()
        if hoard:
            after = hoard_balance(run.reader(frame))
        elif read_key(run.reader, frame,(190,175,316,216),.75) == "shop":
            after = coin_amount(frame,run.reader,BALANCE_BOX)
        else:
            continue
        if after == before-price:
            run.note(f"Dungeon Shop | purchase confirmed | {before} -> {after} (-{price})")
            return
    raise ValueError("Shop purchase unconfirmed. Leaving the panel open for review.")


def offer_visible(frame,y):
    """Check whether the orange price area of a shop row is still visible."""
    red,g,b = np.asarray(frame.crop((535,y-10,590,y+10))).transpose(2,0,1)
    return ((red>210)&(g>130)&(b<90)).mean() >= .48


def shop(frame,reader, skipped=(), note=None):
    """Rank readable affordable offers and propose the best remaining row or the exit."""
    if (read_key(reader, frame,(190,175,316,216),.75)!="shop" or
            read_key(reader, frame,(84,122,378,184),.65)!="dungeonrun"):
        return None
    depth = room_depth(frame,reader)
    balance = coin_amount(frame,reader,BALANCE_BOX)
    if note:
        note(f"Dungeon Shop | coins {balance}")
    options = []
    for y in (227,281,335):
        if not offer_visible(frame,y):
            continue
        if y in skipped or balance is None:
            continue
        price = coin_amount(frame,reader,(538,y-10,570,y+10))
        if not price or price > balance:
            continue
        name=read_key(reader, frame,(425,y-21,532,y-5),.53)
        effect=read_key(reader, frame,(425,y-8,534,y+9),.50)
        effect += read_key(reader, frame,(425,y+4,534,y+19),.50)
        rank = buff_priority(name, effect, depth)
        if not rank and not any(t in effect for t in ("curse","sacrifice","lose","regen","revive")):
            # Retry the entire description enlarged when split rows overlap.
            desc = frame.crop((422,y-7,535,y+20)).resize((452,108))
            retry = read_key(reader, desc,(0,0,452,108),.55)
            rank = buff_priority("", retry, depth)
            if rank:
                effect = retry
            elif not any(t in retry for t in ("curse","sacrifice","lose","regen","revive")):
                # Multi-line offers sometimes merge into a single illegible string.
                lines = []
                for top in (y-8,y+4):
                    part = frame.crop((425,top,534,top+15)).resize((436,60))
                    lines.append(read_key(reader, part,(0,0,436,60),.55))
                effect = "".join(lines)
                rank = buff_priority("",effect,depth)
        if note:
            note(f"Dungeon Shop | row {y} | {name} {effect} | price {price} | rank {rank}")
        if rank:
            options.append((rank,y))
    if options:
        rank,y=max(options)
        return f"shop{rank}",normalized((583, y))
    if green(frame,495,407):
        return "leaveshop",normalized((557, 408))


def shrine(frame, reader):
    """Accept a well-supported chest benefit only when no recognized risky effect appears."""
    if (read_key(reader, frame,(170,181,344,219),.65)!="shrine"
            or read_key(reader, frame,(84,122,378,184),.65)!="dungeonrun"):
        return None
    effects = [read_key(reader, frame,(416,y,593,y+16),.48) for y in (244,255,298,309,352,364)]
    # An enemy regeneration curse can prevent clearing later rooms.
    risky = any(t in line for line in effects for t in ("vampir","regen","revive"))
    chest = any("chest" in line or "treasure" in line for line in effects)
    if chest and not risky and sum(bool(x) for x in effects)>=4:
        return "acceptshrine",normalized((464, 411))
    return "denyshrine",normalized((591, 410))


def chest_count(frame,reader,y):
    """Enlarge one inventory count and reject ambiguous or malformed values."""
    crop=frame.crop((376,y-7,405,y+9)).resize((145,80))
    count=read_key(reader, crop,(0,0,145,80),.56)
    if re.fullmatch(r"x?[0-9]{1,2}",count):
        return count
    return None


def chest_inventory(frame,reader):
    """Read the two remaining chest totals together for the final exit check."""
    counts = [chest_count(frame,reader,y) for y in (336,275)]
    if all(counts):
        return tuple(int(c.lstrip("x")) for c in counts)
    return None


def chests(frame,reader):
    """Save at intermediate checkpoints and open rare then ordinary chests at the boss."""
    if read_key(reader, frame,(155,178,355,219),.68)!="openchests":
        return None
    depth = room_depth(frame, reader)
    # Saving keeps earlier chests available for later reward improvements. An unknown depth
    # cannot authorize opening them.
    if depth in (5, 10, 15):
        if green(frame,482,408):
            return "savechests",normalized((553, 407))
        return None
    # At the final checkpoint even an unreadable counter must block Finish. A missing digit
    # could still represent a chest.
    if depth != 20:
        return None
    for kind,y in (("rare",336),("treasure",275)):
        count=chest_count(frame,reader,y)
        if count is None:
            return None
        if int(count.lstrip("x")):
            return f"open-{kind}-{count}",normalized((583, y - 17))
    if green(frame,482,408):
        return "finishchests",normalized((553, 407))


def chest_progress(previous, current):
    """Require a decrease before another boss chest click."""
    if not previous or not previous.startswith("open-"):
        return True
    if current == "finishchests":
        return True
    if not current.startswith("open-"):
        return False
    _, kind, count = previous.split("-")
    _, new_kind, remaining = current.split("-")
    if kind != new_kind:
        return kind == "rare" and new_kind == "treasure"
    return int(remaining.lstrip("x")) < int(count.lstrip("x"))
