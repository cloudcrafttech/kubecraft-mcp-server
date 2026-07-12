"""Phase 4.1 — Anthropic Message Batches API helper.

Submit a list of independent prompts to Anthropic's batch API at ~50% the
realtime cost. Use for jobs where ETA is hours-not-seconds: nightly
compliance reports, multi-cluster audits, GPU readiness scans, periodic
GitOps health checks.

The kubecraft chat path stays on the realtime API — batch is only for
explicitly async workloads invoked via this helper.

Spec: docs/specs/2026-05-08-mcp-cost-optimization-design.md §8

Usage:
    from kubecraft_mcp.llm.batch import submit_batch, poll_batch, fetch_results

    requests = [
        {"custom_id": f"compliance-{cluster}",
         "params": {
             "model": "claude-sonnet-4-6",
             "max_tokens": 1024,
             "messages": [{"role": "user", "content": prompt}],
         }}
        for cluster, prompt in jobs
    ]
    batch = await submit_batch(requests)
    while True:
        status = await poll_batch(batch["id"])
        if status["processing_status"] == "ended":
            break
        await asyncio.sleep(60)
    results = await fetch_results(batch["id"])
"""

from __future__ import annotations

import logging
import os
from typing import Any

logger = logging.getLogger("kubecraft-mcp.llm.batch")


def _client():
    api_key = os.environ.get("ANTHROPIC_API_KEY")
    if not api_key:
        raise RuntimeError("ANTHROPIC_API_KEY required for batch operations")
    from anthropic import AsyncAnthropic
    return AsyncAnthropic(api_key=api_key)


async def submit_batch(requests: list[dict]) -> dict:
    """Submit ``requests`` to Anthropic's Message Batches API.

    Each request must have:
        custom_id: caller-chosen unique id (we use it to correlate results)
        params:    the same dict you'd pass to ``messages.create``

    Returns the batch metadata dict (id, processing_status, request_counts, ...).
    """
    if not requests:
        raise ValueError("submit_batch: requests must be non-empty")
    client = _client()
    batch = await client.messages.batches.create(requests=requests)
    logger.info(
        "Submitted batch %s: %d requests, status=%s",
        batch.id, len(requests), batch.processing_status,
    )
    return _to_dict(batch)


async def poll_batch(batch_id: str) -> dict:
    """Get current batch status. ``processing_status`` can be:
    ``in_progress``, ``canceling``, ``ended``."""
    client = _client()
    batch = await client.messages.batches.retrieve(batch_id)
    return _to_dict(batch)


async def fetch_results(batch_id: str) -> list[dict]:
    """Stream the JSONL results once the batch has ``ended``.

    Returns a list of {custom_id, result} dicts. ``result.type`` is one of
    ``succeeded``, ``errored``, ``canceled``, or ``expired``.
    """
    client = _client()
    out: list[dict] = []
    async for entry in client.messages.batches.results(batch_id):
        out.append(_to_dict(entry))
    return out


async def cancel_batch(batch_id: str) -> dict:
    client = _client()
    batch = await client.messages.batches.cancel(batch_id)
    return _to_dict(batch)


def _to_dict(obj: Any) -> dict:
    """Best-effort conversion of an Anthropic SDK response to a plain dict."""
    if isinstance(obj, dict):
        return obj
    for attr in ("model_dump", "to_dict", "dict"):
        fn = getattr(obj, attr, None)
        if callable(fn):
            try:
                return fn()
            except Exception:
                continue
    return dict(getattr(obj, "__dict__", {}))


# ── Convenience: build batch requests for the kubecraft compliance use case ──

def build_compliance_batch_requests(
    clusters: list[str],
    framework: str = "CIS Kubernetes Benchmark v1.9",
    model: str = "claude-sonnet-4-6",
) -> list[dict]:
    """Construct one batch request per cluster for an offline compliance summary.

    The actual cluster scan still has to happen via kubecraft tools — this
    helper exists for the *interpretation* pass once the raw scan output is
    in hand. Wrap with your own loop that gathers the scan output and feeds
    it into ``content`` per cluster.
    """
    return [
        {
            "custom_id": f"compliance-{c}",
            "params": {
                "model": model,
                "max_tokens": 1500,
                "messages": [{
                    "role": "user",
                    "content": (
                        f"Summarize the {framework} compliance status for cluster {c}. "
                        "Focus on high-severity failed controls and remediation hints. "
                        "Plain prose, no headers."
                    ),
                }],
            },
        }
        for c in clusters
    ]
