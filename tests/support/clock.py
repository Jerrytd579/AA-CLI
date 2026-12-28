"""Keep the controller on the same clock as the scripted test desktop."""

from contextlib import ExitStack, contextmanager
from types import SimpleNamespace
from unittest.mock import patch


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
            "gameplay.live",
            "gameplay.observation",
            "gameplay.positioning",
            "modes.stadium",
            "navigation.journey",
            "navigation.lobby",
            "navigation.party",
            "navigation.results",
            "desktop.control",
            "desktop.driver",
        ):
            stack.enter_context(patch(f"aa_cli.{module}.time", clock))
        yield
