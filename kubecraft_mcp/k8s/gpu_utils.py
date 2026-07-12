"""Helpers for detecting GPU extended resources on nodes and in pod specs."""

from __future__ import annotations

import re
from collections import defaultdict
from typing import Any, Optional

def is_gpu_resource(name: str) -> bool:
    """Return True if a resource name typically refers to GPUs or NVIDIA MIG slices."""
    if not name:
        return False
    n = name.lower()
    if "nvidia.com" in n:
        return True
    if n in ("amd.com/gpu",) or n.startswith("gpu.intel.com/"):
        return True
    if "habana.ai" in n:
        return True
    if "gpu" in n and "/" in n:
        return True
    return False


def _qty_str(q: Any) -> str:
    if q is None:
        return ""
    s = str(q)
    return s


def gpu_resources_from_dict(res: Optional[dict]) -> dict[str, str]:
    """Extract GPU-related keys from a resource requests/limits dict."""
    if not res:
        return {}
    out: dict[str, str] = {}
    for k, v in res.items():
        if is_gpu_resource(k):
            out[k] = _qty_str(v)
    return out


def node_gpu_allocatable(node: Any) -> dict[str, str]:
    """GPU-class extended resources from node.status.allocatable."""
    alloc = getattr(node.status, "allocatable", None) or {}
    out: dict[str, str] = {}
    for k, v in alloc.items():
        if is_gpu_resource(k):
            out[k] = _qty_str(v)
    return out


def node_gpu_capacity(node: Any) -> dict[str, str]:
    cap = getattr(node.status, "capacity", None) or {}
    out: dict[str, str] = {}
    for k, v in cap.items():
        if is_gpu_resource(k):
            out[k] = _qty_str(v)
    return out


def pod_gpu_requests(pod: Any) -> dict[str, str]:
    """Sum GPU requests across init + regular containers (string quantities)."""
    merged: dict[str, str] = {}
    specs = []
    if pod.spec:
        if pod.spec.init_containers:
            specs.extend(pod.spec.init_containers)
        if pod.spec.containers:
            specs.extend(pod.spec.containers)
    for c in specs:
        res = getattr(c, "resources", None)
        if not res or not res.requests:
            continue
        for k, v in gpu_resources_from_dict(res.requests).items():
            merged[k] = _qty_str(v)
    return merged


def pod_gpu_limits(pod: Any) -> dict[str, str]:
    merged: dict[str, str] = {}
    specs = []
    if pod.spec:
        if pod.spec.init_containers:
            specs.extend(pod.spec.init_containers)
        if pod.spec.containers:
            specs.extend(pod.spec.containers)
    for c in specs:
        res = getattr(c, "resources", None)
        if not res or not res.limits:
            continue
        for k, v in gpu_resources_from_dict(res.limits).items():
            merged[k] = _qty_str(v)
    return merged


def format_gpu_compact(g: dict[str, str], max_len: int = 48) -> str:
    """Short string for table cells, e.g. nvidia.com/gpu:2, mig:1."""
    if not g:
        return "-"
    parts = []
    for k in sorted(g.keys()):
        short = k.split("/")[-1] if "/" in k else k
        if len(short) > 18:
            short = short[:16] + "…"
        parts.append(f"{short}:{g[k]}")
    s = ", ".join(parts)
    if len(s) > max_len:
        return s[: max_len - 1] + "…"
    return s


def try_parse_quantity_numeric(q: str) -> float:
    """Best-effort parse of k8s quantity for summing (e.g. '1', '2', '250m' not GPU)."""
    try:
        return float(q)
    except ValueError:
        return 0.0


def aggregate_used_by_node(pods: list) -> dict[str, dict[str, float]]:
    """node_name -> resource_key -> sum of requests (numeric)."""
    by_node: dict[str, dict[str, float]] = defaultdict(lambda: defaultdict(float))
    for pod in pods:
        if not pod.spec or not pod.spec.node_name:
            continue
        nn = pod.spec.node_name
        req = pod_gpu_requests(pod)
        for k, v in req.items():
            by_node[nn][k] += try_parse_quantity_numeric(v)
    return dict(by_node)


def gpu_allocation_mermaid(
    node_alloc: dict[str, dict[str, str]],
    node_used: dict[str, dict[str, float]],
    pods_by_node: dict[str, list[tuple[str, str, dict[str, str]]]],
) -> str:
    """Build a Mermaid flowchart: cluster -> nodes -> pods with GPU requests."""
    lines = ["flowchart TB", "    classDef nodeStyle fill:#0ea5e9,stroke:#0369a1,color:#fff"]
    lines.append('    classDef podStyle fill:#22c55e,stroke:#15803d,color:#fff')
    lines.append('    classDef warnStyle fill:#f59e0b,stroke:#b45309,color:#fff')

    lines.append('    subgraph cluster["GPU allocation"]')

    all_nodes = sorted(set(node_alloc.keys()) | set(node_used.keys()) | set(pods_by_node.keys()) - {"_unscheduled"})

    for node_name in all_nodes:
        alloc = node_alloc.get(node_name, {})
        safe = re.sub(r"[^a-zA-Z0-9_]", "_", node_name)
        used = node_used.get(node_name, {})
        alloc_s = format_gpu_compact(alloc, 80).replace('"', "'") if alloc else "(no GPU resource keys)"
        used_parts = [f"{k.split('/')[-1]}:{v:.0f}" for k, v in sorted(used.items()) if v]
        used_s = ", ".join(used_parts) if used_parts else "0"
        lines.append(f'        N{safe}["🖥️ {node_name}<br/>alloc: {alloc_s}<br/>requested Σ: {used_s}"]')
        lines.append(f"        class N{safe} nodeStyle")

        for j, (pod_name, ns, preq) in enumerate(pods_by_node.get(node_name, [])[:12]):
            psafe = re.sub(r"[^a-zA-Z0-9_]", "_", f"{ns}_{pod_name}_{j}")[:48]
            pq = format_gpu_compact(preq, 40).replace('"', "'")
            lines.append(f'        P{psafe}("📦 {ns}/{pod_name}<br/>{pq}")')
            lines.append(f"        class P{psafe} podStyle")
            lines.append(f"        N{safe} --> P{psafe}")

    if pods_by_node.get("_unscheduled"):
        lines.append('        UNSCHED["⏳ Pending / unscheduled GPU pods"]')
        lines.append("        class UNSCHED warnStyle")
        for j, (pod_name, ns, preq) in enumerate(pods_by_node["_unscheduled"][:12]):
            psafe = re.sub(r"[^a-zA-Z0-9_]", "_", f"u_{ns}_{pod_name}_{j}")[:48]
            pq = format_gpu_compact(preq, 40).replace('"', "'")
            lines.append(f'        P{psafe}("📦 {ns}/{pod_name}<br/>{pq}")')
            lines.append(f"        class P{psafe} warnStyle")
            lines.append(f"        UNSCHED --> P{psafe}")

    lines.append("    end")
    return "\n".join(lines)
