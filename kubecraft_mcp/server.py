"""KubeCraft MCP Server — Kubernetes visualization and management for Claude/Cursor.

Registers all tools and runs over stdio transport for local Cursor integration.
"""

from __future__ import annotations

import base64
import logging
import time
from typing import Optional

import anyio
from mcp import types
from mcp.server import Server

from kubecraft_mcp.tools import (
    argocd, cluster, diagnostics, flux, gateway_api, gpu, helm, multicluster,
    network_advanced, openshift, operators, platform_posture, policy_budgets,
    policy_engines, rbac_inspector, render, resources, storage_advanced, tekton,
    visualization, workloads,
)
from kubecraft_mcp import licensing, observability, plugins, registry

logging.basicConfig(level=logging.WARNING)
logger = logging.getLogger("kubecraft-mcp")

TOOLS: list[types.Tool] = [
    # ── Cluster Discovery ──────────────────────────────────────────────
    types.Tool(
        name="get_cluster_info",
        title="Get Cluster Info",
        description="Return cluster version, node count, API server URL, and overall health status.",
        inputSchema={
            "type": "object",
            "properties": {},
        },
    ),
    types.Tool(
        name="list_namespaces",
        title="List Namespaces",
        description="List all namespaces with status, age, and labels.",
        inputSchema={
            "type": "object",
            "properties": {},
        },
    ),
    types.Tool(
        name="list_nodes",
        title="List Nodes",
        description="List cluster nodes with roles, status, capacity, and allocatable resources.",
        inputSchema={
            "type": "object",
            "properties": {},
        },
    ),
    types.Tool(
        name="get_node_health",
        title="Get Node Health",
        description=(
            "Structured node conditions (Ready, memory/disk/PID/network pressure) with unhealthy "
            "nodes first and short remediation hints. Read-only."
        ),
        inputSchema={"type": "object", "properties": {}},
    ),
    # ── Resource Listing ───────────────────────────────────────────────
    types.Tool(
        name="list_pods",
        title="List Pods",
        description="List pods in a namespace with status, restarts, age, and container images.",
        inputSchema={
            "type": "object",
            "properties": {
                "namespace": {
                    "type": "string",
                    "description": "Kubernetes namespace (default: 'default')",
                    "default": "default",
                },
                "label_selector": {
                    "type": "string",
                    "description": "Optional label selector (e.g. 'app=nginx')",
                },
            },
        },
    ),
    types.Tool(
        name="list_deployments",
        title="List Deployments",
        description="List deployments in a namespace with replica counts, strategy, and age.",
        inputSchema={
            "type": "object",
            "properties": {
                "namespace": {
                    "type": "string",
                    "description": "Kubernetes namespace (default: 'default')",
                    "default": "default",
                },
            },
        },
    ),
    types.Tool(
        name="list_services",
        title="List Services",
        description="List services in a namespace with type, cluster IP, ports, and selectors.",
        inputSchema={
            "type": "object",
            "properties": {
                "namespace": {
                    "type": "string",
                    "description": "Kubernetes namespace (default: 'default')",
                    "default": "default",
                },
            },
        },
    ),
    types.Tool(
        name="list_ingresses",
        title="List Ingresses",
        description="List ingress resources in a namespace with hosts, paths, and TLS config.",
        inputSchema={
            "type": "object",
            "properties": {
                "namespace": {
                    "type": "string",
                    "description": "Kubernetes namespace (default: 'default')",
                    "default": "default",
                },
            },
        },
    ),
    types.Tool(
        name="list_gateway_api",
        title="List Gateway API Resources",
        description=(
            "If gateway.networking.k8s.io is installed, list Gateways, HTTPRoutes, and GRPCRoutes. "
            "Omit namespace for all namespaces. Read-only."
        ),
        inputSchema={
            "type": "object",
            "properties": {
                "namespace": {
                    "type": "string",
                    "description": "Kubernetes namespace (omit to search all namespaces)",
                },
            },
        },
    ),
    types.Tool(
        name="list_hpas",
        title="List HPAs",
        description="List HorizontalPodAutoscalers with scaling target, min/max/current replicas, metrics, and current utilization.",
        inputSchema={
            "type": "object",
            "properties": {
                "namespace": {
                    "type": "string",
                    "description": "Kubernetes namespace (default: 'default')",
                    "default": "default",
                },
            },
        },
    ),
    types.Tool(
        name="list_resource_quotas",
        title="List Resource Quotas",
        description="List ResourceQuotas showing used vs hard limits, and LimitRanges showing min/max/default resource constraints per namespace.",
        inputSchema={
            "type": "object",
            "properties": {
                "namespace": {
                    "type": "string",
                    "description": "Kubernetes namespace (default: 'default')",
                    "default": "default",
                },
            },
        },
    ),
    types.Tool(
        name="list_pod_disruption_budgets",
        title="List PodDisruptionBudgets",
        description=(
            "List PDBs with minAvailable/maxUnavailable and current vs desired healthy pods. "
            "Omit namespace for all namespaces. Read-only."
        ),
        inputSchema={
            "type": "object",
            "properties": {
                "namespace": {
                    "type": "string",
                    "description": "Kubernetes namespace (omit for cluster-wide list)",
                },
            },
        },
    ),
    types.Tool(
        name="inspect_rbac",
        title="Inspect RBAC",
        description=(
            "Read-only RBAC review: heuristics for risky ClusterRole/Role rules (wildcards, "
            "escalate/bind/impersonate) and a sample of ClusterRoleBindings."
        ),
        inputSchema={
            "type": "object",
            "properties": {
                "namespace": {
                    "type": "string",
                    "description": "If set, limit risky Role scanning to this namespace; ClusterRoles are always scanned cluster-wide",
                },
            },
        },
    ),
    types.Tool(
        name="list_storage_overview",
        title="List Storage Overview",
        description=(
            "StorageClasses, PVCs, PVs, and VolumeAttachments with phase flags (Pending/Lost, "
            "Released/Unbound). Omit namespace to list PVCs in all namespaces. Read-only."
        ),
        inputSchema={
            "type": "object",
            "properties": {
                "namespace": {
                    "type": "string",
                    "description": "If set, only list PVCs in this namespace (other sections stay cluster-wide)",
                },
            },
        },
    ),
    types.Tool(
        name="summarize_network_policies",
        title="Summarize NetworkPolicies",
        description=(
            "List NetworkPolicies with pod selector summary, ingress/egress rule counts, and a "
            "possible default-deny ingress heuristic. Omit namespace for all namespaces. Read-only."
        ),
        inputSchema={
            "type": "object",
            "properties": {
                "namespace": {
                    "type": "string",
                    "description": "Kubernetes namespace (omit for all namespaces)",
                },
            },
        },
    ),
    types.Tool(
        name="summarize_policy_engines",
        title="Summarize Policy Engines",
        description=(
            "Read-only summary: Kyverno PolicyReports / ClusterPolicyReports and Gatekeeper "
            "constraint violation counts when those API groups exist."
        ),
        inputSchema={"type": "object", "properties": {}},
    ),
    types.Tool(
        name="get_gpu_promql_reference",
        title="GPU PromQL Reference",
        description=(
            "Markdown reference for DCGM and common GPU-related PromQL examples (no live query). "
            "Pair with prometheus_query for execution."
        ),
        inputSchema={"type": "object", "properties": {}},
    ),
    types.Tool(
        name="list_resources",
        title="List Resources (Generic)",
        description="Generic resource lister — fetches any Kubernetes resource by kind and API version.",
        inputSchema={
            "type": "object",
            "required": ["kind"],
            "properties": {
                "kind": {
                    "type": "string",
                    "description": "Resource kind (e.g. 'CronJob', 'HorizontalPodAutoscaler')",
                },
                "namespace": {
                    "type": "string",
                    "description": "Namespace (omit for cluster-scoped resources)",
                },
                "api_version": {
                    "type": "string",
                    "description": "API version (default: 'v1', e.g. 'batch/v1', 'apps/v1')",
                    "default": "v1",
                },
            },
        },
    ),
    # ── Diagnostics ────────────────────────────────────────────────────
    types.Tool(
        name="get_pod_logs",
        title="Get Pod Logs",
        description="Fetch logs for a specific pod/container.",
        inputSchema={
            "type": "object",
            "required": ["name"],
            "properties": {
                "name": {
                    "type": "string",
                    "description": "Pod name",
                },
                "namespace": {
                    "type": "string",
                    "description": "Namespace (default: 'default')",
                    "default": "default",
                },
                "container": {
                    "type": "string",
                    "description": "Container name (optional, required for multi-container pods)",
                },
                "tail_lines": {
                    "type": "integer",
                    "description": "Number of lines from the end (default: 100)",
                    "default": 100,
                },
                "previous": {
                    "type": "boolean",
                    "description": "Fetch logs from the previous container instance",
                    "default": False,
                },
            },
        },
    ),
    types.Tool(
        name="describe_resource",
        title="Describe Resource",
        description=(
            "Return the full spec of a Kubernetes resource as YAML or JSON. "
            "Supported kinds: pod, service, deployment, replicaset, statefulset, "
            "daemonset, configmap, secret, ingress, namespace, node, persistentvolumeclaim."
        ),
        inputSchema={
            "type": "object",
            "required": ["kind", "name"],
            "properties": {
                "kind": {
                    "type": "string",
                    "description": "Resource kind (e.g. 'pod', 'deployment')",
                },
                "name": {
                    "type": "string",
                    "description": "Resource name",
                },
                "namespace": {
                    "type": "string",
                    "description": "Namespace (not needed for cluster-scoped resources)",
                },
                "output": {
                    "type": "string",
                    "enum": ["yaml", "json"],
                    "description": "Output format (default: yaml)",
                    "default": "yaml",
                },
            },
        },
    ),
    types.Tool(
        name="get_events",
        title="Get Events",
        description="Fetch recent Kubernetes events, optionally filtered by namespace, resource, or type.",
        inputSchema={
            "type": "object",
            "properties": {
                "namespace": {
                    "type": "string",
                    "description": "Filter by namespace (omit for all namespaces)",
                },
                "resource_name": {
                    "type": "string",
                    "description": "Filter to events involving this resource name",
                },
                "event_type": {
                    "type": "string",
                    "enum": ["Normal", "Warning"],
                    "description": "Filter by event type",
                },
                "limit": {
                    "type": "integer",
                    "description": "Max events to return (default: 50)",
                    "default": 50,
                },
            },
        },
    ),
    types.Tool(
        name="get_resource_usage",
        title="Get Resource Usage",
        description="Fetch CPU/memory usage for pods via the metrics API (requires metrics-server).",
        inputSchema={
            "type": "object",
            "properties": {
                "namespace": {
                    "type": "string",
                    "description": "Namespace (default: 'default')",
                    "default": "default",
                },
            },
        },
    ),
    types.Tool(
        name="diagnose_pod",
        title="Diagnose Pod",
        description="Comprehensive pod diagnosis: status, conditions, container states, events, and recent logs in one call.",
        inputSchema={
            "type": "object",
            "required": ["name"],
            "properties": {
                "name": {
                    "type": "string",
                    "description": "Pod name",
                },
                "namespace": {
                    "type": "string",
                    "description": "Namespace (default: 'default')",
                    "default": "default",
                },
            },
        },
    ),
    # ── Visualization ──────────────────────────────────────────────────
    types.Tool(
        name="visualize_namespace",
        title="Visualize Namespace",
        description=(
            "Generate a Mermaid diagram showing deployments, services, and pods "
            "within a namespace and their connections via selectors."
        ),
        inputSchema={
            "type": "object",
            "properties": {
                "namespace": {
                    "type": "string",
                    "description": "Namespace to visualize (default: 'default')",
                    "default": "default",
                },
            },
        },
    ),
    types.Tool(
        name="visualize_network",
        title="Visualize Network",
        description="Generate a Mermaid diagram mapping services to their backend pods via label selectors.",
        inputSchema={
            "type": "object",
            "properties": {
                "namespace": {
                    "type": "string",
                    "description": "Namespace (omit for all namespaces)",
                },
            },
        },
    ),
    types.Tool(
        name="visualize_cluster_topology",
        title="Visualize Cluster Topology",
        description="Generate a high-level Mermaid diagram of nodes, namespaces, and pod distribution across the cluster.",
        inputSchema={
            "type": "object",
            "properties": {},
        },
    ),
    # ── App Architecture (KubeOrch-style) ───────────────────────────────
    types.Tool(
        name="visualize_app_architecture",
        title="Visualize App Architecture",
        description=(
            "Full KubeOrch-style architecture diagram showing ALL resource types in a namespace: "
            "Ingress → Service → Deployment → Pod, plus ConfigMaps, Secrets, PVCs, "
            "and how they wire together via selectors, env refs, and volume mounts."
        ),
        inputSchema={
            "type": "object",
            "properties": {
                "namespace": {
                    "type": "string",
                    "description": "Namespace to visualize (default: 'default')",
                    "default": "default",
                },
            },
        },
    ),
    # ── Render (PNG images via mermaid.ink) ──────────────────────────────
    types.Tool(
        name="render_cluster_topology",
        title="Render Cluster Topology (PNG)",
        description=(
            "Render the cluster topology diagram as a PNG image. "
            "Shows nodes, namespaces, and pod distribution as a visual image."
        ),
        inputSchema={
            "type": "object",
            "properties": {},
        },
    ),
    types.Tool(
        name="render_namespace",
        title="Render Namespace (PNG)",
        description=(
            "Render a namespace diagram as a PNG image. "
            "Shows deployments, services, pods, and their connections."
        ),
        inputSchema={
            "type": "object",
            "properties": {
                "namespace": {
                    "type": "string",
                    "description": "Namespace to render (default: 'default')",
                    "default": "default",
                },
            },
        },
    ),
    types.Tool(
        name="render_app_architecture",
        title="Render App Architecture (PNG)",
        description=(
            "Render the full KubeOrch-style app architecture as a PNG image. "
            "Shows Ingress → Service → Deployment → Pod plus ConfigMaps, Secrets, PVCs."
        ),
        inputSchema={
            "type": "object",
            "properties": {
                "namespace": {
                    "type": "string",
                    "description": "Namespace to render (default: 'default')",
                    "default": "default",
                },
            },
        },
    ),
    types.Tool(
        name="render_network",
        title="Render Network Map (PNG)",
        description=(
            "Render the service-to-pod network map as a PNG image. "
            "Shows how services route to backend pods via label selectors."
        ),
        inputSchema={
            "type": "object",
            "properties": {
                "namespace": {
                    "type": "string",
                    "description": "Namespace (omit for all namespaces)",
                },
            },
        },
    ),
    types.Tool(
        name="render_gpu_dashboard",
        title="Render GPU Allocation Dashboard (PNG)",
        description=(
            "Render a PNG dashboard of GPU extended resources per node (allocatable) vs "
            "sum of pod requests. Requires nodes with GPU resources or workloads requesting GPUs."
        ),
        inputSchema={"type": "object", "properties": {}},
    ),
    types.Tool(
        name="render_gpu_metrics",
        title="Render GPU Utilization Chart (PNG)",
        description=(
            "Render a PNG bar chart from Prometheus DCGM metric DCGM_FI_DEV_GPU_UTIL. "
            "Requires KUBECRAFT_PROMETHEUS_URL and DCGM exporter."
        ),
        inputSchema={"type": "object", "properties": {}},
    ),
    types.Tool(
        name="render_gpu_sparkline",
        title="Render GPU Metrics Sparkline (PNG)",
        description=(
            "PNG sparkline from a Prometheus range query (default DCGM_FI_DEV_GPU_UTIL, last hour). "
            "Requires KUBECRAFT_PROMETHEUS_URL."
        ),
        inputSchema={
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "description": "PromQL for range query (default: DCGM_FI_DEV_GPU_UTIL)",
                },
                "duration_seconds": {
                    "type": "integer",
                    "description": "Window length in seconds (default 3600, max 86400)",
                    "default": 3600,
                },
                "step": {
                    "type": "string",
                    "description": "Range step (default 15s)",
                    "default": "15s",
                },
            },
        },
    ),
    # ── Management (destructive — dry_run=true by default) ─────────────
    # ── Multi-Cluster ─────────────────────────────────────────────────
    types.Tool(
        name="list_contexts",
        title="List Kubeconfig Contexts",
        description="List all kubeconfig contexts with cluster, user, namespace, and which is active.",
        inputSchema={"type": "object", "properties": {}},
    ),
    types.Tool(
        name="switch_context",
        title="Switch Kubeconfig Context",
        description="Switch the active kubeconfig context. All subsequent tool calls will use this cluster.",
        inputSchema={
            "type": "object",
            "required": ["context"],
            "properties": {
                "context": {"type": "string", "description": "Context name to switch to"},
            },
        },
    ),
    # ── Pod Exec ──────────────────────────────────────────────────────
    # ── Helm ──────────────────────────────────────────────────────────
    types.Tool(
        name="helm_list",
        title="List Helm Releases",
        description="List Helm releases with status, chart, app version, and revision number.",
        inputSchema={
            "type": "object",
            "properties": {
                "namespace": {
                    "type": "string",
                    "description": "Namespace (omit for all namespaces)",
                },
                "all_namespaces": {
                    "type": "boolean",
                    "description": "List across all namespaces (default: true when namespace is omitted)",
                    "default": True,
                },
            },
        },
    ),
    types.Tool(
        name="helm_get_values",
        title="Get Helm Release Values",
        description="Show user-supplied values for a specific Helm release.",
        inputSchema={
            "type": "object",
            "required": ["release"],
            "properties": {
                "release": {"type": "string", "description": "Helm release name"},
                "namespace": {
                    "type": "string",
                    "description": "Namespace (default: 'default')",
                    "default": "default",
                },
            },
        },
    ),
    # ── Cost Analysis ─────────────────────────────────────────────────
    # ── Observability ─────────────────────────────────────────────────
    types.Tool(
        name="get_server_stats",
        title="Get Server Stats",
        description="Return KubeCraft MCP server stats: total calls, errors, average latency per tool, and uptime.",
        inputSchema={"type": "object", "properties": {}},
    ),
    # ── 3D Visualization ──────────────────────────────────────────────
    # ── OpenShift ─────────────────────────────────────────────────────
    types.Tool(
        name="openshift_detect",
        title="Detect OpenShift Cluster",
        description=(
            "Detect whether the cluster is OpenShift and return OCP version, console URL, "
            "and registered OpenShift API groups. Works on any cluster."
        ),
        inputSchema={"type": "object", "properties": {}},
    ),
    types.Tool(
        name="openshift_list_routes",
        title="List OpenShift Routes",
        description=(
            "List OpenShift Routes with host, path, TLS termination, and target service. "
            "Returns a compatibility notice on non-OpenShift clusters."
        ),
        inputSchema={
            "type": "object",
            "properties": {
                "namespace": {
                    "type": "string",
                    "description": "Namespace (omit for all namespaces)",
                },
            },
        },
    ),
    types.Tool(
        name="openshift_list_projects",
        title="List OpenShift Projects",
        description=(
            "List OpenShift Projects with status, requester, and display name. "
            "Returns a compatibility notice on non-OpenShift clusters."
        ),
        inputSchema={"type": "object", "properties": {}},
    ),
    types.Tool(
        name="openshift_list_builds",
        title="List OpenShift BuildConfigs",
        description=(
            "List OpenShift BuildConfigs with build strategy, source type, git URI, and build count. "
            "Returns a compatibility notice on non-OpenShift clusters."
        ),
        inputSchema={
            "type": "object",
            "properties": {
                "namespace": {
                    "type": "string",
                    "description": "Namespace (omit for all namespaces)",
                },
            },
        },
    ),
    # ── ArgoCD ────────────────────────────────────────────────────────
    types.Tool(
        name="argocd_detect",
        title="Detect ArgoCD",
        description="Detect whether ArgoCD is installed and report application/project counts and REST API config status.",
        inputSchema={"type": "object", "properties": {}},
    ),
    types.Tool(
        name="argocd_list_apps",
        title="List ArgoCD Applications",
        description="List ArgoCD Applications with sync status, health, source repo, revision, and target namespace.",
        inputSchema={
            "type": "object",
            "properties": {
                "namespace": {
                    "type": "string",
                    "description": "ArgoCD namespace (omit for all namespaces)",
                },
            },
        },
    ),
    types.Tool(
        name="argocd_list_projects",
        title="List ArgoCD Projects",
        description="List ArgoCD AppProjects with allowed source repos, destination namespaces, and role count.",
        inputSchema={"type": "object", "properties": {}},
    ),
    # ── Flux CD ───────────────────────────────────────────────────────
    types.Tool(
        name="flux_detect",
        title="Detect Flux CD",
        description="Detect whether Flux CD is installed and report source/kustomization/helmrelease counts.",
        inputSchema={"type": "object", "properties": {}},
    ),
    types.Tool(
        name="flux_list_sources",
        title="List Flux Sources",
        description="List Flux GitRepositories and HelmRepositories with ready status, URL, and artifact revision.",
        inputSchema={
            "type": "object",
            "properties": {
                "namespace": {
                    "type": "string",
                    "description": "Namespace (omit for all namespaces)",
                },
            },
        },
    ),
    types.Tool(
        name="flux_list_kustomizations",
        title="List Flux Kustomizations",
        description="List Flux Kustomizations with ready status, source reference, path, and last applied revision.",
        inputSchema={
            "type": "object",
            "properties": {
                "namespace": {
                    "type": "string",
                    "description": "Namespace (omit for all namespaces)",
                },
            },
        },
    ),
    types.Tool(
        name="flux_list_helmreleases",
        title="List Flux HelmReleases",
        description="List Flux HelmReleases with ready status, chart name, version, release name, and values summary.",
        inputSchema={
            "type": "object",
            "properties": {
                "namespace": {
                    "type": "string",
                    "description": "Namespace (omit for all namespaces)",
                },
            },
        },
    ),
    types.Tool(
        name="visualize_flux",
        title="Visualize Flux CD (Mermaid)",
        description="Generate a Mermaid diagram of Flux sources flowing into Kustomizations and HelmReleases with ready status colors.",
        inputSchema={
            "type": "object",
            "properties": {
                "namespace": {
                    "type": "string",
                    "description": "Filter to specific namespace (omit for all)",
                },
            },
        },
    ),
    # ── Tekton ────────────────────────────────────────────────────────
    types.Tool(
        name="tekton_detect",
        title="Detect Tekton",
        description="Detect whether Tekton is installed and report pipeline/task/run counts.",
        inputSchema={"type": "object", "properties": {}},
    ),
    types.Tool(
        name="tekton_list_pipelines",
        title="List Tekton Pipelines",
        description="List Tekton Pipelines with task count and last PipelineRun status.",
        inputSchema={
            "type": "object",
            "properties": {
                "namespace": {
                    "type": "string",
                    "description": "Namespace (omit for all namespaces)",
                },
            },
        },
    ),
    types.Tool(
        name="tekton_list_runs",
        title="List Tekton PipelineRuns",
        description="List recent Tekton PipelineRuns with status, duration, start time, and task run count.",
        inputSchema={
            "type": "object",
            "properties": {
                "namespace": {
                    "type": "string",
                    "description": "Namespace (omit for all namespaces)",
                },
                "limit": {
                    "type": "integer",
                    "description": "Max runs to return (default: 20)",
                    "default": 20,
                },
            },
        },
    ),
    types.Tool(
        name="tekton_list_tasks",
        title="List Tekton Tasks",
        description="List Tekton Tasks with step count and parameter count.",
        inputSchema={
            "type": "object",
            "properties": {
                "namespace": {
                    "type": "string",
                    "description": "Namespace (omit for all namespaces)",
                },
            },
        },
    ),
    # ── Cross-Tool GitOps/CD Visualization ────────────────────────────
    # ── GPU / Accelerators ────────────────────────────────────────────
    types.Tool(
        name="list_gpu_workloads",
        title="List GPU Workloads",
        description=(
            "List pods that request or limit GPU extended resources (e.g. nvidia.com/gpu) "
            "with node, phase, requests, and limits."
        ),
        inputSchema={
            "type": "object",
            "properties": {
                "namespace": {
                    "type": "string",
                    "description": "Kubernetes namespace (omit for all namespaces)",
                },
            },
        },
    ),
    types.Tool(
        name="gpu_cluster_readiness",
        title="GPU Cluster Readiness",
        description=(
            "Heuristic scan for GPU device plugins, GPU operator workloads, and GPU-related CRDs."
        ),
        inputSchema={"type": "object", "properties": {}},
    ),
    # ── License ────────────────────────────────────────────────────────
    types.Tool(
        name="get_license_info",
        title="License Information",
        description="Show current KubeCraft license status, type, expiry, hardware ID, email, and purchase/renewal instructions.",
        inputSchema={
            "type": "object",
            "properties": {},
        },
    ),
    types.Tool(
        name="register_license",
        title="Register License",
        description=(
            "Register or update your email address and optionally apply a new license key. "
            "Binds the license to the current machine's hardware fingerprint. "
            "Works even when the license is expired."
        ),
        inputSchema={
            "type": "object",
            "required": ["email"],
            "properties": {
                "email": {
                    "type": "string",
                    "description": "Your email address to associate with this license",
                },
                "license_key": {
                    "type": "string",
                    "description": "Optional new license key to apply (replaces existing token)",
                },
            },
        },
    ),
    # ── Security Posture (Wave 5) ────────────────────────────────────
    # ── Workloads (Wave 6) ───────────────────────────────────────────
    types.Tool(
        name="list_daemonsets",
        title="List DaemonSets",
        description=(
            "List DaemonSets with desired/ready/available/updated counts, node selector, and "
            "update strategy. Omit namespace for all namespaces. Read-only."
        ),
        inputSchema={
            "type": "object",
            "properties": {
                "namespace": {
                    "type": "string",
                    "description": "Kubernetes namespace (omit for all namespaces)",
                },
            },
        },
    ),
    types.Tool(
        name="list_statefulsets",
        title="List StatefulSets",
        description=(
            "List StatefulSets with ready/updated/current counts, update strategy, "
            "and headless service name. Omit namespace for all namespaces. Read-only."
        ),
        inputSchema={
            "type": "object",
            "properties": {
                "namespace": {
                    "type": "string",
                    "description": "Kubernetes namespace (omit for all namespaces)",
                },
            },
        },
    ),
    types.Tool(
        name="list_cronjobs",
        title="List CronJobs",
        description=(
            "List CronJobs with schedule, suspend status, active job count, and last schedule time. "
            "Omit namespace for all namespaces. Read-only."
        ),
        inputSchema={
            "type": "object",
            "properties": {
                "namespace": {
                    "type": "string",
                    "description": "Kubernetes namespace (omit for all namespaces)",
                },
            },
        },
    ),
    types.Tool(
        name="list_jobs",
        title="List Jobs",
        description=(
            "List Jobs with completion status, duration, and succeeded/failed counts. "
            "Omit namespace for all namespaces. Read-only."
        ),
        inputSchema={
            "type": "object",
            "properties": {
                "namespace": {
                    "type": "string",
                    "description": "Kubernetes namespace (omit for all namespaces)",
                },
            },
        },
    ),
    # ── Cluster Intelligence (Wave 7–8) ──────────────────────────────
    # ── Advanced Storage ─────────────────────────────────────────────
    types.Tool(
        name="list_csi_drivers",
        title="List CSI Drivers",
        description=(
            "List installed CSI drivers with their capabilities (attach, capacity tracking, "
            "pod info, fsGroup policy) and per-node registration status from CSINode objects."
        ),
        inputSchema={"type": "object", "properties": {}},
    ),
    # ── Advanced Networking ──────────────────────────────────────────
    types.Tool(
        name="list_ingress_classes",
        title="List Ingress Classes",
        description=(
            "List IngressClass resources with controller, default status, and parameter references. "
            "Identifies which IngressClass is the cluster default."
        ),
        inputSchema={"type": "object", "properties": {}},
    ),
    types.Tool(
        name="detect_service_mesh",
        title="Detect Service Mesh",
        description=(
            "Detect installed service meshes (Istio, Linkerd, Cilium, Contour, Kuma, Consul Connect) "
            "by API groups. For Istio/Linkerd: shows namespace injection labels and sidecar container "
            "counts from a pod sample."
        ),
        inputSchema={"type": "object", "properties": {}},
    ),
    types.Tool(
        name="detect_cni",
        title="Detect CNI Plugin",
        description=(
            "Detect the cluster CNI plugin from node annotations, known DaemonSets (Calico, Cilium, "
            "Flannel, AWS VPC CNI, Azure CNI, Weave, Antrea, etc.), and pod CIDRs."
        ),
        inputSchema={"type": "object", "properties": {}},
    ),
    types.Tool(
        name="diagnose_coredns",
        title="Diagnose CoreDNS",
        description=(
            "Check CoreDNS deployment health: replica readiness, Corefile configuration (plugins, "
            "forwarding), kube-dns Service ClusterIP and endpoint count. Flags single-replica or "
            "degraded states."
        ),
        inputSchema={"type": "object", "properties": {}},
    ),
    types.Tool(
        name="dns_lookup",
        title="DNS Lookup (cluster view)",
        description=(
            "Resolve a hostname from inside the cluster by execing nslookup/getent/python in a "
            "running pod. Compares cluster-DNS view to external DNS to detect split-horizon issues."
        ),
        inputSchema={
            "type": "object",
            "properties": {
                "hostname": {"type": "string", "description": "Hostname to resolve"},
                "record_type": {
                    "type": "string",
                    "enum": ["A", "AAAA", "CNAME", "MX", "TXT", "SRV"],
                    "description": "DNS record type (default A)",
                },
            },
            "required": ["hostname"],
        },
    ),
    # ── CRD & Operator essentials ────────────────────────────────────
    types.Tool(
        name="list_crds",
        title="List CustomResourceDefinitions",
        description=(
            "Inventory every CRD with group, kind, scope, served versions, stored version, age, "
            "and an owner hint (Helm release / OLM CSV / known operator). Optional `count_instances` "
            "includes per-CRD instance counts (slower)."
        ),
        inputSchema={
            "type": "object",
            "properties": {
                "group": {"type": "string", "description": "Optional API group filter (e.g. `argoproj.io`)"},
                "count_instances": {"type": "boolean", "description": "Include per-CRD instance counts (slower)"},
            },
        },
    ),
    types.Tool(
        name="describe_crd",
        title="Describe a CRD",
        description=(
            "Detail on a single CRD: full version list, conversion strategy, printer columns, "
            "subresources, validation summary, instance count per version, and risk flags "
            "(no schema, preserveUnknownFields, multi-version with no conversion webhook)."
        ),
        inputSchema={
            "type": "object",
            "properties": {
                "name": {"type": "string", "description": "CRD name (e.g. `applications.argoproj.io`)"},
            },
            "required": ["name"],
        },
    ),
    types.Tool(
        name="count_custom_resources",
        title="Count Custom Resources",
        description=(
            "Cluster-wide CR census: count instances of every CRD. Catches operator bloat — "
            "thousands of abandoned CronJobs, sprawling VirtualServices, stale ApplicationSets. "
            "Returns top N by count."
        ),
        inputSchema={
            "type": "object",
            "properties": {
                "group": {"type": "string", "description": "Optional API group filter"},
                "min_count": {"type": "integer", "description": "Hide CRDs with fewer than N instances (default 0)"},
                "top_n": {"type": "integer", "description": "Show top N CRDs by count (default 50)"},
            },
        },
    ),
    types.Tool(
        name="detect_operators",
        title="Detect Operators",
        description=(
            "Detect operators running on the cluster by combining signals: known API groups, "
            "OLM ClusterServiceVersions, Deployment naming patterns (*-operator, *-controller, "
            "*-manager), and operator-style labels. Reports each operator's source, managed CRDs, "
            "ServiceAccount, deployment health."
        ),
        inputSchema={"type": "object", "properties": {}},
    ),
]

TOOL_DISPATCH = {
    "get_cluster_info": lambda args: cluster.get_cluster_info(),
    "list_namespaces": lambda args: cluster.list_namespaces(),
    "list_nodes": lambda args: cluster.list_nodes(),
    "get_node_health": lambda args: cluster.get_node_health(),
    "list_pods": lambda args: resources.list_pods(
        namespace=args.get("namespace", "default"),
        label_selector=args.get("label_selector"),
    ),
    "list_deployments": lambda args: resources.list_deployments(
        namespace=args.get("namespace", "default"),
    ),
    "list_services": lambda args: resources.list_services(
        namespace=args.get("namespace", "default"),
    ),
    "list_ingresses": lambda args: resources.list_ingresses(
        namespace=args.get("namespace", "default"),
    ),
    "list_gateway_api": lambda args: gateway_api.list_gateway_api(
        namespace=args.get("namespace"),
    ),
    "list_hpas": lambda args: resources.list_hpas(
        namespace=args.get("namespace", "default"),
    ),
    "list_resource_quotas": lambda args: resources.list_resource_quotas(
        namespace=args.get("namespace", "default"),
    ),
    "list_pod_disruption_budgets": lambda args: policy_budgets.list_pod_disruption_budgets(
        namespace=args.get("namespace"),
    ),
    "inspect_rbac": lambda args: rbac_inspector.inspect_rbac(
        namespace=args.get("namespace"),
    ),
    "list_storage_overview": lambda args: platform_posture.list_storage_overview(
        namespace=args.get("namespace"),
    ),
    "summarize_network_policies": lambda args: platform_posture.summarize_network_policies(
        namespace=args.get("namespace"),
    ),
    "summarize_policy_engines": lambda args: policy_engines.summarize_policy_engines(),
    "get_gpu_promql_reference": lambda args: gpu.get_gpu_promql_reference(),
    "list_resources": lambda args: resources.list_resources(
        kind=args["kind"],
        namespace=args.get("namespace"),
        api_version=args.get("api_version", "v1"),
    ),
    "get_pod_logs": lambda args: diagnostics.get_pod_logs(
        name=args["name"],
        namespace=args.get("namespace", "default"),
        container=args.get("container"),
        tail_lines=args.get("tail_lines", 100),
        previous=args.get("previous", False),
    ),
    "describe_resource": lambda args: diagnostics.describe_resource(
        kind=args["kind"],
        name=args["name"],
        namespace=args.get("namespace"),
        output=args.get("output", "yaml"),
    ),
    "get_events": lambda args: diagnostics.get_events(
        namespace=args.get("namespace"),
        resource_name=args.get("resource_name"),
        event_type=args.get("event_type"),
        limit=args.get("limit", 50),
    ),
    "get_resource_usage": lambda args: diagnostics.get_resource_usage(
        namespace=args.get("namespace", "default"),
    ),
    "diagnose_pod": lambda args: diagnostics.diagnose_pod(
        name=args["name"],
        namespace=args.get("namespace", "default"),
    ),
    "visualize_namespace": lambda args: visualization.visualize_namespace(
        namespace=args.get("namespace", "default"),
    ),
    "visualize_network": lambda args: visualization.visualize_network(
        namespace=args.get("namespace"),
    ),
    "visualize_cluster_topology": lambda args: visualization.visualize_cluster_topology(),
    "visualize_app_architecture": lambda args: visualization.visualize_app_architecture(
        namespace=args.get("namespace", "default"),
    ),
    "render_cluster_topology": None,
    "render_namespace": None,
    "render_network": None,
    "render_app_architecture": None,
    # Multi-cluster
    "list_contexts": lambda args: multicluster.list_contexts(),
    "switch_context": lambda args: multicluster.switch_context(
        context=args["context"],
    ),
    # Pod exec
    # Helm
    "helm_list": lambda args: helm.helm_list(
        namespace=args.get("namespace"),
        all_namespaces=args.get("all_namespaces", True),
    ),
    "helm_get_values": lambda args: helm.helm_get_values(
        release=args["release"],
        namespace=args.get("namespace", "default"),
    ),
    # Cost analysis
    # Observability
    "get_server_stats": lambda args: observability.format_stats(),
    # OpenShift
    "openshift_detect": lambda args: openshift.openshift_detect(),
    "openshift_list_routes": lambda args: openshift.openshift_list_routes(
        namespace=args.get("namespace"),
    ),
    "openshift_list_projects": lambda args: openshift.openshift_list_projects(),
    "openshift_list_builds": lambda args: openshift.openshift_list_builds(
        namespace=args.get("namespace"),
    ),
    # ArgoCD
    "argocd_detect": lambda args: argocd.argocd_detect(),
    "argocd_list_apps": lambda args: argocd.argocd_list_apps(
        namespace=args.get("namespace"),
    ),
    "argocd_list_projects": lambda args: argocd.argocd_list_projects(),
    # Flux CD
    "flux_detect": lambda args: flux.flux_detect(),
    "flux_list_sources": lambda args: flux.flux_list_sources(
        namespace=args.get("namespace"),
    ),
    "flux_list_kustomizations": lambda args: flux.flux_list_kustomizations(
        namespace=args.get("namespace"),
    ),
    "flux_list_helmreleases": lambda args: flux.flux_list_helmreleases(
        namespace=args.get("namespace"),
    ),
    "visualize_flux": lambda args: flux.visualize_flux(
        namespace=args.get("namespace"),
    ),
    # Tekton
    "tekton_detect": lambda args: tekton.tekton_detect(),
    "tekton_list_pipelines": lambda args: tekton.tekton_list_pipelines(
        namespace=args.get("namespace"),
    ),
    "tekton_list_runs": lambda args: tekton.tekton_list_runs(
        namespace=args.get("namespace"),
        limit=args.get("limit", 20),
    ),
    "tekton_list_tasks": lambda args: tekton.tekton_list_tasks(
        namespace=args.get("namespace"),
    ),
    # Cross-tool GitOps
    "list_gpu_workloads": lambda args: gpu.list_gpu_workloads(
        namespace=args.get("namespace"),
    ),
    "gpu_cluster_readiness": lambda args: gpu.gpu_cluster_readiness(),
    "get_license_info": lambda args: _handle_get_license_info(),
    "register_license": lambda args: _handle_register_license(args),
    # ── Security Posture (Wave 5) ────────────────────────────────────
    # ── Workloads (Wave 6) ───────────────────────────────────────────
    "list_daemonsets": lambda args: workloads.list_daemonsets(
        namespace=args.get("namespace"),
    ),
    "list_statefulsets": lambda args: workloads.list_statefulsets(
        namespace=args.get("namespace"),
    ),
    "list_cronjobs": lambda args: workloads.list_cronjobs(
        namespace=args.get("namespace"),
    ),
    "list_jobs": lambda args: workloads.list_jobs(
        namespace=args.get("namespace"),
    ),
    # ── Cluster Intelligence (Wave 7–8) ──────────────────────────────
    # ── Advanced Storage ──────────────────────────────────────────────
    "list_csi_drivers": lambda args: storage_advanced.list_csi_drivers(),
    # ── Advanced Networking ───────────────────────────────────────────
    "list_ingress_classes": lambda args: network_advanced.list_ingress_classes(),
    "detect_service_mesh": lambda args: network_advanced.detect_service_mesh(),
    "detect_cni": lambda args: network_advanced.detect_cni(),
    "diagnose_coredns": lambda args: network_advanced.diagnose_coredns(),
    # ── Ingress audit ──────────────────────────────────────────────
    # ── Access control (RBAC YAML generators) ──────────────────────
    # ── Tier 2 networking visualizations + diagnostics ─────────────
    "dns_lookup": lambda args: network_advanced.dns_lookup(
        hostname=args["hostname"],
        record_type=args.get("record_type", "A"),
    ),
    # ── Compliance audit reporting ────────────────────────────────
    # ── CRD & Operator essentials ─────────────────────────────────
    "list_crds": lambda args: operators.list_crds(
        group=args.get("group"),
        count_instances=args.get("count_instances", False),
    ),
    "describe_crd": lambda args: operators.describe_crd(name=args["name"]),
    "count_custom_resources": lambda args: operators.count_custom_resources(
        group=args.get("group"),
        min_count=args.get("min_count", 0),
        top_n=args.get("top_n", 50),
    ),
    "detect_operators": lambda args: operators.detect_operators(),
}




def _handle_get_license_info() -> str:
    """Show license info and re-sync the gate cache: the provider's info text
    validates fresh, so refresh first so the tool output and the Pro gate agree."""
    refresh_license()
    return licensing.get_license_info_text()


def _handle_register_license(args: dict) -> str:
    """Register license and refresh the cached LicenseInfo so changes take effect."""
    result = licensing.register_license(
        email=args["email"],
        license_key=args.get("license_key"),
    )
    refresh_license()
    return result


app = Server("kubecraft-mcp")


@app.list_tools()
async def handle_list_tools() -> list[types.Tool]:
    return registry.all_tools()


RENDER_DISPATCH = {
    "render_cluster_topology": lambda args: render.render_cluster_topology(),
    "render_namespace": lambda args: render.render_namespace(
        namespace=args.get("namespace", "default"),
    ),
    "render_network": lambda args: render.render_network(
        namespace=args.get("namespace"),
    ),
    "render_app_architecture": lambda args: render.render_app_architecture(
        namespace=args.get("namespace", "default"),
    ),
    "render_gpu_dashboard": lambda args: render.render_gpu_dashboard(),
    "render_gpu_metrics": lambda args: render.render_gpu_metrics(),
    "render_gpu_sparkline": lambda args: render.render_gpu_sparkline(
        query=args.get("query"),
        duration_seconds=args.get("duration_seconds", 3600),
        step=args.get("step", "15s"),
    ),
}


def _make_handler(name: str):
    """Wrap the legacy dispatch entry for `name` into a registry handler.

    RENDER_DISPATCH takes precedence over TOOL_DISPATCH (matching the historical
    call order).
    """
    if name in RENDER_DISPATCH:
        return RENDER_DISPATCH[name]
    return TOOL_DISPATCH[name]


def _bootstrap_registry() -> None:
    render_names = set(RENDER_DISPATCH)
    for tool in TOOLS:
        name = tool.name
        kind = "image" if name in render_names else "text"
        tier = "pro" if licensing.is_pro_tool(name) else "free"
        registry.register_tool(
            registry.ToolSpec(tool=tool, handler=_make_handler(name), tier=tier, kind=kind)
        )


_bootstrap_registry()


_license_info: Optional[licensing.LicenseInfo] = None


def _check_license() -> licensing.LicenseInfo:
    global _license_info
    if _license_info is None:
        try:
            _license_info = licensing.validate_or_create()
        except Exception as exc:
            # A broken provider must not crash the server or open the gate.
            # Not cached, so a corrected environment takes effect on the next call.
            logger.exception("License validation failed")
            return licensing.LicenseInfo(False, "error", 0, f"License check failed: {exc}")
    return _license_info


def current_license() -> licensing.LicenseInfo:
    """The license the Pro gate enforces (cached). Status displays read this so
    they always agree with the gate."""
    return _check_license()


def refresh_license() -> licensing.LicenseInfo:
    """Drop the cached license and re-validate. Call after anything that changes
    the license (e.g. registration) so the gate picks it up without a restart."""
    global _license_info
    _license_info = None
    return _check_license()


# Tier gating: Free tools always work; Pro tools require a valid, non-Community
# license. Tier comes from each ToolSpec (set by the plugin that registered it).
# License-management tools must always be reachable so users can register or
# inspect their key even if the trial has expired.
_LICENSE_TOOLS = {"get_license_info", "register_license"}


def pro_gate(name: str) -> Optional[str]:
    """The single Pro gate shared by stdio (`handle_call_tool`) and web mode.

    Returns the upgrade-prompt markdown when `name` is a pro-tier tool the current
    license does not authorize, else None (free tool, license tool, unknown tool,
    or a valid non-Community license). In a Community-only build no Pro tools are
    registered, so this never fires; when kubecraft-mcp-pro is installed,
    `_check_license` consults its provider for the real status.
    """
    spec = registry.get_spec(name)
    if spec is None or spec.tier != "pro" or name in _LICENSE_TOOLS:
        return None
    lic = _check_license()
    if lic.valid and lic.license_type != "community":
        return None
    return (
        f"## KubeCraft Pro Required\n\n"
        f"`{name}` is a KubeCraft **Pro** tool. "
        f"{lic.message}\n\n"
        f"- Start a free 30-day trial: `register_license` with your email\n"
        f"- Already paid? `register_license` with your license key\n"
        f"- Get a Pro license: {licensing.PURCHASE_URL}\n\n"
        f"_Free tools (cluster discovery, listing, diagnostics, basic "
        f"visualization, GitOps detection) are unaffected and continue "
        f"to work without a license._"
    )


@app.call_tool()
async def handle_call_tool(
    name: str, arguments: dict | None
) -> types.CallToolResult:
    args = arguments or {}
    ns = args.get("namespace", "")
    t0 = time.monotonic()
    error = False

    gate = pro_gate(name)
    if gate is not None:
        return types.CallToolResult(
            content=[types.TextContent(type="text", text=gate)],
            isError=True,
        )

    spec = registry.get_spec(name)

    try:
        if spec is None:
            raise ValueError(f"Unknown tool: {name}")

        # ── 3D topology → EmbeddedResource (HTML) + auto-open ────────
        if spec.kind == "html_resource":
            try:
                summary, html_content = spec.handler(args)
                html_b64 = base64.standard_b64encode(
                    html_content.encode("utf-8"),
                ).decode("ascii")
                return types.CallToolResult(
                    content=[
                        types.TextContent(type="text", text=summary),
                        types.EmbeddedResource(
                            type="resource",
                            resource=types.BlobResourceContents(
                                uri="kubecraft://3d-topology/latest.html",
                                mimeType="text/html",
                                blob=html_b64,
                            ),
                        ),
                    ],
                    isError=False,
                )
            except Exception as exc:
                error = True
                logger.exception("3D topology render failed")
                return types.CallToolResult(
                    content=[types.TextContent(type="text", text=f"Error rendering 3D topology: {exc}")],
                    isError=True,
                )

        # ── PNG renders → ImageContent + auto-open ───────────────────
        if spec.kind == "image":
            try:
                summary, png_b64 = spec.handler(args)
                return types.CallToolResult(
                    content=[
                        types.TextContent(type="text", text=summary),
                        types.ImageContent(type="image", data=png_b64, mimeType="image/png"),
                    ],
                    isError=False,
                )
            except Exception as exc:
                error = True
                logger.exception("Render tool %s failed", name)
                return types.CallToolResult(
                    content=[types.TextContent(type="text", text=f"Error rendering: {exc}")],
                    isError=True,
                )

        try:
            result = spec.handler(args)
            return types.CallToolResult(
                content=[types.TextContent(type="text", text=result)],
                isError=False,
            )
        except Exception as exc:
            error = True
            logger.exception("Tool %s failed", name)
            return types.CallToolResult(
                content=[types.TextContent(type="text", text=f"Error: {exc}")],
                isError=True,
            )
    finally:
        duration_ms = (time.monotonic() - t0) * 1000
        observability.record_call(name, duration_ms, error=error, namespace=ns)


_plugins_loaded = False
_loaded_plugins: list[str] = []


def startup() -> list[str]:
    """Load plugins (once) and validate the license. Shared by stdio and web mode.

    Idempotent: plugins load on the first call only (a second load would hit
    duplicate-registration errors); every call resets and re-runs the license
    check. Returns the names of the loaded plugins.
    """
    global _plugins_loaded, _loaded_plugins

    # Plugins load BEFORE the license check: kubecraft-mcp-pro installs its
    # license provider in register(), so validating first would cache the
    # Community result and leave every Pro tool ungated.
    if not _plugins_loaded:
        _loaded_plugins = plugins.load_plugins()
        _plugins_loaded = True
        if _loaded_plugins:
            logger.info("KubeCraft plugins loaded: %s", ", ".join(_loaded_plugins))

    lic = refresh_license()
    logger.info("KubeCraft license: %s", lic.status_text())
    return list(_loaded_plugins)


def main():
    """Entry point — runs the MCP server over stdio."""
    from mcp.server.stdio import stdio_server

    observability.setup_tracing()
    observability.setup_cost_ledger()

    startup()

    async def run():
        async with stdio_server() as streams:
            await app.run(streams[0], streams[1], app.create_initialization_options())

    anyio.run(run)


if __name__ == "__main__":
    main()
