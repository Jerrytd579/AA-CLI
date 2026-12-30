"""Publish settings, images and recordings only after their writers finish.

The caller chooses what to write. A JSON document fits in memory, while
the ZIP writer can send one screenshot at a time to the same kind of stream.
Logs and match history append entries instead of replacing the entire file.
"""

import json
from collections.abc import Iterator
from contextlib import contextmanager
from io import StringIO
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import BinaryIO


def log_tail(stream: BinaryIO, size: int = 32 * 1024) -> tuple[list[str], bool]:
    """Read a bounded end of a local log. Return its lines and whether they cover the file."""
    # Offsets count bytes. The first fragment can begin inside a UTF-8
    # character or a Windows newline, so discard it whenever we seek ahead.
    start = max(0, stream.seek(0, 2) - size)
    stream.seek(start)
    text = stream.read(size).decode("utf-8", errors="replace")
    with StringIO(text, newline=None) as lines:
        if start:
            lines.readline()
        return lines.readlines(), start == 0


def read_json(path: Path):
    """Read one UTF-8 document. Let the caller report malformed or missing files."""
    return json.loads(path.read_text(encoding="utf-8"))


@contextmanager
def atomic_writer(path: Path) -> Iterator[BinaryIO]:
    """Yield a temporary stream and replace the destination only on successful exit."""
    # Each writer gets its own file beside the destination. The final rename
    # stays on one filesystem, so a reader sees either complete version.
    temporary = None
    try:
        with NamedTemporaryFile(dir=path.parent, suffix=".part", delete=False) as stream:
            temporary = Path(stream.name)
            yield stream
        # Windows needs the file closed before it can be renamed. If the
        # caller or the close failed, Python skips this line and cleans up.
        temporary.replace(path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def write_bytes(path: Path, payload: bytes) -> None:
    """Keep the exact bytes supplied by the caller, including JSON formatting."""
    with atomic_writer(path) as stream:
        stream.write(payload)


def read_png(source, *, expected_size=None):
    """Return independent RGB pixels from a local PNG or an in-memory recording member."""
    from PIL import Image

    with Image.open(source, formats=["PNG"]) as image:
        # Replay coordinates were recorded at one size. Check the header
        # before decoding the pixels. Training images can have other sizes.
        if expected_size is not None and image.size != expected_size:
            raise ValueError("Unexpected replay frame dimensions")
        return image.convert("RGB")


def write_png(path: Path, frame, **options) -> None:
    """Keep screenshots lossless. The temporary filename has no image extension."""
    with atomic_writer(path) as stream:
        frame.save(stream, "PNG", **options)


def write_json(path: Path, data) -> None:
    """Serialize before touching disk so invalid input leaves no temporary file."""
    write_bytes(path, json.dumps(data, ensure_ascii=False, indent=2).encode("utf-8"))
