"""SQLite-backed storage for chat sessions, audit log, and saved questions.

Lives under ~/.kubecraft/web.sqlite (or KUBECRAFT_OUTPUT_DIR/web.sqlite when set).
Schema is intentionally simple: sessions, messages, audit_events, saved_questions.
"""

from __future__ import annotations

import json
import logging
import os
import time
from pathlib import Path
from typing import Any, Optional

import aiosqlite

logger = logging.getLogger("kubecraft-mcp.web.storage")

_SCHEMA = """
CREATE TABLE IF NOT EXISTS sessions (
    id TEXT PRIMARY KEY,
    title TEXT,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL,
    scope_json TEXT
);

CREATE TABLE IF NOT EXISTS messages (
    id TEXT PRIMARY KEY,
    session_id TEXT NOT NULL,
    role TEXT NOT NULL,                  -- user | assistant
    content TEXT NOT NULL,
    tool_invocations_json TEXT,          -- list of {id,name,arguments,status,output_text,...}
    created_at REAL NOT NULL,
    FOREIGN KEY (session_id) REFERENCES sessions(id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_messages_session ON messages(session_id);

CREATE TABLE IF NOT EXISTS audit_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id TEXT,
    tool_name TEXT NOT NULL,
    arguments_json TEXT,
    duration_ms REAL,
    error INTEGER NOT NULL DEFAULT 0,
    error_message TEXT,
    created_at REAL NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_audit_created ON audit_events(created_at DESC);

CREATE TABLE IF NOT EXISTS saved_questions (
    id TEXT PRIMARY KEY,
    text TEXT NOT NULL,
    description TEXT,
    created_at REAL NOT NULL
);
"""


def _resolve_db_path() -> Path:
    base = os.environ.get("KUBECRAFT_OUTPUT_DIR")
    if base and os.path.isdir(base) and os.access(base, os.W_OK):
        return Path(base) / "web.sqlite"
    home = Path.home() / ".kubecraft"
    home.mkdir(parents=True, exist_ok=True)
    return home / "web.sqlite"


class Storage:
    """Thin async wrapper around aiosqlite with KubeCraft-specific operations."""

    def __init__(self, path: Optional[Path] = None):
        self.path = path or _resolve_db_path()
        self._inited = False

    async def init(self) -> None:
        if self._inited:
            return
        async with aiosqlite.connect(self.path) as db:
            await db.executescript(_SCHEMA)
            await db.commit()
        self._inited = True
        logger.info("Storage initialized at %s", self.path)

    # ── Sessions ──────────────────────────────────────────────────────
    async def create_session(self, session_id: str, title: str = "New chat",
                             scope: Optional[dict] = None) -> None:
        now = time.time()
        async with aiosqlite.connect(self.path) as db:
            await db.execute(
                "INSERT OR IGNORE INTO sessions (id, title, created_at, updated_at, scope_json) "
                "VALUES (?, ?, ?, ?, ?)",
                (session_id, title, now, now, json.dumps(scope) if scope else None),
            )
            await db.commit()

    async def update_session(self, session_id: str, *, title: Optional[str] = None) -> None:
        now = time.time()
        async with aiosqlite.connect(self.path) as db:
            if title is not None:
                await db.execute(
                    "UPDATE sessions SET title = ?, updated_at = ? WHERE id = ?",
                    (title, now, session_id),
                )
            else:
                await db.execute(
                    "UPDATE sessions SET updated_at = ? WHERE id = ?",
                    (now, session_id),
                )
            await db.commit()

    async def list_sessions(self, limit: int = 50) -> list[dict]:
        async with aiosqlite.connect(self.path) as db:
            db.row_factory = aiosqlite.Row
            cursor = await db.execute(
                "SELECT id, title, created_at, updated_at, scope_json "
                "FROM sessions ORDER BY updated_at DESC LIMIT ?",
                (limit,),
            )
            rows = await cursor.fetchall()
            return [
                {
                    "id": r["id"],
                    "title": r["title"],
                    "createdAt": r["created_at"],
                    "updatedAt": r["updated_at"],
                    "scope": json.loads(r["scope_json"]) if r["scope_json"] else None,
                }
                for r in rows
            ]

    async def get_session(self, session_id: str) -> Optional[dict]:
        async with aiosqlite.connect(self.path) as db:
            db.row_factory = aiosqlite.Row
            cursor = await db.execute(
                "SELECT id, title, created_at, updated_at, scope_json "
                "FROM sessions WHERE id = ?", (session_id,),
            )
            row = await cursor.fetchone()
            if not row:
                return None
            return {
                "id": row["id"],
                "title": row["title"],
                "createdAt": row["created_at"],
                "updatedAt": row["updated_at"],
                "scope": json.loads(row["scope_json"]) if row["scope_json"] else None,
            }

    async def delete_session(self, session_id: str) -> None:
        async with aiosqlite.connect(self.path) as db:
            await db.execute("DELETE FROM messages WHERE session_id = ?", (session_id,))
            await db.execute("DELETE FROM sessions WHERE id = ?", (session_id,))
            await db.commit()

    # ── Messages ──────────────────────────────────────────────────────
    async def add_message(
        self,
        message_id: str,
        session_id: str,
        role: str,
        content: str,
        tool_invocations: Optional[list[dict]] = None,
    ) -> None:
        now = time.time()
        async with aiosqlite.connect(self.path) as db:
            await db.execute(
                "INSERT INTO messages (id, session_id, role, content, tool_invocations_json, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (
                    message_id,
                    session_id,
                    role,
                    content,
                    json.dumps(tool_invocations) if tool_invocations else None,
                    now,
                ),
            )
            await db.execute(
                "UPDATE sessions SET updated_at = ? WHERE id = ?",
                (now, session_id),
            )
            await db.commit()

    async def list_messages(self, session_id: str) -> list[dict]:
        async with aiosqlite.connect(self.path) as db:
            db.row_factory = aiosqlite.Row
            cursor = await db.execute(
                "SELECT id, role, content, tool_invocations_json, created_at "
                "FROM messages WHERE session_id = ? ORDER BY created_at ASC",
                (session_id,),
            )
            rows = await cursor.fetchall()
            return [
                {
                    "id": r["id"],
                    "role": r["role"],
                    "content": r["content"],
                    "toolInvocations": json.loads(r["tool_invocations_json"])
                        if r["tool_invocations_json"] else [],
                    "createdAt": r["created_at"],
                }
                for r in rows
            ]

    # ── Audit ─────────────────────────────────────────────────────────
    async def add_audit(
        self,
        tool_name: str,
        arguments: dict,
        duration_ms: float,
        error: bool,
        error_message: Optional[str] = None,
        session_id: Optional[str] = None,
    ) -> None:
        async with aiosqlite.connect(self.path) as db:
            await db.execute(
                "INSERT INTO audit_events "
                "(session_id, tool_name, arguments_json, duration_ms, error, error_message, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    session_id,
                    tool_name,
                    json.dumps(arguments) if arguments else None,
                    duration_ms,
                    1 if error else 0,
                    error_message,
                    time.time(),
                ),
            )
            await db.commit()

    async def list_audit(self, limit: int = 200) -> list[dict]:
        async with aiosqlite.connect(self.path) as db:
            db.row_factory = aiosqlite.Row
            cursor = await db.execute(
                "SELECT id, session_id, tool_name, arguments_json, duration_ms, error, error_message, created_at "
                "FROM audit_events ORDER BY created_at DESC LIMIT ?",
                (limit,),
            )
            rows = await cursor.fetchall()
            return [
                {
                    "id": r["id"],
                    "sessionId": r["session_id"],
                    "toolName": r["tool_name"],
                    "arguments": json.loads(r["arguments_json"]) if r["arguments_json"] else {},
                    "durationMs": r["duration_ms"],
                    "error": bool(r["error"]),
                    "errorMessage": r["error_message"],
                    "createdAt": r["created_at"],
                }
                for r in rows
            ]

    # ── Saved questions ───────────────────────────────────────────────
    async def add_saved(self, sid: str, text: str, description: str = "") -> None:
        async with aiosqlite.connect(self.path) as db:
            await db.execute(
                "INSERT OR REPLACE INTO saved_questions (id, text, description, created_at) "
                "VALUES (?, ?, ?, ?)",
                (sid, text, description, time.time()),
            )
            await db.commit()

    async def list_saved(self) -> list[dict]:
        async with aiosqlite.connect(self.path) as db:
            db.row_factory = aiosqlite.Row
            cursor = await db.execute(
                "SELECT id, text, description, created_at "
                "FROM saved_questions ORDER BY created_at DESC",
            )
            rows = await cursor.fetchall()
            return [
                {
                    "id": r["id"],
                    "text": r["text"],
                    "description": r["description"] or "",
                    "createdAt": r["created_at"],
                }
                for r in rows
            ]

    async def delete_saved(self, sid: str) -> None:
        async with aiosqlite.connect(self.path) as db:
            await db.execute("DELETE FROM saved_questions WHERE id = ?", (sid,))
            await db.commit()


_storage_singleton: Optional[Storage] = None


def get_storage() -> Storage:
    global _storage_singleton
    if _storage_singleton is None:
        _storage_singleton = Storage()
    return _storage_singleton
