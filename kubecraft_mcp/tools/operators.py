"""CRD & Operator essentials — universal tooling that works regardless of which
specific operators a cluster runs.

Tools:
  - list_crds                    — CRD inventory
  - describe_crd                 — single-CRD detail
  - count_custom_resources       — cluster-wide CR census (find bloat)
  - detect_operators             — what operators are running
  - audit_finalizers             — find CRs stuck Terminating
  - audit_operator_rbac          — operators with cluster-admin / wildcard rules
  - find_orphan_crs              — CRs whose operator was uninstalled
  - audit_crd_versions           — CRDs with multiple versions / risky conversion
  - list_olm_subscriptions       — OLM Subscriptions / InstallPlans / CSVs
  - visualize_operators          — Mermaid graph: operator → CRDs → CRs
"""

from __future__ import annotations

import re
from collections import defaultdict
from typing import Optional

from kubernetes.client import (
    ApiextensionsV1Api,
    AppsV1Api,
    RbacAuthorizationV1Api,
)

from kubecraft_mcp.k8s.client import get_client
from kubecraft_mcp.k8s.formatters import age, format_table, truncate

_MAX_ROWS = 200

# OLM (Operator Lifecycle Manager) API group
_OLM_GROUP = "operators.coreos.com"
_OLM_VERSION = "v1alpha1"


# ── Known operator signatures (API group → operator display name) ────
# Used as a hint when detecting operators by the CRDs they install.
_KNOWN_OPERATORS: dict[str, str] = {
    "argoproj.io": "ArgoCD / Argo Rollouts / Argo Workflows",
    "source.toolkit.fluxcd.io": "Flux CD",
    "kustomize.toolkit.fluxcd.io": "Flux CD",
    "helm.toolkit.fluxcd.io": "Flux CD",
    "notification.toolkit.fluxcd.io": "Flux CD",
    "image.toolkit.fluxcd.io": "Flux CD",
    "cert-manager.io": "cert-manager",
    "acme.cert-manager.io": "cert-manager",
    "monitoring.coreos.com": "Prometheus Operator",
    "kyverno.io": "Kyverno",
    "wgpolicyk8s.io": "Policy Reports (Kyverno / Gatekeeper)",
    "constraints.gatekeeper.sh": "OPA Gatekeeper",
    "templates.gatekeeper.sh": "OPA Gatekeeper",
    "aquasecurity.github.io": "Trivy Operator",
    "tekton.dev": "Tekton Pipelines",
    "triggers.tekton.dev": "Tekton Triggers",
    "external-secrets.io": "External Secrets Operator",
    "keda.sh": "KEDA",
    "snapshot.storage.k8s.io": "CSI Snapshotter",
    "velero.io": "Velero",
    "kubevirt.io": "KubeVirt",
    "cdi.kubevirt.io": "KubeVirt CDI",
    "cluster.x-k8s.io": "Cluster API",
    "infrastructure.cluster.x-k8s.io": "Cluster API",
    "controlplane.cluster.x-k8s.io": "Cluster API",
    "networking.istio.io": "Istio",
    "security.istio.io": "Istio",
    "install.istio.io": "Istio",
    "linkerd.io": "Linkerd",
    "policy.linkerd.io": "Linkerd",
    "cilium.io": "Cilium",
    "gateway.networking.k8s.io": "Gateway API",
    "operators.coreos.com": "Operator Lifecycle Manager (OLM)",
    "route.openshift.io": "OpenShift",
    "build.openshift.io": "OpenShift",
    "image.openshift.io": "OpenShift",
    "consul.hashicorp.com": "Consul Connect",
    "kuma.io": "Kuma",
    "projectcontour.io": "Contour",
    "traefik.io": "Traefik",
    "cnpg.io": "CloudNativePG",
    "postgresql.cnpg.io": "CloudNativePG",
    "elasticsearch.k8s.elastic.co": "ECK (Elastic Cloud on K8s)",
    "kibana.k8s.elastic.co": "ECK",
    "kafka.strimzi.io": "Strimzi (Kafka)",
    "redis.redis.opstreelabs.in": "Redis Operator",
}


# ── 1. list_crds ─────────────────────────────────────────────────────

def list_crds(group: Optional[str] = None, count_instances: bool = False) -> str:
    """List every CustomResourceDefinition with group, kind, scope, versions, and owner hint."""
    k = get_client()
    api = ApiextensionsV1Api(k.api_client)

    try:
        crds = api.list_custom_resource_definition().items
    except Exception as exc:
        return f"Error listing CRDs: {exc}"

    if group:
        crds = [c for c in crds if c.spec and c.spec.group == group]

    if not crds:
        return f"## CustomResourceDefinitions\n\nNo CRDs found{f' for group `{group}`' if group else ''}."

    rows: list[list[str]] = []
    for crd in crds:
        spec = crd.spec
        if not spec:
            continue
        served = ", ".join(v.name for v in (spec.versions or []) if v.served)
        stored_version = ""
        for v in spec.versions or []:
            if getattr(v, "storage", False):
                stored_version = v.name
                break

        owner = _crd_owner_hint(crd)

        instance_str = "—"
        if count_instances:
            count = _count_for_crd(k, crd)
            instance_str = str(count) if count >= 0 else "?"

        rows.append([
            spec.names.kind or "?",
            spec.group or "",
            spec.scope or "",
            served or "—",
            stored_version or "—",
            instance_str,
            truncate(owner, 28),
            age(crd.metadata.creation_timestamp),
        ])

    rows.sort(key=lambda r: (r[1], r[0]))

    header = (
        f"## CustomResourceDefinitions\n\n"
        f"**{len(rows)}** CRD(s)"
        + (f" in group `{group}`" if group else "")
        + ".\n\n"
    )
    table = format_table(
        ["KIND", "GROUP", "SCOPE", "SERVED_VERSIONS", "STORED", "INSTANCES", "OWNER", "AGE"],
        rows[:_MAX_ROWS],
    )
    if len(rows) > _MAX_ROWS:
        table += f"\n\n*(Showing {_MAX_ROWS} of {len(rows)} CRDs.)*"
    if not count_instances:
        table += "\n\n*Pass `count_instances=true` to include per-CRD instance counts (slower).*"
    return header + table


def _crd_owner_hint(crd) -> str:
    """Best-effort: return the operator/Helm chart/manual hint for who installed this CRD."""
    meta = crd.metadata
    labels = meta.labels or {}
    annotations = meta.annotations or {}

    # Helm-installed
    if labels.get("app.kubernetes.io/managed-by") == "Helm" or "meta.helm.sh/release-name" in annotations:
        chart = annotations.get("meta.helm.sh/release-name") or labels.get("helm.sh/chart") or "Helm"
        ns = annotations.get("meta.helm.sh/release-namespace", "")
        return f"helm: {chart}" + (f"@{ns}" if ns else "")

    # OLM-installed (CSV ownership)
    for ref in meta.owner_references or []:
        if ref.kind == "ClusterServiceVersion":
            return f"OLM: {ref.name}"

    # Other ownerReferences (rare but possible)
    for ref in meta.owner_references or []:
        return f"{ref.kind}/{ref.name}"

    # Known operator by API group
    if crd.spec and crd.spec.group in _KNOWN_OPERATORS:
        return _KNOWN_OPERATORS[crd.spec.group]

    # Common labels
    if "app.kubernetes.io/name" in labels:
        return labels["app.kubernetes.io/name"]

    return "manual / unknown"


def _count_for_crd(k, crd) -> int:
    """Count instances of a CRD across the cluster. Returns -1 on error."""
    try:
        spec = crd.spec
        if not spec:
            return -1
        # Pick the storage version (or first served version)
        version = None
        for v in spec.versions or []:
            if v.storage:
                version = v.name
                break
        if not version and spec.versions:
            version = spec.versions[0].name
        if not version:
            return -1

        plural = spec.names.plural
        if spec.scope == "Cluster":
            r = k.custom_objects.list_cluster_custom_object(spec.group, version, plural)
        else:
            r = k.custom_objects.list_cluster_custom_object(spec.group, version, plural)
        return len(r.get("items", []))
    except Exception:
        return -1


# ── 2. describe_crd ──────────────────────────────────────────────────

def describe_crd(name: str) -> str:
    """Detail on a single CRD: versions, conversion strategy, columns, subresources, instance count."""
    k = get_client()
    api = ApiextensionsV1Api(k.api_client)

    try:
        crd = api.read_custom_resource_definition(name)
    except Exception as exc:
        return f"Error: CRD `{name}` not found: {exc}"

    spec = crd.spec
    if not spec:
        return f"Error: CRD `{name}` has no spec."

    lines: list[str] = [
        f"## CRD: `{name}`",
        "",
        f"**Group:** `{spec.group}`",
        f"**Kind:** `{spec.names.kind}`",
        f"**Plural:** `{spec.names.plural}`",
        f"**Singular:** `{spec.names.singular or '—'}`",
        f"**Short names:** `{', '.join(spec.names.short_names or []) or '—'}`",
        f"**Scope:** `{spec.scope}`",
        f"**Owner:** {_crd_owner_hint(crd)}",
        f"**Age:** {age(crd.metadata.creation_timestamp)}",
        "",
    ]

    # Conversion strategy
    conv = spec.conversion
    if conv and conv.strategy:
        strategy = conv.strategy
        line = f"**Conversion strategy:** `{strategy}`"
        if strategy == "Webhook" and conv.webhook:
            wh = conv.webhook
            ref = wh.client_config.service if wh.client_config else None
            if ref:
                line += f" → service `{ref.namespace}/{ref.name}` path=`{ref.path or '/'}`"
        lines.append(line)
    else:
        lines.append("**Conversion strategy:** None (single-version CRDs only)")
    lines.append("")

    # Versions table
    version_rows: list[list[str]] = []
    for v in spec.versions or []:
        subresources = []
        if v.subresources:
            if v.subresources.status:
                subresources.append("status")
            if v.subresources.scale:
                subresources.append("scale")
        version_rows.append([
            v.name,
            "yes" if v.served else "no",
            "yes" if v.storage else "no",
            "yes" if (v.schema and v.schema.open_apiv3_schema) else "no",
            ", ".join(subresources) or "—",
            "yes" if (v.deprecated or False) else "no",
        ])
    if version_rows:
        lines.append("### Versions")
        lines.append(format_table(
            ["NAME", "SERVED", "STORAGE", "SCHEMA", "SUBRESOURCES", "DEPRECATED"],
            version_rows,
        ))
        lines.append("")

    # Printer columns (from the storage version)
    storage_v = next((v for v in spec.versions or [] if v.storage), None)
    if storage_v and storage_v.additional_printer_columns:
        cols = [
            [pc.name, pc.type, truncate(pc.json_path or "—", 40)]
            for pc in storage_v.additional_printer_columns
        ]
        lines.append("### Printer columns (storage version)")
        lines.append(format_table(["NAME", "TYPE", "JSONPATH"], cols))
        lines.append("")

    # Instance counts per version
    count_rows: list[list[str]] = []
    for v in spec.versions or []:
        if not v.served:
            continue
        try:
            r = k.custom_objects.list_cluster_custom_object(spec.group, v.name, spec.names.plural)
            count = len(r.get("items", []))
            count_rows.append([v.name, str(count)])
        except Exception as exc:
            count_rows.append([v.name, f"error: {exc.__class__.__name__}"])
    if count_rows:
        lines.append("### Instance counts")
        lines.append(format_table(["VERSION", "COUNT"], count_rows))
        lines.append("")

    # Risk flags
    flags: list[str] = []
    if storage_v and not (storage_v.schema and storage_v.schema.open_apiv3_schema):
        flags.append("⚠️ Storage version has no OpenAPI v3 schema (no validation).")
    if storage_v and getattr(storage_v.schema, "x_kubernetes_preserve_unknown_fields", False):
        flags.append("⚠️ Schema preserves unknown fields (`x-kubernetes-preserve-unknown-fields: true`).")
    served_count = sum(1 for v in spec.versions or [] if v.served)
    if served_count > 1 and (not conv or conv.strategy == "None"):
        flags.append("⚠️ Multiple served versions but conversion strategy is `None` — version skew risk.")
    if flags:
        lines.append("### Risk flags")
        for f in flags:
            lines.append(f"- {f}")

    return "\n".join(lines)


# ── 3. count_custom_resources ────────────────────────────────────────

def count_custom_resources(
    group: Optional[str] = None,
    min_count: int = 0,
    top_n: int = 50,
) -> str:
    """Cluster-wide CR census: count instances of every CRD. Catches operator bloat."""
    k = get_client()
    api = ApiextensionsV1Api(k.api_client)

    try:
        crds = api.list_custom_resource_definition().items
    except Exception as exc:
        return f"Error listing CRDs: {exc}"

    if group:
        crds = [c for c in crds if c.spec and c.spec.group == group]

    rows: list[tuple[int, list[str]]] = []
    failures: int = 0
    total_instances = 0

    for crd in crds:
        spec = crd.spec
        if not spec:
            continue
        count = _count_for_crd(k, crd)
        if count < 0:
            failures += 1
            continue
        if count < min_count:
            continue
        total_instances += count
        rows.append((
            count,
            [
                spec.names.kind or "?",
                spec.group or "",
                spec.scope or "",
                str(count),
                truncate(_crd_owner_hint(crd), 30),
            ],
        ))

    rows.sort(key=lambda r: -r[0])
    table_rows = [r[1] for r in rows[:top_n]]

    header = (
        f"## Custom Resource Census\n\n"
        f"Across **{len(crds)}** CRD(s): **{total_instances}** total CR instance(s) "
        f"(showing top {len(table_rows)} by count"
        + (f", min_count ≥ {min_count}" if min_count > 0 else "")
        + f"; {failures} CRD(s) failed to list).\n\n"
    )
    if not table_rows:
        return header + "*No CRD has any instances matching the filter.*"

    return header + format_table(
        ["KIND", "GROUP", "SCOPE", "COUNT", "OWNER"],
        table_rows,
    )


# ── 4. detect_operators ──────────────────────────────────────────────

def detect_operators() -> str:
    """Detect operators running on the cluster by combining CRD ownership + Deployment patterns
    + OLM CSVs + known-operator API-group signatures."""
    k = get_client()

    operators = _detect_operators_data(k)

    if not operators:
        return "## Operator Detection\n\nNo operators detected by current heuristics."

    rows: list[list[str]] = []
    for op in operators:
        rows.append([
            op["name"],
            op["namespace"] or "—",
            op["source"],
            str(len(op["crds"])),
            op["health"],
            truncate(op["sa"] or "—", 24),
        ])
    rows.sort(key=lambda r: r[0])

    detail_blocks: list[str] = []
    for op in operators[:30]:
        detail_blocks.append(
            f"### `{op['name']}`\n\n"
            f"- **Namespace:** {op['namespace'] or '—'}\n"
            f"- **Source:** {op['source']}\n"
            f"- **Health:** {op['health']}\n"
            f"- **ServiceAccount:** {op['sa'] or '—'}\n"
            f"- **Managed CRDs ({len(op['crds'])}):** {', '.join(f'`{c}`' for c in op['crds'][:10])}"
            + (f" (+{len(op['crds']) - 10} more)" if len(op['crds']) > 10 else "")
        )

    header = (
        f"## Operators on this cluster\n\n"
        f"Detected **{len(operators)}** operator(s).\n\n"
    )
    table = format_table(
        ["OPERATOR", "NAMESPACE", "SOURCE", "CRDS", "HEALTH", "SERVICE_ACCOUNT"],
        rows[:_MAX_ROWS],
    )
    return header + table + "\n\n---\n\n" + "\n\n".join(detail_blocks)


def _detect_operators_data(k) -> list[dict]:
    """Internal: returns structured operator records used by detect_operators,
    audit_operator_rbac, find_orphan_crs, and visualize_operators.

    Each record: {name, namespace, source, crds, sa, deployment, health}.
    """
    apps = AppsV1Api(k.api_client)
    apiext = ApiextensionsV1Api(k.api_client)

    records: dict[str, dict] = {}

    # ── Source 1: known operators by API group ─────────────────────
    try:
        crds = apiext.list_custom_resource_definition().items
    except Exception:
        crds = []

    by_group: dict[str, list[str]] = defaultdict(list)
    for crd in crds:
        if not crd.spec:
            continue
        by_group[crd.spec.group].append(crd.metadata.name)

    for group, crd_names in by_group.items():
        if group in _KNOWN_OPERATORS:
            display_name = _KNOWN_OPERATORS[group]
            key = display_name
            records.setdefault(key, {
                "name": display_name,
                "namespace": "",
                "source": "known-group",
                "crds": [],
                "sa": "",
                "deployment": "",
                "health": "—",
            })
            records[key]["crds"].extend(crd_names)

    # ── Source 2: OLM ClusterServiceVersions ───────────────────────
    if k.has_api_group(_OLM_GROUP):
        try:
            csvs = k.custom_objects.list_cluster_custom_object(
                _OLM_GROUP, _OLM_VERSION, "clusterserviceversions",
            ).get("items", [])
        except Exception:
            csvs = []
        for csv in csvs:
            meta = csv.get("metadata", {})
            spec = csv.get("spec", {}) or {}
            status = csv.get("status", {}) or {}
            display = spec.get("displayName") or meta.get("name") or "?"
            ns = meta.get("namespace") or ""
            phase = status.get("phase") or "?"
            owned = ((spec.get("customresourcedefinitions") or {}).get("owned") or [])
            owned_names = [(c.get("name") or "") for c in owned]
            key = f"OLM: {display}"
            records[key] = {
                "name": display,
                "namespace": ns,
                "source": "OLM (CSV)",
                "crds": owned_names,
                "sa": _olm_csv_sa(spec) or "",
                "deployment": _olm_csv_deployment(spec) or "",
                "health": phase,
            }

    # ── Source 3: Deployment naming heuristics + label hints ───────
    try:
        deploys = apps.list_deployment_for_all_namespaces().items
    except Exception:
        deploys = []

    deploy_patterns = re.compile(r"(.+)-(operator|controller|manager)$")
    for d in deploys:
        meta = d.metadata
        if not meta:
            continue
        name = meta.name or ""
        labels = meta.labels or {}

        is_operator = (
            deploy_patterns.match(name)
            or labels.get("app.kubernetes.io/component") in ("operator", "controller")
            or any(
                "operator" in (labels.get(k_) or "").lower()
                for k_ in ("app.kubernetes.io/name", "app", "name")
            )
        )
        if not is_operator:
            continue

        sa = (d.spec.template.spec.service_account_name
              if d.spec and d.spec.template and d.spec.template.spec else "default")
        ns = meta.namespace or ""
        key = f"deployment:{ns}/{name}"
        ready = d.status.ready_replicas or 0 if d.status else 0
        desired = d.spec.replicas or 0 if d.spec else 0
        health = "Healthy" if ready == desired and desired > 0 else "Degraded" if desired else "Unknown"

        records[key] = {
            "name": name,
            "namespace": ns,
            "source": "deployment-pattern",
            "crds": records.get(key, {}).get("crds") or [],
            "sa": f"{ns}/{sa}",
            "deployment": f"{ns}/{name}",
            "health": health,
        }

    # ── Resolve health and SA for known-group records by matching deployments ──
    for op in records.values():
        if op["source"] == "known-group" and not op["sa"]:
            # Find a deployment in any namespace whose name matches the operator hint
            slug = re.sub(r"\W+", "-", op["name"].lower())
            for d in deploys:
                if d.metadata and d.metadata.name and slug.split("-")[0] in d.metadata.name.lower():
                    op["namespace"] = d.metadata.namespace or op["namespace"]
                    op["deployment"] = f"{op['namespace']}/{d.metadata.name}"
                    op["sa"] = f"{op['namespace']}/{(d.spec.template.spec.service_account_name if d.spec else 'default')}"
                    ready = d.status.ready_replicas or 0 if d.status else 0
                    desired = d.spec.replicas or 0 if d.spec else 0
                    op["health"] = "Healthy" if ready == desired and desired > 0 else "Degraded"
                    break

    return list(records.values())


def _olm_csv_sa(spec: dict) -> Optional[str]:
    install = spec.get("install", {}) or {}
    if install.get("strategy") != "deployment":
        return None
    deps = (install.get("spec", {}) or {}).get("deployments", []) or []
    for d in deps:
        sa = (d.get("spec", {}) or {}).get("template", {}).get("spec", {}).get("serviceAccountName")
        if sa:
            return sa
    return None


def _olm_csv_deployment(spec: dict) -> Optional[str]:
    install = spec.get("install", {}) or {}
    deps = (install.get("spec", {}) or {}).get("deployments", []) or []
    if deps:
        return deps[0].get("name")
    return None


# ── 5. audit_finalizers ──────────────────────────────────────────────



# ── 6. audit_operator_rbac ───────────────────────────────────────────



# ── 7. find_orphan_crs ───────────────────────────────────────────────



# ── 8. audit_crd_versions ────────────────────────────────────────────



# ── 9. list_olm_subscriptions ────────────────────────────────────────



# ── 10. visualize_operators ──────────────────────────────────────────



def _safe_id(s: str) -> str:
    return re.sub(r"[^a-zA-Z0-9_]", "_", s)[:80]


def _escape(s: str) -> str:
    return str(s).replace('"', "'").replace("<", "&lt;").replace(">", "&gt;")
