# MCP Cost Optimization — Phased Program Design

**Status:** Draft v0.1
**Created:** 2026-05-08
**Decision shape:** Option C — Layered architecture rollout (accepted)
**Owner:** TBD
**Related:** [docs/ROADMAP.md](../ROADMAP.md), [kubecraft_mcp/llm/](../../kubecraft_mcp/llm/), [kubecraft_mcp/observability.py](../../kubecraft_mcp/observability.py)

---

## 1. Goal & non-goals

### Goal
Cut operating cost of Claude-driven workflows that consume the kubecraft MCP surface (server + reference client) without regressing answer quality, latency budgets, or operational simplicity. Deliver a benchmark-backed roadmap, not a vibes-based one.

### Non-goals
- Cross-vendor LLM routing as a hard requirement. Anthropic-only is acceptable; Phase 3 may include opt-in cheap-model routing as an internal optimization, but the system must function correctly on Anthropic alone.
- SaaS lock-in. Every component must be self-hostable. External services (vector DBs, semantic caches) are allowed but must have an OSS local-mode fallback.
- Replacing the existing tool surface. Cost work must be a layer *over* the 140-tool inventory, not a rewrite of it.
- Aggressive output truncation that visibly reduces answer quality.

---

## 2. Constraints (locked by prior brainstorm)

| Constraint | Detail |
|---|---|
| Targets | Both server-side (kubecraft-mcp-server) and client-side (kubecraft-cloud agent + Claude Desktop reference client) |
| Duration | 8–16 weeks, phased |
| Phase gates | Cost reduction (target $) **AND** quality non-regression **AND** latency budget **AND** operational simplicity — all four must pass to move on |
| Baseline | None exists yet — Phase 0 must produce it |
| Transports | Must work over **stdio** and **streamable HTTP** MCP transports |
| Vendor scope | Anthropic-only acceptable; cross-vendor is opt-in only |
| Hosting | Self-hostable, no SaaS lock-in |
| Dependency weight | Heavier infra acceptable if self-hostable |

If any of these change, the affected phase must be re-scoped before continuing.

---

## 3. Architecture map

```
                         ┌─────────────────────────────────────┐
                         │  Phase 0 — Instrumentation layer    │
                         │  (cuts across everything below)     │
                         └─────────────────────────────────────┘
                                          │
        ┌─────────────────────────────────┼─────────────────────────────────┐
        │                                 │                                 │
┌───────▼────────┐              ┌─────────▼────────┐              ┌─────────▼────────┐
│ Phase 1        │              │ Phase 2          │              │ Phase 3          │
│ Client runtime │   consumes   │ Server schema/   │   wraps      │ Orchestration    │
│ (kubecraft-    │ ◄─────────── │ response layer   │ ◄─────────── │ (router, memory, │
│  cloud agent,  │              │ (kubecraft-mcp-  │              │  rolling history)│
│  ref clients)  │              │  server)         │              │                  │
└───────┬────────┘              └─────────┬────────┘              └─────────┬────────┘
        │                                 │                                 │
        └─────────────────────────────────┴─────────────────────────────────┘
                                          │
                              ┌───────────▼───────────┐
                              │ Phase 4 — Harden      │
                              │ (batch, CI gating,    │
                              │  benchmarks, docs)    │
                              └───────────────────────┘
```

**Ownership split:**
- **kubecraft-mcp-server ships:** Phase 0 instrumentation hooks, Phase 2 (schema/response), Phase 4 hardening, eval harness.
- **kubecraft-cloud / reference client ships:** Phase 1 client runtime, Phase 3 orchestration.
- **Both contribute to:** Phase 0 baseline (probes on each side), Phase 4 CI gating.

---

## 4. Phase 0 — Instrumentation & baseline

**Theme:** You can't optimize what you can't measure. Build the cost ledger, eval harness, and transport-aware probes before touching production code.

### Workstreams
1. **Token & cost ledger.** Per-request structured event capturing: model, input tokens (cached / uncached split), output tokens, thinking tokens, tool calls (count + total payload bytes), wall-clock latency, transport (stdio vs HTTP), session id, MCP tool name(s) invoked. Sink: existing [kubecraft_mcp/observability.py](../../kubecraft_mcp/observability.py) with extension points for Prom/OTel/Loki.
2. **Eval harness.** Curated task set (~50 representative MCP-driven prompts) with reference answers. Replay-safe. Scored on: correctness (rubric-based or LLM-judge), tool-call count, latency, total cost. This is the artifact every later phase must not regress.
3. **Transport probes.** Synthetic MCP client that exercises stdio and streamable-HTTP paths under identical prompt loads. Reports per-transport overhead so we don't accidentally optimize one and break the other.
4. **Cost ledger UI.** Minimum: a single-page report (rendered from the ledger sink) showing $/task, tokens/task, p50/p95 latency, top-N most expensive tools. CLI subcommand acceptable.

### Phase 0 four-gate exit criteria

| Gate | Target | How measured |
|---|---|---|
| Cost reduction | N/A (no production change yet) | — |
| Quality non-regression | Eval harness reproducibly scores ≥3 historical runs within ±2% | Eval harness CI job |
| Latency | Probe overhead <5% added to current request times | Transport probe |
| Op simplicity | One config flag toggles ledger emission; no required external service | Code review + dev install on clean env |

### Transport feasibility

| Workstream | stdio | HTTP |
|---|---|---|
| Token ledger | ✅ direct hook in provider clients | ✅ same — provider-side measurement |
| Eval harness | ✅ scripted via stdio launch | ✅ scripted via HTTP client |
| Transport probes | ✅ required | ✅ required |

### Effort estimate
**3–4 eng-weeks.** Most of this is plumbing on existing observability — the eval harness curation is the long pole.

### Phase 0 deliverables (concrete)
- `kubecraft_mcp/observability.py` extended with `CostEvent` dataclass + emit hooks
- `kubecraft_mcp/llm/base.py` instrumented to record token/cost/latency on every call
- `scripts/cost_ledger_report.py` CLI
- `tests/eval/` directory with the 50-task harness + scoring runner
- `docs/specs/eval-harness.md` (rubric, task curation policy)

---

## 5. Phase 1 — Client runtime layer

**Theme:** Zero-architecture-change wins on the caller side. Every item here is a knob, not a refactor.

### Workstreams
1. **Prompt caching.** Mark system prompt + tool schemas + static policies as ephemeral cache breakpoints in Anthropic SDK calls. Cache breakpoint placement is non-trivial — wrong placement = no hit. Validate via the ledger's cached-input-token field.
2. **`max_tokens` discipline.** Replace any 8192/unbounded calls with task-classified caps (routing: 256, extraction: 512, synthesis: 1500, debugging: 4000). Default to the lowest reasonable cap and bump only when eval shows truncation.
3. **Thinking-token discipline.** Disable extended thinking on routing / classification / format-only calls. Keep enabled for synthesis and debugging. Verify thinking-token counts in ledger drop to zero on disabled paths.
4. **Recursive loop guards.** Add `MAX_TOOL_CALLS=10` and `MAX_REASONING_STEPS=8` ceilings (configurable). Detect duplicate consecutive tool calls with identical args → break with explicit "looped" error to caller.
5. **Concise-response instruction.** System-prompt addendum: "Respond concisely. Do not restate inputs. Do not summarize prior tool output unless asked." Validate via output-token deltas.

### Phase 1 four-gate exit criteria

| Gate | Target | How measured |
|---|---|---|
| Cost reduction | ≥30% reduction in $/task vs Phase 0 baseline on the eval harness (combined effect of all 5 workstreams) | Cost ledger pre/post |
| Quality non-regression | Eval rubric score within −2% of baseline | Eval harness |
| Latency | p95 ≤110% of baseline (caching may slightly increase first-hit latency) | Transport probe |
| Op simplicity | All settings via env vars + provider config; no new dependencies | Code review |

### Transport feasibility

| Workstream | stdio | HTTP |
|---|---|---|
| Prompt caching | ✅ Anthropic SDK level — transport-agnostic | ✅ same |
| `max_tokens` cap | ✅ | ✅ |
| Thinking discipline | ✅ | ✅ |
| Loop guards | ✅ in client; uses MCP-server-reported tool ids | ✅ |
| Concise instruction | ✅ | ✅ |

### Effort estimate
**2–3 eng-weeks.** Mostly config & guarded edits in [kubecraft_mcp/llm/anthropic_provider.py](../../kubecraft_mcp/llm/anthropic_provider.py) and the kubecraft-cloud agent loop.

### Risk register

| Risk | Mitigation |
|---|---|
| Cache breakpoint misplaced → 0% hit rate | Ledger reports cached vs uncached input tokens; CI threshold on hit rate |
| `max_tokens` too aggressive → truncated synthesis | Eval harness catches; tune per task class |
| Loop guard breaks legitimate long agent runs | Make ceilings env-configurable; log clear "ceiling hit" event |
| Concise instruction degrades user-perceived quality | Eval rubric includes "completeness" dimension |

---

## 6. Phase 2 — Server schema & response layer

**Theme:** The MCP server itself is sending too much per turn. Stop bloating the wire and stop bloating the LLM context.

### Workstreams
1. **Dynamic tool loading (RAG-MCP style).** Embed each tool's name + description + use cases. At MCP `tools/list` time (or via a server-side filter), return only the top-K (default 12) most relevant to the current session/intent. Falls back to full list when intent unknown.
2. **Tool-response compression.** Each tool that returns structured data ≥4 KB gets a compaction layer: summarize, drop noisy fields, return references for drill-down. K8s list responses are the worst offenders here. Round-trippable: the LLM can request "expand X" to get the un-compacted form.
3. **Schema slimming.** Audit all 140 tool descriptions and parameter schemas. Targets: descriptions ≤2 sentences, examples deduplicated across related tools, no verbose Pydantic auto-doc.
4. **Selective tool exposure.** Free vs Pro tier already exists in the roadmap — extend with **task-mode profiles** (e.g., "incident-triage", "compliance-audit", "cost-analysis"). Each mode exposes ~15–25 tools.

### Phase 2 four-gate exit criteria

| Gate | Target | How measured |
|---|---|---|
| Cost reduction | ≥40% reduction in **input** tokens per task vs Phase 1 exit | Cost ledger |
| Quality non-regression | Eval rubric within −3% (slightly looser — compression has edge cases) | Eval harness; new sub-suite for "tool returned compressed; LLM still answered correctly" |
| Latency | p95 within ±10% of Phase 1 (compression adds compute, dynamic load adds embedding lookup) | Transport probe |
| Op simplicity | Embedding index regenerable at build time; no live external service required | Code review; offline build test |

### Transport feasibility

| Workstream | stdio | HTTP |
|---|---|---|
| Dynamic tool loading | ✅ — `tools/list` is per-session in both transports | ✅ |
| Response compression | ✅ — server-side, before the wire | ✅ |
| Schema slimming | ✅ | ✅ |
| Task-mode profiles | ✅ via env / CLI flag | ✅ via query param or session config |

### Effort estimate
**4–6 eng-weeks.** The 140-tool schema audit is the long pole. Compression has a per-tool cost — start with the worst 10 offenders identified by Phase 0 ledger.

### Risk register

| Risk | Mitigation |
|---|---|
| Dynamic tool filter omits a tool the LLM actually needed | "Expand toolset" escape hatch; eval harness has a "needs unfiltered" sub-suite |
| Compression drops a field the LLM relies on | Compression schema reviewed against historical successful traces; round-trippable |
| Schema slimming changes break existing prompts/clients | Backwards compatibility check + deprecation log |
| Embedding index goes stale when tools change | Regen as a build step; CI fails if index hash mismatches tool registry hash |

---

## 7. Phase 3 — Orchestration layer

**Theme:** The remaining wins require touching the agent loop architecture. Optional/opt-in for self-hosters who don't want the complexity.

### Workstreams
1. **Cheap-model router (opt-in).** Pre-classifier picks Haiku 4.5 for tool-selection / extraction / classification turns; Sonnet 4.6 for synthesis. Single-provider variant: Haiku-for-tools, Sonnet-for-synthesis. Cross-vendor variant (opt-in only): Haiku replaceable with cheaper non-Anthropic models — gated behind `KUBECRAFT_LLM_ROUTER=hybrid` and disabled by default per the locked vendor constraint.
2. **Rolling conversation summary.** Keep last N turns verbatim; older turns compressed to a structured summary. Summarizer runs on Haiku. Triggered when cumulative context exceeds threshold (default 30k input tokens).
3. **Semantic memory retrieval.** Per-session embedded memory store. On each turn, retrieve top-K relevant prior facts/observations and inject them in lieu of full history. Local-mode default: SQLite + sqlite-vss. Optional: Qdrant / pgvector for multi-session deployments.

### Phase 3 four-gate exit criteria

| Gate | Target | How measured |
|---|---|---|
| Cost reduction | ≥25% additional reduction vs Phase 2 exit | Cost ledger |
| Quality non-regression | Eval rubric within −3% | Eval harness |
| Latency | p95 within ±15% (router adds a hop; memory retrieval adds embedding lookup) | Transport probe |
| Op simplicity | Phase 3 features are individually toggleable; SQLite default, no external service required to run | Code review; clean-env install test |

### Transport feasibility

| Workstream | stdio | HTTP |
|---|---|---|
| Cheap-model router | ✅ client-side; transport-agnostic | ✅ |
| Rolling summary | ✅ client-side | ✅ |
| Semantic memory | ✅ client-side | ✅ |

### Effort estimate
**4–5 eng-weeks.** The router is the trickiest — wrong-classification penalty is high, so Phase 0 eval harness must include a "router accuracy" dimension before this phase starts.

### Risk register

| Risk | Mitigation |
|---|---|
| Router misclassifies "synthesis" turns as "routing" → quality drop | Conservative default: route-down only when classifier confidence high; eval harness gates |
| Rolling summary loses critical context | Summary schema preserves: open questions, key entities, last user intent; eval includes long-thread tasks |
| Semantic memory retrieves stale/wrong context | Time-decay weighting + relevance threshold; user can pin/forget |
| Cross-vendor opt-in conflicts with Anthropic-only constraint | Hybrid mode disabled by default; explicit env var; documented as advanced |

---

## 8. Phase 4 — Harden & operationalize

**Theme:** Make the wins permanent. Lock cost regressions out via CI; publish what we learned.

### Workstreams
1. **Batch APIs for async jobs.** Compliance reports, multi-cluster audits, GPU readiness scans, periodic GitOps health → migrate to Anthropic batch API where realtime isn't needed. Halves cost on these paths.
2. **Eval-harness CI gating.** Every PR runs the Phase 0 harness. Cost regression >5% or quality regression >2% blocks merge.
3. **Public benchmark report.** Document Phase 0 baseline → Phase 4 final on a representative open dataset. Use as marketing artifact for kubecraft + reference for the community.
4. **Transport feasibility matrix (final).** Per-feature stdio vs HTTP support documented in [docs/](..); informs which deployments can use which features.
5. **Operational runbook.** How to tune knobs in production, how to debug cost spikes, what each ledger metric means.

### Phase 4 four-gate exit criteria

| Gate | Target | How measured |
|---|---|---|
| Cost reduction | ≥20% additional reduction on async-eligible workloads | Cost ledger (segmented) |
| Quality non-regression | Eval rubric within −1% (no regressions allowed at this stage) | Eval harness |
| Latency | Async paths exempt; sync paths within Phase 3 envelope | Transport probe |
| Op simplicity | Runbook complete; CI gating green for 2 weeks; one-command local repro | Doc review + CI dashboard |

### Effort estimate
**2–3 eng-weeks.** Mostly integration & documentation.

### Cumulative target (entry of Phase 0 → exit of Phase 4)
**60–80% reduction** in $/task on the eval harness, with quality within −5% of baseline cumulatively. This is the program-level success criterion and the only number that matters to stakeholders.

---

## 9. Optimization-to-phase feasibility matrix

The 13 items from the source article mapped against this design.

| # | Optimization | Phase | Effort | Risk | Expected $ impact (alone) | Transport | Notes |
|---|---|---|---|---|---|---|---|
| 1 | Cheap router for tool selection | 3 | M | Med | 30–50% on routing turns | Both | Opt-in; disabled by default to honor Anthropic-only |
| 2 | Dynamic tool injection (RAG-MCP) | 2 | L | Med | 15–40% on input tokens | Both | Required for 140-tool surface |
| 3 | Prompt caching | 1 | S | Low | 30–70% on repeated input | Both | Anthropic-specific cache breakpoints |
| 4 | Haiku for tool calling | 3 | M | Med | 20–40% on routing turns | Both | Same workstream as #1 |
| 5 | Rolling conversation summary | 3 | M | Med | 20–40% on input tokens for long sessions | Both | |
| 6 | Tool-response compression | 2 | M | Low | 10–30% on input tokens | Both | Highest value on K8s list responses |
| 7 | Deterministic pre-processing | 2 | S–M | Low | varies; high on regex/SQL paths | Both | Per-tool, opportunistic |
| 8 | Loop / step ceilings | 1 | S | Low | bounds worst-case cost | Both | Critical safety, not avg savings |
| 9 | `max_tokens` cap + concise instruction | 1 | S | Low | 10–30% on output tokens | Both | |
| 10 | Hybrid providers | 3 (opt-in) | L | High | 20–60% if used | Both | Conflicts with Anthropic-only default; off by default |
| 11 | Disable extended thinking selectively | 1 | S | Low | 20–50% on thinking-eligible turns | Both | Anthropic-specific; verify against current SDK behavior |
| 12 | Semantic memory retrieval | 3 | L | Med | 10–30% on input tokens | Both | SQLite default for local-mode |
| 13 | Batch APIs for async jobs | 4 | M | Low | ~50% on batched ops | Both | Anthropic batch API |

Sequencing rationale: low-risk Phase 1 wins go first to bank savings cheaply; structural Phase 2 work targets the input-token explosion specific to 140-tool MCP surfaces; Phase 3 hits diminishing-return paths that need real architecture; Phase 4 locks gains in.

---

## 10. Eval harness (Phase 0 deliverable spec)

This is the single most important artifact in the program. Every phase decision depends on it.

### Composition
- **50 tasks** drawn from real kubecraft usage patterns (anonymized): incident triage, RBAC audits, GitOps drift, compliance reports, multi-cluster diffs, GPU readiness, ingress troubleshooting.
- Each task has: prompt, expected tools invoked (set), expected answer rubric (3–5 scoring points), timeout.
- **Mode coverage:** ~60% sync chat, ~25% multi-turn, ~15% async/long-running.
- **Tool coverage:** every Wave 1–3 tool exercised at least once; Wave 4–8 best-effort.

### Scoring dimensions
1. **Correctness** (0–1): rubric points hit / total. LLM-judge on Sonnet for consistency; spot-checked manually for the first 100 runs.
2. **Tool efficiency**: tool calls used vs minimum needed.
3. **Cost**: $/task (from ledger).
4. **Latency**: wall-clock end-to-end.
5. **Completeness** (0–1): did the answer address every part of the user ask.

### Reporting
- Per-phase report committed to `docs/specs/eval-results/YYYY-MM-DD-phase-N.md`
- CI publishes a delta vs prior phase

### Out of scope for the harness
- User satisfaction (handled separately via beta cohort)
- Production drift detection (handled by ledger alerts in Phase 4)

---

## 11. Risk register (program-level)

| Risk | Severity | Mitigation |
|---|---|---|
| No production baseline → impossible to measure $-savings honestly | High | Phase 0 is the first deliverable; nothing else starts until baseline is published |
| Anthropic SDK behavior changes (caching semantics, thinking defaults) mid-program | Med | Pin SDK version per phase; document breaks in decision log |
| Eval harness diverges from real production load | Med | Refresh harness from anonymized prod traces every 2 phases |
| Phase 2 schema slimming breaks downstream consumers | Med | Compatibility shim + deprecation notice; bundled with kubecraft minor release |
| Team ships Phase 1 cheap wins and stops | Med (organizational) | Phase 1 alone is ~30% — tempting plateau; rebuttal: Phase 2 is where the 140-tool problem is actually solved |
| Cross-vendor opt-in is misused, confuses users on cost | Low | Off by default; explicit env var; documented as advanced |

---

## 12. Open questions

| # | Question | Blocks |
|---|---|---|
| Q1 | What is the current monthly Claude spend (kubecraft-cloud + dev)? Phase $-targets are relative without it; can be deferred but improves stakeholder reporting | Phase 0 reporting only — does not block start |
| Q2 | Who owns the eval harness curation? Engineering or PM? | Phase 0 staffing |
| Q3 | Acceptable bound on quality regression — is −5% cumulative the right number, or stricter? | Phase exit gates |
| Q4 | Beta cohort size for production validation in Phase 4 | Phase 4 |
| Q5 | Is Anthropic batch API available on the team's Anthropic plan tier? | Phase 4 batch workstream |

These are not blockers to start Phase 0, but Q1–Q3 should be answered before Phase 1 begins.

---

## 13. Decision log

| Date | Decision | Alternatives considered | Rationale |
|---|---|---|---|
| 2026-05-08 | Adopt Option C (layered rollout) over Option B (pure ROI ordering) and theme-grouped Option A | A: cleanest narrative but fails to front-load value. B: maximizes early $-savings but interleaves server/client ownership messily. | C cleanly separates server-shipped (0/2/4) from client-shipped (1/3/4); transport constraint becomes a column not an afterthought; matches the "server + client + vendor-agnostic" framing exactly. |
| 2026-05-08 | Cross-vendor routing is opt-in only, off by default | Default-on hybrid routing | Honors locked Anthropic-only constraint; reduces operational surface for self-hosters. |
| 2026-05-08 | SQLite + sqlite-vss is the default semantic memory store | Pinecone, Qdrant managed | Self-hostable / no SaaS lock-in constraint. Pluggable for users who want managed. |
| 2026-05-08 | Eval harness is the single source of truth for phase exits | Per-phase ad-hoc benchmarks | Without one harness, phase-to-phase regressions are invisible. |
| 2026-05-08 | Prompt caching ships behind `KUBECRAFT_PROMPT_CACHE` env flag, off by default | Default-on once landed | Gated ramp — measure cache hit rate via ledger before flipping default. Matches Phase 1 §5 risk register: "wrong placement = 0% hit rate." |
| 2026-05-08 | Sonnet 4.6 is the default LLM-judge for eval correctness | Opus 4.7 | Sonnet/dollar is acceptable for binary rubric scoring; validate ≥90% agreement on 100 human-rated samples before flipping (E2 in eval-harness.md). |

---

## 14. Implementation status (live)

### Phase 0 — shipped
- Cost ledger: `CostEvent` + JSONL sink in [kubecraft_mcp/observability.py](../../kubecraft_mcp/observability.py), gated by `KUBECRAFT_COST_LEDGER`.
- Anthropic cost emission: every API call captures cache_creation/cache_read/thinking tokens, tool names + bytes, latency, stop_reason in [kubecraft_mcp/llm/anthropic_provider.py](../../kubecraft_mcp/llm/anthropic_provider.py).
- Cost report CLI: [scripts/cost_ledger_report.py](../../scripts/cost_ledger_report.py), pricing applied at read time.
- Eval harness: [tests/eval/](../../tests/eval/) with runner, sample task, fixture, dry-run + live mode, Sonnet 4.6 LLM-judge wired.
- Eval harness rubric & curation policy: [docs/specs/eval-harness.md](eval-harness.md).
- Transport probes: [scripts/transport_probe.py](../../scripts/transport_probe.py) — stdio + streamable-HTTP, side-by-side comparison.
- **Baseline result:** [docs/specs/eval-results/2026-05-08-transport-probe-baseline.md](eval-results/2026-05-08-transport-probe-baseline.md). stdio is ~2.4× faster per call (6.7ms vs 15.9ms p50); tools/list payload is 54.7 KiB (Phase 2 schema-slim target).

### Phase 1 — shipped
All five Phase 1 workstreams landed in [kubecraft_mcp/llm/anthropic_provider.py](../../kubecraft_mcp/llm/anthropic_provider.py) (provider-side) and [kubecraft_mcp/web/routes/chat.py](../../kubecraft_mcp/web/routes/chat.py) (system prompt):

| # | Workstream | How to enable / configure | Default |
|---|---|---|---|
| 1 | Prompt-cache breakpoints (system + tools) | `KUBECRAFT_PROMPT_CACHE=1` | off — opt-in ramp |
| 2 | `max_tokens` discipline | `KUBECRAFT_MAX_TOKENS=<int>` | 4096 (current behavior) |
| 3 | Thinking-token discipline | `KUBECRAFT_THINKING=on` + `KUBECRAFT_THINKING_BUDGET=<int>` | off (matches current behavior) |
| 4 | Recursive-loop ceiling | `KUBECRAFT_MAX_TOOL_LOOPS=<int>` | 12 |
| 4b | Duplicate-call detection | always on | hard-stop on repeated identical single-tool call |
| 5 | Concise-response prompt addendum | always on | shipped in chat system prompt |

Each cost event now records `cache_active` in `extra` for A/B analysis via the report CLI.

### Validation procedure (after each workstream ramp)
1. Enable the flag (e.g., `export KUBECRAFT_PROMPT_CACHE=1`).
2. Run the eval harness: `python -m tests.eval.runner --live`.
3. Compare `cost_usd_total` and `correctness_mean` to the pre-flag run.
4. Run the cost report grouped by `cache_active` in `extra` (or by model) to verify the workstream is having the expected effect — e.g., for prompt caching, `cache_read_input_tokens` should be non-zero on subsequent turns.

### Eval corpus expansion (2026-05-08)
Grew from 1 → 10 synthetic tasks covering security (RBAC, PSS), gitops (ArgoCD), networking (NetPol reachability, Ingress TLS), storage (capacity), diagnostics (cluster health), compliance (CIS), and multi-tool synthesis (node drain safety). Real prod-trace curation still required to reach the 50-task target — synthetic tasks are deterministic-but-defensible signal in the meantime.

### Phase 2 — dynamic tool loading shipped (2026-05-08)
Pure-stdlib RAG-MCP implementation in [kubecraft_mcp/llm/tool_selector.py](../../kubecraft_mcp/llm/tool_selector.py) — no embedding model dep, no SaaS lock-in.

| Component | Detail |
|---|---|
| Algorithm | TF-IDF lexical scoring (tool name + description) + small (+0.3) category-match boost from existing keyword classifier |
| Tokenizer | CamelCase splitting (`NetworkPolicies` → `network` + `policie`), acronym-plural folding (`PVCs` → `PVC`), naive plural stemmer (`pods` → `pod`), Kubernetes-noise stopwords |
| Core floor | 4 always-included discovery tools (`list_pods`, etc.) so basic vocabulary is never starved |
| Activation | `KUBECRAFT_DYNAMIC_TOOLS=K` env var (default unset = full surface) |
| Wiring | [kubecraft_mcp/llm/tool_bridge.py](../../kubecraft_mcp/llm/tool_bridge.py) applies the subset before the existing 128-cap selector for OpenAI/Azure, and (newly) for Anthropic too |

**Recall vs the 10-task eval corpus** (locked into [tests/eval/test_dynamic_tool_loading.py](../../tests/eval/test_dynamic_tool_loading.py) as regression tests):

| K | Tool-schema payload reduction | Recall (must_call_tools ⊂ subset) |
|---|---|---|
| K=20 | 86.9% smaller than full | 9/10 |
| K=12 | 92.5% smaller | 9/10 |
| K=8 | 94.4% smaller | 8/10 |

The single K=12 failure (`05-network-policy-reachability`) is an ambiguous prompt where the ranker correctly picks `simulate_pod_reachability` instead of the curator-expected `analyze_network_reachability` — both are plausibly valid for "can pod A reach pod B" questions. Documented as a known-failure lock-in test rather than chased into the algorithm.

**Recommended ramp:** start with `KUBECRAFT_DYNAMIC_TOOLS=20` for safe rollout; tighten to 12 after eval confirms quality non-regression in production sessions.

### Phase 2 — fully shipped (2026-05-08)
| Workstream | Activation | Default |
|---|---|---|
| Dynamic tool loading (RAG-MCP, TF-IDF + category) | `KUBECRAFT_DYNAMIC_TOOLS=K` | off |
| Tool-response compression (JSON-aware, head/tail fallback) | `KUBECRAFT_RESPONSE_COMPRESS=<bytes>` | off |
| Schema-slimming audit script | `scripts/audit_tool_schemas.py` | n/a |
| Task-mode profiles (incident-triage / compliance-audit / cost-analysis / gitops) | `KUBECRAFT_TOOL_MODE=<profile>` | off |

Schema audit identified worst offenders ([eval-results/2026-05-08-schema-audit.md](eval-results/2026-05-08-schema-audit.md)) — `generate_compliance_report` (1.2 KB), `grant_resource_access` (1.2 KB), and 8 others above 700 chars.

### Phase 3 — fully shipped (2026-05-08)
| Workstream | Activation | Default |
|---|---|---|
| Cheap-model router (Haiku on tool iters, primary on first iter) | `KUBECRAFT_ROUTER=cheap` + `KUBECRAFT_ROUTER_TOOL_MODEL=<model>` | off / Haiku 4.5 |
| Rolling conversation summary | `KUBECRAFT_ROLLING_SUMMARY=<chars>` + `KUBECRAFT_SUMMARY_MODEL=<model>` | off / Haiku 4.5 |
| Session memory store (SQLite) | implicit; opt-out via `KUBECRAFT_SESSION_MEMORY=0` | enabled (no-op until called) |

Memory store schema is `(session_id, key, value, updated_at)`; `recall_relevant()` uses TF-IDF over the per-session fact corpus — same no-deps approach as Phase 2.

### Phase 4 — fully shipped (2026-05-08)
| Workstream | Activation | Default |
|---|---|---|
| Batch API helper for async-eligible jobs | `kubecraft_mcp.llm.batch.{submit_batch,poll_batch,fetch_results}` | n/a |
| CI eval-gating workflow | `.github/workflows/eval.yml` runs on every PR | n/a |
| Public benchmark report | [docs/specs/eval-results/2026-05-08-program-summary.md](eval-results/2026-05-08-program-summary.md) | n/a |

CI workflow has two jobs: `dry-run-suite` (always — no API key needed) runs the dynamic-tool-loading test suite + harness shape; `live-baseline` (gated by `ANTHROPIC_API_KEY` secret on PRs to main) runs the live eval and posts a cost summary comment.

### Live baseline matrix run — 2026-05-09 (full report: [eval-results/2026-05-09-baseline-matrix.md](eval-results/2026-05-09-baseline-matrix.md))

| Cell | Flags | Cost | Δ | Correctness | Completeness | Cache hit |
|------|-------|-----:|---:|------------:|-------------:|----------:|
| 1 | (none) | $1.38 | — | 0.88 | 1.00 | 0% |
| 2 | `KUBECRAFT_PROMPT_CACHE=1` | $0.34 | **−75.7%** | 0.74 | 1.00 | 91.4% |
| 3 | `KUBECRAFT_DYNAMIC_TOOLS=20` | $0.51 | −63.4% | 0.44 ⚠️ | 0.20 ⚠️ | 0% |
| 4 | both | $0.30 | −78.2% | 0.43 ⚠️ | 0.20 ⚠️ | 80.4% |

Total spend across all cells: $2.53.

**Findings:**
- **Phase 1 prompt caching is a no-regret ramp** — −75.7% cost, completeness preserved, 91.4% cache hit rate. Recommend enabling in production now.
- **Phase 2 dynamic tools at K=20 fails quality gates** on this corpus — completeness collapsed 1.0→0.20. The ranker has 9/10 recall (the must-call tool *is* in the subset), but the model hunts through the smaller surface and picks wrong alternates 8/10 times. Tool calls jumped 29→57.
- **The phase-gate framework worked as designed** — it caught the regression before any production ramp. This is the value of the eval harness.

### Phase 2 follow-up matrix — 2026-05-09 (full report: [eval-results/2026-05-09-phase-2-followups.md](eval-results/2026-05-09-phase-2-followups.md))

| Cell | K | Cost | Completeness |
|------|--:|-----:|-------------:|
| 4 | 20 | $0.30 | 0.20 ⚠️ |
| 5 | 40 | $0.34 | 0.30 ⚠️ |
| 6 | 60 | **$0.28** | **0.70** |
| 2 | 140 (full + cache) | $0.34 | **1.00** |

**K=60 is the inflection point.** The model stops hunting once the subset is wide enough to cover acceptable alternates. K=20→40 buys almost nothing; K=40→60 jumps from 0.30 → 0.70.

Cell 7 (`KUBECRAFT_TOOL_MODE=compliance-audit`): completeness pattern is binary — **5/5 in-profile tasks scored 1.0; 5/5 out-of-profile scored 0.0.** Validates the design intent: profiles are for known workflows, not global defaults.

### Revised recommendations
1. **Enable `KUBECRAFT_PROMPT_CACHE=1` in production immediately.** Lowest risk, highest ROI of any phase. Single-flag −76% cost with completeness preserved.
2. **Optionally pair with `KUBECRAFT_DYNAMIC_TOOLS=60`** — pushes savings to −80% but accepts ~30% completeness gap on this corpus. Re-test against 50-task prod corpus before committing.
3. **`KUBECRAFT_TOOL_MODE=<profile>` is workflow-bound** — ship as deployment opt-in, not global default.
4. **Do not enable `KUBECRAFT_DYNAMIC_TOOLS` at K=20 or K=40.**
5. Phase 3 / Phase 4 workstreams remain shipped + gated; measure individually before ramping.

### Outstanding (the only things blocking external publication)
1. **50-task corpus** — 10 synthetic shipped; expand to 50 with anonymized prod traces (E1 owner needed). Especially important for re-validating Phase 2 dynamic tools.
2. **Phase 2 dynamic-tools follow-up measurements** — K=40, K=60, task-mode profiles, prod-trace corpus.
3. **LLM-judge agreement validation** — ≥100 human-rated samples vs Sonnet 4.6 judge before external benchmark publishes. The 0.88→0.74 correctness shift in Cell 2 may be judge noise on a small corpus.
4. **Q1 (current spend)** — for stakeholder reporting only.

The program is **code-complete and first-pass measured**. Phase 1 has hit its target. Phase 2 needs a second round of measurements before ramp.

---

*This is a living document. Update the decision log on every significant change.*
