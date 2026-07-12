"""Entry-point dispatcher: choose between MCP stdio server and FastAPI web UI.

Usage:
    python -m kubecraft_mcp                  # → stdio (MCP, default)
    python -m kubecraft_mcp --http           # → web UI on :8080
    KUBECRAFT_MODE=http python -m kubecraft_mcp

The default is `stdio` so existing `docker run -i` MCP integrations keep working.
"""

from __future__ import annotations

import os
import sys


def main() -> None:
    mode = os.environ.get("KUBECRAFT_MODE", "stdio").lower()
    if "--http" in sys.argv or "--web" in sys.argv:
        mode = "http"
    elif "--stdio" in sys.argv:
        mode = "stdio"

    if mode == "http":
        from kubecraft_mcp.web.app import main as web_main
        web_main()
    else:
        from kubecraft_mcp.server import main as stdio_main
        stdio_main()


if __name__ == "__main__":
    main()
