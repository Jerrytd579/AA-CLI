"""Handle portal inventory and the separate portal results selector.

A portal is an inventory item that opens a level. Search narrows the list,
the title check identifies the exact item, and a separate confirmation
spends it. The results screen can instead offer a direct Select action.
"""
from aa_cli.config.fixed import PORTAL_SELECT, normalized
from aa_cli.vision.signals import player_profile, region_words
from aa_cli.config.levels import PORTALS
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
    if getattr(frame, "size", None) == (800,600) and hasattr(type(reader), "line"):
        for box in ((184,294,252,312), (184,287,252,306)):
            if letters(reader.line(frame, box, .70)) == wanted:
                return normalized((218,277))
    for word in region_words(frame, reader, (176, 231, 636, 432)):
        if letters(word.text) == wanted and 255 <= word.y*600 <= 421:
            return word.x, word.y - 24/600
    # Label baselines vary with inventory scroll position and card animation.
    for y in (294, 301, 367, 374):
        for x in (218, 292, 366, 440, 514, 588):
            if letters(reader.line(frame, (x-34,y-7,x+34,y+7), .70)) == wanted:
                return normalized((x,y-24))


def verified_use(frame, reader, name, point):
    """Require a green Use button and the expected title on the same item panel."""
    cx, cy = round(point[0]*800), round(point[1]*600)
    if not (80 < cx < 720 and 255 < cy < 510) or player_profile(frame, reader):
        return False
    red, green, blue = frame.getpixel((cx-42, cy))[:3]
    if green < 175 or red > 150 or blue > 145:
        return False
    if letters(reader.line(frame, (cx-28,cy-11,cx+28,cy+11), .65)) != "use":
        return False
    return any(letters(reader.line(frame, (cx-65,cy-gap-11,cx+65,cy-gap+12), .65)) == letters(name)
               for gap in (264, 242) if cy-gap >= 11)


def verified_select(frame, reader, name, point):
    """The results inventory selects a portal directly, without lobby Use."""
    if name not in PORTALS or not portal_strip(frame, reader):
        return False
    x, y = round(point[0]*800), round(point[1]*600)
    if not (80 < x < 720 and 260 < y < 510):
        return False
    r,g,b = frame.getpixel((x-46,y))[:3]
    return (r < 110 and min(g,b) > 160 and
            letters(reader.line(frame,(x-40,y-12,x+40,y+12),.7)) == "select" and
            letters(reader.line(frame,(x-66,y-255,x+68,y-230),.7)) == letters(name))


def portal_label(reader, frame, box):
    """Read a single inventory or confirmation label in the given rectangle."""
    return letters(reader.line(frame, box, .65))


def select_portal(run, name, *, next_portal=False):
    """Search and inspect only. No Use or confirmation input here."""
    query = search_word(name)
    def screen():
        """Let inventory animations settle, close player profiles and retain the frame."""
        run.wait(.55)
        run.frame = run.clear_profile(run.desktop.capture())
        return run.frame

    def inventory(f):
        """Confirm the inventory title before typing into its search field."""
        return portal_label(run.reader, f, (168, 154, 293, 186)) == "inventory"

    f = screen()
    for _ in range(2):
        if inventory(f):
            break
        if portal_label(run.reader, f, (16, 305, 54, 319)) != "items" and not (
                f.getpixel((86, 295))[2] > 130 and f.getpixel((34, 295))[1] > 120):
            raise ValueError("Lobby Items button unavailable")
        run.desktop.click(normalized((34, 298)))
        f = screen()
    if not inventory(f):
        raise ValueError("Inventory unavailable")
    # The category strip can scroll horizontally. The search box stays put.
    if portal_label(run.reader, f, (502, 204, 565, 225)) == "portals":
        run.desktop.click(normalized((533, 215)))
        f = screen()
    run.note(f"Searching inventory for {name}")
    if not run.desktop.confirmed_click(normalized((476,174)), inventory):
        raise ValueError("Inventory changed before search")
    run.wait(.11)
    if not inventory(run.desktop.capture()):
        raise ValueError("Inventory closed before search")
    run.desktop.portal_search(query)
    # The first click after typing only releases text focus.
    if not run.desktop.confirmed_click(normalized((310,175)), inventory):
        raise ValueError("Inventory changed during portal search")
    # Inventory search can populate a frame after the query loses focus.
    for delay in (.23, .32, .45):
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
        return bool(other and abs(card[0]-other[0])<.035 and abs(card[1]-other[1])<.035)

    if not run.desktop.confirmed_click(card, same_card):
        raise ValueError("Inventory changed before portal selection")
    f = screen()
    if next_portal and verified_select(f, run.reader, name, normalized(PORTAL_SELECT)):
        return normalized(PORTAL_SELECT)
    for word in run.reader(f):
        if next_portal:
            if letters(word.text) == "select" and verified_select(f, run.reader, name, (word.x,word.y)):
                return word.x, word.y
            continue
        if letters(word.text) == "use" and verified_use(f, run.reader, name, (word.x,word.y)):
            run.note(f"Verified {name} title and Use button")
            return (word.x,word.y)
    control = "Select" if next_portal else "Use"
    raise ValueError(f"Selected portal title or {control} control unverified")


def open_portal(run, name):
    """Open a previously identified item once and wait for the room choice."""
    def screen():
        """Read the next dialog after the game has had time to draw it."""
        run.wait(.55)
        return run.clear_profile(run.desktop.capture())

    def prompt(img):
        """Check the heading, named destination and green confirmation button as a group."""
        return (portal_label(run.reader, img, (282, 222, 522, 265)) == "openportal"
                and portal_label(run.reader, img, (216, 293, 587, 321)) == letters(name + " to open a portal?")
                and img.getpixel((346, 351))[1] > 190
                and img.getpixel((346, 351))[2] < 100)

    from aa_cli.navigation.journey import public, await_public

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
    if not run.desktop.confirmed_click((point[0]+39/800, point[1]),
            lambda img: verified_use(img, run.reader, name, point)):
        raise ValueError("Portal changed during hover. Use withheld")
    run.note(f"{name} Use pressed once. Checking room")
    return await_public(run) if public(run) else confirm(screen())


PICK_LABELS = {"picknextportal", "pickanotherportal", "selectanotherportal", "chooseanotherportal", "nextportal"}


def portal_strip(frame, reader):
    """Read the special pick-another-portal action along the top of the results."""
    if getattr(frame, 'size', None) != (800,600):
        return None
    r,g,b = frame.getpixel((567,109))[:3]
    if r > 155 and g > 155 and b < 120 and letters(reader.line(
            frame, (410,105,575,137), .68)) in PICK_LABELS:
        # Hover in the bottom padding so the pointer leaves the text clear.
        return "pick", normalized((490,135))


def result_button(words):
    """Identify portal results independently of the normal Replay strip."""
    for action, names in (
        ("pick", PICK_LABELS),
        ("lobby", {"returntolobby", "backtolobby"}),
    ):
        hits = [(w.x, w.y) for w in words if .08 < w.x < .92 and .1 < w.y < .88
                and letters(w.text) in names]
        if len(hits) == 1:
            return action, hits[0]


def repeat_portal(run, button):
    """Follow the portal results action only for an explicit repeat request."""
    from math import dist
    from aa_cli.navigation.journey import confirmed_lobby, enter_match
    from .challenge import capture
    if run.mode != "repeat" or run.level not in PORTALS:
        return
    action, point = button

    def verify(frame):
        """Require the same action close to the original point on the new frame."""
        other = portal_strip(frame, run.reader) or result_button(run.reader(frame))
        return bool(other and other[0] == action and dist(other[1], point) < .025)

    if not run.desktop.confirmed_click(point, verify):
        raise ValueError("Portal result changed before selection")
    run.note(f"Portal result | {action} selected for {run.level}")
    from aa_cli.vision.ballot import ballot
    deadline = run.clock() + 90
    selected = False
    while run.clock() < deadline:
        run.wait(.45)
        run.frame = frame = capture(run)
        if selected:
            # The previous HUD stays visible behind the picker. Only a
            # fresh start ballot proves the next match has loaded.
            vote = ballot(frame, run.reader)
            if vote and vote[0] == "start":
                run.prestart = run.launched_match = True
                return
            continue
        inventory = portal_label(run.reader, frame, (168, 154, 293, 186)) == "inventory"
        if inventory and action == "pick":
            target = select_portal(run, run.level, next_portal=True)
            if not run.desktop.confirmed_click((target[0]+40/800,target[1]),
                    lambda fresh: verified_select(fresh, run.reader, run.level, target)):
                raise ValueError("Portal selection changed. No Select sent.")
            run.note(f"Selected {run.level} once. Waiting for new start vote")
            selected = True
            deadline = run.clock() + 150
            continue
        if confirmed_lobby(frame, run.reader):
            run.phase = "entry"
            run.entering = True
            return enter_match(run)
    if selected:
        raise ValueError("Next portal start vote unconfirmed. No second Select sent.")
    raise ValueError("Portal chooser or lobby unverified. No other portal selected.")
