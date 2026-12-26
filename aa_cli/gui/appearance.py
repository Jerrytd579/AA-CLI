"""Shared colors, controls and the idle illustration for the desktop companion."""

import math
import random
import tkinter as tk
from tkinter import ttk

BG = "#0c0e18"
PANEL = "#151827"
FIELD = "#222638"
EDGE = "#303649"
TEXT = "#f1f3ff"
MUTED = "#a4aec9"
LILAC = "#b49aff"
TINT = "#382f57"
MINT = "#60e1c2"
RED = "#ff8b9c"
MONO = "Consolas"


def font(px=14, bold=False):
    """Return a pixel-sized font for the fixed-size controls."""
    return ("Segoe UI Semibold" if bold else "Segoe UI", -px)


def label(parent, text, size=14, color=TEXT, bold=False, **opts):
    """Match a text label to its parent background."""
    return tk.Label(
        parent,
        text=text,
        bg=parent["bg"],
        fg=color,
        font=font(size, bold),
        anchor="w",
        padx=0,
        pady=0,
        bd=0,
        **opts,
    )


def button(parent, text, command, bg=FIELD, fg=TEXT, size=14):
    """Create a styled action button and bind its callback."""
    b = tk.Button(
        parent,
        text=text,
        font=font(size, True),
        fg=fg,
        bg=bg,
        bd=0,
        disabledforeground=MUTED,
        command=command,
        relief="flat",
        cursor="hand2",
        activebackground=TINT if bg != LILAC else "#cebdff",
        activeforeground=fg,
        highlightthickness=0,
        padx=0,
        pady=0,
    )
    b.bind("<Enter>", lambda e: b.configure(state="active") if b["state"] != "disabled" else None)
    b.bind("<Leave>", lambda e: b.configure(state="normal") if b["state"] == "active" else None)
    return b


def entry(parent, var, **options):
    """Bind an editable field to its Tk variable."""
    return tk.Entry(
        parent,
        textvariable=var,
        bg=FIELD,
        fg=TEXT,
        insertbackground=LILAC,
        bd=0,
        highlightthickness=1,
        highlightbackground=EDGE,
        highlightcolor=LILAC,
        selectbackground=TINT,
        selectforeground=TEXT,
        font=font(14),
        **options,
    )


def setup(root):
    """Apply colors to dropdowns and list boxes for this window."""
    style = ttk.Style(root)
    style.theme_use("clam")
    style.configure(
        "TCombobox",
        padding=(9, 5),
        fieldbackground=FIELD,
        background=FIELD,
        foreground=TEXT,
        arrowcolor=MUTED,
        bordercolor=EDGE,
        lightcolor=FIELD,
        darkcolor=FIELD,
        arrowsize=14,
        selectbackground=FIELD,
        selectforeground=TEXT,
    )
    style.map(
        "TCombobox",
        fieldbackground=[("readonly", FIELD)],
        bordercolor=[("focus", LILAC), ("active", LILAC)],
        foreground=[("readonly", TEXT)],
        background=[("active", TINT)],
        selectbackground=[("readonly", FIELD)],
        selectforeground=[("readonly", TEXT)],
    )
    style.configure(
        "Vertical.TScrollbar",
        background=EDGE,
        troughcolor=BG,
        arrowcolor=MUTED,
        bordercolor=PANEL,
        lightcolor=EDGE,
        darkcolor=EDGE,
        arrowsize=12,
    )
    for key, value in {
        "background": FIELD,
        "foreground": TEXT,
        "selectBackground": TINT,
        "selectForeground": TEXT,
        "font": font(14),
        "borderWidth": 0,
    }.items():
        root.option_add("*TCombobox*Listbox." + key, value)


def logo(canvas):
    """Draw the window emblem from filled polygons."""
    for points, color in [
        ((0, 32, 16, 2, 21, 11, 10, 32), LILAC),
        ((14, 32, 28, 2, 43, 32, 33, 32, 28, 20, 23, 32), MINT),
    ]:
        canvas.create_polygon(*points, fill=color)


def landscape(c, w, h):
    """Draw once. No frame capture or animation while the game is in front."""
    rng = random.Random(29)
    line, poly, oval = c.create_line, c.create_polygon, c.create_oval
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
