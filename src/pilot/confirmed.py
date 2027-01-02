"""The read-only SQLite boundary for the desk snapshot."""

from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from pathlib import Path

# Preserve the original imports used by the shadow pilot.
from src.pilot.mandate import build as build, cents as cents


def snapshot(path: Path, deal_id: str) -> dict:
    """Never open DeskStore, which can migrate or create a database."""
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        # Outcome and snapshot publication are separate writes. Check both in one
        # read transaction, including older snapshots lacking a terminal flag.
        db.execute("BEGIN")
        if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='hazard_outcomes'").fetchone():
            if db.execute(
                "SELECT 1 FROM hazard_outcomes WHERE deal_id=? AND outcome='agreed' LIMIT 1", (deal_id,)
            ).fetchone():
                raise ValueError("Order already agreed")
        row = db.execute("SELECT payload_json FROM snapshots WHERE deal_id=?", (deal_id,)).fetchone()
    if row is None:
        raise ValueError("Missing snapshot")
    return json.loads(row[0])
