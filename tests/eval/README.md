# MCP cost-optimization eval harness

Phase 0 deliverable. The single source of truth for "did this phase regress quality?"

## Layout

```
tests/eval/
├── README.md                  ← this file
├── runner.py                  ← entrypoint
├── scoring.py                 ← rubric grader (LLM-judge + deterministic)
├── tasks/                     ← task corpus (50 tasks, NN-slug.json)
│   ├── 01-list-failing-pods.json   (sample)
│   └── _archived/             ← decommissioned tasks, by deprecation date
├── fixtures/                  ← deterministic tool responses keyed by task id
│   └── 01-list-failing-pods/
│       └── list_pods.json
└── results/                   ← per-run JSON output, gitignored except phase exits
```

## Running the harness

```bash
# Run all tasks against the current code:
python -m tests.eval.runner --provider anthropic --model claude-sonnet-4-6

# Run a single task by id:
python -m tests.eval.runner --task 01-list-failing-pods

# Use a mock cluster fixture instead of a live cluster:
python -m tests.eval.runner --fixtures tests/eval/fixtures

# Emit results to a phase-tagged file:
python -m tests.eval.runner --output docs/specs/eval-results/2026-05-08-phase-0-baseline.md
```

The runner emits:

1. **Per-task scores** (correctness, tool-efficiency, cost, latency, completeness)
2. **Phase-level aggregate** (mean correctness, total cost, p50/p95 latency)
3. **Cost-ledger reference** — if `KUBECRAFT_COST_LEDGER` is set, the runner reads back the ledger entries it emitted and includes them in the result.

## Adding a task

1. Read [docs/specs/eval-harness.md](../../docs/specs/eval-harness.md) §2 (curation policy) — anonymization rules are non-negotiable.
2. Create `tasks/NN-slug.json` matching the schema in §2.
3. If the task uses cluster-state tools, add deterministic responses under `fixtures/NN-slug/<tool>.json`.
4. Run the harness once to confirm the task is well-formed (no judge errors, no fixture KeyErrors).

## Phase gates

This harness is the gate every phase exit checks against. See [docs/specs/eval-harness.md](../../docs/specs/eval-harness.md) §4 for thresholds and [docs/specs/2026-05-08-mcp-cost-optimization-design.md](../../docs/specs/2026-05-08-mcp-cost-optimization-design.md) §4–§8 for phase exits.

## Status

- [x] Skeleton (this directory)
- [x] Sample task (`01-list-failing-pods`)
- [x] Live mode wired (`--live`, default judge `claude-sonnet-4-6`, override via `KUBECRAFT_EVAL_JUDGE_MODEL`)
- [x] Cost-ledger integration (snapshot diff to attribute per-task cost)
- [ ] 50-task corpus from anonymized prod traces (curation in progress — see Q1/E1 in parent spec)
- [ ] Mock cluster fixtures generator (currently hand-authored per-task)
- [ ] LLM-judge agreement validation against 100-sample human-rated subset (E2 — required before any external benchmark)
- [ ] CI integration (Phase 4)
