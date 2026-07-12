"""GET /api/v1/config — instance metadata for the header badges."""

from __future__ import annotations

import os

from fastapi import APIRouter

from kubecraft_mcp.llm import get_provider, list_supported_providers

router = APIRouter()


@router.get("/api/v1/config")
async def get_config() -> dict:
    provider = None
    provider_name = os.environ.get("KUBECRAFT_LLM_PROVIDER", "anthropic")
    provider_configured = False
    provider_model = None
    try:
        p = get_provider()
        provider_name = p.config.name
        provider_configured = p.config.is_configured()
        provider_model = p.config.model
        provider = p.display_name()
    except Exception:
        pass

    # Derive the live tool count from the registered TOOLS list so UI badges
    # and starter copy stay accurate as we add/remove tools. Lazy import to
    # avoid pulling the full server module at web import time.
    try:
        from kubecraft_mcp.server import TOOLS as _TOOLS
        tool_count = len(_TOOLS)
    except Exception:
        tool_count = 0

    return {
        "instanceName": os.environ.get("KUBECRAFT_INSTANCE_NAME") or None,
        "llmProvider": provider_name,
        "llmProviderDisplay": provider,
        "llmModel": provider_model,
        "providerConfigured": provider_configured,
        "supportedProviders": list_supported_providers(),
        "toolCount": tool_count,
        "version": "0.1.0",
    }
