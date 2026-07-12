# Eval harness run

- Tasks: 10
- Errors: 0
- Correctness (mean): 0.433
- Tool efficiency (mean): 0.200
- Completeness (mean): 0.200
- Cost USD (total): $0.3011
- Latency: p50=32173ms, p95=41333ms

## Per-task results

| Task | Correctness | ToolEff | Complete | Cost | p95 ms | Tools | Error |
|------|-------------|---------|----------|------|--------|-------|-------|
| 01-list-failing-pods | 0.50 | 1.00 | 1.00 | $0.0206 | 25147 | list_pods |  |
| 02-rbac-audit | 0.25 | 0.00 | 0.00 | $0.0256 | 34400 | list_resources,list_resources,get_cluster_info,list_namespaces |  |
| 03-pod-security-summary | 0.33 | 0.00 | 0.00 | $0.0413 | 41140 | list_namespaces,list_nodes,get_cluster_info,list_resources,list_pods,multi_cluster_overview,get_events,get_node_health,list_contexts |  |
| 04-argocd-drift | 0.67 | 0.00 | 0.00 | $0.0310 | 24291 | list_resources,list_resources,list_namespaces,list_pods,get_events |  |
| 05-network-policy-reachability | 0.25 | 0.00 | 0.00 | $0.0427 | 41333 | list_pods,list_pods,list_resources,list_resources,list_namespaces,describe_resource,describe_resource,get_events,get_events |  |
| 06-storage-capacity | 0.50 | 0.00 | 0.00 | $0.0355 | 32613 | list_resources,list_namespaces,list_namespaces,get_cluster_info,list_resources,list_resources,get_resource_usage,list_resource_quotas,list_pods |  |
| 07-cluster-health | 0.33 | 0.00 | 0.00 | $0.0229 | 21550 | get_cluster_info,list_nodes,get_node_health,list_namespaces,get_events,list_pods,list_deployments,list_pods,list_deployments |  |
| 08-compliance-cis | 0.50 | 0.00 | 0.00 | $0.0318 | 31732 | get_cluster_info,get_node_health,list_nodes,list_namespaces,list_pod_disruption_budgets,list_resources,get_events,list_pods,list_deployments,list_resources,list_resources,list_resources |  |
| 09-ingress-tls-expiry | 0.00 | 0.00 | 0.00 | $0.0303 | 33647 | list_namespaces,list_ingresses,list_resources,list_resources |  |
| 10-multitool-node-pdb | 1.00 | 1.00 | 1.00 | $0.0193 | 21834 | get_node_health,list_pod_disruption_budgets |  |
