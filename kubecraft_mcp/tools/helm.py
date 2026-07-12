"""Helm integration tools: list releases, get values, install, uninstall."""

from __future__ import annotations

import base64
import gzip
import json
import logging
import subprocess
from typing import Optional

from kubernetes.client.rest import ApiException

from kubecraft_mcp.k8s.client import get_client
from kubecraft_mcp.k8s.formatters import age, format_table

logger = logging.getLogger(__name__)


def _decode_helm_release(secret_data: str) -> dict:
    """Decode a Helm 3 release stored in a Secret (base64 -> base64 -> gzip -> JSON)."""
    raw = base64.b64decode(secret_data)
    raw = base64.b64decode(raw)
    decompressed = gzip.decompress(raw)
    return json.loads(decompressed)


def helm_list(namespace: Optional[str] = None, all_namespaces: bool = False) -> str:
    """List Helm releases by reading Helm release Secrets from the cluster."""
    k = get_client()

    try:
        if all_namespaces or not namespace:
            secrets = k.core_v1.list_secret_for_all_namespaces(
                label_selector="owner=helm"
            ).items
        else:
            secrets = k.core_v1.list_namespaced_secret(
                namespace=namespace,
                label_selector="owner=helm",
            ).items
    except ApiException as exc:
        return f"Error listing Helm releases: {exc.reason}"

    releases: dict[str, dict] = {}
    for secret in secrets:
        try:
            release_data = _decode_helm_release(
                secret.data.get("release", "")
            )
            name = release_data.get("name", "")
            ns = release_data.get("namespace", "")
            key = f"{ns}/{name}"

            existing = releases.get(key)
            rev = release_data.get("version", 0)
            if existing is None or rev > existing.get("version", 0):
                chart_meta = release_data.get("chart", {}).get("metadata", {})
                info = release_data.get("info", {})
                releases[key] = {
                    "name": name,
                    "namespace": ns,
                    "version": rev,
                    "status": info.get("status", "unknown"),
                    "chart": f"{chart_meta.get('name', '?')}-{chart_meta.get('version', '?')}",
                    "app_version": chart_meta.get("appVersion", ""),
                    "updated": info.get("last_deployed", ""),
                }
        except Exception:
            continue

    if not releases:
        scope = f"namespace '{namespace}'" if namespace else "all namespaces"
        return f"No Helm releases found in {scope}."

    rows = []
    for rel in sorted(releases.values(), key=lambda r: (r["namespace"], r["name"])):
        rows.append([
            rel["name"],
            rel["namespace"],
            str(rel["version"]),
            rel["status"],
            rel["chart"],
            rel["app_version"],
        ])

    return format_table(
        ["NAME", "NAMESPACE", "REVISION", "STATUS", "CHART", "APP VERSION"], rows,
    )


def helm_get_values(release: str, namespace: str = "default") -> str:
    """Show user-supplied values for a Helm release."""
    k = get_client()

    try:
        secrets = k.core_v1.list_namespaced_secret(
            namespace=namespace,
            label_selector=f"owner=helm,name={release}",
        ).items
    except ApiException as exc:
        return f"Error reading Helm release: {exc.reason}"

    if not secrets:
        return f"Helm release '{release}' not found in namespace '{namespace}'."

    latest = None
    latest_rev = -1
    for secret in secrets:
        try:
            data = _decode_helm_release(secret.data.get("release", ""))
            rev = data.get("version", 0)
            if rev > latest_rev:
                latest_rev = rev
                latest = data
        except Exception:
            continue

    if latest is None:
        return f"Could not decode release data for '{release}'."

    user_values = latest.get("config", {})
    if not user_values:
        return f"No user-supplied values for release '{release}' (revision {latest_rev})."

    import yaml
    header = f"Values for {release} (revision {latest_rev}):\n"
    return header + yaml.dump(user_values, default_flow_style=False, sort_keys=False)


def _run_helm(*args: str, timeout: int = 60) -> tuple[int, str, str]:
    """Run the helm CLI and return (exit_code, stdout, stderr)."""
    cmd = ["helm"] + list(args)
    try:
        proc = subprocess.run(
            cmd, capture_output=True, text=True, timeout=timeout,
        )
        return proc.returncode, proc.stdout, proc.stderr
    except FileNotFoundError:
        return 1, "", "helm binary not found. Ensure helm is installed in the container."
    except subprocess.TimeoutExpired:
        return 1, "", f"helm command timed out after {timeout}s"




