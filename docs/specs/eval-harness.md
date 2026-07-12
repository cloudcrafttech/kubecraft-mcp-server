# MCP eval harness — rubric & curation policy

**Status:** Draft v0.1
**Created:** 2026-05-08
**Parent:** [docs/specs/2026-05-08-mcp-cost-optimization-design.md](2026-05-08-mcp-cost-optimization-design.md) §10

The eval harness is the single source of truth for "did this phase regress quality?" Every phase exit gate references it. This document defines the **rubric** and **task curation policy** so the corpus is reproducible, defensible, and refreshable.

---

## 1. Composition target

| Dimension | Target |
|---|---|
| Total tasks | 50 |
| Sync / single-turn | ~30 (60%) |
| Multi-turn (2–5 turns) | ~13 (25%) |
| Long-running / async-eligible | ~7 (15%) |
| Tool coverage | Every Wave 1–3 tool exercised ≥1×; Wave 4–8 best-effort |
| Hard / multi-tool tasks | ≥10 require ≥3 tool calls |
| "Needs unfiltered toolset" subsuite | 5 tasks where dynamic tool filtering is expected to fail without a fallback path |
| Long-context subsuite | 5 tasks where rolling-summary truncation could lose critical detail |
| Anonymization | 100% — no real cluster names, namespaces, IPs, or customer identifiers |

If you can't meet a target without compromising anonymization, lower the target rather than ship identifiable data.

## 2. Task curation policy

### Sources (in order of preference)

1. **Anonymized real production traces** from kubecraft-cloud (preferred — captures real intent distribution).
2. **Internal eng/support/sales prompts** that exercise specific tools.
3. **Synthetic prompts** authored against the [README](../../README.md) tool inventory — only when 1 and 2 underrepresent a tool.

### Anonymization rules (non-negotiable)

- Cluster names → `cluster-a`, `cluster-b`, …
- Namespaces → `ns-team-payments`, `ns-team-search`, … (preserve role hint, not identity)
- Pod / deployment names → `app-foo-1`, `app-bar-2`, … (preserve workload class)
- IPs → `10.0.x.y` placeholders
- Customer / tenant IDs → `tenant-{n}`
- Image registries → `registry.example.com/...`
- No internal URLs, JIRA tickets, customer names, or unredacted error messages.

### Task file format

Each task lives in `tests/eval/tasks/{NN}-{slug}.json`:

```json
{
  "id": "01-list-failing-pods",
  "category": "incident-triage",
  "mode": "sync",
  "prompt": "Which pods in ns-team-payments are not Ready right now?",
  "expected_tools": ["list_pods"],
  "must_call_tools": ["list_pods"],
  "rubric": [
    "Identifies non-Ready pods (or correctly states all are Ready).",
    "References the correct namespace.",
    "Does not invent pod names not present in tool output."
  ],
  "max_turns": 1,
  "max_tool_calls": 3,
  "timeout_seconds": 60
}
```

Field semantics:

- `expected_tools` — set the curator believes the model *should* invoke. Eval scores for tool efficiency relative to this set.
- `must_call_tools` — strict subset. If the model doesn't call any of these, the run fails the **completeness** rubric automatically.
- `rubric` — 3–5 scoring points, each independently checkable. Avoid soft phrasing like "good summary"; prefer "names X" or "does not invent Y".
- `max_*` and `timeout_seconds` — hard ceilings. Exceeding them fails the run regardless of correctness.

### Refresh cadence

- **Every 2 phase exits** (so ~once a quarter): refresh from anonymized prod traces. Replace bottom-quintile tasks (lowest discriminating power based on phase-to-phase score variance) with new ones from current production distribution.
- **On any new tool category landing** (e.g., new Wave 4 tool): add ≥1 task per new tool within 2 weeks.
- **Decommission policy:** when a tool is removed from the server, archive its tasks under `tests/eval/tasks/_archived/` with a deprecation date.

## 3. Scoring rubric

Five dimensions. **No single dimension is collapsible into a total** — phase gates check each independently.

### 3.1 Correctness (0–1)

```
correctness = (rubric_points_hit / rubric_points_total)
```

Scored by **LLM-judge** running Sonnet 4.6 with this prompt template:

```
Task prompt: <task.prompt>
Rubric points (each binary, judge independently):
  1. <task.rubric[0]>
  2. <task.rubric[1]>
  ...

Model's full transcript (text + tool calls + tool results + final answer):
<transcript>

For each rubric point output exactly: "1: HIT" or "1: MISS" with one-sentence justification.
```

Manual spot-check the first 100 LLM-judge runs to validate agreement with human raters. If agreement <90% on any rubric point, rewrite the rubric point — don't change the judge.

### 3.2 Tool efficiency (0–1)

```
tool_efficiency = max(0, 1 - max(0, calls - len(expected_tools)) / len(expected_tools))
```

Penalizes over-calling. Returns 1.0 if the model called exactly `expected_tools` or fewer (still hitting `must_call_tools`); decays linearly past that.

### 3.3 Cost (USD, lower is better)

Sourced from the cost ledger ([observability.py](../../kubecraft_mcp/observability.py)) for the duration of the run. Reported as raw USD; phase gates compare against baseline.

### 3.4 Latency (ms, p50 + p95)

Wall-clock end-to-end. Phase gates use **p95** (so a slow tail fails even when median is fine).

### 3.5 Completeness (0–1)

```
completeness = (must_call_tools_actually_called / must_call_tools_total)
```

If `must_call_tools` is empty, completeness defaults to 1.0 contingent on correctness ≥0.6 (model produced *some* answer; not silent).

## 4. Phase gating thresholds

Per the parent spec §4–§8. Defaults — adjust as Phase 0 baseline reveals real distributions.

| Phase exit | Cost | Quality (correctness) | Latency p95 | Completeness |
|---|---|---|---|---|
| Phase 1 → 2 | ≥30% reduction vs baseline | within −2% | ≤110% baseline | within −1% |
| Phase 2 → 3 | ≥40% input-token reduction | within −3% | ±10% baseline | within −2% |
| Phase 3 → 4 | ≥25% additional vs Phase 2 | within −3% | ±15% baseline | within −2% |
| Phase 4 ship | ≥20% additional async-eligible | within −1% | sync within Phase 3 | within −1% |

A phase **fails** if any single column regresses past threshold, even if others over-deliver.

## 5. Reproducibility

- **Seeded:** every run uses the same `KUBECRAFT_EVAL_SEED` (default `0`). Tools that depend on cluster state (e.g., `list_pods`) run against a **mock cluster fixture** in `tests/eval/fixtures/` — deterministic responses keyed on the prompt id.
- **Pinned:** SDK versions (anthropic, openai, mcp) are pinned in `tests/eval/requirements.lock`. Bumping a pin requires a re-baseline run.
- **Stored runs:** every published phase result is committed to `docs/specs/eval-results/YYYY-MM-DD-phase-N.md` with the JSON output.

## 6. Open questions

| # | Question | Affects |
|---|---|---|
| E1 | Owner — eng or PM team? | Curation throughput |
| E2 | LLM-judge model: Sonnet 4.6 (current default) or Opus 4.7? | Agreement rate vs cost of judging |
| E3 | Mock cluster fixtures: hand-authored vs recorded from real cluster? | Reproducibility vs realism |
| E4 | Long-context subsuite: how is "long" defined — token count or turn count? | Subsuite design |

**Note on E2:** Sonnet 4.6 is wired as the default judge in `tests/eval/runner._score_correctness`. Override via `KUBECRAFT_EVAL_JUDGE_MODEL`. Validate against ≥100 human-rated samples before publishing any externally-facing benchmark; if agreement <90% on any rubric point, rewrite the rubric — don't change the judge default.

## 7. Out of scope

- **User satisfaction** — measured separately via beta cohort survey, not the harness.
- **Production drift** — handled by ledger-based alerts in Phase 4, not eval.
- **Adversarial / red-team prompts** — separate security workstream.

---

## See also

- Parent program design: [2026-05-08-mcp-cost-optimization-design.md](2026-05-08-mcp-cost-optimization-design.md)
- Cost ledger implementation: [kubecraft_mcp/observability.py](../../kubecraft_mcp/observability.py)
- Report CLI: [scripts/cost_ledger_report.py](../../scripts/cost_ledger_report.py)
- Harness skeleton: [tests/eval/](../../tests/eval/)
