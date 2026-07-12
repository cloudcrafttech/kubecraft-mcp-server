"""Render Mermaid diagrams to PNG via the mermaid.ink public API.

Returns base64-encoded PNG bytes suitable for MCP ImageContent responses.

When the KUBECRAFT_OUTPUT_DIR environment variable is set, PNGs are also
saved to that directory so hosts that don't render MCP ImageContent inline
(e.g. Claude Desktop) can still access the generated diagrams.

Encoding: JSON state → zlib compress (level 9) → URL-safe base64 → pako: prefix.
"""

from __future__ import annotations

import base64
import json
import logging
import os
import time
import urllib.error
import urllib.request
import webbrowser
import zlib
from pathlib import Path
from typing import Optional

from kubecraft_mcp.k8s.client import get_client
from kubecraft_mcp.k8s.mermaid import (
    app_architecture_diagram,
    cluster_topology_diagram,
    namespace_diagram,
    network_diagram,
)
from kubecraft_mcp.k8s.renderer import render_architecture
from kubecraft_mcp.k8s.topology_3d import render_3d_topology as _build_3d_topology
from kubecraft_mcp.k8s.gpu_renderer import (
    render_gpu_dashboard_png,
    render_gpu_metrics_bars_png,
    render_gpu_sparkline_png,
)
from kubecraft_mcp.k8s.gpu_utils import (
    aggregate_used_by_node,
    node_gpu_allocatable,
    pod_gpu_requests,
)
from kubecraft_mcp.tools import gpu as gpu_tools

logger = logging.getLogger("kubecraft-mcp.render")

MERMAID_INK_BASE = "https://mermaid.ink"
OUTPUT_DIR = os.environ.get("KUBECRAFT_OUTPUT_DIR", "")


def _save_png(png_b64: str, name: str) -> str | None:
    """Save base64 PNG to OUTPUT_DIR if configured. Returns the file path or None."""
    if not OUTPUT_DIR:
        return None
    try:
        out = Path(OUTPUT_DIR)
        out.mkdir(parents=True, exist_ok=True)
        ts = time.strftime("%Y%m%d-%H%M%S")
        filename = f"{name}-{ts}.png"
        path = out / filename
        path.write_bytes(base64.b64decode(png_b64))
        logger.info("Saved PNG to %s", path)
        _update_dashboard(out)
        _auto_open(path)
        return str(path)
    except OSError as exc:
        logger.warning(
            "Could not save PNG to %s (optional): %s. "
            "Diagrams are still returned inline. "
            "On Windows Docker Desktop, ensure the host directory exists and "
            "the volume mount is correct (e.g. -v C:\\Users\\you\\kubecraft-diagrams:/output).",
            OUTPUT_DIR, exc,
        )
        return None


def _auto_open(path: Path) -> None:
    """Best-effort auto-open a file in the user's default browser/viewer."""
    try:
        webbrowser.open(path.as_uri())
        logger.info("Opened in browser: %s", path)
    except Exception as exc:
        logger.debug("Could not auto-open %s: %s", path, exc)


_DASHBOARD_HTML = """\
<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>KubeCraft Diagrams</title>
<meta http-equiv="refresh" content="5">
<style>
  *{margin:0;padding:0;box-sizing:border-box}
  body{background:#0c0f1a;color:#e2e8f0;font-family:system-ui,-apple-system,sans-serif;padding:24px}
  h1{font-size:1.6rem;color:#50e3c2;margin-bottom:6px}
  .sub{color:#64748b;font-size:.85rem;margin-bottom:24px}
  .grid{display:flex;flex-direction:column;gap:20px}
  .card{background:#18212e;border:1px solid #1e293b;border-radius:12px;overflow:hidden}
  .card img{width:100%;display:block}
  .card .meta{padding:10px 16px;display:flex;justify-content:space-between;align-items:center}
  .card .name{font-weight:600;font-size:.95rem}
  .card .time{color:#64748b;font-size:.8rem}
  a{color:#50e3c2;text-decoration:none}
  a:hover{text-decoration:underline}
</style>
</head>
<body>
<h1>&#9096; KubeCraft Diagrams</h1>
<p class="sub">Auto-refreshes every 5 seconds &middot; <span id="ts">TIMESTAMP</span></p>
<div class="grid">
CARDS
</div>
</body>
</html>
"""


def _update_dashboard(out_dir: Path) -> None:
    """Regenerate the HTML dashboard index listing all PNGs, newest first."""
    pngs = sorted(out_dir.glob("*.png"), key=lambda p: p.stat().st_mtime, reverse=True)
    cards: list[str] = []
    for png in pngs[:20]:
        mtime = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(png.stat().st_mtime))
        label = png.stem.rsplit("-", 2)[0].replace("-", " ").title()
        cards.append(
            f'<div class="card">'
            f'<a href="{png.name}" target="_blank"><img src="{png.name}" alt="{label}"></a>'
            f'<div class="meta"><span class="name">{label}</span>'
            f'<span class="time">{mtime}</span></div></div>'
        )
    now = time.strftime("%Y-%m-%d %H:%M:%S")
    html = _DASHBOARD_HTML.replace("CARDS", "\n".join(cards) if cards else "<p>No diagrams yet.</p>")
    html = html.replace("TIMESTAMP", now)
    (out_dir / "index.html").write_text(html, encoding="utf-8")


def mermaid_to_png_base64(mermaid_text: str) -> str:
    """Encode Mermaid text via pako compression, fetch PNG from mermaid.ink."""
    state = json.dumps(
        {"code": mermaid_text, "mermaid": {"theme": "dark"}},
        separators=(",", ":"),
    )
    compressed = zlib.compress(state.encode("utf-8"), 9)
    encoded = base64.urlsafe_b64encode(compressed).decode("ascii").rstrip("=")

    url = f"{MERMAID_INK_BASE}/img/pako:{encoded}?type=png&bgColor=!0f172a"

    req = urllib.request.Request(
        url,
        headers={
            "Accept": "image/png",
            "User-Agent": "kubecraft-mcp/0.4.0",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            png_bytes = resp.read()
    except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError) as exc:
        raise RuntimeError(f"mermaid.ink render failed: {exc}") from exc

    return base64.standard_b64encode(png_bytes).decode("ascii")


def render_cluster_topology() -> tuple[str, str]:
    """Render cluster topology as PNG. Returns (summary_text, base64_png)."""
    k = get_client()

    nodes = k.core_v1.list_node().items
    ns_list = k.core_v1.list_namespace().items
    namespaces = [ns.metadata.name for ns in ns_list]

    ns_pod_counts: dict[str, int] = {}
    all_pods = k.core_v1.list_pod_for_all_namespaces().items
    for pod in all_pods:
        ns = pod.metadata.namespace or "default"
        ns_pod_counts[ns] = ns_pod_counts.get(ns, 0) + 1

    diagram = cluster_topology_diagram(nodes, namespaces, ns_pod_counts)
    total_pods = sum(ns_pod_counts.values())
    summary = (
        f"Cluster topology: {len(nodes)} nodes, "
        f"{len(namespaces)} namespaces, {total_pods} pods"
    )

    png_b64 = mermaid_to_png_base64(diagram)
    saved = _save_png(png_b64, "cluster-topology")
    if saved:
        dashboard = str(Path(saved).parent / "index.html")
        summary += f"\n\nDiagram saved to: {saved}\nOpen the live dashboard: {dashboard}"
    return summary, png_b64


def render_namespace(namespace: str = "default") -> tuple[str, str]:
    """Render namespace diagram as PNG. Returns (summary_text, base64_png)."""
    k = get_client()

    deployments = k.apps_v1.list_namespaced_deployment(namespace=namespace).items
    services = k.core_v1.list_namespaced_service(namespace=namespace).items
    pods = k.core_v1.list_namespaced_pod(namespace=namespace).items

    if not deployments and not services and not pods:
        raise ValueError(f"No resources found in namespace '{namespace}'.")

    diagram = namespace_diagram(namespace, deployments, services, pods)
    summary = (
        f"Namespace {namespace}: {len(deployments)} deployments, "
        f"{len(services)} services, {len(pods)} pods"
    )

    png_b64 = mermaid_to_png_base64(diagram)
    saved = _save_png(png_b64, f"namespace-{namespace}")
    if saved:
        dashboard = str(Path(saved).parent / "index.html")
        summary += f"\n\nDiagram saved to: {saved}\nOpen the live dashboard: {dashboard}"
    return summary, png_b64


def render_network(namespace: Optional[str] = None) -> tuple[str, str]:
    """Render network map as PNG. Returns (summary_text, base64_png)."""
    k = get_client()

    if namespace:
        services = k.core_v1.list_namespaced_service(namespace=namespace).items
        pods = k.core_v1.list_namespaced_pod(namespace=namespace).items
        scope = f"namespace '{namespace}'"
    else:
        services = k.core_v1.list_service_for_all_namespaces().items
        pods = k.core_v1.list_pod_for_all_namespaces().items
        scope = "all namespaces"

    services = [s for s in services if s.spec.selector]

    if not services:
        raise ValueError(f"No services with selectors found in {scope}.")

    diagram = network_diagram(services, pods)
    summary = f"Network map for {scope}: {len(services)} services, {len(pods)} pods"

    png_b64 = mermaid_to_png_base64(diagram)
    scope_name = namespace.replace("'", "") if namespace else "all"
    saved = _save_png(png_b64, f"network-{scope_name}")
    if saved:
        dashboard = str(Path(saved).parent / "index.html")
        summary += f"\n\nDiagram saved to: {saved}\nOpen the live dashboard: {dashboard}"
    return summary, png_b64


def render_app_architecture(namespace: str = "default") -> tuple[str, str]:
    """Render full app architecture as PNG. Returns (summary_text, base64_png)."""
    k = get_client()

    ingresses = k.networking_v1.list_namespaced_ingress(namespace=namespace).items
    services = k.core_v1.list_namespaced_service(namespace=namespace).items
    deployments = k.apps_v1.list_namespaced_deployment(namespace=namespace).items
    pods = k.core_v1.list_namespaced_pod(namespace=namespace).items
    configmaps = k.core_v1.list_namespaced_config_map(namespace=namespace).items
    secrets = k.core_v1.list_namespaced_secret(namespace=namespace).items
    pvcs = k.core_v1.list_namespaced_persistent_volume_claim(namespace=namespace).items
    daemonsets = _safe_list(lambda: k.apps_v1.list_namespaced_daemon_set(namespace=namespace), "daemonsets")
    statefulsets = _safe_list(lambda: k.apps_v1.list_namespaced_stateful_set(namespace=namespace), "statefulsets")
    jobs = _safe_list(lambda: k.batch_v1.list_namespaced_job(namespace=namespace), "jobs")
    cronjobs = _safe_list(lambda: k.batch_v1.list_namespaced_cron_job(namespace=namespace), "cronjobs")
    networkpolicies = _safe_list(lambda: k.networking_v1.list_namespaced_network_policy(namespace=namespace), "networkpolicies")

    total = len(ingresses) + len(services) + len(deployments) + len(pods)
    if total == 0:
        raise ValueError(f"No resources found in namespace '{namespace}'.")

    diagram = app_architecture_diagram(
        namespace, ingresses, services, deployments, pods, configmaps, secrets, pvcs,
        daemonsets=daemonsets, statefulsets=statefulsets, jobs=jobs,
        cronjobs=cronjobs, networkpolicies=networkpolicies,
    )
    parts = [
        f"{len(ingresses)} ingresses", f"{len(services)} svc",
        f"{len(deployments)} deploy", f"{len(daemonsets)} ds",
        f"{len(statefulsets)} sts", f"{len(pods)} pods",
        f"{len(jobs)} jobs", f"{len(cronjobs)} cronjobs",
        f"{len(configmaps)} cm", f"{len(secrets)} secrets",
        f"{len(pvcs)} pvc", f"{len(networkpolicies)} netpol",
    ]
    summary = f"{namespace} architecture: {', '.join(parts)}"

    png_b64 = mermaid_to_png_base64(diagram)
    saved = _save_png(png_b64, f"architecture-{namespace}")
    if saved:
        dashboard = str(Path(saved).parent / "index.html")
        summary += f"\n\nDiagram saved to: {saved}\nOpen the live dashboard: {dashboard}"
    return summary, png_b64


_log = logging.getLogger("kubecraft.render")


def _safe_list(fn, label: str = ""):
    """Call a K8s list API, return .items or [] on error."""
    try:
        return fn().items
    except Exception as exc:
        if label:
            _log.warning("Failed to list %s: %s", label, exc)
        return []






def render_gpu_dashboard() -> tuple[str, str]:
    """PNG dashboard: per-node GPU allocatable vs sum of pod requests. Returns (summary, base64_png)."""
    k = get_client()
    version_info = k.version_api.get_code()
    cluster = f"{version_info.git_version}"

    nodes = k.core_v1.list_node().items
    pods = k.core_v1.list_pod_for_all_namespaces().items
    gpu_pods = [p for p in pods if pod_gpu_requests(p)]

    rows: list[list[str]] = []
    used_by_node = aggregate_used_by_node(gpu_pods)

    for n in sorted(nodes, key=lambda x: x.metadata.name or ""):
        name = n.metadata.name or ""
        alloc = node_gpu_allocatable(n)
        if not alloc and name not in used_by_node:
            continue
        u = used_by_node.get(name, {})
        used_str = ", ".join(f"{k.split('/')[-1]}:{v:.0f}" for k, v in sorted(u.items())) or "-"
        alloc_str = ", ".join(f"{k.split('/')[-1]}:{v}" for k, v in sorted(alloc.items())) or "-"
        rows.append([name, alloc_str, used_str])

    if not rows:
        raise ValueError(
            "No GPU resources detected on nodes and no GPU requests from pods. "
            "Nothing to render."
        )

    png_b64 = render_gpu_dashboard_png(cluster, rows)
    summary = f"GPU dashboard — cluster {cluster}: {len(rows)} node(s) with GPU data, {len(gpu_pods)} GPU workload(s)"
    saved = _save_png(png_b64, "gpu-dashboard")
    if saved:
        dashboard = str(Path(saved).parent / "index.html")
        summary += f"\n\nSaved: {saved}\nDashboard: {dashboard}"
    return summary, png_b64


def render_gpu_metrics() -> tuple[str, str]:
    """PNG bar chart from Prometheus DCGM GPU utilization (requires KUBECRAFT_PROMETHEUS_URL)."""
    data = gpu_tools.collect_gpu_metrics_png_data()
    if not data:
        raise ValueError(
            "No Prometheus GPU samples. Set KUBECRAFT_PROMETHEUS_URL and ensure "
            "DCGM exporter exposes DCGM_FI_DEV_GPU_UTIL, or use visualize_gpu_metrics for raw tables."
        )
    title, pairs = data
    png_b64 = render_gpu_metrics_bars_png(title, pairs)
    summary = f"{title} — {len(pairs)} series"
    saved = _save_png(png_b64, "gpu-metrics")
    if saved:
        dashboard = str(Path(saved).parent / "index.html")
        summary += f"\n\nSaved: {saved}\nDashboard: {dashboard}"
    return summary, png_b64


def render_gpu_sparkline(
    query: Optional[str] = None,
    duration_seconds: int = 3600,
    step: str = "15s",
) -> tuple[str, str]:
    """PNG sparkline from Prometheus range query (default DCGM GPU util)."""
    data = gpu_tools.collect_gpu_sparkline_series(
        query=query,
        duration_seconds=duration_seconds,
        step=step,
    )
    if not data:
        raise ValueError(
            "No Prometheus range samples for sparkline. Set KUBECRAFT_PROMETHEUS_URL, "
            "or adjust query/step, or use visualize_gpu_metrics for instant tables."
        )
    title, points = data
    png_b64 = render_gpu_sparkline_png(title, points)
    summary = f"{title} — {len(points)} points"
    saved = _save_png(png_b64, "gpu-sparkline")
    if saved:
        dashboard = str(Path(saved).parent / "index.html")
        summary += f"\n\nSaved: {saved}\nDashboard: {dashboard}"
    return summary, png_b64
