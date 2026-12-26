"""Optional local gameplay captures are excluded from the public tree."""

from pathlib import Path
from unittest import SkipTest

from PIL import Image

# Resolve from the support package so tests can move without changing paths.
TESTS = Path(__file__).resolve().parents[1]
FIXTURES = TESTS / "fixtures"
REPORTS = TESTS.parent / "reports"


def gameplay_image(path):
    """Skip an unavailable private image while leaving errors in supplied files visible."""
    path = Path(path)
    if path.resolve().parent in (FIXTURES, REPORTS) and not path.exists():
        raise SkipTest(f"Local gameplay capture missing: {path.name}")
    return Image.open(path)
