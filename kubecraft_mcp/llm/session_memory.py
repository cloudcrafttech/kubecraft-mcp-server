"""Phase 3.3 — session memory store.

Lightweight SQLite-backed fact store keyed by session id. Captures named
facts the agent surfaces during a session (e.g. ``cluster_name``,
``last_failing_pod``) and replays relevant ones into future turns.

This is the storage + retrieval primitive — *what* to remember on each turn
is a design decision left to the agent loop / prompt, not enforced here.
The default ``KUBECRAFT_MEMORY_DB`` lives at ``~/.kubecraft/session_memory.db``;
honors the locked "no SaaS lock-in" constraint.

Activation: enabled implicitly when used. The store is also opt-out via
``KUBECRAFT_SESSION_MEMORY=0`` (turns ``remember``/``recall``/``recall_relevant``
into no-ops without changing call sites).

Spec: docs/specs/2026-05-08-mcp-cost-optimization-design.md §7
"""

from __future__ import annotations

import logging
import math
import os
import re
import sqlite3
import threading
import time
from pathlib import Path
from typing import Optional

logger = logging.getLogger("kubecraft-mcp.llm.session_memory")

_DEFAULT_DB = str(Path.home() / ".kubecraft" / "session_memory.db")
_lock = threading.Lock()
_initialized = False


def _enabled() -> bool:
    return os.environ.get("KUBECRAFT_SESSION_MEMORY", "1").strip().lower() not in (
        "0", "false", "no", "off",
    )


def _db_path() -> str:
    return os.environ.get("KUBECRAFT_MEMORY_DB", "").strip() or _DEFAULT_DB


def _connect() -> sqlite3.Connection:
    path = _db_path()
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, isolation_level=None, timeout=5.0)
    conn.execute("PRAGMA journal_mode=WAL")
    return conn


def _ensure_schema() -> None:
    global _initialized
    if _initialized:
        return
    with _lock:
        if _initialized:
            return
        try:
            conn = _connect()
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS session_facts (
                    session_id TEXT NOT NULL,
                    key        TEXT NOT NULL,
                    value      TEXT NOT NULL,
                    updated_at REAL NOT NULL,
                    PRIMARY KEY (session_id, key)
                )
                """
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_facts_session "
                "ON session_facts(session_id, updated_at DESC)"
            )
            conn.close()
            _initialized = True
        except Exception:
            logger.debug("session memory schema init failed", exc_info=True)


def remember(session_id: str, key: str, value: str) -> None:
    """Persist a fact under ``(session_id, key)``. Overwrites prior value."""
    if not _enabled() or not session_id or not key:
        return
    _ensure_schema()
    try:
        conn = _connect()
        conn.execute(
            "INSERT INTO session_facts(session_id, key, value, updated_at) "
            "VALUES (?, ?, ?, ?) "
            "ON CONFLICT(session_id, key) DO UPDATE SET "
            "value=excluded.value, updated_at=excluded.updated_at",
            (session_id, key, value, time.time()),
        )
        conn.close()
    except Exception:
        logger.debug("session memory write failed", exc_info=True)


def recall(session_id: str, key: str) -> Optional[str]:
    """Return the stored value for ``(session_id, key)`` or None if absent."""
    if not _enabled() or not session_id or not key:
        return None
    _ensure_schema()
    try:
        conn = _connect()
        row = conn.execute(
            "SELECT value FROM session_facts WHERE session_id=? AND key=?",
            (session_id, key),
        ).fetchone()
        conn.close()
        return row[0] if row else None
    except Exception:
        logger.debug("session memory read failed", exc_info=True)
        return None


def recall_all(session_id: str, limit: int = 50) -> list[tuple[str, str]]:
    """Return all (key, value) facts for a session, most recent first."""
    if not _enabled() or not session_id:
        return []
    _ensure_schema()
    try:
        conn = _connect()
        rows = conn.execute(
            "SELECT key, value FROM session_facts WHERE session_id=? "
            "ORDER BY updated_at DESC LIMIT ?",
            (session_id, limit),
        ).fetchall()
        conn.close()
        return [(k, v) for k, v in rows]
    except Exception:
        logger.debug("session memory list failed", exc_info=True)
        return []


_TOKEN_RE = re.compile(r"[a-z0-9]+")


def _tokens(text: str) -> set[str]:
    return set(_TOKEN_RE.findall((text or "").lower()))


def recall_relevant(
    session_id: str,
    query: str,
    limit: int = 5,
) -> list[tuple[str, str]]:
    """Return up to ``limit`` facts most lexically relevant to ``query``.

    Lightweight scoring — token overlap weighted by inverse fact frequency.
    Matches Phase 2's "no embedding model dep" approach. For richer recall,
    swap this body to call out to an embedding service; the API is stable.
    """
    facts = recall_all(session_id, limit=200)
    if not facts:
        return []
    qt = _tokens(query)
    if not qt:
        return facts[:limit]

    # Compute a simple TF * IDF-like score over the fact corpus.
    df: dict[str, int] = {}
    fact_tokens: list[set[str]] = []
    for _, value in facts:
        toks = _tokens(value)
        fact_tokens.append(toks)
        for t in toks:
            df[t] = df.get(t, 0) + 1
    n = max(1, len(facts))
    idf = {t: math.log((n + 1) / (c + 1)) + 1.0 for t, c in df.items()}

    scored: list[tuple[float, tuple[str, str]]] = []
    for (kv, toks) in zip(facts, fact_tokens):
        s = sum(idf.get(t, 0.0) for t in (qt & toks))
        if s > 0:
            scored.append((s, kv))
    scored.sort(key=lambda x: -x[0])
    return [kv for _, kv in scored[:limit]]


def forget_session(session_id: str) -> int:
    """Delete all facts for a session. Returns row count deleted."""
    if not session_id:
        return 0
    _ensure_schema()
    try:
        conn = _connect()
        cur = conn.execute(
            "DELETE FROM session_facts WHERE session_id=?", (session_id,)
        )
        conn.close()
        return cur.rowcount or 0
    except Exception:
        logger.debug("session memory delete failed", exc_info=True)
        return 0
