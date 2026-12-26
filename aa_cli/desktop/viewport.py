"""Map a measured Roblox client to the single layout used by the readers."""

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
    return size[0] >= SIZE[0] and size[1] >= SIZE[1]


def proportional(size):
    w, h = size
    return large_enough(size) and abs(3 * w - 4 * h) <= 4


def fits(size, available):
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
        return min(n - 1, int(round(v * n, 9) + 0.5))

    return axis(x, w), axis(y, h)


def screen_point(point, box):
    ox, oy, w, h = box
    x, y = pixels(point, (w, h))
    return ox + x, oy + y


def describe(box):
    if not isinstance(box, tuple) or len(box) != 4:
        return ""
    w, h = box[2:]
    message = f"Roblox client {w} × {h}"
    if (w, h) != SIZE and large_enough((w, h)):
        message += " | reading at 800 × 600"
        if not proportional((w, h)):
            message += " | alternate aspect ratio"
    return message
