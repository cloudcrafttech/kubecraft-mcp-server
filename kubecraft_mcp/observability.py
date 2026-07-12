"""OpenTelemetry instrumentation and in-memory stats for KubeCraft MCP server.

Also hosts the **cost ledger** (Phase 0 of the MCP cost-optimization program).
See docs/specs/2026-05-08-mcp-cost-optimization-design.md §4.
"""

from __future__ import annotations

import json
import logging
import os
import threading
import time
from collections import defaultdict, deque
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Iterable, Optional

logger = logging.getLogger(__name__)

_tracer = None
_stats: dict[str, dict] = defaultdict(lambda: {"calls": 0, "errors": 0, "total_ms": 0.0})
_server_start = time.monotonic()

OTEL_ENABLED = False

# ── Cost ledger (Phase 0) ──────────────────────────────────────────────────────

_LEDGER_RING_MAX = 1000
_ledger_ring: deque = deque(maxlen=_LEDGER_RING_MAX)
_ledger_lock = threading.Lock()
_ledger_path: Optional[str] = None
_ledger_enabled = False


@dataclass
class CostEvent:
    """One assistant turn's cost & usage record.

    Pricing is NOT computed here — the report CLI applies pricing at read time so
    model-price changes don't require re-instrumentation.
    """
    timestamp: str  # ISO8601 UTC
    session_id: str
    turn_id: str
    provider: str  # "anthropic" | "openai" | "azure-openai"
    model: str
    transport: str  # "stdio" | "http" | "internal" (default for in-process callers)
    input_tokens: int = 0
    output_tokens: int = 0
    cache_creation_input_tokens: int = 0
    cache_read_input_tokens: int = 0
    thinking_tokens: int = 0
    tool_calls: int = 0
    tool_names: list[str] = field(default_factory=list)
    tool_payload_bytes: int = 0
    duration_ms: float = 0.0
    stop_reason: str = ""
    error: bool = False
    extra: dict = field(default_factory=dict)


def setup_cost_ledger() -> None:
    """Enable the cost ledger if KUBECRAFT_COST_LEDGER is set.

    Value is the path to a JSONL file the ledger appends to. Unset or empty
    disables disk persistence (in-memory ring buffer always works).
    """
    global _ledger_path, _ledger_enabled
    path = os.environ.get("KUBECRAFT_COST_LEDGER", "").strip()
    if not path:
        logger.info("Cost ledger disabled (KUBECRAFT_COST_LEDGER not set)")
        return
    try:
        # Touch the file to fail fast on permission errors.
        parent = os.path.dirname(os.path.abspath(path))
        if parent:
            os.makedirs(parent, exist_ok=True)
        with open(path, "a", encoding="utf-8"):
            pass
        _ledger_path = path
        _ledger_enabled = True
        logger.info("Cost ledger enabled → %s", path)
    except Exception as exc:
        logger.warning("Failed to open cost ledger at %s: %s", path, exc)


def record_cost_event(event: CostEvent) -> None:
    """Append a CostEvent to the in-memory ring and (if enabled) the JSONL sink.

    Safe to call from sync or async contexts — the disk write is small and
    issued under a process-level lock.
    """
    with _ledger_lock:
        _ledger_ring.append(event)
        if _ledger_enabled and _ledger_path:
            try:
                line = json.dumps(asdict(event), separators=(",", ":"))
                with open(_ledger_path, "a", encoding="utf-8") as fh:
                    fh.write(line + "\n")
            except Exception as exc:
                logger.warning("cost_ledger write failed: %s", exc)


def get_cost_events() -> list[CostEvent]:
    """Snapshot the in-memory ring buffer (most recent _LEDGER_RING_MAX events)."""
    with _ledger_lock:
        return list(_ledger_ring)


def make_cost_event(
    *,
    session_id: str,
    turn_id: str,
    provider: str,
    model: str,
    transport: str = "internal",
    duration_ms: float = 0.0,
    stop_reason: str = "",
    error: bool = False,
) -> CostEvent:
    """Construct a CostEvent with sensible defaults and a UTC ISO timestamp."""
    return CostEvent(
        timestamp=datetime.now(timezone.utc).isoformat(),
        session_id=session_id,
        turn_id=turn_id,
        provider=provider,
        model=model,
        transport=transport,
        duration_ms=duration_ms,
        stop_reason=stop_reason,
        error=error,
    )


def setup_tracing() -> None:
    """Initialize OpenTelemetry tracing if OTEL_EXPORTER_OTLP_ENDPOINT is set."""
    global _tracer, OTEL_ENABLED

    endpoint = os.environ.get("OTEL_EXPORTER_OTLP_ENDPOINT")
    if not endpoint:
        logger.info("OTel tracing disabled (OTEL_EXPORTER_OTLP_ENDPOINT not set)")
        return

    try:
        from opentelemetry import trace
        from opentelemetry.sdk.trace import TracerProvider
        from opentelemetry.sdk.trace.export import BatchSpanProcessor
        from opentelemetry.exporter.otlp.proto.grpc.trace_exporter import OTLPSpanExporter
        from opentelemetry.sdk.resources import Resource

        resource = Resource.create({"service.name": "kubecraft-mcp"})
        provider = TracerProvider(resource=resource)
        exporter = OTLPSpanExporter(endpoint=endpoint, insecure=True)
        provider.add_span_processor(BatchSpanProcessor(exporter))
        trace.set_tracer_provider(provider)
        _tracer = trace.get_tracer("kubecraft-mcp")
        OTEL_ENABLED = True
        logger.info("OTel tracing enabled → %s", endpoint)
    except ImportError:
        logger.warning("OTel packages not installed; tracing disabled")
    except Exception as exc:
        logger.warning("Failed to initialize OTel tracing: %s", exc)


def record_call(tool_name: str, duration_ms: float, error: bool = False, namespace: str = "") -> None:
    """Record a tool call in both in-memory stats and (optionally) an OTel span."""
    _stats[tool_name]["calls"] += 1
    _stats[tool_name]["total_ms"] += duration_ms
    if error:
        _stats[tool_name]["errors"] += 1

    if _tracer is not None:
        span = _tracer.start_span(f"tool.{tool_name}")
        span.set_attribute("k8s.tool.name", tool_name)
        span.set_attribute("k8s.namespace", namespace)
        span.set_attribute("k8s.error", error)
        span.set_attribute("duration_ms", duration_ms)
        span.end()


def get_stats() -> dict:
    """Return a snapshot of in-memory call stats."""
    return {
        "uptime_seconds": time.monotonic() - _server_start,
        "otel_enabled": OTEL_ENABLED,
        "tools": dict(_stats),
    }


def format_stats() -> str:
    """Return formatted server stats for the get_server_stats tool."""
    from kubecraft_mcp.k8s.formatters import format_table

    stats = get_stats()
    uptime_s = stats["uptime_seconds"]
    hours = int(uptime_s // 3600)
    minutes = int((uptime_s % 3600) // 60)
    seconds = int(uptime_s % 60)

    rows = []
    total_calls = 0
    total_errors = 0
    for tool_name in sorted(stats["tools"]):
        t = stats["tools"][tool_name]
        avg_ms = t["total_ms"] / t["calls"] if t["calls"] > 0 else 0
        rows.append([
            tool_name,
            str(t["calls"]),
            str(t["errors"]),
            f"{avg_ms:.1f}ms",
        ])
        total_calls += t["calls"]
        total_errors += t["errors"]

    if not rows:
        table = "(no tool calls recorded yet)"
    else:
        table = format_table(["TOOL", "CALLS", "ERRORS", "AVG LATENCY"], rows)

    return "\n".join([
        "## KubeCraft MCP Server Stats",
        f"Uptime: {hours}h {minutes}m {seconds}s",
        f"OTel export: {'enabled' if stats['otel_enabled'] else 'disabled'}",
        f"Total calls: {total_calls} | Total errors: {total_errors}",
        "",
        table,
    ])
