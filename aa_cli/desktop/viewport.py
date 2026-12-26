"""Translate between game pixels, fractions of a window and desktop coordinates.

The client is the part of the player that draws the game. Its top left is
(0, 0) in a captured image. Readers work on a common 800 x 600 image.
Aiming reverses that conversion using the measured client on this monitor.
For example, (0.5, 0.5) is (600, 450) inside a 1200 x 900 client. Only
screen_point adds the window's position, which can be negative on a second display.
"""

from PIL import Image

from aa_cli.config.fixed import SIZE

# Starting choices for a window with a different aspect ratio. An existing
# 4:3 size is kept, even when it isn't on this list.
STANDARD = (
    (800, 600),
    (960, 720),
    (1000, 750),
    (1024, 768),
    (1200, 900),
    (1280, 960),
    (1440, 1080),
    (1600, 1200),
    (1920, 1440),
    (2048, 1536),
)


def large_enough(size):
    """Check that the client contains at least one physical pixel per reference pixel on each
    axis.
    """
    return size[0] >= SIZE[0] and size[1] >= SIZE[1]


def proportional(size):
    """Allow one pixel of rounding when Windows fits the usual 4-to-3 view."""
    w, h = size
    return large_enough(size) and abs(3 * w - 4 * h) <= 4


def fits(size, available):
    """Check both dimensions because a wide laptop display can still be too short."""
    return size[0] <= available[0] and size[1] <= available[1]


def choose_size(current, available, preferred=None, minimum=None):
    """Pick physical client dimensions, excluding borders and taskbar.

    The result of SetWindowPos can expose a minimum on just one axis.
    Increase the other axis to match. When the display is too short for
    that, use as much height as possible and keep all of the client visible.
    """
    if not large_enough(available) or (minimum and not fits(minimum, available)):
        need = minimum or SIZE
        raise ValueError(
            f"Roblox needs at least {need[0]} × {need[1]} client pixels. "
            f"This display has room for {available[0]} × {available[1]} after window borders. "
            "Make more space for the window or use a larger display."
        )
    if minimum:
        w, h = minimum
        # Each step buys four pixels of width and three of height. Round the minimum up to
        # whole steps, then cap the result at the available space.
        steps = min(max((w + 3) // 4, (h + 2) // 3), available[0] // 4, available[1] // 3)
        return max(w, 4 * steps), max(h, 3 * steps)
    if preferred and large_enough(preferred) and fits(preferred, available):
        return preferred
    if proportional(current) and fits(current, available):
        return current
    return max((s for s in STANDARD if fits(s, current) and fits(s, available)), default=SIZE)


def analysis_frame(raw):
    """All fixed readers operate on the same reference image, including hover checks."""
    if raw.size == SIZE or not large_enough(raw.size):
        return raw
    return raw.resize(SIZE, Image.Resampling.LANCZOS)


def pixels(point, size):
    """Map normalized points to drawable pixels. Exclude borders even at the far edge."""
    x, y = point
    if not (0 <= x <= 1 and 0 <= y <= 1):
        raise ValueError("Target outside the Roblox client.")
    w, h = size

    # A reference pixel divided by 600 then multiplied by 900 can land
    # a fraction below a half pixel. Round the exact tie consistently up.
    def axis(v, n):
        """Round to the nearest pixel, keeping 1.0 inside the last row or column."""
        return min(n - 1, int(round(v * n, 9) + 0.5))

    return axis(x, w), axis(y, h)


def screen_point(point, box):
    """Add the signed desktop origin after scaling a fraction to physical client pixels."""
    ox, oy, w, h = box
    x, y = pixels(point, (w, h))
    return ox + x, oy + y


def describe(box):
    """Report the physical capture size and whether vision sees a resized copy."""
    if not isinstance(box, tuple) or len(box) != 4:
        return ""
    w, h = box[2:]
    message = f"Roblox client {w} × {h}"
    if (w, h) != SIZE and large_enough((w, h)):
        message += " | reading at 800 × 600"
        if not proportional((w, h)):
            message += " | alternate aspect ratio"
    return message
