"""Per-user configuration. All paths can be isolated with --data-dir."""

import math
import os
import tomllib
from dataclasses import dataclass
from pathlib import Path

DEFAULTS = """# Simulation cadence and conservative template acceptance thresholds.
tick_seconds = 0.35
min_similarity = 0.93
min_margin = 0.04
"""


@dataclass(frozen=True)
class Settings:
    """The storage directory, simulator pace, and minimum image matching scores."""

    root: Path
    tick_seconds: float
    min_similarity: float
    min_margin: float

    @classmethod
    def load(cls, directory=None):
        """Create defaults on first use and validate settings before any worker starts."""
        root = (
            Path(directory or Path(os.getenv("LOCALAPPDATA") or Path.home()) / "AA-CLI")
            .expanduser()
            .resolve()
        )
        root.mkdir(exist_ok=True, parents=True)
        path = root / "config.toml"
        if not path.exists():
            try:
                with path.open("x", encoding="utf-8") as stream:
                    stream.write(DEFAULTS)
            except FileExistsError:
                pass
        with path.open("rb") as stream:
            config = tomllib.load(stream)
        expected = tomllib.loads(DEFAULTS)
        unexpected = config.keys() - expected.keys()
        if unexpected:
            raise ValueError(f"Unknown config settings: {', '.join(sorted(unexpected))}")
        values = expected | config
        # Similarity measures how closely pixels match the best known picture. Margin is
        # the lead it must have over the next label. This avoids guessing between two
        # similar portraits.
        for key, bounds in {
            "tick_seconds": (0.02, 10),
            "min_similarity": (0.5, 1),
            "min_margin": (0.001, 0.5),
        }.items():
            value = values[key]
            if (
                type(value) not in (int, float)
                or not math.isfinite(value)
                or not bounds[0] <= value <= bounds[1]
            ):
                raise ValueError(f"{key} must be between {bounds[0]} and {bounds[1]}")
        return cls(root, **values)
