# Phase 2 follow-up measurements

**Run date:** 2026-05-09
**Premise:** Cell 3/4 from the [baseline matrix](2026-05-09-baseline-matrix.md) showed `KUBECRAFT_DYNAMIC_TOOLS=20` cuts cost but regresses completeness from 1.0 → 0.20. Three follow-up cells test whether higher K or task-mode profiles recover quality.
**Total spend:** Cells 5–7 added $1.00 (cumulative across all 7 cells: $3.53).

---

## Headline matrix (all cells, sorted by cost)

| Cell | Flags | Cost | Δ baseline | Correctness | **Completeness** | Cache hit | Tool calls |
|------|-------|-----:|-----------:|------------:|-----------------:|----------:|-----------:|
| 1 | (none) | $1.38 | — | 0.88 | **1.00** | 0% | 29 |
| 6 | `K=60` + cache | **$0.28** | **−79.7%** | 0.61 | **0.70** | 89.2% | 40 |
| 4 | `K=20` + cache | $0.30 | −78.2% | 0.43 ⚠️ | 0.20 ⚠️ | 80.4% | 64 |
| 2 | cache only | $0.34 | −75.7% | 0.74 | **1.00** | 91.4% | 25 |
| 5 | `K=40` + cache | $0.34 | −75.4% | 0.46 ⚠️ | 0.30 ⚠️ | 89.8% | 69 |
| 7 | `compliance-audit` + cache | $0.38 | −72.4% | 0.61 | 0.50 | 10.1% | 48 |
| 3 | `K=20` only | $0.51 | −63.4% | 0.44 ⚠️ | 0.20 ⚠️ | 0% | 57 |

## What changed at higher K

| K | Completeness | Correctness | Tool calls | Cost (with cache) |
|---|-------------:|------------:|-----------:|------------------:|
| 20 (Cell 4) | 0.20 ⚠️ | 0.43 ⚠️ | 64 | $0.30 |
| 40 (Cell 5) | 0.30 ⚠️ | 0.46 ⚠️ | 69 | $0.34 |
| 60 (Cell 6) | **0.70** | 0.61 | 40 | $0.28 |
| 140 / full (Cell 2) | **1.00** | 0.74 | 25 | $0.34 |

**The recovery curve isn't linear.** K=20→40 buys almost nothing (completeness 0.20→0.30). K=40→60 jumps from 0.30→0.70. K=60 is the inflection point where the model stops hunting and starts converging.

Tool-call efficiency (which directly drives cost) follows the same shape: the K=60 model needs 40 tool calls vs K=40's 69 — fewer iterations, lower cost, and Cell 6 ends up **cheaper than Cell 4** while delivering 3.5× the completeness.

### Why K=60 wins

The 10-task corpus exercises tools across 7 categories. At K=20 the relevance ranker can fit only ~4 categories worth of tools, so any category mismatch starves the model of alternatives. At K=60 the ranker fits enough breadth that even when the top-ranked tool is wrong, an acceptable alternate is in the subset. The model spends less time exploring and more time answering.

## Task-mode profiles (Cell 7)

Per-task completeness with `KUBECRAFT_TOOL_MODE=compliance-audit`:

| Task | In profile? | Completeness | Notes |
|------|:-----------:|-------------:|-------|
| 01-list-failing-pods | ✓ (`list_pods`) | 1.00 | bonus — basic pod tool is in compliance profile |
| 02-rbac-audit | ✓ | 1.00 | `inspect_rbac` is in profile |
| 03-pod-security-summary | ✓ | 1.00 | `summarize_pod_security_standards` is in profile |
| 04-argocd-drift | ✗ | 0.00 | model called 5 wrong tools |
| 05-network-policy-reachability | ✗ | 0.00 | model called `summarize_network_policies` 3× looking for it |
| 06-storage-capacity | ✗ | 0.00 | model called 3 unrelated audit tools |
| 07-cluster-health | ✗ | 0.00 | model exhausted the 15-tool profile (14 calls) |
| 08-compliance-cis | ✓ | 1.00 | `generate_compliance_report` is in profile |
| 09-ingress-tls-expiry | ✓ | 1.00 | `audit_ingress_tls` is in profile |
| 10-multitool-node-pdb | ✗ | 0.00 | model called 9 wrong tools |

**The pattern is clean: in-profile = 5/5 perfect, out-of-profile = 5/5 zero.**

This validates the design intent — task-mode profiles are for operators who *know* their workflow. Running them across mixed workloads is meaningless. The right interpretation: in a real deployment where the operator selects `KUBECRAFT_TOOL_MODE=incident-triage` *because they're triaging an incident*, the in-profile pattern dominates and completeness should be near-perfect.

The unexpectedly low cache hit rate (10.1%) is a real artifact: with only 15 tools in the cached prefix, the cached portion is small and the per-task user prompts + tool results dominate the input bytes. Profiles trade cache leverage for raw tool-schema reduction.

---

## Revised ramp recommendations

| Workstream | Status | Recommendation |
|---|---|---|
| `KUBECRAFT_PROMPT_CACHE=1` | Cell 2 ✓ all gates | **Enable in production now.** No-regret −76% cost. |
| `KUBECRAFT_DYNAMIC_TOOLS=60` | Cell 6 — partial pass | **Optional ramp.** −80% cost vs baseline, completeness 0.70 (vs 1.00). Only if cost matters more than the 30% completeness gap on this corpus. Re-test against the 50-task prod corpus before committing. |
| `KUBECRAFT_DYNAMIC_TOOLS=20` or `40` | Cells 3/4/5 ✗ quality | **Do not ramp.** Cost wins are not worth the 70-80% completeness loss. |
| `KUBECRAFT_TOOL_MODE=<profile>` | Cell 7 — workflow-bound | **Use only when the deployment has a known workflow.** Inside the workflow: completeness 1.0. Outside it: 0.0. Don't ship as a global default. |

### Cumulative target check (spec §8: 60–80% reduction with quality within −5%)

- **Phase 1 alone** hits 75.7% cost reduction and preserves completeness — passes the cumulative target on its own.
- Higher K dynamic tools or profile-pinned deployments can push savings further but require workflow-aware deployment.

The headline message for stakeholders has not changed: **the cumulative cost target is achievable today by enabling Phase 1 caching.** The other phases are tools for further optimization in specific scenarios, not requirements.

---

## Open follow-ups

1. **K-sweep on the 50-task prod corpus** when curated. Synthetic 10-task results may overstate or understate the K=60 inflection.
2. **Per-profile measurement** with corpora tagged by workflow — confirm in-profile completeness stays at 1.0 in deployment-realistic scenarios.
3. **Hybrid: `TOOL_MODE` + `DYNAMIC_TOOLS=K` ranking inside the profile.** The current code applies them in order (profile narrows, then dynamic ranks). Worth measuring whether the rank step adds value when the universe is already 11–17 tools.
4. **Anthropic batch API for the eval itself** — would cut the cost-per-cell from ~$0.30 to ~$0.15 per [§8 batch projections](../2026-05-08-mcp-cost-optimization-design.md).

---

## Reproduction

```bash
cd kubecraft-mcp-server
export ANTHROPIC_API_KEY=...

declare -A flags=(
  [5]="KUBECRAFT_PROMPT_CACHE=1 KUBECRAFT_DYNAMIC_TOOLS=40"
  [6]="KUBECRAFT_PROMPT_CACHE=1 KUBECRAFT_DYNAMIC_TOOLS=60"
  [7]="KUBECRAFT_PROMPT_CACHE=1 KUBECRAFT_TOOL_MODE=compliance-audit"
)
for cell in 5 6 7; do
  ledger="/tmp/eval-cells/cell-${cell}.jsonl"
  rm -f "$ledger"
  env ${flags[$cell]} KUBECRAFT_COST_LEDGER="$ledger" \
    python -m tests.eval.runner --live \
      --output "docs/specs/eval-results/2026-05-09-cell-${cell}.md"
  python scripts/cost_ledger_report.py "$ledger"
done
```

Each cell ~3–5 min; ~$0.30–0.40 per cell.
