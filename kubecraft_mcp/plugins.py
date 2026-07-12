"""Entry-point discovery for KubeCraft tool plugins.

Any installed distribution advertising an entry point in the
``kubecraft_mcp.plugins`` group provides a ``register(registry)`` callable that
adds tools to the shared registry. When kubecraft-mcp-pro is installed its tools
appear automatically; when it is absent the server is a clean Free build.
"""
from __future__ import annotations

import logging
from importlib.metadata import entry_points

from kubecraft_mcp import registry as _registry

logger = logging.getLogger("kubecraft-mcp.plugins")

PLUGIN_GROUP = "kubecraft_mcp.plugins"


def _iter_entry_points():
    return list(entry_points(group=PLUGIN_GROUP))


def load_plugins(registry_module=_registry) -> list[str]:
    loaded: list[str] = []
    for ep in _iter_entry_points():
        try:
            register = ep.load()
            register(registry_module)
            loaded.append(ep.name)
            logger.info("Loaded KubeCraft plugin: %s", ep.name)
        except Exception:
            logger.exception("Failed to load KubeCraft plugin: %s", getattr(ep, "name", "?"))
    return loaded
