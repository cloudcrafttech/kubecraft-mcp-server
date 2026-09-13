# KubeCraft (Community Edition)

Kubernetes MCP server with 73 free tools for cluster discovery, workloads,
diagnostics, basic visualization, RBAC inspection, GitOps detection
(ArgoCD / Flux / Tekton), Helm read-only operations, GPU readiness, and
multi-context support.

## What's free

- **Cluster discovery** — `get_cluster_info`, `list_namespaces`, `list_nodes`,
  `get_node_health`, `list_contexts`, `switch_context`.
- **Resource listing** — pods, deployments, services, ingresses, HPAs, jobs,
  cronjobs, statefulsets, daemonsets, resource quotas, PDBs, gateway-api.
- **Diagnostics** — `describe_resource`, `diagnose_pod`, `get_events`,
  `get_pod_logs`, `get_resource_usage`.
- **Read-only RBAC inspection** — `inspect_rbac` highlights wildcards and risky
  bindings without modifying anything.
- **GitOps detection** — `argocd_detect`, `argocd_list_apps`,
  `argocd_list_projects`, `flux_detect`, `flux_list_*`, `tekton_detect`,
  `tekton_list_*`.
- **Visualization** — `render_cluster_topology`, `render_namespace`,
  `render_network`, `render_app_architecture`, GPU dashboards/sparklines.
- **Helm read** — `helm_list`, `helm_get_values`.
- **Networking basics** — `detect_cni`, `detect_service_mesh`,
  `list_ingress_classes`, `summarize_network_policies`, `dns_lookup`,
  `diagnose_coredns`.
- **OpenShift detection** + project / route / build listing.
- **Storage overview**, CSI driver listing, policy-engine detection.

## What needs Pro

Compliance audit reports (CIS/SOC2/ISO27001/NIST/PCI-DSS/HIPAA with PDF/DOCX
export), security posture audits (image vulnerabilities, secret hygiene,
service-account audit, PSS), cluster health scoring, deprecation scanner,
cost analysis, mutating operations (apply/scale/restart/delete/rollback),
RBAC grant/revoke, advanced networking (reachability simulation, LB audit,
ingress audits), advanced operator audits (RBAC, finalizers, orphan CRs),
multi-cluster aggregation, 3D cluster topology rendering, and observability
bridges (Loki/Prometheus query).

These ship in **KubeCraft Pro**, a separate image (not this one) that layers
the 67 Pro tools on top of the Community Edition — 140 tools in total with a
Pro license or trial.

## Setup

You only need to point the server at your kubeconfig. Docker Desktop's MCP
Toolkit will mount it for you when you install:

```
~/.kube/config  →  /home/mcp/.kube/config
```

The Community Edition has no tools that change cluster state. (Pro's mutating
tools require an explicit `dry_run=False`.)

## Source

- GitHub: https://github.com/cloudcrafttech/kubecraft-mcp-server
- License: MIT
- Pricing / Pro: https://cloudcraftlabs.io/pricing
