"""GET /api/v1/audit — recent tool invocations across all sessions."""

from __future__ import annotations

from fastapi import APIRouter

from kubecraft_mcp.web.storage import get_storage

router = APIRouter()


@router.get("/api/v1/audit")
async def list_audit(limit: int = 200) -> dict:
    storage = get_storage()
    await storage.init()
    events = await storage.list_audit(limit=limit)
    return {"events": events}
