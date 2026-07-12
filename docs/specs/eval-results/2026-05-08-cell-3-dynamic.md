# Eval harness run

- Tasks: 10
- Errors: 0
- Correctness (mean): 0.438
- Tool efficiency (mean): 0.200
- Completeness (mean): 0.200
- Cost USD (total): $0.5056
- Latency: p50=26923ms, p95=37755ms

## Per-task results

| Task | Correctness | ToolEff | Complete | Cost | p95 ms | Tools | Error |
|------|-------------|---------|----------|------|--------|-------|-------|
| 01-list-failing-pods | 0.50 | 1.00 | 1.00 | $0.0242 | 17048 | list_pods |  |
| 02-rbac-audit | 0.25 | 0.00 | 0.00 | $0.0687 | 32710 | list_resources,list_resources,list_resources,get_events,list_namespaces,get_cluster_info |  |
| 03-pod-security-summary | 0.33 | 0.00 | 0.00 | $0.0591 | 29183 | list_namespaces,list_resources,list_pods,list_pods,get_events,get_cluster_info |  |
| 04-argocd-drift | 0.67 | 0.00 | 0.00 | $0.0642 | 22242 | list_resources,list_resources,list_namespaces,get_events,list_resources |  |
| 05-network-policy-reachability | 0.50 | 0.00 | 0.00 | $0.0542 | 37755 | list_pods,list_pods,list_resources,list_resources,list_namespaces,list_resources,describe_resource,describe_resource |  |
| 06-storage-capacity | 0.25 | 0.00 | 0.00 | $0.0663 | 24663 | list_resources,list_namespaces,list_resources,get_resource_usage,list_resources,get_events,get_cluster_info |  |
| 07-cluster-health | 0.33 | 0.00 | 0.00 | $0.0397 | 23319 | get_cluster_info,list_nodes,get_node_health,list_namespaces,get_events,list_pods,list_deployments,get_resource_usage |  |
| 08-compliance-cis | 0.50 | 0.00 | 0.00 | $0.0380 | 31114 | get_cluster_info,list_nodes,get_node_health,list_namespaces,list_pods,list_resources,list_resources,list_pod_disruption_budgets,get_events,list_resources |  |
| 09-ingress-tls-expiry | 0.25 | 0.00 | 0.00 | $0.0588 | 35269 | list_namespaces,list_ingresses,list_resources,list_resources |  |
| 10-multitool-node-pdb | 0.80 | 1.00 | 1.00 | $0.0323 | 23999 | get_node_health,list_pod_disruption_budgets |  |
