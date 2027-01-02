# AA-CLI · Anime Adventures

AA-CLI is a Windows companion for Anime Adventures. Pick a stage and a team plan in the app. The macro reads the Roblox window, moves to the lane, places and upgrades units, and handles votes and results.

**[Download AA-CLI for Windows (ZIP)](https://github.com/Jerrytd579/AA-CLI/archive/refs/heads/main.zip)** · **[First run guide](#quick-start)** · [Modes and settings](#reference) · **[Troubleshooting](#troubleshooting)** · [What changed in 0.96.5](CHANGELOG.md)

[![Preview of a solo Summer Hunt showing unit placement, card voting, Windsong Auto and the final upgrade check. Click to download the 90-second walkthrough.](docs/media/first-run-preview.gif)](https://github.com/Jerrytd579/AA-CLI/raw/refs/heads/main/docs/media/first-run.mp4)

**[Download the 90-second walkthrough (MP4, 5 MB)](https://github.com/Jerrytd579/AA-CLI/raw/refs/heads/main/docs/media/first-run.mp4)** · Silent, with on-screen instructions. Open it in your video player, or double-click `docs\media\first-run.mp4` inside the extracted AA-CLI folder.

<details>
<summary>See the video chapters</summary>

| Time | What to look for |
| --- | --- |
| 0:06 | Opening the app and fitting Roblox inside it |
| 0:13 | Choosing a stage, **Solo** and **Once** |
| 0:27 | The opening vote and the placement counter above slot 2 |
| 0:40 | A Summer card vote, Windsong's green Auto switch and upgrades |
| 1:02 | The final Max check and the wave 48 result |
| 1:14 | Pausing, stopping and setting up two runs |

</details>

The video shows 0.82.0. The SPA editor now includes Elfy (Sylph). The gameplay is a time-lapse from a recorded solo Summer Hunt on Walled City, with an earlier Navy Bay session illustrating the live controls. The written guide uses Planet Greenie so you can follow it outside the event.

> [!IMPORTANT]
> **F7 pauses or resumes the macro. F8 stops it, even while paused.** Roblox keeps playing. AA-CLI uses your mouse and keyboard, including on a second monitor. Keep the game visible and supervise your first run. Some modes spend keys, portals or shop currency. Check the game and platform rules before using automation.

## Quick start

You need a Windows 10 or 11 PC, internet access for setup, and the desktop Roblox Player. After setup, you can run the macro entirely from the graphical app. You do not need Git or a code editor.

### 1. Install Python once

Python runs AA-CLI. If this PC already runs the macro, skip to step 2. If you already have Python, open **Windows PowerShell** from the **Start** menu and check the version using the last instruction below.

1. Open [Python for Windows](https://www.python.org/downloads/windows/) and download the **Python install manager**. Open the downloaded file and choose **Install**.
2. After installation, open the Windows **Start** menu, type **PowerShell** and open **Windows PowerShell**. Paste `pymanager install 3.12` and press **Enter**. Wait for installation to finish.
3. In the same window, paste `py -3 --version` and press **Enter**. A result such as `Python 3.12.10` means the launcher can find Python. Close PowerShell.

AA-CLI requires Python 3.11 or newer. The screenshots were made with 64-bit Python 3.12. If you already have the traditional Windows installer, keep **pip**, **Tcl/Tk** and the **py launcher** selected. See [Python's Windows setup guide](https://docs.python.org/3/using/windows.html) if the launcher is missing.

### 2. Download and extract the macro

1. Click **[Download ZIP](https://github.com/Jerrytd579/AA-CLI/archive/refs/heads/main.zip)**. On the repository page you can also choose **Code → Download ZIP**.
2. Open **File Explorer → Downloads**. Right-click **AA-CLI-main.zip** and choose **Extract All**. Pick a folder you can write to, such as **Documents**, then click **Extract**.
3. Open the extracted **AA-CLI-main** folder. If you see another folder with the same name, open that one too. Look for **AA-CLI.pyw** beside **README.md** and the **aa_cli** folder. If Windows hides file extensions, look for **AA-CLI** with the Python icon.

Keep these files together. If File Explorer still shows **Extract all**, you are inside the ZIP.

### 3. Prepare Roblox and open AA-CLI

1. Open Anime Adventures in **one** desktop Roblox Player window. Equip the team you want to use and stay in the lobby. You’ll choose your stage in AA-CLI in step 4.
2. Close game menus and pop-ups, leave the camera at its usual angle, and use the English game interface and normal WASD movement. Press **F11** if the player is full screen.
3. Double-click **AA-CLI.pyw** in the extracted folder. The companion opens without a command window. A first launch or update can show a small setup window while it downloads the components. Let it finish before opening another copy.
4. Wait for the player to fit inside the companion. The header says **Roblox docked** when visible. If the moon graphic still says **Waiting for Roblox**, [check the player window](#troubleshooting) before starting.

The game area needs at least 800 × 600 physical pixels plus its window borders and space for the controls. On a smaller display, **Settings** moves from the left side to a tab after **Console**.

### 4. Set up one solo match

Open **Run**. Use the settings in the left screenshot below. If Planet Greenie Infinite is locked, select another Infinite stage you can enter.

| Control | Choose | What it does |
| --- | --- | --- |
| Game mode | **Infinite** | Shows the available Infinite stages in the Stage list. |
| Stage | **Planet Greenie** | Tells AA-CLI where to go from the lobby. |
| Party | **Solo** | Checks for a one-player room. |
| Wave cutoff | Leave empty | Plays until defeat. Entering `50` instead requests Vote to Lose after wave 50. |
| Run type | **Once** | Starts one match and stops at the result. |
| Team order and Unit rules | Leave unchanged | A fresh installation uses the default team order. Returning players keep their active plan. |

| First run · Once | Optional next step · Repeat |
| :---: | :---: |
| ![Run tab set to Infinite, Planet Greenie, Solo, blank Wave cutoff and Once](docs/images/first-run.png) | ![Repeat selected with Stop limits showing Runs 2](docs/images/repeat-runs.png) |

**How this runs** explains your choices. Select **View command** to see what the app will send. The first example reads `infinite Planet Greenie --solo`. You can start the match without opening the command or typing anything.

### 5. Start and watch the first wave

1. Click **Start run** once. Let AA-CLI use the mouse and bring Roblox forward. Leave the game visible.
2. Wait while it enters the stage. **Leave the opening Yes vote to the macro.** It uses that screen to check the room, position the camera and look for the lane. Clicking Yes yourself can skip this check.
3. Watch the unit cards along the bottom of Roblox. This row is the **hotbar**. The macro selects a card, tries a spot and checks whether the game accepted the placement. It may wait for more money or try another spot.
4. Check the panel on the right. **PLACED** counts confirmed copies. **MAX** counts copies fully upgraded. The activity line reports ability presses separately.

![Earlier live AA-CLI session on Navy Bay with Roblox docked at wave 12 and a status panel listing all six hotbar slots](docs/images/summer-hunt-live.jpg)

*Reading this earlier Navy Bay run* — C.E.O. shows **3/3 placed** and **3 Max**. Windsong shows **4/4 placed** and **0 Max**. The separate **Windsong 4 Auto ON** message confirms the fourth switch. A full placement count alone cannot confirm an ability.

### 6. Pause, stop or play again

| What you want | What to do |
| --- | --- |
| Take the mouse back briefly | Press **F7** or click **Pause**. Waves and ability timers keep advancing. |
| Continue the same run | Bring Roblox back to the front, release the mouse buttons and press **F7** again. |
| Stop immediately | Press **F8** or click **Stop**. This ends automation and leaves Roblox open. |
| Finish the current match during Repeat | Click **Finish run**. AA-CLI waits for the result and skips the next run. |
| Check what happened | After the session stops, open **Console → Stats**. |

To play **two matches total**, open **Run → Repeat → Stop limits**. Enter `2` under **Completed runs** and leave the other fields blank. Choose **Back to run**, check for **Runs 2**, then click **Start run**. Use the timer only if you want to stop even during a match.

### Next time you play

Open Roblox and double-click **AA-CLI.pyw** in the same extracted folder. To update from a ZIP, stop the macro, close the companion and extract a fresh download into a new folder. Launch it from there. Your [local settings and match history](#diagnostics-and-privacy) are stored separately. Keep the old folder if you need its recordings.

## Reference

[Game modes](#game-modes) · [Farming goals](#farming-goals) · [Queue](#farming-queue) · [Team priorities](#team-priorities) · [Movement](#opening-position-and-theme) · [Support timing](#commander-windsong-and-elfy-sylph-spa-curses) · [Summer Hunt](#summer-hunt) · [Dungeon](#dungeon-farming) · [Development](#development) · [Code walkthrough](docs/architecture.md)

<details>
<summary>Optional terminal and Git setup</summary>

Older shortcuts and the walkthrough use **Start-GUI.cmd**, which can briefly show a console. Use **AA-CLI.pyw** for a windowless start. Use **Start-AA.cmd** for the standalone terminal or the **Console** tab inside the graphical app. Open one interface at a time so only one app listens for F7 and F8.

If you use Git, the equivalent to downloading the ZIP is to run these commands in PowerShell.

```powershell
git clone https://github.com/Jerrytd579/AA-CLI.git
Set-Location AA-CLI
pyw -3 .\AA-CLI.pyw
```

</details>

### Docking and monitors

The GUI starts on the display containing the player. Drag the companion by its title bar or header. On short, high-scaling displays, the compact layout can hide the companion title bar. Drag the status text in the compact sidebar to move it.

The player remains a separate Windows window. The GUI measures the game area, borders, scaling, and usable space on the destination display. It fits an 800 × 600 client or a larger 4∶3 size when Roblox enforces a higher minimum. The screen readers work in 800 × 600 coordinates and map inputs back to physical pixels.

During a move, the GUI waits for active input to finish. The worker checks the new client position before continuing. Let both windows settle. A second monitor does **not** give the macro an independent pointer or keyboard.

During live play, the Start button becomes **Pause**. The terminal also accepts `pause` and `resume`. Pausing keeps the worker and its saved towers. Roblox keeps playing, so waves, ability timers and a timed Repeat stop can still advance. Bring Roblox back to the front when resuming.

If you move or drag the mouse between actions or during a pending click, release its buttons and let it settle with Roblox in front. AA-CLI waits about a quarter second, aims again, and repeats the original screen checks. It keeps the current run and never repeats a press that already went out. A different application covering the destination still blocks input.

Use **Detach** while idle to restore the original player position. **Dock player** links it again. For a separate control window from startup, run `pyw -3 .\AA-CLI.pyw --detached`. If both windows cannot fit, move the companion to a larger display or use detached mode.

## Game modes

Enter the following commands **inside AA-CLI**. Type `modes` for categories, `levels` for exact commands, or `levels Shibuya` to filter the catalog. In the terminal, type a mode followed by a space, browse with the arrow keys, and press Tab to complete a choice.

| Goal | Example command | Behavior |
| --- | --- | --- |
| Infinite | `infinite Ant Kingdom --solo` | Continues until defeat or a manual stop. |
| Wave mission | `infinite Walled City --wave 50` | Requests Vote to Lose after completing wave 50. |
| Story | `story Walled City 2` | Selects the specified act. |
| Legend | `legend Magic Hills 1` | Requires the act number and an unlocked stage. |
| Raid | `raid Sand Village 2` | Uses the raid route and specified act. |
| Portal | `portal Sky` or `portal Puppet` | Selects the first exact name shown in the filtered inventory. Check its tier and remaining lives before starting. |
| Challenge | `repeat challenge` | Walks to the purple door, then returns to the lobby and re-enters after each match. No half-hour delay. |
| Daily Challenge | `repeat daily challenge` | Attempts the daily stage until cleared or stopped. |
| Heaven's Stadium | `stadium climb --solo --hordes` | [Play the offered Climb floor](#heavens-stadium) with Auto Hordes. |
| Infinity Mansion | `repeat mansion --hard` | [Choose Normal or Hard](#infinity-mansion). Repeat verifies the next-room or retry button. |
| Dungeon | `repeat dungeon --keys 0` | Resume an existing run. [See supported rooms and key limits](#dungeon-farming). |
| Free Dungeon Keys | `dungeon keys` | Checks available free claims. |
| Misty Village | `misty day` | [Choose Day, Night or Auto](#misty-village). |
| Summer Hunt | `repeat summer` | Starts solo and uses Replay at results. |
| Lobby navigation | `area mansion` | Travels to the destination without starting a match. |

The catalog lists recognized routes. Unlocks, team strength, map layout, menu changes, and event availability still determine whether a run succeeds. `levels add NAME` adds an entry under `other NAME`. A saved name alone does not teach the macro a new menu sequence.

### Infinity Mansion

1. Start in the lobby with the original camera direction. Choose **Infinity Mansion** on the Run tab. The macro uses Areas and walks into the glowing circle beside Nakimo.
2. In **Difficulty**, select **Normal (Easy)** or **Hard**. The game calls the easier option Normal. Hard offers a one-room skip on a win.
3. Leave **Party** on **Default** for a private launch. The macro checks the selected outline and room, chooses Friends Only and waits for **You (Host)** and **1/4**. Multiplayer uses the existing Find Match route where available.
4. Choose **Once** to stop after rewards or **Repeat** to follow the verified Next Room or Retry control. An optional **Completed runs** limit counts completed matches, including losses. A skipped room does not count as a second run.

In the terminal, use `mansion` for one Normal room or `mansion --hard` for one Hard room. Type **`repeat infinity mansion`** to advance after each win and retry a loss when the game offers Retry or Replay. Use `repeat infinity mansion --hard --runs 3` for up to three Hard matches. The shorter `repeat mansion` and saved queues still work. The game controls which room Next Room opens.

### Run type and party

- **Once** runs the selected destination once. For a Dungeon, the basic `dungeon` command plays one combat room.
- **Repeat** prefixes a destination with `repeat`. The GUI has an optional **Stop limits → Timer in minutes** setting. Leave it blank to run until stopped, a mode-specific limit is reached, or recovery fails.
- **Record** prefixes a destination with `record` and saves a diagnostic ZIP containing selected frames and actions. Use [Replay-Run.cmd](#diagnostics-and-privacy) to review it offline.
- **Solo** adds `--solo` for Story, Infinite, Legend, and Stadium. It checks for a one-player room. On the Infinite results screen, Solo Repeat waits for `0/1` before clicking Replay. Summer uses the solo route by default.
- **Multiplayer** adds `--multiplayer` to supported match routes. The worker waits for other players after its ready vote. It cannot be combined with `--solo`, `--wave`, or Dungeon mode.
- **Wave cutoff** accepts 1–9998 on Infinite. It requests a vote, so the run ends only if the game accepts it.

### Farming goals

On **Run**, choose **Repeat → Stop limits**. Enter any combination of **Completed runs**, **Wins** and **Consecutive losses** offered for that mode. Leave them blank for continuous farming. Choose **Back to run** or press **Esc** to return. Check the summary beside **Stop limits** before you start.

The first limit reached finishes the current result using the normal single-run cleanup. **Finish run** or `finish` requests that same exit during a session. **F8** and the minutes timer stop immediately. **Clear all limits** also clears targets you entered in other modes.

<details>
<summary>Set a two-match limit on Infinite</summary>

![Stop limits for Infinite with 2 completed runs selected and losses, Gems and timer blank](docs/images/limits.png)

</details>

```text
repeat summer --multiplayer --wins 3 --runs 8
repeat challenge --loss-streak 2
repeat infinite Ant Kingdom --solo --wave 50 --runs 4
```

The Summer example stops at three confirmed wins or eight matches, whichever comes first. A result without a readable title counts as a run and breaks a losing streak. A disconnect never counts. Infinite supports runs and loss streaks, including a successful Vote to Lose. Dungeon counts combat rooms. Free key checks have no match result. Normal completion rules such as a cleared Daily or a Dungeon key budget can stop a run sooner.

### Resource goals

Open **Run → Repeat → Stop limits**. Pick a reward type if the mode offers a choice, then enter the amount you want to earn. Each task accepts one resource goal alongside the other limits. Leave the amount blank to track earnings without a target. Only new rewards earned during this task count.

| Goal | Example | When the macro stops |
| --- | --- | --- |
| Gems | `repeat infinite Navy Bay --gems 500 --runs 8` | 500 confirmed Gems or eight results |
| Gold | `repeat story Walled City 2 --gold 1000` | 1,000 confirmed Gold |
| Pearls | `repeat summer --pearls 50000` | 50,000 confirmed Summer pearls |
| All chests | `repeat dungeon --keys 2 --chests 10` | Finish the boss inventory after ten verified openings, including rare chests |
| Rare chests | `repeat dungeon --keys 1 --rare-chests 2` | Finish the boss inventory after two verified rare openings |

**Gems and Gold** use the 800 × 600 reference view. Story, Legend, Infinite, Raid, Mansion and Stadium accept a signed, labeled gain on a verified result sheet. Gold still requires a printed label such as `Gold +275`.

Gems can also appear as a signed number beside a blue and pink gem under Wave. Two pictures must agree on the result, wave and amount. The macro checks the summary or the final buttons, including Next Room in Mansion. A gain shown twice counts once. A wallet total, an active wave alone, a Summer pearl or a changing amount gives no credit. Three consecutive unreadable target rewards stop Repeat and hold the queue for review.

For example, `repeat mansion --gems 150 --runs 5` stops at 150 confirmed gems or five finished rooms, whichever comes first. Saved Mansion and Ant Kingdom results exercise the icon reader. Other layouts remain experimental.

**Dungeon** credits a chest only after it can verify the inventory decrease. The chest goals above apply to the older inventory layout. Chest claims after the three new floor bosses still need verification. Leave these goals blank for the reworked Dungeon.

Open **Console → Stats → Rewards** to filter confirmed gains and chest openings by destination and date. The farming CSV includes the same totals. Each chest has its own history entry and adds no extra match. Older history cannot supply missing earnings.

### Farming queue

Choose a destination and goals on **Run**, apply your priorities and use **Queue → Add run**. Repeat for each task. **Replace selected** copies the current Run preview and priorities over one row. The saved list survives a restart. Start in the lobby with **Start queue**. The terminal uses the same list.

```text
queue add daily challenge
queue add repeat infinite Ant Kingdom --solo --wave 50 --runs 2
queue add repeat summer --multiplayer
queue
queue start
```

This example checks the Daily once, plays two Infinite matches and then farms Summer Hunt. Use `queue move 2 1`, `queue replace 1 challenge`, `queue remove 1` or `queue clear` to edit the list. Each task restores its own plan for the equipped hotbar. The game keeps your equipped units.

Put continuous farming and Dungeon Keys last. For an intermediate Dungeon, use `repeat dungeon --keys 1` to finish a full Dungeon, optionally with a chest goal. Room goals can leave the board open. A Daily can finish when already cleared. Use a completed run, win or resource target for other intermediate Repeats. The minutes timer applies only to the Run tab.

Between tasks the macro returns to the lobby and confirms the landing before starting the next destination. A failed transition, a blocked task or a loss streak limit stops the queue. **Finish queue** waits for the current match. **F7** pauses and **F8** stops immediately. Starting again begins at the first task.

### Resume an interrupted queue

Return to the lobby, close any open game menu and open **Queue**. Review the saved task and choose **Resume**. The equivalent terminal commands are `queue progress` and `queue resume`. Resume checks two lobby frames and starts a fresh field at the unfinished task. Confirmed results, wins, loss streaks, currency earnings and consecutive unreadable reward counts carry over. A battle that never showed a result does not count.

The saved progress belongs to the exact list of destinations, commands and plans. If the list changes, load the original routine to restore the match. **Start queue** or `queue start` starts from task 1 and replaces the previous checkpoint. Completing the last task removes it.

A failed transition keeps the next task ready for the lobby. An interrupted Dungeon, Portal or Raid may already have used a resource. Review the remaining budget and start a new queue for those cases. A loss guard or three unreadable targeted currency rewards also requires review. A saved checkpoint never starts play by itself.

### Named routines and team plans

On **Queue**, select a task, choose a team profile and click **Set task plan**. This copies placement, upgrade, walking, room and card settings for that task. It leaves the equipped team in Roblox unchanged. If you later edit that profile, assign it again to update the task.

Open **Routines** and enter a name to save the list. Select a name to preview destinations and plans. **Load into queue** returns to the editor. Review it before starting. Deleting a saved copy leaves the working queue intact.

```text
queue profile 2 Pearl team
queue save Weekend farming
queue list
queue load Weekend farming
```

`queue profile 2` copies the current active plan. Use `queue update Weekend farming` to overwrite a saved copy or `queue delete Weekend farming` to remove it. Names are case insensitive.

## Team priorities

Use **Run → Team order** or open **Team** to set placement and upgrade order. **Unit rules** lets a setting follow a specific unit when it moves to another slot. Equip the team in Roblox before starting.

**Profiles** saves and loads named copies of your team settings. Enter a name and click **Save as** to keep your current plan. Select a name under **Load a saved team** to preview it. Choose **Load profile** to apply it. Your stage and Dungeon key limit stay unchanged.

The app remembers your active team settings locally. Changing them leaves named copies alone until you save over one. Profiles include movement, support SPA curses, Dungeon preferences and Summer card order. Terminal plan edits apply to the current session.

<details>
<summary>Set the placement and upgrade order using the mouse</summary>

1. While the macro is idle, open **Team → Placement**. Match the slot numbers to your hotbar from left to right.
2. Drag a row by its dotted grip or click its arrows. Move your first defender up. Untick a slot to skip it. Leave **Cap** blank for the game limit, or type a lower number. Allow at least four copies for a Commander, Windsong or Elfy (Sylph) rotation.
3. Open **Upgrade**. Move the unit you want to upgrade first to the top of its group. The two switches below the rows put income units first and coordinated supports last. Click either switch to change it.
4. After an edit, **Save priorities** changes to **Save changes**. Click it, then **Back to run**. To keep a named copy, open **Profiles**, enter a name and choose **Save as**. Equip the corresponding units in Roblox yourself.

| Placement | Upgrade |
| :---: | :---: |
| ![Placement tab with six enabled hotbar slots, empty copy caps and reorder arrows](docs/images/placement-order.png) | ![Upgrade tab with economy first and support last both switched on](docs/images/upgrade-order.png) |

</details>

The same settings are available in the console.

```text
plan place 2:1 1 4 5
plan upgrade --focus 2 1
plan economy-first on
plan supports-last on
plan
```

This plan places one copy of slot 2 first, then fills slots 1, 4, and 5 up to their game limits. **Slots omitted from a placement plan are disabled.** An upgrade order works differently. It puts the listed slots first within their groups and keeps remaining towers eligible. Focus mode works on one damage tower until it reaches Max or stalls.

By default, AA-CLI tries to fill all detected slots before upgrading. With **Max CEO and Bulby first** on, every placed copy the macro has identified and located must reach Max before the team can spend on upgrades. This includes Dungeons and custom upgrade orders. If a farm is unaffordable or hard to select, the worker retries it while continuing to process abilities, votes, placement retries and results. Turn the rule off to allow team upgrades during those waits. **Upgrade supports last** works independently. Use `plan reset` to clear the entire plan, including card and room preferences.

### Unit rules that follow the hotbar

Open **Run → Unit rules** or **Team → Unit rules**. Choose a saved or recently detected unit, or type its full hotbar name and press Enter. Set any combination of starting terrain, copy limit, placement rank and upgrade rank. Click **Save unit rule**. Assign the updated plan to any saved tasks where you want it.

| Starting terrain | Preview a named team |
| :---: | :---: |
| ![Unit rules showing Water Goddess (Holy) and the automatic green platform placement hint](docs/images/unit-rules.png) | ![Profiles with a named Summer team and a separate Load profile button](docs/images/profiles-team.png) |

```text
plan unit Carrot (Ultra) --terrain hill --cap 2
plan unit Shadow Sorcerer (Ritual) --place 1 --upgrade 1
plan unit remove Carrot (Ultra)
plan unit reset
```

A new rule for the same name replaces its previous settings. Rank 1 comes first. Tied cards keep their slot order. A rule can reduce a slot's copy budget. Disabled slots stay disabled, and economy-first and supports-last still control upgrade groups. A terrain hint can be corrected by a placement message from the game.

Rules match the recognized hotbar name, ignoring punctuation, case and cosmetic Shiny or Skin suffixes. Use the complete evolution name for limits and priorities. Terrain can be set once for a family, so `plan unit Water Goddess --terrain hill` includes Water Goddess (Holy). A terrain setting for the full name takes precedence. A label typed on a slot is for display only. Unreadable cards follow the slot plan. A four-card support sequence still requires four confirmed copies.

### How the opening walk recovers

The percentage measures distance along the bends from the heart toward the entrance. Arrival needs both a position within 3.5 percentage points of the target and a gap of at most five **minimap** pixels from the lane. This scale is independent of your display resolution.

When the arrow disappears twice in a row, AA-CLI releases the keys and checks again without moving. A fresh arrow on the same road can continue the walk. If it stays hidden or the opening vote closes, AA-CLI stops following the minimap. A screen edge alone cannot trigger a second walk after the chosen position is confirmed.

### Opening position and theme

Open **Settings** on the left of the player. On a narrow display it appears as a tab after **Console**. Drag the slider or use **−** and **+** to adjust by one point. The arrow keys also work when the slider has focus.

Choose **Midnight** (the original), **Forest**, **Ember**, or **Rose** under **Theme**. Colors change immediately and persist across restarts. The Windows taskbar and title bar use the same two-color AA logo as the app header. The theme belongs to the desktop app, so loading a different team keeps your colors.

<details>
<summary>See the wide layout in Ember</summary>

![The left Settings column with a 65% track target, three movement controls and four themes beside the player area and the Run tab](docs/images/companion-settings.png)

</details>

Use a whole number from **0% at the heart** to **100% at the enemy entrance**. The default is **50%**. A lower percentage keeps the character closer to the base. The percentage follows the length of the green track around bends.

**Teleport to Spawn** runs before the lane walk. AA-CLI keeps the pointer in the Settings list while scrolling. Once it finds the Spawn arrow, it checks the name again on hover. If the list moves too far, it reads the new position once before closing Settings. An unverified row leaves your current position unchanged. The lane walk still runs if enabled.

AA-CLI saves the opening map even if the Start vote appears late. When a player covers the heart after teleport, the earlier map can supply the road. The macro still checks your current arrow twice. If the tip of the heart is always hidden, both upper halves must agree in two views to establish which way to walk. A single visible half can only support a 50% target. A nearby road alone leaves progress unknown. If the walk falls short, `captures/last-missed-walk.png` in the local data folder keeps just the two minimaps from the latest missed walk.

Changes save automatically for the next run. **Reset movement** restores the track target and the three switches while keeping unit, room and card choices. Save the team again under **Profiles** to update a named copy. Stop an active run before editing movement.

| Command | Effect |
| --- | --- |
| `plan lane 65` | Aim for 65% of the route from the heart. |
| `plan walk-to-lane off` | Stay where the character lands. Keep scanning the path for placement. |
| `plan click-to-move off` | Allow keyboard walking only. Skip field-only walks and the Roblox movement setting fallback. |
| `plan teleport-spawn off` | Skip the initial Teleport to Spawn. Camera setup and lane walking remain independent. |

All three switches start on. Replace `off` with `on` to re-enable one. `plan` displays the selections. `plan reset` clears movement settings along with all other plan choices.

### Placement, upgrades, and abilities

1. The worker checks Spawn and positions the camera before voting. On a readable minimap, it follows the track toward the selected percentage. The sidebar shows progress from the heart and distance to the lane. With an unclear map, the fallback can only aim for nearby road. The opening walk stops if the vote disappears. The worker never walks after placing a unit.
2. Placement uses the hotbar, placement preview, visible limits, and confirmation signals. The first time a card is hard to read, the worker checks its larger tooltip. Hill units such as Water Goddess wait for matching green ground in two views. If all platforms are occupied, other units can take a turn while the hill copies stay on the retry list. On crowded maps the planner checks gaps beside occupied circles, keeps damage units near the lane and tries to keep supports within mutual range. A late low-funds notice frees the proposed spot for another attempt while the worker verifies the previous counter. CEO and Bulby use space without claiming defensive coverage. Commander, Windsong and Elfy (Sylph) start near damage units when the cluster fits.
3. When a slot repeatedly fails, confirmed towers get an upgrade turn before another short placement search. After Max, unfinished slots rotate continuously until deployment is complete or the match ends. A new tower goes back into the upgrade queue.
   - Explosion Mage gets **Set Target** as soon as each placement is confirmed. The macro aims at the center of the Roblox play area, checks for **Explosion Target set!**, and keeps a separate result for each copy. If the previous copy’s message is still visible, the macro briefly waits for it to clear so each copy needs a fresh confirmation. A vote interrupts targeting until the field is clear. The placement-only test leaves abilities alone.
   - Shadow Sorcerer casts Ritual once per match. Two matching counter readings must confirm a vacancy before the macro releases the old position. It tries that spot first, then resumes the normal search.
   - If focus changes after the press, the macro checks the counter again. A replacement still needs its own placement confirmation and upgrades. The final Max check waits for that work. Votes, results and scheduled abilities retain priority.
4. Upgrades revisit saved tower positions. A dim green button puts that copy on hold. The first change in funds can trigger a retry right away. After repeated unaffordable visits, the macro groups small payouts for up to 3.5 seconds (1.25 for CEO and Bulby). A newly detected wave releases the hold early. A copy becomes eligible again after five seconds even with an unchanged balance. Multiple copies need Max from two different click points with matching titles. A clear selection arrow over a neighbor invalidates the reading. A final Unit Overview check can finish missed copies, including towers already present when starting mid-match. An unreadable list keeps the Max confirmations from individual towers. Only copies without a saved position need repeated Overview checks.
5. A clear marker on another copy also prevents spending on that panel and toggling the wrong support. Ordinary active abilities use the unit panel. Four confirmed copies are required for a coordinated Commander, Windsong or Elfy (Sylph) sequence. These units continue through normal upgrades.

<a name="commander-and-windsong-spa-curses"></a>

### Commander, Windsong and Elfy (Sylph) SPA curses

Between runs, open **Settings → SPA curses**. Enter the signed seconds-per-attack (SPA) change shown on each unit. Use `0` for no curse. A positive percentage lengthens the cooldown. A negative percentage shortens it. The preview shows the cooldown and all four Auto times as you type. Choose **Save timings** to keep the three values, or **Cancel** to discard the draft.

<details>
<summary>See the Settings tab and all three timing previews</summary>

| Settings on a narrow screen | SPA curses |
| :---: | :---: |
| ![Settings tab with the 50 percent track target, movement switches and SPA curses button](docs/images/settings.png) | ![Commander, Windsong and Elfy (Sylph) with signed SPA values, their four Auto times and Save timings](docs/images/support-timings.png) |

</details>

The fields accept up to two decimal places and an optional percent sign. **Defaults** restores Commander at +6.4%, Windsong at +6.7% and Elfy at 0%. Save to apply the change. Profiles keep their own percentages. The screenshot shows an example with a +8% Elfy.

| Support | Example SPA | Cooldown | First | Second | Third | Fourth |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Commander | +6.4% | 63.84 s | 0.00 s | 5.84 s | 31.92 s | 37.76 s |
| Windsong | +6.7% | 64.02 s | 0.00 s | 6.02 s | 32.01 s | 38.03 s |
| Elfy (Sylph) | +8% | 64.80 s | 0.00 s | 6.80 s | 32.40 s | 39.20 s |

Each group waits for four confirmed copies within mutual range. The macro keeps the first copy and orders the other three to shorten the longest pass between supports, including the pass back to the first. This changes the Auto order only. Placement and upgrade priorities stay the same.

The estimated cooldown is `60 × (1 + SPA / 100)` seconds. Copy three starts halfway through it. Copies two and four start after their partners by the same delay, calculated as `cooldown − 60 + 2` seconds and limited to 5–7 seconds. The two seconds allow for a late recast. With no curse the targets stay at 0, 5, 30 and 35 seconds. Auto stays on after the fourth press.

**Elfy needs the Sylph evolution.** The [unit guide](https://anime-adventures.info/unit/elfy-sylph) lists a global limit of six. AA-CLI targets four close copies for the rotation. Verdant Enchantment boosts magic damage by 50% for 30 seconds. Another buffed Sylph can raise that to 100%. The [unit stats](https://wikistshub.com/en/aa/elfy-sylph) list hybrid placement and a range of 25. A hotbar label that reads only **Elfy** cannot start the rotation. Check for **Elfy (Sylph) 1 Auto ON** in the log after four placements.

Use one magic buffer if you can. [Players report that Windsong and Elfy do not stack](https://discord.com/topics/994219170101219408/1583610630571823298). Each has an independent four-copy counter and clock. The [community guidance on SPA curses](https://discord.com/topics/994219170101219408/1580554264265228290) concerns the signed curse value. Leave Elfy at `0` if she has no curse. Her switch times have been tested offline. Continuous 100% coverage has not been verified in a match.

**During a Summer vote**, the macro handles the cards first. If a vote hides the result of an Auto click, the macro reopens that copy to check the switch. If the vote runs past the one-second allowance for a scheduled press, confirmed switches stay on and the remaining copies wait one full cooldown from their original targets. For example, Windsong's second switch moves from 6.02 to 70.04 seconds at the default SPA. Placement and upgrades continue while it waits.

**Why a buff can drop.** A support can pass on a stronger effect while it is buffed. The [four-unit guide](https://www.destructoid.com/how-to-100-buff-with-erwin-wendy-leafy-anime-adventures/) describes the 30-second expiry and the delay before Auto casts again. If a cast comes too late, the next caster may lose its own buff first. The [Commander](https://anime-adventures.info/unit/commander) and [Windsong](https://anime-adventures.info/unit/windsong) guides also report drift during long matches. The new spacing gives that handoff more time. A log entry of **Auto ON** confirms the switch. Later cast times and buff strength are controlled by the game.

**What 100% means.** A full-strength cast doubles the relevant damage. A 30-second effect can still expire between casts. For example, the [offline model](docs/architecture.md#support-timing-checks) predicts a 2.4-second gap for +8% Elfy even when every later cast is strong. The new timing helped all three units in short tests. If individual copies keep slipping out of sync, weaker casts can still return.

The terminal uses the same settings. Run `plan` to inspect the calculated targets.

```text
plan commander-spa +6.4
plan windsong-spa +6.7
plan elfy-spa +8
plan
```

Use `plan commander-spa reset`, `plan windsong-spa reset` or `plan elfy-spa reset` to restore one default. A running match keeps the settings it started with. Update a named profile or reassign a saved queue task to change its stored values.

### Movement preferences

On a clear minimap, the character keeps walking through turns while the macro reads the player arrow. The walk stops to check a missing marker, a blocked route, a closing vote or a covered view. Misty Village, Summer Hunt and Raid entrances also keep moving between directions until a menu or interruption appears. Use **F7** to release the keys and pause.

For live Play, Repeat and queue runs, `routes` shows the next Regular Stages route order and how often the last 12 verified walks reached the selector. The routes share the same hall across worlds. A recent success gets more weight and a failed route moves to the back on the next try. AA-CLI still returns through Play before taking a different route. Interrupted walks, unconfirmed key holds and unclear views do not update `route-memory.json`.

With Click to Move disabled, an opening walk that stalls twice can try one keyboard sidestep of up to 0.32 seconds. The vote must still be open and the minimap arrow visible. Type `routes off` to disable learning, learned ordering and the sidestep. Type `routes on` to enable them again or `routes clear` to forget saved walks. Make changes while idle.

### Placement memory

Live Play, Repeat and queue tasks remember confirmed tower locations after a result. If at least 88% of the larger lane mask overlaps a previous layout for the same destination, AA-CLI checks for matching unit names and terrain. It can favor a fresh candidate within 14 reference pixels of a successful site when its lane score is within 5% of the best choice. Hill platforms, support spacing, previews and counters still govern placement.

When an explicit terrain message follows a press and the card count stays unchanged, the macro can remember that spot. Two completed matches with a refusal within ten reference pixels lower its priority among similar lane choices. A nearby success clears the warning. The spot remains available when it provides substantially better coverage or is the only legal choice. Low funds, crowding, preview colors and uncertain clicks cannot teach a refusal. Hill units still need a matching green platform on two consecutive views.

Type `sites` in the console for a summary. Memory starts on. Use `sites off` to pause learning and reuse, `sites on` to enable both, or `sites clear` to forget the saved placements. Make changes while idle. The local file `site-memory.json` holds up to 48 layouts with 96 successful sites and 32 refused patches per layout without screenshots. Recording, preview and offline replay ignore this file.

### Recovering a match

If Roblox moves or changes size while the macro is placing or upgrading units, keep the original player open. Give it focus and let the window settle. The worker waits up to 90 seconds, checks the client dimensions, then reads two new frames. It keeps confirmed units and pending placement counts. A replacement game client or a field that no longer lines up cannot inherit the old click positions.

Small camera shifts can move the saved positions together once the same terrain agrees across separate frames. A stray in-game Settings panel can close automatically. Use **F7** before changing game settings yourself and **F8** to stop.

**Repeat** can re-enter the same Story or Legend act, Infinite, Heaven's Stadium Climb, Infinity Mansion, Summer Hunt, Misty Village, Challenge and Daily Challenge after two consecutive lobby readings. Stadium and Mansion use the floor or room confirmed by the game. Raid re-entry requires the 800 × 600 layout and **Unlimited** availability checked twice. Portals, free key claims and custom levels stay excluded. Dungeon recovery can resume only the existing run.

The same rules apply while waiting for recovery. A disconnect dialog must show **Leave** and **Reconnect** before the worker can press **Reconnect**. The interrupted match adds no win, loss or run. Confirmed goals and the queue position carry over, and the next map gets fresh placement coordinates. A completed match resets the limit of two consecutive re-entries. **Play** and **Finish** never start another match through this recovery path.

If the lobby replaces Replay after a completed standard stage or Summer Hunt, Repeat checks it twice before re-entering the same destination. Public matchmaking can show the lobby while searching, so a lobby alone cannot restart that search. A disconnect still needs the complete dialog. A missing Summer payout counts as one unreadable reward. The match keeps its original result.

After a verified Replay or Summer Find Match request times out, the recovery wait looks for two fresh Start votes, a disconnect or an eligible lobby. It never presses Replay from the wait. A wave number left behind the results cannot confirm a new field.

### Automatic recovery

Recovery is on automatically for live **Play**, **Repeat** and queue tasks. A blocked step or rejected site still gets its usual short retries. If the walk fails, placement runs through three full passes without confirming a tower, or the field becomes unreadable, AA-CLI checks for a safe way to continue. A field loop with no input for 12 active minutes also triggers a check. Time spent paused or waiting for the mouse does not count.

The macro also checks what the game confirms. A jump or a repeated click cannot reset these checks.

- When deployment or upgrades are unfinished, twelve active minutes without another wave, placement, cap or Max trigger recovery.
- Three active minutes of identical field and balance samples trigger a wait for a changed view. Long boss fights can continue after Max while the field is moving. Infinite keeps its separate eight-minute check on the same readable wave.
- At least twelve upgrade visits over two active minutes without Max evidence or a disabled upgrade button trigger a rescan. A confirmed wait for income clears this count.

**Recovering** means the task is still active. AA-CLI rechecks the original Roblox window without jumping. Checks are normally 15 seconds apart, or three seconds apart at the Misty Village entrance. Keep the player visible and in front. Two matching views and released controls are required before work resumes.

- **Walking** can restart from a confirmed lobby. A stage selector that opened late lets the macro continue without walking again. A failed opening walk on the field leaves the avatar where it is and starts a fresh lane scan.
- **Placement** needs the same hotbar. Existing towers and pending clicks also require the original camera view. If one click had a hidden counter, the worker can inspect that card up to three times without pressing the map again. Two readings must agree on exactly one extra copy. Without a previous count, a new object must also persist at the original site in a match started by this run. Ambiguous clicks wait for results or an eligible lobby return.
- **Disconnects during recovery** follow the same Repeat rules as normal play. Two views must show the complete dialog and the Reconnect button must still be there after hovering. The worker sends one request and waits for two lobby readings. It never launches a fresh match for Play or after a terminal error.
- **Results** still count toward the original goals. The macro can retry up to three times during entry and three times on each field. After the field limit it keeps watching for results or a supported Repeat lobby return. Recovery alone never completes a queue task.

### Idle prevention

After placement and the final Max check finish, AA-CLI can tap Space to prevent an idle disconnect. It waits for **ten full minutes** of inactivity. Keyboard and mouse activity in your Windows session restarts the wait. The macro checks the time of the last input without recording what you typed. Time paused or waiting for your mouse does not count.

Before pressing Space, AA-CLI checks the screen again. Pending placement retries, upgrades, ability sequences, ballots, menus, rewards and recovery take priority. Repeat Dungeon Keys uses the same minimum interval and checks for a clear lobby between completed scans.

**F7** pauses the worker. **F8** stops it. If a stage cannot be confirmed and the retry limit has been reached, the worker saves a report and stops on that screen. Check the activity message or type `status` before restarting.

## Heaven's Stadium

Use `stadium climb` for one match or `repeat stadium climb --solo --hordes` to keep climbing alone. Start from the lobby, elevator or Climb card. The macro checks the floor the game offers, verifies the room and shows the arriving floor in the live panel. A running floor can be recognized by its title and wave. **Solo** requires a one-player room and a fresh 0/1 Start vote. Use `--multiplayer` for Find Match.

**Repeat** follows the verified result. Retry stays on the same floor. Next Floor advances by one. The macro checks both buttons even when the Auto Hordes warning covers the top of the row. When the floor matches, Retry counts as a loss and Next Floor counts as a win. If a different floor loads or the result does not match, the macro withholds gameplay. Add `--runs 5` to stop after five completed matches, including losses.

The opening stays at the central spawn so the unit sites remain centered. **Auto Hordes** is optional. It waits for a confirmed unit and an active wave, then checks the switch up to five times. A successful press is never repeated during that match. These checks have been exercised on simulated screens. Live timing and text recognition still need confirmation.

## Misty Village

Start in the lobby or at **Misty Village Stages**. The macro can also continue from a matching selector, a private portal or host room, or a running match with a readable stage title. Use **Stage** in the run planner or enter one of these commands.

| Command | Stage selection |
| --- | --- |
| `misty` | Auto prefers Night and can choose Day if Night is locked. |
| `repeat misty day --runs 3` | Play Day three times. |
| `repeat misty night` | Play Night only. If it is locked, the macro stops before entering Day. |

The approach keeps walking through dark trees while the event clock remains visible. Movement stops at **Misty Village Stages**. After an interruption, AA-CLI checks for the menu before finishing any remaining walk.

The default route checks Friends Only and a one-player host room. Add `--multiplayer` to use Find Match. Both routes check the arriving stage twice. During the opening vote, the game can hide the title. If AA-CLI just launched a named stage, the **Village Defenses** panel and the start vote can confirm arrival. A conflicting title blocks play.

Repeat returns through the lobby and checks the stages again. **Night falls in** means Night is still closed. Use `repeat misty day` to keep playing Day without a run limit. The private Day route reached the match and returned to the lobby after a defeat in a live test. The updated movement and next entry were checked with saved frames.

## Summer Hunt

From the lobby, keep the default camera facing the Summer Event entrance. After teleporting, AA-CLI checks the sign and yellow circle, then holds W and steers toward the entrance until a menu appears. It can follow the circle as the sign moves out of view. A pause or invitation releases the keys and requires a fresh check of the sign before walking again. Look for **Select Mode confirmed** in the log. If the path stays blocked, the walk times out and lobby recovery takes over.

If you restart beside the yellow circle, leave the event sign and both sides of the circle visible. AA-CLI can walk in from there without repeating the full approach. An open **Select Mode** menu takes priority.

Choose **Run → Summer Event** to play Summer Hunt. Use `summer` for one solo run or `repeat summer` for solo replays. `repeat summer --multiplayer` uses Find Match for entry and rejoining. At the end of a match it checks for the Find Match label beside Replay on both three- and four-button result screens.

If the macro stopped with **Victory** or **Defeat** still open, you can start `repeat summer` on that screen. AA-CLI checks that it belongs to Summer Hunt, presses **Next**, collects the drops and checks for **0/1** before choosing solo **Replay**. It waits for the next Start vote and leaves the old payout out of the new session total. **Once** never starts a second match.

<details>
<summary>Follow the Summer Hunt example in the video</summary>

1. Check that the event is available. From the lobby, choose **Run → Summer Event**.
2. Choose **Solo** and **Once**. **View command** shows `summer`. Select **Start run**.
3. Leave the card ballot open for AA-CLI. At **0:40** in the [walkthrough](https://github.com/Jerrytd579/AA-CLI/raw/refs/heads/main/docs/media/first-run.mp4), the macro votes for **Enemy Health I** and goes back to placing units. The example ends at wave 48. Your result depends on the stage and team.

| Starting Summer Hunt | Adjusting votes |
| :---: | :---: |
| ![Summer Event with Solo, Once and the first three card choices](docs/images/summer-run.png) | ![Summer card priority list with Up, Down, Top and Default controls](docs/images/summer-cards.png) |

</details>

Select **Summer card priority** under **Run → Summer Event**. Choose a card, then click **Up**, **Down** or **Top**. You can also press **Alt+Up** or **Alt+Down** in the list. Changes save for the next run. **Default** restores the original order.

Move a card above **Highest pearl bonus** to give it priority regardless of payout. For cards below that row, the largest readable pearl bonus wins. Row order breaks ties.

When a ballot appears, AA-CLI interrupts placement or upgrades and closes any selected unit. If the unit still covers the left card after two tries, it compares the other two choices. The activity log shows the selected card and the Vote press separately. The macro waits for the ballot to clear before resuming play.

The default standard-card order follows the Ryn preset, read left to right.

| Rank | Cards |
| --- | --- |
| 1–4 | Shield, Regen, Health, Speed |
| 5–8 | Range, Cooldown, Attack, Yen |
| 9–12 | Explosive, Resistant, Spellproof, Plated |
| 13–16 | Random Curses, Random Blessings, Active Cooldown, Boss Damage |

```text
plan cards leyline pearls health speed
repeat summer
```

This example always chooses Leyline when offered. Otherwise it favors the largest pearl bonus, with Health and Speed first among ties. Use `plan cards reset` to restore the preset.

When the vote appears, the worker closes any selected unit panel, cancels the placement preview, waits for three card counters, and rechecks its choice before voting. It reads the field again after the vote. If none of the offers can be read, the game may choose.

### Farming to a pearl target

Choose **Summer Hunt → Repeat** and fill in **Pearls** or enter `repeat summer --pearls 50000 --runs 8`. The first target reached stops before the next replay. A pearl goal can finish an intermediate queue task. Use a run cap if you also want a hard match budget.

The counter starts at zero for each new task. It ignores any result already open at launch. Before clicking Next, AA-CLI compares the amount beside XP with the pink number beneath Wave. If the summary is unclear, it checks up to four views of the Replay row for two matching amounts. Each completed match can add one payout, even when you choose **Finish run**. The counter excludes your starting balance and any spending.

If the live panel shows **missed**, the displayed amount is a subtotal. **Console → Stats → Rewards** shows the exact amount and the number of verified payouts out of completed Summer matches. The CSV export includes missed payouts. The hourly rate uses only timed matches with a readable reward. Three consecutive misses stop a pearl-targeted task and its queue for review. A later verified payout clears the streak and preserves earlier misses in the task total.

When the Replay row is visible but the amount cannot be verified, AA-CLI keeps only the latest 122 × 25 pixel reward crop in `captures/last-unreadable-pearls.png` in the local data folder. Missing amounts in old logs cannot be reconstructed from a wallet balance.

## Dungeon farming

**The three-floor Dungeon has partial support.** The first live tests cleared Fiend City and Haunted Academy on Floor 1. Map selection, retry guards and team checks also have saved-screen tests. A full three-floor clear, the new boss chest inventory and automatic purchases in the new Shop still need live verification.

1. Open **Run** and choose **Dungeon → Combat**. To continue an active run, choose **Repeat** and set the new key limit to **0**.
2. Select **Dungeon options → Room order**. Move preferred rooms to the top. The macro checks the preview before entering and skips locked rooms and disabled choices. With the default settings, it looks for Battle Rooms, Treasure Rooms, the Forge and the Floor Boss.
3. In **Reserve units**, check the substitute list described below. The first time you use swaps, start with six equipped units and a few spare units in Collection.
4. Choose **Back to run**, then **Start run**. The live panel shows the floor and number of key requests. **F7** pauses or resumes. **F8** stops.

<details>
<summary>See the Dungeon controls</summary>

| Key limit and activity | Room order and permissions |
| :---: | :---: |
| ![Dungeon Combat selected with a new key limit of 1 and a button for Dungeon options](docs/images/dungeon.png) | ![Dungeon room order showing skipped rooms and the three optional permissions](docs/images/dungeon-opt.png) |

</details>

| Rooms setting | When enabled |
| --- | --- |
| **Shrine deals** | Accept a verified treasure deal that adds a Super Curse for the run. |
| **Cursed rooms** | Allow fights that add a lasting Curse. |
| **Pause for Shop and Crossroads** | Consider a Shop when Coins are visible, or a Crossroads with Reveal. Make the purchases or path choice yourself, return to the map and press **F7**. |

All three settings start off. Room priorities cannot enable them. The macro leaves Room Key spending, Star Rooms, Secret Rooms, Lotus Garden and the Depths to the player. If it cannot verify a permitted room, it stops before sending a Battle click.

### Team changes

Open **Run → Dungeon → Combat → Dungeon options → Reserve units**. Type the full name shown in Collection, optionally pick its secondary element, and choose **Add**. Move the strongest choices to the top. Use **Profiles → Save as** to keep a named copy. Turn off **Auto-replace banned units** to disable swaps without losing the list.

```text
plan reserves wind=Windsong "Zombie (Risen)" "water=Water Goddess"
plan reserves reset
plan dungeon-swaps off
plan dungeon-swaps on
```

The first command sets the whole list. Quote names containing spaces. The optional element labels follow the Collection filters in order, using `fire`, `water`, `lightning`, `wind`, `rose`, `light` and `dark`. A hint narrows a search. It cannot make a banned unit eligible. Reset clears preferred names. Unfilled replacement slots draw distinct allowed elements at random. Two crossed-out slots call for two replacements. No crossed-out slots means the team stays as it is.

When a room crosses out a unit, the macro opens **Review Units**, checks the whole replacement plan, then right-clicks each reserve and chooses its outgoing slot. The original is eligible to return when a later room permits its element. Check the team if you stop mid-run. The list of substitutions lives only in the current session.

### Room priorities and Run Keys

The terminal uses the same settings as Dungeon options. For example, to prefer the Floor Boss, then Battle Rooms, and continue an existing run without spending another Run Key, use the following commands.

```text
plan rooms boss hoard
repeat dungeon --keys 0
```

Unlisted room types keep their relative order. `plan rooms reset` restores the defaults. Older profile names still work. `hoard` means Battle Room, `relic` means Treasure Room and `rarechest` means Cursed Room.

Use `plan dungeon-shrines on`, `plan dungeon-curses on` or `plan dungeon-assisted on` for the optional settings. Replace `on` with `off` to disable one.

The green **Enter Dungeon** button can spend one Dungeon Run Key. The yellow **Resume Dungeon** button, room selection and retries use the existing run. The new key limit defaults to one and accepts 0–999. Use `--keys 0` for resume only. A Room Key is a separate item.

Repeat tries a lost room once more when the same floor, map position, stage and bans are still verifiable. A second loss ends the session.

For older 20-depth recordings, the existing readers still handle shop debits, retry hearts, boss selection and verified chest counts. They save chests at depths 5, 10 and 15, open rare chests first after the last boss, and return through the lobby before requesting another key.

## Farming statistics

Open **Console → Stats** for a session or date range and select a destination. The colored strip shows up to 20 recent completed results, newest on the right. Green means Victory, red means Defeat and gray means a result with an unreadable title. The win rate uses only known outcomes. Time, placements and Max counts cover completed matches. A Dungeon combat room counts as a match.

```text
stats
stats session
stats today
stats 7d
stats 30d
stats all
stats export 7d
```

`stats` keeps the ten most recent records. A session includes the whole queue or one standalone command and its replays. Older logs work with calendar and all-time views. Calendar filters use local dates. CSV export writes one row per level for the selected period to `stats-7d.csv` or the corresponding period file in the data directory, replacing the previous export for that period. It excludes player identifiers, diagnostic text and screenshots.

Use `stats session` in the terminal or GUI console to compare completed matches. The measured results line shows how many direct upgrade visits ended with an income wait and zero clicks, how often a selected title disagreed with the expected unit, and how much time the text reader spent on whole screens. Older records without measurements still count toward your farming totals.

### Recovery dashboard

Open **Console → Stats → Recovery** when idle. Select a period and a level to see failures, retries, active downtime and why the worker stopped. The last 20 incidents appear in order, newest on the right. Green means resumed, red means blocked, gray means stopped and the accent color means the match ended while recovery was pending.

During a recovery the live panel and `status` show the original problem, the number of retries and the running downtime. Each new field attempt or entry attempt counts as a retry. Screen checks do not count. Several failed retries before progress count as one incident. Deployment must resume, a placement must be confirmed or the placement plan must be complete before the worker counts a recovery. The rate is resumed divided by resumed plus blocked. User stops and results affect neither side. If the worker exits because it cannot recover, the incident counts as blocked. Completed F7 pauses and pointer handoffs are excluded from downtime.

```text
recovery
recovery session
recovery today
recovery 7d
recovery 30d
recovery export all
```

The local `recovery.jsonl` stores a session marker and closed incidents, including the level, cause category, outcome, retries and duration. It contains no screenshots or error text. Exports such as `recovery-7d.csv` include only totals by level. Recovery statistics begin with v0.70.0.

## Optional alerts

Open **Settings → Alerts**, choose delivery and when to notify, then click **Save alerts**. Defaults are off. Choose **Local sound** for a Windows system sound. **Needs attention** covers recovery waits, blocked sessions, failed transitions and safety limits. **Run ends** adds recovery confirmations and a final report. **Each match** also includes progress during Repeat and a summary as each queue task finishes. F8 stops quietly. Recording and offline playback do not send alerts.

```text
alerts
alerts sound issues
alerts discord finish
alerts both matches
alerts off
```

For Discord, create a [Discord webhook](https://docs.discord.com/developers/resources/webhook#execute-webhook) in a channel you control. Set the Windows user environment variable `AA_CLI_DISCORD_WEBHOOK` to its URL and reopen AA-CLI. Treat the URL like a password and keep it out of commands, screenshots, profiles and the repository. Enable **Discord** or **Sound and Discord** explicitly. Saving preferences sends no test message.

Shared summaries contain a built-in stage label, optional task position, result counts and confirmed earnings or resource goal progress. Custom stage names appear as “Custom level.” Screenshots, account names, raw errors and logs stay local. The sender ignores redirects, disables mentions and drops overlapping progress alerts. A delivery failure writes a generic warning and gameplay continues.

## Diagnostics and privacy

| Command | Use |
| --- | --- |
| `status`, `team`, `limits` | Inspect the current task, recognized units, and remembered limits. |
| `stats` | Read the last ten local match summaries. |
| `paths` | Locate the current data folders. |
| `window` | List visible Roblox Player windows. |
| `checkplay`, `checkwalk` | Perform a single live lobby interaction to diagnose clicking or walking. |
| `capture lobby 2` | Save two local frames after the countdown. |
| `record infinite Ant Kingdom` | Save selected frames and actions from a live attempt. |
| `replay "path to recording.zip"` | Review a recording offline with its original Play or Repeat setting. Playback never sends game input. |
| `demo strategy manual` | Start a local simulation. Use `step`, `resume`, `pause`, and `stop`. |

The default data directory is `%LOCALAPPDATA%\AA-CLI`. It contains configuration, team profiles, logs, captures, local knowledge, and match history. Launchers store diagnostic recordings in `reports\`. Drag an AA-Run ZIP onto **Replay-Run.cmd** or run it without an argument for the newest recording.

**Review files before sharing.** Screenshots and recordings can contain chat, player names, and other visible information. For a bug report, include the build number, mode, stage, display resolution and scaling, last successful action, and a redacted image of the failure.

## Troubleshooting

If the macro is running, press **F7** before taking the mouse. Use **F8** to stop before reopening the app or starting another run.

| What you see | What to do |
| --- | --- |
| **AA-CLI.pyw** is missing or opens in an editor | Extract the ZIP first. If Windows has the wrong file association, open PowerShell in the extracted folder and run `pyw -3 .\AA-CLI.pyw`. You can also use **Start-GUI.cmd** for console diagnostics. |
| Setup fails or reports a missing launcher | Check `reports/setup.log` for installation errors. Run `py -3 --version` in a new PowerShell window. If the result is missing or older than 3.11, follow [the Python setup steps](#quick-start). |
| A message mentions **Tk** or **tkinter** | For the traditional Python installer, choose **Modify**, enable **Tcl/Tk** and finish setup. Reopen **AA-CLI.pyw**. |
| **Waiting for Roblox**, **Restore Roblox** or **Keep one player visible** | Restore one desktop Roblox Player and close any extra game clients. Press **F11** to exit full screen if needed. While idle, type `window` in **Console** and press **Enter** to check which players the app sees. |
| The dock is misaligned after a display change | Let the resize finish. If it persists, press **F8**, choose **Detach**, move the companion to the intended display and click **Dock player**. |
| **Solo start requires a 0/1 opening vote** | Return to the lobby and start again. Check **Solo** and let AA-CLI handle the opening vote. |
| **F7** or **F8** does nothing | Use **Pause** or **Stop** in the companion. On a laptop, try **Fn** with the function key. Close any duplicate copies of the macro. |
| A unit cannot be placed | Check its slot, terrain, copy cap and available money. Check for a game menu covering the field. |
| Commander, Windsong or Elfy (Sylph) shows **4/4** without an Auto message | Check that four distinct copies are close together. The macro can withhold Auto if a pair is too far apart. Changing the SPA value only changes timing. |
| A run is blocked | Bring Roblox to the front. See [automatic recovery](#automatic-recovery). A terminal error stops the worker and leaves the current screen in place. |
| An event or stage cannot be found | Check the stage unlock, available inventory, language and event availability. Type `levels` in **Console** to see supported routes. |

## Development

Read [How AA-CLI turns a command into a click](docs/architecture.md) to follow a run from the GUI or terminal through screen reading, placement, upgrades and replay. It includes two offline examples, a diagram of the control flow and a table of renamed imports.

[pyproject.toml](pyproject.toml) defines the dependencies and reads the release number from [aa_cli/__init__.py](aa_cli/__init__.py). The optional development install includes Ruff for consistent formatting and import checks. The Windows launchers only install runtime dependencies. Both launchers compare the checkout version to the copy installed in the project environment. A matching version skips installation, including when a previous build left stale metadata in the source folder.

```powershell
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
.\.venv\Scripts\python.exe -m ruff check aa_cli tests
.\.venv\Scripts\python.exe -m ruff format --check aa_cli tests
.\.venv\Scripts\python.exe -m tests.portable
.\.venv\Scripts\python.exe -m unittest discover -s tests -t . -q
```

**Checking a new computer** — Run `python -m tests.portable` from the checkout with the project environment active. It checks minimap navigation, interrupted placement, upgrade order, ability timing, Stadium and Misty Village routes, and reward counting. It uses drawn frames and recorded labels, sends no desktop input, and needs neither Roblox nor private screenshots. A missing test, skip or failure returns a nonzero exit code.

Tests mirror the application packages. For example, run `python -m unittest tests.storage.test_recording` to check recording and replay. Reusable images and simulated input devices live in [tests/support](tests/support).

In full discovery, tests that depend on local gameplay captures are skipped when the private capture pack is absent. To run the optional Windows docking test with a temporary stand-in window, close the macro first and run the following in PowerShell.

```powershell
$env:AA_TEST_UI = "1"
.\.venv\Scripts\python.exe -m unittest tests.gui.test_gui_desktop -v
Remove-Item Env:AA_TEST_UI
```

| Area | Starting points |
| --- | --- |
| Interface and commands | [app.py](aa_cli/gui/app.py), [cli.py](aa_cli/cli.py), [commands.py](aa_cli/config/commands.py), [levels.py](aa_cli/config/levels.py) |
| Window alignment and input | [dock.py](aa_cli/desktop/dock.py), [driver.py](aa_cli/desktop/driver.py), [viewport.py](aa_cli/desktop/viewport.py) |
| Reading the game | [reading.py](aa_cli/vision/reading.py), [field.py](aa_cli/vision/field.py), [board.py](aa_cli/vision/board.py) |
| Match lifecycle | [session.py](aa_cli/gameplay/session.py), [live.py](aa_cli/gameplay/live.py), [journey.py](aa_cli/navigation/journey.py), [results.py](aa_cli/navigation/results.py) |
| Live placement and upgrades | [placement.py](aa_cli/gameplay/placement.py), [sites.py](aa_cli/gameplay/sites.py), [preview.py](aa_cli/vision/preview.py), [direct.py](aa_cli/gameplay/direct.py) |
| Offline simulator | [simulation.py](aa_cli/offline/simulation.py), [placement.py](aa_cli/offline/placement.py) |
| Priorities and abilities | [plan.py](aa_cli/config/plan.py), [commander.py](aa_cli/gameplay/commander.py), [ritual.py](aa_cli/gameplay/ritual.py), [explosion.py](aa_cli/gameplay/explosion.py) |
| Event logic | [summer.py](aa_cli/modes/summer.py), [Dungeon](aa_cli/modes/dungeon/run.py), [misty.py](aa_cli/modes/misty.py) |
| Diagnostics | [recording.py](aa_cli/storage/recording.py), [replay.py](aa_cli/offline/replay.py), [history.py](aa_cli/storage/history.py) |

## Credits

AA-CLI is an independent community project. The bundled UI recognition markers are adapted from [itsRynsRoblox/anime-adventures-multi-use](https://github.com/itsRynsRoblox/anime-adventures-multi-use). Their [MIT notice](aa_cli/vision/ryn_assets/LICENSE.txt) is included with the assets.

## License

AA-CLI is licensed under the [MIT License](LICENSE). The bundled recognition markers retain their [original MIT notice](aa_cli/vision/ryn_assets/LICENSE.txt).
