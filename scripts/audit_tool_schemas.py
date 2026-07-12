#!/usr/bin/env python3
"""Schema-slimming audit — Phase 2.2 deliverable.

Ranks every registered MCP tool by description length and JSON-encoded schema
size. Surfaces the worst offenders so curators can target specific
descriptions for trimming. Each character in a description ships in *every*
``tools/list`` response, so the savings compound across sessions.

Spec: docs/specs/2026-05-08-mcp-cost-optimization-design.md §6

Usage:
    audit_tool_schemas.py                       # full table to stdout
    audit_tool_schemas.py --top 20              # only show worst 20
    audit_tool_schemas.py --output report.md    # write markdown report
    audit_tool_schemas.py --json                # machine-readable
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))


def _coerce_schema(schema: Any) -> dict:
    if schema is None:
        return {}
    if isinstance(schema, dict):
        return schema
    try:
        return schema.model_dump() if hasattr(schema, "model_dump") else dict(schema)
    except Exception:
        return {}


def _measure(tools: list) -> list[dict]:
    rows: list[dict] = []
    for t in tools:
        name = t.name
        desc = (t.description or "").strip()
        schema = _coerce_schema(getattr(t, "inputSchema", None))
        schema_json = json.dumps(schema, separators=(",", ":"))
        full_payload = json.dumps(
            {"name": name, "description": desc, "input_schema": schema},
            separators=(",", ":"),
        )
        rows.append({
            "name": name,
            "description_chars": len(desc),
            "description_words": len(desc.split()),
            "schema_chars": len(schema_json),
            "total_chars": len(full_payload),
        })
    return rows


def _verdict(row: dict) -> str:
    """Heuristic: which axis is the worst offender for this tool?"""
    issues = []
    if row["description_chars"] > 400:
        issues.append("DESC>400")
    if row["description_words"] > 60:
        issues.append("WORDY")
    if row["schema_chars"] > 800:
        issues.append("SCHEMA>800")
    return ",".join(issues) or "—"


def _format_markdown(rows: list[dict], top: int | None) -> str:
    rows = sorted(rows, key=lambda r: -r["total_chars"])
    if top:
        rows = rows[:top]

    total_all = sum(r["total_chars"] for r in rows)
    avg_desc = sum(r["description_chars"] for r in rows) / max(1, len(rows))

    lines = [
        "# Tool schema audit",
        "",
        f"**Tools shown:** {len(rows)}  •  "
        f"**Total payload:** {total_all:,} chars  •  "
        f"**Avg description length:** {avg_desc:.0f} chars",
        "",
        "Targets for slimming (Phase 2.2 §6): descriptions ≤2 sentences (~200 chars), "
        "no verbose Pydantic auto-doc in schemas, dedup examples across related tools.",
        "",
        "| Tool | Desc chars | Desc words | Schema chars | Total | Issues |",
        "|------|-----------:|-----------:|-------------:|------:|--------|",
    ]
    for r in rows:
        lines.append(
            f"| `{r['name']}` | {r['description_chars']:,} | {r['description_words']} | "
            f"{r['schema_chars']:,} | {r['total_chars']:,} | {_verdict(r)} |"
        )
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("--top", type=int, help="Only show the N worst offenders")
    p.add_argument("--output", type=Path, help="Write markdown to this file")
    p.add_argument("--json", action="store_true", help="Emit JSON instead of markdown")
    args = p.parse_args(argv)

    from kubecraft_mcp.web.tool_runner import list_available_tools
    tools = list_available_tools()
    rows = _measure(tools)

    if args.json:
        out = {
            "tool_count": len(rows),
            "total_chars": sum(r["total_chars"] for r in rows),
            "tools": sorted(rows, key=lambda r: -r["total_chars"])[: args.top] if args.top else sorted(rows, key=lambda r: -r["total_chars"]),
        }
        print(json.dumps(out, indent=2))
        return 0

    report = _format_markdown(rows, args.top)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(report, encoding="utf-8")
        print(f"Wrote {args.output}")
    else:
        print(report)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
