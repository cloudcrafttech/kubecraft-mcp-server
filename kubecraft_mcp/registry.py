"""In-process tool registry — the open-core plugin seam.

Free tools register here at import time; installed plugins (e.g.
kubecraft-mcp-pro) register additional tools via the ``kubecraft_mcp.plugins``
entry-point group. ``server.py`` dispatches every call through this registry, so
a Free-only install exposes exactly the Free tool set and a Pro install exposes
the full set — with no change to the server.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable

from mcp import types

# Handler return contract, keyed by ToolSpec.kind:
#   "text"          -> str
#   "image"         -> tuple[str, str]  (summary, png_base64)
#   "html_resource" -> tuple[str, str]  (summary, html)
Handler = Callable[[dict], Any]


@dataclass(frozen=True)
class ToolSpec:
    tool: types.Tool
    handler: Handler
    tier: str = "free"      # "free" | "pro"
    kind: str = "text"      # "text" | "image" | "html_resource"


_REGISTRY: dict[str, ToolSpec] = {}


def register_tool(spec: ToolSpec) -> None:
    name = spec.tool.name
    if name in _REGISTRY:
        raise ValueError(f"Tool already registered: {name}")
    _REGISTRY[name] = spec


def all_tools() -> list[types.Tool]:
    return [spec.tool for spec in _REGISTRY.values()]


def get_spec(name: str) -> ToolSpec | None:
    return _REGISTRY.get(name)


def get_handler(name: str) -> Handler | None:
    spec = _REGISTRY.get(name)
    return spec.handler if spec else None


def names() -> list[str]:
    return list(_REGISTRY)


def clear() -> None:
    """Reset the registry (test helper)."""
    _REGISTRY.clear()
