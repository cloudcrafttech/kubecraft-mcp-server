# KubeCraft MCP Server

AI-native Kubernetes operations for Cursor, Claude, and other MCP-compatible assistants.

`kubecraft-mcp` is a [Model Context Protocol (MCP)](https://modelcontextprotocol.io/) server that gives your AI assistant direct, structured access to Kubernetes clusters.  
It turns natural-language prompts into real Kubernetes workflows: diagnostics, operations, visualization, GitOps visibility, and more.

---

## Why KubeCraft

Kubernetes troubleshooting often means bouncing between terminal commands, dashboards, logs, YAML, and docs.  
KubeCraft brings that context into your AI workflow so you can:

- Ask questions in plain English
- Inspect live cluster state
- Run operational actions safely
- Generate architecture visuals quickly

---

## Features

This image is the open-source **Community Edition** (73 tools). Items marked *(Pro)* come from the
separately licensed **KubeCraft Pro** add-on, which is not included in this image.

### Core Kubernetes Operations

- Cluster info, namespaces, nodes, health checks
- Pods, deployments, services, ingresses, HPAs, quotas, and more
- Resource describe + usage insights
- Pod diagnostics, events, and logs
- Pod exec support *(Pro)*

### Management Workflows *(Pro)*

- Scale and restart deployments
- Rollout history and rollback
- Cordon / uncordon nodes
- Apply and validate manifests
- Delete resources

### Platform & Posture

- RBAC inspection
- Storage overview
- Network policy summaries
- Service endpoint diagnostics *(Pro)*
- Policy engine summaries; cert-manager health checks *(Pro)*

### Visualization

- Mermaid topology and architecture diagrams
- Rendered PNG dashboards
- Interactive 3D topology output (self-contained HTML via Three.js) *(Pro)*
- Namespace and network views
- Application architecture maps

### GitOps & Ecosystem

- Argo CD support
- Flux CD support
- Tekton pipeline visibility
- Unified GitOps visualization *(Pro)*
- OpenShift-specific tools (routes, projects, builds)

### Multi-Cluster, Cost & Observability

- List/switch kube contexts
- Multi-cluster overview *(Pro)*
- Cost analysis and rightsizing support *(Pro)*
- Prometheus query integration *(Pro)*
- Loki query integration *(Pro)*
- OpenTelemetry-compatible server stats

### GPU / Accelerators

- GPU workload discovery
- Cluster GPU readiness checks
- Allocation and metrics visualization
- NVIDIA SMI integration helpers *(Pro)*
- PromQL reference helpers

---

## Tooling Coverage

The Community Edition includes **73 MCP tools** across cluster ops, diagnostics, visualization, GitOps, OpenShift, Helm, GPU workflows, observability, and licensing. With KubeCraft Pro installed, the server exposes **140**.

---

## Compatibility

KubeCraft uses the official Kubernetes API client (not shelling out to `kubectl`) and works with any conformant Kubernetes cluster, including:

- KinD / Vanilla Kubernetes
- Amazon EKS
- Azure AKS
- Google GKE
- MicroK8s
- k3s / Rancher-managed clusters
- Red Hat OpenShift

---

## Quick Start

## 1) Pull image

```bash
docker pull kubecraft-mcp:latest
```

## 2) Run container (basic)

```bash
docker run --rm -i --network=host \
  -v ~/.kube:/home/mcp/.kube:ro \
  -e KUBECONFIG=/home/mcp/.kube/config \
  kubecraft-mcp:latest
```

## 3) Run with rendered output directory (PNG/HTML artifacts)

```bash
docker run --rm -i --network=host \
  -v ~/.kube:/home/mcp/.kube:ro \
  -v ~/kubecraft-diagrams:/output \
  -e KUBECONFIG=/home/mcp/.kube/config \
  -e KUBECRAFT_OUTPUT_DIR=/output \
  kubecraft-mcp:latest
```

---

## MCP Client Setup

## Cursor (`.cursor/mcp.json`)

```json
{
  "mcpServers": {
    "kubecraft": {
      "command": "docker",
      "args": [
        "run", "--rm", "-i", "--network=host",
        "-v", "/home/<user>/.kube:/home/mcp/.kube:ro",
        "-e", "KUBECONFIG=/home/mcp/.kube/config",
        "kubecraft-mcp:latest"
      ]
    }
  }
}
```

## Claude Code

```bash
claude mcp add kubecraft \
  -- docker run --rm -i --network=host \
  -v ~/.kube:/home/mcp/.kube:ro \
  -e KUBECONFIG=/home/mcp/.kube/config \
  kubecraft-mcp:latest
```

## Claude Desktop

Mount both kubeconfig and an output directory if you want exported diagram artifacts (PNG/HTML).

---

## Environment Variables

| Variable | Purpose |
|---|---|
| `KUBECONFIG` | Path to kubeconfig inside container |
| `KUBECRAFT_OUTPUT_DIR` | Folder for rendered PNG/HTML outputs |
| `KUBECRAFT_CPU_HOUR_RATE` | CPU rate for cost analysis *(Pro)* |
| `KUBECRAFT_MEM_GIB_HOUR_RATE` | Memory rate for cost analysis *(Pro)* |
| `OTEL_EXPORTER_OTLP_ENDPOINT` | OpenTelemetry OTLP endpoint |
| `ARGOCD_SERVER` | Argo CD server URL (sync/rollback, *Pro*) |
| `ARGOCD_TOKEN` | Argo CD API token (sync/rollback, *Pro*) |
| `KUBECRAFT_PROMETHEUS_URL` | Prometheus base URL |
| `KUBECRAFT_PROMETHEUS_TOKEN` | Optional Prometheus bearer token |
| `KUBECRAFT_PROMETHEUS_USER` / `KUBECRAFT_PROMETHEUS_PASSWORD` | Optional Prometheus basic auth |
| `KUBECRAFT_LOKI_URL` | Loki base URL |
| `KUBECRAFT_LOKI_TOKEN` | Optional Loki bearer token |
| `KUBECRAFT_LOKI_USER` / `KUBECRAFT_LOKI_PASSWORD` | Optional Loki basic auth |
| `KUBECRAFT_LOKI_ORG_ID` | Optional Loki tenant header |
| `KUBECRAFT_LICENSE_KEY` | KubeCraft Pro license key override (unused by the Community Edition) |
| `KUBECRAFT_EMAIL` | Email used for KubeCraft Pro license registration |

---

## Example Use Cases

- "What's unhealthy in this namespace and why?"
- "Show recent pod failures and related events."
- "Scale this deployment and verify rollout state." *(Pro)*
- "Render architecture for `payments` namespace."
- "Show Argo CD app status and sync drift."
- "Give me a rightsizing report for current workloads." *(Pro)*
- "List GPU workloads and current allocation pressure."

---

## Security & Access Model

KubeCraft follows your Kubernetes credentials and RBAC permissions from kubeconfig.  
What the assistant can see or do is bounded by cluster authz policies you already enforce.

Recommended practices:

- Use least-privilege service accounts/contexts
- Separate read-only and admin contexts by environment
- Restrict production write actions via RBAC and policy controls
- Audit actions using your existing Kubernetes + platform logging stack

---

## Licensing

This image is the KubeCraft **Community Edition**: open source under the MIT License, all 73 tools, no trial and no license key.

**KubeCraft Pro** is a separately licensed add-on from CloudCraft Labs (67 more tools, 30-day trial, commercial license keys); see https://cloudcraftlabs.io/pricing.

- `get_license_info` reports the Community edition in this image
- `register_license` explains that registration applies to KubeCraft Pro

---

## Who It's For

- Platform engineering teams
- DevOps / SRE practitioners
- Kubernetes consultants and MSPs
- AI-first engineering teams standardizing cluster workflows in Cursor/Claude

---

## Support & Roadmap

For setup help, feature requests, and roadmap updates, see the project repository/docs and issue tracker.

---

## Tagline Ideas (optional for Docker Hub branding)

- **Your Kubernetes copilot inside Cursor and Claude**
- **Talk to Kubernetes. Get answers, actions, and diagrams**
- **Ask your cluster anything. See everything. Fix faster.**
