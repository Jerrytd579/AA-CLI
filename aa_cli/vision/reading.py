"""Read text from a whole frame or a rectangle and locate it in the game.

Use Reader.line when the position is known. Calling a Reader directly first
finds possible text boxes and then reads them, which takes longer. Each Word
stores fractions of the image that the reader actually saw. If that image
was a crop, region_words translates the centers back to full-frame positions.
"""

from collections import Counter
from dataclasses import dataclass
from time import perf_counter

from PIL import Image

from aa_cli.config.fixed import SIZE

from .text import key, letters


def same_reference_size(before, after):
    """Require equal reference dimensions before comparing pixels in two images."""
    return before.size == SIZE and after.size == before.size


def is_reference_frame(frame):
    """Check that fixed coordinates are valid for this normalized screenshot."""
    return isinstance(frame, Image.Image) and frame.size == SIZE


@dataclass(frozen=True)
class Word:
    """A text reading with its center and optional bounding rectangle in fractions of the
    image.
    """

    text: str
    x: float
    y: float
    bounds: tuple | None = None


class Reader:
    """Convert images to text using optical character recognition (OCR). Use line() for a
    known location and reader(frame) to locate unknown text.
    """

    def __init__(self):
        """Load the recognition model once per reader and limit its worker threads."""
        from rapidocr_onnxruntime import RapidOCR

        self.ocr = RapidOCR(intra_op_num_threads=2, inter_op_num_threads=1)
        self.metrics = Counter()

    def _recognize(self, image, kind):
        """Measure optical character recognition (OCR) separately from game waits."""
        start = perf_counter()
        result, _ = self.ocr(image, use_det=kind != "line", use_cls=False)
        self.metrics[f"{kind}_reads"] += 1
        self.metrics[f"{kind}_ms"] += round((perf_counter() - start) * 1000)
        return result

    def line(self, frame, rect, threshold=0.82):
        """Recognize an already localized text line without running a detector."""
        import numpy as np

        # Pillow gives red, green, blue. The OCR model expects blue, green, red, so reverse
        # just the channel axis and give the model contiguous memory.
        image = np.asarray(frame.crop(rect).convert("RGB"))[:, :, ::-1].copy()
        items = self._recognize(image, "line")
        if not items or len(items) != 1 or float(items[0][1]) < threshold:
            return ""
        return items[0][0].strip()

    def __call__(self, frame):
        """Detect text regions, discard weak readings and convert corners to Word objects."""
        import numpy as np

        # Average the four pixel corners for the text center and divide by the image
        # dimensions so 0.5 always means halfway across.
        kind = "screen" if frame.size == SIZE else "region"
        result = self._recognize(np.asarray(frame)[:, :, ::-1].copy(), kind)
        return [
            Word(
                text,
                sum(p[0] for p in box) / (4 * frame.width),
                sum(p[1] for p in box) / (4 * frame.height),
                (
                    min(p[0] for p in box) / frame.width,
                    min(p[1] for p in box) / frame.height,
                    max(p[0] for p in box) / frame.width,
                    max(p[1] for p in box) / frame.height,
                ),
            )
            for box, text, score in result or ()
            if float(score) >= 0.72
        ]


def supports_lines(reader):
    """Check for a reader that can read a single preselected rectangle.

    Some callers supply a simple function that only reads the whole image.
    Inspect the class so an automatically generated attribute on a test
    double cannot accidentally switch it to the single-line path.
    """
    return hasattr(type(reader), "line")


def read_key(reader, frame, box, threshold):
    """Read a fixed label, keeping digits so different rooms or acts stay distinct.

    The caller supplies the minimum acceptable confidence for that rectangle.
    The empty string means the label could not be read with that confidence.
    """
    return key(reader.line(frame, box, threshold))


def read_letters(reader, frame, box, threshold):
    """Read a title or button whose numbers can change, such as Play Here (3)."""
    return letters(reader.line(frame, box, threshold))


class FrameReader:
    """Share text between decisions about one still picture of a menu.

    Construct a new reader for every capture, especially after a hover or
    click. A confidence threshold belongs to the query, so a permissive
    read cannot satisfy a stricter confirmation.
    """

    def __init__(self, frame, reader):
        """Keep the original immutable screenshot and the existing recognition model."""
        self.frame = frame
        self.reader = reader
        self.lines = {}
        self.words = None

    def line(self, frame, rect, threshold=0.82):
        """Match rectangles on the original, or exact pixels for resized price strips."""
        if frame is self.frame:
            source = None
        elif isinstance(frame, Image.Image) and frame.width * frame.height < 40_000:
            source = (frame.size, frame.mode, frame.tobytes())
        else:
            return self.reader.line(frame, rect, threshold)
        query = (source, tuple(rect), threshold)
        if query not in self.lines:
            self.lines[query] = self.reader.line(frame, rect, threshold)
        return self.lines[query]

    def __call__(self, frame):
        """Share the expensive menu text only for the exact source screenshot."""
        if frame is not self.frame:
            return self.reader(frame)
        if self.words is None:
            self.words = self.reader(frame)
        return list(self.words)


class PanelText:
    """Read small panel labels without guessing a word from a partial spelling.

    A wide line crop can have too much padding for small letters. Fall back
    to a single detection pass on this picture and accept only an exact
    label centered in the original 800 × 600 rectangle.
    """

    def __init__(self, frame, reader, words=None):
        self.frame, self.reader = frame, reader
        self._words = words

    def words(self):
        """Reuse a full read only while checking this same frame."""
        if self._words is None:
            self._words = self.reader(self.frame)
        return self._words

    def inside(self, box):
        """Locate detected words by their centers in a reference-pixel rectangle."""
        if not is_reference_frame(self.frame) or not callable(self.reader):
            return []
        left, top, right, bottom = box
        return [
            w.text for w in self.words() if left < w.x * SIZE[0] < right and top < w.y * SIZE[1] < bottom
        ]

    def single(self, box):
        """Return a lone label including its digits and punctuation, or an empty string."""
        values = self.inside(box)
        return values[0].casefold().replace(" ", "") if len(values) == 1 else ""

    def label(self, box, threshold, *choices, count=False):
        """Return a named label or an empty string, preserving fractions for room counts."""

        def normalize(text):
            """A missing slash must never turn 16 into the count 1/6."""
            return text.replace(" ", "") if count else key(text)

        fixed = normalize(self.reader.line(self.frame, box, threshold))
        if fixed in choices and self._words is None:
            return fixed
        labels = [normalize(value) for value in self.inside(box)]
        if count and any("/" in value and value not in choices for value in [fixed, *labels]):
            return ""
        reads = {value for value in (fixed, *labels) if value in choices}
        if len(reads) != 1 or (fixed not in choices and len(labels) != 1):
            return ""
        return reads.pop()


def words_from_crop(frame, reader, crop, origin):
    """Map text centers from a crop back into the full image.

    A word halfway across a 200-pixel crop starting at x=300 sits at
    x=400 in the original image. In an 800-pixel frame that is x=0.5.
    """
    left, top = origin
    return [
        Word(w.text, (left + w.x * crop.width) / frame.width, (top + w.y * crop.height) / frame.height)
        for w in reader(crop)
    ]


def region_words(frame, reader, box):
    """Read just one rectangle and report positions relative to the whole frame."""
    return words_from_crop(frame, reader, frame.crop(box), box[:2])
