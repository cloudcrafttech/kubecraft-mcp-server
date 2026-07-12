"""GET /api/v1/files/{path:path} — serve files generated under KUBECRAFT_OUTPUT_DIR.

Used by tools that produce downloadable artifacts (compliance reports, diagrams).
Path-traversal-protected: refuses any request whose resolved path escapes the configured
output directory.
"""

from __future__ import annotations

import logging
import mimetypes
import os
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse

logger = logging.getLogger("kubecraft-mcp.web.files")

router = APIRouter()


def _resolve_root() -> Optional[Path]:
    base = os.environ.get("KUBECRAFT_OUTPUT_DIR")
    if base:
        try:
            p = Path(base).resolve()
            return p if p.is_dir() else None
        except Exception:
            return None
    home = Path.home() / ".kubecraft"
    return home.resolve() if home.is_dir() else None


@router.get("/api/v1/files/{file_path:path}")
async def serve_file(file_path: str):
    """Serve a file from the output directory. Refuses path-traversal."""
    root = _resolve_root()
    if root is None:
        raise HTTPException(status_code=404, detail="Output directory not configured")

    # Reject obvious traversal attempts before resolving
    if ".." in file_path.split("/") or file_path.startswith("/"):
        raise HTTPException(status_code=400, detail="Invalid path")

    candidate = (root / file_path).resolve()

    # Defense in depth: confirm the resolved path is still under root
    try:
        candidate.relative_to(root)
    except ValueError:
        logger.warning("Rejected path traversal attempt: %s", file_path)
        raise HTTPException(status_code=400, detail="Invalid path")

    if not candidate.is_file():
        raise HTTPException(status_code=404, detail="File not found")

    # Choose a reasonable Content-Type
    media_type, _ = mimetypes.guess_type(candidate.name)
    if media_type is None:
        # Some defaults for our common artifacts
        if candidate.suffix == ".docx":
            media_type = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
        elif candidate.suffix == ".pdf":
            media_type = "application/pdf"
        elif candidate.suffix == ".md":
            media_type = "text/markdown; charset=utf-8"
        elif candidate.suffix == ".html":
            media_type = "text/html; charset=utf-8"
        else:
            media_type = "application/octet-stream"

    return FileResponse(
        path=str(candidate),
        media_type=media_type,
        filename=candidate.name,
    )
