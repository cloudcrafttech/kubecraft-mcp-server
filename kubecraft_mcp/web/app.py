"""FastAPI app factory + uvicorn entry point for the KubeCraft web UI server."""

from __future__ import annotations

import logging
import os

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from kubecraft_mcp.web.routes import audit, chat, config, files, kubecraft, saved, sessions, templates
from kubecraft_mcp.web.static import mount_ui
from kubecraft_mcp.web.storage import get_storage

logger = logging.getLogger("kubecraft-mcp.web")


def create_app() -> FastAPI:
    app = FastAPI(
        title="KubeCraft Web",
        version="0.1.0",
        docs_url="/api/docs",
        openapi_url="/api/openapi.json",
    )

    # CORS — only matters in dev when Vite serves on :5173 and proxies /api/*.
    # In production (single-image deploy) the UI is on the same origin so CORS is a no-op.
    cors_origins = os.environ.get("KUBECRAFT_CORS_ORIGINS", "http://localhost:5173").split(",")
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[o.strip() for o in cors_origins if o.strip()],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.on_event("startup")
    async def _on_startup() -> None:
        from kubecraft_mcp import observability
        observability.setup_tracing()
        observability.setup_cost_ledger()
        await get_storage().init()
        logger.info("KubeCraft web ready")

    # API routes
    app.include_router(chat.router)
    app.include_router(sessions.router)
    app.include_router(config.router)
    app.include_router(audit.router)
    app.include_router(saved.router)
    app.include_router(kubecraft.router)
    app.include_router(templates.router)
    app.include_router(files.router)

    # SPA UI (must be mounted last — has a catch-all)
    mount_ui(app)

    return app


app = create_app()


def main() -> None:
    """Console-script entry point: `kubecraft-web`."""
    import uvicorn

    logging.basicConfig(
        level=os.environ.get("KUBECRAFT_LOG_LEVEL", "INFO"),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )

    host = os.environ.get("KUBECRAFT_HTTP_HOST", "0.0.0.0")
    port = int(os.environ.get("KUBECRAFT_HTTP_PORT", "8080"))

    logger.info("Starting KubeCraft web on %s:%d", host, port)
    uvicorn.run(
        "kubecraft_mcp.web.app:app",
        host=host,
        port=port,
        log_level=os.environ.get("KUBECRAFT_LOG_LEVEL", "info").lower(),
        reload=False,
    )


if __name__ == "__main__":
    main()
