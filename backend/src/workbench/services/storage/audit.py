"""SQLite audit store for control-plane actions.

Uses the stdlib sqlite3 driver offloaded to threads; no extra dependency.
The run/audit schema grows in later phases; this table is append-only.
"""

import asyncio
import json
import sqlite3
from datetime import UTC, datetime
from pathlib import Path

_SCHEMA = """
CREATE TABLE IF NOT EXISTS audit_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts TEXT NOT NULL,
    action TEXT NOT NULL,
    target TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL,
    detail TEXT NOT NULL DEFAULT '{}'
);
CREATE INDEX IF NOT EXISTS idx_audit_ts ON audit_events (ts DESC);
"""


class AuditStore:
    def __init__(self, db_path: Path) -> None:
        self._path = db_path
        self._path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as conn:
            conn.executescript(_SCHEMA)

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self._path)
        conn.row_factory = sqlite3.Row
        return conn

    def _record_sync(self, action: str, target: str, status: str, detail: dict) -> None:
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO audit_events (ts, action, target, status, detail) VALUES (?, ?, ?, ?, ?)",
                (
                    datetime.now(UTC).isoformat(timespec="seconds"),
                    action,
                    target,
                    status,
                    json.dumps(detail, ensure_ascii=False),
                ),
            )

    def _recent_sync(self, limit: int) -> list[dict]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT id, ts, action, target, status, detail FROM audit_events "
                "ORDER BY id DESC LIMIT ?",
                (limit,),
            ).fetchall()
        events = []
        for row in rows:
            item = dict(row)
            try:
                item["detail"] = json.loads(item["detail"])
            except ValueError:
                item["detail"] = {}
            events.append(item)
        return events

    async def record(self, action: str, target: str, status: str, detail: dict | None = None) -> None:
        await asyncio.to_thread(self._record_sync, action, target, status, detail or {})

    async def recent(self, limit: int = 50) -> list[dict]:
        return await asyncio.to_thread(self._recent_sync, max(1, min(limit, 200)))