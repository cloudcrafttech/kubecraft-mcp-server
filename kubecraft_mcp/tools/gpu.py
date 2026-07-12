"""GPU visibility: workloads, cluster readiness, allocation diagrams, Prometheus metrics, nvidia-smi."""

from __future__ import annotations

import json
import logging
import time
from collections import defaultdict
from typing import Optional

from kubecraft_mcp.k8s import gpu_utils
from kubecraft_mcp.k8s.client import get_client
from kubecraft_mcp.k8s import metrics_backend
from kubecraft_mcp.k8s.formatters import age, format_table
from kubecraft_mcp.k8s.gpu_utils import (
    aggregate_used_by_node,
    format_gpu_compact,
    gpu_allocation_mermaid,
    pod_gpu_limits,
    pod_gpu_requests,
)

logger = logging.getLogger("kubecraft.gpu")


def _prom_url() -> str:
    return metrics_backend.get_prometheus_base_url()


def _prom_query(query: str) -> dict | str:
    if not metrics_backend.prometheus_configured():
        return "not_configured"
    raw = metrics_backend.prometheus_instant_query(query)
    if isinstance(raw, str) and raw.startswith("error:"):
        logger.warning("Prometheus query failed: %s", raw)
    return raw


def list_gpu_workloads(namespace: Optional[str] = None) -> str:
    """List pods that request GPU resources (requests/limits), with node and phase."""
    k = get_client()
    if namespace:
        pods = k.core_v1.list_namespaced_pod(namespace=namespace).items
        scope = f"namespace '{namespace}'"
    else:
        pods = k.core_v1.list_pod_for_all_namespaces().items
        scope = "all namespaces"

    rows = []
    for pod in pods:
        req = pod_gpu_requests(pod)
        lim = pod_gpu_limits(pod)
        if not req and not lim:
            continue
        ns = pod.metadata.namespace or ""
        name = pod.metadata.name or ""
        node = pod.spec.node_name if pod.spec else ""
        phase = pod.status.phase if pod.status else "?"
        rows.append([
            ns,
            name,
            node or "pending",
            phase,
            format_gpu_compact(req, 56),
            format_gpu_compact(lim, 36),
            age(pod.metadata.creation_timestamp),
        ])

    if not rows:
        return f"No pods with GPU resources found in {scope}."

    header = f"GPU workloads ({scope})\n"
    return header + format_table(
        ["NAMESPACE", "NAME", "NODE", "PHASE", "REQUESTS", "LIMITS", "AGE"],
        rows,
    )


def gpu_cluster_readiness() -> str:
    """Heuristic detection of GPU device plugins, operators, and related CRDs."""
    k = get_client()
    lines = ["## GPU cluster readiness (heuristic)", ""]

    hints: list[tuple[str, str]] = []

    try:
        dss = k.apps_v1.list_daemon_set_for_all_namespaces().items
        for ds in dss:
            n = (ds.metadata.name or "").lower()
            ns = ds.metadata.namespace or ""
            if any(x in n for x in ("nvidia-device-plugin", "gpu-device-plugin", "amd-gpu", "gpu-operator", "habana", "intel-gpu")):
                desired = ds.status.desired_number_scheduled or 0
                ready = ds.status.number_ready or 0
                hints.append((f"DaemonSet {ns}/{ds.metadata.name}", f"{ready}/{desired} ready"))
    except Exception as exc:
        hints.append(("DaemonSets", f"list error: {exc}"))

    try:
        deps = k.apps_v1.list_deployment_for_all_namespaces().items
        for d in deps:
            n = (d.metadata.name or "").lower()
            ns = d.metadata.namespace or ""
            if "gpu-operator" in n or n == "gpu-operator":
                avail = d.status.available_replicas or 0
                desired = d.spec.replicas or 0
                hints.append((f"Deployment {ns}/{d.metadata.name}", f"{avail}/{desired} available"))
    except Exception as exc:
        hints.append(("Deployments", f"list error: {exc}"))

    try:
        from kubernetes.client import ApiextensionsV1Api

        crd_api = ApiextensionsV1Api(k.api_client)
        crd_list = crd_api.list_custom_resource_definition()
        interesting = []
        for item in crd_list.items or []:
            name = item.metadata.name or ""
            ln = name.lower()
            if "nvidia" in ln or "amd.com/gpu" in ln or "gpu-operator" in ln or "habana" in ln:
                interesting.append(name)
            elif "gpu" in ln and ("intel" in ln or "device" in ln):
                interesting.append(name)
        interesting = sorted(set(interesting))[:25]
        if interesting:
            lines.append("### CRDs (sample, GPU-related)")
            for crd in interesting:
                lines.append(f"- `{crd}`")
            lines.append("")
    except Exception as exc:
        lines.append(f"*Could not list CRDs: {exc}*\n")

    if hints:
        lines.append("### Workload hints")
        for title, detail in sorted(hints)[:40]:
            lines.append(f"- **{title}**: {detail}")
    else:
        lines.append("No obvious GPU device-plugin or gpu-operator workloads matched heuristics.")
        lines.append("If GPUs are installed, ensure NVIDIA/AMD/Intel device plugins or GPU Operator are deployed.")

    lines.append("")
    lines.append("### Nodes")
    lines.append("Use `list_nodes` — the **GPU(alloc)** column shows extended resources (e.g. `nvidia.com/gpu`).")
    return "\n".join(lines)






def collect_gpu_metrics_png_data() -> tuple[str, list[tuple[str, float]]] | None:
    """If Prometheus is configured, run DCGM utilization query and return chart data."""
    if not metrics_backend.prometheus_configured():
        return None
    raw = _prom_query("DCGM_FI_DEV_GPU_UTIL")
    if not isinstance(raw, dict) or raw.get("status") != "success":
        return None
    res = raw.get("data", {}).get("result", [])
    if not res:
        return None
    pairs: list[tuple[str, float]] = []
    for s in res[:32]:
        m = s.get("metric", {})
        host = m.get("Hostname") or m.get("kubernetes_node") or m.get("node") or ""
        gpu = m.get("gpu") or m.get("UUID") or ""
        label = f"{host} {gpu}".strip() or str(m)[:50]
        try:
            val = float(s.get("value", [0, "0"])[1])
        except (TypeError, ValueError):
            val = 0.0
        pairs.append((label, val))
    return ("GPU utilization % (DCGM_FI_DEV_GPU_UTIL)", pairs)


def get_gpu_promql_reference() -> str:
    """Curated PromQL examples for NVIDIA DCGM and GPU-related kube metrics (no live query)."""
    return """## GPU metrics — PromQL reference (NVIDIA DCGM / common exporters)

Use `prometheus_query` with **KUBECRAFT_PROMETHEUS_URL** for live results. Examples assume DCGM exporter and typical label names; your cluster may differ.

### DCGM (device metrics)
- **GPU utilization % (per device)**  
  `DCGM_FI_DEV_GPU_UTIL`
- **Memory used (MiB)**  
  `DCGM_FI_DEV_FB_USED`
- **SM clock MHz**  
  `DCGM_FI_DEV_SM_CLOCK`
- **Power usage (W)**  
  `DCGM_FI_DEV_POWER_USAGE`
- **XID errors**  
  `DCGM_FI_DEV_XID_ERRORS`

### Aggregate / top-N
- **Average utilization by node (example)**  
  `avg by (Hostname) (DCGM_FI_DEV_GPU_UTIL)`
- **Max power**  
  `max(DCGM_FI_DEV_POWER_USAGE)`

### Kubernetes / kube-state-metrics
- **Allocatable GPUs on node**  
  `kube_node_status_allocatable{resource="nvidia_com_gpu"}`
- **GPU requests in pods (if exposed)**  
  Often via `kube_pod_*` + resource labels — check your kube-state-metrics version.

### cAdvisor-style (if present)
- `container_accelerator_duty_cycle`
- `container_accelerator_memory_used_bytes`

### Range / sparkline
- Use tool **`render_gpu_sparkline`** or `prometheus_query` with `query_type=range` for time series.

### Troubleshooting
- If instant queries return empty series, open Prometheus UI → Status → Targets and confirm DCGM exporter is scraped.
- Rename rules: some installs prefix metrics (e.g. `nvidia_dcgm_exporter_*`); use `prometheus_query` with a metadata search via `count by (__name__) ({__name__=~".+[Gg][Pp][Uu].+"})` only on admin-friendly Prometheus setups.

---
_KubeCraft does not store Prometheus credentials in cluster objects; use environment variables only._
"""


def collect_gpu_sparkline_series(
    query: Optional[str] = None,
    duration_seconds: int = 3600,
    step: str = "15s",
) -> tuple[str, list[tuple[float, float]]] | None:
    """First series from query_range for sparkline PNG; points (unix_ts, value)."""
    if not metrics_backend.prometheus_configured():
        return None
    q = (query or "DCGM_FI_DEV_GPU_UTIL").strip()
    err = metrics_backend.validate_promql(q)
    if err:
        return None
    end = int(time.time())
    start = end - max(60, min(duration_seconds, 86400))
    raw = metrics_backend.prometheus_get(
        "/api/v1/query_range",
        {"query": q, "start": str(start), "end": str(end), "step": step},
    )
    if raw == "not_configured" or not isinstance(raw, dict) or raw.get("status") != "success":
        return None
    res = raw.get("data", {}).get("result", [])
    if not res:
        return None
    series = res[0]
    values = series.get("values") or []
    if len(values) < 2:
        return None
    points: list[tuple[float, float]] = []
    for pair in values:
        if len(pair) < 2:
            continue
        try:
            ts = float(pair[0])
            val = float(pair[1])
            points.append((ts, val))
        except (TypeError, ValueError):
            continue
    if len(points) < 2:
        return None
    metric_bits = series.get("metric", {})
    label = metric_bits.get("Hostname") or metric_bits.get("pod") or metric_bits.get("instance") or "series0"
    title = f"GPU sparkline — {q} @ {label}"
    return title, points


