"""Flux CD integration tools: detect, list sources/kustomizations/helm releases, and visualize.

All tools use Kubernetes CRDs (*.toolkit.fluxcd.io) and work without extra config.
"""

from __future__ import annotations

import logging
from typing import Optional

from kubecraft_mcp.k8s.client import get_client
from kubecraft_mcp.k8s.formatters import age, format_table

logger = logging.getLogger(__name__)

SOURCE_GROUP = "source.toolkit.fluxcd.io"
KUSTOMIZE_GROUP = "kustomize.toolkit.fluxcd.io"
HELM_GROUP = "helm.toolkit.fluxcd.io"
FLUX_DETECTION_GROUP = SOURCE_GROUP

_NOT_INSTALLED = (
    "Flux CD is not installed on this cluster. "
    "The `source.toolkit.fluxcd.io` API group is not registered.\n\n"
    "All standard KubeCraft tools work on this cluster."
)


def _require_flux() -> str | None:
    k = get_client()
    if not k.has_api_group(FLUX_DETECTION_GROUP):
        return _NOT_INSTALLED
    return None


def _condition_status(obj: dict) -> tuple[str, str]:
    """Extract Ready condition status and message from a Flux resource."""
    conditions = obj.get("status", {}).get("conditions", [])
    for c in conditions:
        if c.get("type") == "Ready":
            return c.get("status", "?"), c.get("message", "")[:60]
    return "?", ""


def flux_detect() -> str:
    """Detect whether Flux CD is installed and report capabilities."""
    k = get_client()
    if not k.has_api_group(FLUX_DETECTION_GROUP):
        version = k.version_api.get_code()
        return (
            f"This is a vanilla Kubernetes cluster (v{version.major}.{version.minor}).\n"
            "Flux CD (`source.toolkit.fluxcd.io`) is not installed.\n\n"
            "All standard KubeCraft tools work. Flux tools will return a notice."
        )

    counts = {}
    resource_map = [
        (SOURCE_GROUP, "v1", "gitrepositories", "Git Repos"),
        (SOURCE_GROUP, "v1", "helmrepositories", "Helm Repos"),
        (SOURCE_GROUP, "v1", "helmcharts", "Helm Charts"),
        (KUSTOMIZE_GROUP, "v1", "kustomizations", "Kustomizations"),
        (HELM_GROUP, "v2", "helmreleases", "Helm Releases"),
    ]

    for group, version, plural, label in resource_map:
        try:
            result = k.custom_objects.list_cluster_custom_object(
                group=group, version=version, plural=plural,
            )
            counts[label] = len(result.get("items", []))
        except Exception:
            counts[label] = "?"

    flux_groups = []
    try:
        from kubernetes import client as k8s_client
        api_groups = k8s_client.ApisApi(k.api_client).get_api_versions()
        for g in api_groups.groups:
            if "fluxcd.io" in g.name:
                flux_groups.append(g.name)
    except Exception:
        pass

    lines = [
        "## Flux CD Detected",
        "",
    ]
    for label, count in counts.items():
        lines.append(f"**{label}:** {count}")

    lines.append(f"\n**Flux API Groups:** {', '.join(sorted(flux_groups)) if flux_groups else 'N/A'}")
    lines.append("")
    lines.append(
        "Available tools: `flux_list_sources`, `flux_list_kustomizations`, "
        "`flux_list_helmreleases`, `visualize_flux`"
    )

    return "\n".join(lines)


def flux_list_sources(namespace: Optional[str] = None) -> str:
    """List Flux GitRepositories and HelmRepositories with status, URL, and revision."""
    err = _require_flux()
    if err:
        return err

    k = get_client()
    rows = []

    for kind, plural in [("GitRepository", "gitrepositories"), ("HelmRepository", "helmrepositories")]:
        try:
            if namespace:
                result = k.custom_objects.list_namespaced_custom_object(
                    group=SOURCE_GROUP, version="v1",
                    namespace=namespace, plural=plural,
                )
            else:
                result = k.custom_objects.list_cluster_custom_object(
                    group=SOURCE_GROUP, version="v1", plural=plural,
                )
        except Exception as exc:
            logger.warning("Failed to list %s: %s", kind, exc)
            continue

        for item in result.get("items", []):
            meta = item.get("metadata", {})
            spec = item.get("spec", {})
            status_obj = item.get("status", {})
            ready, msg = _condition_status(item)
            url = spec.get("url", "")
            revision = status_obj.get("artifact", {}).get("revision", "")[:30] if status_obj.get("artifact") else ""

            rows.append([
                kind,
                meta.get("namespace", ""),
                meta.get("name", ""),
                url[-50:],
                "True" if ready == "True" else ready,
                revision,
                age(meta.get("creationTimestamp")),
            ])

    if not rows:
        scope = f"namespace '{namespace}'" if namespace else "all namespaces"
        return f"No Flux sources found in {scope}."

    return format_table(["KIND", "NAMESPACE", "NAME", "URL", "READY", "REVISION", "AGE"], rows)


def flux_list_kustomizations(namespace: Optional[str] = None) -> str:
    """List Flux Kustomizations with ready status, path, source ref, and last applied revision."""
    err = _require_flux()
    if err:
        return err

    k = get_client()
    try:
        if namespace:
            result = k.custom_objects.list_namespaced_custom_object(
                group=KUSTOMIZE_GROUP, version="v1",
                namespace=namespace, plural="kustomizations",
            )
        else:
            result = k.custom_objects.list_cluster_custom_object(
                group=KUSTOMIZE_GROUP, version="v1", plural="kustomizations",
            )
    except Exception as exc:
        return f"Error listing Flux Kustomizations: {exc}"

    items = result.get("items", [])
    if not items:
        scope = f"namespace '{namespace}'" if namespace else "all namespaces"
        return f"No Flux Kustomizations found in {scope}."

    rows = []
    for item in items:
        meta = item.get("metadata", {})
        spec = item.get("spec", {})
        ready, msg = _condition_status(item)
        source_ref = spec.get("sourceRef", {})
        source_name = f"{source_ref.get('kind', '?')}/{source_ref.get('name', '?')}"
        path = spec.get("path", "./")
        revision = item.get("status", {}).get("lastAppliedRevision", "")[:30]

        rows.append([
            meta.get("namespace", ""),
            meta.get("name", ""),
            "True" if ready == "True" else ready,
            source_name,
            path,
            revision,
            age(meta.get("creationTimestamp")),
        ])

    return format_table(
        ["NAMESPACE", "NAME", "READY", "SOURCE", "PATH", "REVISION", "AGE"], rows,
    )


def flux_list_helmreleases(namespace: Optional[str] = None) -> str:
    """List Flux HelmReleases with status, chart, version, and values summary."""
    err = _require_flux()
    if err:
        return err

    k = get_client()
    try:
        if namespace:
            result = k.custom_objects.list_namespaced_custom_object(
                group=HELM_GROUP, version="v2",
                namespace=namespace, plural="helmreleases",
            )
        else:
            result = k.custom_objects.list_cluster_custom_object(
                group=HELM_GROUP, version="v2", plural="helmreleases",
            )
    except Exception as exc:
        return f"Error listing Flux HelmReleases: {exc}"

    items = result.get("items", [])
    if not items:
        scope = f"namespace '{namespace}'" if namespace else "all namespaces"
        return f"No Flux HelmReleases found in {scope}."

    rows = []
    for item in items:
        meta = item.get("metadata", {})
        spec = item.get("spec", {})
        ready, msg = _condition_status(item)
        chart_spec = spec.get("chart", {}).get("spec", {})
        chart_name = chart_spec.get("chart", "?")
        chart_version = chart_spec.get("version", "*")
        values_keys = len(spec.get("values", {}))
        release_name = spec.get("releaseName", meta.get("name", ""))

        rows.append([
            meta.get("namespace", ""),
            meta.get("name", ""),
            release_name,
            chart_name,
            chart_version,
            "True" if ready == "True" else ready,
            str(values_keys) + " keys" if values_keys else "none",
            age(meta.get("creationTimestamp")),
        ])

    return format_table(
        ["NAMESPACE", "NAME", "RELEASE", "CHART", "VERSION", "READY", "VALUES", "AGE"], rows,
    )


def visualize_flux(namespace: Optional[str] = None) -> str:
    """Generate a Mermaid diagram of Flux sources, kustomizations, and helm releases."""
    err = _require_flux()
    if err:
        return err

    k = get_client()
    lister = (
        (lambda g, v, p: k.custom_objects.list_namespaced_custom_object(g, v, namespace, p))
        if namespace else
        (lambda g, v, p: k.custom_objects.list_cluster_custom_object(g, v, p))
    )

    sources = []
    for plural in ("gitrepositories", "helmrepositories"):
        try:
            result = lister(SOURCE_GROUP, "v1", plural)
            sources.extend(result.get("items", []))
        except Exception:
            pass

    kustomizations = []
    try:
        result = lister(KUSTOMIZE_GROUP, "v1", "kustomizations")
        kustomizations = result.get("items", [])
    except Exception:
        pass

    helmreleases = []
    try:
        result = lister(HELM_GROUP, "v2", "helmreleases")
        helmreleases = result.get("items", [])
    except Exception:
        pass

    if not sources and not kustomizations and not helmreleases:
        return "No Flux resources found to visualize."

    lines = ["graph LR"]

    ready_class = {"True": "podRunning", "False": "podFailed"}

    for src in sources:
        name = src.get("metadata", {}).get("name", "?")
        kind = src.get("kind", "Source")
        safe = f"src_{name.replace('-', '_').replace('.', '_')}"
        ready, _ = _condition_status(src)
        lines.append(f'    {safe}["{kind}<br/>{name}"]')
        cls = ready_class.get(ready, "podPending")
        lines.append(f"    class {safe} {cls}")

    for ks in kustomizations:
        name = ks.get("metadata", {}).get("name", "?")
        safe = f"ks_{name.replace('-', '_').replace('.', '_')}"
        ready, _ = _condition_status(ks)
        path = ks.get("spec", {}).get("path", "./")
        lines.append(f'    {safe}[/"Kustomization<br/>{name}<br/>{path}"/]')
        cls = ready_class.get(ready, "podPending")
        lines.append(f"    class {safe} {cls}")

        source_ref = ks.get("spec", {}).get("sourceRef", {})
        src_name = source_ref.get("name", "")
        src_safe = f"src_{src_name.replace('-', '_').replace('.', '_')}"
        lines.append(f"    {src_safe} --> {safe}")

    for hr in helmreleases:
        name = hr.get("metadata", {}).get("name", "?")
        safe = f"hr_{name.replace('-', '_').replace('.', '_')}"
        ready, _ = _condition_status(hr)
        chart = hr.get("spec", {}).get("chart", {}).get("spec", {}).get("chart", "?")
        lines.append(f'    {safe}("{{"HelmRelease<br/>{name}<br/>chart:{chart}"}}")')
        cls = ready_class.get(ready, "podPending")
        lines.append(f"    class {safe} {cls}")

        chart_ref = hr.get("spec", {}).get("chart", {}).get("spec", {}).get("sourceRef", {})
        src_name = chart_ref.get("name", "")
        if src_name:
            src_safe = f"src_{src_name.replace('-', '_').replace('.', '_')}"
            lines.append(f"    {src_safe} --> {safe}")

    lines.append("")
    lines.append("    classDef podRunning fill:#22c55e,stroke:#15803d,color:#fff,stroke-width:2px")
    lines.append("    classDef podFailed fill:#ef4444,stroke:#b91c1c,color:#fff,stroke-width:2px")
    lines.append("    classDef podPending fill:#f59e0b,stroke:#b45309,color:#fff,stroke-width:2px")

    diagram = "\n".join(lines)
    total = len(sources) + len(kustomizations) + len(helmreleases)
    return f"Flux CD: {total} resources ({len(sources)} sources, {len(kustomizations)} kustomizations, {len(helmreleases)} helm releases)\n\n```mermaid\n{diagram}\n```"
