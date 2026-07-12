#!/usr/bin/env python3
"""Transport probe — Phase 0 deliverable.

Exercises kubecraft-mcp-server over stdio and streamable-HTTP transports under
identical synthetic loads and reports per-transport overhead. Used to detect
regressions in either transport when Phase 1+ optimizations land.

Synthetic op set:
- ``initialize`` (handshake; happens implicitly inside the client session)
- ``tools/list``  → measures the cost of shipping the full tool registry
- N × ``tools/call`` of ``get_server_stats`` → cluster-free, pure in-process tool

Measurements per call:
- ``latency_ms``       — wall-clock round-trip
- ``request_bytes``    — JSON-encoded request payload (proxy for wire bytes)
- ``response_bytes``   — JSON-encoded response payload (proxy for wire bytes)

True bytes-on-wire would require stream wrappers; payload size is a fair proxy
for comparing transports as long as both use JSON-RPC. Caveat documented in
the report header.

Usage:
    transport_probe.py                      # both transports, 5 calls each
    transport_probe.py --calls 20           # heavier load
    transport_probe.py --transport stdio    # stdio only
    transport_probe.py --output report.md   # write report to file

Spec: docs/specs/2026-05-08-mcp-cost-optimization-design.md §4
"""

from __future__ import annotations

import argparse
import asyncio
import json
import socket
import statistics
import sys
import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, AsyncIterator

REPO_ROOT = Path(__file__).resolve().parent.parent

# Ensure the repo root is importable when running the script directly.
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))


def _payload_bytes(obj: Any) -> int:
    """JSON-encoded byte length — a fair proxy for wire bytes when both
    transports use JSON-RPC. True wire bytes would need stream wrappers."""
    try:
        return len(json.dumps(obj, default=str).encode("utf-8"))
    except (TypeError, ValueError):
        return 0


def _percentile(values: list[float], p: float) -> float:
    if not values:
        return 0.0
    s = sorted(values)
    k = max(0, min(len(s) - 1, int(round((p / 100) * (len(s) - 1)))))
    return s[k]


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


# ── Probe operations ───────────────────────────────────────────────────────────

async def _probe_session(session, calls: int) -> dict:
    """Issue the synthetic ops on an initialized ClientSession and collect timings."""
    # 1) tools/list — one shot, big payload (140 schemas).
    t0 = time.monotonic()
    tools_resp = await session.list_tools()
    list_latency = (time.monotonic() - t0) * 1000

    # The MCP client session abstracts away the raw JSON-RPC envelope; serialize
    # the high-level result for a representative payload-size proxy.
    list_resp_bytes = _payload_bytes([
        {"name": t.name, "description": t.description, "inputSchema": t.inputSchema}
        for t in tools_resp.tools
    ])

    # 2) tools/call get_server_stats — N reps; pure in-process, no kube dependency.
    call_latencies: list[float] = []
    call_resp_sizes: list[int] = []
    call_req_bytes = _payload_bytes({"name": "get_server_stats", "arguments": {}})
    for _ in range(calls):
        t0 = time.monotonic()
        try:
            res = await session.call_tool("get_server_stats", arguments={})
        except Exception as exc:  # noqa: BLE001 — surface clearly in report
            return {
                "error": f"call_tool(get_server_stats) failed: {exc}",
                "tool_count": len(tools_resp.tools),
            }
        call_latencies.append((time.monotonic() - t0) * 1000)
        call_resp_sizes.append(_payload_bytes([
            {"type": getattr(c, "type", ""), "text": getattr(c, "text", "")}
            for c in (res.content or [])
        ]))

    return {
        "tool_count": len(tools_resp.tools),
        "list_latency_ms": list_latency,
        "list_response_bytes": list_resp_bytes,
        "call_count": calls,
        "call_request_bytes": call_req_bytes,
        "call_p50_ms": statistics.median(call_latencies) if call_latencies else 0.0,
        "call_p95_ms": _percentile(call_latencies, 95),
        "call_mean_response_bytes": int(statistics.fmean(call_resp_sizes)) if call_resp_sizes else 0,
    }


# ── stdio probe ────────────────────────────────────────────────────────────────

@asynccontextmanager
async def _stdio_session() -> AsyncIterator[Any]:
    """Spawn the kubecraft-mcp-server as a subprocess over stdio."""
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    params = StdioServerParameters(
        command=sys.executable,
        args=["-m", "kubecraft_mcp.server"],
        cwd=str(REPO_ROOT),
    )
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            yield session


async def probe_stdio(calls: int) -> dict:
    started = time.monotonic()
    try:
        async with _stdio_session() as session:
            result = await _probe_session(session, calls)
    except Exception as exc:  # noqa: BLE001
        return {"transport": "stdio", "error": f"stdio probe failed: {exc}"}
    result["transport"] = "stdio"
    result["wall_ms"] = (time.monotonic() - started) * 1000
    return result


# ── streamable-HTTP probe ──────────────────────────────────────────────────────

@asynccontextmanager
async def _http_server(port: int) -> AsyncIterator[None]:
    """Run kubecraft-mcp-server over streamable-HTTP in-process via uvicorn.

    This wraps ``kubecraft_mcp.server.app`` (the existing MCP ``Server`` instance)
    with ``StreamableHTTPSessionManager`` and serves it on 127.0.0.1:port.
    Production server.py is unchanged — the probe owns the harness.
    """
    import uvicorn
    from mcp.server.streamable_http_manager import StreamableHTTPSessionManager
    from kubecraft_mcp.server import app as mcp_app

    manager = StreamableHTTPSessionManager(app=mcp_app, stateless=True)

    async def asgi(scope: dict, receive, send) -> None:
        if scope["type"] == "lifespan":
            # uvicorn lifespan protocol — we have nothing to start/stop here.
            while True:
                msg = await receive()
                if msg["type"] == "lifespan.startup":
                    await send({"type": "lifespan.startup.complete"})
                elif msg["type"] == "lifespan.shutdown":
                    await send({"type": "lifespan.shutdown.complete"})
                    return
        else:
            await manager.handle_request(scope, receive, send)

    config = uvicorn.Config(asgi, host="127.0.0.1", port=port, log_level="warning", lifespan="on")
    server = uvicorn.Server(config)

    async with manager.run():
        task = asyncio.create_task(server.serve())
        # Wait for uvicorn to flip to "started"; busy-wait with short sleeps
        # rather than polling the socket — uvicorn exposes a started flag.
        for _ in range(50):
            if getattr(server, "started", False):
                break
            await asyncio.sleep(0.05)
        try:
            yield
        finally:
            server.should_exit = True
            await task


async def probe_http(calls: int) -> dict:
    from mcp import ClientSession
    from mcp.client.streamable_http import streamablehttp_client

    started = time.monotonic()
    port = _free_port()
    url = f"http://127.0.0.1:{port}/mcp"
    try:
        async with _http_server(port):
            async with streamablehttp_client(url) as (read, write, _):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    result = await _probe_session(session, calls)
    except Exception as exc:  # noqa: BLE001
        return {"transport": "streamable-http", "error": f"http probe failed: {exc}"}
    result["transport"] = "streamable-http"
    result["wall_ms"] = (time.monotonic() - started) * 1000
    return result


# ── Reporting ──────────────────────────────────────────────────────────────────

def _fmt_bytes(n: int) -> str:
    if n < 1024:
        return f"{n} B"
    if n < 1024 * 1024:
        return f"{n / 1024:.1f} KiB"
    return f"{n / (1024 * 1024):.2f} MiB"


def _format_report(results: list[dict], calls: int) -> str:
    lines = [
        "# Transport probe report",
        "",
        f"Synthetic op: 1× tools/list + {calls}× get_server_stats per transport.",
        "Bytes are JSON-encoded payload size (proxy for wire bytes — both transports use JSON-RPC).",
        "",
        "| Transport | Tools | tools/list ms | tools/list bytes | call p50 ms | call p95 ms | mean resp bytes | wall ms | Error |",
        "|-----------|-------|--------------:|-----------------:|------------:|------------:|----------------:|--------:|-------|",
    ]
    for r in results:
        if "error" in r:
            lines.append(
                f"| {r['transport']} | — | — | — | — | — | — | — | {r['error']} |"
            )
            continue
        lines.append(
            f"| {r['transport']} | {r['tool_count']} | {r['list_latency_ms']:.1f} | "
            f"{_fmt_bytes(r['list_response_bytes'])} | {r['call_p50_ms']:.1f} | "
            f"{r['call_p95_ms']:.1f} | {_fmt_bytes(r['call_mean_response_bytes'])} | "
            f"{r['wall_ms']:.0f} | |"
        )
    # If both transports succeeded, compute the deltas — the actual signal we
    # want for regression detection.
    ok = [r for r in results if "error" not in r]
    if len(ok) == 2:
        a, b = ok[0], ok[1]
        delta_p50 = b["call_p50_ms"] - a["call_p50_ms"]
        delta_list_ms = b["list_latency_ms"] - a["list_latency_ms"]
        lines += [
            "",
            f"## {a['transport']} → {b['transport']} delta",
            "",
            f"- tools/list latency: {delta_list_ms:+.1f} ms",
            f"- get_server_stats p50: {delta_p50:+.1f} ms",
            f"- get_server_stats p95: {b['call_p95_ms'] - a['call_p95_ms']:+.1f} ms",
        ]
    return "\n".join(lines) + "\n"


async def main_async(args) -> int:
    targets = [args.transport] if args.transport else ["stdio", "http"]
    results: list[dict] = []
    for t in targets:
        if t == "stdio":
            results.append(await probe_stdio(args.calls))
        elif t == "http":
            results.append(await probe_http(args.calls))
        else:
            print(f"unknown transport: {t}", file=sys.stderr)
            return 2

    if args.json:
        print(json.dumps(results, indent=2, default=str))
    else:
        report = _format_report(results, args.calls)
        if args.output:
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(report, encoding="utf-8")
            print(f"Wrote {args.output}")
        else:
            print(report)
    return 0 if all("error" not in r for r in results) else 1


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("--calls", type=int, default=5, help="get_server_stats reps per transport")
    p.add_argument("--transport", choices=["stdio", "http"],
                   help="Probe only one transport (default: both)")
    p.add_argument("--output", type=Path, help="Write markdown report to this file")
    p.add_argument("--json", action="store_true", help="Emit JSON instead of markdown")
    args = p.parse_args(argv)
    return asyncio.run(main_async(args))


if __name__ == "__main__":
    raise SystemExit(main())
