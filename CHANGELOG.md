# Changelog

## 0.96.5

- Count Summer pearls once from matching numbers beside XP and under Wave. If the summary is unclear, allow up to four views of the same Replay row and require two matching payouts. Keep scenery and gem icons out of the number read.
- Reset the Next button guard for each completed match. Finish run and a goal reached after a replay can now collect that match’s rewards without requesting another match.
- Show the exact pearl subtotal and the number of missed payouts during play, in resumed queues, in Stats and in exports. Only verified amounts count. Keep one small local crop of the most recent unreadable Replay amount for diagnosis.

## 0.96.4

- Double-click `AA-CLI.pyw` to open the companion without a console. Only first launches and updates show a small progress window. Windows reports startup failures in a dialog and stores installation output in `reports/setup.log`.
- Share environment and installed-version checks with the terminal launcher. Keep the existing command scripts for terminal use and old shortcuts.

## 0.96.3

- Move Sky into the Portal list and make `portal Sky` work for Once, Repeat and saved queues. Existing `other Sky Portal` queue entries upgrade when loaded.
- Handle the tooltip over Inventory and the full-height Portal Analysis panel. Recheck the portal name, green Use button and hover position before any use. Preserve the separate Select check for results.

## 0.96.2

- Give the Windows companion its own taskbar identity and supply both large and small versions of the header logo. The taskbar icon changes with the selected theme.
- Keep the taskbar button when the companion switches to a borderless layout on a short display. The player keeps its own icon and window style.

## 0.96.1

- If the previous Explosion Mage’s confirmation is still visible, briefly recheck the selected copy before giving up that turn. A clear panel starts immediately. A vote, a different unit or a persistent message still blocks the click.
- Cover both placement handoffs. The first Mage receives a target before another copy and the last receives one before upgrades, subject to the same on-screen checks.

## 0.96.0

- Open Team order or Unit rules directly from Run. The Team tab groups upgrades, placement and unit rules. Terrain hints explain how Water Goddess finds green platforms.
- Keep named teams together in Profiles. Selecting a name previews its settings, and Load profile applies them. Summer card priority and Dungeon room and reserve settings now open from their game modes.
- Choose Repeat to open Stop limits. Only applicable goals enter the command. Switching activities keeps each reward choice and amount, and Clear all limits removes hidden drafts too.
- Show plain guidance by default and the exact command on request. Use Escape to return from Run editors and Alt+Up or Alt+Down to reorder options. The terminal and saved plan formats are unchanged.

## 0.95.0

- Set each Explosion Mage’s target at the center of the Roblox play area immediately after the hotbar confirms its placement, including the first of two copies. A placement-only test never casts.
- Check the tower title, selected copy, lit Set Target control and two-line cursor before pressing the field. Accept only the game’s confirmation on the returning Mage panel. A successful copy stays confirmed through upgrades and Max rechecks.
- Give Summer votes, results and scheduled support actions priority. Interrupted or unconfirmed copies remain eligible for targeting even after upgrades finish.

## 0.94.1

- Check unreadable cards on first use. Read Water Goddess (Holy) and Explosion Mage (Archdemon) from the larger hover panel and recognize the green Hill badge on other cards.
- Use the base unit’s terrain when an evolution has no terrain override of its own. Copy limits and the two priority lists still require the complete name.
- Keep the cursor clear of the count while finding hill platforms. After two searches on an occupied roof, let other units and upgrades proceed and retry missing copies later.

## 0.94.0

- Added an initial route for the three-floor Dungeon. Separate Enter from Resume, fit the generated map, inspect actual room previews and hand verified battles to the existing gameplay controller. Existing 20-depth recordings keep their own route.
- Added room priorities and separate switches in Profiles for Shrine deals, Cursed Rooms and assisted Shop or Crossroads visits. All three switches start off. Assisted visits pause for player input and resume with F7 on the floor map.
- Review Units can plan a full lineup before changing crossed-out slots. Prefer named reserves, then distinct allowed elements. Right-click a reserve, check the slot picker and verify each swap. Restore originals when allowed during this session.
- Repeated fights get one retry on the same verified room. Unconfirmed teleports never trigger a second Battle press. The new Shop inventory, end-of-floor chest handling and Depths progression remain unverified.

## 0.93.4

- Fixed a Walled City run where the hotbar read `yFishi` and the upgrade panel correctly read `Fishi`. Two smaller readings inside the same slot must agree before dropping a stray lowercase prefix.
- If the original name survived match entry, three different selections and a matching, unambiguous card can correct it. AA-CLI requires a fresh selection before upgrading.

## 0.93.3

- Fixed Solo Repeat stopping on Walled City Infinite at wave 59. If battlefield effects obscure the end of the waiting message, AA-CLI now reads its caption and player count separately on the same frame.
- Wait for a temporarily unreadable count within the existing replay timeout. Solo still requires an exact `0/1` before and after hovering. A submitted `1/1` vote waits for the next opening without clicking again.

## 0.93.2

- Recognize an incoming Summer card vote even when the yellow MVP caption overlaps the countdown. A fading heading waits for another screen before any placement or upgrade input.
- Resume Repeat from a named Summer Hunt victory or defeat without recounting the previous match. Recheck Next after a missed press and stop reward clicks at the result buttons.
- Confirm the solo 0/1 counter and Replay label on hover for both result layouts. Wait for the next Start vote before mapping so the last wave of the old match cannot be mistaken for the new one.

## 0.93.1

- Accept `repeat infinity mansion` in the terminal and queue. It uses the same Normal or `--hard` option, limits and room logic as `repeat mansion`.
- Check the exact room and result again before trying a missed Next Room, Retry or Replay button. If the game opens a new room selector, preserve the difficulty and allow a forward room skip on Hard.

## 0.93.0

- Choose Normal (Easy) or Hard on the Infinity Mansion form. The terminal, queue and recorder use `mansion` for Normal and `mansion --hard` for Hard.
- Walk into the entrance circle without opening a second conversation. Check the selected outline, room number and lobby difficulty, and require a confirmed solo host before sending a private Start.
- Check that Friends Only actually closes. Repeat can resume at a visible result and verifies the same room before pressing Next Room, Retry or Replay. Once still stops after rewards.

## 0.92.9

- Walk diagonally to the outer rotating Challenge door. The old sidestep left the player against the boxes beside the purple doorway. Movement now stops when matchmaking opens.
- Wait for the lobby icons to reappear before reading the first direction through the teleport animation. Daily Challenge and in-match play keep their existing behavior.

## 0.92.8

- Keep the first usable minimap when a match loads before the Start vote. In Sand Village Daily Challenge the party covered the heart after teleport, so a requested 80% walk fell back to the nearest road.
- When the heart’s tip is hidden in every frame, both upper lobes must agree in two views and the trace must cover at least 94% of the visible road to orient a custom target. The player arrow, current road and opening vote still have to pass their own checks.
- During the walk, a weak mark inside the heart at the established base can no longer impersonate a second player arrow. Two distinct player arrows still stop movement.

## 0.92.7

- Keep each tower’s confirmed Max state when the final Unit Overview check cannot read a row or finish scrolling. This stops the repeated team checks seen in Summer Hunt.
- A visible unfinished upgrade can still trigger a direct follow-up. Copies with no saved position keep their timed Overview checks. Card votes, abilities, placements and results stay active.

## 0.92.6

- Recognize the new search bar in match Settings. It could prevent Teleport to Spawn from finding its row and block the X and gear when closing the panel in Summer Hunt and Dungeon.
- Keep the existing checks for the old header, verify the button again under the pointer and wait for two clear views before using the playfield.

## 0.92.5

- If the pointer hides Enter while a notice covers the Dungeon room title, check once from the green space beside the text. The card highlight, button position and depth must agree. The second view must pass the usual Enter and retry checks before a press.
- Keep the latest hover image for diagnostics. A failed hover sends no click and cannot spend a key.

## 0.92.4

- Resume Summer Hunt at the yellow circle when the sign, lobby controls and both sides of the ring are visible. An open menu takes priority. A close-up of the pier sign no longer counts as a running match.
- Keep walking through the dark tree at Misty Village and the shadows on the Summer pier. Release the keys at real menus. If a popup interrupts a planned turn, keep only the untraveled part for the next verified walk.
- Include the event walk and its outcome in navigation diagnostics. Record the duration of the final direction so replay can reproduce interrupted walks.

## 0.92.3

- Recognize the red Depth 20 card with either Boss and Open or Shop, Boss and Open. Select the card to keep the preview open, then verify Enter separately. The original key covers all 20 rooms.
- Show the latest Dungeon board in failure captures. After a focus change, check the restored board and depth again before choosing a room.

## 0.92.2

- Keep the pointer in Settings between scrolls and let the list settle before reading Teleport to Spawn. Once the row appears, recheck it in place if the first hover misses. Stop scrolling past it toward Return to Lobby.
- Check the button outline and full Spawn name again on hover. Allow a small shift inside the same button and a brighter blue highlight. Trim empty space when scaling makes the label hard to read.

## 0.92.1

- Keep W down as Summer Hunt approaches the yellow circle. After the opening turns, steer toward the visible entrance without stopping between corrections. Follow the circle if the sign scrolls out of view during the walk.
- Release movement when a menu appears and check for Select Mode immediately. Allow one briefly obscured sign on the dark pier. An interruption still requires a fresh entrance check, and a stalled walk returns to recovery.

## 0.92.0

- Read the end of the local logs first for the ten most recent records and the last match or recovery session. Stop at the preceding valid session and keep results in their original order.
- Use the full history when the end does not cover a long queue or ten rows. Calendar and all-time totals still include the entire requested period. Existing logs stay in place.

## 0.91.0

- Refresh only live panel values that changed. Keep pause, stop, timer and player docking checks at their existing frequency. Compute the displayed placement limits again when the plan or recognized names change.
- Draw each burst of consecutive log lines together, keeping replies and errors in order. Read placed and Max counts from the same list of towers.

## 0.90.0

- Reuse the opening map's terrain features during camera recovery. Rotation and signed movement are calculated once per comparison. A new screenshot, reference or match cannot reuse a previous motion reading.
- Share text found on the same recovery screen between the event and lobby checks. Skip work on frozen or mismatched fields while continuing to check results and eligible reconnects.

## 0.89.1

- Follow the Summer Event sign and gold entrance through the dark pier. Wait for teleport fades, release movement on menus and verify Select Mode before starting party setup.
- Use fresh views for up to three short corrections if a walk ends early. A missed entrance or late selector now goes through verified entry recovery. Summer and Misty Village share the existing invitation close check.

## 0.89.0

- Start walking after four opening frames when the minimap already has a verified target. Keep the full observation window for hidden markers, stationary placement and disabled walking. Recheck direction before the first key and map the new ground before voting Yes.
- During Repeat, an enabled route memory can use the pace of a successful walk for the first stride on a matching minimap. This stays in memory and never reuses a player's position.
- Skip unnecessary captures during the existing Dungeon room loading guard. Recorded transitions still consume early frames in order.

## 0.88.0

- Use the normal targeted field scan while waiting after Max and between upgrade rounds. Results, Summer votes and interrupted inputs keep priority. Unclear screens get a full read immediately. A periodic full read yields to support deadlines.
- Reuse confirmed cards while a placement preview or the ability loop is active. Reuse Dungeon menu text and prices only within one screenshot. Hover checks and purchase receipts use fresh images.

## 0.87.0

- Look for fresh terrain inside the overlap of every placed Commander, Windsong or Elfy (Sylph) before spending more turns on a crowded cluster. The preview, minimum spacing, range and placement counter checks still apply.
- Prefer less-tried gaps after an unchanged counter. Retry earlier spots when alternatives run out and reset the count after a confirmed copy. Share one fresh counter check between ordinary caps and coordinated support groups.

## 0.86.0

- Give the hotbar, upgrade reader and support switches one set of Commander, Windsong and Elfy (Sylph) names. Plain Elfy stays outside the rotation.
- Avoid points that opened a different unit. After the same unexpected title appears at three distinct offsets, check the original card for a matching name or a documented spelling error. Keep the confirmed terrain. Close and reopen before spending, and reject conflicting slots, summons and unrelated units.

## 0.85.0

- Reuse a single small yen reading across waiting copies after repeated disabled upgrade visits. A lower balance after another purchase no longer sends the worker straight back to a waiting tower. Tiny gains can accumulate after three misses.
- Keep immediate first checks, farm priority, new-wave wakeups, fallback timeouts and the independent button and unit checks. No price table or additional screen capture is required.

## 0.84.0

- Save the version and match timings with local performance counts, including full-screen reads, line reads, upgrade visits, clicks, income waits and identity disagreements. Reuse the active worker and existing history writes.
- Show measured results in `stats session` and other period reports. Completed older games remain in farming totals. Optional recordings keep their existing replay format.

## 0.83.1

- Calculate the delay between support partners from the saved SPA curse. Commander +6.4% uses 5.84 seconds, Windsong +6.7% uses 6.02 seconds and Elfy (Sylph) +8% uses 6.80 seconds. The second pair still starts halfway through the estimated cooldown. The GUI previews all four targets and the worker logs them when it confirms the group. Saved percentages stay intact.
- Choose a shorter route around the four support positions for Auto, including the return to the first copy. Placement and upgrade order stay the same. All four switches stay on once enabled.
- Click inside Regular Stages as the picker expands. Read the Story and Legend lists from the visible names, then check the correct list and scroll position before moving the wheel. Recognize Legend subtitles and verify the selected chapter separately from the available rows.
- If Roblox moves between loading the map and the solo opening vote, read the ballot again in the settled window. A solo run still requires 0/1.

The live solo test entered Virtual Dungeon Legend Stage 2 on the first Regular Stages press. The window then moved during the opening check. The final menu and window recovery changes were checked offline. The [support simulations](docs/architecture.md#support-timing-checks) improved all three short comparisons. Long runs with uneven recasts can still lose strength, and the new Commander timing did slightly worse in the 100-cycle comparison. In-game buff strength remains unverified.

## 0.83.0

- Keep the character on the stage pad. Failed menu reads, recovery waits and a stuck minimap marker no longer trigger jumps. Once the team is placed, upgraded and verified, Space requires ten minutes without gameplay or operator input. Pending ability work, menus, votes and results block the press. Repeat Dungeon Keys also waits for a clear lobby after completed scans.
- Keep walking through clear minimap turns. Misty Village, Summer Hunt and Raid entrances can change direction without pausing to read the whole screen. Pause, lost focus and obstructions release the movement keys. Recordings keep the images used to choose each turn.
- Recognize the named Legend rows for Virtual Dungeon, Fabled Kingdom and Ruined City. Keep the requested mode and act checks.
- Clear event invitations and verify the Misty stage, party setting and host before starting. Check the Night countdown and Day clearance. Recognize the opening vote twice even when it covers the title of a stage AA-CLI just launched. Repeat clears the previous stage and checks availability from the lobby.
- Add Elfy (Sylph) to **Settings → SPA curses** and `plan elfy-spa`. With no curse, four distinct nearby copies switch Auto on at 0, 5, 30 and 35 seconds. Base Elfy stays outside the rotation. Elfy and Windsong have separate groups and share the same Summer vote safeguards. **Upgrade supports last** covers all three coordinated supports.

The private Misty Day route reached a match and returned after a defeat. The revised movement and next entry were checked with saved game frames. Elfy's timing and recognition logic were tested offline. Her in-game recognition and buff uptime still need a live check.

## 0.82.1

- Recheck Commander and Windsong spacing immediately before placing a copy. A late hotbar update now credits the previous position first. If the next spot no longer fits, the worker cancels that preview and chooses another. A vote cannot put a confirmed placement back on the pending list. The log explains why a recorded group cannot start Auto.
- Give a Summer card vote priority during tower selection, Auto activation and reset. When a vote hides the result of a switch press, reopen that copy and check that Auto is on before advancing.
- Keep earlier confirmed switches on when a ballot blocks the next deadline. Retry the missed copy in order at the same point in the next SPA-adjusted cooldown. Continue placements and upgrades in the meantime. Other missed deadlines still use the existing recovery checks.

## 0.82.0

- Open **Settings → SPA curses** to change Commander and Windsong independently. Preview the cooldown and four Auto switch times before saving. Use zero for no curse. The editor warns when half the cooldown exceeds the assumed 30-second buff duration.
- Set the same values with `plan commander-spa` and `plan windsong-spa`. Saved teams, queue rows and recordings keep their own values. Older plans retain +6.4% for Commander and +6.7% for Windsong.
- Build the first match with its chosen plan. Use that plan for repeat matches and for the cooldown wait after a partial rotation reset. Keep the four-copy placement requirement, upgrade priorities and one-worker input schedule.

## 0.81.0

- Run `python -m tests.portable` after moving to another computer. It checks navigation, placement, upgrades, abilities, results and gem credit without private recordings or a live game. A skipped check makes this command fail.
- Exercise the overlapping Stadium warning and hotbar during recovery and placement, the shifted Windsong switch, and gem and pearl colors at several client sizes. Share the panel drawing code across tests.
- Run placement retry and upgrade checks on a fresh checkout. Keep the real terrain, recognition and results checks in full test discovery when recordings are available.

## 0.80.0

- Count a signed gem gain beside its icon below Wave on a verified summary, Replay row or numbered Mansion result. Require two matching readings. Exclude ordinary combat, changing amounts, Summer pearls and unrelated currencies.
- Deduplicate matching printed and icon gains. A disagreement withholds gem credit. Keep the existing three-miss stop and check the goal before Next Room.
- Verify the same Mansion room and continuation button at hover. Share the signed amount parser with Summer and update the CLI and GUI explanations.

## 0.79.0

- Recognize the optional Unit Level requirement in the Misty Village selector. When Select Mode covers the heading, verify the separate world name, Select World panel and Select button before closing it. Check the requested Day or Night stage again.
- Cross-check both Climb button crops against the Stadium heading and row. One misread letter in Floor is allowed only with the same complete number and an exact second reading. Conflicting numbers still block the press.

## 0.78.0

- Resume Shadow Sorcerer's Ritual after focus, size or monitor changes. A possible cast triggers another counter check and cannot trigger a second summon. Require a consistent capacity before releasing the original position.
- Use the opening placement loop for replacements. Reconcile interrupted world presses before another purchase. Include open slots and delayed Ritual confirmations in the final Max decision.

## 0.77.0

- Recognize Stadium results when the red Auto Hordes warning covers the top of Return to Lobby. The lower button colors trigger a check of the text. A verified Retry on the active floor records a defeat and Next Floor records a victory.
- Let results interrupt placement, recovery, tower selection and rapid upgrades. Play stops after rewards. Repeat still checks the floor, party and arriving field before continuing.
- Cover two recorded defeats and make the Windsong test bind the confirmed Stadium floor before using the hotbar.

## 0.76.0

- Check smaller Stadium menu labels at their actual locations. Reject conflicts between the displayed floor numbers, elevator ranges or player counts.
- Verify the Stadium elevator, Climb card, selected host and two named field views. Show the confirmed floor in the GUI and terminal. Withhold Start if the floor changes or a Solo check fails.
- Match the result to the completed floor. Retry waits for a new start or transfer on that floor. Next Floor verifies the next number. A late public join, unrelated ballot or lingering result cannot bypass the check.
- Stay at the central spawn during opening. After the first confirmed unit, check a late Auto Hordes switch up to five times between normal actions and send at most one toggle per floor attempt.
- Let recovery recognize a named Stadium floor and matching hotbar when the usual health indicator is hidden. Keep completed results through a confirmed lobby return.

## 0.75.0

- Read smaller Misty labels using exact text in the expected part of the menu when a fixed crop is unclear. Keep the 1/6 room count and the center position of Find Match distinct.
- Carry the requested Misty Village stage through selection, party setup and two reads of the arriving field. Auto prefers Night and can choose again on the next lobby visit. Show the confirmed stage on the live panel and in terminal status.
- Wait through teleport fades, correct the approach using the event sign and resume from a late event menu after an interrupted walk. A delayed menu or window move during release no longer triggers a second stage selection.
- Recheck Friends Only, the private host or the public Find Match path. Withhold gameplay on conflicting stages and keep Finish from starting another run at the lobby.

## 0.74.0

- Use repeated terrain refusals as a preference among similarly useful lane positions. Require a delivered press, a matching banner and an unchanged counter in two completed matches. Clear the preference after a nearby success.
- Give hill highlights up to three extra observations to settle. Still require two consecutive matching platforms before aiming at one.

## 0.73.0

- Recover eligible Repeat tasks that reach the lobby or disconnect after a confirmed result. Keep the completed receipt and the existing retry limits. A lobby alone cannot restart public matchmaking.
- After a verified Replay request times out, watch for two fresh Start votes or a permitted return. Do not resend the request from recovery. Treat a lost Summer payout strip as unreadable and keep the three-miss guard.

## 0.72.0

- Check field progress independently of delivered input. Repeated clicks and the ten-minute anti-idle jump cannot hide unfinished work indefinitely.
- Recover after a frozen field, persistent unconfirmed upgrades or an unchanged Infinite wave. Keep normal income waits, long boss battles, pending purchases and the operator's pause time separate.

## 0.71.0

- Add one optional resource goal to Repeat. Choose Gems or Gold for supported result sheets, all chests or rare chests for Dungeon, or the existing Pearls target for Summer.
- Require two matching labeled currency gains. Pause the queue for review after three consecutive unreadable target rewards. Restore confirmed earnings and unreadable counts on eligible queue resumes.
- Count each verified Dungeon chest opening once. Finish the boss inventory before stopping at a chest goal. Preserve the original key limit and hold the queue when the limit prevents reaching the goal.
- Show confirmed earnings in the live panel, alerts, Console → Stats → Rewards and CSV exports. Chest openings do not affect wins or match totals.

## 0.70.0

- Add a live cause, retry count and downtime display. Group recovery episodes by destination and period in Console → Stats → Recovery or the `recovery` command.
- Track resumed gameplay, terminal blocks, manual stops and results separately. Export local aggregates with `recovery export 7d`. Match counts and win rates stay independent of recovery events.

## 0.69.0

- Restore the selected Story or Legend act, Stadium Climb, Infinity Mansion or eligible Raid after two lobby readings during Repeat, including while waiting in anti-AFK mode.
- Match exact catalog destinations. Require the reference layout and two Unlimited checks before relaunching a Raid. Withhold re-entry after Finish, preserve goals and keep the existing limit of two consecutive returns.

## 0.68.0

- Rank the three built-in Regular Stages walks using the last 12 verified outcomes. A retry still returns through Play before another attempt. Inspect and reset preferences with `routes`.
- Try one short keyboard sidestep after an opening walk and a jump both stall when Click to Move is disabled. Read the arrow again before continuing and keep the existing vote and time limits.

## 0.67.0

- Remember confirmed tower positions at the end of a live match, grouped by destination, lane shape, recognized unit and terrain. Keep up to 48 layouts locally.
- Prefer proven spots among similarly useful, currently legal candidates. Keep the normal hill, spacing, support, preview and counter checks. Ignore hints after repeated misses.
- Inspect, disable, enable or clear local placement history with the sites command. Recordings and playback stay independent of this history.

## 0.66.0

- Check for a complete disconnect dialog while waiting for recovery. In supported Repeat modes, confirm the dialog twice and on hover, send one reconnect request and require two lobby views before re-entry.
- Keep one possible placement site when the counter was hidden. Inspect the card up to three times. Require two matching new counts and either a known baseline or a persistent new object on a fresh field. Keep ambiguous purchases on hold.
- Preserve other pending placements, support schedules, goal progress and retry limits. Terminal Jump only still sends only Space.

## 0.65.0

- Resume live Play, Repeat and queue tasks after a blocked walk or persistent placement failure. Check two fresh views of the original player before continuing. While waiting, check every 15 seconds and keep the ten-minute anti-idle jump.
- Restart a hall walk from a verified entrance or continue from a late stage selector. After an interrupted lane walk, map the field from the current position. Keep confirmed towers, ability timers and pending placement evidence.
- Limit retries to three per entry and three per field. A confirmed result still reaches the normal reward, goal and replay logic. Keep unsafe failures in Jump only and let F7, F8 and Finish control recovery.

## 0.64.0

- Switch a blocked live Play, Repeat or queue task to Space only after normal recovery fails. Preserve the original error, diagnostics, alerts and queue position.
- Reuse the ten-minute jump during placement, upgrades and post-upgrade waiting in both Play and Repeat. Detect loops with no input for 12 active minutes, excluding pauses and mouse handoffs.
- Check the original player and a fresh game view before each fallback jump. Keep F7, F8, Finish and the Repeat timer available. Leave completed runs, recordings, diagnostics and offline replay alone.

## 0.63.0

- Use the consumed caster's previous spot as a one-press preference after two vacancy readings. Keep preview, camera, cap and counter checks, including a fresh search if the spot fails.
- Separate occupied ground from defensive coverage. Rebuild overlapping coverage after a consumption or corrected card identity, and consider exposed bends when choosing gaps around placement circles.
- Favor damage units over farms for the first Commander or Windsong when the group has room. Avoid a known crowded patch even before the first placement.

## 0.62.0

- Group small payouts after repeated visits to the same dim upgrade button. Keep the first payout responsive and retain the five-second retry limit, earlier wave checks and economy priority.
- Check the selection marker before spending, remembering a disabled button or toggling a coordinated support. Keep the existing title and Max checks, deadlines and one-shot reset.
- Exercise the selected Elyssia and Windsong copies on saved gameplay frames and test per-copy waits, new waves and paid-tier resets.

## 0.61.0

- Use the confirmed heart on the same road to distinguish a clear player arrow from the edge of the base. Require a fresh arrow and heading for every command.
- Release movement keys after two consecutive unreadable samples and give the arrow up to three more frames to return before giving up. The opening vote and walking time limit still take precedence.
- Keep a verified arrival from being overridden by a later distance estimate from the main view. Retain the correction for short walks.

## 0.60.0

- Save local queue progress when a match or task finishes. Read it with queue progress and continue with queue resume or the Queue tab. Starting fresh remains a separate action.
- Validate destinations, plans and goals before preparing Roblox. Require two lobby views and reject open Dungeon or mode dialogs. Never reuse old tower positions.
- Record completed tasks before returning to the lobby. Hold interrupted key, portal or raid runs and safety stops for review.

## 0.59.0

- Add Settings → Alerts and the alerts command. Start with all delivery off and offer issue-only, run-end or per-match events.
- Keep sender work away from game input. Exclude offline playback, diagnostics, recordings and deliberate F8 stops.
- Use an operator-provided environment variable for Discord. Keep addresses out of settings and logs and omit screenshots, custom labels and raw errors from outgoing summaries.

## 0.58.0

- Add Repeat Summer Hunt pearl goals to the companion, terminal and queues. Observe only rewards from matches completed during the task. Confirm the same signed pink reward on two result frames before replay.
- Preserve tower counts from the result sheet and add the later reward to that same history row. Show confirmed pearls, sample size and timed reward rate in Stats and CSV.
- Stop a targeted farm after three consecutive unreadable rewards without advancing a queue. Show the lower game or configured tower limit on the live panel.

## 0.57.0

- Add Priority → Units and matching plan unit commands. Save card rules in existing profiles, routines and recordings.
- Use the recognized card identity, including evolution names, when applying copy caps, terrain hints and ranks. Slot exclusions, stricter limits and upgrade groups retain priority.
- Recalculate from the current hotbar when a late placement retry identifies a card. Keep the original plan for subsequent games.

## 0.56.0

- Add an on-demand farming dashboard, local calendar filters and a per-level CSV export. Preserve the ten-row console history.
- Tag new records with a local session identifier and a confirmed-result flag. Group replays and consecutive tasks together.
- Exclude interrupted attempts from combat totals and unreadable results from the win rate. Keep old logs readable without rewriting them.

## 0.55.0

- Save, preview, update and restore named queues in Routines or the terminal. Loading always returns to the editor.
- Assign a saved team profile to one task without changing its destination or other tasks. Capture the plan when assigned, so later profile edits cannot change saved runs.
- Validate the entire routine before replacing the current list. Keep the original queue and team profile formats readable.

## 0.54.0

- Add a Queue editor and matching terminal commands. Each task keeps its own run options and priority settings across restarts.
- Run tasks on one worker. Advance only after a completed goal and a fresh confirmation of the lobby. F7, F8, Finish queue and a loss guard apply to the full sequence.
- Check every saved task before starting. Keep open-ended farming and routes without a verified return at the end.

## 0.53.0

- Add optional Runs, Wins and Loss streak targets to Repeat in the GUI and terminal. Stop at the first limit and use each mode’s existing single-match cleanup.
- Add Finish run and `finish` to request a stop after the current result. Keep F8 and the minutes timer immediate.
- Check the title of a confirmed results sheet before tallying wins. A generic result counts toward Runs only. Reconnecting preserves session progress.

## 0.52.0

- Keep the original Play or Repeat command in a recording. Offline replay also recognizes older Summer runs that began by continuing from results.
- Resume a visual match on the original Roblox window after a move or resize. Wait for stable bounds, refit as needed and read two fresh frames before using saved positions. Keep a delivered placement pending through button release and discard interrupted hovers.
- Check a one-pixel camera disagreement against a third independent image. Require the same reference throughout and preserve the existing rotation, zoom, travel and safe-position limits.
- Close a verified stray Settings panel or event invitation while managing units. Leave intentional Settings visits for Spawn and Vote to Lose alone. Check for a stale placement preview after an interruption.
- Extend verified Repeat re-entry to Summer Hunt, Misty Village, Challenge and Daily Challenge. Require a full Reconnect dialog or two lobby readings, preserve the selected mode and limit consecutive re-entries to two. Dungeon can only resume the existing run after an interruption.

## 0.51.0

- Recognize the dim green upgrade button independently of price. Hold only that copy while the visible yen digits are unchanged, retry after five seconds at most and keep handling results, votes, timed abilities and unfinished placements.
- Reuse a field observation across waiting copies and release it after any input. Keep the successful click point for the next payout without weakening the independent Max check.
- Check both the title and selection marker before retiring a clustered copy. A name matching another slot, a changed identity or a clear arrow over a neighbor cannot count as a second Max confirmation. Preserve the final Unit Overview audit.

## 0.50.0

- Skip redundant screen reads after a clean placement response. Keep the independent hover and fraction checks before another map click. Attribute late terrain and low-funds messages only to a recent press on the same slot and site.
- Use visible gaps near a confirmed copy sooner, check support range and reserve room for remaining copies. Count new sites in lane coverage and remove verified positions from the list of misses.
- Verify the Find Match label beside Replay on the three-button Summer victory row as well as the four-button row. One-shot runs still stop at results.
- Use the measured arrow position for minimap walks. Reserve the brightness comparison for fallback walks where no marker was available. The live Mountain Temple test ended at 48.5% and 3.9 minimap pixels from the lane before voting.

## 0.49.0

- Read the player arrow at more than one size and distinguish it from the exposed edge of the heart. Borrow the road from a matching pre-teleport view while requiring two fresh marker readings.
- Retry the minimap independently of the main road scan. A partially visible heart can guide a midpoint walk only when the traced lane covers almost all the visible road. Other goals still require a clear heart.
- Report unknown progress separately from distance to the road. Keep a single local image of the two minimap corners if a walk falls short.

## 0.48.0rc4

- Compare the checkout with the package installed in the project environment. Ignore stale `.egg-info` directories during the check and installation. Both GUI and terminal launchers use this check.
- Test matching, newer and older versions with conflicting local metadata. An up-to-date install can start offline.

## 0.48.0rc3

- Choose Midnight, Forest, Ember or Rose in Settings. Update the open companion, dropdowns, console, status panel, taskbar icon and landscape without rebuilding the form or detaching the player.
- Keep the theme when switching profiles or resetting movement. A missing or invalid appearance file falls back to Midnight. A failed write keeps the current colors.
- Check the theme picker, cached dropdown lists, preserved edits, display changes, restart and color contrast. Keep the selected name visible alongside the color swatches.

## 0.48.0rc2

- Show Settings on the left when the display has room. On smaller displays, use the same controls in a fifth tab without shrinking the player.
- Drag the target slider or adjust it by one point, switch Teleport to Spawn, walking and Click to Move independently, or reset just movement. The controls save between runs and follow team profiles.
- Preserve unsaved hotbar edits during a movement change, restore the previous plan if a save fails, and cancel outstanding GUI refreshes on close.

## 0.48.0rc1

- Set `plan lane 0` through `plan lane 100` to walk toward a percentage of the traced path from the heart. Existing plans still target 50%. Keep the same destination after turns, jumps, detours and fresh camera readings.
- Control walking, the Click to Move fallback and Teleport to Spawn separately. Skipping movement keeps placement scans and ready votes available.
- Keep movement preferences in team profiles and recordings, including after a change to the priority order. Complete the new commands in the terminal.

## 0.47.0rc10

- Apply Max CEO and Bulby first across game modes. Keep saving during retry waits, including in Dungeons, and apply the rule before custom slot order and single-unit focus.
- Rebuild the upgrade list after a late placement or replacement. Let a newly recognized farm join the priority group immediately. Keep support scheduling and placement recovery active.
- Honor the off setting in the older overview workflow as well.

## 0.47.0rc9

- The post-boss Enter Dungeon button remains over the finished field and cannot start a fresh run. Close the panel, use Return to Lobby and wait for the lobby sidebar before opening Dungeon again.
- Check the lobby behind the green button both before and after aiming. Preserve the key limit and skip re-entry on a single run or an exhausted budget.
- Correct the earlier repeat test. The recorded boss and lobby screens came from separate sessions, so a matching button alone did not establish that the transition worked.

## 0.47.0rc8

- Keep the last battle depth separate from the next preview. Verify a filled heart on the selected room, including green checkpoints, and recheck it after moving the cursor. Ignore orange difficulty icons and the hearts shown during teleport.
- Recheck a room or Enter button that remains visible three seconds after a click. Keep duplicate key, shop and chest requests blocked until the game confirms them.
- Record Victory when the Dungeon title resolves a generic result. Report a second defeat consistently whether it was recognized on the result sheet or the room board.

## 0.47.0rc7

- Wait for Continue to line up before reading shop offers or chest counts. Recheck the shop before leaving, recognize a sold-out shelf on restart and let a verified sale expose another item with the same position and priority.
- Treat 7 and x7 as the same chest count. Require one missing chest per Open ×1 press, preserving the regular count across rare openings. Ignore the moving panel that misread x0 as 80.
- Handle the additional Gems reward caption over Open Dungeon. Check again after moving the cursor.

## 0.47.0rc6

- Check the Dungeon Run panel before acting on the previous room’s wave counter. Require a second field view when attaching to a running battle, keeping the start vote and normal room entry immediate.
- Recognize two lower reward captions. If the macro starts on Leave Dungeon, cancel the prompt and read the inventory before deciding whether to finish.
- Reuse the board and outcome checks during transitions, including recovery after a camera interruption.

## 0.47.0rc5

- Keep the match running when the Roblox Movement Mode label loses letters. Verify the setting before each arrow press and check that Default keyboard is selected after Click to Move.
- Retry an unreadable restoration once. If keyboard controls remain unconfirmed, skip further walks and retry restoration at the next opening vote. Discard a walk target if the starting ballot disappears while Settings is open.
- Trace the road through short gaps covered by orange minimap circles. Require two visible strokes at the circle and keep the normal field fallback for unexplained gaps.

## 0.47.0rc4

- Keep confirmed placement positions when Roblox briefly loses focus during deployment or upgrades. Wait for the same window and read the field again before acting.
- Reconcile the number of deployed units per slot with the saved positions. Include previously deployed copies in the sidebar and final Unit Overview check. Allow this check while another slot still has room.
- Keep the personal hotbar count when a multiplayer limit banner reports a larger capacity. Recheck a contradictory banner without counting the missing copies as placed.
- Give known towers an upgrade turn before another placement search. After Max, cycle through unfinished slots without the old 12-second delay. Preserve search progress across short retries and upgrade each newly confirmed copy.
- Check the edges of occupied circles for additional Commander and Windsong sites within range of every confirmed group member.

## 0.47.0rc3

- Follow the visible green lane from either direction before voting. Measure progress by distance around bends and aim for 50%. Keep the same route through the walk, even when the white arrow moves across the heart.
- Reconnect short gaps hidden by player icons, including gaps near the enemy entrance. Keep nearby sections of an already connected bend separate.
- Adjust the next key hold to the observed travel speed. Shorten steps at corners, release early at the midpoint and recheck the route after a jump or Click to Move detour.
- Preserve the measured minimap percentage in the GUI and match history when a separate field check reports the distance to the road.

## 0.47.0rc2

- Show the sampled Summer Hunt wave in the GUI and local match history. Use readable upgrade panel titles to fill missing unit labels without changing team priorities.
- Interrupt tower actions for Summer cards even with a black countdown. Clear a selected unit using both sides of its close button. If the panel remains, compare the unobstructed cards. Confirm Vote away from the label and retry only if the confirmation is still present.
- Keep the cursor off the Friends Only label when confirming a solo Summer portal. Recheck the private option and the sole host before starting.
- Pause and resume the same live session with F7, the GUI or the terminal. F8 still cancels immediately. Exclude paused time from local searches while keeping ability and timed Repeat deadlines on real elapsed time.
- Follow the minimap path inward from the heart even when player markers cover short stretches. Check distance to the lane separately from progress along it. Try Click to Move when a straight walk and jump both stall. Allow one correction before the first placement.
- Close Unit Overview even when effects obscure its F tab. Verify the heading and card layout, retry a missed close and yield to results or a Summer vote.
- Keep the match and tracked units when the mouse moves before a click or between actions. Wait for a quiet pointer and button release, recheck the window, and repeat the hover check before sending any input. Include mouse recoveries in live status and local diagnostics.

## 0.47.0rc1

- Keep the Summer party setting visible when changing between Once, Repeat and Record. Show whether the first match uses Find Match.
- Detect the larger settings icon seen at 150% scaling. Check independent field controls before handling lobby prompts on multiplayer entry.
- Group the source by responsibility. Windows launchers, terminal commands, and local profile paths stay the same. Scripts that imported internal modules must use the new paths in the [code walkthrough](docs/architecture.md#updating-a-script-that-used-the-older-flat-source-tree).
- Read the package version from `aa_cli/__init__.py` for installation, the terminal, and the GUI.
- Share command parsing between the GUI and terminal. Keep multi-word stage names intact and handle party and wave options consistently.
- Separate navigation, placement verification, upgrades and Dungeon shop purchases into focused modules. Reuse coordinate conversion, text reading, priority rules and file handling.
- Record and replay additional movement and interaction actions. Check the expected action and image before proceeding through a recording.
- Load all six priority settings in saved match replays. Earlier recordings with fewer settings still use their original defaults.
- Preserve party settings, wave goals, Stadium hordes and Dungeon key limits in new recordings. Recognize Dungeon Throne as a normal world when validating a party choice.
- Use one empty-room reader for standard and custom routes. Ignore mission totals such as `0/100` when approaching a doorway.
- Keep placement scoring separate from clicks and confirmation. Share distance and spacing rules with the support scheduler and use the same income-unit labels for placement and upgrades.
- Read card names and prices relative to the same slot positions used for clicks. Empty slots keep their spaces. Recognize CEO and Bulby consistently when checking names and choosing upgrades.
- Publish complete previews, recordings and settings through one file writer. A failed save leaves the previous file intact.
- Organize tests alongside the same source areas. Add offline examples and explain how observations lead to actions, including how a delayed counter can confirm a placement.

## 0.46.0rc8

- Start the GUI on the player's display and keep the dock aligned during play. Recheck the physical client before input after a move or scaling change.
- Use a compact frame on short displays and copy only the visible game rectangle when supported.
- Recognize Summer ballots during the fade on scaled displays, even if the first letter of the vote caption is clipped.

## 0.46.0rc7

- Look for ground just outside occupied circles in the live placement preview, including around previously confirmed farms.
- In visual play, defer a stalled slot and finish the placement pass. Upgrade confirmed towers between short retries, including after all tracked towers reach Max. A stalled slot never counts as capped.
- Give match results priority before selecting a card, during its preview and immediately before a placement click. Keep the mode's existing reward and replay behavior.

## 0.46.0rc6

- Fix the Otherworldly Plane Blizzard camera stop during Zombie placement. Check color detail when grayscale terrain lacks enough matches on both sides.
- Keep a recent clear view verified directly against the opening or last translated view. Wait for temporary obstructions to clear before changing the camera.
- In Summer Hunt, keep handling votes and results if tower positions cannot be verified. Resume when terrain is recognizable, preserving pending placement counters and upgrade state. Only Repeat starts another match.

## 0.46.0rc5

- Detect Summer ballots as the title fades in and when enemy health bars obscure it. Cancel the active placement preview, clear the unit panel, then read the offers again.
- Pause direct upgrade clicks when the Summer countdown appears. Preserve clicks already delivered. Interrupted placement previews no longer count as stalls or rule out a site.
- Add Cosmic Rays to Summer priorities and recognize a recurring Arcane Storm misread. Keep the standard card order.

## 0.46.0rc4

- Check exposed terrain when banners and effects hide the original landmarks. This fixes a false stop on Snowy Kingdom Summer Hunt.
- Recover a small, consistent camera shift during placement and upgrades. Move saved tower and lane coordinates together and preserve pending placement checks.

## 0.46.0rc3

- Check low-contrast terrain on both sides of the field when snow, lighting or summons hide the usual landmarks. The same check runs across game modes and during camera recovery.
- Save the original field and the failed view together in the captures directory for gameplay errors.

## 0.46.0rc2

- Restored the supplied 16-card RYN priority order and kept custom profiles. Placement yields to multiplayer and solo Summer ballots. Idle unit panels close before the left card is read.
- Added pre-vote minimap navigation away from both ends of the track, a fallback for one-sided lanes and extra checks for minor camera drift.
- Recheck provisional lane sites against two red placement previews even after walking. Check both sides of dark fields when summons obscure the middle.
- Hold off starting another placement within five seconds of a scheduled support activation.
- Check both Next caption positions after a match and verify the button again on hover.
- Dungeon Repeat can recover an unreadable depth from the retry board and recognize truncated Click to Move text. Existing heart checks and key limits apply.

## Unreleased

- Summer Hunt Find Match now applies to the first entry as well as rejoining, for Once and Repeat, and handles the number popup. Not yet verified in live play.

## 0.46.0rc1

- Added Replay solo and Find Match for Summer Repeat, including resuming from the four-button results screen.
- Fixed compressed card reads and numbered Max headers.
- Added Summer Hunt solo entry, card and weather voting, and result handling for Once and Repeat.
- Added per-profile Summer card rankings with a movable pearl bonus rule. Existing profiles inherit the default.
- Added live capture tests for moving cards, equal rewards, weather choices and separate Arcane Storm and Arcane Ward overrides.

## 0.45.0rc2

Repeat uses the same Enter Dungeon control from the lobby and after Finish. Count the clear when that menu returns. Ignore stale Finish frames and respect the remaining key limit. Both paths passed captured-screen tests. A live uninterrupted boss-to-next-run transition remains unverified.

## 0.45.0rc1

This combined candidate includes work across the roadmap. Individual milestones below are not separate releases.

- 0.38.1 — Check depth and remaining hearts for a single Dungeon retry. Prevent another key request while the previous one is unresolved. Show depth and attempt in the GUI and match history. Prioritize the per-chest Star Remnant over Golden Mushroom and Mage Coat.
- 0.39.0 — Recheck identity before accepting Max. If the final overview remains inconclusive, retry saved locations once a minute without reopening the manager. Retry one nearby point after an Abyssal summon intercepted selection. Shorten the last farm wait when damage units need upgrades in Dungeons.
- 0.40.0 — Filter isolated marks when the lane has a coherent set of connected cells. Favor fresh placement sites away from recent misses. Keep known ground units on ground candidates during fallback.
- 0.41.0 — Check ordinary tower identity before and after switching Auto. Rotate missed selection points and preserve scheduled support priority.
- 0.42.0 — Handle separate visible free key rows and wait for stable claim disappearance. No quest completion or paid key purchases.
- 0.43.0 — Recognize an active Misty Village stage and a Stadium floor that has passed the opening vote.
- 0.44.0 — Optional GUI Repeat countdown. Existing named profiles still apply. The timer can interrupt an active match.
- 0.45.0 — Bound Dungeon reconnects and prohibit fresh key requests during recovery.

## 0.38.0

- Dungeon follow-up fixes short coin balances, empty shop rows, new buff descriptions, the red final room and loot popups. Recheck both chest counters before Finish and stop at Enter Dungeon when the key budget is exhausted.

- Record activation times, confirmations and resets in match history.
- Recheck the support identity before accepting Auto On. Public matches use the bounded switch recovery already used in Dungeons.
- Service scheduled support switches during Shadow Sorcerer replacement waits. Keep the original fixed Commander and Windsong timings.

## 0.37.0

- In automatic placement, yield to another slot for up to 12 seconds when five attempts have stalled and a second fresh check confirms an unchanged counter. Keep the pending click with its original unit. Manual placement order remains strict.
- Log repeatedly rejected coordinates and counters. A deferred unit still blocks upgrades until deployment completes.

## 0.36.0

- Track remaining offers as rows shift up. Recognize the observed OCR variant of +250% Magic Damage.
- Retry multi-line shop descriptions one line at a time and recheck affordable offers after purchases. Require both chest counts before opening at the final boss.

## 0.35.2

- Measure the player on the destination display before deciding if its borders fit. Retain compact controls, the 4:3 minimum and the original window position on detach.

## 0.35.1

- Expose Find Match through the Multiplayer option under Lobby and the existing `--multiplayer` flag. Verified in Daily Challenge.
- Keep public start votes separate from placement retries. Wait for a positive wave or a skip ballot, including after a manual vote. Stop after 180 seconds without start evidence.

## 0.35.0

- Refit the GUI and Roblox after monitor, scaling or resolution changes while idle. Adapt to larger player minimum sizes and retry docking after transient size changes.

- Added the Profiles tab with named hotbar plans and editable Dungeon room order. Profiles include labels, caps, placement and upgrade rules. Loading one leaves scheduling, party settings and key limits unchanged.
- Show both support chains, progress against known placement targets, Dungeon purchases and session totals. Added `plan rooms` for the terminal.

## 0.32.0

- Confirm narrow 1/1 counters when the glowing card border looks like punctuation. Use the minimap and field tab to distinguish Future City from the lobby.
- After an insufficient-funds message, check the balance digits before retrying for up to seven seconds. A changed or unreadable balance allows a fresh attempt.
- Reuse the last productive upgrade point and rotate past mismatched panels. Handle both observed Zombie (Risen) misreads. Yield to team upgrades during prolonged economy stalls.
- Extend missed-deadline recovery to Windsong, retaining separate fixed schedules and cooldowns. Both chains check their switches before a bounded restart.

## 0.31.1

- Recognize the green multi-reward checkpoint and verify Enter when the Dungeon Room heading is misread.
- Track shop deductions, recognize additional OCR variants for chest luck and enemy speed, and verify checkpoint counts when readable.
- Keep the reward animation separate from live wave detection. Check both chest counters before exiting the final panel and keep the new-key limit in effect.

## 0.31.0

- Repeat Dungeon waits for room results after camera mismatch. Allow damage upgrades while farms are waiting to retry.
- Verify distributed terrain patches on dim Dungeon maps when combat effects obscure the center.
- Retry unreadable Dungeon buff descriptions at higher magnification. Require falling final chest counts before repeating an opening click.
- Misty Village now walks to Play Event without adjusting the lobby camera. Verified twice from the default heading. Day launch checks the Friends Only portal and solo 1/6 host. A full repeat cycle and Night remain unverified.

## 0.30.2

- Shorten distant vertical movement targets to stay clear of the HUD. Permit one follow-up when new pre-vote arrows confirm at least 25 pixels of progress and the lane remains distant.
- Avoid walking to unconfirmed Dungeon terrain. Live solo wave-two checks passed on Magic Hills, Space Center and Haunted Academy.

## 0.30.1

- Ignore dimmed Dungeon cards, check all reward rows and chest art, and recheck the selected room on hover. Show room selection, lane distance and support status in the live GUI.

- Scan and approach the lane before the opening vote. Reuse the lane when the view is stable. Retry unexpected Auto On at another point and check delayed or dim Off labels during recovery before changing probes.

- Added temporary Roblox Click to Move before placement, keyboard restoration and lane remapping. Improved Spawn checks before wave numbers appear.

- Added independent economy-first and support-last upgrade switches. Recognize Speedy Boots, Longbow and Dagger in Dungeon shops. Recheck generic result screens for defeat before repeating.

- Rank Shop above regular chest and Hoard. Compare offers to Dungeon coins and try other rows if a purchase stalls. Recognize Enter when a lobby notice covers the room title.

- Changed the global and GUI stop shortcut to F8.
- Reserve the mouse earlier in Dungeon rooms. If Commander misses a deadline by more than one second, or a Dungeon Auto press is unconfirmed, verify all four switches Off, wait 63.84 seconds and restart once.
- Recognize dim Storm Hideout road segments and retry the same Dungeon camera view before giving up. Check stable dark terrain before pose estimation. Skip a redundant observation when the next placement counter must verify a click.

## 0.30.0

- Added Start-GUI.cmd with an optional Roblox dock, Run, Priority and Console tabs, and a live match panel. Kept Start-AA.cmd and the offline tools.
- Added separate drag ordering for placement and upgrades, slot labels, enabled slots, copy limits and persistent settings. Added `plan upgrade --focus` for damage towers.
- Included the post-0.29.1 Dungeon changes for blank rooms, retry cards, Elyssia upgrade priority and dim-map landmarks.

## 0.29.1

- Save chests until the depth 20 reward panel. Stop chest actions if depth is unclear.
- Rank visible shop buffs by reward value, then combat utility. Favor Reaper Scythe above Glacial Axe at depth 19.

## 0.29.0

- Added chest ranking, shop and shrine decisions, checkpoint rewards and key request limits to Dungeon.
- Added experimental free key collection and Misty Village commands.
- Updated support unit reset checks and skipped ordinary ability checks for CEO and Bulby.

## 0.28.0

- Check the Unit Overview after direct upgrades. Count each card once across overlapping pages and require Max on every card before declaring completion.
- Keep all mid-run recovery on saved positions. Run at most one overview pass at the end.
- Recognize hovered cyan Ritual unlocks and gold upgrade cards.
- Add experimental dungeon and repeat dungeon commands for labeled rooms.
- Recognize the Zombie (Risen) hotbar misread observed on Magic Town.

## 0.27.0

- Retry nearby unit positions and alternate title crops when the selected panel does not match a known hotbar unit. Require a second Max selection for Shadow Sorcerer (Ritual).
- Wait up to 60 seconds for Roblox focus during passive post-Max observation and rescan before acting.

- Preserve initial lobby heading on Mansion, Raid, Challenge and generic door approaches. Keep field camera setup separate.
- Recover from interrupted Mansion approaches, retry slow NPC dialogue and use an alternate crop for Room 4 confirmation.

## 0.26.0

- Retry delayed portal search results, recheck the named card before clicking and recognize the two-button lobby return strip.
- Use lateral movement for Challenge entrances and check the daily sign before moving forward.

## 0.25.0

- Prefer buff placements that leave room for the remaining copies within their shared coverage. Sample separate hill regions before filling the candidate list.

## 0.24.0

- Recognize Mansion retry and next-room controls and recheck the same action before clicking.
- Recheck Unlimited availability and privacy at Raid selection. Verify the solo count for repeated Raid matches.

## 0.23.0

- Show per-slot Max counts in stats and record the completed cutoff after a confirmed vote.
- Check the actual lobby labels twice during repeat Infinite instead of rejecting lobbies with a Settings gear.

## 0.22.0

- Correct uncertain terrain estimates with two matching red road previews. Ignore broad blocked areas.
- Read the solo replay count clear of the Settings overlay. Check the count again before clicking.

## 0.21.0

- Add mansion and repeat mansion, Nakimo interaction, Normal room selection, Friends Only and Next Room.
- Align Raid entry to the red landing, verify world and highlighted act, and recognize the 1/6 Raid host layout.

## 0.19.0 development build

- Use the verified Raids and Infinity Mansion lobby tiles for the existing routes. Recognize alternate Pick Another Portal labels on the replay strip.

- Trace bright arrow cores separately from cyan halos and measure short routes extending across the edge of the playfield.
- Rank verified green hill positions by lane coverage. Give farms extra room when clear sites are available near the lane.
- End upgrade bursts early after the button stays disabled away from the cursor. Watch the last farm briefly for available funds.
- Check the selected Infinite title, mode and enabled control using small regions. Retry sliding selectors before using full-menu recognition.
- Add local match history, an Infinite wave watchdog and bounded repeat-mode recovery on a verified lobby return.

## 0.18.0

- Added daily challenge and repeat daily challenge. Check the gold board for clearance and retry only confirmed losses in repeat mode.

- Recheck Spawn on hover using local button contrast. Recognize dim gold upgrade panel borders. Use the fast world scroll for short jumps too and retry noisy world names with a narrower text crop.

- Recognize dim hotbar cards, two-line Shadow Sorcerer (Ritual) labels and moving path arrows with HDR off. Prefer sites beside the traced lane before clustering. Keep single-placement receipts pending through obscured counters.
- Refresh opening state on replay. Scan Settings toward Spawn or Vote to Lose from the remembered scroll position and verify the label before pressing.
- Shortened common menu, tower selection and upgrade waits with additional checks for slower transitions.

- Ritual retries unreadable vacancy checks without casting again. The summoned unit picks lit adaptations from the verified dialog.
- Placement checks static map edges on crowded fields, explores additional ground and separates funding waits from rejected terrain.
- Portal repeat recognizes Pick Next Portal, searches the same inventory name and verifies the blue Select control. One-off play stops at results.
- Reward clicks use a fixed area with a fresh check for result controls. Recorded runs can use fast world scrolling.
- Improved short CEO label recognition, Windsong selection retries, Challenge doorway alignment and automatic solo transfers.

- Faster long-distance world scrolling with a final name check.
- Optional `--solo` for Story, Infinite and Legend, compatible with Infinite wave limits.
- Added `area` for lobby teleports without starting matches.

## 0.17.0 · December 14, 2026

- Stop live Commander placement at four verified positions and keep their upgrades in the regular queue.
- Enable Commander Auto once per copy at 0.00, 5.00, 31.92 and 36.92 seconds. Log the press times and leave the switches enabled.
- Enable ordinary Auto switches during direct upgrades. Preserve currency priority and individual Max tracking.
- Tap Space every ten minutes while watching a clear field after setup.

## 0.16.4 · December 13, 2026

- Retire each confirmed Max position immediately and store its state in the run ZIP. Display progress in status.
- Verify the final panel is closed and watch for results without reopening towers by default.

## 0.16.3 · December 13, 2026

- Use the bottom placement counter for every unit, including Bulby and C.E.O. Require an increment before saving a new location. Use saved coordinates for upgrades.
- Search additional open ground after misses, consider highlighted platforms, prefer nearby support positions and detect red path overlays on brown terrain.
- Recheck the tournament invitation, the Settings close control and the Unit Overview tab when the cursor hides part of the control.
- Click the placed tower and repeat presses on its fixed green Upgrade button without reading yen values. Prioritize Bulby and C.E.O. and stop at Max. Add --positions-from for a same-match test restart.

## 0.16.2 · December 13, 2026

- Wait for the moving Regular Stages and Infinite controls. Check the chosen act in the detail pane and host summary. Handle a late Start vote after camera setup.
- Recheck the Spawn label after a small scroll or blue hover. Compare stationary edges across the field when range circles obscure the center. Deliver cursor motion before reading placement highlights.
- Read selected-card fractions and verify full red counters twice before advancing. Keep delayed server notices as a separate source of limits. Use a confirmed increase or a matching Unit Overview count to anchor placements.
- Exclude unsuccessful sites for the current search pass. Prefer another site when a pink circle persists. Rerank from newly verified neighbors before clicking, with terrain constraints and spacing preserved.
- Improve recognition of short names, clipped rows, compact upgrade prices and the plural Auto Upgs labels. Wait for the confirmation banner to clear.
- Add optional monitoring and a placement-only stop to `--test-live`. Save card counts, site coordinates and bounded evidence frames in the local recording.

## 0.16.1 · December 13, 2026

- Recognize the maxed C.E.O. panel and verify its close badge before pressing. Reject panel-only visual placement receipts and read delayed limits during dismissal.
- Rank clusters by nearby copies and allies, space support candidates and retain deferred sites as exclusions during red-area reranking.
- Keep the camera retry available after a transient sky or refused input. Record scene change and horizon observations in run reports.

## 0.16.0 · December 12, 2026

- Use the complete zoom-in, downward tilt and zoom-out sequence inside the level before the opening vote. Retry once for a persistent sky view. Recognize the Settings gear after scaling a larger client.
- Read lower placement notices above the balance. Capture numbered limits and link a delayed warning to the recent attempt. Wait for an old warning to clear before moving on.
- Verify new currency cards with two consistent Unit Overview readings. Use portrait sizes and enlarged names to help identify small tiles. Keep upgrade controls unavailable during placement and exclude recognized supports from the currency list.
- Search near successful placements, preserving terrain and red-area checks. Add nearby alternatives to the sparse preview grid when the lane is unclear.
- Include reported placement limits and currency counts in status and recorded reports.

## 0.15.0 · December 12, 2026

- Give visible lobby controls priority over inferred match landmarks. Check the edges of the minimap and reject solid cyan scenery.
- Recheck the level from a fresh image after the pointer settles and before zoom begins. Require the completed camera step before an opening Yes. Recheck the prompt after zooming.
- Keep the newer Regular Stages chooser. Follow Ryn’s fixed room diagonals and use its selector positions when the matching layout is visible.
- Verify the menu and visible rows again at the wheel target. Include the camera and menu hover images in recorded runs.

## 0.14.0 · December 12, 2026

- Add Live-Test.cmd for a single recorded Planet Greenie Infinite run and Replay-Run.cmd to verify saved decisions offline. The terminal supports `record` and `replay`.
- Recognize the invitation on scaled screenshots, including a red badge split by the X. Verify the panel before dismissing it. Recheck stage lists as they appear and wait through transitions.
- Allow a match handoff before portraits finish rendering. Wait for stable cards before attempting placement.
- Read the placement response before Q can clear it. Check new light-colored notices and keep trying the same card after funds or terrain errors.
- Use an explicit reported limit, when available, to check currency copies that may have been hidden during placement. Require the visible currency targets at Max before team upgrades.

## 0.13.0 · December 12, 2026

- Check smaller screen regions during lobby navigation. Reuse the verified selector view for row selection. Check for launch controls more frequently and limit full-screen text reads during server transfer.
- Detect the event invitation during navigation and setup. Recheck its red close badge on hover and leave the green action alone.
- Identify the match by a combination of HUD landmarks. Read occupied hotbar slots independently of price text. Attempt the current card again after insufficient funds or a missing preview.
- Use local visual confirmation after placement. If the lane remains ambiguous on a verified field, try nearby preview sites. Preserve slot order and the currency-first upgrade sequence.
- Add invitation and per-slot attempt counts to `status`.

## 0.12.0 · December 12, 2026

- Zoom out farther after Spawn. Allow a wheel-only zoom on a clear match view when resuming a run or when the teleport cannot be confirmed.
- Match the green minimap route and live white arrow to road edges in the world. Retain the opening route for the current match only and check the match before using it to fill gaps under enemy icons.
- Share distance calculations across ground and hill candidates. Shorten sampling intervals and limit the search to two views with one optional downward tilt. Preserve the terrain and enemy bar fallbacks.
- Separate countdown and HUD waits from path scanning in the terminal. Add path source, view count and scan time to `status` and diagnostics. Mark the heading in orange on previews that used the minimap.

## 0.11.0 · December 12, 2026

- Support larger Roblox windows automatically. Preserve 4:3 where possible and measure the actual client area when Roblox enforces a minimum size.
- Scale live screenshots to 800 × 600 for recognition and use the real window for physical clicks, hovers, menu scrolling and pointer restoration.
- Recheck the window after teleports. Show the physical and internal dimensions in `status`. Keep diagnostic highlights aligned with the image.
- Recheck unclear Auto Upg labels using larger color crops. Conflicting readings prevent the toggle.

## 0.10.0 · December 12, 2026

- Reduce lobby scanning and pointer travel time. Watch for the chooser, hall, invitation dismissal, and room menu. Keep loading waits and the continuous walk. Show lobby timing in `status`.
- Compare the field before and after card selection. Skip persistent new red footprints, rerank the remaining sites, and check the hovered site again before placing. Keep explicit cap and spend checks.
- Verify team upgrades are paused before each currency purchase. Accept matching price reads from two of three crops. Check a delayed receipt before retrying one unchanged button. Search back up the drawer when needed.
- Use six additional Ryn markers on individual unit panels. Wait for the panel to open and verify hovered abilities, toggle changes, cooldowns and the Commander cast deadline.

## 0.9.0

- Prepare the camera before the opening vote, including on replay.
- Fill one hotbar slot at a time using placement feedback. Defer unit interaction until deployment finishes.
- Upgrade currency units in Unit Overview, verify Max, then activate team Auto Upg and begin ability management.

## 0.8.1

- Locate the Settings X even with a nearby red enemy health bar. Check the button again after hovering, retry a missed press and use the gear as a fallback only while Settings remains visible.
- Check the panel and require two clear views before the overhead camera sequence. Discard map samples if the panel reappears during scanning. Keep preview free of input.

## 0.8.0

- Recognize punctuated Start and wave Skip prompts. Check the green and red buttons, move to Yes and recheck the prompt at the cursor.
- Match the gray action on the Teleport back to Spawn row. Recheck the label immediately before pressing. Recover an interrupted Settings search without repeating an uncertain teleport.
- Begin setup during a recognized countdown. Zoom in, rotate downward and zoom out after the Spawn action and a visible return to the field. Release the right mouse button on interruption.
- Read small text regions directly. Normalize price brightness per card, defer unfamiliar tooltips until needed and favor an affordable attacker for the opening placement.
- Record elapsed setup times in status, logs and blocked captures. Preserve fresh entry observations through Replay.

## 0.7.0 · December 11, 2026

- Read the compact balance and all six potential price positions separately. Preserve empty gaps in the hotbar and retry transient unreadable frames. Check current cash for every purchase.
- Recover a visible lane segment from aligned enemy health bars when terrain detection is ambiguous. Check both sides of a possible bend before joining it to another group.
- Keep the forward key down through the diagonal turn. Retain cancellation, focus checks, door detection and a bounded retry for a stationary character.
- Check visible world and act rows before scrolling. Use a settled pointer and a single wheel event per observation. Limit retries when the menu stays still.
- Look for Teleport to Spawn before mapping a new match or replay. Skip this action in preview and when resuming a match after wave one.

## 0.6.2 · December 11, 2026

- Send WASD holds using checked Windows SendInput events with physical scan codes. Sample the held state and release accepted keys in reverse order on completion, cancellation, focus loss or a failed second press.
- Compare hall scenery before and after walking. Allow one in-place retry with virtual keys if two holds leave the view unchanged.
- Add `checkwalk` for one short W test. A stalled route or rejected movement input automatically records the before and after evidence when available.

## 0.6.1 · December 11, 2026

- Recover from temporary focus loss, an unreadable window, a changed client origin or a resize during navigation. Verify the original process, wait for stable bounds, refit where needed, and discard stale observations.
- Keep the original window and process identity when the caption changes. Verify a replacement window only if the original handle is gone and the same Roblox process owns the replacement.
- Release held movement keys before recovery. Recheck the menu before resuming a walk. Stop at the first confirmed room.
- Use readable Empty signs for steering on the first route. Dismiss only the recognized Infinity Mansion invitation through its red X.
- Show live progress in the terminal, omit idle simulator output for live sessions and include recent window events in diagnostic JSON.

## 0.6.0 · December 11, 2026

- Pause the current step for black frames and loading messages. Allow up to 90 seconds per transition and wait for two visible frames to resume.
- Use both of Ryn’s timed room routes and check for the Cancel marker during long key holds. Release movement keys on a fade or stop request. Skip walking when the room menu is already open.
- Recheck the world after scrolling, allow time for a stale title to update and retry a missed row with Ryn’s scroll count. Block a visible conflicting act or world before launch.
- Follow the launch prompts in order, support both of Ryn’s vote markers during entry and replay, and let the hotbar load before examining the field.
- Include the last step and completed transitions in blocked-run diagnostics.

## 0.5.1 · December 11, 2026

- Approach Play and Regular Stages in small steps, settle for 160 ms, and verify the actual pointer position before pressing.
- Check Windows input results and require a recognized stage chooser before clicking Regular Stages.
- Add `checkplay` for one Play click with a before, hover, and after image. Failed lobby clicks save the same diagnostic automatically.

## 0.5.0 · December 11, 2026

- Fit the visible Roblox client to 800 × 600 physical pixels before play and repeat.
- Script Story and Legend lobby clicks, room walks, world scrolling, and act selection using an 800 × 600 profile.
- Remove camera turns from the regular-stage lobby route. An unconfirmed transition stops movement, and a failed room walk re-enters through Play before another route.
- Hold the left mouse button briefly to let the game register each click.

## 0.4.0 · December 11, 2026

- Added Regular Stages navigation, short diagonal room searches, and Ryn visual markers and world-list scroll hints.
- Added the repeat command, which waits for a fresh wave before clearing and rebuilding the previous match's state.
- Extended build-site scoring along the full visible lane and adjusted spending to save for missing units before duplicates.
- Kept the Commander readiness and recovery rotation and automatic ability and upgrade management.

## 0.3.1 · December 11, 2026

- Added a four-Commander sequence with confirmed 25% and 56% expiry, cast receipts, and monitoring of sustained physical buffs.
- Added automatic recovery that clears stale timings and checks the ready indicators of all four copies before restarting.

## 0.3.0 · December 11, 2026

- Added lobby-to-match navigation, automatic lane detection and camera search.
- Added hotbar tooltip reading, terrain-aware placement and post-deployment upgrades.
- Added ordinary auto-ability handling and independent Commander and Wenda rotations.
- Added a scripted lobby-to-results regression test with caps, hill placement, ability use and upgrade ordering.

## 0.2.0 · December 11, 2026

- Added a type-ahead terminal level menu, Story act completion and persistent custom entries.
- Added visible-world picking, placement previews, local HUD OCR and foreground-checked Windows unit placement.
- Added lane coverage ranking, affordability checks, slot balancing, spend verification, bounded retries and F9 cancellation.

## 0.1.0 · December 11, 2026

- Added an installable Python CLI, Windows launcher, local settings, SQLite storage and rotating logs.
- Added an offline simulated placement backend, pause/resume/stop, bounded retries and evidence-checked cap discovery.
- Added experimental read-only Windows capture, capture bursts, PNG/JSON diagnostics and a global F9 stop on Windows.
- Added reusable labeled visual regions and a calibrated hotbar portrait gallery for screenshot recognition.
- Seeded two attributed community reference records and isolated them from observed simulator evidence.
- Added screenshot fixtures, automated tests, a source audit, Windows verification instructions and a development roadmap.
