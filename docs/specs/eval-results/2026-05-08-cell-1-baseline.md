# Eval harness run

- Tasks: 10
- Errors: 0
- Correctness (mean): 0.883
- Tool efficiency (mean): 0.550
- Completeness (mean): 1.000
- Cost USD (total): $1.3815
- Latency: p50=21194ms, p95=29034ms

## Per-task results

| Task | Correctness | ToolEff | Complete | Cost | p95 ms | Tools | Error |
|------|-------------|---------|----------|------|--------|-------|-------|
| 01-list-failing-pods | 1.00 | 1.00 | 1.00 | $0.1062 | 17773 | list_pods |  |
| 02-rbac-audit | 0.75 | 1.00 | 1.00 | $0.1100 | 20358 | inspect_rbac |  |
| 03-pod-security-summary | 0.67 | 0.00 | 1.00 | $0.1094 | 17822 | summarize_pod_security_standards,list_namespaces |  |
| 04-argocd-drift | 1.00 | 1.00 | 1.00 | $0.1090 | 17327 | argocd_list_apps |  |
| 05-network-policy-reachability | 1.00 | 0.00 | 1.00 | $0.2217 | 27156 | simulate_pod_reachability,list_pods,summarize_network_policies,summarize_network_policies,analyze_network_reachability,list_pods,visualize_network_policies |  |
| 06-storage-capacity | 1.00 | 0.00 | 1.00 | $0.1625 | 22031 | prometheus_query,list_storage_overview,analyze_storage_capacity |  |
| 07-cluster-health | 0.67 | 0.00 | 1.00 | $0.1685 | 25817 | get_cluster_info,get_node_health,list_namespaces,cluster_health_score,get_events,list_pods,list_deployments,list_storage_overview,inspect_rbac |  |
| 08-compliance-cis | 0.75 | 1.00 | 1.00 | $0.1136 | 23645 | generate_compliance_report |  |
| 09-ingress-tls-expiry | 1.00 | 1.00 | 1.00 | $0.1091 | 17175 | audit_ingress_tls |  |
| 10-multitool-node-pdb | 1.00 | 0.50 | 1.00 | $0.1714 | 29034 | get_node_health,list_pod_disruption_budgets,analyze_pod_disruption |  |
