"""Resource listing tools: pods, deployments, services, ingresses, and generic resources."""

from __future__ import annotations

import json
from typing import Optional

from kubecraft_mcp.k8s.client import get_client
from kubecraft_mcp.k8s.formatters import (
    age,
    container_images,
    format_table,
    pod_restarts,
    pod_status_str,
    truncate,
)


def list_pods(namespace: str = "default", label_selector: Optional[str] = None) -> str:
    """List pods in a namespace with status, restarts, age, and images."""
    k = get_client()
    kwargs: dict = {"namespace": namespace}
    if label_selector:
        kwargs["label_selector"] = label_selector

    pods = k.core_v1.list_namespaced_pod(**kwargs)

    rows = []
    for pod in pods.items:
        total = len(pod.spec.containers) if pod.spec and pod.spec.containers else 0
        ready = 0
        if pod.status and pod.status.container_statuses:
            ready = sum(1 for cs in pod.status.container_statuses if cs.ready)

        rows.append([
            pod.metadata.name,
            f"{ready}/{total}",
            pod_status_str(pod),
            pod_restarts(pod),
            age(pod.metadata.creation_timestamp),
            truncate(container_images(pod), 60),
        ])

    header = f"Pods in namespace '{namespace}'"
    if label_selector:
        header += f" (selector: {label_selector})"
    table = format_table(["NAME", "READY", "STATUS", "RESTARTS", "AGE", "IMAGES"], rows)
    return f"{header}\n{table}" if rows else f"{header}\nNo pods found."


def list_deployments(namespace: str = "default") -> str:
    """List deployments with replica counts, strategy, and conditions."""
    k = get_client()
    deps = k.apps_v1.list_namespaced_deployment(namespace=namespace)

    rows = []
    for dep in deps.items:
        name = dep.metadata.name
        desired = dep.spec.replicas if dep.spec.replicas is not None else 0
        ready = dep.status.ready_replicas or 0
        updated = dep.status.updated_replicas or 0
        available = dep.status.available_replicas or 0
        strategy = dep.spec.strategy.type if dep.spec.strategy else "RollingUpdate"
        dep_age = age(dep.metadata.creation_timestamp)
        rows.append([name, f"{ready}/{desired}", updated, available, strategy, dep_age])

    table = format_table(["NAME", "READY", "UP-TO-DATE", "AVAILABLE", "STRATEGY", "AGE"], rows)
    return f"Deployments in namespace '{namespace}'\n{table}" if rows else f"No deployments in '{namespace}'."


def list_services(namespace: str = "default") -> str:
    """List services with type, cluster IP, ports, and selector."""
    k = get_client()
    svcs = k.core_v1.list_namespaced_service(namespace=namespace)

    rows = []
    for svc in svcs.items:
        name = svc.metadata.name
        svc_type = svc.spec.type or "ClusterIP"
        cluster_ip = svc.spec.cluster_ip or "-"
        ports = ", ".join(
            f"{p.port}/{p.protocol}" + (f"→{p.target_port}" if p.target_port else "")
            for p in (svc.spec.ports or [])
        )
        selector = svc.spec.selector or {}
        sel_str = ", ".join(f"{k_}={v}" for k_, v in selector.items()) if selector else "-"
        svc_age = age(svc.metadata.creation_timestamp)
        rows.append([name, svc_type, cluster_ip, ports or "-", truncate(sel_str, 40), svc_age])

    table = format_table(["NAME", "TYPE", "CLUSTER-IP", "PORTS", "SELECTOR", "AGE"], rows)
    return f"Services in namespace '{namespace}'\n{table}" if rows else f"No services in '{namespace}'."


def list_ingresses(namespace: str = "default") -> str:
    """List ingress resources with hosts, paths, and TLS configuration."""
    k = get_client()
    ingresses = k.networking_v1.list_namespaced_ingress(namespace=namespace)

    rows = []
    for ing in ingresses.items:
        name = ing.metadata.name
        ing_class = (ing.spec.ingress_class_name or "-") if ing.spec else "-"
        hosts = []
        paths = []
        if ing.spec and ing.spec.rules:
            for rule in ing.spec.rules:
                hosts.append(rule.host or "*")
                if rule.http and rule.http.paths:
                    for p in rule.http.paths:
                        paths.append(p.path or "/")

        tls_hosts = []
        if ing.spec and ing.spec.tls:
            for tls in ing.spec.tls:
                tls_hosts.extend(tls.hosts or [])

        rows.append([
            name,
            ing_class,
            truncate(", ".join(hosts) or "-", 40),
            truncate(", ".join(paths) or "-", 30),
            "Yes" if tls_hosts else "No",
            age(ing.metadata.creation_timestamp),
        ])

    table = format_table(["NAME", "CLASS", "HOSTS", "PATHS", "TLS", "AGE"], rows)
    return f"Ingresses in namespace '{namespace}'\n{table}" if rows else f"No ingresses in '{namespace}'."


def list_resources(
    kind: str,
    namespace: Optional[str] = None,
    api_version: str = "v1",
) -> str:
    """Generic resource lister — fetches any K8s resource by kind and API version.

    Works for core resources (v1) and extended API groups (apps/v1, batch/v1, etc.).
    """
    k = get_client()

    if "/" in api_version:
        group, version = api_version.rsplit("/", 1)
    else:
        group, version = "", api_version

    plural = _pluralize(kind)

    try:
        if group:
            if namespace:
                result = k.custom_objects.list_namespaced_custom_object(
                    group=group, version=version, namespace=namespace, plural=plural,
                )
            else:
                result = k.custom_objects.list_cluster_custom_object(
                    group=group, version=version, plural=plural,
                )
        else:
            if namespace:
                result = k.custom_objects.list_namespaced_custom_object(
                    group="", version=version, namespace=namespace, plural=plural,
                )
            else:
                result = k.custom_objects.list_cluster_custom_object(
                    group="", version=version, plural=plural,
                )

        items = result.get("items", [])
        if not items:
            scope = f"namespace '{namespace}'" if namespace else "cluster"
            return f"No {kind} resources found in {scope}."

        rows = []
        for item in items:
            meta = item.get("metadata", {})
            rows.append([
                meta.get("name", "?"),
                meta.get("namespace", "-"),
                age(meta.get("creationTimestamp")),
            ])

        table = format_table(["NAME", "NAMESPACE", "AGE"], rows)
        scope = f"namespace '{namespace}'" if namespace else "cluster-wide"
        return f"{kind} ({api_version}) in {scope}\n{table}"

    except Exception as exc:
        return f"Error listing {kind} ({api_version}): {exc}"


def list_hpas(namespace: str = "default") -> str:
    """List HorizontalPodAutoscalers with target, min/max/current replicas, and metrics."""
    k = get_client()
    try:
        hpas = k.autoscaling_v2.list_namespaced_horizontal_pod_autoscaler(namespace=namespace).items
    except Exception as exc:
        return f"Error listing HPAs: {exc}"

    if not hpas:
        return f"No HorizontalPodAutoscalers in namespace '{namespace}'."

    rows = []
    for hpa in hpas:
        name = hpa.metadata.name
        ref = hpa.spec.scale_target_ref
        target = f"{ref.kind}/{ref.name}" if ref else "?"
        min_r = hpa.spec.min_replicas or 1
        max_r = hpa.spec.max_replicas or "?"
        current = hpa.status.current_replicas if hpa.status else "?"

        metrics_parts = []
        for m in (hpa.spec.metrics or []):
            if m.type == "Resource" and m.resource:
                mname = m.resource.name
                if m.resource.target and m.resource.target.average_utilization:
                    metrics_parts.append(f"{mname}@{m.resource.target.average_utilization}%")
                else:
                    metrics_parts.append(mname)
            elif m.type == "Pods" and m.pods:
                metrics_parts.append(f"pods:{m.pods.metric.name}")
            elif m.type == "Object" and m.object:
                metrics_parts.append(f"obj:{m.object.metric.name}")
            elif m.type == "External" and m.external:
                metrics_parts.append(f"ext:{m.external.metric.name}")
        metrics_str = ", ".join(metrics_parts) if metrics_parts else "-"

        current_metrics = []
        for cm in (hpa.status.current_metrics or []) if hpa.status else []:
            if cm.type == "Resource" and cm.resource:
                if cm.resource.current and cm.resource.current.average_utilization is not None:
                    current_metrics.append(f"{cm.resource.name}:{cm.resource.current.average_utilization}%")
        current_str = ", ".join(current_metrics) if current_metrics else "-"

        rows.append([
            name, target, str(min_r), str(max_r), str(current),
            truncate(metrics_str, 30), truncate(current_str, 20),
            age(hpa.metadata.creation_timestamp),
        ])

    table = format_table(
        ["NAME", "TARGET", "MIN", "MAX", "CURRENT", "METRICS", "ACTUAL", "AGE"],
        rows,
    )
    return f"HPAs in namespace '{namespace}'\n{table}"


def list_resource_quotas(namespace: str = "default") -> str:
    """List ResourceQuotas and LimitRanges showing used vs hard limits."""
    k = get_client()
    lines: list[str] = []

    try:
        quotas = k.core_v1.list_namespaced_resource_quota(namespace=namespace).items
    except Exception as exc:
        return f"Error listing ResourceQuotas: {exc}"

    if quotas:
        lines.append(f"## ResourceQuotas in '{namespace}'\n")
        for q in quotas:
            lines.append(f"**{q.metadata.name}**")
            hard = q.status.hard or q.spec.hard or {}
            used = q.status.used or {}
            rows = []
            for resource_name in sorted(hard.keys()):
                hard_val = hard.get(resource_name, "-")
                used_val = used.get(resource_name, "0")
                rows.append([resource_name, str(used_val), str(hard_val)])
            if rows:
                lines.append(format_table(["RESOURCE", "USED", "HARD LIMIT"], rows))
            lines.append("")
    else:
        lines.append(f"No ResourceQuotas in namespace '{namespace}'.\n")

    try:
        limits = k.core_v1.list_namespaced_limit_range(namespace=namespace).items
    except Exception as exc:
        lines.append(f"Error listing LimitRanges: {exc}")
        return "\n".join(lines)

    if limits:
        lines.append(f"## LimitRanges in '{namespace}'\n")
        for lr in limits:
            lines.append(f"**{lr.metadata.name}**")
            for item in (lr.spec.limits or []):
                lr_type = item.type or "?"
                rows = []
                for res in sorted(set(
                    list((item.default or {}).keys()) +
                    list((item.default_request or {}).keys()) +
                    list((item.min or {}).keys()) +
                    list((item.max or {}).keys())
                )):
                    rows.append([
                        f"{lr_type}/{res}",
                        str((item.min or {}).get(res, "-")),
                        str((item.max or {}).get(res, "-")),
                        str((item.default or {}).get(res, "-")),
                        str((item.default_request or {}).get(res, "-")),
                    ])
                if rows:
                    lines.append(format_table(["TYPE/RESOURCE", "MIN", "MAX", "DEFAULT", "DEFAULT REQ"], rows))
            lines.append("")
    else:
        lines.append(f"No LimitRanges in namespace '{namespace}'.")

    return "\n".join(lines)


_KNOWN_PLURALS: dict[str, str] = {
    "ingress": "ingresses",
    "endpoints": "endpoints",
    "networkpolicy": "networkpolicies",
    "podsecuritypolicy": "podsecuritypolicies",
    "resourcequota": "resourcequotas",
    "limitrange": "limitranges",
    "storageclass": "storageclasses",
    "ingressclass": "ingressclasses",
    "runtimeclass": "runtimeclasses",
    "priorityclass": "priorityclasses",
    "lease": "leases",
}


def _pluralize(kind: str) -> str:
    """Pluralise a Kubernetes resource kind for API paths."""
    lower = kind.lower()
    if lower in _KNOWN_PLURALS:
        return _KNOWN_PLURALS[lower]
    if lower.endswith("ss") or lower.endswith("ch") or lower.endswith("sh") or lower.endswith("x"):
        return lower + "es"
    if lower.endswith("s"):
        return lower
    if lower.endswith("y") and lower[-2:] not in ("ay", "ey", "oy", "uy"):
        return lower[:-1] + "ies"
    return lower + "s"
