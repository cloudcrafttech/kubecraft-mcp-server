"""Diagnostic tools: pod logs, resource description, events, usage, and pod diagnosis."""

from __future__ import annotations

import json
from typing import Optional

import yaml
from kubernetes.client.rest import ApiException

from kubecraft_mcp.k8s.client import get_client
from kubecraft_mcp.k8s.formatters import age, format_cpu, format_memory, format_table


def get_pod_logs(
    name: str,
    namespace: str = "default",
    container: Optional[str] = None,
    tail_lines: int = 100,
    previous: bool = False,
) -> str:
    """Fetch logs for a specific pod/container."""
    k = get_client()
    try:
        kwargs: dict = {
            "name": name,
            "namespace": namespace,
            "tail_lines": tail_lines,
            "previous": previous,
        }
        if container:
            kwargs["container"] = container

        logs = k.core_v1.read_namespaced_pod_log(**kwargs)
        if not logs:
            return f"No logs available for pod/{name} in {namespace}."
        header = f"Logs for pod/{name}"
        if container:
            header += f" (container: {container})"
        header += f" in {namespace} (last {tail_lines} lines)"
        if previous:
            header += " [previous instance]"
        return f"{header}\n{'─' * 60}\n{logs}"
    except ApiException as exc:
        if exc.status == 404:
            return f"Pod '{name}' not found in namespace '{namespace}'."
        return f"Error fetching logs: {exc.reason}"


def describe_resource(
    kind: str,
    name: str,
    namespace: Optional[str] = None,
    output: str = "yaml",
) -> str:
    """Return the full spec of a Kubernetes resource as YAML or JSON."""
    k = get_client()

    resource_getters = {
        "pod": lambda: k.core_v1.read_namespaced_pod(name, namespace or "default"),
        "service": lambda: k.core_v1.read_namespaced_service(name, namespace or "default"),
        "deployment": lambda: k.apps_v1.read_namespaced_deployment(name, namespace or "default"),
        "replicaset": lambda: k.apps_v1.read_namespaced_replica_set(name, namespace or "default"),
        "statefulset": lambda: k.apps_v1.read_namespaced_stateful_set(name, namespace or "default"),
        "daemonset": lambda: k.apps_v1.read_namespaced_daemon_set(name, namespace or "default"),
        "configmap": lambda: k.core_v1.read_namespaced_config_map(name, namespace or "default"),
        "secret": lambda: k.core_v1.read_namespaced_secret(name, namespace or "default"),
        "ingress": lambda: k.networking_v1.read_namespaced_ingress(name, namespace or "default"),
        "namespace": lambda: k.core_v1.read_namespace(name),
        "node": lambda: k.core_v1.read_node(name),
        "persistentvolumeclaim": lambda: k.core_v1.read_namespaced_persistent_volume_claim(
            name, namespace or "default"
        ),
    }

    kind_lower = kind.lower()
    getter = resource_getters.get(kind_lower)
    if not getter:
        return (
            f"Unsupported kind '{kind}'. Supported: {', '.join(sorted(resource_getters.keys()))}"
        )

    try:
        resource = getter()
        raw = k.api_client.sanitize_for_serialization(resource)
        if output.lower() == "json":
            return json.dumps(raw, indent=2, default=str)
        return yaml.dump(raw, default_flow_style=False, sort_keys=False)
    except ApiException as exc:
        if exc.status == 404:
            scope = f"namespace '{namespace}'" if namespace else "cluster"
            return f"{kind}/{name} not found in {scope}."
        return f"Error describing {kind}/{name}: {exc.reason}"


def get_events(
    namespace: Optional[str] = None,
    resource_name: Optional[str] = None,
    event_type: Optional[str] = None,
    limit: int = 50,
) -> str:
    """Fetch recent Kubernetes events, optionally filtered by namespace, resource, or type."""
    k = get_client()

    if namespace:
        events = k.core_v1.list_namespaced_event(namespace=namespace)
    else:
        events = k.core_v1.list_event_for_all_namespaces()

    items = events.items or []

    if resource_name:
        items = [
            e for e in items
            if e.involved_object and e.involved_object.name and resource_name in e.involved_object.name
        ]

    if event_type:
        items = [e for e in items if e.type and e.type.lower() == event_type.lower()]

    items.sort(key=lambda e: e.last_timestamp or e.event_time or e.metadata.creation_timestamp or "", reverse=True)
    items = items[:limit]

    if not items:
        scope = f"namespace '{namespace}'" if namespace else "all namespaces"
        return f"No events found in {scope}."

    rows = []
    for ev in items:
        ts = ev.last_timestamp or ev.event_time or ev.metadata.creation_timestamp
        involved = ""
        if ev.involved_object:
            involved = f"{ev.involved_object.kind}/{ev.involved_object.name}"
        rows.append([
            age(ts),
            ev.type or "-",
            ev.reason or "-",
            involved,
            (ev.message or "")[:100],
        ])

    return format_table(["AGE", "TYPE", "REASON", "OBJECT", "MESSAGE"], rows)


def get_resource_usage(namespace: str = "default") -> str:
    """Fetch CPU/memory usage for pods via the metrics.k8s.io API (requires metrics-server)."""
    k = get_client()

    if not k.metrics_available():
        return "Metrics API (metrics.k8s.io) is not available on this cluster. Install metrics-server to enable."

    try:
        result = k.custom_objects.list_namespaced_custom_object(
            group="metrics.k8s.io",
            version="v1beta1",
            namespace=namespace,
            plural="pods",
        )
    except Exception as exc:
        return f"Error fetching metrics: {exc}"

    items = result.get("items", [])
    if not items:
        return f"No pod metrics found in namespace '{namespace}'."

    rows = []
    for pod_metrics in items:
        pod_name = pod_metrics["metadata"]["name"]
        for container in pod_metrics.get("containers", []):
            rows.append([
                pod_name,
                container["name"],
                format_cpu(container["usage"].get("cpu", "")),
                format_memory(container["usage"].get("memory", "")),
            ])

    return format_table(["POD", "CONTAINER", "CPU", "MEMORY"], rows)


def diagnose_pod(name: str, namespace: str = "default") -> str:
    """Comprehensive pod diagnosis: status, conditions, events, and recent logs."""
    k = get_client()
    sections: list[str] = []

    try:
        pod = k.core_v1.read_namespaced_pod(name, namespace)
    except ApiException as exc:
        if exc.status == 404:
            return f"Pod '{name}' not found in namespace '{namespace}'."
        return f"Error reading pod: {exc.reason}"

    sections.append(f"## Pod: {name} (namespace: {namespace})")

    phase = pod.status.phase if pod.status else "Unknown"
    sections.append(f"**Phase:** {phase}")
    sections.append(f"**Node:** {pod.spec.node_name or 'unscheduled'}")
    sections.append(f"**Age:** {age(pod.metadata.creation_timestamp)}")

    if pod.status and pod.status.conditions:
        cond_rows = []
        for cond in pod.status.conditions:
            cond_rows.append([cond.type, cond.status, cond.reason or "-", (cond.message or "")[:80]])
        sections.append("\n**Conditions:**")
        sections.append(format_table(["TYPE", "STATUS", "REASON", "MESSAGE"], cond_rows))

    if pod.status and pod.status.container_statuses:
        sections.append("\n**Container Statuses:**")
        for cs in pod.status.container_statuses:
            state_info = "Running"
            if cs.state:
                if cs.state.waiting:
                    state_info = f"Waiting: {cs.state.waiting.reason or '?'}"
                    if cs.state.waiting.message:
                        state_info += f" — {cs.state.waiting.message[:100]}"
                elif cs.state.terminated:
                    state_info = f"Terminated: {cs.state.terminated.reason or '?'} (exit {cs.state.terminated.exit_code})"
            sections.append(
                f"  - **{cs.name}**: {state_info} | ready={cs.ready} | restarts={cs.restart_count}"
            )

    events_text = get_events(namespace=namespace, resource_name=name, limit=10)
    sections.append(f"\n**Recent Events:**\n{events_text}")

    try:
        logs = k.core_v1.read_namespaced_pod_log(name, namespace, tail_lines=30)
        if logs:
            sections.append(f"\n**Recent Logs (last 30 lines):**\n```\n{logs}\n```")
        else:
            sections.append("\n**Recent Logs:** (empty)")
    except Exception:
        sections.append("\n**Recent Logs:** (unavailable)")

    return "\n".join(sections)
