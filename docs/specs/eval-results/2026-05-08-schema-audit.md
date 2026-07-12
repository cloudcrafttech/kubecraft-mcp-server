# Tool schema audit

**Tools shown:** 10  •  **Total payload:** 8,982 chars  •  **Avg description length:** 241 chars

Targets for slimming (Phase 2.2 §6): descriptions ≤2 sentences (~200 chars), no verbose Pydantic auto-doc in schemas, dedup examples across related tools.

| Tool | Desc chars | Desc words | Schema chars | Total | Issues |
|------|-----------:|-----------:|-------------:|------:|--------|
| `generate_compliance_report` | 493 | 66 | 645 | 1,208 | DESC>400,WORDY |
| `grant_resource_access` | 214 | 28 | 928 | 1,207 | SCHEMA>800 |
| `simulate_pod_reachability` | 248 | 37 | 683 | 1,000 | — |
| `grant_namespace_access` | 297 | 48 | 536 | 904 | — |
| `loki_query` | 147 | 15 | 695 | 896 | — |
| `prometheus_query` | 140 | 16 | 615 | 815 | — |
| `revoke_access` | 278 | 40 | 464 | 799 | — |
| `test_ingress_connectivity` | 253 | 42 | 467 | 789 | — |
| `argocd_sync_app` | 130 | 18 | 498 | 687 | — |
| `describe_resource` | 209 | 26 | 407 | 677 | — |
