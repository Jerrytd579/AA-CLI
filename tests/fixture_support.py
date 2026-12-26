"""Optional local gameplay captures are excluded from the public tree."""
from pathlib import Path
from unittest import SkipTest

from PIL import Image


def gameplay_image(path):
    path = Path(path)
    tests = Path(__file__).resolve().parent
    if path.resolve().parent in (tests / "fixtures", tests.parent / "reports") and not path.exists():
        raise SkipTest(f"Local gameplay capture missing: {path.name}")
    return Image.open(path)
