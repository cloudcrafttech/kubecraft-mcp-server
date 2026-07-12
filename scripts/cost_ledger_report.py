#!/usr/bin/env python3
"""Cost-ledger report CLI — Phase 0 deliverable.

Reads the JSONL ledger written by ``kubecraft_mcp.observability.record_cost_event``
and prints aggregate cost / latency / token statistics. Pricing is applied at
read time (see ``MODEL_PRICING`` below) so model-price changes don't require
re-instrumentation.

Usage:
    cost_ledger_report.py /path/to/ledger.jsonl
    cost_ledger_report.py /path/to/ledger.jsonl --by session
    cost_ledger_report.py /path/to/ledger.jsonl --by model --since 2026-05-01

Spec: docs/specs/2026-05-08-mcp-cost-optimization-design.md §4
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from typing import Iterable


# Per-million-token pricing in USD. Update as Anthropic / OpenAI publish changes.
# Cache-read pricing reflects the typical 90% discount on cached input.
# Values left as TODO must be filled from the live pricing page before any
# stakeholder-facing report is published.
MODEL_PRICING: dict[str, dict[str, float]] = {
    # Anthropic
    "claude-sonnet-4-6":          {"input": 3.00,  "output": 15.00, "cache_write": 3.75, "cache_read": 0.30},
    "claude-opus-4-7":            {"input": 15.00, "output": 75.00, "cache_write": 18.75, "cache_read": 1.50},
    "claude-haiku-4-5-20251001":  {"input": 0.80,  "output": 4.00,  "cache_write": 1.00,  "cache_read": 0.08},
    # OpenAI / Azure (placeholder until Phase 1 instrumentation lands on these)
    "gpt-4o":                     {"input": 2.50,  "output": 10.00, "cache_write": 0.0,   "cache_read": 1.25},
}


def _price_for(model: str) -> dict[str, float]:
    """Return per-million-token pricing for the model, or zeros if unknown."""
    if model in MODEL_PRICING:
        return MODEL_PRICING[model]
    # Soft fallback: try a prefix match (e.g. claude-sonnet-4-6-20260301)
    for k, v in MODEL_PRICING.items():
        if model.startswith(k):
            return v
    return {"input": 0.0, "output": 0.0, "cache_write": 0.0, "cache_read": 0.0}


def _event_cost_usd(ev: dict) -> float:
    p = _price_for(ev.get("model", ""))
    # Anthropic reports input_tokens as the un-cached portion. Cache writes and
    # reads are separate fields. Total input billing = uncached + cache_write
    # at write rate + cache_read at read rate.
    input_cost = (ev.get("input_tokens", 0) / 1_000_000) * p["input"]
    cache_write_cost = (ev.get("cache_creation_input_tokens", 0) / 1_000_000) * p["cache_write"]
    cache_read_cost = (ev.get("cache_read_input_tokens", 0) / 1_000_000) * p["cache_read"]
    output_cost = (ev.get("output_tokens", 0) / 1_000_000) * p["output"]
    return input_cost + cache_write_cost + cache_read_cost + output_cost


def _load(path: Path, since: datetime | None, until: datetime | None) -> list[dict]:
    out: list[dict] = []
    with path.open("r", encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            try:
                ev = json.loads(line)
            except json.JSONDecodeError:
                continue
            if since or until:
                try:
                    ts = datetime.fromisoformat(ev["timestamp"].replace("Z", "+00:00"))
                except (KeyError, ValueError):
                    continue
                if since and ts < since:
                    continue
                if until and ts > until:
                    continue
            out.append(ev)
    return out


def _percentile(values: list[float], p: float) -> float:
    if not values:
        return 0.0
    s = sorted(values)
    k = max(0, min(len(s) - 1, int(round((p / 100) * (len(s) - 1)))))
    return s[k]


def _aggregate(events: Iterable[dict], group_key: str | None) -> dict[str, dict]:
    buckets: dict[str, list[dict]] = defaultdict(list)
    for ev in events:
        if group_key is None:
            buckets["all"].append(ev)
        else:
            buckets[str(ev.get(group_key, "?"))].append(ev)

    out: dict[str, dict] = {}
    for k, evs in buckets.items():
        latencies = [e.get("duration_ms", 0.0) for e in evs]
        cache_read_total = sum(e.get("cache_read_input_tokens", 0) for e in evs)
        cache_write_total = sum(e.get("cache_creation_input_tokens", 0) for e in evs)
        input_total = sum(e.get("input_tokens", 0) for e in evs)
        output_total = sum(e.get("output_tokens", 0) for e in evs)
        cache_eligible = cache_read_total + cache_write_total + input_total
        cache_hit_rate = (cache_read_total / cache_eligible) if cache_eligible else 0.0
        out[k] = {
            "count": len(evs),
            "errors": sum(1 for e in evs if e.get("error")),
            "input_tokens": input_total,
            "output_tokens": output_total,
            "cache_write_tokens": cache_write_total,
            "cache_read_tokens": cache_read_total,
            "cache_hit_rate": cache_hit_rate,
            "thinking_tokens": sum(e.get("thinking_tokens", 0) for e in evs),
            "tool_calls": sum(e.get("tool_calls", 0) for e in evs),
            "tool_payload_bytes": sum(e.get("tool_payload_bytes", 0) for e in evs),
            "p50_ms": _percentile(latencies, 50),
            "p95_ms": _percentile(latencies, 95),
            "total_cost_usd": sum(_event_cost_usd(e) for e in evs),
        }
    return out


def _top_tools(events: Iterable[dict], n: int = 10) -> list[tuple[str, int]]:
    counter: dict[str, int] = defaultdict(int)
    for ev in events:
        for name in ev.get("tool_names", []) or []:
            counter[name] += 1
    return sorted(counter.items(), key=lambda kv: -kv[1])[:n]


def _fmt_usd(x: float) -> str:
    return f"${x:,.4f}"


def _print_report(events: list[dict], group_key: str | None) -> None:
    if not events:
        print("(no events)")
        return

    agg_total = _aggregate(events, None)["all"]
    print("# KubeCraft cost-ledger report\n")
    print(f"Events: {agg_total['count']:,}  Errors: {agg_total['errors']:,}")
    print(f"Total cost: {_fmt_usd(agg_total['total_cost_usd'])}")
    print(f"  per call: {_fmt_usd(agg_total['total_cost_usd'] / max(1, agg_total['count']))}")
    print(f"Tokens: input={agg_total['input_tokens']:,}  output={agg_total['output_tokens']:,}  "
          f"cache_write={agg_total['cache_write_tokens']:,}  cache_read={agg_total['cache_read_tokens']:,}  "
          f"thinking={agg_total['thinking_tokens']:,}")
    print(f"Cache hit rate (cache_read / total input): {agg_total['cache_hit_rate']:.1%}")
    print(f"Latency: p50={agg_total['p50_ms']:.0f}ms  p95={agg_total['p95_ms']:.0f}ms")
    print(f"Tool calls: {agg_total['tool_calls']:,}  payload={agg_total['tool_payload_bytes']:,} bytes")

    if group_key:
        print(f"\n## Breakdown by {group_key}\n")
        rows = _aggregate(events, group_key)
        # Sort by total cost descending
        for k, v in sorted(rows.items(), key=lambda kv: -kv[1]["total_cost_usd"]):
            print(f"### {k}")
            print(f"  events={v['count']:,}  cost={_fmt_usd(v['total_cost_usd'])}  "
                  f"p95={v['p95_ms']:.0f}ms  cache_hit={v['cache_hit_rate']:.1%}")

    print("\n## Top tools by call count\n")
    for name, count in _top_tools(events):
        print(f"  {count:>6}  {name}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("path", type=Path, help="Path to ledger JSONL file")
    parser.add_argument("--by", choices=["session", "model", "provider", "transport"],
                        help="Group breakdown by this field")
    parser.add_argument("--since", help="ISO date/datetime — include events at or after this timestamp")
    parser.add_argument("--until", help="ISO date/datetime — include events at or before this timestamp")
    parser.add_argument("--json", action="store_true", help="Emit machine-readable JSON instead of text")
    args = parser.parse_args(argv)

    if not args.path.exists():
        print(f"error: {args.path} does not exist", file=sys.stderr)
        return 2

    since = datetime.fromisoformat(args.since) if args.since else None
    until = datetime.fromisoformat(args.until) if args.until else None
    events = _load(args.path, since, until)

    if args.json:
        group_map = {
            "session": "session_id",
            "model": "model",
            "provider": "provider",
            "transport": "transport",
        }
        group_field = group_map.get(args.by) if args.by else None
        out = {
            "total": _aggregate(events, None)["all"] if events else {},
            "by": _aggregate(events, group_field) if group_field else {},
            "top_tools": dict(_top_tools(events)),
        }
        print(json.dumps(out, indent=2, default=str))
        return 0

    group_map = {
        "session": "session_id",
        "model": "model",
        "provider": "provider",
        "transport": "transport",
    }
    _print_report(events, group_map.get(args.by) if args.by else None)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
