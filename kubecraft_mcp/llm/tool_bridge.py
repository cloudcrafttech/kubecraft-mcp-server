"""Translate the MCP tool surface into provider-specific tool_use formats.

Both Anthropic and OpenAI accept JSON-Schema-shaped tool definitions that map
1:1 to the `inputSchema` already on every kubecraft Tool. We just rename
fields per provider:
  - Anthropic: { name, description, input_schema }
  - OpenAI:    { type: "function", function: { name, description, parameters } }

When the provider has a tool-count cap (OpenAI = 128), `select_tools` filters
the surface down using the user's prompt + a category map. See `tool_selector.py`.

Phase 2 dynamic tool loading (RAG-MCP) — opt-in via ``KUBECRAFT_DYNAMIC_TOOLS=K``.
When set, the tool surface is reduced to top-K via TF-IDF + category match,
including for Anthropic which otherwise has no cap. Default unset = full surface.
"""

from __future__ import annotations

import logging
import os
from typing import Any, Optional

from .tool_selector import apply_tool_mode_filter, select_tools, select_tools_dynamic

logger = logging.getLogger("kubecraft-mcp.llm.tool_bridge")


def _dynamic_top_k() -> Optional[int]:
    """Read ``KUBECRAFT_DYNAMIC_TOOLS``. Returns None when disabled (no subset)
    or a positive int K when dynamic loading is enabled."""
    raw = os.environ.get("KUBECRAFT_DYNAMIC_TOOLS", "").strip()
    if not raw:
        return None
    try:
        k = int(raw)
        return k if k > 0 else None
    except ValueError:
        return None


def _maybe_dynamic_subset(tools: list[Any], user_prompt: Optional[str]) -> list[Any]:
    """Apply Phase 2 filters in order: tool-mode profile (narrows the universe),
    then dynamic top-K ranking (orders within the narrower universe). Either,
    both, or neither may be active depending on env vars."""
    candidates = apply_tool_mode_filter(tools)
    if len(candidates) != len(tools):
        logger.info("Tool-mode profile narrowed %d → %d tools", len(tools), len(candidates))
    k = _dynamic_top_k()
    if k is None:
        return candidates
    subset = select_tools_dynamic(candidates, user_prompt, k)
    logger.info(
        "Dynamic tool loading: %d/%d tools selected (K=%d)",
        len(subset), len(candidates), k,
    )
    return subset


def mcp_tools_to_anthropic(
    tools: list[Any],
    user_prompt: Optional[str] = None,
) -> list[dict]:
    """Convert mcp.types.Tool list to Anthropic tool_use definitions.

    Anthropic has no provider cap, but Phase 2 dynamic loading can still
    subset the surface when ``KUBECRAFT_DYNAMIC_TOOLS`` is set.
    """
    candidates = _maybe_dynamic_subset(tools, user_prompt)
    chosen = select_tools(candidates, provider="anthropic", user_prompt=user_prompt)
    out: list[dict] = []
    for t in chosen:
        schema = _coerce_schema(getattr(t, "inputSchema", None))
        out.append({
            "name": t.name,
            "description": getattr(t, "description", "") or "",
            "input_schema": schema,
        })
    return out


def mcp_tools_to_openai(
    tools: list[Any],
    user_prompt: Optional[str] = None,
    provider: str = "openai",
) -> list[dict]:
    """Convert mcp.types.Tool list to OpenAI function-calling tool defs.

    `provider` is `openai` or `azure-openai` — both share the 128-tool cap.
    Dynamic loading layers above the existing 128-cap selector.
    """
    candidates = _maybe_dynamic_subset(tools, user_prompt)
    chosen = select_tools(candidates, provider=provider, user_prompt=user_prompt)
    out: list[dict] = []
    for t in chosen:
        schema = _coerce_schema(getattr(t, "inputSchema", None))
        out.append({
            "type": "function",
            "function": {
                "name": t.name,
                "description": getattr(t, "description", "") or "",
                "parameters": schema,
            },
        })
    return out


def _coerce_schema(schema: Any) -> dict:
    """Ensure the schema is a dict with at least {type: object, properties: {}}.

    The MCP SDK's Tool.inputSchema may already be a plain dict; normalize so
    providers don't reject empty schemas.
    """
    if schema is None:
        return {"type": "object", "properties": {}}
    if isinstance(schema, dict):
        s = dict(schema)
    else:
        try:
            s = schema.model_dump() if hasattr(schema, "model_dump") else dict(schema)
        except Exception:
            return {"type": "object", "properties": {}}
    s.setdefault("type", "object")
    s.setdefault("properties", {})
    return s
