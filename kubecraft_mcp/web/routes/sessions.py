"""Session CRUD: list, get with messages, delete."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException

from kubecraft_mcp.web.storage import get_storage

router = APIRouter()


@router.get("/api/v1/sessions")
async def list_sessions(limit: int = 50) -> dict:
    storage = get_storage()
    await storage.init()
    sessions = await storage.list_sessions(limit=limit)
    return {"sessions": sessions}


@router.get("/api/v1/sessions/{session_id}")
async def get_session(session_id: str) -> dict:
    storage = get_storage()
    await storage.init()
    session = await storage.get_session(session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")
    messages = await storage.list_messages(session_id)
    return {"session": session, "messages": messages}


@router.delete("/api/v1/sessions/{session_id}")
async def delete_session(session_id: str) -> dict:
    storage = get_storage()
    await storage.init()
    await storage.delete_session(session_id)
    return {"ok": True}
