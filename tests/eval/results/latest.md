# Eval harness run

- Tasks: 10
- Errors: 0
- Correctness: N/A (LLM-judge not configured — see eval-harness.md Q2)
- Tool efficiency (mean): 1.000
- Completeness (mean): 1.000
- Cost USD (total): $0.0000
- Latency: p50=3ms, p95=19ms

## Per-task results

| Task | Correctness | ToolEff | Complete | Cost | p95 ms | Tools | Error |
|------|-------------|---------|----------|------|--------|-------|-------|
| 01-list-failing-pods | — | 1.00 | 1.00 | $0.0000 | 2 | list_pods |  |
| 02-rbac-audit | — | 1.00 | 1.00 | $0.0000 | 19 | inspect_rbac |  |
| 03-pod-security-summary | — | 1.00 | 1.00 | $0.0000 | 3 | summarize_pod_security_standards |  |
| 04-argocd-drift | — | 1.00 | 1.00 | $0.0000 | 1 | argocd_list_apps |  |
| 05-network-policy-reachability | — | 1.00 | 1.00 | $0.0000 | 13 | analyze_network_reachability |  |
| 06-storage-capacity | — | 1.00 | 1.00 | $0.0000 | 1 | analyze_storage_capacity |  |
| 07-cluster-health | — | 1.00 | 1.00 | $0.0000 | 4 | cluster_health_score |  |
| 08-compliance-cis | — | 1.00 | 1.00 | $0.0000 | 7 | generate_compliance_report |  |
| 09-ingress-tls-expiry | — | 1.00 | 1.00 | $0.0000 | 0 | audit_ingress_tls |  |
| 10-multitool-node-pdb | — | 1.00 | 1.00 | $0.0000 | 10 | get_node_health,list_pod_disruption_budgets |  |
