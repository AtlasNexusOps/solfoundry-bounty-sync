from __future__ import annotations

import logging
import sqlite3
from pathlib import Path
from urllib.parse import urlparse

logger = logging.getLogger(__name__)


class SyncState:
    """Thread-safe SQLite-backed sync state with WAL mode for concurrent access."""

    def __init__(self, database_url: str) -> None:
        parsed = urlparse(database_url)
        if parsed.scheme and parsed.scheme != "sqlite":
            raise ValueError("Only sqlite:// database_url is supported by the built-in state backend")
        path = parsed.path if parsed.scheme else database_url
        self.path = Path(path if path != "/" else "./solfoundry_bounty_sync.db")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._init()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.path), check_same_thread=False)
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA foreign_keys=ON")
        conn.execute("PRAGMA busy_timeout=5000")
        return conn

    def _init(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS sync_state (
                  source_id TEXT PRIMARY KEY,
                  payload_hash TEXT NOT NULL,
                  bounty_id TEXT,
                  updated_at TEXT DEFAULT CURRENT_TIMESTAMP
                )
                """
            )
            conn.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_sync_state_updated
                ON sync_state(updated_at)
                """
            )
            conn.commit()

    def seen_same(self, source_id: str, payload_hash: str) -> bool:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT payload_hash FROM sync_state WHERE source_id = ?", (source_id,)
            ).fetchone()
        return bool(row and row[0] == payload_hash)

    def mark(self, source_id: str, payload_hash: str, bounty_id: str | None = None) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO sync_state (source_id, payload_hash, bounty_id)
                VALUES (?, ?, ?)
                ON CONFLICT(source_id) DO UPDATE SET
                  payload_hash = excluded.payload_hash,
                  bounty_id = excluded.bounty_id,
                  updated_at = CURRENT_TIMESTAMP
                """,
                (source_id, payload_hash, bounty_id),
            )
            conn.commit()

    def stats(self) -> dict[str, int]:
        """Return basic stats about the sync state."""
        with self._connect() as conn:
            total = conn.execute("SELECT COUNT(*) FROM sync_state").fetchone()[0]
            with_bounty = conn.execute(
                "SELECT COUNT(*) FROM sync_state WHERE bounty_id IS NOT NULL"
            ).fetchone()[0]
        return {"total_tracked": total, "with_bounty_id": with_bounty}
