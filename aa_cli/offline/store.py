"""Separate observed simulator evidence from community-reported game data."""

import sqlite3
from contextlib import closing
from datetime import datetime, timezone

CATALOG = [
    ("Player", "Ground", 1250, 4, "https://anime-adventures.info/unit/player"),
    ("Honey", "Hill", 1000, 5, "https://anime-adventures.info/unit/honey"),
]


class Store:
    """Keep observed simulation limits and published examples in separate database tables."""

    def __init__(self, path):
        """Create missing tables and add reference entries only if they are absent."""
        self.path = path
        with closing(self.connect()) as db, db:
            # The database context commits or rolls back each transaction. closing() also
            # releases the file handle so no connection outlives the operation.
            db.executescript("""
                CREATE TABLE IF NOT EXISTS limits (
                  context TEXT, unit TEXT, n INTEGER NOT NULL CHECK(n>0),
                  observed_utc TEXT NOT NULL, source TEXT NOT NULL,
                  PRIMARY KEY(context,unit)
                );
                CREATE TABLE IF NOT EXISTS catalog (
                  unit TEXT PRIMARY KEY COLLATE NOCASE, terrain TEXT, cost INTEGER,
                  reported_cap INTEGER, url TEXT, checked TEXT, confidence TEXT
                );
            """)
            db.executemany(
                "INSERT OR IGNORE INTO catalog VALUES(?,?,?,?,?,'2026-12-11','community report')", CATALOG
            )

    def connect(self):
        """Open a short-lived local connection for one operation."""
        return sqlite3.connect(self.path, timeout=3)

    def remember(self, context, unit, count):
        """Save the latest confirmed count for this combination of simulation rules and unit."""
        with closing(self.connect()) as db, db:
            db.execute(
                """INSERT INTO limits VALUES(?,?,?,?,?)
                       ON CONFLICT(context,unit) DO UPDATE SET n=excluded.n,
                       observed_utc=excluded.observed_utc, source=excluded.source""",
                (
                    context,
                    unit,
                    count,
                    datetime.now(timezone.utc).isoformat(),
                    "verified simulator receipt",
                ),
            )

    def limits(self, context):
        """Return only limits observed under the requested simulation rules."""
        with closing(self.connect()) as db:
            return dict(db.execute("SELECT unit,n FROM limits WHERE context=?", (context,)))

    def lookup(self, unit):
        """Find a reference entry by unit name without treating it as placement evidence."""
        with closing(self.connect()) as db:
            return db.execute("SELECT * FROM catalog WHERE unit=?", (unit,)).fetchone()
