"""GET /api/v1/templates — built-in template library and category metadata."""

from __future__ import annotations

from fastapi import APIRouter

from kubecraft_mcp.web.templates_data import (
    CATEGORIES,
    all_templates,
    category_counts,
)

router = APIRouter()


@router.get("/api/v1/templates")
async def list_templates() -> dict:
    """Return every template + category metadata + per-category counts."""
    return {
        "templates": all_templates(),
        "categories": CATEGORIES,
        "counts": category_counts(),
    }
