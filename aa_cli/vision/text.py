"""Comparison keys for English text read from screenshots.

An OCR reader estimates characters from a picture. It may split a title,
miss spaces or add punctuation. Normalize only after reading a label and
keep its original spelling for diagnostics. Prices, signs, and time values
need their own parsers because punctuation can change their meaning.
"""

import re


def key(text: str) -> str:
    """Keep digits when comparing labels such as Room 12 or a numbered act."""
    return re.sub("[^a-z0-9]", "", text.casefold())


def letters(text: str) -> str:
    """Compare a title or button by its letters, ignoring counters and punctuation."""
    return re.sub("[^a-z]", "", text.casefold())
