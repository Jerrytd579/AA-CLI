"""Small snapshots shared by settings, saved teams and image calibration.

Callers own the schema and decide what to do when a file is missing. This
module just turns Python values into bytes and replaces complete files. Logs
and recordings stream many events and have their own append-only writers.
"""

import json
from pathlib import Path
from tempfile import NamedTemporaryFile


def read_json(path: Path):
    """Read one UTF-8 document. Let the caller report malformed or missing files."""
    return json.loads(path.read_text(encoding="utf-8"))


def write_bytes(path: Path, payload: bytes) -> None:
    """Publish a complete snapshot without truncating a working copy on failure."""
    # A rename on the same filesystem lets a reader see either complete version.
    # Close the temporary file before Windows tries to rename it.
    temporary = None
    try:
        with NamedTemporaryFile(dir=path.parent, delete=False) as stream:
            temporary = Path(stream.name)
            stream.write(payload)
        temporary.replace(path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def write_json(path: Path, data) -> None:
    """Serialize before touching disk so invalid input leaves no temporary file."""
    write_bytes(path, json.dumps(data, ensure_ascii=False, indent=2).encode("utf-8"))
