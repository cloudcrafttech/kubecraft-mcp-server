"""Serve the bundled UI dist directory if present.

When the Vite build runs (Dockerfile ui-builder stage), it emits to /app/ui/dist.
In dev mode the UI is served by Vite at :5173 with /api/v1/* proxied to this server.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Optional

from fastapi import FastAPI
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles
from starlette.requests import Request

logger = logging.getLogger("kubecraft-mcp.web.static")


def _candidate_dist_dirs() -> list[Path]:
    """Possible locations for the built UI dist."""
    here = Path(__file__).resolve()
    return [
        Path("/app/ui/dist"),                       # Docker production
        here.parents[2] / "ui" / "dist",            # repo-relative dev
        Path.cwd() / "ui" / "dist",                 # cwd fallback
    ]


def _resolve_dist() -> Optional[Path]:
    for cand in _candidate_dist_dirs():
        if cand.is_dir() and (cand / "index.html").is_file():
            return cand
    return None


def mount_ui(app: FastAPI) -> None:
    dist = _resolve_dist()
    if dist is None:
        logger.info("UI dist not found; serving placeholder. (Build with `npm run build` in ui/.)")

        @app.get("/", response_class=HTMLResponse)
        async def root_placeholder():
            return _PLACEHOLDER_HTML

        return

    logger.info("Mounting UI from %s", dist)

    # Serve static assets (JS/CSS/etc.) from /assets
    assets = dist / "assets"
    if assets.is_dir():
        app.mount("/assets", StaticFiles(directory=str(assets)), name="assets")

    index_path = dist / "index.html"

    @app.get("/")
    async def root():
        return FileResponse(str(index_path))

    # SPA fallback — every non-API path returns index.html so React Router works.
    @app.get("/{full_path:path}")
    async def spa_fallback(full_path: str, request: Request):
        if full_path.startswith("api/") or full_path.startswith("assets/"):
            return HTMLResponse(status_code=404, content="Not Found")
        # If the file exists in dist, serve it (favicon, robots.txt, etc.)
        candidate = dist / full_path
        if candidate.is_file():
            return FileResponse(str(candidate))
        return FileResponse(str(index_path))


_PLACEHOLDER_HTML = """<!doctype html>
<html><head><meta charset="utf-8"><title>KubeCraft Web</title>
<style>
  body{font-family:system-ui,-apple-system,sans-serif;background:#0c0f1a;color:#e2e8f0;
       margin:0;padding:48px;display:flex;flex-direction:column;align-items:center;gap:16px}
  h1{color:#50e3c2;margin:0}
  code{background:#18212e;padding:2px 6px;border-radius:4px;color:#fbbf24}
  a{color:#50e3c2}
</style></head>
<body>
  <h1>&#9096; KubeCraft Web</h1>
  <p>The Python API is running, but the UI hasn't been built yet.</p>
  <p>From the repo root: <code>cd ui && npm install && npm run build</code></p>
  <p>Or run the UI in dev mode: <code>cd ui && npm run dev</code> (proxies <code>/api/v1/*</code> here).</p>
  <p>API health: <a href="/api/v1/config">/api/v1/config</a></p>
</body></html>
"""
