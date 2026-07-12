"""Smart tool selection for LLM providers with hard tool-count limits.

OpenAI caps `tools` at 128 entries per request; Azure OpenAI inherits that.
Anthropic Claude has no practical limit. This module decides which subset of
KubeCraft's tools to expose to the LLM on a given turn.

Selection algorithm (when a cap applies):
  1. Always include `_CORE_TOOLS` (basic discovery, diagnostics, manifests).
  2. Classify the user's most recent prompt into categories using keyword matches.
  3. Add tools whose category overlaps the matched categories.
  4. Pad up to the cap using the global priority order (most universally useful first).
  5. If nothing matches and we're still over cap, fall back to priority truncation.

The Anthropic path skips this entirely and sends every tool.
"""

from __future__ import annotations

import re
from typing import Optional

# Provider-specific hard caps. Anthropic = None (no cap).
PROVIDER_TOOL_LIMITS: dict[str, Optional[int]] = {
    "anthropic":    None,
    "openai":       128,
    "azure-openai": 128,
}


# ── Always-include core tools (~12) ─────────────────────────────────
_CORE_TOOLS: set[str] = {
    "get_cluster_info",
    "list_namespaces",
    "list_nodes",
    "get_node_health",
    "list_pods",
    "list_deployments",
    "list_services",
    "list_resources",
    "describe_resource",
    "get_pod_logs",
    "get_events",
    "diagnose_pod",
    "get_resource_usage",
    "list_contexts",
    "switch_context",
}


# ── Tool → categories. Determines which tools become "relevant" when a
# category keyword is present in the user prompt. A tool can belong to
# multiple categories. Tools not listed here go into the catch-all.
_TOOL_CATEGORIES: dict[str, set[str]] = {
    # Resources / inspection
    "list_ingresses":               {"networking", "ingress"},
    "list_gateway_api":             {"networking"},
    "list_hpas":                    {"workloads", "scaling"},
    "list_resource_quotas":         {"workloads", "limits"},
    "list_pod_disruption_budgets":  {"workloads", "availability"},

    # Diagnostics
    # (covered by core)

    # Management
    "scale_deployment":             {"workloads", "management"},
    "restart_deployment":           {"workloads", "management"},
    "rollout_history":              {"workloads", "management"},
    "rollback_deployment":          {"workloads", "management"},
    "apply_manifest":               {"management"},
    "validate_manifest":            {"management"},
    "delete_resource":              {"management"},
    "cordon_node":                  {"management"},
    "uncordon_node":                {"management"},

    # Platform / posture
    "inspect_rbac":                 {"security", "access", "rbac", "compliance"},
    "list_storage_overview":        {"storage"},
    "cert_manager_health":          {"security", "tls", "ingress"},
    "summarize_network_policies":   {"networking", "security", "compliance"},
    "diagnose_service_endpoints":   {"networking", "diagnostics"},
    "summarize_policy_engines":     {"security", "compliance", "policy"},

    # Security posture
    "summarize_pod_security_standards": {"security", "compliance"},
    "audit_service_accounts":           {"security", "access", "rbac", "compliance"},
    "summarize_image_vulnerabilities":  {"security", "compliance", "vulnerabilities"},
    "audit_secret_hygiene":             {"security", "secrets", "compliance"},

    # Workloads
    "list_daemonsets":     {"workloads"},
    "restart_daemonset":   {"workloads", "management"},
    "list_statefulsets":   {"workloads", "stateful"},
    "scale_statefulset":   {"workloads", "stateful", "management"},
    "restart_statefulset": {"workloads", "stateful", "management"},
    "list_cronjobs":       {"workloads", "batch"},
    "list_jobs":           {"workloads", "batch"},
    "trigger_cronjob":     {"workloads", "batch", "management"},
    "analyze_pod_disruption": {"workloads", "availability", "upgrade"},

    # Cluster intelligence
    "cluster_health_score":     {"intelligence", "diagnostics"},
    "scan_deprecations":        {"intelligence", "upgrade", "compliance"},
    "unused_resource_report":   {"intelligence", "cost", "cleanup"},

    # Advanced storage
    "list_csi_drivers":         {"storage"},
    "list_volume_snapshots":    {"storage", "backup"},
    "analyze_storage_capacity": {"storage", "capacity"},

    # Advanced networking
    "list_ingress_classes":          {"networking", "ingress"},
    "detect_service_mesh":           {"networking", "mesh"},
    "detect_cni":                    {"networking", "cni"},
    "diagnose_coredns":              {"networking", "dns"},
    "analyze_network_reachability":  {"networking", "security", "compliance"},
    "visualize_network_policies":    {"networking", "visualization", "security"},
    "simulate_pod_reachability":     {"networking", "security", "diagnostics"},
    "visualize_egress_allowances":   {"networking", "visualization", "security"},
    "find_unprotected_workloads":    {"networking", "security", "compliance"},
    "audit_loadbalancers":           {"networking", "loadbalancer", "cost"},
    "port_conflict_check":           {"networking", "diagnostics"},
    "dns_lookup":                    {"networking", "dns", "diagnostics"},

    # Ingress audit
    "audit_ingress_endpoints":      {"ingress", "networking", "tls", "compliance"},
    "audit_ingress_tls":            {"ingress", "tls", "security", "compliance"},
    "visualize_ingress_topology":   {"ingress", "networking", "visualization"},
    "test_ingress_connectivity":    {"ingress", "networking", "diagnostics"},

    # Access control
    "grant_namespace_access":       {"access", "rbac"},
    "grant_resource_access":        {"access", "rbac"},
    "revoke_access":                {"access", "rbac"},

    # Compliance
    "generate_compliance_report":   {"compliance"},

    # Visualization
    "visualize_cluster_topology":   {"visualization"},
    "visualize_namespace":          {"visualization"},
    "visualize_network":            {"visualization", "networking"},
    "visualize_app_architecture":   {"visualization"},
    "analyze_connections":          {"visualization", "networking"},

    # Rendered diagrams
    "render_cluster_topology":           {"visualization"},
    "render_namespace":                  {"visualization"},
    "render_network":                    {"visualization", "networking"},
    "render_app_architecture":           {"visualization"},
    "render_app_architecture_premium":   {"visualization"},
    "render_3d_topology":                {"visualization"},

    # Multi-cluster
    "multi_cluster_overview": {"multicluster"},

    # Pod exec
    "exec_command": {"diagnostics", "exec"},

    # Helm
    "helm_list":         {"helm"},
    "helm_get_values":   {"helm"},
    "helm_install":      {"helm", "management"},
    "helm_uninstall":    {"helm", "management"},

    # Cost
    "analyze_cost":         {"cost"},
    "rightsizing_report":   {"cost", "intelligence"},

    # OpenShift
    "openshift_detect":         {"openshift"},
    "openshift_list_routes":    {"openshift", "ingress"},
    "openshift_list_projects":  {"openshift"},
    "openshift_list_builds":    {"openshift", "cicd"},

    # ArgoCD
    "argocd_detect":      {"gitops", "argocd"},
    "argocd_list_apps":   {"gitops", "argocd"},
    "argocd_get_app":     {"gitops", "argocd"},
    "argocd_list_projects":{"gitops", "argocd"},
    "argocd_app_history": {"gitops", "argocd"},
    "argocd_sync_app":    {"gitops", "argocd", "management"},
    "argocd_rollback_app":{"gitops", "argocd", "management"},
    "visualize_argocd":   {"gitops", "argocd", "visualization"},

    # Flux
    "flux_detect":              {"gitops", "flux"},
    "flux_list_sources":        {"gitops", "flux"},
    "flux_list_kustomizations": {"gitops", "flux"},
    "flux_list_helmreleases":   {"gitops", "flux", "helm"},
    "visualize_flux":           {"gitops", "flux", "visualization"},

    # Tekton
    "tekton_detect":         {"cicd", "tekton"},
    "tekton_list_pipelines": {"cicd", "tekton"},
    "tekton_list_runs":      {"cicd", "tekton"},
    "tekton_list_tasks":     {"cicd", "tekton"},
    "visualize_tekton":      {"cicd", "tekton", "visualization"},
    "visualize_gitops":      {"gitops", "visualization"},

    # GPU
    "list_gpu_workloads":          {"gpu"},
    "gpu_cluster_readiness":       {"gpu", "diagnostics"},
    "visualize_gpu_allocation":    {"gpu", "visualization"},
    "visualize_gpu_metrics":       {"gpu", "metrics"},
    "gpu_nvidia_smi":              {"gpu", "diagnostics"},
    "get_gpu_promql_reference":    {"gpu", "metrics"},
    "render_gpu_dashboard":        {"gpu", "visualization"},
    "render_gpu_metrics":          {"gpu", "visualization", "metrics"},
    "render_gpu_sparkline":        {"gpu", "visualization", "metrics"},

    # Observability
    "get_server_stats":     {"observability"},
    "prometheus_query":     {"observability", "metrics"},
    "loki_query":           {"observability", "logs"},

    # License
    "get_license_info":     {"license"},
    "register_license":     {"license"},

    # CRD & Operator essentials
    "list_crds":              {"crds", "operators", "intelligence"},
    "describe_crd":           {"crds", "operators"},
    "count_custom_resources": {"crds", "operators", "intelligence", "cleanup"},
    "detect_operators":       {"operators", "intelligence"},
    "audit_finalizers":       {"operators", "diagnostics", "cleanup"},
    "audit_operator_rbac":    {"operators", "security", "rbac", "compliance"},
    "find_orphan_crs":        {"operators", "cleanup"},
    "audit_crd_versions":     {"crds", "operators", "upgrade", "compliance"},
    "list_olm_subscriptions": {"operators", "olm"},
    "visualize_operators":    {"operators", "visualization"},
}


# ── Keyword → category. Drives the prompt classifier. ────────────────
_CATEGORY_KEYWORDS: dict[str, list[str]] = {
    "security":      ["security", "secure", "audit", "vulnerability", "vuln", "cve", "threat",
                      "compliance", "harden", "exploit", "attack"],
    "compliance":    ["compliance", "audit", "soc 2", "soc2", "iso 27001", "iso27001", "nist",
                      "pci", "hipaa", "cis", "report", "evidence"],
    "rbac":          ["rbac", "role", "rolebinding", "clusterrole", "clusterrolebinding",
                      "cluster-admin", "permission", "privilege"],
    "access":        ["access", "grant", "revoke", "permit", "deny", "user", "group",
                      "serviceaccount", "service account"],
    "secrets":       ["secret", "password", "credential", "token", "key"],
    "networking":    ["network", "networking", "connectivity", "service mesh", "cni",
                      "calico", "cilium", "flannel", "policy", "netpol", "egress", "ingress",
                      "tcp", "udp", "port", "lan", "vpc"],
    "ingress":       ["ingress", "route", "tls", "certificate", "cert-manager", "https",
                      "host", "domain", "fqdn"],
    "tls":           ["tls", "ssl", "certificate", "cert", "https", "x509", "ca"],
    "dns":           ["dns", "coredns", "kube-dns", "resolve", "lookup", "nslookup"],
    "mesh":          ["service mesh", "istio", "linkerd", "consul", "envoy", "sidecar"],
    "loadbalancer":  ["loadbalancer", "load balancer", "lb", "elb", "nlb", "alb"],
    "storage":       ["storage", "volume", "pv", "pvc", "csi", "persistent", "snapshot",
                      "capacity", "disk"],
    "backup":        ["backup", "restore", "snapshot", "velero", "dr", "disaster"],
    "workloads":     ["pod", "deployment", "daemonset", "statefulset", "replicaset", "workload"],
    "stateful":      ["statefulset", "stateful", "database", "postgres", "mysql", "redis",
                      "kafka", "mongo", "etcd", "elastic"],
    "batch":         ["job", "cronjob", "batch", "schedule", "cron"],
    "scaling":       ["scale", "hpa", "autoscaler", "horizontalpodautoscaler", "replicas"],
    "limits":        ["resourcequota", "limit", "limits", "quota", "request", "requests"],
    "availability":  ["pdb", "poddisruptionbudget", "availability", "ha", "drain", "evict"],
    "upgrade":       ["upgrade", "deprecat", "migration", "version"],
    "cleanup":       ["cleanup", "unused", "orphan", "stale", "expired", "remove", "delete"],
    "cost":          ["cost", "spend", "bill", "money", "expensive", "rightsizing", "finops",
                      "savings", "optimize"],
    "intelligence":  ["health", "score", "intelligence", "summary", "overview"],
    "visualization": ["visualize", "diagram", "graph", "render", "draw", "show", "picture",
                      "topology", "architecture", "mermaid", "3d"],
    "diagnostics":   ["diagnose", "debug", "broken", "failing", "crash", "stuck", "logs",
                      "events", "investigate", "why", "issue", "problem", "troubleshoot"],
    "exec":          ["exec", "shell", "run", "command", "kubectl exec"],
    "management":    ["scale", "restart", "rollback", "apply", "deploy", "delete", "drain",
                      "create", "update", "patch"],
    "multicluster":  ["multi-cluster", "multicluster", "context", "fleet", "multiple cluster"],
    "helm":          ["helm", "chart", "release"],
    "openshift":     ["openshift", "ocp", "route", "buildconfig", "imagestream"],
    "gitops":        ["gitops", "git ops", "argo", "argocd", "argo cd", "flux", "fluxcd",
                      "fleet", "rollouts"],
    "argocd":        ["argocd", "argo cd", "argoproj", "applicationset"],
    "flux":          ["flux", "fluxcd", "kustomize", "helmrelease"],
    "tekton":        ["tekton", "pipeline", "pipelinerun"],
    "cicd":          ["ci/cd", "cicd", "ci-cd", "build", "pipeline"],
    "gpu":           ["gpu", "cuda", "nvidia", "amd", "accelerator", "ml", "ai", "training",
                      "inference", "dcgm"],
    "observability": ["prometheus", "metric", "metrics", "loki", "log", "logs", "monitor",
                      "observability", "trace", "tracing"],
    "license":       ["license", "trial", "register"],
    "policy":        ["kyverno", "gatekeeper", "policy"],
    "vulnerabilities": ["trivy", "vulnerability", "cve", "scan", "image vuln"],
    "crds":          ["crd", "crds", "customresourcedefinition", "custom resource definition",
                      "custom resource", "custom resources"],
    "operators":     ["operator", "operators", "controller", "controllers", "operator pattern",
                      "operatorhub", "operator landscape"],
    "olm":           ["olm", "operator lifecycle", "subscription", "subscriptions", "installplan",
                      "clusterserviceversion", "csv", "operatorhub"],
}


# ── Global priority order (used as a stable tiebreaker / fallback) ───
# Higher = more universally useful; lower = more niche.
_PRIORITY_LIST: list[str] = [
    # Core inspection (highest priority)
    "get_cluster_info", "list_namespaces", "list_nodes", "get_node_health",
    "list_pods", "list_deployments", "list_services", "list_ingresses",
    "list_resources", "describe_resource", "get_pod_logs", "get_events",
    "diagnose_pod", "get_resource_usage", "list_hpas", "list_pod_disruption_budgets",
    "list_resource_quotas",

    # Multi-cluster + license-trivial
    "list_contexts", "switch_context", "multi_cluster_overview",

    # Diagnostics + intelligence
    "cluster_health_score", "scan_deprecations", "unused_resource_report",
    "diagnose_service_endpoints",

    # Management (read+write)
    "scale_deployment", "restart_deployment", "rollout_history", "rollback_deployment",
    "apply_manifest", "validate_manifest", "delete_resource", "cordon_node", "uncordon_node",

    # Workloads
    "list_daemonsets", "list_statefulsets", "list_cronjobs", "list_jobs",
    "scale_statefulset", "restart_statefulset", "restart_daemonset", "trigger_cronjob",
    "analyze_pod_disruption",

    # Security + access
    "inspect_rbac", "summarize_pod_security_standards", "audit_service_accounts",
    "audit_secret_hygiene", "summarize_image_vulnerabilities",
    "grant_namespace_access", "grant_resource_access", "revoke_access",

    # Networking — common
    "summarize_network_policies", "analyze_network_reachability",
    "list_ingress_classes", "list_gateway_api",
    "audit_ingress_endpoints", "audit_ingress_tls",
    "test_ingress_connectivity", "simulate_pod_reachability",

    # Networking — visualizations + advanced
    "visualize_network_policies", "visualize_ingress_topology", "visualize_egress_allowances",
    "detect_service_mesh", "detect_cni", "diagnose_coredns", "dns_lookup",
    "find_unprotected_workloads", "audit_loadbalancers", "port_conflict_check",

    # CRD & Operator essentials (high priority — universal value)
    "detect_operators", "list_crds", "describe_crd", "count_custom_resources",
    "audit_operator_rbac", "audit_finalizers", "find_orphan_crs",
    "audit_crd_versions", "list_olm_subscriptions", "visualize_operators",

    # Compliance + posture
    "generate_compliance_report", "summarize_policy_engines",
    "list_storage_overview", "cert_manager_health",

    # GitOps
    "argocd_detect", "argocd_list_apps", "argocd_get_app", "argocd_app_history",
    "argocd_sync_app", "argocd_rollback_app",
    "flux_detect", "flux_list_sources", "flux_list_kustomizations", "flux_list_helmreleases",
    "tekton_detect", "tekton_list_pipelines", "tekton_list_runs",
    "argocd_list_projects", "tekton_list_tasks",
    "visualize_argocd", "visualize_flux", "visualize_tekton", "visualize_gitops",

    # Helm
    "helm_list", "helm_get_values", "helm_install", "helm_uninstall",

    # Cost
    "analyze_cost", "rightsizing_report",

    # OpenShift
    "openshift_detect", "openshift_list_projects", "openshift_list_routes",
    "openshift_list_builds",

    # Storage advanced
    "list_csi_drivers", "list_volume_snapshots", "analyze_storage_capacity",

    # Visualization (Mermaid)
    "visualize_cluster_topology", "visualize_namespace", "visualize_network",
    "visualize_app_architecture", "analyze_connections",

    # Rendered diagrams (PNG)
    "render_cluster_topology", "render_namespace", "render_network",
    "render_app_architecture", "render_app_architecture_premium", "render_3d_topology",

    # GPU
    "list_gpu_workloads", "gpu_cluster_readiness", "gpu_nvidia_smi",
    "visualize_gpu_allocation", "visualize_gpu_metrics",
    "render_gpu_dashboard", "render_gpu_metrics", "render_gpu_sparkline",
    "get_gpu_promql_reference",

    # Observability
    "get_server_stats", "prometheus_query", "loki_query",

    # Pod exec
    "exec_command",

    # License (lowest — niche)
    "get_license_info", "register_license",
]


# ── Phase 2: dynamic tool loading (RAG-MCP) ─────────────────────────────────
# Lexical TF-IDF ranking over tool (name + description) to surface the top-K
# most relevant tools for a given user prompt, even when the keyword classifier
# above doesn't match the prompt cleanly. Pure stdlib — no embedding model, no
# extra deps. Good enough for tool-name + description matching where vocabulary
# overlap with operator language is high.
#
# See docs/specs/2026-05-08-mcp-cost-optimization-design.md §6.

import math
from functools import lru_cache


_TOKEN_RE = re.compile(r"[a-z0-9]+")
_CAMEL_BOUNDARY_RE = re.compile(r"(?<=[a-z])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])")
# Folds plural acronyms ("PVCs" → "PVC", "RBACs" → "RBAC") before camelCase
# splitting so the acronym token survives. Plain trailing 's' on lowercase
# tokens is handled by `_stem`.
_ACRONYM_PLURAL_RE = re.compile(r"\b([A-Z]{2,})s\b")
_STOPWORDS: frozenset[str] = frozenset({
    # English noise + Kubernetes-noise vocabulary that shows up in nearly every
    # tool description and would otherwise dominate IDF weights.
    "a", "an", "the", "of", "in", "on", "to", "for", "and", "or", "with",
    "is", "are", "be", "this", "that", "by", "as", "at", "from", "into",
    "kubernetes", "k8s", "cluster", "tool", "tools", "list", "get", "show",
    "all", "any", "current", "specific", "given",
})


def _stem(token: str) -> str:
    """Cheap plural folder: drop trailing 's' for tokens >3 chars (skip 'ss').
    Good enough for query-time matching where 'pvcs'/'pvc' or 'pods'/'pod'
    should collapse without pulling in a real stemmer dependency."""
    if len(token) > 3 and token.endswith("s") and not token.endswith("ss"):
        return token[:-1]
    return token


def _tokenize(text: str) -> list[str]:
    if not text:
        return []
    # Step 1: fold plural acronyms (PVCs→PVC, RBACs→RBAC) so they survive
    # camelCase splitting in step 2.
    folded = _ACRONYM_PLURAL_RE.sub(r"\1", text)
    # Step 2: split camelCase / PascalCase (NetworkPolicies → Network Policies).
    expanded = _CAMEL_BOUNDARY_RE.sub(" ", folded)
    return [_stem(t) for t in _TOKEN_RE.findall(expanded.lower()) if t not in _STOPWORDS]


def _build_index(tools: tuple) -> tuple[dict, dict]:
    """Return (tool_token_lists, idf_table) for the given (hashable) tool tuple.

    Keyed on the tuple of (name, description) so the lru_cache below stays
    correct across calls. Description fields are immutable in MCP after
    registration so this index doesn't go stale within a process.
    """
    docs: dict[str, list[str]] = {}
    df: dict[str, int] = {}
    for name, desc in tools:
        toks = _tokenize(f"{name} {desc or ''}")
        docs[name] = toks
        for term in set(toks):
            df[term] = df.get(term, 0) + 1
    n = max(1, len(docs))
    # Smoothed IDF: log((N + 1) / (df + 1)) + 1 — never zero, never negative.
    idf = {term: math.log((n + 1) / (count + 1)) + 1.0 for term, count in df.items()}
    return docs, idf


def _index_for(tools: list) -> tuple[dict, dict]:
    """lru_cache adapter — converts the list to a hashable tuple for caching."""
    sig = tuple(
        (getattr(t, "name", ""), getattr(t, "description", "") or "")
        for t in tools
    )
    return _cached_index(sig)


@lru_cache(maxsize=4)
def _cached_index(sig: tuple) -> tuple[dict, dict]:
    return _build_index(sig)


def _score_tools(
    user_prompt: str,
    tools: list,
) -> dict[str, float]:
    """TF-IDF score for each tool given the prompt. Higher = more relevant."""
    query_terms = _tokenize(user_prompt)
    if not query_terms:
        return {}
    docs, idf = _index_for(tools)
    scores: dict[str, float] = {}
    for name, toks in docs.items():
        if not toks:
            continue
        # Term frequency normalized by doc length.
        doc_len = len(toks)
        tf: dict[str, int] = {}
        for tk in toks:
            tf[tk] = tf.get(tk, 0) + 1
        s = 0.0
        for q in query_terms:
            if q in tf:
                s += (tf[q] / doc_len) * idf.get(q, 0.0)
        if s > 0:
            scores[name] = s
    return scores


def select_tools_dynamic(
    tools: list,
    user_prompt: Optional[str],
    k: int,
    core_floor: int = 4,
) -> list:
    """Return the top-K most relevant tools to the user prompt.

    Algorithm:
      1. Score every tool: category-match boost (+1.0) plus TF-IDF over name+desc.
      2. Take top-scored tools (score > 0) up to ``k - core_floor`` slots.
      3. Pad with up to ``core_floor`` tools from _CORE_TOOLS that weren't
         already selected — so the model always has at least a basic discovery
         vocabulary even when the prompt is highly task-specific.
      4. If still under K (empty/garbage prompt), pad from _PRIORITY_LIST.

    Compared to the production keyword classifier in ``select_tools``, this
    inverts the priority: relevant tools win, core tools are a safety floor.

    Args:
        tools: full list of mcp.types.Tool (or any object with .name + .description).
        user_prompt: most recent user message; used to score relevance.
        k: target subset size. If k >= len(tools), the full list is returned.
        core_floor: how many core-discovery slots to reserve at the bottom.
                    Default 4 — enough for "list_pods, get_events, describe_resource,
                    cluster_health_score" baseline coverage; tunable per-deployment
                    if Phase 2 measurements show recall regressions on prod traces.
    """
    if k <= 0:
        return []
    if k >= len(tools):
        return list(tools)

    by_name = {t.name: t for t in tools}
    matched_categories = _classify_prompt(user_prompt) if user_prompt else set()
    lexical = _score_tools(user_prompt or "", tools)

    # 1. Score everything. Category match contributes a small boost — strong
    # enough to break ties between similarly-scored lexical hits, but small
    # enough that a strong lexical hit on a tool whose category was a false
    # positive (e.g., generic "show" → visualization) still wins.
    _CATEGORY_BOOST = 0.3
    combined: list[tuple[float, str]] = []
    for tool in tools:
        cat_match = bool(_TOOL_CATEGORIES.get(tool.name, set()) & matched_categories)
        score = (_CATEGORY_BOOST if cat_match else 0.0) + lexical.get(tool.name, 0.0)
        if score > 0:
            combined.append((score, tool.name))
    combined.sort(key=lambda x: (-x[0], x[1]))  # desc score, asc name as tiebreak

    # 2. Take top-scored up to (k - core_floor)
    relevance_budget = max(0, k - core_floor)
    selected: dict[str, object] = {}
    for _, name in combined[:relevance_budget]:
        selected[name] = by_name[name]

    # 3. Reserve up to ``core_floor`` slots for core-discovery tools that weren't
    #    already selected. Core tools follow priority order so the most universally
    #    useful win when budget is tight.
    core_candidates = [n for n in _PRIORITY_LIST if n in _CORE_TOOLS and n in by_name]
    core_candidates += [n for n in _CORE_TOOLS if n in by_name and n not in core_candidates]
    for n in core_candidates:
        if len(selected) >= k:
            break
        if n not in selected:
            selected[n] = by_name[n]

    # 4. If still under K (e.g., score=0 prompt + tiny core), pad with priority list.
    if len(selected) < k:
        for n in _PRIORITY_LIST:
            if len(selected) >= k:
                break
            if n in selected or n not in by_name:
                continue
            selected[n] = by_name[n]

    # 5. Final fallback: any remaining tools (should be rare).
    if len(selected) < k:
        for tool in tools:
            if len(selected) >= k:
                break
            if tool.name not in selected:
                selected[tool.name] = tool

    keep = set(selected.keys())
    return [t for t in tools if t.name in keep]


# ── Phase 2.3: task-mode profiles ─────────────────────────────────────────────
# Curated tool subsets per common operator workflow. Activated via
# ``KUBECRAFT_TOOL_MODE=<profile>`` env var. Layered above dynamic-tool-loading:
# the profile narrows the candidate set first, then dynamic ranking picks
# top-K within that narrower set if ``KUBECRAFT_DYNAMIC_TOOLS`` is also on.
#
# Each profile is a hand-curated list reflecting "tools an operator would
# realistically need for this workflow". Kept short and opinionated — if a
# profile gets >25 tools, split it.

TOOL_MODE_PROFILES: dict[str, list[str]] = {
    "incident-triage": [
        # Discovery
        "get_cluster_info", "list_namespaces", "list_nodes", "get_node_health",
        # Pod-level diagnosis
        "list_pods", "describe_resource", "get_pod_logs", "get_events",
        "diagnose_pod", "list_pod_disruption_budgets",
        # Network/service issues
        "diagnose_service_endpoints", "diagnose_coredns",
        # Cluster-wide signal
        "cluster_health_score", "get_resource_usage",
    ],
    "compliance-audit": [
        # Inventory
        "list_namespaces", "list_pods", "list_deployments",
        # Posture
        "inspect_rbac", "summarize_pod_security_standards", "audit_service_accounts",
        "audit_secret_hygiene", "summarize_image_vulnerabilities",
        "summarize_network_policies", "find_unprotected_workloads",
        "audit_loadbalancers", "audit_ingress_tls",
        # Reports
        "generate_compliance_report",
        # Operator
        "audit_operator_rbac", "audit_finalizers",
    ],
    "cost-analysis": [
        # Inventory
        "list_namespaces", "list_nodes", "list_pods",
        # Cost
        "analyze_cost", "rightsizing_report",
        # Cleanup signal
        "unused_resource_report", "find_orphan_crs",
        # Capacity
        "analyze_storage_capacity", "list_storage_overview",
        "list_volume_snapshots",
        # Visualization
        "visualize_cluster_topology",
    ],
    "gitops": [
        # Discovery
        "list_namespaces", "list_pods",
        # ArgoCD
        "argocd_detect", "argocd_list_apps", "argocd_get_app", "argocd_app_history",
        "argocd_sync_app", "argocd_rollback_app", "visualize_argocd",
        # Flux
        "flux_detect", "flux_list_sources", "flux_list_kustomizations",
        "flux_list_helmreleases", "visualize_flux",
        # Tekton
        "tekton_detect", "tekton_list_pipelines", "tekton_list_runs",
    ],
}


def _active_tool_mode() -> Optional[str]:
    """Read ``KUBECRAFT_TOOL_MODE`` env var; return profile id or None."""
    import os
    mode = os.environ.get("KUBECRAFT_TOOL_MODE", "").strip().lower()
    if mode and mode in TOOL_MODE_PROFILES:
        return mode
    return None


def apply_tool_mode_filter(tools: list) -> list:
    """If a tool-mode profile is active, filter ``tools`` to its curated subset.

    Tools in the profile that aren't in the registry are silently skipped
    (handles renames). If the env var is unset or names an unknown profile,
    returns ``tools`` unchanged.
    """
    mode = _active_tool_mode()
    if mode is None:
        return tools
    keep = set(TOOL_MODE_PROFILES[mode])
    return [t for t in tools if t.name in keep]


def select_tools(
    tools: list,
    provider: str = "anthropic",
    user_prompt: Optional[str] = None,
) -> list:
    """Return the subset of `tools` to expose to the LLM for one turn.

    Args:
        tools: Full list of `mcp.types.Tool` (or anything with a `.name`).
        provider: Provider id (`anthropic`, `openai`, `azure-openai`).
        user_prompt: The user's most recent question, used for category classification.
                     If None, falls back to global priority truncation.
    """
    cap = PROVIDER_TOOL_LIMITS.get(provider, None)
    if cap is None or len(tools) <= cap:
        return list(tools)

    # Build a name → tool map preserving original order
    by_name = {t.name: t for t in tools}

    # 1. Always include core
    selected: dict[str, object] = {n: by_name[n] for n in _CORE_TOOLS if n in by_name}

    # 2. Classify the prompt
    matched_categories = _classify_prompt(user_prompt) if user_prompt else set()

    # 3. Add tools whose category overlaps
    if matched_categories:
        for tool in tools:
            if tool.name in selected:
                continue
            cats = _TOOL_CATEGORIES.get(tool.name, set())
            if cats & matched_categories:
                selected[tool.name] = tool
                if len(selected) >= cap:
                    break

    # 4. Pad up to the cap using the global priority order
    if len(selected) < cap:
        for n in _PRIORITY_LIST:
            if n in selected or n not in by_name:
                continue
            selected[n] = by_name[n]
            if len(selected) >= cap:
                break

    # 5. Final fallback: any remaining tools not in the priority list
    if len(selected) < cap:
        for tool in tools:
            if tool.name in selected:
                continue
            selected[tool.name] = tool
            if len(selected) >= cap:
                break

    # Preserve the original tool order in the output
    selected_names = set(selected.keys())
    return [t for t in tools if t.name in selected_names]


def _classify_prompt(prompt: str) -> set[str]:
    """Cheap keyword-based classifier. Returns the set of matched category ids."""
    if not prompt:
        return set()
    p = prompt.lower()
    matched: set[str] = set()
    for cat, keywords in _CATEGORY_KEYWORDS.items():
        for kw in keywords:
            # Word-boundary match for short keywords; substring for phrases
            if " " in kw or "-" in kw or "/" in kw:
                if kw in p:
                    matched.add(cat)
                    break
            else:
                if re.search(rf"\b{re.escape(kw)}\b", p):
                    matched.add(cat)
                    break
    return matched
