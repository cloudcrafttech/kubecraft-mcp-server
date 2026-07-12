"""Saved questions / playbooks CRUD."""

from __future__ import annotations

import uuid

from fastapi import APIRouter
from pydantic import BaseModel

from kubecraft_mcp.web.storage import get_storage

router = APIRouter()


class SavedQuestionIn(BaseModel):
    text: str
    description: str = ""


@router.get("/api/v1/saved")
async def list_saved() -> dict:
    storage = get_storage()
    await storage.init()
    items = await storage.list_saved()
    return {"items": items}


@router.post("/api/v1/saved")
async def add_saved(payload: SavedQuestionIn) -> dict:
    storage = get_storage()
    await storage.init()
    sid = str(uuid.uuid4())
    await storage.add_saved(sid, payload.text, payload.description)
    return {"id": sid}


@router.delete("/api/v1/saved/{sid}")
async def delete_saved(sid: str) -> dict:
    storage = get_storage()
    await storage.init()
    await storage.delete_saved(sid)
    return {"ok": True}


@router.get("/api/v1/suggested-questions")
async def suggested_questions() -> dict:
    """Built-in starter prompts for the empty Chat page."""
    return {
        "suggestions": [
            {
                "id": "cluster-overview",
                "icon": "Layers",
                "text": "Give me a full overview of this cluster — version, nodes, namespaces, key health signals.",
                "hint": "Cluster orientation",
            },
            {
                "id": "render-topology",
                "icon": "Network",
                "text": "Render the cluster topology as a 3D interactive visualization.",
                "hint": "Visual exploration",
            },
            {
                "id": "health-score",
                "icon": "TrendingUp",
                "text": "Compute the cluster health score and break down what's pulling it down.",
                "hint": "Quick health check",
            },
            {
                "id": "security-posture",
                "icon": "ShieldAlert",
                "text": "Audit security posture: PSS labels, risky RBAC, secret hygiene, image vulnerabilities.",
                "hint": "Pre-audit checklist",
            },
            {
                "id": "deprecation-scan",
                "icon": "Flame",
                "text": "Scan for deprecated APIs and tell me what to migrate before the next upgrade.",
                "hint": "Upgrade prep",
            },
            {
                "id": "unused-resources",
                "icon": "Search",
                "text": "Find unused resources I could clean up — orphaned configs, stale jobs, unbound PVCs.",
                "hint": "FinOps hygiene",
            },
            {
                "id": "service-mesh",
                "icon": "GitBranch",
                "text": "Detect any installed service mesh and show sidecar coverage.",
                "hint": "Mesh observability",
            },
            {
                "id": "network-reachability",
                "icon": "KeyRound",
                "text": "Analyze NetworkPolicy posture across all namespaces — which are fully open?",
                "hint": "Zero-trust review",
            },
        ],
    }
