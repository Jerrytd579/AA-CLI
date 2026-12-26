"""Control the transitions between the dungeon board, rewards and battles.

farm() owns the repeat loop and the retry budget. enter_room() waits for
a recognizable screen, route() proposes a single action, and the desktop
rechecks it after moving the pointer. An active room returns control to
the same Run.play_field() used by other game modes.
"""

import numpy as np
from aa_cli.vision.field import MatchOver, blackout
from aa_cli.vision.signals import confirmed_lobby
from aa_cli.vision.results import reward_prompt
from aa_cli.navigation.party import solo_vote
from aa_cli.vision.text import key
from aa_cli.navigation.spawn import field_wave
from aa_cli.config.plan import ROOM_ORDER

from .rewards import (
    BALANCE_BOX, chest_inventory, chest_progress, chests, coin_amount,
    hoard_balance, offer_visible, shop, shrine, special, verify_purchase,
)
from .rooms import (
    ROOM_VALUES, active_card, board, board_depth, green, retry_allowed,
    room_choice, room_depth,
)
from aa_cli.vision.reading import read_key
from aa_cli.config.fixed import normalized


def decision(words, after_battle=False):
    """Choose a non-purchase board or results action when only general text is available."""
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


def entry_menu(frame, reader):
    """Shared lobby and post-boss Enter Dungeon control."""
    if (green(frame,400,386) and read_key(reader, frame,(313,370,489,406),.55)=="enterdungeon"
            and read_key(reader, frame,(84,122,378,184),.65)=="dungeonrun"):
        return "startdungeon",normalized((400, 386))



def dismiss_reward(run):
    """Dismiss a reward only while it still covers the dungeon room choices."""
    return run.desktop.confirmed_click(
        (.42, .75), lambda fresh: reward_prompt(fresh, run.reader) and not board(fresh, run.reader)
    )


def route(frame, reader, after_battle, skipped=(), note=None, order=ROOM_ORDER):
    """Recognize the current menu and return one action and point, or None to wait."""
    entry = entry_menu(frame, reader)
    if entry:
        return entry
    prize=chests(frame,reader)
    if prize or read_key(reader, frame,(155,178,355,219),.68)=="openchests":
        return prize
    offer=shrine(frame,reader)
    if offer:
        return offer
    option=shop(frame,reader,skipped,note)
    if option:
        return option
    if board(frame, reader):
        return room_choice(frame,reader,order)
    if read_key(reader, frame,(405,98,574,141),.68) == "opendungeon":
        return "opendungeon",normalized((552, 134))
    if (green(frame,320,395) and read_key(reader, frame,(267,375,374,414),.65)=="next"
            and "depth" in read_key(reader, frame,(201,215,444,244),.55)):
        return "next",normalized((362, 405))
    words = reader(frame)
    option = special(words) or decision(words,after_battle)
    if option:
        return option
    if confirmed_lobby(frame,reader):
        text = reader.line(frame,(8,415,64,433),.6)
        if key(text) == "dungeon":
            return "dungeon",normalized((35, 403))


def leave_prompt(frame, reader):
    """Confirm the last room and the specific Finish option in the exit dialog."""
    return (green(frame,320,344) and
            read_key(reader, frame,(272,237,521,279),.55)=="leavedungeon" and
            read_key(reader, frame,(265,326,375,361),.55)=="finish" and
            room_depth(frame,reader)==20)


def enter_room(run, after_battle):
    """Advance through non-combat screens until the next playable room or a confirmed finish."""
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
                read_key(run.reader, frame,(677,348,740,361),.6)=="dungeon" and
                read_key(run.reader, frame,(673,357,741,371),.6)=="inventory"):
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
                and "moneydungeon" not in read_key(run.reader, frame,(235,397,569,437),.55)
                and read_key(run.reader, frame,(405,98,574,141),.65)!="opendungeon"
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
            point = normalized((320 if empty else 480, 344))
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
            """Recheck the chosen action and any relevant balance after the pointer moves."""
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
    """Let the battle finish without using unreliable tower coordinates."""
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
                      read_key(run.reader, frame,(267,375,374,414),.65)=="next" and
                      "depth" in read_key(run.reader, frame,(201,215,444,244),.55)):
            run.frame = frame
            raise MatchOver(result or "Match results")
    raise ValueError("Dungeon results still unavailable after camera interruption")


def farm(run):
    """Play rooms under the current key budget, allowing a single verified retry after a loss."""
    from aa_cli.gameplay.errors import CameraMismatch, LobbyReturn
    while True:
        run.phase = "entry"
        run.navigating = True
        if enter_room(run, run.completed > 0 and not getattr(run,"dungeon_resume_only",False)) == "complete":
            return "Dungeon complete. Key budget reached."
        # A reconnect should resume the existing dungeon. Only clear the restriction after
        # enter_room has recognized the next field.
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
                title = read_key(run.reader, run.frame,(145,150,495,220),.50)
                if "defeat" in title or "lost" in title:
                    result = MatchOver("Defeat")
            run.save_match(result)
            run.completed += 1
            if run.mode != "repeat":
                return str(result)
            lost = any(w in str(result).lower() for w in ("defeat","lost"))
            if lost and getattr(run,"dungeon_retry",False):
                return f"Defeat at depth {run.dungeon_depth}. No further retries."
            # Record the loss before clearing per-field data. The next map visit checks
            # depth and hearts before committing to the same room.
            run.dungeon_retry = lost
            if lost:
                run.note(f"Dungeon | checking depth {run.dungeon_depth} for one retry")
            run.note(f"Dungeon room {run.completed} ended. Checking for next room")
            run.reset_match()
