"""Gateway API (gateway.networking.k8s.io) detection and resource listing."""

from __future__ import annotations

from typing import Optional

from kubernetes import client as k8s_client

from kubecraft_mcp.k8s.client import get_client
from kubecraft_mcp.k8s.formatters import format_table

GROUP = "gateway.networking.k8s.io"


def _preferred_version(api_client, group: str) -> str:
    try:
        groups = k8s_client.ApisApi(api_client).get_api_versions().groups
        for g in groups:
            if g.name == group and g.preferred_version:
                return g.preferred_version.version
    except Exception:
        pass
    return "v1"


def _list_custom(
    k,
    version: str,
    plural: str,
    namespace: Optional[str],
) -> tuple[list, Optional[str]]:
    """Gateway API types are namespaced; aggregate across namespaces when needed."""
    try:
        if namespace:
            r = k.custom_objects.list_namespaced_custom_object(
                GROUP, version, namespace, plural,
            )
            return list(r.get("items", [])), None
        items: list = []
        nss = k.core_v1.list_namespace()
        for ns_obj in nss.items:
            ns = ns_obj.metadata.name
            try:
                r = k.custom_objects.list_namespaced_custom_object(
                    GROUP, version, ns, plural,
                )
                items.extend(r.get("items", []))
            except Exception:
                continue
        return items, None
    except Exception as exc:
        return [], str(exc)


def list_gateway_api(namespace: Optional[str] = None) -> str:
    """If Gateway API is installed, list Gateways, HTTPRoutes, and GRPCRoutes."""
    k = get_client()
    if not k.has_api_group(GROUP):
        return (
            f"Gateway API (`{GROUP}`) is not registered on this cluster.\n\n"
            "Install a Gateway API implementation (CRDs) to use this tool."
        )

    ver = _preferred_version(k.api_client, GROUP)
    errors: list[str] = []

    lines: list[str] = [
        f"## Gateway API (`{GROUP}` / `{ver}`)",
        "",
    ]
    if namespace:
        lines.append(f"**Scope:** namespace `{namespace}`")
    else:
        lines.append("**Scope:** all namespaces (cluster-scoped Gateways + namespaced routes)")
    lines.append("")

    for plural, title in (
        ("gateways", "Gateways"),
        ("httproutes", "HTTPRoutes"),
        ("grpcroutes", "GRPCRoutes"),
    ):
        items, err = _list_custom(k, ver, plural, namespace)
        if err:
            # try v1beta1 if preferred failed for this resource
            alt_err = err
            for fallback in ("v1beta1", "v1alpha2"):
                if fallback == ver:
                    continue
                items, err2 = _list_custom(k, fallback, plural, namespace)
                if not err2:
                    lines.append(f"*(using API version `{fallback}` for {plural})*")
                    err = None
                    break
                alt_err = err2
            if err:
                errors.append(f"{plural}: {alt_err}")
                lines.append(f"### {title}\n\n*Could not list: {alt_err}*")
                continue

        if not items:
            lines.append(f"### {title}\n\n*No resources found.*")
            continue

        rows = []
        for obj in items:
            meta = obj.get("metadata", {})
            ns = meta.get("namespace", "—")
            nm = meta.get("name", "?")
            spec = obj.get("spec", {}) or {}
            summary = "—"
            if plural == "gateways":
                gcls = spec.get("gatewayClassName", "—")
                listeners = spec.get("listeners") or []
                summary = f"class={gcls}, listeners={len(listeners)}"
            elif plural in ("httproutes", "grpcroutes"):
                parents = spec.get("parentRefs") or []
                hosts = spec.get("hostnames") or []
                summary = f"parents={len(parents)}, hostnames={len(hosts)}"
            rows.append([ns, nm, summary])

        rows.sort(key=lambda r: (r[0], r[1]))
        lines.append(f"### {title}\n")
        lines.append(format_table(["NAMESPACE", "NAME", "SUMMARY"], rows))
        lines.append("")

    if errors:
        lines.append("\n*Some resources could not be listed; check Gateway API version support.*")

    return "\n".join(lines).strip()
