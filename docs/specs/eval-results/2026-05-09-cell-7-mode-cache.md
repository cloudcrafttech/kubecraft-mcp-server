# Eval harness run

- Tasks: 10
- Errors: 0
- Correctness (mean): 0.612
- Tool efficiency (mean): 0.300
- Completeness (mean): 0.500
- Cost USD (total): $0.3809
- Latency: p50=22488ms, p95=39130ms

## Per-task results

| Task | Correctness | ToolEff | Complete | Cost | p95 ms | Tools | Error |
|------|-------------|---------|----------|------|--------|-------|-------|
| 01-list-failing-pods | 1.00 | 1.00 | 1.00 | $0.0251 | 22405 | list_pods |  |
| 02-rbac-audit | 0.75 | 1.00 | 1.00 | $0.0276 | 19207 | inspect_rbac |  |
| 03-pod-security-summary | 0.67 | 0.00 | 1.00 | $0.0279 | 21016 | summarize_pod_security_standards,list_pods |  |
| 04-argocd-drift | 0.67 | 0.00 | 0.00 | $0.0422 | 21971 | list_namespaces,list_pods,audit_finalizers,inspect_rbac,find_unprotected_workloads |  |
| 05-network-policy-reachability | 0.50 | 0.00 | 0.00 | $0.0528 | 34348 | summarize_network_policies,summarize_network_policies,list_pods,list_pods,summarize_network_policies,find_unprotected_workloads |  |
| 06-storage-capacity | 0.50 | 0.00 | 0.00 | $0.0426 | 34025 | list_namespaces,summarize_image_vulnerabilities,audit_secret_hygiene |  |
| 07-cluster-health | 0.33 | 0.00 | 0.00 | $0.0471 | 38688 | list_namespaces,list_deployments,inspect_rbac,summarize_network_policies,summarize_pod_security_standards,audit_service_accounts,audit_secret_hygiene,audit_ingress_tls,audit_loadbalancers,summarize_image_vulnerabilities,generate_compliance_report,find_unprotected_workloads,audit_finalizers,audit_operator_rbac |  |
| 08-compliance-cis | 0.75 | 0.00 | 1.00 | $0.0326 | 22570 | generate_compliance_report,inspect_rbac,summarize_pod_security_standards,summarize_network_policies,audit_secret_hygiene,audit_ingress_tls |  |
| 09-ingress-tls-expiry | 0.75 | 1.00 | 1.00 | $0.0273 | 16685 | audit_ingress_tls |  |
| 10-multitool-node-pdb | 0.20 | 0.00 | 0.00 | $0.0557 | 39130 | list_pods,list_namespaces,generate_compliance_report,list_pods,find_unprotected_workloads,list_deployments,summarize_network_policies,audit_service_accounts,inspect_rbac |  |
