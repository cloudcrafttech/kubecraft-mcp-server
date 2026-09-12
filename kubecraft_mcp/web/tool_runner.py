"""Async wrapper that lets the LLM bridge invoke any registered MCP tool.

Mirrors `kubecraft_mcp.server.handle_call_tool`: every call goes through the
plugin registry (Free tools + any installed plugin such as kubecraft-mcp-pro)
and the SAME Pro gate (`server.pro_gate`). A gated call returns the upgrade
prompt as `output_text` with `gated=True`; the handler never runs. Otherwise
dispatch is by `ToolSpec.kind`:
  - "html_resource" → (summary, html)    → ToolUseResult.output_html_b64
  - "image"         → (summary, png_b64) → ToolUseResult.output_image_b64
  - "text"          → str                → ToolUseResult.output_text

Tools that produce downloadable artifacts (e.g. compliance reports) embed a
hidden marker `<!-- KUBECRAFT_FILES:[{...}] -->` in their text output. The
runner extracts that into a structured `files` list on the result, then strips
the marker so the LLM never sees it. The UI renders download buttons from
`files` directly — no reliance on the LLM relaying URLs.

Tools run inside `anyio.to_thread.run_sync` since the K8s client is sync.
"""

from __future__ import annotations

import base64
import json
import logging
import os
import re
import time
from typing import Optional

import anyio

from mcp import types

from kubecraft_mcp import observability, registry
from kubecraft_mcp.llm.base import ToolUseResult


_FILE_MARKER = re.compile(
    r"<!--\s*KUBECRAFT_FILES:(.*?)\s*-->",
    re.DOTALL,
)


# ── Phase 2.1: tool-response compression ─────────────────────────────────────

def _compress_threshold() -> int | None:
    """Phase 2.1 §6: enable response compaction above N bytes.

    Set ``KUBECRAFT_RESPONSE_COMPRESS=N`` to activate (e.g. 4096 = compress
    anything ≥4 KB). Unset / 0 = no compression. The compaction layer is
    JSON-aware when possible and round-trippable: the model can re-run the
    same tool with different arguments to retrieve untruncated detail.
    """
    raw = os.environ.get("KUBECRAFT_RESPONSE_COMPRESS", "").strip()
    if not raw:
        return None
    try:
        n = int(raw)
        return n if n > 0 else None
    except ValueError:
        return None


_ARRAY_KEEP_HEAD = 5
_ARRAY_KEEP_TAIL = 2
_STRING_HEAD = 200


def _compact_json(obj):
    """Walk a JSON-shaped value, eliding long strings and large arrays in place."""
    if isinstance(obj, list):
        if len(obj) > _ARRAY_KEEP_HEAD + _ARRAY_KEEP_TAIL + 1:
            head = [_compact_json(x) for x in obj[:_ARRAY_KEEP_HEAD]]
            tail = [_compact_json(x) for x in obj[-_ARRAY_KEEP_TAIL:]]
            omitted = len(obj) - _ARRAY_KEEP_HEAD - _ARRAY_KEEP_TAIL
            return head + [f"...[{omitted} items omitted]..."] + tail
        return [_compact_json(x) for x in obj]
    if isinstance(obj, dict):
        return {k: _compact_json(v) for k, v in obj.items()}
    if isinstance(obj, str) and len(obj) > _STRING_HEAD + 50:
        return obj[:_STRING_HEAD] + f"...[{len(obj) - _STRING_HEAD} chars elided]..."
    return obj


def _try_compact_json(text: str) -> str | None:
    """Try parsing as JSON and applying structural compaction. Returns None if
    the text isn't JSON-shaped."""
    stripped = text.strip()
    if not stripped or stripped[0] not in ("{", "["):
        return None
    try:
        parsed = json.loads(stripped)
    except json.JSONDecodeError:
        return None
    return json.dumps(_compact_json(parsed), indent=2)


def compress_tool_output(text: str, tool_name: str) -> str:
    """Apply Phase 2.1 compaction if enabled and output exceeds threshold.

    Strategy:
      1. JSON-shaped → parse, walk, elide long strings + large arrays.
      2. Non-JSON → head + tail truncation.
    Both add a footer noting the original size so the model knows detail
    was elided and can re-run the tool with narrower arguments if needed.
    """
    threshold = _compress_threshold()
    if threshold is None:
        return text
    original_size = len(text.encode("utf-8"))
    if original_size < threshold:
        return text

    compacted = _try_compact_json(text)
    if compacted is None:
        # Fallback: head/tail
        keep = max(threshold // 2, 256)
        compacted = (
            text[:keep]
            + f"\n\n...[{original_size - 2 * keep} bytes elided from middle]...\n\n"
            + text[-keep:]
        )

    new_size = len(compacted.encode("utf-8"))
    if new_size >= original_size:
        # Compaction didn't help (rare; e.g. dict-of-short-keys); pass through.
        return text

    return (
        compacted
        + f"\n\n[compressed: {tool_name} returned {original_size:,} bytes, shown {new_size:,}. "
        "Re-run with narrower arguments to see omitted detail.]"
    )


def _extract_files(text: str) -> tuple[str, list[dict]]:
    """Pull out any KUBECRAFT_FILES markers, return (clean_text, files_list)."""
    if not text or "KUBECRAFT_FILES:" not in text:
        return text, []
    files: list[dict] = []
    for m in _FILE_MARKER.finditer(text):
        try:
            payload = json.loads(m.group(1))
            if isinstance(payload, list):
                files.extend([f for f in payload if isinstance(f, dict)])
        except (json.JSONDecodeError, ValueError):
            continue
    cleaned = _FILE_MARKER.sub("", text).rstrip()
    return cleaned, files

logger = logging.getLogger("kubecraft-mcp.web.tool_runner")


async def execute_tool(
    tool_name: str,
    arguments: dict,
    tool_use_id: str,
) -> ToolUseResult:
    """Execute one MCP tool and return a normalized ToolUseResult."""
    # Lazy import to avoid pulling the full MCP server module at web import time.
    # Importing it also registers the Free tools in the registry.
    from kubecraft_mcp.server import pro_gate

    args = arguments or {}

    # ── Pro gate (shared with stdio) — the handler never runs when gated ──
    gate = await anyio.to_thread.run_sync(lambda: pro_gate(tool_name))
    if gate is not None:
        return ToolUseResult(
            id=tool_use_id,
            tool_name=tool_name,
            output_text=gate,
            gated=True,
        )

    spec = registry.get_spec(tool_name)
    t0 = time.monotonic()
    error = False
    namespace = args.get("namespace") if isinstance(args, dict) else None

    try:
        if spec is None:
            error = True
            return ToolUseResult(
                id=tool_use_id,
                tool_name=tool_name,
                output_text="",
                error=f"Unknown tool: {tool_name}",
            )

        # ── HTML embedded resource (e.g. 3D topology) ─────────────────
        if spec.kind == "html_resource":
            summary, html_content = await anyio.to_thread.run_sync(lambda: spec.handler(args))
            html_b64 = base64.standard_b64encode(html_content.encode("utf-8")).decode("ascii")
            return ToolUseResult(
                id=tool_use_id,
                tool_name=tool_name,
                output_text=summary,
                output_html_b64=html_b64,
            )

        # ── PNG render tools ──────────────────────────────────────────
        if spec.kind == "image":
            summary, png_b64 = await anyio.to_thread.run_sync(lambda: spec.handler(args))
            return ToolUseResult(
                id=tool_use_id,
                tool_name=tool_name,
                output_text=summary,
                output_image_b64=png_b64,
            )

        # ── Text tools ────────────────────────────────────────────────
        result_text = await anyio.to_thread.run_sync(lambda: spec.handler(args))
        clean_text, files = _extract_files(result_text or "")
        compacted = compress_tool_output(clean_text, tool_name)
        return ToolUseResult(
            id=tool_use_id,
            tool_name=tool_name,
            output_text=compacted or "(empty result)",
            files=files,
        )

    except Exception as exc:
        error = True
        logger.exception("Tool %s failed: %s", tool_name, exc)
        return ToolUseResult(
            id=tool_use_id,
            tool_name=tool_name,
            output_text="",
            error=str(exc),
        )

    finally:
        duration_ms = (time.monotonic() - t0) * 1000
        observability.record_call(tool_name, duration_ms, error=error, namespace=namespace)


def list_available_tools() -> list[types.Tool]:
    """Every registered tool — Free plus any loaded plugin (for tool_use definitions)."""
    import kubecraft_mcp.server  # noqa: F401 — first import registers the Free tools
    return registry.all_tools()


def truncate_for_llm(text: str, limit: int = 32_000) -> str:
    """Cap tool output sent back to the LLM to avoid exceeding context windows."""
    if len(text) <= limit:
        return text
    head = text[: limit // 2]
    tail = text[-limit // 2 :]
    return f"{head}\n\n... [truncated {len(text) - limit} chars] ...\n\n{tail}"
