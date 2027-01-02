"""Shared colors, controls and the idle illustration for the desktop companion."""

import colorsys
import math
import random
import tkinter as tk
from functools import cache
from tkinter import ttk

from PIL import Image, ImageDraw, ImageTk

from . import theme

MONO = "Consolas"


def font(px=14, bold=False):
    """Return a pixel-sized font for the fixed-size controls."""
    return ("Segoe UI Semibold" if bold else "Segoe UI", -px)


def label(parent, text, size=14, color=None, bold=False, **opts):
    """Match a text label to its parent background."""
    return tk.Label(
        parent,
        text=text,
        bg=parent["bg"],
        fg=color or theme.current.text,
        font=font(size, bold),
        anchor="w",
        padx=0,
        pady=0,
        bd=0,
        **opts,
    )


def button(parent, text, command, bg=None, fg=None, size=14):
    """Create a styled action button and bind its callback."""
    colors = theme.current
    bg, fg = bg or colors.field, fg or colors.text
    b = tk.Button(
        parent,
        text=text,
        font=font(size, True),
        fg=fg,
        bg=bg,
        bd=0,
        disabledforeground=colors.muted,
        command=command,
        relief="flat",
        cursor="hand2",
        activebackground=colors.tint if bg != colors.accent else colors.hover,
        activeforeground=fg,
        highlightthickness=0,
        padx=0,
        pady=0,
    )
    b.bind("<Enter>", lambda e: b.configure(state="active") if b["state"] != "disabled" else None)
    b.bind("<Leave>", lambda e: b.configure(state="normal") if b["state"] == "active" else None)
    # Keep a visible focus ring for keyboard users, even on flat buttons
    # whose background changes when the current tab or theme changes.
    b.bind("<FocusIn>", lambda e: b.configure(highlightcolor=theme.current.accent, highlightthickness=1))
    b.bind("<FocusOut>", lambda e: b.configure(highlightthickness=0))

    def press_once(event):
        """Consume Return here so a platform binding cannot press Start a second time."""
        b.invoke()
        return "break"

    b.bind("<Return>", press_once)
    return b


def entry(parent, var, **options):
    """Bind an editable field to its Tk variable."""
    colors = theme.current
    return tk.Entry(
        parent,
        textvariable=var,
        bg=colors.field,
        fg=colors.text,
        insertbackground=colors.accent,
        bd=0,
        highlightthickness=1,
        highlightbackground=colors.edge,
        highlightcolor=colors.accent,
        selectbackground=colors.tint,
        selectforeground=colors.text,
        font=font(14),
        **options,
    )


def setup(root):
    """Apply colors to dropdowns and list boxes for this window."""
    colors = theme.current
    style = ttk.Style(root)
    if style.theme_use() != "clam":
        style.theme_use("clam")
    style.configure(
        "TCombobox",
        padding=(9, 5),
        fieldbackground=colors.field,
        background=colors.field,
        foreground=colors.text,
        arrowcolor=colors.muted,
        bordercolor=colors.edge,
        lightcolor=colors.field,
        darkcolor=colors.field,
        arrowsize=14,
        selectbackground=colors.field,
        selectforeground=colors.text,
    )
    style.map(
        "TCombobox",
        fieldbackground=[("readonly", colors.field)],
        bordercolor=[("focus", colors.accent), ("active", colors.accent)],
        foreground=[("readonly", colors.text)],
        background=[("active", colors.tint)],
        selectbackground=[("readonly", colors.field)],
        selectforeground=[("readonly", colors.text)],
    )
    style.configure(
        "Vertical.TScrollbar",
        background=colors.edge,
        troughcolor=colors.bg,
        arrowcolor=colors.muted,
        bordercolor=colors.panel,
        lightcolor=colors.edge,
        darkcolor=colors.edge,
        arrowsize=12,
    )
    for key, value in {
        "background": colors.field,
        "foreground": colors.text,
        "selectBackground": colors.tint,
        "selectForeground": colors.text,
        "font": font(14),
        "borderWidth": 0,
    }.items():
        root.option_add("*TCombobox*Listbox." + key, value)


# Classic Tk widgets store color values directly. Read only color options,
# so user-entered text such as a hex code can never be mistaken for a style.
_COLOR_OPTIONS = frozenset(
    (
        "background",
        "foreground",
        "activebackground",
        "activeforeground",
        "disabledforeground",
        "highlightbackground",
        "highlightcolor",
        "selectbackground",
        "selectforeground",
        "insertbackground",
    )
)


def _dropdown_colors(widget):
    """Update the list Tk cached on first use, including on Windows.

    The popup is created by Tcl, outside Tkinter's Python widget tree.
    Walk just this combo's descendants to avoid assuming a fixed Tk path.
    """
    colors = theme.current
    tkapp = widget.tk
    pending = [str(widget)]
    while pending:
        parent = pending.pop()
        for child in tkapp.splitlist(tkapp.call("winfo", "children", parent)):
            if tkapp.call("winfo", "class", child) == "Listbox":
                tkapp.call(
                    child,
                    "configure",
                    "-background",
                    colors.field,
                    "-foreground",
                    colors.text,
                    "-selectbackground",
                    colors.tint,
                    "-selectforeground",
                    colors.text,
                )
            else:
                pending.append(child)


def repaint(root, changes, idle=None):
    """Apply a new palette without replacing controls, selections or the dock.

    Only a deliberate theme change scans the widget tree. The idle illustration
    has many gradient lines, so its owner redraws it separately in one pass.
    """
    setup(root)
    pending = [root]
    while pending:
        widget = pending.pop()
        pending.extend(widget.winfo_children())
        if isinstance(widget, ttk.Combobox):
            _dropdown_colors(widget)
        if isinstance(widget, ttk.Widget):
            continue
        options = {
            name: changes[previous]
            for name in _COLOR_OPTIONS.intersection(widget.keys())
            if (previous := str(widget[name])) in changes
        }
        if options:
            widget.configure(**options)
        if isinstance(widget, tk.Text):
            for tag in widget.tag_names():
                old = widget.tag_cget(tag, "foreground")
                if old in changes:
                    widget.tag_configure(tag, foreground=changes[old])
        if isinstance(widget, tk.Canvas) and widget is not idle:
            for item in widget.find_all():
                if widget.type(item) in ("image", "bitmap", "window"):
                    continue
                previous = widget.itemcget(item, "fill")
                if previous in changes:
                    widget.itemconfig(item, fill=changes[previous])


def _sky_color():
    """Return a color mixer for one drawing of the idle landscape.

    Rotate the original violet sky to the selected accent hue. Retain the
    brightness of each star, tree and reflection and the warm lanterns.
    """

    def hls(hex_color):
        """Convert RGB bytes to hue, lightness and saturation from zero to one."""
        return colorsys.rgb_to_hls(*(v / 255 for v in bytes.fromhex(hex_color[1:])))

    shift = hls(theme.current.accent)[0] - hls("#6563a6")[0]

    @cache
    def mix(color):
        """Each repeated shade in the drawing needs at most one conversion."""
        if theme.current is theme.PALETTES[theme.DEFAULT] or color == "#ffe4ac":
            return color
        hue, light, saturation = hls(color)
        rgb = colorsys.hls_to_rgb((hue + shift) % 1, light, saturation)
        return "#%02x%02x%02x" % tuple(round(value * 255) for value in rgb)

    return mix


def logo_parts():
    """Return the two strokes in header pixels, with the current theme's colors."""
    return (
        ((0, 32, 16, 2, 21, 11, 10, 32), theme.current.accent),
        ((14, 32, 28, 2, 43, 32, 33, 32, 28, 20, 23, 32), theme.current.good),
    )


def logo(canvas):
    """Draw the window emblem from filled polygons."""
    for points, color in logo_parts():
        canvas.create_polygon(*points, fill=color)


def icon_art():
    """Center the header logo on a square tile, with smooth edges even at 16 pixels."""
    # Draw at four times the design size. The header's original coordinates
    # have their center at (21.5, 17), so shift them to (24, 24) first.
    image = Image.new("RGBA", (192, 192))
    pen = ImageDraw.Draw(image)
    pen.rounded_rectangle((0, 0, 191, 191), radius=38, fill=theme.current.bg)
    for points, color in logo_parts():
        pen.polygon([(4 * x + 10, 4 * y + 28) for x, y in zip(points[::2], points[1::2])], fill=color)
    return image


def set_window_icons(root):
    """Supply the same emblem to Windows, the title bar and any later dialogs."""
    art = icon_art()
    icons = [
        ImageTk.PhotoImage(art.resize((side, side), Image.Resampling.LANCZOS), master=root)
        for side in (16, 20, 24, 32, 40, 48, 64)
    ]
    # The default alone changes the Tk window class. Windows also asks the
    # individual window for its small and large icons (WM_GETICON).
    root.iconphoto(True, *icons)
    root.iconphoto(False, *icons)


def landscape(c, w, h):
    """Draw once. No frame capture or animation while the game is in front."""
    rng = random.Random(29)
    color_for = _sky_color()

    def paint(method):
        """Tag the background so it can be refreshed without erasing the status text."""

        def draw(*points, fill, **options):
            """Draw one shape in the current palette at its original canvas coordinates."""
            return method(*points, fill=color_for(fill), tags="scene", **options)

        return draw

    line, poly, oval = map(paint, (c.create_line, c.create_polygon, c.create_oval))
    horizon = int(h * 0.695)

    def gradient(top, bottom, a, b):
        """Interpolate colors one horizontal line at a time."""
        for y in range(top, bottom):
            k = (y - top) / (bottom - top)
            rgb = [round(x * (1 - k) + z * k) for x, z in zip(a, b)]
            line(0, y, w, y, fill="#%02x%02x%02x" % tuple(rgb))

    gradient(0, horizon, (12, 16, 35), (71, 65, 139))
    gradient(horizon, horizon + 95, (64, 60, 121), (16, 20, 41))
    gradient(horizon + 95, h, (16, 20, 41), (13, 16, 34))
    x, y = w // 2, int(h * 0.30)
    for _ in range(170):
        a, b = rng.randrange(w), rng.randrange(horizon)
        dot = rng.choice(("#5f628d", "#474a79", "#9d98d7"))
        line(a, b, a + 2, b, fill=dot)
        if rng.random() < 0.075:
            line(a + 1, b - 3, a + 1, b + 4, fill=dot)
            line(a - 2, b, a + 4, b, fill=dot)
    for r, shade in ((88, "#343467"), (76, "#3e3d79"), (65, "#514f93"), (58, "#c6c2ff")):
        oval(x - r, y - r, x + r, y + r, fill=shade, outline="")
    for side in (-1, 1):
        for offset, span, dy in ((75, 104, 22), (56, 54, 30), (108, 132, 14)):
            if side > 0:
                dy -= 44
            a, b = x + offset * side, y + dy
            poly(a, b, a + span * side, b - 2, a + (span + 17) * side, b + 2, fill="#6563a6")
    for layer, (base, amplitude, color) in enumerate(
        ((54, 112, "#3b3b79"), (38, 74, "#2b2e61"), (23, 46, "#212548"))
    ):
        points = [0, horizon]
        for a in range(-12, w + 16, 16):
            edge = abs(a - x) / x
            v = horizon - base - amplitude * edge * (0.82 + 0.25 * math.sin(a * 0.041 + layer))
            points.extend((a, v + rng.randint(-10, 9)))
        poly(*points, w, horizon, fill=color)
    for _ in range(120):
        b = rng.randint(horizon + 2, horizon + 72)
        a = x + int(rng.gauss(0, 26 + 0.42 * (b - horizon)))
        line(
            a,
            b,
            a + rng.randint(4, 46),
            b,
            fill=rng.choice(("#7873ba", "#575798", "#494988")) if b < horizon + 38 else "#363963",
        )

    # A distant gate and two pine-covered banks.
    def pine(a, b, height, color):
        """Draw a tree silhouette at the requested size and position."""
        line(a, b, a, b - height, fill=color, width=2)
        for j in range(6):
            t = b - height + j * height * 0.126
            span = height * (0.075 + j * 0.021)
            poly(
                a,
                t,
                a - span,
                t + height * 0.28,
                a,
                t + height * 0.24,
                a + span,
                t + height * 0.28,
                fill=color,
            )

    for side in (-1, 1):
        for layer, color in enumerate(("#191d3e", "#11152b")):
            bank = [0 if side < 0 else w, horizon + 6 + layer * 24]
            for a in range(0, 340 - layer * 100, 7):
                b = horizon + 5 + layer * 25 - (1 - a / 340) ** 2 * 100
                px = a if side < 0 else w - a
                pine(px, b, rng.randint(30, 110) * (1 - a / 410), color)
                bank.extend((px, b - 4))
            poly(*bank, px, horizon + 6 + layer * 24, fill=color)
    for a in (-40, 40):
        line(x + a, horizon + 4, x + a * 0.9, horizon - 72, fill="#141731", width=8)
    line(x - 52, horizon - 50, x + 52, horizon - 50, fill="#151830", width=6)
    poly(
        x - 69,
        horizon - 80,
        x - 45,
        horizon - 74,
        x + 45,
        horizon - 74,
        x + 69,
        horizon - 80,
        x + 61,
        horizon - 67,
        x - 61,
        horizon - 67,
        fill="#12162e",
    )
    line(x, horizon - 68, x, horizon - 50, fill="#141731", width=7)
    # Moonlit shore.
    for side in (-1, 1):
        a = 0 if side < 0 else w
        sign = -side
        poly(
            a,
            horizon - 15,
            a + sign * 150,
            horizon - 7,
            a + sign * 345,
            horizon + 8,
            a + sign * 190,
            horizon + 42,
            a + sign * 335,
            horizon + 95,
            a,
            h,
            fill="#101429",
        )
        for _ in range(32):
            u, v = rng.randint(0, 238), rng.randint(6, 132)
            if u < 130 or v > 45:
                line(a + sign * u, horizon + v, a + sign * (u + 3), horizon + v, fill="#555b8a")
    for i in range(8):
        # A few tiny lights close to the gate.
        for a in (x - 77 - i * 13, x + 77 + i * 13):
            b = horizon + rng.randint(-8, 3)
            oval(a - 2, b - 2, a + 2, b + 2, outline="", fill="#605894")
            line(a - 1, b, a + 2, b, fill="#ffe4ac")
