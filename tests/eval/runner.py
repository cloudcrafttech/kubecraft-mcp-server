"""Eval-harness runner — Phase 0 deliverable skeleton.

Loads task JSON files from tasks/, executes each against the configured
provider, captures cost-ledger entries, and emits a phase-tagged report.

This is a *skeleton* — the LLM-judge wiring (scoring.score_correctness) is a
stub returning None until the eval owner picks the judge model (Q2 in the
parent spec). Tool dispatch is also stubbed — the runner returns fixture data
keyed by task id rather than executing real cluster tools, to keep the harness
deterministic per the eval-harness spec §5.

See:
    tests/eval/README.md
    docs/specs/eval-harness.md
    docs/specs/2026-05-08-mcp-cost-optimization-design.md §10
"""

from __future__ import annotations

import argparse
import asyncio
import json
import statistics
import sys
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Optional

REPO_ROOT = Path(__file__).resolve().parents[2]
TASKS_DIR_DEFAULT = Path(__file__).resolve().parent / "tasks"
FIXTURES_DIR_DEFAULT = Path(__file__).resolve().parent / "fixtures"
RESULTS_DIR_DEFAULT = Path(__file__).resolve().parent / "results"


@dataclass
class TaskResult:
    task_id: str
    correctness: Optional[float]      # None when judge is unconfigured
    tool_efficiency: float
    completeness: float
    cost_usd: float
    latency_ms: float
    tool_calls: list[str] = field(default_factory=list)
    error: Optional[str] = None
    raw_transcript: str = ""


def _load_task(path: Path) -> dict:
    with path.open("r", encoding="utf-8") as fh:
        return json.load(fh)


def _load_fixture(fixtures_dir: Path, task_id: str, tool_name: str) -> Optional[dict]:
    fp = fixtures_dir / task_id / f"{tool_name}.json"
    if not fp.exists():
        return None
    with fp.open("r", encoding="utf-8") as fh:
        return json.load(fh)


def _score_tool_efficiency(expected: list[str], actual: list[str]) -> float:
    if not expected:
        return 1.0 if not actual else 0.5
    over = max(0, len(actual) - len(expected))
    return max(0.0, 1.0 - (over / len(expected)))


def _score_completeness(must_call: list[str], actual: list[str]) -> float:
    if not must_call:
        return 1.0
    actually_called = sum(1 for t in must_call if t in actual)
    return actually_called / len(must_call)


async def _run_one(
    task: dict,
    *,
    fixtures_dir: Path,
    provider_name: str,
    model: str,
    dry_run: bool,
) -> TaskResult:
    """Execute one task. In dry-run mode (or until provider wiring is plumbed
    end-to-end via the harness) this returns a deterministic stub result so the
    harness shape is exercisable today.
    """
    started = time.monotonic()
    task_id = task["id"]

    # Dry-run / skeleton mode: simulate that the model called must_call_tools and
    # nothing else, with a fixed-cost stub. This lets the runner be developed
    # and tested before the provider integration is wired in.
    if dry_run:
        actual_tools = list(task.get("must_call_tools", []))
        # Confirm fixtures exist for the called tools (catches mis-curated tasks)
        for tool in actual_tools:
            if _load_fixture(fixtures_dir, task_id, tool) is None:
                return TaskResult(
                    task_id=task_id,
                    correctness=None,
                    tool_efficiency=0.0,
                    completeness=0.0,
                    cost_usd=0.0,
                    latency_ms=(time.monotonic() - started) * 1000,
                    tool_calls=actual_tools,
                    error=f"missing fixture: {tool}",
                )
        return TaskResult(
            task_id=task_id,
            correctness=None,  # judge stubbed
            tool_efficiency=_score_tool_efficiency(task.get("expected_tools", []), actual_tools),
            completeness=_score_completeness(task.get("must_call_tools", []), actual_tools),
            cost_usd=0.0,
            latency_ms=(time.monotonic() - started) * 1000,
            tool_calls=actual_tools,
            error=None,
            raw_transcript="(dry-run; no provider call)",
        )

    # Live mode — drive the real provider against fixture-backed tool execution.
    return await _run_live(
        task,
        fixtures_dir=fixtures_dir,
        provider_name=provider_name,
        model=model,
        started=started,
    )


async def _run_live(
    task: dict,
    *,
    fixtures_dir: Path,
    provider_name: str,
    model: str,
    started: float,
) -> "TaskResult":
    """Execute a task against the real LLM provider with deterministic fixtures.

    The harness deliberately mirrors the production chat path (system prompt,
    full tool registry, provider factory) so baseline measurements reflect what
    real users hit — but tool execution is replaced with fixture lookup so runs
    are reproducible (eval-harness.md §5).

    Cost is computed by snapshotting the in-memory cost-ledger ring before and
    after the turn and applying pricing via the same logic as the report CLI.
    """
    import os
    from kubecraft_mcp.llm import get_provider
    from kubecraft_mcp.llm.base import (
        ChatMessage,
        ProviderError,
        TextDelta,
        ToolUseResult,
        ToolUseStart,
        TurnDone,
    )
    from kubecraft_mcp.llm.tool_bridge import (
        mcp_tools_to_anthropic,
        mcp_tools_to_openai,
    )
    from kubecraft_mcp.observability import get_cost_events
    from kubecraft_mcp.web.tool_runner import list_available_tools

    # Provider selection — respect KUBECRAFT_LLM_PROVIDER but allow override.
    if provider_name:
        os.environ["KUBECRAFT_LLM_PROVIDER"] = provider_name
    if model:
        os.environ["KUBECRAFT_LLM_MODEL"] = model

    provider = get_provider()
    if not provider.config.is_configured():
        return TaskResult(
            task_id=task["id"],
            correctness=None,
            tool_efficiency=0.0,
            completeness=0.0,
            cost_usd=0.0,
            latency_ms=(time.monotonic() - started) * 1000,
            error=f"provider {provider.config.name!r} not configured (missing API key)",
        )

    mcp_tools = list_available_tools()
    if provider.config.name == "anthropic":
        tool_defs = mcp_tools_to_anthropic(mcp_tools)
    else:
        tool_defs = mcp_tools_to_openai(mcp_tools, provider=provider.config.name)

    system_prompt = _eval_system_prompt(len(mcp_tools))
    chat_messages = [ChatMessage(role="user", content=task["prompt"])]

    task_id = task["id"]
    actual_tools: list[str] = []
    transcript_parts: list[str] = []
    turn_stop_reason: Optional[str] = None
    last_error: Optional[str] = None

    async def tool_executor(tool_name: str, arguments: dict, tool_use_id: str):
        actual_tools.append(tool_name)
        fixture = _load_fixture(fixtures_dir, task_id, tool_name)
        if fixture is None:
            return ToolUseResult(
                id=tool_use_id,
                tool_name=tool_name,
                output_text="",
                error=f"no fixture for {tool_name} in task {task_id}",
            )
        return ToolUseResult(
            id=tool_use_id,
            tool_name=tool_name,
            output_text=json.dumps(fixture, indent=2),
        )

    # Snapshot the ledger ring so we can attribute cost events to this run.
    # The runner is single-threaded so a length-based slice is safe — concurrent
    # eval runs would need session-id correlation instead.
    ledger_before = len(get_cost_events())

    try:
        async for event in provider.stream_turn(
            system_prompt=system_prompt,
            messages=chat_messages,
            tools=tool_defs,
            tool_executor=tool_executor,
        ):
            if isinstance(event, TextDelta):
                transcript_parts.append(event.text)
            elif isinstance(event, ProviderError):
                last_error = event.message
            elif isinstance(event, TurnDone):
                turn_stop_reason = event.stop_reason
                break
    except Exception as exc:
        last_error = f"provider raised: {exc}"

    # Compute cost from the ledger entries this run produced.
    ledger_events = get_cost_events()[ledger_before:]
    cost_usd = sum(_event_cost_usd_dict(_event_to_dict(ev)) for ev in ledger_events)

    transcript = "".join(transcript_parts)
    correctness: Optional[float] = None
    if not last_error:
        # Only judge runs that actually completed — partial transcripts mislead
        # the judge into "MISS" verdicts that aren't really about quality.
        correctness = await _score_correctness(task, transcript, actual_tools)

    return TaskResult(
        task_id=task_id,
        correctness=correctness,
        tool_efficiency=_score_tool_efficiency(task.get("expected_tools", []), actual_tools),
        completeness=_score_completeness(task.get("must_call_tools", []), actual_tools),
        cost_usd=cost_usd,
        latency_ms=(time.monotonic() - started) * 1000,
        tool_calls=actual_tools,
        error=last_error,
        raw_transcript=transcript,
    )


async def _score_correctness(
    task: dict,
    transcript: str,
    tool_calls: list[str],
) -> Optional[float]:
    """LLM-judge correctness scoring per eval-harness.md §3.1.

    Returns hits/total over the task's rubric points. Returns None when the
    judge is unavailable (no API key, no rubric, SDK missing) or when its
    response fails to parse — callers treat None as "uncomputed", not "zero".
    Default judge model is claude-sonnet-4-6; override via KUBECRAFT_EVAL_JUDGE_MODEL.
    """
    import os

    rubric = task.get("rubric") or []
    if not rubric:
        return None

    api_key = os.environ.get("ANTHROPIC_API_KEY")
    if not api_key:
        return None

    try:
        from anthropic import AsyncAnthropic
    except ImportError:
        return None

    judge_model = os.environ.get("KUBECRAFT_EVAL_JUDGE_MODEL", "claude-sonnet-4-6")
    rubric_block = "\n".join(f"  {i + 1}. {pt}" for i, pt in enumerate(rubric))
    tools_block = ", ".join(tool_calls) if tool_calls else "(no tools called)"
    judge_prompt = (
        f"Task prompt: {task.get('prompt', '')}\n"
        "Rubric points (each binary, judge independently):\n"
        f"{rubric_block}\n\n"
        "Model's full transcript:\n"
        f"Tool calls invoked: {tools_block}\n"
        "Final answer:\n"
        f"{transcript or '(empty)'}\n\n"
        "For each rubric point output exactly one line in the format:\n"
        '  "<n>: HIT — <one-sentence justification>"\n'
        "or\n"
        '  "<n>: MISS — <one-sentence justification>"\n'
        "Do not output anything else."
    )

    try:
        client = AsyncAnthropic(api_key=api_key)
        msg = await client.messages.create(
            model=judge_model,
            max_tokens=1024,
            messages=[{"role": "user", "content": judge_prompt}],
        )
        text = "".join(
            getattr(b, "text", "") for b in msg.content
            if getattr(b, "type", "") == "text"
        )
    except Exception:
        return None

    return _parse_judge_response(text, len(rubric))


def _parse_judge_response(text: str, n_points: int) -> Optional[float]:
    """Parse 'N: HIT' / 'N: MISS' lines. Skipped points count as misses."""
    if n_points <= 0:
        return None
    hits = 0
    for i in range(1, n_points + 1):
        for raw in text.splitlines():
            line = raw.strip()
            if line.startswith(f"{i}:") or line.startswith(f"{i}."):
                upper = line.upper()
                # HIT before MISS so "MISS" containing "HIT" as substring (it
                # doesn't, but defensive) doesn't confuse the parse.
                if "HIT" in upper and "MISS" not in upper:
                    hits += 1
                break
    return hits / n_points


def _eval_system_prompt(tool_count: int) -> str:
    """Eval-mode system prompt — minimal, mirroring production guidance.

    Kept locally so the harness doesn't accidentally couple to copy edits in
    the production prompt. When the production prompt changes materially,
    re-baseline rather than tracking it automatically.
    """
    return (
        f"You are KubeCraft, an expert Kubernetes operator with access to {tool_count} specialized tools "
        "covering cluster discovery, workloads, diagnostics, security posture, GitOps, GPU, storage, "
        "and networking. Use tools to ground every claim in real cluster state — never guess. "
        "Cite the exact tool name and arguments you used in your response."
    )


def _event_to_dict(ev) -> dict:
    """Best-effort CostEvent → dict (handles both dataclass instances and dicts)."""
    if isinstance(ev, dict):
        return ev
    try:
        from dataclasses import asdict
        return asdict(ev)
    except Exception:
        return {}


_PRICING = {
    "claude-sonnet-4-6":          {"input": 3.00,  "output": 15.00, "cache_write": 3.75, "cache_read": 0.30},
    "claude-opus-4-7":            {"input": 15.00, "output": 75.00, "cache_write": 18.75, "cache_read": 1.50},
    "claude-haiku-4-5-20251001":  {"input": 0.80,  "output": 4.00,  "cache_write": 1.00,  "cache_read": 0.08},
    "gpt-4o":                     {"input": 2.50,  "output": 10.00, "cache_write": 0.0,   "cache_read": 1.25},
}


def _event_cost_usd_dict(ev: dict) -> float:
    model = ev.get("model", "")
    p = _PRICING.get(model)
    if p is None:
        for k, v in _PRICING.items():
            if model.startswith(k):
                p = v
                break
    if p is None:
        return 0.0
    return (
        (ev.get("input_tokens", 0) / 1_000_000) * p["input"]
        + (ev.get("cache_creation_input_tokens", 0) / 1_000_000) * p["cache_write"]
        + (ev.get("cache_read_input_tokens", 0) / 1_000_000) * p["cache_read"]
        + (ev.get("output_tokens", 0) / 1_000_000) * p["output"]
    )


def _aggregate(results: list[TaskResult]) -> dict:
    n = len(results)
    if n == 0:
        return {"count": 0}
    correctness = [r.correctness for r in results if r.correctness is not None]
    return {
        "count": n,
        "errors": sum(1 for r in results if r.error),
        "correctness_mean": statistics.fmean(correctness) if correctness else None,
        "tool_efficiency_mean": statistics.fmean(r.tool_efficiency for r in results),
        "completeness_mean": statistics.fmean(r.completeness for r in results),
        "cost_usd_total": sum(r.cost_usd for r in results),
        "latency_p50_ms": statistics.median(r.latency_ms for r in results),
        "latency_p95_ms": _percentile([r.latency_ms for r in results], 95),
    }


def _percentile(values: list[float], p: float) -> float:
    if not values:
        return 0.0
    s = sorted(values)
    k = max(0, min(len(s) - 1, int(round((p / 100) * (len(s) - 1)))))
    return s[k]


def _emit_markdown_report(aggregate: dict, results: list[TaskResult], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = [
        "# Eval harness run\n",
        f"- Tasks: {aggregate['count']}",
        f"- Errors: {aggregate.get('errors', 0)}",
    ]
    if aggregate.get("correctness_mean") is not None:
        lines.append(f"- Correctness (mean): {aggregate['correctness_mean']:.3f}")
    else:
        lines.append("- Correctness: N/A (LLM-judge not configured — see eval-harness.md Q2)")
    lines += [
        f"- Tool efficiency (mean): {aggregate['tool_efficiency_mean']:.3f}",
        f"- Completeness (mean): {aggregate['completeness_mean']:.3f}",
        f"- Cost USD (total): ${aggregate['cost_usd_total']:.4f}",
        f"- Latency: p50={aggregate['latency_p50_ms']:.0f}ms, p95={aggregate['latency_p95_ms']:.0f}ms",
        "",
        "## Per-task results\n",
        "| Task | Correctness | ToolEff | Complete | Cost | p95 ms | Tools | Error |",
        "|------|-------------|---------|----------|------|--------|-------|-------|",
    ]
    for r in results:
        c = f"{r.correctness:.2f}" if r.correctness is not None else "—"
        lines.append(
            f"| {r.task_id} | {c} | {r.tool_efficiency:.2f} | {r.completeness:.2f} | "
            f"${r.cost_usd:.4f} | {r.latency_ms:.0f} | {','.join(r.tool_calls) or '—'} | {r.error or ''} |"
        )
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


async def main_async(args) -> int:
    tasks_dir: Path = args.tasks
    fixtures_dir: Path = args.fixtures
    output: Path = args.output

    if not tasks_dir.exists():
        print(f"error: tasks dir not found: {tasks_dir}", file=sys.stderr)
        return 2

    # Eval is a CLI entry point — server.py / web/app.py startup hooks haven't
    # run, so the ledger sink isn't configured. Set it up once per invocation
    # if KUBECRAFT_COST_LEDGER is set; in --dry-run mode it's a no-op.
    if not args.dry_run:
        from kubecraft_mcp.observability import setup_cost_ledger
        setup_cost_ledger()

    task_files = sorted(p for p in tasks_dir.glob("*.json") if not p.name.startswith("_"))
    if args.task:
        task_files = [p for p in task_files if p.stem.startswith(args.task)]
        if not task_files:
            print(f"error: no task matched id prefix {args.task!r}", file=sys.stderr)
            return 2

    results: list[TaskResult] = []
    for tf in task_files:
        task = _load_task(tf)
        try:
            result = await _run_one(
                task,
                fixtures_dir=fixtures_dir,
                provider_name=args.provider,
                model=args.model,
                dry_run=args.dry_run,
            )
        except NotImplementedError as exc:
            print(f"\n{exc}\n", file=sys.stderr)
            return 3
        results.append(result)

    aggregate = _aggregate(results)
    if args.json:
        print(json.dumps({"aggregate": aggregate, "results": [asdict(r) for r in results]}, indent=2))
    else:
        _emit_markdown_report(aggregate, results, output)
        print(f"Wrote {output}")
        print(f"Aggregate: {aggregate}")
    return 0


def main(argv: Optional[list[str]] = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("--tasks", type=Path, default=TASKS_DIR_DEFAULT)
    p.add_argument("--fixtures", type=Path, default=FIXTURES_DIR_DEFAULT)
    p.add_argument("--task", help="Run only the task whose filename begins with this prefix")
    p.add_argument("--provider", default="anthropic")
    p.add_argument("--model", default="claude-sonnet-4-6")
    p.add_argument("--dry-run", action="store_true", default=True,
                   help="Use deterministic stub instead of calling the provider (default until Phase 0 owner wires live mode)")
    p.add_argument("--live", dest="dry_run", action="store_false",
                   help="Execute against the real provider — fails until plumbing is complete")
    p.add_argument("--output", type=Path, default=RESULTS_DIR_DEFAULT / "latest.md")
    p.add_argument("--json", action="store_true")
    args = p.parse_args(argv)
    return asyncio.run(main_async(args))


if __name__ == "__main__":
    raise SystemExit(main())
