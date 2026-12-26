"""Optional local gameplay captures are excluded from the public tree."""
from contextlib import contextmanager, ExitStack
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from unittest import SkipTest

from PIL import Image


def gameplay_image(path):
    path = Path(path)
    tests = Path(__file__).resolve().parent
    if path.resolve().parent in (tests / "fixtures", tests.parent / "reports") and not path.exists():
        raise SkipTest(f"Local gameplay capture missing: {path.name}")
    return Image.open(path)


@contextmanager
def navigation_clock(monotonic):
    """Give all navigation stages the same elapsed time as the scripted windows.

    Tests advance their clock when a fake desktop waits. Mixing that with
    real time would make a simulated loading timeout take 90 real seconds.
    Patching the local imports keeps other threads on their normal clocks.
    """
    clock = SimpleNamespace(monotonic=monotonic)
    with ExitStack() as stack:
        for module in (
            "gameplay.live", "gameplay.observation", "gameplay.positioning",
            "navigation.journey", "navigation.lobby", "navigation.party",
            "navigation.results", "desktop.driver",
        ):
            stack.enter_context(patch(f"aa_cli.{module}.time", clock))
        yield
