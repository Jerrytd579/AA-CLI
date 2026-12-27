"""Handle portal inventory and the separate portal results selector.

A portal is an inventory item that opens a level. Search narrows the list,
the title check identifies the exact item, and a separate confirmation
spends it. The results screen can instead offer a direct Select action.
"""

from aa_cli.config.fixed import PORTAL_SELECT, SIZE, normalized, reference_pixel
from aa_cli.config.levels import PORTALS
from aa_cli.desktop.control import active_time
from aa_cli.vision.reading import read_letters, region_words, supports_lines
from aa_cli.vision.results import portal_strip, result_button
from aa_cli.vision.signals import player_profile
from aa_cli.vision.text import letters


def search_word(name):
    """Choose a short inventory query from a known portal name."""
    if name not in PORTALS:
        raise ValueError("Unknown portal name")
    return name.split()[0].lower()


def portal_card(frame, reader, name):
    """Find a matching title and aim above the text at the corresponding item."""
    wanted = letters(name)
    # After filtering, the first inventory cell is usually the desired item.
    if getattr(frame, "size", None) == SIZE and supports_lines(reader):
        for box in ((184, 294, 252, 312), (184, 287, 252, 306)):
            if read_letters(reader, frame, box, 0.70) == wanted:
                return normalized((218, 277))
    for word in region_words(frame, reader, (176, 231, 636, 432)):
        if letters(word.text) == wanted and 255 <= word.y * 600 <= 421:
            return word.x, word.y - 24 / 600
    # Label baselines vary with inventory scroll position and card animation.
    for y in (294, 301, 367, 374):
        for x in (218, 292, 366, 440, 514, 588):
            if read_letters(reader, frame, (x - 34, y - 7, x + 34, y + 7), 0.70) == wanted:
                return normalized((x, y - 24))


def verified_use(frame, reader, name, point):
    """Require a green Use button and the expected title on the same item panel."""
    cx, cy = reference_pixel(point)
    if not (80 < cx < 720 and 255 < cy < 510) or player_profile(frame, reader):
        return False
    red, green, blue = frame.getpixel((cx - 42, cy))[:3]
    if green < 175 or red > 150 or blue > 145:
        return False
    if read_letters(reader, frame, (cx - 28, cy - 11, cx + 28, cy + 11), 0.65) != "use":
        return False
    return any(
        read_letters(reader, frame, (cx - 65, cy - gap - 11, cx + 65, cy - gap + 12), 0.65) == letters(name)
        for gap in (264, 242)
        if cy - gap >= 11
    )


def verified_select(frame, reader, name, point):
    """The results inventory selects a portal directly, without lobby Use."""
    if name not in PORTALS or not portal_strip(frame, reader):
        return False
    x, y = reference_pixel(point)
    if not (80 < x < 720 and 260 < y < 510):
        return False
    r, g, b = frame.getpixel((x - 46, y))[:3]
    return (
        r < 110
        and min(g, b) > 160
        and read_letters(reader, frame, (x - 40, y - 12, x + 40, y + 12), 0.7) == "select"
        and read_letters(reader, frame, (x - 66, y - 255, x + 68, y - 230), 0.7) == letters(name)
    )


def select_portal(run, name, *, next_portal=False):
    """Search and inspect only. No Use or confirmation input here."""
    query = search_word(name)

    def screen():
        """Let inventory animations settle, close player profiles and retain the frame."""
        run.wait(0.55)
        run.frame = run.clear_profile(run.desktop.capture())
        return run.frame

    def inventory(f):
        """Confirm the inventory title before typing into its search field."""
        return read_letters(run.reader, f, (168, 154, 293, 186), 0.65) == "inventory"

    f = screen()
    for _ in range(2):
        if inventory(f):
            break
        if read_letters(run.reader, f, (16, 305, 54, 319), 0.65) != "items" and not (
            f.getpixel((86, 295))[2] > 130 and f.getpixel((34, 295))[1] > 120
        ):
            raise ValueError("Lobby Items button unavailable")
        run.desktop.click(normalized((34, 298)))
        f = screen()
    if not inventory(f):
        raise ValueError("Inventory unavailable")
    # The category strip can scroll horizontally. The search box stays put.
    if read_letters(run.reader, f, (502, 204, 565, 225), 0.65) == "portals":
        run.desktop.click(normalized((533, 215)))
        f = screen()
    run.note(f"Searching inventory for {name}")
    if not run.desktop.confirmed_click(normalized((476, 174)), inventory):
        raise ValueError("Inventory changed before search")
    run.wait(0.11)
    if not inventory(run.desktop.capture()):
        raise ValueError("Inventory closed before search")
    run.desktop.portal_search(query)
    # The first click after typing only releases text focus.
    if not run.desktop.confirmed_click(normalized((310, 175)), inventory):
        raise ValueError("Inventory changed during portal search")
    # Inventory search can populate a frame after the query loses focus.
    for delay in (0.23, 0.32, 0.45):
        run.wait(delay)
        f = run.frame = run.clear_profile(run.desktop.capture())
        if not inventory(f):
            raise ValueError("Inventory closed during portal search")
        card = portal_card(f, run.reader, name)
        if card:
            break
    else:
        raise ValueError(f"{name} not identified in filtered inventory")
    run.note(f"Selecting {name} from filtered inventory")

    def same_card(fresh):
        """Reject a result that moved or disappeared while the cursor approached it."""
        if not inventory(fresh):
            return False
        other = portal_card(fresh, run.reader, name)
        return bool(other and abs(card[0] - other[0]) < 0.035 and abs(card[1] - other[1]) < 0.035)

    if not run.desktop.confirmed_click(card, same_card):
        raise ValueError("Inventory changed before portal selection")
    f = screen()
    if next_portal and verified_select(f, run.reader, name, normalized(PORTAL_SELECT)):
        return normalized(PORTAL_SELECT)
    for word in run.reader(f):
        if next_portal:
            if letters(word.text) == "select" and verified_select(f, run.reader, name, (word.x, word.y)):
                return word.x, word.y
            continue
        if letters(word.text) == "use" and verified_use(f, run.reader, name, (word.x, word.y)):
            run.note(f"Verified {name} title and Use button")
            return (word.x, word.y)
    control = "Select" if next_portal else "Use"
    raise ValueError(f"Selected portal title or {control} control unverified")


def open_portal(run, name):
    """Open a previously identified item once and wait for the room choice."""

    def screen():
        """Read the next dialog after the game has had time to draw it."""
        run.wait(0.55)
        return run.clear_profile(run.desktop.capture())

    def prompt(img):
        """Check the heading, named destination and green confirmation button as a group."""
        return (
            read_letters(run.reader, img, (282, 222, 522, 265), 0.65) == "openportal"
            and read_letters(run.reader, img, (216, 293, 587, 321), 0.65)
            == letters(name + " to open a portal?")
            and img.getpixel((346, 351))[1] > 190
            and img.getpixel((346, 351))[2] < 100
        )

    from aa_cli.navigation.party import await_public, public

    def confirm(img):
        """Accept only the original prompt, since a second Use might consume another item."""
        if not prompt(img) or not run.desktop.confirmed_click(normalized((400, 352)), prompt):
            raise ValueError("Named portal confirmation unavailable. No second Use sent.")
        run.note(f"Opening {name} for friends only")

    f = screen()
    if prompt(f):
        # This confirmation opens a friends-only room.
        return await_public(run) if public(run) else confirm(f)
    point = select_portal(run, name)
    # Hover on the green padding so the cursor cannot obscure the label.
    if not run.desktop.confirmed_click(
        (point[0] + 39 / 800, point[1]), lambda img: verified_use(img, run.reader, name, point)
    ):
        raise ValueError("Portal changed during hover. Use withheld")
    run.note(f"{name} Use pressed once. Checking room")
    return await_public(run) if public(run) else confirm(screen())


def repeat_portal(run, button):
    """Follow the portal results action only for an explicit repeat request."""
    from math import dist

    from aa_cli.navigation.journey import enter_match
    from aa_cli.navigation.results import capture
    from aa_cli.vision.signals import confirmed_lobby

    if run.mode != "repeat" or run.level not in PORTALS:
        return
    action, point = button

    def verify(frame):
        """Require the same action close to the original point on the new frame."""
        other = portal_strip(frame, run.reader) or result_button(run.reader(frame))
        return bool(other and other[0] == action and dist(other[1], point) < 0.025)

    if not run.desktop.confirmed_click(point, verify):
        raise ValueError("Portal result changed before selection")
    run.note(f"Portal result | {action} selected for {run.level}")
    from aa_cli.vision.ballot import ballot

    deadline = active_time(run) + 90
    selected = False
    while active_time(run) < deadline:
        run.wait(0.45)
        run.frame = frame = capture(run)
        if selected:
            # The previous HUD stays visible behind the picker. Only a
            # fresh start ballot proves the next match has loaded.
            vote = ballot(frame, run.reader)
            if vote and vote[0] == "start":
                run.prestart = run.launched_match = True
                return
            continue
        inventory = read_letters(run.reader, frame, (168, 154, 293, 186), 0.65) == "inventory"
        if inventory and action == "pick":
            target = select_portal(run, run.level, next_portal=True)
            if not run.desktop.confirmed_click(
                (target[0] + 40 / 800, target[1]),
                lambda fresh: verified_select(fresh, run.reader, run.level, target),
            ):
                raise ValueError("Portal selection changed. No Select sent.")
            run.note(f"Selected {run.level} once. Waiting for new start vote")
            selected = True
            deadline = active_time(run) + 150
            continue
        if confirmed_lobby(frame, run.reader):
            run.phase = "entry"
            run.entering = True
            return enter_match(run)
    if selected:
        raise ValueError("Next portal start vote unconfirmed. No second Select sent.")
    raise ValueError("Portal chooser or lobby unverified. No other portal selected.")
