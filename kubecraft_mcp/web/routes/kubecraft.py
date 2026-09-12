"""KubeCraft-specific endpoints: contexts, license, tool inventory."""

from __future__ import annotations

import logging

import anyio
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from kubecraft_mcp import licensing, registry
from kubecraft_mcp.web.tool_runner import list_available_tools

logger = logging.getLogger("kubecraft-mcp.web.kubecraft")

router = APIRouter()


@router.get("/api/v1/contexts")
async def list_contexts() -> dict:
    """List kubeconfig contexts (multi-cluster)."""
    from kubecraft_mcp.k8s.client import get_client

    def _list():
        return get_client().list_contexts()

    try:
        contexts = await anyio.to_thread.run_sync(_list)
        return {"contexts": contexts}
    except Exception as exc:
        logger.exception("Failed to list contexts")
        return {"contexts": [], "error": str(exc)}


class SwitchContextIn(BaseModel):
    context: str


@router.post("/api/v1/contexts/switch")
async def switch_context(payload: SwitchContextIn) -> dict:
    from kubecraft_mcp.k8s.client import get_client

    def _switch():
        get_client().switch_context(payload.context)
        return get_client().list_contexts()

    try:
        contexts = await anyio.to_thread.run_sync(_switch)
        return {"ok": True, "contexts": contexts}
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.get("/api/v1/license")
async def get_license() -> dict:
    """License status for the header badge — the same license the Pro gate enforces."""
    from kubecraft_mcp import server  # lazy: keeps `import kubecraft_mcp.web` light

    try:
        info = await anyio.to_thread.run_sync(server.current_license)
        return {
            "valid": info.valid,
            "status": info.status_text(),
            "tier": getattr(info, "license_type", "trial"),
            "email": getattr(info, "email", None),
            "daysRemaining": getattr(info, "days_remaining", None),
            "hardwareMatch": getattr(info, "hardware_match", True),
            "message": getattr(info, "message", None) or "",
        }
    except Exception as exc:
        return {"valid": False, "status": f"error: {exc}", "tier": "unknown"}


class RegisterLicenseIn(BaseModel):
    email: str
    licenseKey: str | None = None


@router.post("/api/v1/license/register")
async def register_license(payload: RegisterLicenseIn) -> dict:
    from kubecraft_mcp import server  # lazy: keeps `import kubecraft_mcp.web` light

    def _register() -> str:
        msg = licensing.register_license(
            email=payload.email,
            license_key=payload.licenseKey,
        )
        server.refresh_license()  # the Pro gate picks up the new license immediately
        return msg

    try:
        msg = await anyio.to_thread.run_sync(_register)
        return {"ok": True, "message": msg}
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.get("/api/v1/tools")
async def list_tools() -> dict:
    """Inventory of every registered tool (Free + plugins) with its tier — used by
    the Settings page and capabilities probe."""
    tools = list_available_tools()

    return {
        "tools": [
            {
                "name": t.name,
                "title": getattr(t, "title", "") or t.name,
                "description": getattr(t, "description", "") or "",
                "tier": registry.get_spec(t.name).tier,
            }
            for t in tools
        ],
        "count": len(tools),
    }
