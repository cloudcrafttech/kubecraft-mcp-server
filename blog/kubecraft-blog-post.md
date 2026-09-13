# KubeCraft: Talk to Your Kubernetes Cluster Like a Colleague

*Managing Kubernetes shouldn't feel like decoding ancient scrolls.*

---

If you manage Kubernetes, you know the drill. You run `kubectl get pods` for the hundredth time today. You jump between terminal tabs, dashboards, and YAML files trying to figure out why a deployment is unhealthy. You copy-paste error messages into search engines and hope someone on Stack Overflow had the same problem three years ago.

What if you could just ask, "Hey, what's wrong with my cluster?" — and get a real answer?

That's KubeCraft. It's an MCP server that connects your AI assistant directly to your Kubernetes cluster. No more context-switching. No more memorizing flags. Just ask questions in plain English and get back clear answers, rich visual diagrams, and real-time cluster data.

![KubeCraft Premium Architecture Diagram — default namespace](images/01-hero-premium-default.png)
*A glassmorphism-style architecture dashboard generated in one command, rendered inline in your AI assistant.*

---

## What Is KubeCraft?

KubeCraft is built on the **Model Context Protocol** (MCP) — an open standard that lets AI assistants talk to external tools. Think of MCP as a universal adapter: it lets tools like Cursor, Claude Desktop, or Claude Code reach out and interact with systems on your behalf.

KubeCraft plugs into this protocol and gives your AI assistant full visibility into your Kubernetes cluster. It ships with **47 tools across 10 categories** — from reading pod logs and describing resources to scaling deployments, managing Helm charts, and generating visual architecture diagrams.

This is not just a wrapper around `kubectl`. KubeCraft talks directly to the Kubernetes API. It understands your cluster's structure, health, resource relationships, and costs. And it presents all of this in a way that both you and your AI assistant can reason about.

![KubeCraft Architecture Flow](images/05-architecture-flow.png)
*How it works: You speak natural language → your AI assistant calls KubeCraft via MCP → KubeCraft queries the Kubernetes API → results come back as structured answers and rich visuals.*

---

## See Everything at a Glance

Most Kubernetes dashboards show you one thing at a time — a list of pods here, a service detail there. KubeCraft generates **complete architecture views** of your cluster in a single command.

### Cluster Topology

Want a bird's-eye view? The cluster topology tool maps out your nodes, namespaces, and pod distribution. It renders as a Mermaid diagram right inside your chat window — no browser tabs needed.

![KubeCraft Cluster Topology](images/02-cluster-topology.png)
*Cluster topology showing nodes, namespaces, and pod distribution — rendered directly in your AI chat. No external tool required.*

### Premium Architecture Diagrams

For a deeper look, the premium renderer creates **pixel-perfect PNG dashboards** with glassmorphism cards, color-coded resource types, connection lines showing relationships, and a complete legend.

KubeCraft visualizes **13 resource types**: Pods, Services, Deployments, DaemonSets, StatefulSets, ReplicaSets, Ingresses, ConfigMaps, Secrets, PVCs, NetworkPolicies, Jobs, and CronJobs.

Here's the `kube-system` namespace. Notice the DaemonSets section at the bottom — `kindnet` (cluster networking) and `kube-proxy` running on every node:

![KubeCraft Premium Architecture — kube-system namespace](images/03-premium-kube-system.png)
*The kube-system namespace with DaemonSets, ConfigMaps, Secrets, and deployment pipelines — all in one view.*

> **Key takeaway:** You don't need to run five different commands to understand your namespace. One tool call gives you the complete picture.

---

## The 3D Experience

Sometimes flat diagrams aren't enough. KubeCraft includes an **interactive 3D topology viewer** powered by Three.js that you can open in any web browser.

### What You Get

- **Concentric ring layout** — each namespace gets its own ring, with resources placed around it
- **Distinct 3D shapes** — Pods are spheres, Deployments are boxes, Services are cylinders, DaemonSets are octahedrons, and so on for all 13 resource types
- **Namespace filtering** — click a namespace in the sidebar to focus on just those resources
- **Search** — find any resource by name instantly
- **Click-to-inspect** — click on any object to see its full details in the info panel
- **Dark and light themes** — toggle between them with one click
- **Glow effects and Bezier connections** — relationship lines between resources are visible and beautiful

![KubeCraft 3D Topology — Dark Theme](images/04-3d-topology-dark.png)
*The interactive 3D topology viewer in dark mode. Click any resource to inspect it — here a CoreDNS pod shows its namespace, status, and node. The sidebar lets you filter by namespace or resource type.*

### Built-In AI Terminal

At the bottom of the 3D viewer, there's a terminal that responds to **natural language queries** about your cluster. Type things like:

- `cluster health` — get a quick health summary
- `list pods` — see all pods in a table
- `list daemonsets` — show DaemonSet status
- `describe service httpbin` — get details about a specific service
- `count pods` — count by namespace
- `summary` — full cluster summary with resource counts

The terminal supports command history (arrow keys), auto-scrolling, and expand/collapse. It queries the embedded cluster data directly — no round-trips needed.

![KubeCraft 3D Topology — Light Theme with AI Terminal](images/04-3d-topology-light.png)
*Light theme with the AI terminal expanded. The "list pods" command returns a live table of every pod in the cluster — name, namespace, status, and node — right inside the 3D viewer.*

> **Key takeaway:** The 3D viewer turns your cluster into something you can explore, rotate, and interrogate — not just read about.

---

## Not Just Pretty Pictures — Real Operations

KubeCraft isn't only about visualization. It's a full operational toolkit.

### Diagnostics

- **Diagnose pods** — get root-cause analysis for unhealthy pods with suggested fixes
- **Read logs** — stream logs from any pod or container
- **Describe resources** — get the full spec, status, and events for any Kubernetes object

### Cluster Management

- **Scale deployments** — change replica counts with a single command
- **Restart workloads** — rolling restart any deployment
- **Apply manifests** — create or update resources from YAML

### Helm Charts

- **List releases** — see all Helm releases across namespaces
- **Install and uninstall** — manage Helm charts directly
- **Get values** — inspect current chart values

### Cost Analysis

KubeCraft estimates your monthly cloud spend per namespace and flags wasted resources:

```
NAMESPACE             PODS  CPU REQ    MEM REQ    EST $/MONTH
default                  2  100m       0.12Gi     $2.63
kube-system              8  950m       0.28Gi     $22.33
sample-apps              2  100m       0.12Gi     $2.63
────────────────────────────────────────────────────────────
Total estimated monthly cost: $27.58
```
*Cost analysis output from KubeCraft — broken down by namespace with CPU and memory requests.*

### Multi-Cluster and OpenShift

Switch between cluster contexts seamlessly. If you run OpenShift, KubeCraft auto-detects it and adds support for Routes, Projects, Builds, and DeploymentConfigs.

> **Key takeaway:** KubeCraft handles the full lifecycle — from understanding your cluster to making changes and tracking costs.

---

## Works Everywhere

KubeCraft runs as a Docker container. It works with any Kubernetes distribution and any MCP-compatible AI assistant.

### Supported Kubernetes Distributions

| Distribution | Status |
|---|---|
| Vanilla Kubernetes | ✅ Full support |
| Docker Desktop (KinD) | ✅ Full support |
| Amazon EKS | ✅ Full support |
| Azure AKS | ✅ Full support |
| Google GKE | ✅ Full support |
| MicroK8s | ✅ Full support |
| k3s / Rancher | ✅ Full support |
| Red Hat OpenShift | ✅ Full support + Routes, Projects, Builds |
| Canonical MAAS / Kubernetes | ✅ Full support |

### Supported AI Assistants

| Assistant | Configuration |
|---|---|
| Cursor | `.cursor/mcp.json` |
| Claude Desktop | `claude_desktop_config.json` |
| Claude Code | `~/.claude/mcp.json` |

### Editions & Licensing

The KubeCraft **Community Edition** is open source under the MIT License — 73 tools, no trial and no license key. **KubeCraft Pro** is a separately licensed add-on that adds 67 more tools (140 total), with a 30-day trial and commercial license keys.

> **Key takeaway:** Pull the Docker image, point it at your kubeconfig, and you're running in 30 seconds.

---

## Get Started

### 1. Pull the Docker Image

```bash
docker pull cloudcraftlabs/kubecraft-mcp:latest
```

### 2. Configure Your MCP Client

Add this to your MCP client configuration (e.g., `.cursor/mcp.json`):

```json
{
  "mcpServers": {
    "kubecraft": {
      "command": "docker",
      "args": [
        "run", "--rm", "-i", "--network=host",
        "-v", "$HOME/.kube:/home/mcp/.kube:ro",
        "-e", "KUBECONFIG=/home/mcp/.kube/config",
        "cloudcraftlabs/kubecraft-mcp:latest"
      ]
    }
  }
}
```

### 3. Start Talking to Your Cluster

Open your AI assistant and try:

- *"Show me the health of my cluster"*
- *"Render the architecture of the default namespace"*
- *"What pods are failing and why?"*
- *"Generate a 3D topology of my cluster"*
- *"How much is this cluster costing me per month?"*

---

**KubeCraft is built by [CloudCraft Labs](https://www.cloudcraftlabs.io)** — the team behind UniCraft (AI gateway and routing platform) and GovCraft (AI governance for regulated industries).

[**Try KubeCraft free for 30 days →**](https://www.cloudcraftlabs.io/products/kubecraft)
