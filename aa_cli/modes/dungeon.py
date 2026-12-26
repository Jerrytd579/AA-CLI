"""Dungeon navigation and in-run spending for normalized game frames."""
import re
import numpy as np
from aa_cli.vision.field import MatchOver, blackout
from aa_cli.vision.signals import confirmed_lobby
from aa_cli.vision.results import reward_prompt
from aa_cli.navigation.party import solo_vote
from aa_cli.vision.text import key
from aa_cli.navigation.spawn import field_wave
from aa_cli.config.plan import ROOM_ORDER


def decision(words, after_battle=False):
    labels = [(key(w.text), w) for w in words if .12 < w.x < .92 and .08 < w.y < .93]
    names = {label for label, _ in labels}
    # On a loss only return to the board. A retry requires a verified heart.
    if after_battle and names.intersection({"defeat","lost","youlost"}):
        returns=[(w.x,w.y) for label,w in labels if label=="returntodungeon"]
        if len(returns)==1 and not any(any(t in n for t in ("robux","buy","purchase","confirm","usekey","usedungeonkey")) for n in names):
            return "returntodungeon",returns[0]
        return None
    if any(any(term in label for term in (
            "purchase", "buy", "usekey", "usedungeonkey", "revive",
            "nohearts", "outofhearts", "nokeys", "outofkeys", "robux",
            "confirm", "defeat", "dungeoncomplete")) for label in names):
        return None
    if after_battle and names.intersection({"victory", "roomclear", "roomcleared"}):
        priority = ("nextroom", "returntodungeon", "continue")
    elif names.intersection({"dungeon", "dungeons", "dungeonmap", "dungeonrooms",
                             "choosearoom", "selectaroom", "choosenextroom"}):
        priority = ("resumedungeon", "continuerun", "combatroom", "battleroom",
                    "normalroom", "bossroom", "enterroom", "startbattle")
    else:
        return None
    for action in priority:
        points = [(w.x, w.y) for label,w in labels if label == action]
        if points:
            return action, min(points)
    return None


def board(frame, reader):
    return key(reader.line(frame,(290,182,408,201),.65)) == "dungeondepth"


def green(frame, x, y):
    r,g,b = np.asarray(frame.crop((x-60,y-10,x+60,y+10)).convert("RGB")).transpose(2,0,1)
    return ((g>140)&(r<130)&(b<105)).mean()>.35


ROOM_VALUES = {"rarechest": 200, "chest": 100, "hoard": 8, "shop": 150,
               "shrine": 4, "relic": 3, "boss": 2, "curse": -30}


ROOM_CENTERS = (245,322,400,477,555)


def active_card(frame,x):
    # Locked cards still have legible text, but their rim and art dim.
    rim = np.asarray(frame.crop((x-32,310,x+32,324)).convert("RGB"))
    tile = np.asarray(frame.crop((x-29,331,x+29,387)).convert("RGB"))
    return (rim[:,:,2]>95).sum() >= 65 and np.median(tile[:,:,2]) >= 28


def rewards(frame, reader, x):
    found = set()
    for y in (356,389,372):
        for center in ((x-16,x+17) if y!=372 else (x,x-17,x+17)):
            if y==372:
                label = frame.crop((center-17,366,center+17,379)).resize((136,52))
                name = key(reader.line(label,(0,0,136,52),.60))
            else:
                label = frame.crop((center-16,y-6,center+16,y+6)).resize((160,60))
                name = key(reader.line(label,(0,0,160,60),.48))
            # The retry hearts can cover the CHEST caption. The chest
            # itself has a burgundy body with gold or silver trim.
            r,g,b=np.asarray(frame.crop((center-13,y-22,center+13,y-6)).convert("RGB"),dtype=int).transpose(2,0,1)
            body = ((r>60)&(g<55)&(b<60)&(r>g*1.6)).sum()
            if name in {"chest","cheat","chcst"} or body>=140:
                gold = ((r>170)&(g>90)&(b<65)).sum()>20
                found.add("rarechest" if gold else "chest")
            elif name in {"curae","curse"}:
                found.add("curse")
            elif name == "rare":
                found.add("rarechest")
            elif name in ROOM_VALUES:
                found.add(name)
    return found


def room_rank(labels, order=ROOM_ORDER):
    # Compare each priority in order, then use curse and boss weights for ties.
    return (*(item in labels for item in order),
            sum(ROOM_VALUES[label] for label in labels))


def room_choice(frame, reader, order=ROOM_ORDER):
    for x in (539,411,384,337,461,616,260,694):
        if (green(frame,x,448) and
                (key(reader.line(frame,(x-72,244,x+74,275),.63))=="dungeonroom"
                 or (board(frame,reader) and key(reader.line(frame,(x-42,434,x+42,461),.65))=="enter"))):
            return "enterroom",(x/800,448/600)
        if (green(frame,x,409) and
                (key(reader.line(frame,(x-72,284,x+74,315),.68))=="dungeonroom"
                 or (board(frame,reader) and key(reader.line(frame,(x-42,394,x+42,424),.6))=="enter"))):
            return "enterroom", (x/800,409/600)
    # Green checkpoint cards can put OPEN below other rewards.
    # Activating this card leads to the save/open dialog, not a chest spend.
    if board(frame,reader):
        # The final tile has a red rim and both BOSS and OPEN badges.
        red,g,b = np.asarray(frame.crop((372,329,428,345)).convert("RGB")).transpose(2,0,1)
        if (((red>30)&(g<20)&(b<20)).mean()>.65 and
                reader.line(frame,(423,180,485,200),.50).strip()=="20/20"):
            return "openchest",(400/800,339/600)
        for x in ROOM_CENTERS:
            rim=np.asarray(frame.crop((x-32,305,x+32,325)).convert("RGB"))
            tile=np.asarray(frame.crop((x-29,331,x+29,387)).convert("RGB"))
            if (rim[:,:,1]>95).sum()<60 or np.median(tile[:,:,1])<35:
                continue
            for cx,cy in ((x-17,389),(x+17,389),(x,372),(x-17,372),(x+17,372)):
                box=(cx-18,cy-6,cx+18,cy+6)
                badge=frame.crop(box).resize((180,60))
                if key(reader.line(badge,(0,0,180,60),.52))=="open":
                    return "openchest",(x/800,339/600)
    if any(key(reader.line(frame,(378,y,422,y+16),.65))=="open" for y in (365,366,367)):
        return "openchest",(400/800,339/600)
    choices = []
    for x in ROOM_CENTERS:
        if not active_card(frame,x):
            continue
        labels = rewards(frame,reader,x)
        if labels:
            score = room_rank(labels,order)
            choices.append((score,x,labels))
    if not choices:
        for x in (322,477,400,245,555):
            if not active_card(frame,x):
                continue
            tile = np.asarray(frame.crop((x-32,329,x+32,391)),dtype=int)
            rim = np.asarray(frame.crop((x-30,317,x+30,322)))
            if ((abs(tile-[30,31,44])<5).all(axis=2).mean()>.95 and
                    (rim[:,:,2]>95).mean()>.08):
                return "emptyroom",(x/800,341/600)
    if choices:
        _,x,labels = max(choices)
        # Avoid obscuring the small reward labels with the pointer.
        return "+".join(sorted(labels)), (x/800,341/600)


def special(words):
    """Only spend clearly labeled Dungeon Hoard. Never buy entry keys."""
    labels = [(key(w.text),w) for w in words if .13<w.x<.88 and .12<w.y<.90]
    names = {n for n,_ in labels}
    def button(*options):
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


def room_depth(frame, reader):
    title = key(reader.line(frame,(155,15,650,50),.50))
    match = re.search(r"dungeonroomdepth([0-9]{1,2})(?![0-9])",title)
    return int(match[1]) if match else None


def coin_amount(frame, reader, box):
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
    names = {key(w.text) for w in words if .13<w.x<.88 and .12<w.y<.90}
    if not names & {"dungeonshop","blessingshop"}:
        return None
    amounts = [int(n[5:]) for n in names if re.fullmatch(r"hoard[0-9]{1,6}",n)]
    return amounts[0] if len(amounts)==1 else None


def verify_purchase(run,before,price,*,hoard=False):
    for delay in (.35,.45,.65,1,1):
        run.wait(delay)
        frame = run.desktop.capture()
        if hoard:
            after = hoard_balance(run.reader(frame))
        elif key(run.reader.line(frame,(190,175,316,216),.75)) == "shop":
            after = coin_amount(frame,run.reader,BALANCE_BOX)
        else:
            continue
        if after == before-price:
            run.note(f"Dungeon Shop | purchase confirmed | {before} -> {after} (-{price})")
            return
    raise ValueError("Shop purchase unconfirmed. Leaving the panel open for review.")


def offer_visible(frame,y):
    red,g,b = np.asarray(frame.crop((535,y-10,590,y+10))).transpose(2,0,1)
    return ((red>210)&(g>130)&(b<90)).mean() >= .48


def shop(frame,reader, skipped=(), note=None):
    if (key(reader.line(frame,(190,175,316,216),.75))!="shop" or
            key(reader.line(frame,(84,122,378,184),.65))!="dungeonrun"):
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
        name=key(reader.line(frame,(425,y-21,532,y-5),.53))
        effect=key(reader.line(frame,(425,y-8,534,y+9),.50))
        effect += key(reader.line(frame,(425,y+4,534,y+19),.50))
        rank = buff_priority(name, effect, depth)
        if not rank and not any(t in effect for t in ("curse","sacrifice","lose","regen","revive")):
            # Retry the entire description enlarged when split rows overlap.
            desc = frame.crop((422,y-7,535,y+20)).resize((452,108))
            retry = key(reader.line(desc,(0,0,452,108),.55))
            rank = buff_priority("", retry, depth)
            if rank:
                effect = retry
            elif not any(t in retry for t in ("curse","sacrifice","lose","regen","revive")):
                # Multi-line offers sometimes merge into a single illegible string.
                lines = []
                for top in (y-8,y+4):
                    part = frame.crop((425,top,534,top+15)).resize((436,60))
                    lines.append(key(reader.line(part,(0,0,436,60),.55)))
                effect = "".join(lines)
                rank = buff_priority("",effect,depth)
        if note:
            note(f"Dungeon Shop | row {y} | {name} {effect} | price {price} | rank {rank}")
        if rank:
            options.append((rank,y))
    if options:
        rank,y=max(options)
        return f"shop{rank}",(583/800,y/600)
    if green(frame,495,407):
        return "leaveshop",(557/800,408/600)


def shrine(frame, reader):
    if (key(reader.line(frame,(170,181,344,219),.65))!="shrine"
            or key(reader.line(frame,(84,122,378,184),.65))!="dungeonrun"):
        return None
    effects = [key(reader.line(frame,(416,y,593,y+16),.48)) for y in (244,255,298,309,352,364)]
    # An enemy regeneration curse can prevent clearing later rooms.
    risky = any(t in line for line in effects for t in ("vampir","regen","revive"))
    chest = any("chest" in line or "treasure" in line for line in effects)
    if chest and not risky and sum(bool(x) for x in effects)>=4:
        return "acceptshrine",(464/800,411/600)
    return "denyshrine",(591/800,410/600)


def chest_count(frame,reader,y):
    crop=frame.crop((376,y-7,405,y+9)).resize((145,80))
    count=key(reader.line(crop,(0,0,145,80),.56))
    if re.fullmatch(r"x?[0-9]{1,2}",count):
        return count
    return None


def chest_inventory(frame,reader):
    counts = [chest_count(frame,reader,y) for y in (336,275)]
    if all(counts):
        return tuple(int(c.lstrip("x")) for c in counts)
    return None


def chests(frame,reader):
    if key(reader.line(frame,(155,178,355,219),.68))!="openchests":
        return None
    depth = room_depth(frame, reader)
    if depth in (5, 10, 15):
        if green(frame,482,408):
            return "savechests",(553/800,407/600)
        return None
    if depth != 20:
        return None
    for kind,y in (("rare",336),("treasure",275)):
        count=chest_count(frame,reader,y)
        if count is None:
            return None
        if int(count.lstrip("x")):
            return f"open-{kind}-{count}",(583/800,(y-17)/600)
    if green(frame,482,408):
        return "finishchests",(553/800,407/600)


def entry_menu(frame, reader):
    """Shared lobby and post-boss Enter Dungeon control."""
    if (green(frame,400,386) and key(reader.line(frame,(313,370,489,406),.55))=="enterdungeon"
            and key(reader.line(frame,(84,122,378,184),.65))=="dungeonrun"):
        return "startdungeon",(400/800,386/600)



def dismiss_reward(run):
    """Dismiss a reward only while it still covers the dungeon room choices."""
    return run.desktop.confirmed_click(
        (.42, .75), lambda fresh: reward_prompt(fresh, run.reader) and not board(fresh, run.reader)
    )


def route(frame, reader, after_battle, skipped=(), note=None, order=ROOM_ORDER):
    entry = entry_menu(frame, reader)
    if entry:
        return entry
    prize=chests(frame,reader)
    if prize or key(reader.line(frame,(155,178,355,219),.68))=="openchests":
        return prize
    offer=shrine(frame,reader)
    if offer:
        return offer
    option=shop(frame,reader,skipped,note)
    if option:
        return option
    if board(frame, reader):
        return room_choice(frame,reader,order)
    if key(reader.line(frame,(405,98,574,141),.68)) == "opendungeon":
        return "opendungeon",(552/800,134/600)
    if (green(frame,320,395) and key(reader.line(frame,(267,375,374,414),.65))=="next"
            and "depth" in key(reader.line(frame,(201,215,444,244),.55))):
        return "next",(362/800,405/600)
    words = reader(frame)
    option = special(words) or decision(words,after_battle)
    if option:
        return option
    if confirmed_lobby(frame,reader):
        text = reader.line(frame,(8,415,64,433),.6)
        if key(text) == "dungeon":
            return "dungeon",(35/800,403/600)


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


def leave_prompt(frame, reader):
    return (green(frame,320,344) and
            key(reader.line(frame,(272,237,521,279),.55))=="leavedungeon" and
            key(reader.line(frame,(265,326,375,361),.55))=="finish" and
            room_depth(frame,reader)==20)


def board_depth(frame, reader):
    if board(frame,reader):
        label = reader.line(frame,(423,180,485,200),.5).replace(" ","")
        m = re.fullmatch(r"([1-9]|1[0-9]|20)/20",label)
        if m:
            return int(m[1])


def retry_allowed(frame, reader, depth):
    if not depth or board_depth(frame,reader) != depth:
        return False
    for x in ROOM_CENTERS:
        if active_card(frame,x) or (depth == 20 and x == 400):
            red,g,b = np.asarray(frame.crop((x-32,393,x+32,405)).convert("RGB")).transpose(2,0,1)
            if ((red>120)&(g<55)&(b<55)).sum() >= 28:
                return True
    return False


def enter_room(run, after_battle):
    order = getattr(getattr(run,"plan",None),"rooms",ROOM_ORDER)
    hard_stop = run.clock()+300
    deadline = run.clock() + 100
    previous = None
    key_pending = False
    retry_checked = False
    pending_chest = None
    skipped = set()
    shop_checks = 0
    launched = False
    finished = False
    awaiting_entry = False
    entered_at = None
    while run.clock() < deadline:
        frame = run.desktop.capture()
        if blackout(frame):
            run.wait(.5)
            continue
        if launched and run.clock()-entered_at < 3:
            run.wait(.4)
            continue
        if (not after_battle and solo_vote(frame,run.reader) and
                key(run.reader.line(frame,(677,348,740,361),.6))=="dungeon" and
                key(run.reader.line(frame,(673,357,741,371),.6))=="inventory"):
            run.frame,run.words = frame,run.reader(frame)
            run.prestart = True
            return
        if not awaiting_entry and not board(frame,run.reader) and reward_prompt(frame,run.reader):
            # Wave 15 remains on screen under animated reward flashes.
            # Once rewards start, never reattach to the completed field.
            after_battle = True
            dismiss_reward(run)
            run.wait(.35)
            continue
        if (not after_battle and not board(frame,run.reader) and field_wave(frame,run.reader)
                and "moneydungeon" not in key(run.reader.line(frame,(235,397,569,437),.55))
                and key(run.reader.line(frame,(405,98,574,141),.65))!="opendungeon"
                and not green(frame,320,395)):
            words = run.reader(frame)
            if launched or any("dungeon" in key(w.text) and w.y < .17 for w in words):
                run.frame, run.words = frame, words
                return
            if any("infinite" in key(w.text) and w.y < .17 for w in words):
                raise ValueError("Infinite match active. Dungeon entry withheld.")
        if awaiting_entry:
            # Finish returns directly to the same menu as the lobby button.
            # Ignore stale result controls while it animates into place.
            choice = entry_menu(frame, run.reader)
            if not choice:
                if reward_prompt(frame,run.reader):
                    dismiss_reward(run)
                run.wait(.25)
                continue
            awaiting_entry = False
            run.dungeon_clears += 1
            run.note(f"Dungeon | clear {run.dungeon_clears} confirmed at Enter Dungeon")
            if run.mode != "repeat" or run.dungeon_keys_used >= run.key_limit:
                return "complete"
            run.note("Dungeon | starting next run directly from Finish")
        elif after_battle and leave_prompt(frame,run.reader):
            # After a restart the dialog hides the counters. Cancel and reread.
            empty = finished and getattr(run,"chest_counts",None)==(0,0)
            point = ((320 if empty else 480)/800,344/600)
            if run.desktop.confirmed_click(point,lambda f: leave_prompt(f,run.reader)):
                awaiting_entry = empty
                deadline = min(hard_stop,run.clock()+100)
                run.note("Dungeon | confirmed Finish" if empty else "Dungeon | rechecking chest inventory")
                previous = None
                run.wait(1.5)
            continue
        else:
            choice = route(frame, run.reader, after_battle, skipped, run.note, order)
        if choice and key_pending and choice[0] in {"startdungeon","usekey","usedungeonkey"}:
            if run.clock()-entered_at>12:
                raise ValueError("Dungeon key request unconfirmed. No second key requested.")
            run.wait(.5)
            continue
        if (choice and choice[0] in {"dungeon","usedungeonkey","usekey","startdungeon"}
                and (finished or (after_battle and choice[0]=="startdungeon")) and run.dungeon_keys_used>=run.key_limit):
            return "complete"
        if choice and pending_chest and choice[0] != "opendungeon":
            if not chest_progress(pending_chest, choice[0]):
                if run.clock() - entered_at > 12:
                    raise ValueError("Boss chest count did not decrease. Withholding further clicks.")
                run.wait(.45)
                continue
            run.note(f"Dungeon chest verified | {pending_chest} -> {choice[0]}")
            pending_chest = None
        if choice and choice[0]=="leaveshop":
            balance = coin_amount(frame,run.reader,BALANCE_BOX)
            prices = [coin_amount(frame,run.reader,(538,y-10,570,y+10))
                      for y in (227,281,335) if y not in skipped and offer_visible(frame,y)]
            if prices and (balance is None or not all(prices) or min(prices) <= balance):
                shop_checks += 1
                if shop_checks < 3:
                    run.note("Shop | checking remaining offers after the animation")
                    run.wait(.5)
                    continue
                if not skipped or balance is None:
                    raise ValueError("No reliable remaining offer. Shop left open for review.")
                run.note("Shop | verified purchase, no other recognized upgrade")
        if choice and choice == previous and choice[0] in {
                "opendungeon","next","dungeon","savechests","finishchests","leaveshop"}:
            if run.clock()-entered_at >= 3:
                previous = None
        if not choice or choice == previous:
            run.wait(.5)
            continue
        action, point = choice
        # Some result sheets expose only "Next". A board at the same
        # depth with remaining hearts is independent evidence of a loss.
        prior_depth = getattr(run,"dungeon_depth",None)
        if (after_battle and prior_depth and not retry_checked and
                action not in ("next","opendungeon") and board(frame,run.reader)
                and retry_allowed(frame,run.reader,prior_depth)):
            if getattr(run,"dungeon_retry_played",False):
                raise ValueError(f"Two losses at depth {prior_depth}. Run preserved.")
            run.dungeon_retry = True
        if getattr(run,"dungeon_retry",False):
            if action in {"startdungeon","usedungeonkey","usekey"}:
                if not entry_menu(frame,run.reader):
                    run.wait(.35)
                    continue
                if getattr(run,"dungeon_resume_only",False) or run.dungeon_keys_used>=run.key_limit:
                    return "complete"
                run.dungeon_retry=False
                run.dungeon_retry_played=False
                run.note("Dungeon | previous run ended. Continuing within key budget")
            if board(frame,run.reader) and not retry_checked:
                depth=run.dungeon_depth or board_depth(frame,run.reader)
                if not retry_allowed(frame,run.reader,depth):
                    run.wait(.35)
                    continue
                run.dungeon_depth=depth
                retry_checked = True
                run.note(f"Dungeon | retry heart and depth {run.dungeon_depth} verified")
            if run.dungeon_retry and not retry_checked and action not in ("next","opendungeon","continue","returntodungeon","dungeon"):
                run.wait(.35)
                continue
        elif board(frame,run.reader):
            depth = board_depth(frame,run.reader)
            if depth:
                run.dungeon_depth = depth
                key_pending = False
        if action in ("savechests","finishchests") or action.startswith("open-"):
            counts = chest_inventory(frame,run.reader)
            if counts is not None:
                rare,normal=counts
                run.room_selection=f"Chests | {rare} rare, {normal} regular"
                if counts != getattr(run,"chest_counts",None):
                    run.note(run.room_selection)
                run.chest_counts=counts
            if action.startswith("open-") and counts is None:
                run.wait(.4)
                continue
            if action=="finishchests" and counts != (0,0):
                run.wait(.4)
                continue
        use_key = action in {"usedungeonkey","usekey","startdungeon"}
        if use_key and getattr(run,"dungeon_resume_only",False):
            raise ValueError("Existing Dungeon unavailable after reconnect. New key withheld.")
        if use_key and run.dungeon_keys_used >= run.key_limit:
            raise ValueError("Dungeon key limit reached. No new run started.")
        buying = action.startswith("shop") and action[4:].isdigit()
        hoard = action.startswith("buy ") and action.endswith(" hoard")
        if hoard:
            balance = hoard_balance(run.reader(frame))
            price = int(action.split()[1])
            if balance is None or price>balance:
                continue
        if buying:
            y = round(point[1]*600)
            box = (538,y-10,570,y+10)
            balance = coin_amount(frame,run.reader,BALANCE_BOX)
            price = coin_amount(frame,run.reader,box)
            if not price or balance is None or price > balance:
                continue
        def unchanged(f):
            if hoard and hoard_balance(run.reader(f)) != balance:
                return False
            if buying and (coin_amount(f,run.reader,BALANCE_BOX) != balance or
                           coin_amount(f,run.reader,box) != price):
                return False
            fresh = route(f, run.reader, after_battle, skipped, order=order)
            if (fresh and fresh[0]=="enterroom" and (action in ("openchest","emptyroom") or set(action.split("+")) <= ROOM_VALUES.keys())
                    and board(f,run.reader)):
                # Hover shows the preview before press. The card grows by
                # several pixels and its labels shift out of the OCR crop.
                x = round(point[0]*800)
                r,g,b = np.asarray(f.crop((x-48,307,x+48,315))).transpose(2,0,1)
                return bool(((g>65)&(g>r.astype(int)+25)&(g>b.astype(int)+15)).sum()>35)
            if fresh and set(action.split("+")) <= ROOM_VALUES.keys():
                # Hover changes the label position. Recheck the winning
                # card and active rim instead of requiring identical OCR.
                return (set(fresh[0].split("+")) <= ROOM_VALUES.keys()
                        and fresh[1] == point and active_card(f,round(point[0]*800)))
            return (fresh is not None and fresh[0] == action and
                    max(abs(a-b) for a,b in zip(fresh[1],point)) < .008)
        if not use_key and (action in ("openchest","emptyroom") or set(action.split("+")) <= ROOM_VALUES.keys()):
            if action != "openchest":
                x = round(point[0]*800)
                side = "left" if x < 400 else "right" if x > 400 else "center"
                run.room_selection = f"{side.title()} room | " + action.replace("rarechest","rare chest").replace("+",", ")
                run.note(run.room_selection)
            run.desktop.aim(point)
            run.wait(.32)
            preview = run.desktop.capture()
            hit = room_choice(preview,run.reader,order)
            if hit and hit[0]=="enterroom" and action!="emptyroom":
                run.note(f"Dungeon preview | {action}")
                continue
        if run.desktop.confirmed_click(point, unchanged):
            if use_key:
                key_pending = True
                run.dungeon_depth = None
                run.dungeon_retry_played = False
                run.dungeon_keys_used += 1
                run.chest_counts = None
                finished = False
                run.note(f"Dungeon key request {run.dungeon_keys_used}/{run.key_limit}")
            run.note(f"Dungeon | {action}")
            run.desktop.aim((.54,.77))
            if buying or hoard:
                verify_purchase(run,balance,price,hoard=hoard)
                shop_checks = 0
                run.dungeon_spent = getattr(run,"dungeon_spent",0)+price
                run.dungeon_purchases = getattr(run,"dungeon_purchases",0)+1
                run.room_selection = f"Shop | spent {price} coins | {balance-price} remaining"
                if buying:
                    # Offers compact upward after each confirmed debit.
                    # Retire the bottom row, never the clicked position.
                    skipped.add(max(set((227,281,335)) - skipped))
            else:
                shop_checks = 0
                skipped.clear()
            if action == "savechests":
                run.note(f"Dungeon | preserving chests at depth {room_depth(frame,run.reader)}")
            if action=="finishchests" and not finished:
                finished = True
                run.note("Dungeon | both final chest counters verified empty")
            if action.startswith("open-"):
                pending_chest = action
            previous = choice
            launched = action in {"enterroom","startbattle","nextroom"}
            entered_at = run.clock()
            deadline = min(hard_stop,entered_at+100)
            after_battle = not launched
            run.wait(1)
    raise ValueError("Dungeon room not confirmed. Check the board, keys and hearts.")


def wait_for_room_result(run):
    from aa_cli.vision.results import result_sheet
    run.note("Dungeon | camera uncertain. Waiting for room results without tower input")
    deadline = run.clock()+600
    while run.clock()<deadline:
        run.wait(1)
        frame = run.desktop.capture()
        if blackout(frame):
            continue
        result = result_sheet(frame,run.reader)
        if result or (green(frame,320,395) and
                      key(run.reader.line(frame,(267,375,374,414),.65))=="next" and
                      "depth" in key(run.reader.line(frame,(201,215,444,244),.55))):
            run.frame = frame
            raise MatchOver(result or "Match results")
    raise ValueError("Dungeon results still unavailable after camera interruption")


def farm(run):
    from aa_cli.gameplay.errors import CameraMismatch, LobbyReturn
    while True:
        run.phase = "entry"
        run.navigating = True
        if enter_room(run, run.completed > 0 and not getattr(run,"dungeon_resume_only",False)) == "complete":
            return "Dungeon complete. Key budget reached."
        run.dungeon_resume_only = False
        run.dungeon_retry_played = getattr(run,"dungeon_retry",False)
        if getattr(run,"frame",None) is not None:
            run.dungeon_depth = room_depth(run.frame,run.reader) or getattr(run,"dungeon_depth",None)
        else:
            run.dungeon_depth = getattr(run,"dungeon_depth",None)
        run.entering = run.navigating = False
        run.launched_match = True
        if run.recording is not None:
            run.recording.field_start()
        try:
            try:
                return run.play_field()
            except CameraMismatch:
                if run.mode != "repeat":
                    raise
                wait_for_room_result(run)
        except LobbyReturn:
            if run.mode != "repeat" or run.lobby_retries >= 2:
                raise
            run.lobby_retries += 1
            run.dungeon_resume_only = True
            run.note("Dungeon | reconnecting to existing run only")
            run.reset_match()
            continue
        except MatchOver as result:
            run.lobby_retries = 0
            if str(result) == "Match results":
                title = key(run.reader.line(run.frame,(145,150,495,220),.50))
                if "defeat" in title or "lost" in title:
                    result = MatchOver("Defeat")
            run.save_match(result)
            run.completed += 1
            if run.mode != "repeat":
                return str(result)
            lost = any(w in str(result).lower() for w in ("defeat","lost"))
            if lost and getattr(run,"dungeon_retry",False):
                return f"Defeat at depth {run.dungeon_depth}. No further retries."
            run.dungeon_retry = lost
            if lost:
                run.note(f"Dungeon | checking depth {run.dungeon_depth} for one retry")
            run.note(f"Dungeon room {run.completed} ended. Checking for next room")
            run.reset_match()
