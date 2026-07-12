# KubeCraft MCP Server — Product Roadmap

This document translates the [gap analysis](#related-documents) into a **prioritized, phased plan**. It is a living artifact: revise it when customer feedback, security review, or release scope changes.

## Principles

1. **Trust first** — Prefer read-only visibility, dry-run defaults, and metadata-only handling of sensitive objects (for example secrets) over destructive or opaque automation.
2. **MCP-native value** — Every feature should make AI assistants *more accurate and safer* when operating clusters, not merely duplicate kubectl.
3. **Progressive enhancement** — Optional integrations (Prometheus, policy CRDs, cert-manager) must degrade gracefully when APIs or CRDs are missing.
4. **Shipping beats breadth** — Prefer fewer, well-tested tools per wave over a large surface area with uneven quality.

## Current baseline (reference)

As of the last roadmap update, the server exposes **140 tools** across cluster discovery, workloads (DaemonSet, StatefulSet, CronJob/Job, pod disruption analysis), diagnostics, visualization (Mermaid, PNG, 3D with EmbeddedResource + auto-open), management (including `validate_manifest`), platform safety (RBAC, storage, TLS, network, **Kyverno/Gatekeeper policy summaries**), **security posture** (PSS summary, ServiceAccount audit, Trivy image vulnerabilities, secret hygiene), **cluster intelligence** (health score, API deprecation scanner, unused resource cleanup), **advanced storage** (CSI drivers, VolumeSnapshots, storage capacity planning), **advanced networking** (IngressClasses, service mesh detection, CNI detection, CoreDNS diagnostics, NetworkPolicy reachability analysis, Mermaid policy graph, pure-logic pod reachability simulator, egress-allowances graph, unprotected-workload detector, LoadBalancer audit, port-conflict check, in-cluster DNS lookup), **ingress audit** (per-Ingress endpoint health, TLS expiry, Mermaid topology graph, synthetic connectivity probe), **access control** (RBAC YAML generators for grant-namespace, grant-resource least-privilege, and revoke), **compliance reporting** (single-tool aggregation across CIS/SOC 2/ISO 27001/NIST/PCI-DSS/HIPAA with Markdown + PDF + DOCX export, multi-cluster optional), **CRD & operator essentials** (CRD inventory, single-CRD describe, CR census, operator detection via OLM + known-group + Deployment-pattern signals, finalizer audit with unstuck recipes, operator-RBAC risk audit, orphan-CR detector, multi-version CRD audit, OLM Subscriptions/InstallPlans/CSVs, Mermaid operator landscape graph), **Wave 3** Prometheus/Loki queries, GPU PromQL reference and sparkline render, multi-cluster, Helm, cost analysis, OpenShift, GitOps (Argo CD, Flux, Tekton), GPU/accelerators, observability hooks, and licensing. **Waves 1–3** are implemented; select high-value items from Waves 2, 5–8 are shipped. Wave 4 remains in progress. The [README](../README.md) is the source of **shipped** tool inventory.

---

## Wave 1 — Platform safety and clarity (highest ROI)

**Theme:** Answer “who can do what,” “what breaks upgrades,” and “is this change safe” without adding heavy dependencies.

| Initiative | Description | Est. effort | Value |
|------------|-------------|-------------|--------|
| **RBAC inspector** | Read-only tools: summarize Roles/ClusterRoles, bindings, and high-risk rules (wildcards, escalate, bind). Optional: “who can delete pods in namespace X?” style helpers. | M | **Critical** for enterprise adoption and security reviews. |
| **PodDisruptionBudgets** | List PDBs cluster-wide or per namespace; relate minAvailable/maxUnavailable to current ready pods. | S–M | **High** for upgrades, node drains, and on-call. |
| **Server-side validate** | `validate_manifest` (or extend `apply_manifest`): Kubernetes server dry-run and schema validation before apply. | M | **High** — reduces bad applies from LLM suggestions. |
| **Node conditions** | Structured view of NotReady, Memory/Disk/PID pressure, NetworkUnavailable with short remediation hints. | S | **High** for node incident triage. |
| **Gateway API** | Detect `gateway.networking.k8s.io`; list Gateways, HTTPRoutes, GRPCRoutes where present (parallel to Ingress). | M | **High** on GKE/EKS/AKS greenfield. |

**Exit criteria for Wave 1:** A platform engineer can use KubeCraft alone for a **pre-upgrade checklist** (RBAC sanity, PDB coverage, node health, safe manifest validation) on a typical production cluster.

---

## Wave 2 — Storage, TLS, and network posture

**Theme:** Cost, hygiene, and incident prevention in areas that generate long support threads.

| Initiative | Description | Est. effort | Value |
|------------|-------------|-------------|--------|
| **Storage overview** | PVCs, StorageClasses, VolumeAttachments; flag unbound or unusual states; optional capacity summary. | M | **High** for cost and cleanup. |
| **cert-manager health** | If CRDs exist: Certificates, Issuers, Orders; expiry and ready state summary (no private keys in logs). | M | **High** — TLS is a top outage class. |
| **NetworkPolicy summary** | Per-namespace or cluster: counts, default-deny awareness, and pod selectors (text or Mermaid). | M | **Medium–high** for zero-trust narratives. |
| **Endpoints / EndpointSlice** | Correlate Service → backend readiness (“service exists but no ready endpoints”). | S–M | **High** for “app down” debugging. |

**Exit criteria for Wave 2:** Common “storage full / cert expired / service no endpoints” stories are **first-class** without opening five different dashboards.

---

## Wave 3 — Observability and policy (optional integrations)

**Theme:** Connect to data planes you do not own, with strict opt-in configuration.

| Initiative | Description | Est. effort | Value |
|------------|-------------|-------------|--------|
| **Generic Prometheus queries** | Configured base URL + auth; safe, rate-limited `prometheus_query` tool with documented examples (latency, errors, GPU metrics). | M | **High** for SRE workflows. |
| **Loki or log backend (optional)** | Read-only query helper if URL + auth provided; never store credentials in cluster objects. | L | **Medium–high** for correlating events with logs. |
| **Policy engines (read-only)** | If Kyverno/Gatekeeper CRDs exist: violation counts, top policies, affected namespaces. | M–L | **High** for compliance positioning. |
| **GPU metrics maturity** | Document PromQL for DCGM variants; optional range queries for PNG “sparkline” style charts. | M | **Medium** — builds on existing GPU tools. |

**Exit criteria for Wave 3:** Teams with **existing** Prometheus/policy stacks get a **single conversational path** for posture and metrics, without KubeCraft becoming a full observability product.

---

## Wave 4 — Distribution, GitOps depth, and ecosystem

**Theme:** Easier adoption and deeper CD for advanced users.

| Initiative | Description | Est. effort | Value |
|------------|-------------|-------------|--------|
| **Streamable HTTP MCP** | Same tool surface over HTTP/SSE with auth and hardening guide. | L | **High** for trials and non-Docker users. |
| **Argo Rollouts / Flagger** | If CRDs present: rollout status, paused steps, promotion hooks. | M | **Medium** for progressive delivery shops. |
| **Flux depth** | Image automation, receivers, buckets (as CRD lists). | S–M | **Medium** — complements existing Flux tools. |
| **Tekton depth** | PipelineRuns detail, TaskRun logs pointers, Triggers if installed. | M | **Medium** for CI-heavy clusters. |

**Exit criteria for Wave 4:** Clear **distribution story** (Docker + optional remote MCP) and **parity** with common GitOps CI/CD layouts on large clusters.

---

## Wave 5 — Security posture and compliance

**Theme:** Give platform engineers and security teams a single conversational surface for “are we secure?” without replacing dedicated security tools.

| Initiative | Description | Est. effort | Value |
|------------|-------------|-------------|--------|
| **Image vulnerability summary** | If Trivy Operator CRDs (`aquasecurity.github.io`) exist: aggregate VulnerabilityReports per namespace — critical/high/medium counts, top affected images. No built-in scanner; read-only CRD consumer. | M | **High** for security review and audit readiness. |
| **Secret hygiene audit** | Read-only scan: Secrets with no ownerReference (orphaned), Secrets not mounted/referenced by any pod, Secrets older than configurable age threshold. Never exposes secret data — metadata and age only. | M | **High** for compliance and cost hygiene. |
| **Pod Security Standards summary** | Inspect namespace labels for `pod-security.kubernetes.io/{enforce,audit,warn}` and summarize per-namespace posture. Flag namespaces with no PSS labels. | S | **Medium–high** for security baseline checks. |
| **ServiceAccount token audit** | List ServiceAccounts with auto-mounted tokens, SA bound to risky ClusterRoles (via inspect_rbac cross-reference), and SA with no workload references. | S–M | **High** for least-privilege enforcement. |
| **Runtime security events** | If Falco CRDs or Tetragon events exist: read-only summary of recent detections per namespace with severity counts. | M | **Medium** for runtime security visibility. |

**Exit criteria for Wave 5:** A security engineer can run a **pre-audit posture check** — image vulns, secret hygiene, PSS compliance, and SA blast radius — from a single conversation.

---

## Wave 6 — Workload lifecycle and batch operations

**Theme:** Extend management coverage beyond Deployments to the full workload landscape that production clusters use.

| Initiative | Description | Est. effort | Value |
|------------|-------------|-------------|--------|
| **CronJob / Job management** | List CronJobs with schedule, last run, active/succeeded/failed counts. List Jobs with completion status and duration. Trigger CronJob manually (dry-run default). | M | **High** — Jobs/CronJobs are common but currently only reachable via generic `list_resources`. |
| **StatefulSet operations** | List StatefulSets with ordinal status, update strategy, volume claim templates. Scale and rolling-restart with dry-run default (parallels Deployment tools). | S–M | **High** for database/stateful workload operators. |
| **DaemonSet overview** | List DaemonSets with desired/ready/available counts, node selector, update strategy. Rolling restart with dry-run. | S | **Medium** for infrastructure workloads (logging, monitoring agents). |
| **Pod disruption analysis** | Given a node name: simulate `drain` — list pods that would be evicted, check PDB constraints, flag pods with no controller (would be permanently lost). Read-only. | M | **High** for pre-upgrade and pre-maintenance planning. |
| **Resource diff tool** | Compare a local manifest against the live cluster state and return a structured diff (added/removed/changed fields). Complements `validate_manifest`. | M | **Medium–high** for GitOps and manifest review workflows. |

**Exit criteria for Wave 6:** All core workload types (Deployment, StatefulSet, DaemonSet, Job, CronJob) have **first-class list + management** tools, not just generic resource listing.

---

## Wave 7 — Developer experience and cluster intelligence

**Theme:** Make KubeCraft the fastest path from “something is wrong” to “here’s what to do,” with AI-native features that go beyond kubectl parity.

| Initiative | Description | Est. effort | Value |
|------------|-------------|-------------|--------|
| **Cluster health score** | Composite score (0–100) summarizing node health, pending pods, restart rates, PDB coverage, resource pressure, and cert expiry. Provides a single “how healthy is this cluster” number with breakdown. | M | **High** for executive dashboards and quick triage. |
| **Namespace comparison** | Side-by-side comparison of two namespaces (or same namespace across contexts): resource counts, versions, config drift. Useful for staging-vs-production validation. | M | **Medium–high** for environment parity checks. |
| **Deprecation scanner** | Check all deployed resources against the target cluster version’s deprecation and removal list (uses the API discovery endpoint). Flag resources using removed or deprecated API versions. | M | **High** for upgrade preparation. |
| **Event correlation engine** | Intelligent event grouping: given a time window, cluster Warning events by root cause (e.g., all “FailedScheduling” events traced to a node or resource constraint). | M–L | **Medium–high** for incident response. |
| **Natural-language explain** | `explain_resource` tool that returns a human-readable summary of any resource spec — what it does, what it connects to, and potential concerns. Designed for onboarding and learning. | S–M | **Medium** for developer education and onboarding. |
| **Topology change detection** | Compare current cluster topology to a previous snapshot (file-based). Highlight what’s new, removed, or changed. | M | **Medium** for change tracking between sessions. |

**Exit criteria for Wave 7:** A platform engineer answering “what happened while I was away” gets a **health score, change detection, and correlated events** in one conversational flow.

---

## Wave 8 — Cloud provider integrations and FinOps depth

**Theme:** Bridge Kubernetes-native data with cloud provider APIs for actionable cost and infrastructure visibility.

| Initiative | Description | Est. effort | Value |
|------------|-------------|-------------|--------|
| **Cloud cost enrichment** | Optional cloud provider pricing APIs (AWS Pricing, Azure Retail Prices, GCP Cloud Billing) to replace static rates in `analyze_cost`. Auto-detect provider from node labels. | L | **High** for accurate FinOps. |
| **Node pool / instance type awareness** | Parse node labels for cloud instance types; summarize spot vs. on-demand, instance family distribution, and cost-per-node estimates. | M | **Medium–high** for infrastructure cost optimization. |
| **Unused resource cleanup report** | Aggregate: LoadBalancer Services with no endpoints, unbound PVCs older than N days, orphaned ConfigMaps/Secrets, completed Jobs past TTL. Exportable checklist. | M | **High** for cost reduction. |
| **Savings recommendations** | Combine rightsizing report + unused resources + spot opportunities into a single prioritized savings report with estimated monthly impact. | M–L | **High** for FinOps positioning. |

**Exit criteria for Wave 8:** Cost analysis is **cloud-aware** (not just static rates) and produces a **prioritized action list** an engineering manager can hand to their team.

---

## Explicitly deferred or out of scope (for now)

- **Full web UI** as a replacement for kubectl or MCP clients — high maintenance and security burden; a **thin** marketing/trial UI may be reconsidered separately.
- **Built-in image scanning** — vendor-specific; prefer integration hooks or documentation unless a single default (for example Trivy Operator) is chosen deliberately.
- **Replacing** Lens / OpenShift Console / cloud provider consoles — not the product goal; KubeCraft remains **AI-assistant-centric**.
- **Multi-tenant RBAC enforcement** — KubeCraft operates at the level of the kubeconfig it is given; tenant isolation is the cluster admin’s responsibility.
- **Cluster provisioning** — Creating/destroying clusters is out of scope; KubeCraft operates on existing clusters.

---

## How to use this roadmap

1. **Quarterly:** Re-rank waves based on support tickets, sales feedback, and CVE/advisory trends.
2. **Per release:** Move at most **one wave’s** “M” items into commit scope unless staffing allows more.
3. **Each feature:** Update [README](../README.md) tool counts and categories when tools ship; keep this file’s **Wave** sections as intent until delivered.

## Cost & operability

Parallel program to the capability waves above. Targets the cost of running Claude-driven workflows over the MCP surface — both server-side (this repo) and client-side (kubecraft-cloud agent + reference clients).

- Phased program design: [docs/specs/2026-05-08-mcp-cost-optimization-design.md](specs/2026-05-08-mcp-cost-optimization-design.md) — Option C layered rollout, 4-gate phase exits (cost / quality / latency / op-simplicity), 8–16 weeks.
- Cumulative target: **60–80% reduction in $/task** with quality within −5% of baseline.
- Phase 0 (instrumentation & eval harness) is a hard prerequisite — no production cost change ships before the baseline exists.

## Related documents

- Project overview and shipped tools: [README](../README.md)
- Gap analysis that informed this roadmap: internal product review (2026); revise this roadmap when major capability areas change.
- Cost optimization phased program: [docs/specs/2026-05-08-mcp-cost-optimization-design.md](specs/2026-05-08-mcp-cost-optimization-design.md)

---

*Last updated: 2026-05-08. 140-tool baseline — Waves 1–3 shipped plus select high-value items from Waves 2, 5–8 (PSS, SA audit, image vulns, secret hygiene, DaemonSet, StatefulSet, CronJob/Job, pod disruption, health score, deprecation scanner, cleanup report, CSI drivers, VolumeSnapshots, storage capacity, IngressClasses, service mesh detection, CNI detection, CoreDNS diagnostics, network reachability analysis), the **full networking deep-dive set** (NetworkPolicy graph, pod reachability simulator, egress-allowances graph, unprotected-workload detector, LoadBalancer audit, port-conflict check, in-cluster DNS lookup, ingress endpoint + TLS audit, ingress topology graph, synthetic connectivity probe, RBAC grant-namespace + grant-resource + revoke generators), **`generate_compliance_report`** (CIS / SOC 2 / ISO 27001 / NIST 800-53 / PCI-DSS / HIPAA → Markdown + PDF + DOCX), and the **CRD & operator essentials set** (`list_crds`, `describe_crd`, `count_custom_resources`, `detect_operators`, `audit_finalizers`, `audit_operator_rbac`, `find_orphan_crs`, `audit_crd_versions`, `list_olm_subscriptions`, `visualize_operators`). Wave 4 in progress. Update the “Current baseline” section when the tool count or major categories change materially.*
