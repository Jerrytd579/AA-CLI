"""Control the transitions between the dungeon board, rewards and battles.

farm() owns the repeat loop and the retry budget. enter_room() waits for
a recognizable screen, route() proposes a single action, and the desktop
rechecks it after moving the pointer. An active room returns control to
the same Run.play_field() used by other game modes.
"""

import logging

from aa_cli.config.fixed import normalized, reference_pixel
from aa_cli.config.plan import ROOM_ORDER
from aa_cli.desktop.control import active_time
from aa_cli.gameplay.goals import FarmProgress
from aa_cli.gameplay.recovery import complete_match, prepare_reentry
from aa_cli.navigation.party import solo_vote
from aa_cli.navigation.results import capture, return_lobby
from aa_cli.navigation.spawn import field_wave
from aa_cli.storage.history import save_chest
from aa_cli.vision.field import MatchOver, blackout
from aa_cli.vision.reading import FrameReader, read_key, read_letters
from aa_cli.vision.results import result_lobby, results_controls, reward_prompt
from aa_cli.vision.signals import confirmed_lobby, minimap_frame, red_cross
from aa_cli.vision.text import key

from .collection import clear_overlays
from .floor import field_floor, floor, lobby_entry, lobby_row, prompt
from .journey import Journey
from .rewards import chest_action_ready, chests, shrine, special
from .rooms import (
    board,
    board_depth,
    continue_aligned,
    depth_label,
    enter_margin,
    green,
    has_heart,
    is_room_card,
    panel_heading,
    retry_allowed,
    room_choice,
    room_depth,
    same_choice,
)
from .shop import SHOP_EXIT, Purchase, check_exit, is_purchase, shop

# These labels describe the same key request in different entry dialogs.
KEY_ACTIONS = frozenset({"startdungeon", "usekey", "usedungeonkey"})
ENTRY_CROSS = (635, 118, 705, 176)


def decision(words, after_battle=False):
    """Choose a non-purchase board or results action when only general text is available."""
    labels = [(key(w.text), w) for w in words if 0.12 < w.x < 0.92 and 0.08 < w.y < 0.93]
    names = {label for label, _ in labels}
    # On a loss only return to the board. A retry requires a verified heart.
    if after_battle and names.intersection({"defeat", "lost", "youlost"}):
        returns = [(w.x, w.y) for label, w in labels if label == "returntodungeon"]
        if len(returns) == 1 and not any(
            any(t in n for t in ("robux", "buy", "purchase", "confirm", "usekey", "usedungeonkey"))
            for n in names
        ):
            return "returntodungeon", returns[0]
        return None
    if any(
        any(
            term in label
            for term in (
                "purchase",
                "buy",
                "usekey",
                "usedungeonkey",
                "revive",
                "nohearts",
                "outofhearts",
                "nokeys",
                "outofkeys",
                "robux",
                "confirm",
                "defeat",
                "dungeoncomplete",
            )
        )
        for label in names
    ):
        return None
    if after_battle and names.intersection({"victory", "roomclear", "roomcleared"}):
        priority = ("nextroom", "returntodungeon", "continue")
    elif names.intersection(
        {
            "dungeon",
            "dungeons",
            "dungeonmap",
            "dungeonrooms",
            "choosearoom",
            "selectaroom",
            "choosenextroom",
        }
    ):
        priority = (
            "resumedungeon",
            "continuerun",
            "combatroom",
            "battleroom",
            "normalroom",
            "bossroom",
            "enterroom",
            "startbattle",
        )
    else:
        return None
    for action in priority:
        points = [(w.x, w.y) for label, w in labels if label == action]
        if points:
            return action, min(points)
    return None


def entry_menu(frame, reader):
    """The identical green button only starts a new run from the lobby."""
    if lobby_row(frame):
        return lobby_entry(frame, reader)
    if (
        green(frame, 400, 386)
        and read_key(reader, frame, (313, 370, 489, 406), 0.55) == "enterdungeon"
        and panel_heading(frame, reader) == "dungeonrun"
    ):
        if confirmed_lobby(frame, reader):
            return "startdungeon", normalized((400, 386))
        # The field copy of the menu is broken. Aim left of the white
        # cross so the pointer leaves its center visible for the recheck.
        return "closeentry", normalized((650, 148))


def dismiss_completed_menu(run, frame):
    """Close only the post-boss menu, then let the ordinary results reader take over."""
    choice = entry_menu(frame, run.reader)
    if not choice or choice[0] != "closeentry":
        return False

    def still_open(fresh):
        """A delayed lobby load or a changed panel cancels this close click."""
        return bool(red_cross(fresh, ENTRY_CROSS) and entry_menu(fresh, run.reader) == choice)

    if red_cross(frame, ENTRY_CROSS) and run.desktop.confirmed_click(choice[1], still_open):
        run.note("Dungeon | closed the completed run. Looking for Return to Lobby")
        run.wait(0.8)
    # While covered, nothing behind the panel is safe to press.
    return True


def dungeon_reward(frame, reader):
    """Check the normal reward caption and the lower positions during a Dungeon drop."""
    # A large glowing chest can push the entire caption to the bottom of
    # the 800 × 600 frame. The wave behind the animation is still readable.
    return reward_prompt(frame, reader) or any(
        read_letters(reader, frame, box, 0.60) == "clickanywheretocontinue"
        for box in ((285, 511, 515, 544), (252, 569, 549, 600), (302, 472, 500, 500))
    )


def dismiss_reward(run):
    """Dismiss a reward only while it still covers the dungeon room choices."""
    return run.desktop.confirmed_click(
        (0.42, 0.75), lambda fresh: not board(fresh, run.reader) and dungeon_reward(fresh, run.reader)
    )


def next_button(frame, reader):
    """Keep the old depth label and accept the three normal floor result sheets."""
    if not green(frame, 320, 395) or read_key(reader, frame, (267, 375, 374, 414), 0.65) != "next":
        return False
    stage = read_key(reader, frame, (201, 215, 444, 244), 0.55)
    return "depth" in stage or stage in {"dungeonfloor1", "dungeonfloor2", "dungeonfloor3"}


def route(frame, reader, after_battle, skipped=(), note=None, order=ROOM_ORDER, *, on_board=None):
    """Recognize the current menu and return one action and point, or None to wait."""
    if on_board is None:
        on_board = board(frame, reader)
    if on_board:
        return room_choice(frame, reader, order, on_board=True)
    entry = entry_menu(frame, reader)
    if entry or lobby_row(frame):
        # An unreadable center label cannot fall through to text from
        # the guide, rankings or the sidebar behind this window.
        return entry
    # These menus share a title position. A recognized but unreadable
    # inventory must never fall through to a generic Continue button.
    title = read_key(reader, frame, (155, 178, 355, 219), 0.65)
    if title in ("openchests", "shop"):
        if not continue_aligned(frame):
            return None
        if title == "openchests":
            return chests(frame, reader, title=title)
        return shop(frame, reader, skipped, note, title=title)
    if title == "shrine":
        return shrine(frame, reader, title=title)
    if read_key(reader, frame, (405, 98, 574, 141), 0.68) == "opendungeon":
        return "opendungeon", normalized((552, 134))
    if next_button(frame, reader):
        return "next", normalized((362, 405))
    words = reader(frame)
    option = special(words) or decision(words, after_battle)
    if option:
        # Text-only layouts must follow the same key policy as the
        # green entry button, including during the hover recheck.
        if option[0] in KEY_ACTIONS and not confirmed_lobby(frame, reader):
            return None
        return option
    if confirmed_lobby(frame, reader):
        text = reader.line(frame, (8, 415, 64, 433), 0.6)
        if key(text) == "dungeon":
            return "dungeon", normalized((35, 403))


def leave_prompt(frame, reader):
    """Confirm the last room and the specific Finish option in the exit dialog."""
    return (
        green(frame, 320, 344)
        and read_key(reader, frame, (272, 237, 521, 279), 0.55) == "leavedungeon"
        and read_key(reader, frame, (265, 326, 375, 361), 0.55) == "finish"
        and room_depth(frame, reader) == 20
    )


def preview_room(run, choice, order):
    """Check that hovering still highlights the intended room before selecting its card.

    A floating Enter button can disappear as soon as the mouse leaves
    the card. Select the card to keep the preview open. The next pass
    must independently recognize and verify Enter before launching.
    """
    action, point = choice
    if action != "openchest" or run.dungeon_depth == 20:
        x, _ = reference_pixel(point)
        side = "left" if x < 400 else "right" if x > 400 else "center"
        labels = (
            "Boss (20/20)"
            if action == "openchest"
            else action.replace("rarechest", "rare chest").replace("+", ", ")
        )
        run.room_selection = f"{side.title()} room | {labels}"
        run.note(run.room_selection)
    run.desktop.aim(point)
    # A Windows cursor move alone can leave Roblox's own pointer on
    # the previous control. Refresh its hover before reading the preview.
    run.desktop.nudge()
    run.wait(0.32)
    preview = run.frame = capture(run)
    hover = FrameReader(preview, run.reader)
    if board_depth(preview, hover) != run.dungeon_depth:
        return False
    hit = room_choice(preview, hover, order, on_board=True)
    return same_choice(preview, hover, choice, hit)


def record_chest(run, action):
    """Count only one Open action whose inventory debit has just been verified."""
    progress = getattr(run, "progress", None)
    if not isinstance(progress, FarmProgress):
        return
    rare = action.startswith("open-rare-")
    progress.chests += 1
    progress.rare_chests += int(rare)
    if getattr(run, "track_history", False) and run.settings is not None:
        try:
            save_chest(run, rare)
        except (OSError, TypeError, ValueError):
            logging.getLogger(__name__).warning("Could not save chest history. Continuing in memory.")


def chest_target(run):
    """Keep the normal Finish flow but prevent a fresh key after the selected goal."""
    progress = getattr(run, "progress", None)
    return isinstance(progress, FarmProgress) and progress.chest_goal_met


def enter_room(run, after_battle):
    """Advance through non-combat screens until the next playable room or a confirmed finish."""
    order = getattr(getattr(run, "plan", None), "rooms", ROOM_ORDER)
    run.desktop.last_lobby_click = None
    hard_stop = active_time(run) + 300
    deadline = active_time(run) + 100
    # The loop spans several screens between two fights. Remember the last
    # accepted action while its animation is still visible. A key or chest
    # also needs separate proof before a second request can be sent.
    previous = None
    key_pending = False
    # Keep the last fight separate from the new card shown in the GUI.
    # Selecting a card changes run.dungeon_depth before its preview opens.
    # Reading that value again would turn the preview into a second loss.
    battle_depth = getattr(run, "dungeon_depth", None) if after_battle else None
    pending_chest = None
    # A confirmed sale retires the lowest row because the offers slide up.
    # A different screen resets both pieces of shop state.
    skipped = set()
    shop_checks = 0
    launched = False
    finished = False
    awaiting_entry = False
    entered_at = None
    field_candidate = False
    while active_time(run) < deadline:
        # Require consecutive field views on attachment. A single frame
        # between two reward flashes still has the old wave and room name.
        previous_field, field_candidate = field_candidate, False
        # Keep the latest verified board for diagnostics. The last battle
        # image can still be a victory screen several menus later. This
        # shared reader also waits through a focus change before capturing.
        frame = run.frame = capture(run)
        if blackout(frame):
            run.wait(0.5)
            continue
        # A recorded or interrupted transition can still supply an older
        # frame. Consume it so replay advances to the next observation.
        if launched and active_time(run) - entered_at < 3:
            run.wait(0.4)
            continue
        # A completed field and its old wave label stay visible behind
        # the reworked map. Give the foreground priority even on restart.
        current_map = floor(frame, run.reader)
        if current_map:
            if launched:
                # A successful green Battle click briefly returns to the
                # same orange Battle screen while Roblox teleports.
                if active_time(run) - entered_at > 35:
                    raise ValueError("Dungeon teleport is unconfirmed. No second Battle click.")
                run.wait(0.4)
                continue
            # Small offers on the far right do not cover the lobby's
            # Dungeon button. Clear them only when we need the preview.
            frame = clear_overlays(run, frame)
            journey = Journey(run, current_map)
            if dialog := prompt(frame, run.reader):
                journey.dismiss_prompt(frame, dialog)
            launched = journey.advance()
            entered_at = active_time(run)
            after_battle = not launched
            deadline = min(hard_stop, entered_at + 100)
            previous = None
            key_pending = False
            continue
        on_board = board(frame, run.reader)
        # Dungeon Run is drawn over the completed battle. Its shop,
        # shrine, chest and Finish screens all leave Wave 15 visible.
        # A fresh worker has no battle history, so use the foreground here.
        can_attach = not (after_battle or awaiting_entry or on_board)
        if can_attach:
            heading = panel_heading(frame, run.reader)
            if heading in ("openchests", "dungeonerun"):
                # The popup is sliding. The reference button positions
                # and small chest counts are not reliable yet.
                run.wait(0.2)
                continue
            can_attach = heading != "dungeonrun"
        current_floor = field_floor(frame, run.reader) if can_attach else None
        if (
            can_attach
            and solo_vote(frame, run.reader)
            and (
                current_floor
                or (
                    read_key(run.reader, frame, (677, 348, 740, 361), 0.6) == "dungeon"
                    and read_key(run.reader, frame, (673, 357, 741, 371), 0.6) == "inventory"
                )
            )
        ):
            if current_floor:
                run.dungeon_floor = current_floor
                run.note(f"Dungeon | Floor {current_floor} opening vote confirmed")
            run.frame, run.words = frame, run.reader(frame)
            run.prestart = True
            return
        if not on_board and dungeon_reward(frame, run.reader):
            # Wave 15 remains on screen under animated reward flashes.
            # Once rewards start, never reattach to the completed field.
            after_battle = True
            dismiss_reward(run)
            run.wait(0.35)
            continue
        if (
            can_attach
            and field_wave(frame, run.reader)
            and "moneydungeon" not in read_key(run.reader, frame, (235, 397, 569, 437), 0.55)
            and read_key(run.reader, frame, (405, 98, 574, 141), 0.65) != "opendungeon"
            and not green(frame, 320, 395)
        ):
            if not launched and not previous_field:
                field_candidate = True
                run.wait(0.25)
                continue
            words = run.reader(frame)
            if current_floor or launched or any("dungeon" in key(w.text) and w.y < 0.17 for w in words):
                if current_floor:
                    run.dungeon_floor = current_floor
                run.frame, run.words = frame, words
                return
            if any("infinite" in key(w.text) and w.y < 0.17 for w in words):
                raise ValueError("Infinite match active. Dungeon entry withheld.")
        menu = FrameReader(frame, run.reader)
        if awaiting_entry:
            # A second copy of the Finish dialog can linger during the
            # transition. Count the clear only when a new screen arrives.
            choice = entry_menu(frame, run.reader)
            if (
                not choice
                and not confirmed_lobby(frame, run.reader)
                and not (results_controls(frame, run.reader) and result_lobby(frame, run.reader))
            ):
                run.wait(0.25)
                continue
            awaiting_entry = False
            run.dungeon_clears += 1
            run.note(f"Dungeon | clear {run.dungeon_clears} confirmed")
            choice = ("returnafterfinish", None)
        elif leave_prompt(frame, run.reader):
            # After a restart the dialog hides the counters. Cancel and reread.
            empty = finished and getattr(run, "chest_counts", None) == (0, 0)
            point = normalized((320 if empty else 480, 344))
            if run.desktop.confirmed_click(point, lambda f: leave_prompt(f, run.reader)):
                awaiting_entry = empty
                deadline = min(hard_stop, active_time(run) + 100)
                run.note("Dungeon | confirmed Finish" if empty else "Dungeon | rechecking chest inventory")
                previous = None
                run.wait(1.5)
            continue
        else:
            choice = route(frame, menu, after_battle, skipped, run.note, order, on_board=on_board)
        if choice and choice[0] in ("returnafterfinish", "closeentry"):
            # A worker can also start on the broken menu. Require the
            # completed field behind it before closing an unverified view.
            if key_pending or (
                choice[0] == "closeentry"
                and not (room_depth(frame, run.reader) == 20 or minimap_frame(frame))
            ):
                run.wait(0.35)
                continue
            if (
                run.mode != "repeat"
                or getattr(run, "dungeon_resume_only", False)
                or chest_target(run)
                or run.dungeon_keys_used >= run.key_limit
            ):
                return "complete"
            run.note("Dungeon | returning to the lobby before requesting another key")
            return_lobby(run, first=frame, dismiss=dismiss_completed_menu)
            # Only the regular lobby route can open the next run. Keep
            # the key count until its button has passed the hover check.
            run.phase = "entry"
            previous = None
            after_battle = False
            # A completed run may have spent the old deadline on its
            # entire chest inventory. The lobby begins a fresh search.
            hard_stop = active_time(run) + 300
            deadline = active_time(run) + 100
            continue
        if choice and key_pending and choice[0] in KEY_ACTIONS:
            if active_time(run) - entered_at > 12:
                raise ValueError("Dungeon key request unconfirmed. No second key requested.")
            run.wait(0.5)
            continue
        if (
            choice
            and choice[0] in (KEY_ACTIONS | {"dungeon"})
            and (finished or (after_battle and choice[0] == "startdungeon"))
            and run.dungeon_keys_used >= run.key_limit
        ):
            return "complete"
        if (
            choice
            and choice[0] != "opendungeon"
            and (
                pending_chest
                or choice[0] in ("savechests", "finishchests")
                or choice[0].startswith("open-")
            )
        ):
            if not chest_action_ready(run, frame, choice[0], pending_chest):
                if pending_chest and active_time(run) - entered_at > 12:
                    raise ValueError("Boss chest count change unconfirmed. Withholding further clicks.")
                run.wait(0.4)
                continue
            if pending_chest:
                record_chest(run, pending_chest)
                run.note(f"Dungeon chest verified | {pending_chest} -> {choice[0]}")
                pending_chest = None
        if choice == SHOP_EXIT:
            ready, shop_checks = check_exit(frame, menu, skipped, shop_checks, run.note)
            if not ready:
                run.wait(0.5)
                continue
        if not choice:
            run.wait(0.5)
            continue
        action, point = choice
        if choice == previous:
            # A delivered mouse click can still be ignored by Roblox.
            # Only retry navigation that is still visible. The board
            # stops returning actions as soon as Room selected appears.
            # Keys, purchases and Open ×1 have separate receipt checks.
            navigation = on_board or action in {
                "opendungeon",
                "next",
                "dungeon",
                "resumedungeon",
                "savechests",
                "finishchests",
                "leaveshop",
            }
            if not navigation or active_time(run) - entered_at < 3:
                run.wait(0.5)
                continue
            if on_board:
                run.note(f"Dungeon | {action} still visible. Rechecking before another click")
        use_key = action in KEY_ACTIONS
        if use_key and chest_target(run):
            if finished and run.chest_counts == (0, 0):
                return "complete"
            raise ValueError("Chest target met. Finish unconfirmed. New key withheld.")
        retry = getattr(run, "dungeon_retry", False)
        if on_board:
            # A generic Next button can hide a defeat. The same depth
            # and a remaining life on the selected room confirm a retry.
            depth = depth_label(frame, menu)
            if not depth:
                run.wait(0.35)
                continue
            if retry or depth == battle_depth:
                expected = battle_depth or getattr(run, "dungeon_depth", None) or depth
                if depth != expected or not has_heart(frame, depth, choice):
                    run.wait(0.35)
                    continue
                if getattr(run, "dungeon_retry_played", False):
                    return "defeat"
                run.dungeon_retry = True
                battle_depth = depth
            run.dungeon_depth = depth
            key_pending = False
        elif retry and use_key:
            if not entry_menu(frame, run.reader):
                run.wait(0.35)
                continue
            if getattr(run, "dungeon_resume_only", False) or run.dungeon_keys_used >= run.key_limit:
                return "complete"
        elif retry and action not in (
            "next",
            "opendungeon",
            "continue",
            "returntodungeon",
            "dungeon",
            "resumedungeon",
        ):
            run.wait(0.35)
            continue
        if use_key and getattr(run, "dungeon_resume_only", False):
            raise ValueError("Existing Dungeon unavailable after reconnect. New key withheld.")
        if use_key and run.dungeon_keys_used >= run.key_limit:
            raise ValueError("Dungeon key limit reached. No new run started.")
        purchase = None
        if is_purchase(action):
            purchase = Purchase.read(frame, menu, choice)
            if purchase is None:
                continue

        margin = None

        def unchanged(f):
            """Recheck the chosen action and any relevant balance after the pointer moves."""
            nonlocal margin
            run.frame = f
            if floor(f, run.reader):
                # The lobby sidebar and the previous wave can remain
                # visible behind a new map. Neither owns this hover.
                return False
            if margin is not None and enter_margin(f, point) != margin:
                return False
            hover = FrameReader(f, run.reader)
            if action == "opendungeon" and dungeon_reward(f, run.reader):
                return False
            if purchase and not purchase.unchanged(f, hover):
                return False
            fresh = route(f, hover, after_battle, skipped, order=order)
            if not same_choice(f, hover, choice, fresh):
                # The cursor can hide Enter while a notice covers the room
                # title. Only allow a second hover if the same highlighted
                # card still owns the original button on this exact depth.
                if (
                    margin is None
                    and on_board
                    and action == "enterroom"
                    and fresh
                    and is_room_card(fresh[0])
                    and same_choice(f, hover, fresh, choice)
                    and board_depth(f, hover) == run.dungeon_depth
                ):
                    margin = enter_margin(f, point)
                return False
            if on_board:
                if getattr(run, "dungeon_retry", False):
                    return retry_allowed(f, hover, run.dungeon_depth, fresh)
                return board_depth(f, hover) == run.dungeon_depth
            if choice == SHOP_EXIT:
                # A tooltip or animation can hide an affordable offer during
                # the hover. Recheck the visible balance and prices too.
                return check_exit(f, hover, skipped, shop_checks, run.note, hover=True)[0]
            return True

        if is_room_card(action) and not preview_room(run, choice, order):
            # A stale preview from a different room should disappear
            # before the next scan gets to consider its Enter button.
            run.desktop.aim((0.54, 0.77))
            run.wait(0.2)
            continue
        pressed = run.desktop.confirmed_click(point, unchanged)
        if not pressed and margin:
            # A failed hover sent no press. Move off the letters once and
            # require the original Enter, depth and any retry heart again.
            pressed = run.desktop.confirmed_click(margin, unchanged)
        # A delivered purchase still needs its debit.
        if pressed:
            if action == "enterroom" and getattr(run, "dungeon_retry", False):
                run.note(f"Dungeon | retry heart and depth {run.dungeon_depth} verified")
            if use_key:
                key_pending = True
                battle_depth = None
                run.dungeon_depth = None
                run.dungeon_retry = False
                run.dungeon_retry_played = False
                run.dungeon_keys_used += 1
                run.chest_counts = None
                finished = False
                run.note(f"Dungeon key request {run.dungeon_keys_used}/{run.key_limit}")
            if action == "openchest" and run.dungeon_depth == 20:
                run.note("Dungeon | selected the boss card. Checking Enter")
            else:
                run.note(f"Dungeon | {action}")
            run.desktop.aim((0.54, 0.77))
            if purchase:
                purchase.confirm(run, skipped)
            else:
                skipped.clear()
            shop_checks = 0
            if action == "savechests":
                run.note(f"Dungeon | preserving chests at depth {room_depth(frame, run.reader)}")
            if action == "finishchests" and not finished:
                finished = True
                run.note("Dungeon | both final chest counters verified empty")
            if action.startswith("open-"):
                pending_chest = action
            # A verified debit is a transition even if the next item
            # moves into the same row and earns the same priority score.
            previous = None if purchase else choice
            launched = action in {"enterroom", "startbattle", "nextroom"}
            entered_at = active_time(run)
            deadline = min(hard_stop, entered_at + 100)
            after_battle = not launched
            # During a battle launch we discard the first three seconds
            # anyway. Wait once without repeatedly copying the old room.
            run.wait(3 if launched else 1)
    raise ValueError("Dungeon room not confirmed. Check the board, keys and hearts.")


def wait_for_room_result(run):
    """Let the battle finish without using unreliable tower coordinates."""
    from aa_cli.vision.results import result_sheet

    run.note("Dungeon | camera uncertain. Waiting for room results without tower input")
    deadline = active_time(run) + 600
    while active_time(run) < deadline:
        run.wait(1)
        frame = run.desktop.capture()
        if blackout(frame):
            continue
        result = result_sheet(frame, run.reader)
        if result or next_button(frame, run.reader):
            run.frame = frame
            raise MatchOver(result or "Match results")
    raise ValueError("Dungeon results still unavailable after camera interruption")


def defeat_message(run):
    """Report a second loss consistently, whether the result or the board confirmed it."""
    current = getattr(run, "dungeon_floor", None)
    where = f"Floor {current}" if type(current) is int else f"depth {run.dungeon_depth}"
    return f"Defeat at {where}. No further retries."


def farm(run):
    """Play rooms under the current key budget, allowing a single verified retry after a loss."""
    from aa_cli.gameplay.errors import CameraMismatch, LobbyReturn

    while True:
        run.phase = "entry"
        run.navigating = True
        status = enter_room(run, run.completed > 0 and not getattr(run, "dungeon_resume_only", False))
        if status == "complete":
            progress = getattr(run, "progress", None)
            if isinstance(progress, FarmProgress) and progress.options.resource in (
                "chests",
                "rare_chests",
            ):
                run.task_complete = progress.chest_goal_met
                if run.task_complete:
                    progress.reason = "Chest goal reached"
                    return progress.earnings(run.level)
                return f"Dungeon key limit reached before chest goal | {progress.earnings(run.level)}"
            run.task_complete = True
            return "Dungeon complete. Key budget reached."
        if status == "defeat":
            return defeat_message(run)
        # A reconnect should resume the existing dungeon. Only clear the restriction after
        # enter_room has recognized the next field.
        run.dungeon_resume_only = False
        run.dungeon_retry_played = getattr(run, "dungeon_retry", False)
        if getattr(run, "frame", None) is not None:
            run.dungeon_depth = room_depth(run.frame, run.reader) or getattr(run, "dungeon_depth", None)
        else:
            run.dungeon_depth = getattr(run, "dungeon_depth", None)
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
        except LobbyReturn as interruption:
            prepare_reentry(run, interruption)
            run.dungeon_resume_only = True
            run.note("Dungeon | reconnecting to existing run only")
            continue
        except MatchOver as result:
            result = complete_match(run, result)
            if run.mode != "repeat":
                return str(result)
            lost = any(w in str(result).lower() for w in ("defeat", "lost"))
            if lost and getattr(run, "dungeon_retry", False):
                return defeat_message(run)
            # Record the loss before clearing per-field data. The next map visit checks
            # depth and hearts before committing to the same room.
            run.dungeon_retry = lost
            if lost:
                current = getattr(run, "dungeon_floor", None)
                location = f"Floor {current}" if type(current) is int else f"depth {run.dungeon_depth}"
                run.note(f"Dungeon | checking {location} for one retry")
            run.note(f"Dungeon room {run.completed} ended. Checking for next room")
            run.reset_match()
