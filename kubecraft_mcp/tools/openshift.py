"""OpenShift-specific tools: routes, projects, builds, and cluster detection.

All tools auto-detect whether the cluster is OpenShift and return a clear
message on vanilla Kubernetes clusters.
"""

from __future__ import annotations

import logging
from typing import Optional

from kubecraft_mcp.k8s.client import get_client
from kubecraft_mcp.k8s.formatters import age, format_table

logger = logging.getLogger(__name__)


def _require_openshift() -> str | None:
    """Return an error message if the cluster is not OpenShift, or None if it is."""
    k = get_client()
    if not k.is_openshift():
        return (
            "This cluster is not OpenShift. "
            "OpenShift-specific resources (Routes, Projects, BuildConfigs) "
            "are not available on vanilla Kubernetes."
        )
    return None


def openshift_detect() -> str:
    """Detect whether the cluster is OpenShift and return version/capability info."""
    k = get_client()
    if not k.is_openshift():
        version = k.version_api.get_code()
        return (
            f"This is a vanilla Kubernetes cluster (v{version.major}.{version.minor}).\n"
            "OpenShift-specific APIs (route.openshift.io, project.openshift.io, "
            "build.openshift.io) are not registered.\n\n"
            "All standard KubeCraft tools work on this cluster. "
            "OpenShift-specific tools will return a compatibility notice."
        )

    try:
        groups = k.custom_objects.list_cluster_custom_object(
            group="config.openshift.io", version="v1", plural="clusterversions",
        )
        items = groups.get("items", [])
        if items:
            cv = items[0]
            ocp_version = cv.get("status", {}).get("desired", {}).get("version", "unknown")
            channel = cv.get("spec", {}).get("channel", "unknown")
        else:
            ocp_version = "unknown"
            channel = "unknown"
    except Exception:
        ocp_version = "detected"
        channel = "unknown"

    try:
        console_route = k.custom_objects.get_namespaced_custom_object(
            group="route.openshift.io", version="v1",
            namespace="openshift-console", plural="routes", name="console",
        )
        console_url = f"https://{console_route.get('spec', {}).get('host', 'N/A')}"
    except Exception:
        console_url = "N/A"

    ocp_groups = []
    try:
        from kubernetes import client as k8s_client
        api_groups = k8s_client.ApisApi(k.api_client).get_api_versions()
        for g in api_groups.groups:
            if "openshift.io" in g.name:
                ocp_groups.append(g.name)
    except Exception:
        pass

    return "\n".join([
        "## OpenShift Cluster Detected",
        f"**OCP Version:** {ocp_version}",
        f"**Channel:** {channel}",
        f"**Console URL:** {console_url}",
        f"**OpenShift API Groups:** {', '.join(sorted(ocp_groups)) if ocp_groups else 'N/A'}",
        "",
        "All standard KubeCraft tools work, plus OpenShift-specific tools for Routes, Projects, and BuildConfigs.",
    ])


def openshift_list_routes(namespace: Optional[str] = None) -> str:
    """List OpenShift Routes with host, path, TLS, and target service."""
    err = _require_openshift()
    if err:
        return err

    k = get_client()
    try:
        if namespace:
            result = k.custom_objects.list_namespaced_custom_object(
                group="route.openshift.io", version="v1",
                namespace=namespace, plural="routes",
            )
        else:
            result = k.custom_objects.list_cluster_custom_object(
                group="route.openshift.io", version="v1", plural="routes",
            )
    except Exception as exc:
        return f"Error listing routes: {exc}"

    items = result.get("items", [])
    if not items:
        scope = f"namespace '{namespace}'" if namespace else "all namespaces"
        return f"No OpenShift routes found in {scope}."

    rows = []
    for route in items:
        meta = route.get("metadata", {})
        spec = route.get("spec", {})
        tls = spec.get("tls", {})
        to = spec.get("to", {})

        rows.append([
            meta.get("namespace", ""),
            meta.get("name", ""),
            spec.get("host", ""),
            spec.get("path", "/"),
            to.get("name", ""),
            tls.get("termination", "none") if tls else "none",
            age(meta.get("creationTimestamp")),
        ])

    return format_table(
        ["NAMESPACE", "NAME", "HOST", "PATH", "SERVICE", "TLS", "AGE"], rows,
    )


def openshift_list_projects() -> str:
    """List OpenShift Projects with status, requester, and display name."""
    err = _require_openshift()
    if err:
        return err

    k = get_client()
    try:
        result = k.custom_objects.list_cluster_custom_object(
            group="project.openshift.io", version="v1", plural="projects",
        )
    except Exception as exc:
        return f"Error listing projects: {exc}"

    items = result.get("items", [])
    if not items:
        return "No OpenShift projects found."

    rows = []
    for project in items:
        meta = project.get("metadata", {})
        annotations = meta.get("annotations", {})
        status = project.get("status", {}).get("phase", "Active")
        display = annotations.get("openshift.io/display-name", "")
        requester = annotations.get("openshift.io/requester", "")

        rows.append([
            meta.get("name", ""),
            display,
            status,
            requester,
            age(meta.get("creationTimestamp")),
        ])

    return format_table(
        ["NAME", "DISPLAY NAME", "STATUS", "REQUESTER", "AGE"], rows,
    )


def openshift_list_builds(namespace: Optional[str] = None) -> str:
    """List BuildConfigs with strategy, source, and last build status."""
    err = _require_openshift()
    if err:
        return err

    k = get_client()
    try:
        if namespace:
            result = k.custom_objects.list_namespaced_custom_object(
                group="build.openshift.io", version="v1",
                namespace=namespace, plural="buildconfigs",
            )
        else:
            result = k.custom_objects.list_cluster_custom_object(
                group="build.openshift.io", version="v1", plural="buildconfigs",
            )
    except Exception as exc:
        return f"Error listing build configs: {exc}"

    items = result.get("items", [])
    if not items:
        scope = f"namespace '{namespace}'" if namespace else "all namespaces"
        return f"No BuildConfigs found in {scope}."

    rows = []
    for bc in items:
        meta = bc.get("metadata", {})
        spec = bc.get("spec", {})
        strategy = spec.get("strategy", {})
        strategy_type = strategy.get("type", "unknown")
        source = spec.get("source", {})
        source_type = source.get("type", "")

        git_uri = ""
        if source.get("git"):
            git_uri = source["git"].get("uri", "")

        last_version = bc.get("status", {}).get("lastVersion", 0)

        rows.append([
            meta.get("namespace", ""),
            meta.get("name", ""),
            strategy_type,
            source_type,
            git_uri[:50] if git_uri else "-",
            str(last_version),
            age(meta.get("creationTimestamp")),
        ])

    return format_table(
        ["NAMESPACE", "NAME", "STRATEGY", "SOURCE", "GIT URI", "BUILDS", "AGE"], rows,
    )
