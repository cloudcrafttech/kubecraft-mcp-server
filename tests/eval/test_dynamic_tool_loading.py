"""Recall + behavior tests for Phase 2 dynamic tool loading.

These are not part of the live eval harness — they're standalone unit tests
that protect the ranking algorithm against regressions and document expected
recall against the curated task corpus.

See:
    tests/eval/tasks/                 — task corpus (drives the recall test)
    kubecraft_mcp/llm/tool_selector.py — the ranker under test
    docs/specs/2026-05-08-mcp-cost-optimization-design.md §6
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from kubecraft_mcp.llm.tool_selector import (
    _classify_prompt,
    _stem,
    _tokenize,
    select_tools_dynamic,
)
from kubecraft_mcp.web.tool_runner import list_available_tools

TASKS_DIR = Path(__file__).resolve().parent / "tasks"


# ── Tokenizer fixtures ─────────────────────────────────────────────────────────

@pytest.mark.parametrize("text,expected", [
    ("PVCs over 85%", ["pvc", "over", "85"]),                          # acronym plural fold
    ("NetworkPolicies blocking", ["network", "policie", "blocking"]),  # camelCase split
    ("Show me the CRDs", ["me", "crd"]),                               # 'show' is a stopword? no — keep visible
    ("kubernetes pods", ["pod"]),                                      # 'kubernetes' is a stopword
])
def test_tokenizer_handles_real_operator_phrasing(text, expected):
    """Tokenizer must split CamelCase, fold acronym plurals, and apply stopwords."""
    assert _tokenize(text) == expected


@pytest.mark.parametrize("token,expected", [
    ("pods", "pod"),
    ("classes", "classe"),    # naive stemmer accepts; not perfect but predictable
    ("class", "class"),       # too short to stem
    ("pvc", "pvc"),           # too short, no change
    ("ss", "ss"),             # 'ss' suffix protected
])
def test_stemmer_trailing_s(token, expected):
    assert _stem(token) == expected


# ── Selection invariants ───────────────────────────────────────────────────────

def test_k_zero_returns_empty():
    tools = list_available_tools()
    assert select_tools_dynamic(tools, "anything", k=0) == []


def test_k_geq_total_returns_full():
    tools = list_available_tools()
    assert len(select_tools_dynamic(tools, "anything", k=len(tools) + 10)) == len(tools)


def test_no_prompt_falls_back_to_core_plus_priority():
    tools = list_available_tools()
    sub = select_tools_dynamic(tools, "", k=12)
    assert len(sub) == 12
    # With no prompt, core-discovery tools should dominate.
    names = {t.name for t in sub}
    assert "list_pods" in names
    assert "list_namespaces" in names


def test_reduces_payload_substantially():
    """Sanity check that K=12 produces a meaningful tool-schema reduction."""
    tools = list_available_tools()
    full_size = sum(len(json.dumps(
        {"n": t.name, "d": t.description or "", "s": t.inputSchema}, default=str
    )) for t in tools)
    sub = select_tools_dynamic(tools, "Show me failing pods", k=12)
    sub_size = sum(len(json.dumps(
        {"n": t.name, "d": t.description or "", "s": t.inputSchema}, default=str
    )) for t in sub)
    # Expect at least 80% reduction at K=12 vs the 140-tool baseline.
    assert sub_size < full_size * 0.20, (
        f"K=12 payload {sub_size} should be <20% of full {full_size}"
    )


# ── Recall against the curated eval corpus ─────────────────────────────────────

def _load_corpus() -> list[dict]:
    return [json.loads(p.read_text()) for p in sorted(TASKS_DIR.glob("*.json"))]


def _evaluable_corpus(tools) -> list[dict]:
    """Corpus tasks whose must_call_tools are all present in the current build.

    Open-core note: the Community build ships only the 73 Free tools, so corpus
    tasks targeting Pro tools (compliance, cluster-health, storage-capacity, …)
    are not recallable there. Recall is only meaningful for installed tools, so
    those tasks are excluded until kubecraft-mcp-pro is layered on — at which
    point all 140 tools resolve and the full corpus is evaluated.
    """
    available = {t.name for t in tools}
    out = []
    for task in _load_corpus():
        must_call = set(task.get("must_call_tools") or [])
        if must_call.issubset(available):
            out.append(task)
    return out


@pytest.mark.parametrize("k,min_recall", [
    (20, 0.90),  # at K=20 we expect ≥90% recall
    (12, 0.85),  # at K=12, ≥85%; documented K=12:9/10 with current corpus
    (8,  0.80),
])
def test_recall_against_eval_corpus(k, min_recall):
    """The dynamic top-K must contain each task's must_call_tools at the
    documented recall threshold.

    These thresholds reflect the 2026-05-08 baseline. If a corpus refresh or
    algorithm change drops recall, this test fails — investigate before
    accepting the regression. See docs/specs/eval-harness.md §4 for phase
    gate thresholds.
    """
    tools = list_available_tools()
    corpus = _evaluable_corpus(tools)
    hits = 0
    misses: list[str] = []
    for task in corpus:
        must_call = set(task.get("must_call_tools") or [])
        if not must_call:
            hits += 1
            continue
        sub = select_tools_dynamic(tools, task["prompt"], k=k)
        names = {t.name for t in sub}
        if must_call.issubset(names):
            hits += 1
        else:
            misses.append(f"{task['id']}: missing {must_call - names}")
    recall = hits / len(corpus)
    assert recall >= min_recall, (
        f"K={k}: recall {recall:.2f} below threshold {min_recall}. "
        f"Misses:\n  " + "\n  ".join(misses)
    )


def test_known_recall_failure_documented():
    """Lock in the documented K=12 failure mode so silent regressions can't sneak in.

    Task 05 (network-policy-reachability) is a known ambiguous prompt — the
    ranker prefers ``simulate_pod_reachability`` over ``analyze_network_reachability``
    because the prompt mentions 'pods' twice. Both are valid tools for the
    question. If this list grows, investigate; if it shrinks, update the test
    and celebrate.
    """
    tools = list_available_tools()
    corpus = _evaluable_corpus(tools)
    misses: list[str] = []
    for task in corpus:
        must_call = set(task.get("must_call_tools") or [])
        if not must_call:
            continue
        sub = select_tools_dynamic(tools, task["prompt"], k=12)
        if not must_call.issubset({t.name for t in sub}):
            misses.append(task["id"])
    # Document the known-failure set explicitly. Task 05 targets a Pro tool
    # (analyze_network_reachability), so it is only evaluable — and only a known
    # failure — when kubecraft-mcp-pro is installed. In a Free-only build the
    # set is empty.
    known = {"05-network-policy-reachability"}
    available_ids = {t["id"] for t in corpus}
    assert set(misses) == (known & available_ids), (
        f"K=12 known-failure set changed. Expected {known & available_ids}, "
        f"now {misses}. If algorithm improved, tighten this assertion."
    )
