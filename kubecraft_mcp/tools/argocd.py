"""ArgoCD integration tools: detect, list applications/projects, sync history, and optional sync/rollback.

Read-only tools use Kubernetes CRDs (argoproj.io) and work without extra config.
Mutation tools (sync, rollback) require ARGOCD_SERVER and ARGOCD_TOKEN env vars.
"""

from __future__ import annotations

import json
import logging
import os
import urllib.request
import urllib.error
import ssl
from typing import Optional

from kubecraft_mcp.k8s.client import get_client
from kubecraft_mcp.k8s.formatters import age, format_table

logger = logging.getLogger(__name__)

ARGO_GROUP = "argoproj.io"
ARGO_VERSION = "v1alpha1"

_NOT_INSTALLED = (
    "ArgoCD is not installed on this cluster. "
    "The `argoproj.io` API group is not registered.\n\n"
    "All standard KubeCraft tools work on this cluster."
)


def _require_argocd() -> str | None:
    k = get_client()
    if not k.has_api_group(ARGO_GROUP):
        return _NOT_INSTALLED
    return None


def _argocd_server() -> tuple[str, str] | None:
    server = os.environ.get("ARGOCD_SERVER", "").rstrip("/")
    token = os.environ.get("ARGOCD_TOKEN", "")
    if server and token:
        return server, token
    return None


def _argocd_api_call(method: str, path: str, body: dict | None = None) -> dict | str:
    creds = _argocd_server()
    if not creds:
        return (
            "ArgoCD REST API not configured. Set ARGOCD_SERVER and ARGOCD_TOKEN "
            "environment variables to enable sync/rollback operations.\n\n"
            "Example:\n"
            "  ARGOCD_SERVER=https://argocd.example.com\n"
            "  ARGOCD_TOKEN=eyJhbG..."
        )
    server, token = creds
    url = f"{server}{path}"
    headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}
    data = json.dumps(body).encode() if body else None

    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE

    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, context=ctx, timeout=30) as resp:
            return json.loads(resp.read())
    except urllib.error.HTTPError as exc:
        return f"ArgoCD API error ({exc.code}): {exc.read().decode()[:500]}"
    except Exception as exc:
        return f"ArgoCD API error: {exc}"


def argocd_detect() -> str:
    """Detect whether ArgoCD is installed and report version/capabilities."""
    k = get_client()
    if not k.has_api_group(ARGO_GROUP):
        version = k.version_api.get_code()
        return (
            f"This is a vanilla Kubernetes cluster (v{version.major}.{version.minor}).\n"
            f"ArgoCD (`{ARGO_GROUP}`) is not installed.\n\n"
            "All standard KubeCraft tools work. ArgoCD tools will return a notice."
        )

    try:
        apps = k.custom_objects.list_cluster_custom_object(
            group=ARGO_GROUP, version=ARGO_VERSION, plural="applications",
        )
        app_count = len(apps.get("items", []))
    except Exception:
        app_count = "?"

    try:
        projects = k.custom_objects.list_cluster_custom_object(
            group=ARGO_GROUP, version=ARGO_VERSION, plural="appprojects",
        )
        proj_count = len(projects.get("items", []))
    except Exception:
        proj_count = "?"

    rest_status = "configured" if _argocd_server() else "not configured (set ARGOCD_SERVER + ARGOCD_TOKEN)"

    return "\n".join([
        "## ArgoCD Detected",
        f"**Applications:** {app_count}",
        f"**Projects:** {proj_count}",
        f"**REST API:** {rest_status}",
        "",
        "Available tools: `argocd_list_apps`, `argocd_get_app`, `argocd_list_projects`, "
        "`argocd_app_history`, `argocd_sync_app`, `argocd_rollback_app`, `visualize_argocd`",
    ])


def argocd_list_apps(namespace: Optional[str] = None) -> str:
    """List ArgoCD Applications with sync status, health, repo, and target namespace."""
    err = _require_argocd()
    if err:
        return err

    k = get_client()
    try:
        if namespace:
            result = k.custom_objects.list_namespaced_custom_object(
                group=ARGO_GROUP, version=ARGO_VERSION,
                namespace=namespace, plural="applications",
            )
        else:
            result = k.custom_objects.list_cluster_custom_object(
                group=ARGO_GROUP, version=ARGO_VERSION, plural="applications",
            )
    except Exception as exc:
        return f"Error listing ArgoCD applications: {exc}"

    items = result.get("items", [])
    if not items:
        scope = f"namespace '{namespace}'" if namespace else "all namespaces"
        return f"No ArgoCD applications found in {scope}."

    rows = []
    for app in items:
        meta = app.get("metadata", {})
        spec = app.get("spec", {})
        status = app.get("status", {})
        sync = status.get("sync", {})
        health = status.get("health", {})
        source = spec.get("source", {})
        dest = spec.get("destination", {})

        rows.append([
            meta.get("name", ""),
            meta.get("namespace", ""),
            sync.get("status", "Unknown"),
            health.get("status", "Unknown"),
            (source.get("repoURL", ""))[-50:],
            source.get("targetRevision", "HEAD"),
            dest.get("namespace", ""),
            age(meta.get("creationTimestamp")),
        ])

    return format_table(
        ["NAME", "NAMESPACE", "SYNC", "HEALTH", "REPO", "REVISION", "TARGET NS", "AGE"],
        rows,
    )




def argocd_list_projects() -> str:
    """List ArgoCD AppProjects with allowed sources and destinations."""
    err = _require_argocd()
    if err:
        return err

    k = get_client()
    try:
        result = k.custom_objects.list_cluster_custom_object(
            group=ARGO_GROUP, version=ARGO_VERSION, plural="appprojects",
        )
    except Exception as exc:
        return f"Error listing ArgoCD projects: {exc}"

    items = result.get("items", [])
    if not items:
        return "No ArgoCD projects found."

    rows = []
    for proj in items:
        meta = proj.get("metadata", {})
        spec = proj.get("spec", {})
        sources = spec.get("sourceRepos", [])
        dests = spec.get("destinations", [])
        source_str = ", ".join(sources[:3]) if sources else "*"
        if len(sources) > 3:
            source_str += f" (+{len(sources)-3})"
        dest_str = ", ".join(d.get("namespace", "*") for d in dests[:3])
        if len(dests) > 3:
            dest_str += f" (+{len(dests)-3})"

        rows.append([
            meta.get("name", ""),
            source_str[:50],
            dest_str[:40],
            str(len(spec.get("roles", []))),
            age(meta.get("creationTimestamp")),
        ])

    return format_table(["PROJECT", "SOURCE REPOS", "DEST NAMESPACES", "ROLES", "AGE"], rows)








