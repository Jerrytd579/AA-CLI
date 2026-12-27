"""Compare two frames without reading any text.

A scene is a small picture of the middle of the field. It is cheap to
compare, but moving enemies also change pixels. Use the other checks to
distinguish camera movement from the colored placement preview. All site
coordinates here are fractions of the current picture.
"""

from statistics import median

from PIL import Image, ImageChops, ImageStat

from aa_cli.vision.preview import landmarks_match, overlay_only

# Both placement and upgrades watch these gold digits in the 800 x 600
# reference view. Keep the floating payment animation above them out.
BALANCE_BOX = (365, 489, 436, 508)


def scene(frame):
    """Compress the central field into a 28 by 16 image, excluding most interface controls."""
    w, h = frame.size
    return frame.crop((int(0.19 * w), int(0.23 * h), int(0.81 * w), int(0.73 * h))).resize(
        (28, 16), Image.Resampling.BOX
    )


def balance_changed(before, after):
    """Check whether the yellow digit shapes changed or are too faint to rely on."""
    import numpy as np

    def digits(crop):
        """Mark pixels with strong red and green but little blue, the color of the balance."""
        r, g, b = np.asarray(crop.convert("RGB")).transpose(2, 0, 1)
        return (r > 205) & (g > 146) & (b < 95)

    a, b = digits(before), digits(after)
    # The exclusive OR marks pixels belonging to the digits in only one image. No exact
    # price is assumed, and unreadable digits cannot prove a stable balance.
    return a.sum() < 24 or b.sum() < 24 or (a ^ b).sum() >= 14


def moved(reference, frame):
    """Test for a widespread brightness change against a stored scene thumbnail."""
    difference = ImageChops.difference(reference, scene(frame))
    # The median ignores small moving objects better than an average. A high value means at
    # least half the sampled area changed substantially.
    return median(difference.convert("L").tobytes()) > 24


def stable_preview(reference, before, after):
    """Allow the expected placement tint if the underlying terrain stayed aligned."""
    if moved(reference, before):
        return False
    return overlay_only(reference, scene(before), scene(after)) or landmarks_match(before, after)


def preview_changed(before, after, site):
    """Check whether enough pixels around a candidate site changed after selection."""
    w, h = before.size
    x, y = int(w * site[0]), int(h * site[1])
    r = max(8, int(h * 0.045))
    box = (x - r, y - r, x + r, y + r)
    diff = ImageChops.difference(before.crop(box), after.crop(box)).convert("L")
    # Make a black and white image of the changed pixels. Dividing its mean by 255 yields
    # the fraction of this neighborhood that changed.
    mask = diff.point(lambda p: 255 if p >= 30 else 0)
    return ImageStat.Stat(mask).mean[0] / 255 >= 0.09
