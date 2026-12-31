"""SQLite stores for runs, run events, tools and model usage.

Same stdlib-sqlite3 + thread-offload pattern as AuditStore. All statements use
bound parameters. Schema creation is idempotent.
"""

from __future__ import annotations

import asyncio
import json
import sqlite3
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

_SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL DEFAULT '',
    goal TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    result TEXT NOT NULL DEFAULT '',
    error TEXT NOT NULL DEFAULT '',
    stats TEXT NOT NULL DEFAULT '{}'
);
CREATE INDEX IF NOT EXISTS idx_runs_created ON runs (created_at DESC);

CREATE TABLE IF NOT EXISTS run_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id TEXT NOT NULL,
    ts TEXT NOT NULL,
    type TEXT NOT NULL,
    agent TEXT NOT NULL DEFAULT '',
    payload TEXT NOT NULL DEFAULT '{}'
);
CREATE INDEX IF NOT EXISTS idx_run_events_run ON run_events (run_id, id);

CREATE TABLE IF NOT EXISTS tools (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL UNIQUE,
    kind TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    config TEXT NOT NULL DEFAULT '{}',
    requires_approval INTEGER NOT NULL DEFAULT 0,
    enabled INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS model_usage (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts TEXT NOT NULL,
    model TEXT NOT NULL,
    agent TEXT NOT NULL DEFAULT '',
    run_id TEXT NOT NULL DEFAULT '',
    prompt_tokens INTEGER NOT NULL DEFAULT 0,
    completion_tokens INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_usage_ts ON model_usage (ts DESC);
"""


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def _new_id() -> str:
    return uuid4().hex[:12]


class BaseStore:
    def __init__(self, db_path: Path) -> None:
        self._path = db_path
        self._path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as conn:
            conn.executescript(_SCHEMA)

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self._path)
        conn.row_factory = sqlite3.Row
        return conn


class RunStore(BaseStore):
    def _create_sync(self, goal: str, title: str) -> dict:
        run = {
            "id": _new_id(), "title": title or goal[:60], "goal": goal,
            "status": "pending", "created_at": _now(), "updated_at": _now(),
            "result": "", "error": "", "stats": {},
        }
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO runs (id, title, goal, status, created_at, updated_at, result, error, stats) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (run["id"], run["title"], run["goal"], run["status"], run["created_at"],
                 run["updated_at"], run["result"], run["error"], json.dumps(run["stats"])),
            )
        return run

    def _update_sync(self, run_id: str, **fields) -> None:
        allowed = {"status", "result", "error", "title"}
        sets, values = [], []
        for key, value in fields.items():
            if key in allowed:
                sets.append(f"{key} = ?")
                values.append(value)
        if "stats" in fields:
            sets.append("stats = ?")
            values.append(json.dumps(fields["stats"], ensure_ascii=False))
        if not sets:
            return
        sets.append("updated_at = ?")
        values.extend([_now(), run_id])
        with self._connect() as conn:
            conn.execute(f"UPDATE runs SET {', '.join(sets)} WHERE id = ?", values)

    def _get_sync(self, run_id: str) -> dict | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM runs WHERE id = ?", (run_id,)).fetchone()
        if row is None:
            return None
        run = dict(row)
        run["stats"] = json.loads(run["stats"] or "{}")
        return run

    def _list_sync(self, limit: int) -> list[dict]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM runs ORDER BY created_at DESC LIMIT ?", (limit,)
            ).fetchall()
        runs = []
        for row in rows:
            run = dict(row)
            run["stats"] = json.loads(run["stats"] or "{}")
            runs.append(run)
        return runs

    def _add_event_sync(self, run_id: str, type_: str, agent: str, payload: dict) -> int:
        with self._connect() as conn:
            cursor = conn.execute(
                "INSERT INTO run_events (run_id, ts, type, agent, payload) VALUES (?, ?, ?, ?, ?)",
                (run_id, _now(), type_, agent, json.dumps(payload, ensure_ascii=False)),
            )
            return int(cursor.lastrowid or 0)

    def _events_sync(self, run_id: str, after_id: int) -> list[dict]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM run_events WHERE run_id = ? AND id > ? ORDER BY id",
                (run_id, after_id),
            ).fetchall()
        events = []
        for row in rows:
            event = dict(row)
            event["payload"] = json.loads(event["payload"] or "{}")
            events.append(event)
        return events

    async def create(self, goal: str, title: str = "") -> dict:
        return await asyncio.to_thread(self._create_sync, goal, title)

    async def update(self, run_id: str, **fields) -> None:
        await asyncio.to_thread(lambda: self._update_sync(run_id, **fields))

    async def get(self, run_id: str) -> dict | None:
        return await asyncio.to_thread(self._get_sync, run_id)

    async def list(self, limit: int = 50) -> list[dict]:
        return await asyncio.to_thread(self._list_sync, max(1, min(limit, 200)))

    async def add_event(self, run_id: str, type_: str, agent: str = "", payload: dict | None = None) -> int:
        return await asyncio.to_thread(self._add_event_sync, run_id, type_, agent, payload or {})

    async def events(self, run_id: str, after_id: int = 0) -> list[dict]:
        return await asyncio.to_thread(self._events_sync, run_id, after_id)


class ToolStore(BaseStore):
    def _upsert_sync(self, tool: dict) -> dict:
        record = {
            "id": tool.get("id") or _new_id(),
            "name": tool["name"],
            "kind": tool.get("kind", "http"),
            "description": tool.get("description", ""),
            "config": json.dumps(tool.get("config", {}), ensure_ascii=False),
            "requires_approval": int(bool(tool.get("requires_approval", False))),
            "enabled": int(bool(tool.get("enabled", True))),
            "created_at": _now(),
        }
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO tools (id, name, kind, description, config, requires_approval, enabled, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?) "
                "ON CONFLICT(name) DO UPDATE SET kind=excluded.kind, description=excluded.description, "
                "config=excluded.config, requires_approval=excluded.requires_approval, enabled=excluded.enabled",
                (record["id"], record["name"], record["kind"], record["description"],
                 record["config"], record["requires_approval"], record["enabled"], record["created_at"]),
            )
        return self._get_by_name_sync(record["name"]) or record

    def _get_by_name_sync(self, name: str) -> dict | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM tools WHERE name = ?", (name,)).fetchone()
        return self._decode(row) if row else None

    def _list_sync(self) -> list[dict]:
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM tools ORDER BY name").fetchall()
        return [self._decode(row) for row in rows]

    def _delete_sync(self, name: str) -> bool:
        with self._connect() as conn:
            cursor = conn.execute("DELETE FROM tools WHERE name = ?", (name,))
            return cursor.rowcount > 0

    @staticmethod
    def _decode(row: sqlite3.Row) -> dict:
        tool = dict(row)
        tool["config"] = json.loads(tool["config"] or "{}")
        tool["requires_approval"] = bool(tool["requires_approval"])
        tool["enabled"] = bool(tool["enabled"])
        return tool

    async def upsert(self, tool: dict) -> dict:
        return await asyncio.to_thread(self._upsert_sync, tool)

    async def get(self, name: str) -> dict | None:
        return await asyncio.to_thread(self._get_by_name_sync, name)

    async def list(self) -> list[dict]:
        return await asyncio.to_thread(self._list_sync)

    async def delete(self, name: str) -> bool:
        return await asyncio.to_thread(self._delete_sync, name)


class UsageStore(BaseStore):
    def _record_sync(self, model: str, agent: str, run_id: str, prompt: int, completion: int) -> None:
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO model_usage (ts, model, agent, run_id, prompt_tokens, completion_tokens) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (_now(), model, agent, run_id, prompt, completion),
            )

    def _summary_sync(self) -> dict:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT COALESCE(SUM(prompt_tokens),0) AS prompt, "
                "COALESCE(SUM(completion_tokens),0) AS completion, COUNT(*) AS calls FROM model_usage"
            ).fetchone()
            by_model = conn.execute(
                "SELECT model, SUM(prompt_tokens + completion_tokens) AS tokens, COUNT(*) AS calls "
                "FROM model_usage GROUP BY model ORDER BY tokens DESC"
            ).fetchall()
        return {
            "calls": row["calls"],
            "prompt_tokens": row["prompt"],
            "completion_tokens": row["completion"],
            "total_tokens": row["prompt"] + row["completion"],
            "by_model": [dict(r) for r in by_model],
        }

    async def record(self, model: str, agent: str = "", run_id: str = "",
                     prompt_tokens: int = 0, completion_tokens: int = 0) -> None:
        await asyncio.to_thread(self._record_sync, model, agent, run_id, prompt_tokens, completion_tokens)

    async def summary(self) -> dict:
        return await asyncio.to_thread(self._summary_sync)