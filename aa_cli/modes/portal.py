"""Handle portal inventory and the separate portal results selector.

A portal is an inventory item that opens a level. Search narrows the list,
the title check identifies the exact item, and a separate confirmation
spends it. The results screen can instead offer a direct Select action.
"""

from aa_cli.config.fixed import PORTAL_SELECT, PORTAL_USE, SIZE, normalized, reference_pixel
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


def portal_title(frame, reader, name, x, y, gaps):
    """Check a title on the same panel as a verified action in reference pixels.

    The expanded panel for higher tiers can extend all the way to the
    top edge. Require its Portal Analysis heading too, so text elsewhere
    above an unrelated button cannot substitute for the selected item.
    """
    expected = letters(name)
    if (
        read_letters(reader, frame, (x - 65, 0, x + 65, 22), 0.65) == expected
        and read_letters(reader, frame, (x - 55, 152, x + 56, 175), 0.65) == "portalanalysis"
    ):
        return True
    return any(
        read_letters(reader, frame, (x - 65, y - gap - 11, x + 65, y - gap + 12), 0.65) == expected
        for gap in gaps
        if y - gap >= 11
    )


def verified_use(frame, reader, name, point):
    """Require a green Use button and the expected title on the same item panel."""
    cx, cy = reference_pixel(point)
    if name not in PORTALS or not (80 < cx < 720 and 255 < cy < 510):
        return False
    # Check the green bar on both sides of the word. The pointer hovers
    # on the right padding, so sample just inside it, away from the arrow.
    for px in (cx - 42, cx + 29):
        red, green, blue = frame.getpixel((px, cy))[:3]
        if green < 175 or red > 150 or blue > 145:
            return False
    return (
        not player_profile(frame, reader)
        and read_letters(reader, frame, (cx - 28, cy - 11, cx + 28, cy + 11), 0.65) == "use"
        and portal_title(frame, reader, name, cx, cy, (264, 242))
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
        and portal_title(frame, reader, name, x, y, (242,))
    )


def inventory_visible(frame, reader):
    """Require the full Inventory heading before focusing the search box."""
    return read_letters(reader, frame, (168, 154, 293, 186), 0.65) == "inventory"


def obscured_inventory(frame, reader, query):
    """Allow a first-column tooltip to hide the end of the Inventory heading.

    The left part remains visible up to reference x=260. Require the
    requested search word in the same frame before trusting that fragment.
    This cannot authorize Use or Select, which need a matching item panel.
    """
    return (
        read_letters(reader, frame, (168, 154, 260, 186), 0.65) == "invento"
        and read_letters(reader, frame, (430, 161, 536, 186), 0.65) == query
    )


def select_portal(run, name, *, next_portal=False):
    """Search and inspect only. No Use or confirmation input here."""
    query = search_word(name)
    verify = verified_select if next_portal else verified_use
    fixed = normalized(PORTAL_SELECT if next_portal else PORTAL_USE)
    control = "Select" if next_portal else "Use"

    def screen():
        """Let inventory animations settle, close player profiles and retain the frame."""
        run.wait(0.55)
        run.frame = run.clear_profile(run.desktop.capture())
        return run.frame

    def inventory(f):
        """Confirm the inventory title before typing into its search field."""
        return inventory_visible(f, run.reader)

    f = screen()
    for attempt in range(3):
        if inventory(f):
            break
        if attempt == 2:
            raise ValueError("Inventory unavailable")
        if obscured_inventory(f, run.reader, query):
            # The user may already have this item selected. A tooltip
            # without the action needs to clear before typing a query.
            if verify(f, run.reader, name, fixed):
                return fixed
            run.desktop.aim(normalized((310, 175)))
            run.desktop.nudge()
            f = screen()
            continue
        if read_letters(run.reader, f, (16, 305, 54, 319), 0.65) != "items" and not (
            f.getpixel((86, 295))[2] > 130 and f.getpixel((34, 295))[1] > 120
        ):
            raise ValueError("Lobby Items button unavailable")
        run.desktop.click(normalized((34, 298)))
        f = screen()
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
        if not (inventory(fresh) or obscured_inventory(fresh, run.reader, query)):
            return False
        other = portal_card(fresh, run.reader, name)
        return bool(other and abs(card[0] - other[0]) < 0.035 and abs(card[1] - other[1]) < 0.035)

    if not run.desktop.confirmed_click(card, same_card):
        raise ValueError("Inventory changed before portal selection")
    f = screen()
    if verify(f, run.reader, name, fixed):
        return fixed
    for word in run.reader(f):
        if letters(word.text) == control.lower() and verify(f, run.reader, name, (word.x, word.y)):
            return word.x, word.y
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
        if action == "pick" and inventory_visible(frame, run.reader):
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
