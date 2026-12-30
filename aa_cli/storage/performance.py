"""Small per-match counters shared by the game worker and its text reader.

The worker owns one Counter. A replay takes a copy for history before clearing
it. No extra screen capture, click or disk write is needed to collect a sample.
"""

from collections import Counter


def count(run, event, amount=1):
    """Count one decision. Offline tools may supply just a partial game worker."""
    metrics = getattr(run, "metrics", None)
    if isinstance(metrics, Counter):
        metrics[event] += amount


def snapshot(run):
    """Detach the numbers before a Summer reward or a new match changes the run."""
    metrics = getattr(run, "metrics", None)
    return dict(metrics) if isinstance(metrics, Counter) else {}
