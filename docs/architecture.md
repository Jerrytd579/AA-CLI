# How AA-CLI turns a command into a click

Start here if you know Python and are new to reading a game screen. You can try both examples in a Python session from the project folder with the dependencies installed. They only parse text and calculate coordinates.

A **frame** is one screenshot of the game area. The macro reads a frame, decides what to do, checks that the target is still there, and looks at a newer frame for the result. A successful mouse click only tells us an input was sent. The next observation tells us what the game accepted.

## Opening the companion

[AA-CLI.pyw](../AA-CLI.pyw) starts through the Windows Python interpreter that has no console. Both this file and [Start-AA.cmd](../Start-AA.cmd) use [launcher.py](../aa_cli/launcher.py) to compare the checkout to its own `.venv`. A first installation or update runs before the app imports the image reader. The GUI keeps setup output in `reports/setup.log` and starts `pythonw -m aa_cli --gui`. The terminal streams setup output to its existing console. Both paths share `cli.main`, the settings folder and the command parser.

## Follow one command

```mermaid
flowchart TD
    Form[GUI run form] --> Shell[Shell.execute]
    Line[Terminal] --> Shell
    Shell --> Parse[Parse options and resolve the stage]
    Parse --> Live[Live.start copies the plan into a Run]
    Live --> Route[Worker enters the selected mode]
    Route --> Image[Capture the game area]
    Image --> Read[Read terrain, controls and unit cards]
    Read --> Decide{What needs attention?}
    Decide -->|Placement or upgrade| Input[Check the target and send input]
    Decide -->|Card vote or support ability| Input
    Decide -->|Waiting for a clear view| Image
    Input --> Image
    Decide -->|Match finished| End[Handle rewards and results]
    End -->|Repeat| Route
    End -->|Once| Done[Return a status]
```

Open [gui/model.py](../aa_cli/gui/model.py) and try building the same command as the **Run** form.

```python
from aa_cli.config.commands import parse_run, words
from aa_cli.gui.model import command

line = command("infinite Snowy Town", action="Repeat", party="Solo", wave="50")
assert line == "repeat infinite Snowy Town --solo --wave 50"
verb, *args = words(line)
action, route, options = parse_run(verb, args)
assert (action, route) == ("repeat", "infinite Snowy Town")
assert options == {"solo": True, "wave_goal": 50}
```

1. [RunForm.update_preview](../aa_cli/gui/run_form.py) builds the command even when the user is reading the guidance. **View command** shows that exact line. [Companion.start](../aa_cli/gui/app.py) submits it. The terminal accepts the same text. Both paths use [words and parse_run](../aa_cli/config/commands.py) and [Shell.execute](../aa_cli/cli.py).
2. [Levels.destination](../aa_cli/config/levels.py) turns the route into the game label `Snowy Town Infinite`. The wave goal travels separately, so looking up a stage never depends on the requested cutoff.
3. The editor rearranges an `Order`. Applying the edit creates an immutable [Plan](../aa_cli/config/plan.py). [Live.start](../aa_cli/gameplay/session.py) attaches that plan, the stage and options to one [Run](../aa_cli/gameplay/live.py) before starting its worker thread. Changing the next plan cannot reorder a click already in progress.
4. `Run.worker` handles completion, cancellation and failures. `Run.run` chooses the route. For this stage, [enter_match](../aa_cli/navigation/journey.py) coordinates the lobby, stage selector and party setup.
5. `StageEntry.enter` creates a fresh travel history on every visit. `world_requested` records a click and `world_verified` records the new heading, which may appear several frames later. In Solo mode [start_solo](../aa_cli/navigation/party.py) checks the host and party size again after moving the pointer.
6. `Run.play_field` prepares the view, reads the team, places units and hands confirmed positions to the upgrade loop.
7. [wave_goal.py](../aa_cli/modes/wave_goal.py) handles the optional cutoff. [results.py](../aa_cli/navigation/results.py) separates collecting drops from requesting another round. A normal single run stops at its result. Repeat can continue.

### Portal selection

[portal.py](../aa_cli/modes/portal.py) separates searching the inventory from using a portal. A tooltip can cover the end of the Inventory heading during a search. In that case the visible prefix, search text and matching card must agree. The first cell of a tall panel can put the title at the top of the screen. Its Portal Analysis heading anchors the title to the selected item. Only a fresh check of the correct button and title can authorize Use in the lobby or Select on the results screen.

### Stadium floor transitions

[Stadium readers](../aa_cli/vision/stadium.py) separate the elevator shortcut from Play and identify the complete floor title, active wave and Start ballot. [The Climb route](../aa_cli/modes/stadium.py) compares the action button with the selected row and heading. It can accept a clipped button when both independent numbers agree. Each menu press consumes that step. Play and Repeat wait for two observations of the requested floor before returning control to gameplay.

`Run.stadium_floor` identifies the active match. The result handler copies it to `last_stadium_floor` before the shared reset. During a transfer, `stadium_target` restricts recovery to the requested destination. Retry requires a fresh opening or loading transition. The shared result loop delegates Stadium continuation before considering generic Replay text. A confirmed lobby return discards the target and lets the game offer a new floor.

The opening holds the central spawn used by the placement rings. Placement, upgrades and the wait for results share one optional Auto Hordes check. It yields to timed abilities, stops after five observations or one delivered press, and resets per match.

### Infinity Mansion entrance and difficulty

Both interfaces use one `mansion` route. Its internal level name remains `Infinity Castle` so older queues and recordings still resolve. The form turns Hard into `--hard`, which the worker reads from `Run.start_options`. After Areas, [the Mansion route](../aa_cli/modes/mansion.py) holds A and adds W near the entrance. The game opens the selector on contact with the circle. Interact can open a conversation on top of it.

The room panel uses the 800 × 600 reference image. The centers of Normal and Hard are at X = 418 and X = 485. Hover changes the fill. Selection adds white lines beside both colored edges. The worker compares both squares, then checks the room number and selected outline again with the mouse over Start. The private host panel names the difficulty and room separately. [PanelText](../aa_cli/vision/reading.py) can recover the exact player fraction from a second reading of that picture when a small crop misses the slash. Gameplay takes over at the opening vote. A result row must still show the same heading and action after hover before Repeat advances.

### Summer Hunt lobby approach

After a verified tile click, [summer.approach](../aa_cli/modes/summer.py) waits for the sign border, gold entrance and lobby controls. The sign center is a horizontal position in the 800 × 600 reference image. During a continuous walk, [walk_approach](../aa_cli/navigation/lobby.py) accepts that landmark as evidence that a shadow can be ground. Wide dark bands, a fade, lost lobby icons or an invitation still release the keys. The shared [entry_frame](../aa_cli/navigation/party.py) clears a verified invitation with the small close button while stationary.

One obscured sample can still clear a weak shadow. Only a fresh sign or a broad gold arc near the verified entrance can extend the initial 4.3-second route. Every half second the route picks W, WA or WD from that position while the driver keeps W held and checks for interruptions between turns. A shared limit of eight extra seconds and the 14-second search deadline bound the approach. A new hold requires both the sign and ring again.

After release the worker immediately checks a fresh view for the Select Mode heading and Play Here label. If the avatar hides the center of the ring, two gold arcs beside a wide sign locate the near edge. The sign can occupy the same rectangle as the battle title, so the worker checks the lobby icons and their labels too. [Entry recovery](../aa_cli/gameplay/resume.py) requires two matching views of a late menu or the named entrance. A restart at the edge skips the original diagonal. The worker keeps the original party choice.

### Misty Village entry and repeat

The clock in the upper left remains visible while the avatar walks through a dark tree. With that clock or a verified Summer landmark in view, the shared walk checks for wide neutral gray bands to distinguish a menu from green foliage or blue shadows. It also stops for invitations, fades and missing lobby icons. The driver records the time spent on the last direction separately from the whole walk. After release the event can check its menu and keep only the remaining part of an interrupted step. Older recordings without this timing keep their original step boundaries.

The [panel text reader](../aa_cli/vision/reading.py) keeps one set of detected words per picture. If a padded line crop is unclear, the reader can use an exact label centered inside the same reference rectangle. The private room count retains its slash. The three-button public prompt uses the center Find Match control only.

[misty.py](../aa_cli/modes/misty.py) resolves the catalog command separately from the stage visible on screen. The event marker can correct the next short walk. A late stage menu, selector, portal or host can end a pre-launch recovery after two matching views. The party helper treats a window move after mouse-down as a submitted request. The next panel must confirm its effect.

The named stage and opening vote or active match must agree twice before gameplay. After a verified launch, `wait_stage` skips loading screens and reads two title strips on each new field. If the game hides that title, a start ballot plus the Village Defenses label can tie the field to the stage that just launched. A conflicting name still blocks play. A late join can fall back to a full read after the vote. Only then does `Run.misty_stage` feed the status label and subsequent recovery checks. The original command stays intact for queue checkpoints. After a confirmed result the route returns through the lobby, honors Finish and clears the selected stage for the next run.

### Following a three-floor Dungeon

1. The [room loop](../aa_cli/modes/dungeon/run.py) receives a fresh screenshot. A foreground floor takes precedence over the old wave behind it. On the wide lobby menu the adjacent **Treasure Book** and **Room Atlas** buttons identify the action row. Its center must read **Resume Dungeon** in yellow or **Enter Dungeon** in green. Only the latter can request a Run Key. The controller repeats this check on hover.
2. [Floor](../aa_cli/modes/dungeon/floor.py) records the floor number and the Menu button height in 800 × 600 reference pixels. Other map controls move with that height. [Journey](../aa_cli/modes/dungeon/journey.py) clicks Center and measures the white outline of the selected room. If the view is too large, up to three verified minus clicks bring outside rooms into view.
3. [Grid](../aa_cli/modes/dungeon/grid.py) estimates cell spacing from the white edges. It inspects the centers of possible tiles and skips green completion ticks. Color can suggest which icon to inspect first. The selected room must pan to the middle and display a readable preview. The preview supplies the room name, stage, action, bans and affected slots. A changed preview cancels the pending action.
4. The saved room order is filtered by the active plan. Assisted rooms pause for the player to shop or choose a path. Shrine deals and Cursed Rooms each require an explicit opt-in. A fight has a separate confirmation. On a retry, the room's position and bans have to agree, even if replacing a banned unit has since cleared a strike on the hotbar.
5. [Elements](../aa_cli/modes/dungeon/elements.py) compares slashed symbols with crossed-out hotbar positions. [Collection](../aa_cli/modes/dungeon/collection.py) reads the pinned equipped row and checks candidates using [hover cards](../aa_cli/modes/dungeon/cards.py). [Lineup](../aa_cli/modes/dungeon/lineup.py) plans every affected slot before changing any. A right click opens the replacement picker. A left click chooses the outgoing slot. The new name, level and element must then match. A recoverable failure can undo only proven changes. Losing focus or pressing Stop ends input immediately.
6. The room loop hands a verified opening vote or active Dungeon field to the regular gameplay controller. A normal win can leave the last wave visible behind **Next** or **Open Dungeon**. Both controls need fresh verification. Earlier 20-depth recordings still use the separate card and inventory readers.

### From a queue row to the next match

The Run form supplies a command preview. `config/tasks.py` parses that command with the same destination and option checks as the console. `TaskBook` stores only run commands and portable plan settings in `queue.json`. Loading or editing the list never executes it.

`Live.start_queue` takes a snapshot before starting one thread. Each task gets a fresh `Run` with its own counters, plan and tower positions. The earlier worker must report a completed task. `gameplay/handoff.py` uses the existing Return to lobby flow, then checks a fresh picture for the lobby icons and text before giving the next run the same player, text reader, pause control and stop event. A lock covers only the session swap and the Finish request. It never blocks input while waiting for a screen.

### From Run to a team setting

The [Run form](../aa_cli/gui/run_form.py) owns the current destination, party and repeat settings. [RepeatLimits](../aa_cli/gui/limits.py) keeps draft fields while switching modes, passing only the current mode's goals and chosen reward to [the command builder](../aa_cli/gui/model.py). A minute timer belongs to the current GUI run only. The queue reads the same command and asks the user to clear a running time limit before adding a task.

[Companion.open_editor](../aa_cli/gui/app.py) routes the Team shortcuts to the existing [priority editor](../aa_cli/gui/priority.py) and [unit rules](../aa_cli/gui/unit_rules.py). It temporarily replaces Run with the limits page or [mode options](../aa_cli/gui/mode_options.py) to keep the underlying form intact. In that state the bottom button returns to Run. Escape does the same. A layout change can move Settings between the sidebar and a tab without rebuilding the form.

The Summer card list and Dungeon options call `Plan.edit` and save the active plan through `Companion.save_plan`. The room list uses the same permission check as the Dungeon worker. [Profiles](../aa_cli/gui/profiles.py) reads named copies separately. Selecting a name changes the preview, and only pressing **Load profile** replaces the active team.

### Saved routines and team plans

`config/profiles.py` owns priority validation for the GUI and queue. A task stores a full copy of the plan and an optional profile name for display. Changing a named profile cannot alter an existing task. `TaskBook` keeps named copies in `routines.json`, separate from the editor in `queue.json`. It parses each command, reconstructs the plans and checks that the later tasks are reachable before it replaces the editor in one write. Names are JSON keys, so they cannot choose a filesystem path.

`config/reserves.py` validates ordered Dungeon preferences. A name may have an optional element hint. `modes/dungeon/team.py` matches them to actual Collection readings, excludes the room's bans and shuffles the remaining elements once. The planner only asks a lookup function for candidates. It returns a complete set of slot changes before the first equip action is allowed.

### Restarting a saved queue

`gameplay/checkpoints.py` writes one `queue-progress.json` per data directory at task and result boundaries. A new Summer result stores its match count immediately and adds the reward on the following strip. Once the checkpoint advances, late evidence from the previous task cannot modify the next task. A resource-consuming task writes a hold before starting.

`Live.start_queue` validates saved progress against the full editor snapshot before preparing the player. A resumed row opens a new device and reader even when the row number is greater than one. `gameplay/handoff.py` checks the lobby twice and excludes known overlays. Later rows reuse that device. Neither reading progress nor opening the Queue tab sends input.

### How the live panel stays current

The [companion](../aa_cli/gui/app.py) checks its worker every 120 milliseconds. It takes one tower list for the placed and Max counts, and matches placement limits to the plan and the actual hotbar names. A clearer title from an upgrade panel can improve the displayed name without changing a rule. Each widget remembers its last successful update. Changed text, layout and colors still reach Tk on the next refresh.

The console groups consecutive log records within its 60-message budget and flushes them before a reply or error. Timer expiration and docking still run on schedule, even if no label needs repainting.

### Who controls the mouse?

[FarmProgress](../aa_cli/gameplay/goals.py) lives on the session, outside the match data that gets reset on replay. Every route sends a completed result through `complete_match`. This is the one place that checks an unclear title, counts a match and evaluates the stop conditions. A reached limit changes the final result handling to Play before any route can request another round. A reconnect clears the field without incrementing the match count.

The worker owns a live run. A **mixin** is an ordinary Python class whose methods are used as part of another class. `Run` combines [ObservationMixin](../aa_cli/gameplay/observation.py), [PositioningMixin](../aa_cli/gameplay/positioning.py) and [PlacementMixin](../aa_cli/gameplay/placement.py). All three see the same `self`, including the latest frame, cancellation signal and confirmed towers. They do not start separate click loops.

During Replay, [navigation/results.py](../aa_cli/navigation/results.py) hands a possible lobby or disconnect to the same two-frame checks used for recovery. A `ReplayReturn` reaches the original entry route without saving a second history row. Only a verified replay request can enter a delayed opening wait. This wait cannot accept an old wave as a new game. Public matchmaking excludes ordinary lobby returns.

The GUI receives log and command messages through a `SimpleQueue`. `Companion.tick` drains it on the Tk window thread and refreshes the status. The [dock](../aa_cli/desktop/dock.py) shares the intended game rectangle with the driver. The [hotkey listener](../aa_cli/desktop/hotkey.py) and the GUI share one [input control](../aa_cli/desktop/control.py). F7 pauses the current worker. F8 signals cancellation even while paused.

After live setup and queue checks, ordinary Play and Repeat tasks start a timer in `InputControl`. The [driver](../aa_cli/desktop/driver.py) resets it for a delivered key, mouse button or wheel tick. Reading a frame leaves the timer alone. A check between actions or at a worker wait can end a stalled route after 12 active minutes.

[FieldWatch](../aa_cli/gameplay/watchdog.py) separately samples the existing field observation every 15 active seconds. It compares the highest confirmed counts and wave with a small field image and balance crop. Repeating an input leaves these timers alone. A frozen view must change before either recovery frame can qualify. The direct upgrade loop also reports completed visits so a series of unresponsive panels can trigger a retry. The existing field retry limit, stop controls and tower receipts apply to all three checks.

[Automatic recovery](../aa_cli/gameplay/resume.py) runs inside the active route. `enter_with_recovery` handles failed walks before launch. `Run.play_field` keeps setup separate from mapping and deployment so a retry never repeats Spawn. A field with towers or pending clicks must still match the original terrain. An empty field can discard obsolete candidates and map again. The two paths each allow three retries. Only a new match clears the field budget.

The first failure gets a short rescan. While blocked, [wait_for_recovery](../aa_cli/gameplay/idle.py) checks the stationary view every 15 seconds, or every three seconds at the Misty entrance. Two agreeing views of the same focused player must survive the window, pause and input checks. A confirmed result or eligible lobby return goes through the mode's existing transition handler, even after the field retry limit. A verified disconnect can reach [reconnect](../aa_cli/gameplay/recovery.py) under the same re-entry budget. See [the recovery tests](../tests/gameplay/test_resume.py).

[Lobby recovery](../aa_cli/gameplay/recovery.py) derives eligible standard destinations from the built-in command catalog once. Both observation and recovery probes use `repeat_field`. The standard worker reuses [enter_match](../aa_cli/navigation/journey.py) after clearing the previous field, while event handlers keep their own routes. Re-entry cannot send a Raid through the generic selector because only the reference selector can verify Unlimited availability before Select. Queue resume after a stop retains its separate resource checks.

When a fraction was hidden during a single world press, `inspect_receipt` may select that hotbar card on a verified field. It compares two new fractions with the personal count. Without an earlier fraction, `persistent_unit` must also find a new object at the saved point in two frames from the same camera. Changing camera geometry invalidates the old image. A second ambiguous press removes the candidate. Confirmation uses the usual tower and ability bookkeeping before a new field check.

On a terminal error, `Run.worker` saves the diagnostic and closes the incident. The parent worker delivers the alert and leaves a failed queue task on its current row. No recovery path uses Space. The [idle timer](../aa_cli/gameplay/idle.py) runs only after a verified deployment or between completed free-key scans. It compares the time work finished with the last delivered input on the same active clock. While idle, the driver also compares the [Windows last input timestamp](https://learn.microsoft.com/en-us/windows/win32/api/winuser/nf-winuser-getlastinputinfo) for this session. Any change restarts the interval. The timestamp can wrap, so the elapsed time always comes from the monotonic clock. No keystrokes or pointer coordinates are stored by this check. After 600 seconds the driver rechecks the field or lobby, the timestamp, held controls and pending requests under the desktop lock. [The idle tests](../tests/gameplay/test_idle.py) cover the delay, cancellation and input ownership.

The [settings panel](../aa_cli/gui/settings_panel.py) previews a drag in the GUI and submits a single plan edit on release. It saves the last applied hotbar labels and updates the baseline for any in-progress slot edits. A failed write restores the previous plan. The dock reserves the entire measured player size before deciding if there is space for the left column. On a smaller display, the same widget moves to the Settings tab without changing the player's capture scale.

[Theme colors](../aa_cli/gui/theme.py) belong to the companion, independent of the game. The [appearance helpers](../aa_cli/gui/appearance.py) use the current palette when drawing a new row. When the user selects a theme, they update existing color options in place and refresh dropdown styles. This keeps edits, the log, the dock window and its transparent opening intact. Only the idle illustration is redrawn. No theme work runs on captured gameplay.

The GUI calls `set_taskbar_identity` before creating its Tk window so Windows can group the companion separately from other Python programs. The header and icons share two polygons. `set_window_icons` supplies the theme colors at multiple sizes to both the window class and the individual window. When a short display requires a borderless window, `Dock.change_frame` updates the companion’s replacement handle and keeps its taskbar button. The player's icon and style are untouched.

Before aiming, the driver compares the pointer with its last destination and checks for held mouse buttons. If the user moves it between actions or during a hover, the driver releases the dock lock and waits for a quiet mouse with Roblox in front. It then measures the client and verifies the hovered target again. A button press, wheel event or key press that already went out must never be sent a second time by this retry. The local search clock excludes time spent waiting for the operator. Roblox continues playing, so support timers and the configured Repeat stop time use elapsed real time.

The sidebar reads the last sampled wave and the same unit records used by gameplay. On Summer Hunt the worker reads the wave from a small part of the field at most once every six seconds, away from support deadlines. A clearer unit title after a purchase or confirmed Max can fill a gap in the display. Only the original unit identity controls placement, upgrades and abilities.

## Read pixels without guessing the monitor

The **client** is the part of the window where Roblox draws the game. Its title bar and borders are outside that rectangle. The driver measures the client in physical desktop pixels. Most readers use an 800 × 600 reference image so the same control can be found on different displays.

| Representation | Example at the center | When to use it |
| --- | --- | --- |
| Reference pixels | `(400, 300)` | Crop text, compare pictures or draw a marker on a reference frame |
| Relative point | `(0.5, 0.5)` | Remember a tower position as fractions of the visible width and height |
| Physical desktop pixels | `(-720, 510)` | Send input after checking the current client rectangle |

```python
from aa_cli.config.fixed import normalized, reference_pixel
from aa_cli.desktop.viewport import screen_point

point = normalized((400, 300))
assert point == (0.5, 0.5)
assert reference_pixel(point) == (400, 300)
client = (-1320, 60, 1200, 900)  # left, top, width, height
assert screen_point(point, client) == (-720, 510)
```

The monitor is to the left of the primary display, so its desktop X coordinate can be negative. [viewport.py](../aa_cli/desktop/viewport.py) adds the client's origin once. Adding it again in a detector would send the click to the wrong display. See [the coordinate tests](../tests/vision/test_coordinates.py).

### What a reader sees

An ordinary field observation can answer whether a panel or feedback is present using small regions. [watch_scan](../aa_cli/gameplay/observation.py) reuses those checks between actions. If the field is unclear, returning `None` asks the caller to read the full frame. A periodic full scan checks for unfamiliar dialogs every 15 seconds when support timing permits. Result and Summer vote checks run first on every frame.

Dungeon menu decisions pass one [FrameReader](../aa_cli/vision/reading.py) through the route and price checks. An enlarged strip is reusable only when its pixels and reading threshold match. The hover callback constructs a new reader on the new capture. Verification of the debit still reads later frames independently.

On the [older 20-depth Dungeon board](../aa_cli/modes/dungeon/rooms.py), Shop can move the Boss and Open icons into two rows. The worker checks both red sides of the center card and reads 20/20. Hovering can briefly show Enter. The [room loop](../aa_cli/modes/dungeon/run.py) checks that the preview belongs to the chosen card, selects the card and moves away. A fresh capture must still show Enter, and the game must keep it visible under the pointer. A room selection stays within the current key budget. Only starting another Dungeon from the lobby adds a key request. The worker keeps the latest board in `run.frame` for diagnostics.

On some displays the pointer obscures a letter in Enter. A rejected hover sends no click. If the worker can still match the highlighted card to that button at the same depth, it checks for green space 47 reference pixels to the left of the text center. A second hover there must pass the original button, depth and retry checks. This extra hover applies only to a room preview and cannot request a Dungeon key.

- **Pixels and crops.** Pillow uses `(x, y)` with the origin at the top left. X increases rightward and Y downward. A crop `(left, top, right, bottom)` excludes the right and bottom edges. NumPy addresses rows before columns, so the same pixel is `pixels[y, x]`.
- **Color and masks.** An RGB pixel holds red, green and blue intensities. A mask is a grid of yes/no answers to one question, such as whether a pixel is bright red. A large red region can help locate an occupied area. Other checks determine whether it belongs to the placement preview.
- **Text.** Optical character recognition (OCR) estimates letters from pixels. [Reader.line](../aa_cli/vision/reading.py) reads a known rectangle and can return an empty string when confidence is low. `reader(frame)` searches the image for text and returns `Word` objects. The reader reverses RGB to the blue-first order the recognition model expects.
- **Local positions.** A word at the center of a 200-pixel crop starting at X = 300 belongs at X = 400 in the full image. `region_words` maps centers back into full-frame fractions. Use that helper when a result from a smaller search area needs to drive an action.
- **Terrain.** [detect_board](../aa_cli/vision/board.py) reduces an 800 × 600 view to a 104 × 78 grid for comparing regions. It uses opening arrows, the [minimap](../aa_cli/vision/minimap.py) and terrain evidence to find the enemy lane. It ranks nearby ground and hill sites. [Site selection](../aa_cli/gameplay/sites.py) filters the candidates by terrain, nearby allies and occupied space. The [placement preview](../aa_cli/vision/preview.py) checks the proposed spot again with a unit selected.

[Regular Stages](../aa_cli/navigation/lobby.py) waits for the lower-right card to expand. The caption moves during the animation, so the click uses an interior point shared by the expanded and settled card. The hall must appear before the walk starts. [RouteMemory](../aa_cli/storage/route_memory.py) ranks three built-in routes once per visit using up to 12 pairs of route number and selector outcome. Only fresh walk events with confirmed key holds and an unambiguous destination or empty room sign can update it. Each alternate still starts from a verified landing. A blocked opening walk with Click to Move disabled can use one short lateral step within the same ballot and movement budget.

The [world selector](../aa_cli/navigation/selector.py) reads the title and scrollbar on the right. The tab names the other list, so **Main Stages** means Legend is open. When the pointer covers the second word, the first word and the tab color must agree. The reader finds horizontal bands of blue letters and looks up each caption in that list's catalog. Two or more recognized rows let it estimate how far to scroll. Each wheel input checks the list again. The selected world and chapter appear in a separate detail pane. A visible **Legend Stage 2** row can coexist with **Legend Stage 3** selected. Only the detail title can confirm the act before Select. A solo start also requires the privacy check, host count and a fresh 0/1 opening ballot. If the window moves during the ballot check, the worker discards the old count and reads the settled window.

[WalkKeys](../aa_cli/desktop/walking.py) tracks which movement keys Windows accepted for one continuous walk. Turning from SD to D releases S and keeps D pressed. [Desktop.walk](../aa_cli/desktop/driver.py) checks the view while moving, asks the route for the next direction at a waypoint, and releases every owned key in a `finally` block. This also runs on pause, focus loss and cancellation. The [lobby approach](../aa_cli/navigation/lobby.py) checks for fades and menus during a hold. It waits until the keys are up before reading menu text. A recording stores the image and elapsed time at each turn so offline playback can recompute the same decision. An older recording still ends each hold at its original boundary.

[Teleport to Spawn](../aa_cli/navigation/spawn.py) reads Settings in the same 800 × 600 reference coordinates at every client size. The first wheel tick moves the pointer into the list. Later ticks verify the panel and pointer in place. Once the Spawn row is visible, its label can move up to seven reference pixels on hover and still leave the pointer inside the measured button. A blue highlight needs both button edges and the full Spawn name. A larger shift cancels the click and allows a fresh lookup without another scroll.

The [opening walk](../aa_cli/gameplay/positioning.py) uses the same steps in each mode with a Start vote.

1. The [minimap reader](../aa_cli/vision/minimap.py) locates the white player arrow, the heart and the green lane. It reconnects separated strokes covered by a player icon or a round orange marker. A circle must touch two distinct strokes and cover the whole gap, allowing for its outline. A pre-teleport picture may supply the heart and road when the visible road still matches. If the first frame appears before Start, the worker holds it for a later vote and keeps it out of placement scans. The reader checks the arrow in two fresh views before acting. A covered heart can orient a custom percentage only when two pictures show both upper lobes and their gray seam in the same location. A single visible lobe can only supply the midpoint. Either fallback requires a trace covering at least 94% of the visible green road.
2. The [lane trace](../aa_cli/vision/lane_trace.py) orders the road from the heart, then places samples at equal intervals around bends. The plan stores a whole percentage. The opening scan divides it by 100 to choose a destination along that line. Progress is the fraction at the nearest sample. Distance is the gap between that sample and the player. At the right percentage the player could still be standing far off to one side.
3. Each `Approach` carries both the fixed trace and its destination fraction. `_LaneHold` reads a fresh white arrow while walking. It rotates the next waypoint into camera-relative keys and measures travel to estimate the next duration. Clear turns share one hold. A closed vote, missing arrow or stalled position ends the hold. The worker can retry a blocked step once on the ground and, if enabled, use Click to Move once. It checks the arrow again after a detour. Disabling the walk still permits a board scan and a ready vote. Disabling Teleport to Spawn skips that menu independently.
   [Movement Mode](../aa_cli/navigation/roblox_mode.py) checks both the row label and the current choice before pressing a settings arrow. The worker remembers an outstanding keyboard restoration across matches. An unreadable setting suspends walking while the ordinary ballot and field checks continue.
4. If the minimap is unclear, the field reader can still use moving arrows and terrain. Moving invalidates all old placement coordinates. A new arrow trace or two agreeing placement previews can justify one correction before the first tower is placed. The field distance uses the 800 × 600 view and is logged separately from the minimap distance.

Moving the desktop window changes its physical rectangle. [driver.py](../aa_cli/desktop/driver.py) stops the action and releases held buttons. At the next action boundary [recovery.py](../aa_cli/gameplay/recovery.py) asks `Run.recover_window` to wait for three matching measurements. Refitting can change the rectangle again, so the worker checks it again after the fit. The next read discards stale words and waits for two new frames. Saved points are fractions of the game area and survive a proportional resize. If a button went down before the interruption, the original counter still needs to confirm that placement.

Moving the in-game camera changes the position of the terrain inside the image. [pose.py](../aa_cli/vision/pose.py) compares multiple patches against a single reference frame. Two fresh images must agree on the offset. If one coordinate rounds a pixel differently, a third independent image must match the first. [Observation](../aa_cli/gameplay/observation.py) checks rotation, scale and every committed point before moving the lane, towers and pending receipts together. Screen controls such as the hotbar stay fixed.

### How recovery reuses a screenshot

The worker saves one [TerrainPair](../aa_cli/vision/pose.py) for the current map and picture. It computes rotation and signed movement only if needed. A new capture can reuse the opening picture's distinctive ground points. It must measure its own movement, even if it looks identical. A replacement map invalidates the old reference. A backup comparison stays separate, so two different sources cannot confirm a shift.

During [recovery](../aa_cli/gameplay/resume.py), menu and lobby checks can share a [FrameReader](../aa_cli/vision/reading.py) for one picture. Each new observation starts with an empty reader cache. A frozen picture or a changed team cannot authorize input. Results keep priority and an eligible disconnect still needs a complete dialog and a fresh hover check.

## Follow one placement into upgrades

[SiteMemory](../aa_cli/storage/site_memory.py) loads once per live task. A new lane object triggers an overlap check against saved grids for the destination. [Site selection](../aa_cli/gameplay/sites.py) passes matching hints to `LaneCoverage.best` after the terrain and spacing checks. Its choice is always a member of the current shortlist. Only a confirmed match result saves positions from the current tower list. Replay and recording never load these preferences.

Suppose slot 2 already shows `1/4` and the worker tries to place a second copy. These objects answer different questions.

| Object | What it describes | Lifetime |
| --- | --- | --- |
| [Card](../aa_cli/vision/field.py) | One hotbar slot, its position and a price that may be unreadable | One observation |
| [Hud](../aa_cli/vision/field.py) | The on-screen display, including cash, cards and feedback | One observation |
| [Unit](../aa_cli/gameplay/squad.py) | What kind of unit occupies this slot, based on available evidence | Updated as the team is read |
| [Tower](../aa_cli/gameplay/squad.py) | One placed copy, including its map point and upgrade state | Tracked individually in this match |

1. [identify_team](../aa_cli/gameplay/live.py) combines visible cards with [name and portrait hints](../aa_cli/gameplay/roster.py). Both [price reading](../aa_cli/vision/match_hud.py) and name reading start from the [slot centers](../aa_cli/config/fixed.py) used for clicks. If only slots 1, 4 and 6 are filled, the worker keeps those numbers. The [plan](../aa_cli/config/plan.py) determines which slots still need copies. When the small print is unreadable, [hovered_unit](../aa_cli/gameplay/roster.py) checks the larger tooltip above that same slot before the first placement. A green Hill badge can select terrain even without a readable title. Only a complete name can apply a copy limit or priority. An evolution inherits a base terrain setting unless it has its own override. A placement limit chosen in the GUI can be lower than the game's limit.
2. [place](../aa_cli/gameplay/placement.py) chooses a slot and a site. It inspects the preview and checks that a result screen or vote has not replaced the field. The [desktop driver](../aa_cli/desktop/driver.py) can check the target again after moving the pointer. A menu can change just from hovering.
3. `confirm_attempt` looks for feedback. When a counter update arrives late, `unresolved_click` preserves the slot, point and earlier count. For this example, `reconcile_click` can attribute `2/4` to the outstanding click. A jump to `3/4` does not identify which copy belongs at that point. See [the placement evidence tests](../tests/gameplay/test_receipts.py).
4. `record_tower` adds a confirmed copy to the manager. A blocked spot can be postponed for another attempt. A postponed slot remains eligible even after other slots start upgrading. The game reporting a cap, a user setting a lower target and the worker running out of good sites are separate outcomes.
5. In visual play, [direct.manage](../aa_cli/gameplay/direct.py) reopens each tower at its own point. That is why two copies of the same unit can have different Max flags. The plan can prioritize income units and leave supports for last. [The final audit](../aa_cli/gameplay/audit.py) returns `True` for a complete Max count, `False` for a visible upgrade that still needs checking, or `None` for an incomplete reading. An unreadable row preserves individual confirmations. Only missing locations need a timed return to the drawer. [Overview.close](../aa_cli/gameplay/overview.py) verifies the returned F tab before resuming. If effects cover the open tab, the heading and paired controls on each card identify the drawer. The red X on each card is a landmark only. `RESUME` keeps confirmed Max flags after a new placement. `RECHECK` clears them for a single direct follow-up when the drawer shows an unfinished upgrade.

For Commander, Windsong and Elfy (Sylph), the previous placement can become visible after the worker chooses its next site. At the final hover, `_commit_preview` credits a one-copy increase to the previous press and checks the candidate with [the same spacing rule used by the planner](../aa_cli/gameplay/sites.py). Every pair must be 22 to 110 pixels apart in the 800 × 600 reference view. If a new neighbor invalidates the choice, the worker cancels the preview and ranks the sites again. The fourth copy still needs a confirmed position before Auto can start. The worker logs the reason if four recorded positions cannot form a group.

### Distinguishing occupied ground from defensive coverage

When the same slot returns an unchanged placement counter, the worker remembers the miss at that location. [Site ranking](../aa_cli/gameplay/sites.py) gives less-tried points a turn and forgets the counts after the next confirmed copy. After several misses with a partial support group, [open_ground](../aa_cli/vision/board.py) samples a finer grid and checks mutual range before ranking the available ground. This is a way to find suggestions. Only a counter increase can credit the pending press.

The placement worker pairs a specific terrain refusal with a delivered point and the card's prior count. `reconcile_click` keeps it only when the next reading of the same card is unchanged. A camera translation or fresh map discards this tentative evidence. At a match result, [site memory](../aa_cli/storage/site_memory.py) merges nearby refusals once per patch. Only a repeated refusal can influence the current lane shortlist. A negative weight never creates a new candidate or removes the only available position. A later placement nearby clears the warning.

`Run.used` reserves the position of every confirmed copy. `Unit.covers_lane` determines whether to add its nearby road cells to `LaneCoverage.covered`. The cells are an estimate of reach for placement, independent of the actual upgrade tier. They guide both ordinary terrain choices and the gaps just outside red preview circles. If a later title identifies a farm or a caster is consumed, `rebuild_coverage` recomputes the union from the remaining defenders so overlaps still count.

After a Ritual press, `pending_ritual` identifies the caster until two readings of its card show one fewer deployed copy with the same capacity. A focus change during button release still counts as a possible cast. The worker checks the counter again before the final audit. Unclear counters get another short check between upgrades.

Once the vacancy is confirmed, `Run.finish_placement_pass` takes over using the same checks as the opening. `ritual_site` carries the former position through the usual preview, vote and red-region checks. A verified camera translation moves it with the remaining towers. A remap discards it. The next delivered press consumes the preference. After an interruption, a fresh counter must reconcile that press before another purchase. Only a receipt adds the replacement to `used`.

### Binding unit preferences to the current hotbar

[Explosion Mage](../aa_cli/gameplay/explosion.py) uses a separate action. A confirmed placement queues that specific tower. When the counter moves from 0/2 to 1/2 the worker cancels the ordinary placement cursor before asking for Set Target. Two different hover images must show Place and Cancel following the cursor. If an earlier confirmation is visible on a ready Mage, the worker checks again before pressing. It takes those extra pictures outside the hover callback to keep the recording in playback order. Only a new confirmation on the returning panel finishes the task. The same worker handles retries between upgrades and after Max, so a second mouse worker cannot compete with a timed buff.

[Unit](../aa_cli/gameplay/squad.py) owns the names for coordinated abilities. The hotbar, upgrade panel and Auto check all use the same schedule classification. The upgrade worker records a disagreement by the click offset on the individual tower. Three different offsets with the same unexpected title can request a fresh [card check](../aa_cli/gameplay/roster.py). A correction needs evidence from that same slot, a plausible spelling and no competing slot, conflicting arrow, farm, support or special form. The worker closes the panel and selects again. Even a corrected name cannot grant Max or activate a switch on its own.

`config/unit_rules.py` compares complete hotbar names and reserves requested positions in the slot order. `Run.remember_unit` applies the starting terrain when a card becomes known. Later feedback from the map can correct it. `Plan.for_team` builds a temporary view of the enabled slots. The original immutable plan remains available for replays and recordings. Selection counters and the final pre-click check share `Plan.copy_limit`, so a delayed receipt cannot bypass a smaller named budget. Upgrade grouping still runs before tower selection.

### Following a road across opening frames

If the green route is already visible, the fourth frame can supply the second agreeing arrow and a destination. A stationary or unclear view still gets the full sweep. After a successful continuous walk, two or more measured turns can seed the first stride of a repeat on the same track. This estimate is bounded to 8–18 minimap pixels per second. A changed route or disabled memory restores the original estimate of 12. Only the current image supplies a marker or direction. No movement samples are stored on disk.

`vision/minimap.py` separates the green road from white icons. A `LaneTrace` keeps the center of a fully identified heart beside evenly spaced samples of the road. When white icons touch, a stricter second pass can use that center to reject a leftover piece of the heart. This requires a current road matching the reference and one clear, current arrow. A partial heart cannot authorize the second pass.

While walking, a covered heart at the base can resemble a second arrow after the player moves away. The reader requires one clear arrow and a much weaker mark inside the paired lobes. The pair must match the known heart center or sit within the original gap from the first green road pixel. A second strong arrow or an unrelated faint mark keeps the direction ambiguous.

`gameplay/positioning.py` uses the arrow to steer. The desktop driver checks the frame during a key hold and releases the keys on lost visibility. `_read_marker` rechecks while stationary. It returns the frame with its own reading so a direction from an earlier view cannot drive the next stride. `Run.lane_reading` holds the latest measurement for the arrival check and resets with the field.

### How does the worker avoid clicking the same tower repeatedly?

The [direct upgrade loop](../aa_cli/gameplay/direct.py) distinguishes a dim green Upgrade button from a Max label. It stores a small crop of the balance on the affected copy. Placement and upgrades share the same [digit comparison](../aa_cli/vision/scene.py), so the code never needs a price table. Unchanged balances can share one field read while the worker skips waiting copies. Any input invalidates that shared read. The [selection marker](../aa_cli/vision/signals.py) can veto spending, a Max reading or a support switch when the arrow clearly points to another saved copy. The marker alone never confirms an upgrade.

A disabled button with zero clicks increments that copy's `dim_streak`. `INCOME_CHECKS` defines the minimum interval before another balance change can reopen it. The first miss has no delay. CEO and Bulby stop at 1.25 seconds, other units at 3.5 seconds. The existing wave reader can release a wait without extra text recognition. A click burst or correction resets the streak. `awaiting_income` returns control immediately so the worker can still service cards, supports and other eligible towers.

After two disabled visits, [BalanceProbe](../aa_cli/vision/match_hud.py) reads the small yen strip. All waiting copies can share one reading. Spending money elsewhere cannot make this tier affordable. From the third miss, small gains accumulate toward a 10% increase. No price table is needed. A new wave still releases the hold. The fallback is five seconds, or up to nine after four consecutive misses on a copy with readable funds. A real purchase resets the delay. This information only decides when to look again. The actual button, title and selected copy still decide whether to click.

### What can interrupt a click?

| Signal or event | Response | Code to read |
| --- | --- | --- |
| `HudPending` | Wait for a usable view of the controls or cards and read again. | [field.py](../aa_cli/vision/field.py) |
| `BallotInterrupted` | A Summer vote interrupted the preview. Handle the vote and get a new preview before placing. | [observation.py](../aa_cli/gameplay/observation.py), [summer.py](../aa_cli/modes/summer.py) |
| Support switch due | Reserve the mouse between actions and inspect the right tower. | [commander.py](../aa_cli/gameplay/commander.py) |
| `PreviewInterrupted` | A verified dialog interrupted selection. Keep any earlier receipt and request a fresh preview. | [placement.py](../aa_cli/gameplay/placement.py) |
| `WalkBlocked`, `PlacementBlocked`, `CameraMismatch`, `InputStalled` | During live play, check for a safe point to resume. Keep the original placement evidence and withhold repeated inputs while a click remains ambiguous. | [resume.py](../aa_cli/gameplay/resume.py) |
| `WindowChanged` | Release inputs, then settle the window between actions. An active field stays bound to its original client. | [driver.py](../aa_cli/desktop/driver.py), [live.py](../aa_cli/gameplay/live.py) |
| `LobbyReturn` | Two lobby views agree. In supported Repeat modes, save the interruption and clear the old field before re-entering. Only `complete_match` counts a result and resets the retry budget. | [recovery.py](../aa_cli/gameplay/recovery.py) |
| `MatchOver` | Leave the gameplay loop, even partway through a placement. Let the selected route handle results. | [screen recognition](../aa_cli/vision/results.py), [results actions](../aa_cli/navigation/results.py) |

### How does the macro time four supports?

Commander, Windsong and Elfy (Sylph) use separate groups of four confirmed towers. The [SPA editor](../aa_cli/gui/support.py) and terminal pass signed seconds-per-attack percentages into `Plan.edit`. [SupportTiming](../aa_cli/config/support.py) converts each percentage into a 60-second base cooldown adjusted by the curse, then spaces two pairs of presses half a cooldown apart. Only the percentages travel with a profile, queue task or recording.

Suppose Elfy has +8% SPA. Half her estimated cycle is 32.4 seconds. With the old five-second spacing, the last 30-second buff would expire at 67.4 seconds, just 2.6 seconds after copy one's expected recast. A 6.8-second gap moves that expiry to 69.2 seconds and leaves 4.4 seconds. This gives the same 2.4 seconds of tolerance on both sides even with a two-second late recast. The gap stays between five and seven seconds. [Switch order](../aa_cli/gameplay/commander.py) also compares the three possible loops through the four positions to reduce the longest pass. These are distances in the 800 × 600 reference picture, not measurements of the actual buff radius.

#### Support timing checks

Run `python -m tests.gameplay.test_support_cycles` to compare the old five-second spacing with the calculated spacing. The [offline model](../tests/gameplay/test_support_cycles.py) gives each copy its own timer. It assumes all five units are in range and skips recipients that still have an effect. A case passes if the damage unit reaches a 100% bonus and every later application has that strength. The table counts cases out of 580 at each duration. These are deliberately uneven delays and single interruptions, so the counts cannot predict a match success rate.

| Support | 12 cycles, old → new | 100 cycles, old → new | Gap between effects with equal timers and no extra delay |
| --- | ---: | ---: | ---: |
| Commander +6.4% | 333 → 359 | 103 → 100 | 1.92 s |
| Windsong +6.7% | 367 → 408 | 113 → 120 | 2.01 s |
| Elfy (Sylph) +8% | 356 → 432 | 113 → 120 | 2.40 s |

With equal timers, all three sustained full-strength applications after warming up for the rest of a 100-cycle test. The last column shows the time between one effect expiring and the next application. When copies two and four fell another 250 ms behind each cycle, the larger gap inside each pair eventually hurt. In five long tests per support the old spacing lasted to the cutoff and the new one did not. Adjusting the first four presses cannot prevent unbounded drift after the game takes over.

#### Live ability controls

[Hotbar recognition](../aa_cli/gameplay/roster.py) accepts a complete Sylph title or reads its two lines inside the same slot. [Unit.support](../aa_cli/gameplay/squad.py) describes the damage type being buffed. `Unit.rotation` identifies which copies can form a group. This distinction keeps Windsong and Elfy separate even though both boost magic. Their groups use the same spacing, timing and Summer vote checks. A partial name or an edited slot label cannot authorize an Elfy switch.

Live commands, queued tasks and offline playback pass their immutable plan to `Run` before its first `reset_match` call. Each match creates a fresh [SupportSchedule](../aa_cli/gameplay/commander.py) with the same calculated times and no old presses. All three groups share one worker. Each group starts its own monotonic clock at the first press. A monotonic clock measures elapsed time independently of wall-clock changes. Each later deadline is `started + offsets[index] + cycles × cooldown`. The number of skipped cycles starts at zero. A small delay on one activation leaves the following deadlines unchanged.

The [Summer vote handler](../aa_cli/modes/summer.py) records the interval it spent on a confirmed card ballot, even when the vote interrupted an upgrade. If that interval overlaps a support's selection or press window and the deadline expires, the worker leaves the earlier confirmed switches on. It adds one whole cooldown to the remaining targets for that group. Other work continues until the next target approaches. If a vote hid the response to a delivered press, the worker reopens the same tower and reads its switch before advancing. An unrelated missed deadline still triggers the usual reset checks and cooldown wait.

## From results to statistics

The worker keeps one counter for a match. [Reader](../aa_cli/vision/reading.py) measures time spent recognizing lines, cropped regions and complete reference screens. [Direct upgrades](../aa_cli/gameplay/direct.py) count completed panel visits, clicks and identity disagreements. [History](../aa_cli/storage/history.py) copies the totals and setup times before Repeat clears them. Each queue task binds its own counter even when it reuses the text reader. A visit with no clicks can be a necessary affordability check. The ratio helps compare runs of the same level and team.

A normal `complete_match` marks the result confirmed before `storage/history.py` appends the record. A stop or disconnect can still write useful evidence, but it does not count as a completed result. A random local session ID survives replays and is shared by tasks in the same queue. No account name is required.

[History](../aa_cli/storage/history.py) and [statistics](../aa_cli/storage/statistics.py) use [log_tail](../aa_cli/storage/files.py) to read up to the final 32 KiB on demand. A read that starts partway through a file drops the first fragment because it may start inside a character or a record. The ten-row view counts physical lines, including incomplete writes.

For Last session, the reader checks records from newest to oldest until it finds a different valid session or reaches the start of the file. It then processes those records in chronological order to preserve the outcome strip and skipped counts. A malformed line cannot start a session. If the short read cannot establish the boundary or supply ten rows for the recent view, the reader streams the complete file. Calendar and all-time reports always stream the file.

Each eligible record contributes once to the overview and once to its destination. Each group retains only the last twenty outcomes. The companion filters these totals in memory. The CSV and console use the same groups and the same title classifier as farming goals. Nothing reads the history file while deciding where to click.

### Recovery statistics

[RecoveryStats](../aa_cli/gameplay/recovery_stats.py) follows one open incident across rechecks, alternate walks, remapping, reconnects and lobby entry. `reset_match` leaves it intact. Success requires a return to field management or verified deployment progress. A match that ends during recovery closes the incident as Result. A terminal error closes as Blocked. The live panel reads the pending counter in memory. The worker shares session totals across queue tasks.

[Recovery history](../aa_cli/storage/recoveries.py) appends a marker at live session start and one bounded record for each closed incident. It uses the same period reader as match statistics but a separate file and outcome rules. A fresh session with zero incidents cannot inherit an older session's failures. Only Resumed and Blocked enter the recovery rate.

### Resource receipts

The Repeat form and [command grammar](../aa_cli/config/commands.py) accept one resource per task. [Currency recognition](../aa_cli/vision/rewards.py) runs only on newly completed standard stages. Two captures must agree. A printed gain requires a currency label and signed amount on the same line, with a consistent position inside the result panel.

Gems can also appear below Wave. The worker first checks the summary, Replay with Return to Lobby, or the [Mansion room and buttons](../aa_cli/vision/results.py) used by navigation. The icon colors identify gems and the wave identifies the fixed reading across captures. A disagreement between the printed and icon amounts invalidates that currency. A duplicate display cannot add a second gain. Each fresh field resets the receipt. The worker saves confirmed totals and the consecutive miss count before the next replay. Earlier queue files can omit the two totals when no currency goal depends on them.

The [Dungeon worker](../aa_cli/modes/dungeon/run.py) credits a chest only after [the inventory check](../aa_cli/modes/dungeon/rewards.py) verifies a pending Open action. A separate chest record in `matches.jsonl` contributes only to reward counts. The current inventory still has to finish. The goal check prevents a new key request, while an unmet target at the key limit leaves the task incomplete. The existing protection against resuming a partially spent Dungeon remains in place.

### Counting Summer rewards once

[summer_rewards.py](../aa_cli/modes/summer_rewards.py) opens one receipt for a newly completed Summer match. The tower counters and elapsed time are captured before Repeat clears the field. On the verified result summary, the number under Wave and the amount beside XP must match. Each number needs a plus sign, pink digits and a pearl icon. The first column of pink text locates the left edge, which shifts with the digit count. A readable summary settles the receipt before Next.

If the summary is obscured, the reader checks up to four frames of the same Replay row. Two amounts must agree. A changed layout or conflicting values prevents credit. Both paths update the same receipt, so a summary and its Replay row cannot add two payouts. `complete_match` clears the previous summary’s Next flag even if Finish or a goal ends Repeat. Leaving the result flow writes one history row, including when F8 interrupts it. A result already open at launch has no receipt.

`FarmProgress.missing_rewards` tracks the streak for the safety stop. `missed_payouts` tracks all gaps in the current Summer task, including across a queue resume. Stats counts completed Summer rows with and without a valid payout separately. Old unknown amounts remain unknown.

## Optional alerts

Only the live worker opens `gameplay/alerts.py` for ordinary gameplay. It shares one sender between queue tasks. Match events are published after `complete_match` or, for Summer, after the separate reward check. The final event is published once for the worker. The sender receives a short text snapshot, never the mutable run, reader or desktop. A slow endpoint can skip a progress event without holding the input thread. `config/alerts.py` saves only two choices. It reads the optional Discord destination from the local environment at delivery time.

## Follow a recording back through the code

[RecordDesktop](../aa_cli/storage/recording.py) wraps the live driver. It remembers selected frames and the calls made between them. The frozen `RunOptions` stores the original party, wave goal, Stadium hordes and Dungeon key limit. The GUI and replay share `Plan.from_commands` to restore placement, upgrades, the two priority toggles, room order and card order. The recording retains a bounded opening and recent events plus selected evidence. It can have gaps. Saving builds a ZIP with `run.json` and lossless PNG images. [atomic_writer](../aa_cli/storage/files.py) publishes the complete file after the ZIP closes.

[Playback](../aa_cli/offline/replay.py) answers driver calls from the archive. It restores the starting Play or Repeat setting, then checks the order and arguments of actions. Older Summer recordings can establish Repeat when the first two captures show entry immediately followed by the replay phase. Other recordings without that setting default to Play. If a decision diverges, a later frame may belong to a different screen, so playback reports the mismatch. It never falls back to live input. The [simulator](../aa_cli/offline/simulation.py) is a separate tool that generates a small example match without a recording.

The default user directory is `%LOCALAPPDATA%\AA-CLI`. The `--data-dir` option can isolate settings and evidence for testing.

| Location | Contents |
| --- | --- |
| `config.toml`, `gui-priorities.json` | Settings and the last saved GUI plan |
| `gui-appearance.json` | Theme shared by all teams in this data directory |
| `knowledge.sqlite3`, `matches.jsonl` | Local observations and one summary per recorded history entry |
| `site-memory.json`, `route-memory.json`, `recovery.jsonl` | Local placement preferences, verified hall walks and recovery outcomes |
| `aa.log`, `captures/` | Log messages and diagnostic images with matching JSON details |
| Project `reports/` | Local recordings and optional live-test previews when using the Windows launchers |

Keep private captures, settings and recordings out of commits. A screenshot may contain player names and chat. Shared tests use generated images and [test helpers](../tests/support). Tests for private captures skip when those files are absent.

## Where to make a change

The [source folders](../aa_cli) group related decisions. The [test folders](../tests) mirror them. Start with the smallest part that owns the behavior.

| Change | Start here | Example of the boundary |
| --- | --- | --- |
| New command or option | [config](../aa_cli/config), [gui](../aa_cli/gui) | Define the syntax once. The form builds a command and the shell validates it. |
| Window sizing or input | [desktop](../aa_cli/desktop) | Map a relative point to the measured client just before input. |
| Reading a new control | [vision](../aa_cli/vision) | Return the observation or an unknown result. Let a caller decide whether to act. |
| Lobby or results navigation | [navigation](../aa_cli/navigation) | Check the current screen before advancing to another one. |
| Placement, upgrades or support | [gameplay](../aa_cli/gameplay) | Keep one tower per confirmed copy and reuse the live worker. |
| Mode-specific behavior | [modes](../aa_cli/modes) | Dungeon separates [route choices](../aa_cli/modes/dungeon/rooms.py), [shop purchases](../aa_cli/modes/dungeon/shop.py), [rewards](../aa_cli/modes/dungeon/rewards.py) and [keys](../aa_cli/modes/dungeon/keys.py). Its [run loop](../aa_cli/modes/dungeon/run.py) returns to shared field play for combat. |
| File formats and replay | [storage](../aa_cli/storage), [offline](../aa_cli/offline) | Keep writing, reading and replay checks consistent. Cover old recordings with a test. |

### Updating a script that used the older flat source tree

The Windows launchers and the `aa-cli` entry point are unchanged. A script that imports internal Python names needs the new path. Examples from before 0.47 follow.

| Earlier import location | Current location |
| --- | --- |
| `aa_cli.gui`, `aa_cli.gui_model`, `aa_cli.run_ui` | `aa_cli.gui.app`, `aa_cli.gui.model`, `aa_cli.gui.run_form` |
| `aa_cli.live` | `aa_cli.gameplay.live.Run` and `aa_cli.gameplay.session.Live` |
| `aa_cli.desktop`, `aa_cli.viewport`, `aa_cli.dock` | `aa_cli.desktop.driver`, `aa_cli.desktop.viewport`, `aa_cli.desktop.dock` |
| `aa_cli.journey` | `aa_cli.navigation.journey` for entry, `aa_cli.navigation.results` for reward and replay actions |
| `aa_cli.placement` | `aa_cli.offline.placement` for the simulator. Live placement now lives in `aa_cli.gameplay.placement`. |
| `aa_cli.dungeon`, `aa_cli.dungeon_keys` | `aa_cli.modes.dungeon.run`, `aa_cli.modes.dungeon.keys` |
| `aa_cli.recording` | `aa_cli.storage.recording` for recording, `aa_cli.offline.replay` for playback |
| `aa_cli.vision` image templates | `aa_cli.vision.templates` |

See [Development](../README.md#development) for the full test command and the optional Windows docking check.
