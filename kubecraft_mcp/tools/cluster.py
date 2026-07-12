"""Cluster-level discovery tools: cluster info, namespaces, nodes."""

from __future__ import annotations

from kubecraft_mcp.k8s.client import get_client
from kubecraft_mcp.k8s.formatters import age, format_cpu, format_memory, format_table
from kubecraft_mcp.k8s.gpu_utils import format_gpu_compact, node_gpu_allocatable


def get_cluster_info() -> str:
    """Return cluster version, node count, API server URL, and overall health status."""
    k = get_client()
    version = k.version_api.get_code()
    nodes = k.core_v1.list_node()
    node_count = len(nodes.items)

    ready_nodes = 0
    for node in nodes.items:
        for cond in node.status.conditions or []:
            if cond.type == "Ready" and cond.status == "True":
                ready_nodes += 1

    health = "Healthy" if ready_nodes == node_count else f"Degraded ({ready_nodes}/{node_count} nodes ready)"

    server_url = k.api_client.configuration.host or "<unknown>"

    contexts = k.list_contexts()
    active_ctx = next((c["name"] for c in contexts if c.get("active")), "<unknown>")

    lines = [
        f"Cluster Version : {version.git_version}",
        f"Platform        : {version.platform}",
        f"API Server      : {server_url}",
        f"Context         : {active_ctx}",
        f"Nodes           : {node_count} ({ready_nodes} ready)",
        f"Health          : {health}",
    ]
    return "\n".join(lines)


def list_namespaces() -> str:
    """List all namespaces with phase and age."""
    k = get_client()
    ns_list = k.core_v1.list_namespace()

    rows = []
    for ns in ns_list.items:
        name = ns.metadata.name
        phase = ns.status.phase if ns.status else "Unknown"
        labels = ", ".join(f"{k_}={v}" for k_, v in sorted((ns.metadata.labels or {}).items()))
        ns_age = age(ns.metadata.creation_timestamp)
        rows.append([name, phase, ns_age, labels or "-"])

    return format_table(["NAME", "STATUS", "AGE", "LABELS"], rows)


def list_nodes() -> str:
    """List cluster nodes with roles, status, capacity, and allocatable resources."""
    k = get_client()
    nodes = k.core_v1.list_node()

    rows = []
    for node in nodes.items:
        name = node.metadata.name
        labels = node.metadata.labels or {}
        roles = []
        for key in labels:
            if key.startswith("node-role.kubernetes.io/"):
                roles.append(key.split("/")[1])
        role_str = ", ".join(roles) if roles else "worker"

        status = "NotReady"
        for cond in node.status.conditions or []:
            if cond.type == "Ready":
                status = "Ready" if cond.status == "True" else "NotReady"

        cap = node.status.capacity or {}
        alloc = node.status.allocatable or {}
        gpu_alloc = node_gpu_allocatable(node)

        rows.append([
            name,
            role_str,
            status,
            age(node.metadata.creation_timestamp),
            format_cpu(cap.get("cpu")),
            format_memory(cap.get("memory")),
            format_cpu(alloc.get("cpu")),
            format_memory(alloc.get("memory")),
            format_gpu_compact(gpu_alloc, max_len=36),
        ])

    return format_table(
        ["NAME", "ROLES", "STATUS", "AGE", "CPU(cap)", "MEM(cap)", "CPU(alloc)", "MEM(alloc)", "GPU(alloc)"],
        rows,
    )


# Condition types where status "True" means a problem (pressure / unavailable).
_PRESSURE_TYPES = frozenset({
    "MemoryPressure", "DiskPressure", "PIDPressure", "NetworkUnavailable",
})


def _condition_hint(cond_type: str, status: str) -> str:
    """Return a short remediation hint when a node condition is unhealthy."""
    if cond_type == "Ready":
        if status == "True":
            return ""
        return (
            "kubelet not reporting ready — check kubelet logs, container runtime, "
            "and network to API server / node."
        )
    if cond_type in _PRESSURE_TYPES:
        if status != "True":
            return ""
        if cond_type == "MemoryPressure":
            return "Node low on memory — evict or reschedule pods; add memory or nodes."
        if cond_type == "DiskPressure":
            return "Disk or image FS pressure — clean images/logs; expand disk or evict pods."
        if cond_type == "PIDPressure":
            return "Too many processes — investigate runaway workloads; raise pid limits if appropriate."
        if cond_type == "NetworkUnavailable":
            return "Node network plugin issue — check CNI pods and node network routes."
    return ""


def get_node_health() -> str:
    """Structured node conditions with unhealthy-first ordering and short remediation hints."""
    k = get_client()
    nodes = k.core_v1.list_node()

    rows_ok: list[list[str]] = []
    rows_bad: list[list[str]] = []
    for node in nodes.items:
        name = node.metadata.name
        cond_map: dict[str, tuple[str, str]] = {}
        for cond in node.status.conditions or []:
            cond_map[cond.type] = (cond.status or "Unknown", cond.message or "")

        ready = cond_map.get("Ready", ("Unknown", ""))[0]
        mem = cond_map.get("MemoryPressure", ("Unknown", ""))[0]
        disk = cond_map.get("DiskPressure", ("Unknown", ""))[0]
        pid = cond_map.get("PIDPressure", ("Unknown", ""))[0]
        net = cond_map.get("NetworkUnavailable", ("Unknown", ""))[0]

        unhealthy = False
        if ready != "True":
            unhealthy = True
        for t in _PRESSURE_TYPES:
            st = cond_map.get(t, ("Unknown", ""))[0]
            if st == "True":
                unhealthy = True

        hints: list[str] = []
        for ct in ("Ready", "MemoryPressure", "DiskPressure", "PIDPressure", "NetworkUnavailable"):
            st = cond_map.get(ct, ("Unknown", ""))[0]
            h = _condition_hint(ct, st)
            if h:
                hints.append(h)

        row = [
            name,
            ready,
            mem,
            disk,
            pid,
            net,
            "; ".join(hints) if hints else "—",
        ]
        if unhealthy:
            rows_bad.append(row)
        else:
            rows_ok.append(row)

    rows_bad.sort(key=lambda r: r[0])
    rows_ok.sort(key=lambda r: r[0])
    all_rows = rows_bad + rows_ok

    table = format_table(
        ["NODE", "Ready", "MemPr", "DiskPr", "PIDPr", "NetUnavail", "HINTS (if unhealthy)"],
        all_rows,
    )
    summary = (
        f"**Summary:** {len(rows_bad)} node(s) with not-ready or pressure conditions, "
        f"{len(rows_ok)} healthy.\n\n"
        "Unhealthy nodes are listed first. For pressure types, **True** means the condition is active (bad)."
    )
    return summary + "\n\n" + table
