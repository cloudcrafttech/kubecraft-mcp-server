"""3D interactive cluster topology viewer using Three.js.

Collects cluster data, serializes it as JSON, and embeds it into a
self-contained HTML file that renders an interactive 3D scene.
"""

from __future__ import annotations

import json
import logging
import os
import secrets
import socket
import tempfile
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse
from typing import Any

from kubecraft_mcp.k8s.client import get_client

logger = logging.getLogger(__name__)

OUTPUT_DIR = os.environ.get("KUBECRAFT_OUTPUT_DIR", "")
VIEWER_BIND = os.environ.get("KUBECRAFT_VIEWER_BIND", "").strip()


def _viewer_expose_all_interfaces() -> bool:
    v = os.environ.get("KUBECRAFT_VIEWER_EXPOSE", "").strip().lower()
    return v in ("1", "true", "yes", "on")
_VIEWER_LOCK = threading.Lock()
_VIEWER_SERVER: ThreadingHTTPServer | None = None
_VIEWER_THREAD: threading.Thread | None = None
_VIEWER_HOST = ""
_VIEWER_PORT = 0
_VIEWER_ROUTES: dict[str, Path] = {}
_VIEWER_ROUTE_ORDER: list[str] = []
_MAX_VIEWER_ROUTES = 20


class _TopologyViewerHandler(BaseHTTPRequestHandler):
    """Tiny HTTP handler that only serves explicitly registered topology files."""

    server_version = "KubeCraftTopologyViewer/1.0"

    def do_GET(self) -> None:  # noqa: N802 (required by BaseHTTPRequestHandler)
        parsed = urlparse(self.path)
        route = parsed.path
        with _VIEWER_LOCK:
            path = _VIEWER_ROUTES.get(route)
        if not path:
            self.send_error(404, "Not Found")
            return
        if not path.exists():
            self.send_error(410, "Gone")
            return
        try:
            html = path.read_text(encoding="utf-8")
        except OSError:
            self.send_error(500, "Could not read topology file")
            return
        payload = html.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(payload)

    def log_message(self, format: str, *args: Any) -> None:
        # Avoid noisy stdio logs in MCP tool output.
        logger.debug("3D viewer: " + format, *args)


def _parse_viewer_bind(bind: str) -> tuple[str, int]:
    """Parse KUBECRAFT_VIEWER_BIND as 'host:port' or 'port'."""
    value = bind.strip()
    if not value:
        raise ValueError("KUBECRAFT_VIEWER_BIND is empty")
    if value.startswith("[") and "]:" in value:
        host, port_raw = value[1:].split("]:", 1)
    elif ":" in value:
        host, port_raw = value.rsplit(":", 1)
        host = host.strip() or "127.0.0.1"
    else:
        host = "127.0.0.1"
        port_raw = value
    try:
        port = int(port_raw)
    except ValueError as exc:
        raise ValueError(f"Invalid port in KUBECRAFT_VIEWER_BIND={bind!r}") from exc
    if port < 0 or port > 65535:
        raise ValueError(f"Port out of range in KUBECRAFT_VIEWER_BIND={bind!r}")
    allowed_hosts = {"127.0.0.1", "localhost", "::1"}
    if _viewer_expose_all_interfaces():
        allowed_hosts.add("0.0.0.0")
    if host not in allowed_hosts:
        if host == "0.0.0.0" and not _viewer_expose_all_interfaces():
            raise ValueError(
                "KUBECRAFT_VIEWER_BIND=0.0.0.0 requires KUBECRAFT_VIEWER_EXPOSE=1 "
                "(needed for Docker port publishing; exposes the viewer to all container "
                "interfaces — use a fixed port and -p host:port on untrusted networks)."
            )
        raise ValueError(
            "KUBECRAFT_VIEWER_BIND must use a loopback host "
            "(127.0.0.1, localhost, or ::1), or 0.0.0.0 with KUBECRAFT_VIEWER_EXPOSE=1"
        )
    return host, port


def _viewer_public_host(host: str) -> str:
    if host in ("0.0.0.0", "", "::"):
        return "127.0.0.1"
    try:
        socket.inet_pton(socket.AF_INET6, host)
        return f"[{host}]"
    except OSError:
        return host


def _register_viewer_route(path: Path) -> str | None:
    """Register file and return HTTP URL when viewer is enabled."""
    if not VIEWER_BIND:
        return None

    global _VIEWER_SERVER, _VIEWER_THREAD, _VIEWER_HOST, _VIEWER_PORT
    with _VIEWER_LOCK:
        if _VIEWER_SERVER is None:
            host, port = _parse_viewer_bind(VIEWER_BIND)
            _VIEWER_SERVER = ThreadingHTTPServer((host, port), _TopologyViewerHandler)
            _VIEWER_HOST = host
            _VIEWER_PORT = _VIEWER_SERVER.server_address[1]
            _VIEWER_THREAD = threading.Thread(
                target=_VIEWER_SERVER.serve_forever,
                name="kubecraft-topology-viewer",
                daemon=True,
            )
            _VIEWER_THREAD.start()
            logger.info("3D topology viewer started at %s:%s", _VIEWER_HOST, _VIEWER_PORT)
            if _VIEWER_HOST == "0.0.0.0":
                logger.warning(
                    "3D topology viewer bound on 0.0.0.0 (KUBECRAFT_VIEWER_EXPOSE=1); "
                    "use -p host:port when running in Docker so your browser can reach it."
                )

        token = secrets.token_urlsafe(12)
        route = f"/topology/{token}.html"
        _VIEWER_ROUTES[route] = path
        _VIEWER_ROUTE_ORDER.append(route)
        while len(_VIEWER_ROUTE_ORDER) > _MAX_VIEWER_ROUTES:
            old_route = _VIEWER_ROUTE_ORDER.pop(0)
            _VIEWER_ROUTES.pop(old_route, None)
        public_host = _viewer_public_host(_VIEWER_HOST)
        return f"http://{public_host}:{_VIEWER_PORT}{route}"


def _pod_status(pod: Any) -> str:
    if pod.metadata.deletion_timestamp:
        return "Terminating"
    if pod.status is None:
        return "Unknown"
    phase = pod.status.phase or "Unknown"
    if pod.status.container_statuses:
        for cs in pod.status.container_statuses:
            if cs.state and cs.state.waiting and cs.state.waiting.reason:
                return cs.state.waiting.reason
    return phase


_log = logging.getLogger("kubecraft.topology_3d")


def _safe_list(fn, label: str = ""):
    """Call a Kubernetes list API and return .items, or [] on failure."""
    try:
        return fn().items
    except Exception as exc:
        if label:
            _log.warning("Failed to list %s: %s", label, exc)
        return []


def _collect_cluster_data() -> dict:
    """Fetch cluster resources and build a JSON-serializable data structure."""
    k = get_client()

    version_info = k.version_api.get_code()
    cluster_version = f"v{version_info.major}.{version_info.minor}".rstrip("+")

    nodes_raw = k.core_v1.list_node().items
    pods_raw = k.core_v1.list_pod_for_all_namespaces().items
    svcs_raw = k.core_v1.list_service_for_all_namespaces().items
    deps_raw = k.apps_v1.list_deployment_for_all_namespaces().items
    ns_raw = k.core_v1.list_namespace().items

    ds_raw = _safe_list(k.apps_v1.list_daemon_set_for_all_namespaces, "daemonsets")
    sts_raw = _safe_list(k.apps_v1.list_stateful_set_for_all_namespaces, "statefulsets")
    rs_raw = _safe_list(k.apps_v1.list_replica_set_for_all_namespaces, "replicasets")
    ing_raw = _safe_list(k.networking_v1.list_ingress_for_all_namespaces, "ingresses")
    cm_raw = _safe_list(k.core_v1.list_config_map_for_all_namespaces, "configmaps")
    sec_raw = _safe_list(k.core_v1.list_secret_for_all_namespaces, "secrets")
    pvc_raw = _safe_list(k.core_v1.list_persistent_volume_claim_for_all_namespaces, "pvcs")
    netpol_raw = _safe_list(k.networking_v1.list_network_policy_for_all_namespaces, "networkpolicies")
    job_raw = _safe_list(k.batch_v1.list_job_for_all_namespaces, "jobs")
    cj_raw = _safe_list(k.batch_v1.list_cron_job_for_all_namespaces, "cronjobs")

    nodes = []
    for n in nodes_raw:
        roles = []
        for lbl, val in (n.metadata.labels or {}).items():
            if lbl.startswith("node-role.kubernetes.io/"):
                roles.append(lbl.split("/")[-1])
        cpu = n.status.capacity.get("cpu", "0") if n.status and n.status.capacity else "0"
        mem = n.status.capacity.get("memory", "0") if n.status and n.status.capacity else "0"
        nodes.append({
            "name": n.metadata.name,
            "roles": roles or ["worker"],
            "cpu": cpu,
            "memory": mem,
        })

    namespaces = [ns.metadata.name for ns in ns_raw]

    pods = []
    for p in pods_raw:
        labels = dict(p.metadata.labels or {})
        pods.append({
            "name": p.metadata.name,
            "namespace": p.metadata.namespace,
            "status": _pod_status(p),
            "node": p.spec.node_name or "",
            "labels": labels,
        })

    services = []
    for s in svcs_raw:
        ports = []
        for port in (s.spec.ports or []):
            ports.append({"port": port.port, "protocol": port.protocol or "TCP"})
        services.append({
            "name": s.metadata.name,
            "namespace": s.metadata.namespace,
            "type": s.spec.type or "ClusterIP",
            "selector": dict(s.spec.selector or {}),
            "ports": ports,
        })

    deployments = []
    for d in deps_raw:
        deployments.append({
            "name": d.metadata.name,
            "namespace": d.metadata.namespace,
            "replicas": d.spec.replicas or 0,
            "readyReplicas": d.status.ready_replicas or 0,
            "selector": dict(d.spec.selector.match_labels or {}),
        })

    daemonsets = []
    for ds in ds_raw:
        daemonsets.append({
            "name": ds.metadata.name,
            "namespace": ds.metadata.namespace,
            "desired": ds.status.desired_number_scheduled or 0,
            "ready": ds.status.number_ready or 0,
            "selector": dict((ds.spec.selector.match_labels or {}) if ds.spec.selector else {}),
        })

    statefulsets = []
    for ss in sts_raw:
        statefulsets.append({
            "name": ss.metadata.name,
            "namespace": ss.metadata.namespace,
            "replicas": ss.spec.replicas or 0,
            "readyReplicas": ss.status.ready_replicas or 0,
            "selector": dict((ss.spec.selector.match_labels or {}) if ss.spec.selector else {}),
        })

    replicasets = []
    for rs in rs_raw:
        reps = rs.spec.replicas or 0
        if reps == 0:
            continue
        replicasets.append({
            "name": rs.metadata.name,
            "namespace": rs.metadata.namespace,
            "replicas": reps,
            "readyReplicas": rs.status.ready_replicas or 0,
            "ownerKind": rs.metadata.owner_references[0].kind if rs.metadata.owner_references else "",
        })

    ingresses = []
    for ing in ing_raw:
        rules = []
        for rule in (ing.spec.rules or []):
            host = rule.host or "*"
            for path in ((rule.http.paths or []) if rule.http else []):
                rules.append({"host": host, "path": path.path or "/"})
        ingresses.append({
            "name": ing.metadata.name,
            "namespace": ing.metadata.namespace,
            "rules": rules,
        })

    configmaps = []
    for cm in cm_raw:
        configmaps.append({
            "name": cm.metadata.name,
            "namespace": cm.metadata.namespace,
            "keys": len(cm.data or {}),
        })

    secrets = []
    for sec in sec_raw:
        secrets.append({
            "name": sec.metadata.name,
            "namespace": sec.metadata.namespace,
            "type": sec.type or "Opaque",
            "keys": len(sec.data or {}),
        })

    pvcs = []
    for pvc in pvc_raw:
        pvcs.append({
            "name": pvc.metadata.name,
            "namespace": pvc.metadata.namespace,
            "status": pvc.status.phase or "Pending",
            "capacity": (pvc.status.capacity or {}).get("storage", "N/A") if pvc.status else "N/A",
            "storageClass": pvc.spec.storage_class_name or "default",
        })

    networkpolicies = []
    for np in netpol_raw:
        networkpolicies.append({
            "name": np.metadata.name,
            "namespace": np.metadata.namespace,
            "policyTypes": [pt for pt in (np.spec.policy_types or [])] if np.spec else [],
        })

    jobs = []
    for j in job_raw:
        jobs.append({
            "name": j.metadata.name,
            "namespace": j.metadata.namespace,
            "succeeded": j.status.succeeded or 0,
            "failed": j.status.failed or 0,
            "active": j.status.active or 0,
        })

    cronjobs = []
    for cj in cj_raw:
        cronjobs.append({
            "name": cj.metadata.name,
            "namespace": cj.metadata.namespace,
            "schedule": cj.spec.schedule or "",
            "suspended": bool(cj.spec.suspend),
        })

    return {
        "clusterVersion": cluster_version,
        "timestamp": time.strftime("%Y-%m-%d %H:%M:%S UTC", time.gmtime()),
        "nodes": nodes,
        "namespaces": namespaces,
        "pods": pods,
        "services": services,
        "deployments": deployments,
        "daemonsets": daemonsets,
        "statefulsets": statefulsets,
        "replicasets": replicasets,
        "ingresses": ingresses,
        "configmaps": configmaps,
        "secrets": secrets,
        "pvcs": pvcs,
        "networkpolicies": networkpolicies,
        "jobs": jobs,
        "cronjobs": cronjobs,
    }


_HTML_TEMPLATE = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>KubeCraft 3D Cluster Topology</title>
<style>
:root{
  --bg:#0a0e1a;--bg2:#111827;--bg3:#1a2035;--border:#1e293b;--text:#e2e8f0;--muted:#64748b;
  --brand:#2dd4bf;--brand2:#06b6d4;--card:rgba(17,24,39,.92);--shadow:rgba(0,0,0,.5);
  --glow:rgba(45,212,191,.12);--sidebar-w:210px;--header-h:48px;--term-h:180px;
}
.light{
  --bg:#f1f5f9;--bg2:#ffffff;--bg3:#e2e8f0;--border:#cbd5e1;--text:#0f172a;--muted:#64748b;
  --brand:#0d9488;--brand2:#0891b2;--card:rgba(255,255,255,.92);--shadow:rgba(0,0,0,.06);
  --glow:rgba(13,148,136,.08);
}
*{margin:0;padding:0;box-sizing:border-box}
body{background:var(--bg);color:var(--text);
  font-family:'SF Pro Display',-apple-system,BlinkMacSystemFont,'Inter','Segoe UI',sans-serif;
  overflow:hidden;transition:background .3s,color .3s}
#canvas{position:fixed;top:var(--header-h);left:var(--sidebar-w);
  width:calc(100vw - var(--sidebar-w));height:calc(100vh - var(--header-h) - var(--term-h))}

/* Header */
#header{position:fixed;top:0;left:0;right:0;height:var(--header-h);z-index:20;
  background:var(--card);border-bottom:1px solid var(--border);
  display:flex;align-items:center;justify-content:space-between;padding:0 20px;
  backdrop-filter:blur(20px);-webkit-backdrop-filter:blur(20px)}
#header .logo{display:flex;align-items:center;gap:8px}
#header .logo svg{width:26px;height:26px}
#header .logo-text{font-size:.95rem;font-weight:700;color:var(--brand);letter-spacing:-.3px}
#header .right{display:flex;align-items:center;gap:12px}
.hdr-pill{background:var(--bg3);padding:4px 10px;border-radius:6px;font-size:.68rem;
  color:var(--muted);white-space:nowrap;border:1px solid var(--border)}
.hdr-pill b{color:var(--text);font-weight:600}
.hdr-pill.green{border-color:#10b981;color:#10b981}
.hdr-pill.green b{color:#10b981}

/* Sidebar */
#sidebar{position:fixed;top:var(--header-h);left:0;bottom:0;width:var(--sidebar-w);z-index:15;
  background:var(--card);border-right:1px solid var(--border);
  padding:14px;overflow-y:auto;backdrop-filter:blur(20px);-webkit-backdrop-filter:blur(20px)}
.sb-section{margin-bottom:16px}
.sb-title{font-size:.62rem;font-weight:700;text-transform:uppercase;letter-spacing:1px;
  color:var(--muted);margin-bottom:8px}
.sb-item{display:flex;align-items:center;gap:8px;padding:5px 8px;border-radius:6px;
  font-size:.76rem;cursor:pointer;color:var(--muted);transition:all .15s;font-weight:500}
.sb-item:hover{background:var(--glow);color:var(--text)}
.sb-item.active{background:var(--brand);color:#fff;font-weight:600}
.sb-item.active .sb-dot{background:#fff;box-shadow:none}
.sb-dot{width:7px;height:7px;border-radius:50%;background:var(--brand);flex-shrink:0;
  box-shadow:0 0 6px var(--brand)}
.sb-count{margin-left:auto;font-size:.62rem;opacity:.7}
.sb-btn-row{display:flex;gap:4px}
.sb-btn{flex:1;padding:6px 0;border-radius:6px;font-size:.72rem;font-weight:600;
  text-align:center;cursor:pointer;border:1px solid var(--border);background:var(--bg3);
  color:var(--muted);transition:all .15s}
.sb-btn:hover{border-color:var(--brand);color:var(--brand)}
.sb-btn.active{background:var(--brand);color:#fff;border-color:var(--brand)}
.sb-zoom{display:flex;gap:4px}
.sb-zoom .sb-btn{font-size:.9rem;font-weight:700;padding:5px 0}
#search{width:100%;background:var(--bg3);color:var(--text);border:1px solid var(--border);
  border-radius:6px;padding:6px 10px;font-size:.72rem;outline:none}
#search:focus{border-color:var(--brand)}

/* Info panel */
#info{position:fixed;top:calc(var(--header-h) + 10px);left:calc(var(--sidebar-w) + 10px);z-index:18;
  background:var(--card);border:1px solid var(--border);border-radius:10px;
  padding:14px 16px;max-width:280px;display:none;font-size:.78rem;line-height:1.5;
  box-shadow:0 8px 32px var(--shadow);backdrop-filter:blur(16px)}
#info h3{color:var(--brand);margin-bottom:6px;font-size:.88rem;font-weight:700}
#info .type-badge{display:inline-block;padding:2px 7px;border-radius:8px;font-size:.58rem;
  font-weight:700;text-transform:uppercase;margin-left:6px;vertical-align:middle;color:#fff}
#info .close{position:absolute;top:6px;right:10px;cursor:pointer;color:var(--muted);font-size:1.1rem}
#info .close:hover{color:var(--text)}
#info .row{display:flex;justify-content:space-between;padding:3px 0;border-bottom:1px solid var(--border)}
#info .row:last-child{border:none}
#info .label{color:var(--muted);font-size:.68rem}
#info .value{font-weight:600;font-size:.72rem}

/* Legend */
#legend{position:fixed;bottom:calc(var(--term-h) + 14px);
  left:calc(var(--sidebar-w) + 50%);transform:translateX(calc(-50% - var(--sidebar-w)/2));z-index:16;
  display:flex;align-items:center;gap:16px;background:var(--card);border:1px solid var(--border);
  border-radius:20px;padding:6px 18px;font-size:.68rem;backdrop-filter:blur(16px)}
#legend .leg-item{display:flex;align-items:center;gap:5px;font-weight:500;color:var(--muted)}
#legend .leg-dot{width:10px;height:10px;border-radius:50%;box-shadow:0 0 6px currentColor}

/* Tooltip */
#tooltip{position:fixed;z-index:25;background:var(--card);border:1px solid var(--border);
  border-radius:6px;padding:5px 10px;font-size:.7rem;pointer-events:none;font-weight:500;
  display:none;box-shadow:0 4px 12px var(--shadow);max-width:260px;backdrop-filter:blur(12px)}

/* Terminal */
#terminal{position:fixed;bottom:0;left:var(--sidebar-w);right:0;height:var(--term-h);z-index:15;
  background:var(--bg2);border-top:1px solid var(--border);display:flex;flex-direction:column;
  transition:height .2s ease}
#terminal.expanded{height:50vh}
#term-tabs{display:flex;align-items:center;border-bottom:1px solid var(--border);padding:0 12px;height:32px}
.term-tab{padding:6px 14px;font-size:.7rem;font-weight:600;color:var(--muted);cursor:pointer;
  border-bottom:2px solid transparent;transition:all .15s}
.term-tab.active{color:var(--brand);border-bottom-color:var(--brand)}
.term-tab-close{margin-left:auto;display:flex;gap:8px}
.term-tab-close span{font-size:.8rem;cursor:pointer;color:var(--muted);transition:color .15s}
.term-tab-close span:hover{color:var(--text)}
#term-body{flex:1;overflow-y:auto;padding:10px 16px;font-family:'JetBrains Mono','SF Mono','Fira Code',monospace;font-size:.72rem;line-height:1.7}
.term-prompt{color:var(--brand)}
.term-cmd{color:var(--text);font-weight:500}
.term-output{color:var(--muted)}
.term-error{color:#f43f5e}
.term-table{color:var(--muted);margin:4px 0}
.term-table td{padding:1px 12px 1px 0;white-space:nowrap}
.term-table .t-name{color:var(--text);font-weight:500}
.term-table .t-ok{color:#10b981}
.term-table .t-warn{color:#f59e0b}
.term-table .t-fail{color:#f43f5e}
.term-input-row{display:flex;align-items:center;gap:0;margin-top:6px}
.term-input-row .term-prompt{flex-shrink:0}
#term-input{background:transparent;border:none;outline:none;color:var(--text);
  font-family:inherit;font-size:inherit;flex:1;caret-color:var(--brand);padding-left:6px}
#term-input::placeholder{color:var(--muted);opacity:.5}
.term-hint{font-size:.62rem;color:var(--muted);opacity:.6;padding:2px 0 0 4px}
@keyframes blink{50%{opacity:0}}
</style>
</head>
<body>

<!-- Header -->
<div id="header">
  <div class="logo">
    <svg viewBox="0 0 40 40" fill="none"><rect width="40" height="40" rx="10" fill="url(#lg)"/>
    <path d="M12.5 27h15a4 4 0 00.45-7.97 5.5 5.5 0 00-10.6-1.55A3.5 3.5 0 0012.5 27z" fill="#fff" fill-opacity=".95"/>
    <defs><linearGradient id="lg" x1="0" y1="0" x2="40" y2="40" gradientUnits="userSpaceOnUse">
    <stop stop-color="#4f46e5"/><stop offset="1" stop-color="#8b5cf6"/></linearGradient></defs></svg>
    <span class="logo-text">KubeCraft</span>
  </div>
  <div class="right">
    <div class="hdr-pill"><b>Cluster:</b> <span id="hdr-ctx"></span></div>
    <div class="hdr-pill green"><b>Healthy ✓</b></div>
    <div class="hdr-pill"><b id="hdr-nodes">0</b> Nodes</div>
    <div class="hdr-pill"><b id="hdr-ver"></b></div>
    <div class="hdr-pill">&#9775; Admin</div>
    <div class="hdr-pill" id="hdr-time"></div>
  </div>
</div>

<!-- Sidebar -->
<div id="sidebar">
  <div class="sb-section">
    <div class="sb-title">Namespaces</div>
    <div id="ns-list"></div>
  </div>
  <div class="sb-section">
    <div class="sb-title">Zoom</div>
    <div class="sb-zoom">
      <div class="sb-btn" id="zoomIn">+</div>
      <div class="sb-btn" id="zoomOut">&minus;</div>
    </div>
  </div>
  <div class="sb-section">
    <div class="sb-title">View</div>
    <div class="sb-btn-row">
      <div class="sb-btn active" id="view3d">3D Topology</div>
      <div class="sb-btn" id="viewReset">Reset</div>
    </div>
  </div>
  <div class="sb-section">
    <div class="sb-title">Filtering</div>
    <div id="filter-btns" class="sb-btn-row" style="flex-wrap:wrap;gap:4px">
      <div class="sb-btn active" data-filter="all">All</div>
      <div class="sb-btn" data-filter="pod" style="border-left:3px solid #10b981">Pods</div>
      <div class="sb-btn" data-filter="service" style="border-left:3px solid #f59e0b">Services</div>
      <div class="sb-btn" data-filter="deployment" style="border-left:3px solid #a855f7">Deploys</div>
      <div class="sb-btn" data-filter="daemonset" style="border-left:3px solid #3b82f6">DaemonSets</div>
      <div class="sb-btn" data-filter="statefulset" style="border-left:3px solid #ec4899">StatefulSets</div>
      <div class="sb-btn" data-filter="ingress" style="border-left:3px solid #14b8a6">Ingresses</div>
      <div class="sb-btn" data-filter="pvc" style="border-left:3px solid #0ea5e9">PVCs</div>
      <div class="sb-btn" data-filter="configmap" style="border-left:3px solid #64748b">CMs</div>
      <div class="sb-btn" data-filter="secret" style="border-left:3px solid #eab308">Secrets</div>
      <div class="sb-btn" data-filter="networkpolicy" style="border-left:3px solid #f97316">NetPol</div>
      <div class="sb-btn" data-filter="job" style="border-left:3px solid #22d3ee">Jobs</div>
      <div class="sb-btn" data-filter="cronjob" style="border-left:3px solid #34d399">CronJobs</div>
    </div>
  </div>
  <div class="sb-section">
    <div class="sb-title">Theme Toggle</div>
    <div class="sb-btn-row">
      <div class="sb-btn active" id="themeDark">Dark [Active]</div>
      <div class="sb-btn" id="themeLight">Light</div>
    </div>
  </div>
  <div class="sb-section">
    <div class="sb-title">Search</div>
    <input id="search" type="text" placeholder="Search resources...">
  </div>
</div>

<!-- Info panel -->
<div id="info">
  <span class="close" onclick="document.getElementById('info').style.display='none'">&times;</span>
  <h3 id="infoTitle"></h3>
  <div id="infoBody"></div>
</div>

<!-- Legend -->
<div id="legend">
  <div class="leg-item"><span class="leg-dot" style="background:#06b6d4"></span> Node</div>
  <div class="leg-item"><span class="leg-dot" style="background:#10b981"></span> Pod</div>
  <div class="leg-item"><span class="leg-dot" style="background:#f59e0b"></span> Svc</div>
  <div class="leg-item"><span class="leg-dot" style="background:#a855f7"></span> Deploy</div>
  <div class="leg-item"><span class="leg-dot" style="background:#3b82f6"></span> DS</div>
  <div class="leg-item"><span class="leg-dot" style="background:#ec4899"></span> STS</div>
  <div class="leg-item"><span class="leg-dot" style="background:#14b8a6"></span> Ingress</div>
  <div class="leg-item"><span class="leg-dot" style="background:#0ea5e9"></span> PVC</div>
  <div class="leg-item"><span class="leg-dot" style="background:#64748b"></span> CM</div>
  <div class="leg-item"><span class="leg-dot" style="background:#eab308"></span> Secret</div>
  <div class="leg-item"><span class="leg-dot" style="background:#f97316"></span> NetPol</div>
  <div class="leg-item"><span class="leg-dot" style="background:#22d3ee"></span> Job</div>
  <div class="leg-item"><span class="leg-dot" style="background:#34d399"></span> CronJob</div>
</div>

<!-- Tooltip -->
<div id="tooltip"></div>

<!-- Terminal -->
<div id="terminal">
  <div id="term-tabs">
    <div class="term-tab active">&#9655; KubeCraft AI Terminal</div>
    <div class="term-tab-close"><span title="Clear" id="term-clear">&#8634;</span><span title="Expand / Collapse" id="term-expand">&#9650;</span></div>
  </div>
  <div id="term-body">
    <div id="term-history"></div>
    <div class="term-input-row">
      <span class="term-prompt">&gt; user@kubecraft:~/$</span>
      <input id="term-input" type="text" placeholder="Ask about your cluster..." autocomplete="off" spellcheck="false">
    </div>
    <div class="term-hint">Try: &quot;cluster health&quot;, &quot;list pods&quot;, &quot;list daemonsets&quot;, &quot;list pvcs&quot;, &quot;list ingresses&quot;, &quot;summary&quot;, &quot;help&quot;</div>
  </div>
</div>

<canvas id="canvas"></canvas>

<script type="importmap">
{"imports":{"three":"https://unpkg.com/three@0.170.0/build/three.module.js","three/addons/":"https://unpkg.com/three@0.170.0/examples/jsm/"}}
</script>
<script type="module">
import * as THREE from 'three';
import {OrbitControls} from 'three/addons/controls/OrbitControls.js';

const DATA = __CLUSTER_DATA__;
let isDark = true;
let activeNs = '__all__';
let activeFilter = 'all';

/* ── Header ──────────────────────────────────────── */
document.getElementById('hdr-ctx').textContent = 'default (docker-desktop)';
document.getElementById('hdr-nodes').textContent = DATA.nodes.length;
document.getElementById('hdr-ver').textContent = DATA.clusterVersion;
const now = new Date();
document.getElementById('hdr-time').textContent = now.toLocaleTimeString([], {hour:'2-digit', minute:'2-digit'});

/* ── Interactive Terminal Engine ──────────────────── */
const termHistory = document.getElementById('term-history');
const termInput = document.getElementById('term-input');
const cmdHistory = []; let cmdIdx = -1;

function addOutput(cmd, response, isError){
  const div = document.createElement('div');
  div.innerHTML = `<div><span class="term-prompt">&gt; user@kubecraft:~/$</span> <span class="term-cmd">${esc(cmd)}</span></div>` +
    `<div class="${isError ? 'term-error' : 'term-output'}">${response}</div>`;
  termHistory.appendChild(div);
  termHistory.parentElement.scrollTop = termHistory.parentElement.scrollHeight;
}
function esc(s){ return s.replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;'); }

function processQuery(raw){
  const q = raw.trim().toLowerCase();
  if(!q) return;
  cmdHistory.unshift(raw); cmdIdx = -1;

  const rPods = DATA.pods.filter(p=>p.status==='Running').length;
  const fPods = DATA.pods.filter(p=>['Failed','Error','CrashLoopBackOff'].includes(p.status));
  const pPods = DATA.pods.filter(p=>['Pending','ContainerCreating'].includes(p.status));

  /* safe accessors for optional arrays */
  const DS = DATA.daemonsets||[], STS = DATA.statefulsets||[], RS = DATA.replicasets||[];
  const ING = DATA.ingresses||[], CM = DATA.configmaps||[], SEC = DATA.secrets||[];
  const PVC = DATA.pvcs||[], NP = DATA.networkpolicies||[], JOB = DATA.jobs||[], CJ = DATA.cronjobs||[];

  /* help */
  if(q==='help' || q==='?' || q.includes('what can')){
    addOutput(raw, `KubeCraft AI Terminal — available queries:<br>` +
      `<b>Cluster</b>: health, status, summary, count<br>` +
      `<b>Workloads</b>: list pods/deployments/daemonsets/statefulsets/replicasets/jobs/cronjobs [in &lt;ns&gt;]<br>` +
      `<b>Network</b>: list services/ingresses/networkpolicies [in &lt;ns&gt;]<br>` +
      `<b>Config</b>: list configmaps/secrets [in &lt;ns&gt;]<br>` +
      `<b>Storage</b>: list pvcs [in &lt;ns&gt;]<br>` +
      `<b>Inspect</b>: describe &lt;type&gt; &lt;name&gt;<br>` +
      `<b>Diagnostics</b>: failed pods, pending pods<br>` +
      `<b>Utility</b>: clear, help`);
    return;
  }

  /* clear */
  if(q==='clear' || q==='cls'){ termHistory.innerHTML = ''; return; }

  /* extract optional namespace */
  let nsFilter = null;
  const nsMatch = q.match(/\b(?:in|from|namespace)\s+(\S+)/);
  if(nsMatch) nsFilter = nsMatch[1];
  function filterNs(arr){ return nsFilter ? arr.filter(r=>r.namespace===nsFilter) : arr; }
  const nsLabel = nsFilter ? ' in '+nsFilter : '';

  /* cluster health / status */
  if(q.includes('health') || q.includes('status') || q.includes('how is') || q.includes('cluster info')){
    const healthy = fPods.length === 0;
    const parts = [
      `${DATA.nodes.length} Node${DATA.nodes.length>1?'s':''}`,
      `${rPods}/${DATA.pods.length} Pods Running`,
      `${DATA.services.length} Svcs`, `${DATA.deployments.length} Deploys`,
      `${DS.length} DaemonSets`, `${STS.length} StatefulSets`,
      `${ING.length} Ingresses`, `${PVC.length} PVCs`,
      `${CM.length} ConfigMaps`, `${SEC.length} Secrets`,
      `${NP.length} NetPolicies`, `${JOB.length} Jobs`, `${CJ.length} CronJobs`,
    ];
    addOutput(raw, `KubeCraft AI: Cluster [${healthy?'HEALTHY':'DEGRADED'}] — ${parts.join(' | ')}. ` +
      `${fPods.length?fPods.length+' pod(s) failed! ':''}${pPods.length?pPods.length+' pending. ':''}` +
      `Version: ${DATA.clusterVersion}`);
    return;
  }

  /* ── Generic list helper ──────────────────────────── */
  function listTable(label, arr, cols){
    if(!arr.length){ addOutput(raw, `No ${label} found${nsLabel}.`); return true; }
    let tbl = '<table class="term-table"><tr>' + cols.map(c=>`<td><b>${c.h}</b></td>`).join('') + '</tr>';
    arr.forEach(r=>{ tbl += '<tr>' + cols.map(c=>{ const v = c.fn(r); return `<td class="${c.cls?c.cls(r):''}${c.name?'t-name':''}">${v}</td>`; }).join('') + '</tr>'; });
    tbl += '</table>';
    addOutput(raw, `${arr.length} ${label}${nsLabel}:` + tbl);
    return true;
  }

  /* list pods */
  if(q.includes('list pod') || q.includes('show pod') || q.includes('get pod') || (q.includes('pod') && q.includes('list'))){
    listTable('pod(s)', filterNs(DATA.pods), [
      {h:'NAME', fn:p=>esc(p.name), name:true},
      {h:'NAMESPACE', fn:p=>esc(p.namespace)},
      {h:'STATUS', fn:p=>p.status, cls:p=>p.status==='Running'?'t-ok':(['Failed','Error','CrashLoopBackOff'].includes(p.status)?'t-fail':'t-warn')},
      {h:'NODE', fn:p=>esc(p.node||'-')}
    ]); return;
  }

  /* list services */
  if(q.includes('list svc') || q.includes('list service') || q.includes('show service') || q.includes('get service')){
    listTable('service(s)', filterNs(DATA.services), [
      {h:'NAME', fn:s=>esc(s.name), name:true}, {h:'NAMESPACE', fn:s=>esc(s.namespace)},
      {h:'TYPE', fn:s=>s.type}, {h:'PORTS', fn:s=>s.ports.map(p=>p.port+'/'+p.protocol).join(', ')}
    ]); return;
  }

  /* list deployments */
  if(q.includes('list deploy') || q.includes('show deploy') || q.includes('get deploy')){
    listTable('deployment(s)', filterNs(DATA.deployments), [
      {h:'NAME', fn:d=>esc(d.name), name:true}, {h:'NAMESPACE', fn:d=>esc(d.namespace)},
      {h:'READY', fn:d=>`${d.readyReplicas}/${d.replicas}`, cls:d=>d.readyReplicas===d.replicas?'t-ok':'t-warn'}
    ]); return;
  }

  /* list daemonsets */
  if(q.includes('list daemon') || q.includes('show daemon') || q.includes('get daemon') || q.includes('list ds')){
    listTable('daemonset(s)', filterNs(DS), [
      {h:'NAME', fn:d=>esc(d.name), name:true}, {h:'NAMESPACE', fn:d=>esc(d.namespace)},
      {h:'READY', fn:d=>`${d.ready}/${d.desired}`, cls:d=>d.ready===d.desired?'t-ok':'t-warn'}
    ]); return;
  }

  /* list statefulsets */
  if(q.includes('list stateful') || q.includes('show stateful') || q.includes('get stateful') || q.includes('list sts')){
    listTable('statefulset(s)', filterNs(STS), [
      {h:'NAME', fn:s=>esc(s.name), name:true}, {h:'NAMESPACE', fn:s=>esc(s.namespace)},
      {h:'READY', fn:s=>`${s.readyReplicas}/${s.replicas}`, cls:s=>s.readyReplicas===s.replicas?'t-ok':'t-warn'}
    ]); return;
  }

  /* list replicasets */
  if(q.includes('list replica') || q.includes('show replica') || q.includes('get replica') || q.includes('list rs')){
    listTable('replicaset(s)', filterNs(RS), [
      {h:'NAME', fn:r=>esc(r.name), name:true}, {h:'NAMESPACE', fn:r=>esc(r.namespace)},
      {h:'READY', fn:r=>`${r.readyReplicas}/${r.replicas}`}, {h:'OWNER', fn:r=>r.ownerKind||'-'}
    ]); return;
  }

  /* list ingresses */
  if(q.includes('list ingress') || q.includes('show ingress') || q.includes('get ingress')){
    listTable('ingress(es)', filterNs(ING), [
      {h:'NAME', fn:i=>esc(i.name), name:true}, {h:'NAMESPACE', fn:i=>esc(i.namespace)},
      {h:'RULES', fn:i=>i.rules.map(r=>`${r.host}${r.path}`).join(', ')||'-'}
    ]); return;
  }

  /* list configmaps */
  if(q.includes('list configmap') || q.includes('show configmap') || q.includes('get configmap') || q.includes('list cm')){
    listTable('configmap(s)', filterNs(CM), [
      {h:'NAME', fn:c=>esc(c.name), name:true}, {h:'NAMESPACE', fn:c=>esc(c.namespace)},
      {h:'KEYS', fn:c=>c.keys}
    ]); return;
  }

  /* list secrets */
  if(q.includes('list secret') || q.includes('show secret') || q.includes('get secret')){
    listTable('secret(s)', filterNs(SEC), [
      {h:'NAME', fn:s=>esc(s.name), name:true}, {h:'NAMESPACE', fn:s=>esc(s.namespace)},
      {h:'TYPE', fn:s=>s.type}, {h:'KEYS', fn:s=>s.keys}
    ]); return;
  }

  /* list pvcs */
  if(q.includes('list pvc') || q.includes('show pvc') || q.includes('get pvc') || q.includes('list volume') || q.includes('storage')){
    listTable('PVC(s)', filterNs(PVC), [
      {h:'NAME', fn:p=>esc(p.name), name:true}, {h:'NAMESPACE', fn:p=>esc(p.namespace)},
      {h:'STATUS', fn:p=>p.status, cls:p=>p.status==='Bound'?'t-ok':'t-warn'},
      {h:'CAPACITY', fn:p=>p.capacity}, {h:'CLASS', fn:p=>p.storageClass}
    ]); return;
  }

  /* list networkpolicies */
  if(q.includes('list network') || q.includes('show network') || q.includes('get network') || q.includes('list netpol') || q.includes('list np')){
    listTable('networkpolicy(ies)', filterNs(NP), [
      {h:'NAME', fn:n=>esc(n.name), name:true}, {h:'NAMESPACE', fn:n=>esc(n.namespace)},
      {h:'TYPES', fn:n=>n.policyTypes.join(', ')||'-'}
    ]); return;
  }

  /* list jobs */
  if(q.includes('list job') && !q.includes('cronjob') && !q.includes('cron')){
    listTable('job(s)', filterNs(JOB), [
      {h:'NAME', fn:j=>esc(j.name), name:true}, {h:'NAMESPACE', fn:j=>esc(j.namespace)},
      {h:'SUCCEEDED', fn:j=>j.succeeded, cls:j=>j.succeeded>0?'t-ok':''}, {h:'FAILED', fn:j=>j.failed, cls:j=>j.failed>0?'t-fail':''},
      {h:'ACTIVE', fn:j=>j.active}
    ]); return;
  }

  /* list cronjobs */
  if(q.includes('list cronjob') || q.includes('list cron') || q.includes('show cronjob') || q.includes('get cronjob')){
    listTable('cronjob(s)', filterNs(CJ), [
      {h:'NAME', fn:c=>esc(c.name), name:true}, {h:'NAMESPACE', fn:c=>esc(c.namespace)},
      {h:'SCHEDULE', fn:c=>c.schedule}, {h:'SUSPENDED', fn:c=>c.suspended?'Yes':'No'}
    ]); return;
  }

  /* list nodes */
  if(q.includes('list node') || q.includes('show node') || q.includes('get node')){
    listTable('node(s)', DATA.nodes, [
      {h:'NAME', fn:n=>esc(n.name), name:true}, {h:'ROLES', fn:n=>n.roles.join(', ')},
      {h:'CPU', fn:n=>n.cpu}, {h:'MEMORY', fn:n=>n.memory}
    ]); return;
  }

  /* list namespaces */
  if(q.includes('list ns') || q.includes('list namespace') || q.includes('show namespace') || q.includes('get namespace')){
    const nsData = DATA.namespaces.map(ns => ({name:ns,
      pods: DATA.pods.filter(p=>p.namespace===ns).length,
      svcs: DATA.services.filter(s=>s.namespace===ns).length,
      deps: DATA.deployments.filter(d=>d.namespace===ns).length,
      ds: DS.filter(d=>d.namespace===ns).length,
      sts: STS.filter(s=>s.namespace===ns).length
    }));
    listTable('namespace(s)', nsData, [
      {h:'NAMESPACE', fn:n=>esc(n.name), name:true}, {h:'PODS', fn:n=>n.pods},
      {h:'SVCS', fn:n=>n.svcs}, {h:'DEPLOYS', fn:n=>n.deps},
      {h:'DS', fn:n=>n.ds}, {h:'STS', fn:n=>n.sts}
    ]); return;
  }

  /* failed / error pods */
  if(q.includes('fail') || q.includes('error') || q.includes('crash')){
    if(!fPods.length){ addOutput(raw, 'KubeCraft AI: No failed or crashed pods detected. All systems nominal.'); return; }
    listTable('failed pod(s)', fPods, [
      {h:'NAME', fn:p=>esc(p.name), name:true}, {h:'NAMESPACE', fn:p=>esc(p.namespace)},
      {h:'STATUS', fn:p=>p.status, cls:()=>'t-fail'}
    ]); return;
  }

  /* pending pods */
  if(q.includes('pending') || q.includes('waiting') || q.includes('stuck')){
    if(!pPods.length){ addOutput(raw, 'KubeCraft AI: No pending pods. All pods are scheduled.'); return; }
    listTable('pending pod(s)', pPods, [
      {h:'NAME', fn:p=>esc(p.name), name:true}, {h:'NAMESPACE', fn:p=>esc(p.namespace)},
      {h:'STATUS', fn:p=>p.status, cls:()=>'t-warn'}
    ]); return;
  }

  /* ── Describe any resource ────────────────────────── */
  if(q.includes('describe') || q.includes('inspect')){
    const descMatch = q.match(/(?:describe|inspect)\s+(\S+)\s+(.+?)(?:\s+in\s+\S+)?$/);
    if(descMatch){
      const rType = descMatch[1], rName = descMatch[2].trim();
      const lookup = {
        pod: {arr:DATA.pods, render:d=>`Namespace: ${d.namespace}<br>Status: <span class="${d.status==='Running'?'t-ok':'t-fail'}">${d.status}</span><br>Node: ${d.node||'unscheduled'}<br>Labels: ${Object.entries(d.labels).map(([k,v])=>k+'='+v).join(', ')||'none'}`},
        svc: {arr:DATA.services, render:d=>`Namespace: ${d.namespace}<br>Type: ${d.type}<br>Ports: ${d.ports.map(p=>p.port+'/'+p.protocol).join(', ')}`},
        service: {arr:DATA.services, render:d=>`Namespace: ${d.namespace}<br>Type: ${d.type}<br>Ports: ${d.ports.map(p=>p.port+'/'+p.protocol).join(', ')}`},
        deploy: {arr:DATA.deployments, render:d=>`Namespace: ${d.namespace}<br>Replicas: ${d.readyReplicas}/${d.replicas}`},
        deployment: {arr:DATA.deployments, render:d=>`Namespace: ${d.namespace}<br>Replicas: ${d.readyReplicas}/${d.replicas}`},
        daemonset: {arr:DS, render:d=>`Namespace: ${d.namespace}<br>Ready: ${d.ready}/${d.desired}`},
        ds: {arr:DS, render:d=>`Namespace: ${d.namespace}<br>Ready: ${d.ready}/${d.desired}`},
        statefulset: {arr:STS, render:d=>`Namespace: ${d.namespace}<br>Replicas: ${d.readyReplicas}/${d.replicas}`},
        sts: {arr:STS, render:d=>`Namespace: ${d.namespace}<br>Replicas: ${d.readyReplicas}/${d.replicas}`},
        ingress: {arr:ING, render:d=>`Namespace: ${d.namespace}<br>Rules: ${d.rules.map(r=>r.host+r.path).join(', ')||'none'}`},
        configmap: {arr:CM, render:d=>`Namespace: ${d.namespace}<br>Keys: ${d.keys}`},
        cm: {arr:CM, render:d=>`Namespace: ${d.namespace}<br>Keys: ${d.keys}`},
        secret: {arr:SEC, render:d=>`Namespace: ${d.namespace}<br>Type: ${d.type}<br>Keys: ${d.keys}`},
        pvc: {arr:PVC, render:d=>`Namespace: ${d.namespace}<br>Status: ${d.status}<br>Capacity: ${d.capacity}<br>StorageClass: ${d.storageClass}`},
        networkpolicy: {arr:NP, render:d=>`Namespace: ${d.namespace}<br>Types: ${d.policyTypes.join(', ')}`},
        netpol: {arr:NP, render:d=>`Namespace: ${d.namespace}<br>Types: ${d.policyTypes.join(', ')}`},
        job: {arr:JOB, render:d=>`Namespace: ${d.namespace}<br>Succeeded: ${d.succeeded}<br>Failed: ${d.failed}<br>Active: ${d.active}`},
        cronjob: {arr:CJ, render:d=>`Namespace: ${d.namespace}<br>Schedule: ${d.schedule}<br>Suspended: ${d.suspended?'Yes':'No'}`},
      };
      const cfg = lookup[rType];
      if(cfg){
        const item = cfg.arr.find(r=>r.name.toLowerCase().includes(rName));
        if(item){ addOutput(raw, `<b>${esc(item.name)}</b> (${rType})<br>&nbsp; ${cfg.render(item)}`); return; }
        else { addOutput(raw, `${rType} "${rName}" not found.`, true); return; }
      }
    }
  }

  /* count resources */
  if(q.includes('count') || q.includes('how many')){
    const counts = [
      ['pods', filterNs(DATA.pods).length], ['services', filterNs(DATA.services).length],
      ['deployments', filterNs(DATA.deployments).length], ['daemonsets', filterNs(DS).length],
      ['statefulsets', filterNs(STS).length], ['replicasets', filterNs(RS).length],
      ['ingresses', filterNs(ING).length], ['configmaps', filterNs(CM).length],
      ['secrets', filterNs(SEC).length], ['pvcs', filterNs(PVC).length],
      ['networkpolicies', filterNs(NP).length], ['jobs', filterNs(JOB).length],
      ['cronjobs', filterNs(CJ).length], ['nodes', DATA.nodes.length],
      ['namespaces', DATA.namespaces.length]
    ];
    addOutput(raw, counts.map(([t,c])=>`<b>${c}</b> ${t}`).join(' &middot; ') + nsLabel);
    return;
  }

  /* summary */
  if(q.includes('summary') || q.includes('overview')){
    let tbl = '<table class="term-table"><tr><td><b>NS</b></td><td><b>Pods</b></td><td><b>Run</b></td><td><b>Svc</b></td><td><b>Dep</b></td><td><b>DS</b></td><td><b>STS</b></td><td><b>Ing</b></td><td><b>PVC</b></td><td><b>CM</b></td><td><b>Sec</b></td></tr>';
    DATA.namespaces.forEach(ns=>{
      const nP = DATA.pods.filter(p=>p.namespace===ns);
      tbl += `<tr><td class="t-name">${esc(ns)}</td><td>${nP.length}</td><td class="t-ok">${nP.filter(p=>p.status==='Running').length}</td>` +
        `<td>${DATA.services.filter(s=>s.namespace===ns).length}</td>` +
        `<td>${DATA.deployments.filter(d=>d.namespace===ns).length}</td>` +
        `<td>${DS.filter(d=>d.namespace===ns).length}</td>` +
        `<td>${STS.filter(s=>s.namespace===ns).length}</td>` +
        `<td>${ING.filter(i=>i.namespace===ns).length}</td>` +
        `<td>${PVC.filter(p=>p.namespace===ns).length}</td>` +
        `<td>${CM.filter(c=>c.namespace===ns).length}</td>` +
        `<td>${SEC.filter(s=>s.namespace===ns).length}</td></tr>`;
    });
    tbl += '</table>';
    addOutput(raw, `Cluster summary (${DATA.clusterVersion}):` + tbl);
    return;
  }

  /* fallback */
  addOutput(raw, `KubeCraft AI: I don't understand "${esc(raw)}". Type <b>help</b> to see available commands.`, true);
}

/* Wire up input */
termInput.addEventListener('keydown', e => {
  if(e.key === 'Enter'){ processQuery(termInput.value); termInput.value = ''; }
  else if(e.key === 'ArrowUp'){ e.preventDefault(); if(cmdHistory.length){ cmdIdx = Math.min(cmdIdx+1, cmdHistory.length-1); termInput.value = cmdHistory[cmdIdx]; }}
  else if(e.key === 'ArrowDown'){ e.preventDefault(); cmdIdx = Math.max(cmdIdx-1, -1); termInput.value = cmdIdx>=0 ? cmdHistory[cmdIdx] : ''; }
});
document.getElementById('term-clear').addEventListener('click', ()=>{ termHistory.innerHTML = ''; });
document.getElementById('term-expand').addEventListener('click', ()=>{
  const t = document.getElementById('terminal');
  t.classList.toggle('expanded');
  document.getElementById('term-expand').innerHTML = t.classList.contains('expanded') ? '&#9660;' : '&#9650;';
  renderer.setSize(window.innerWidth - parseInt(getComputedStyle(document.documentElement).getPropertyValue('--sidebar-w')),
    window.innerHeight - parseInt(getComputedStyle(document.documentElement).getPropertyValue('--header-h')) - document.getElementById('terminal').offsetHeight);
});
document.getElementById('term-body').addEventListener('click', (e)=>{ if(e.target.id !== 'term-input') termInput.focus(); });

/* Auto-run initial health check */
processQuery('Show me the health of my cluster');

/* ── Theme ───────────────────────────────────────── */
const THEME = {
  dark:  {bg:0x0a0e1a, ground:0x080c16, grid:0x151d2e, gridOp:0.3, fog:0.0006,
          ambient:1.4, dir:0.8, nsRing:0.35, nsFill:0.05, edgeOp:0.45,
          labelBg:'rgba(10,14,26,0.75)', labelText:'#e2e8f0'},
  light: {bg:0xf1f5f9, ground:0xe2e8f0, grid:0xcbd5e1, gridOp:0.2, fog:0.0003,
          ambient:2.4, dir:1.0, nsRing:0.4, nsFill:0.06, edgeOp:0.5,
          labelBg:'rgba(255,255,255,0.82)', labelText:'#0f172a'},
};
function T(){ return isDark ? THEME.dark : THEME.light; }

const CLR = {node:0x06b6d4, running:0x10b981, failed:0xf43f5e, pending:0xf59e0b,
  other:0x9ca3af, svc:0xf59e0b, deploy:0xa855f7, brand:0x2dd4bf,
  daemonset:0x3b82f6, statefulset:0xec4899, replicaset:0x8b5cf6,
  ingress:0x14b8a6, configmap:0x64748b, secret:0xeab308,
  pvc:0x0ea5e9, netpol:0xf97316, job:0x22d3ee, cronjob:0x34d399};
const CLR_HEX = {node:'#06b6d4', running:'#10b981', failed:'#f43f5e', pending:'#f59e0b',
  svc:'#f59e0b', deploy:'#a855f7', brand:'#2dd4bf',
  daemonset:'#3b82f6', statefulset:'#ec4899', replicaset:'#8b5cf6',
  ingress:'#14b8a6', configmap:'#64748b', secret:'#eab308',
  pvc:'#0ea5e9', netpol:'#f97316', job:'#22d3ee', cronjob:'#34d399'};
function podClr(s){
  if(s==='Running') return CLR.running;
  if(s==='Failed'||s==='Error'||s==='CrashLoopBackOff') return CLR.failed;
  if(s==='Pending'||s==='ContainerCreating') return CLR.pending;
  return CLR.other;
}
function podHex(s){
  if(s==='Running') return CLR_HEX.running;
  if(s==='Failed'||s==='Error'||s==='CrashLoopBackOff') return CLR_HEX.failed;
  if(s==='Pending'||s==='ContainerCreating') return CLR_HEX.pending;
  return '#9ca3af';
}

/* ── Sidebar: Namespace list ─────────────────────── */
const nsList = document.getElementById('ns-list');
function buildNsList(){
  nsList.innerHTML = '';
  const all = document.createElement('div');
  all.className = 'sb-item' + (activeNs==='__all__' ? ' active' : '');
  all.dataset.ns = '__all__';
  all.innerHTML = `<span class="sb-dot"></span>All`;
  nsList.appendChild(all);
  DATA.namespaces.forEach(ns => {
    const cnt = DATA.pods.filter(p=>p.namespace===ns).length;
    const el = document.createElement('div');
    el.className = 'sb-item' + (activeNs===ns ? ' active' : '');
    el.dataset.ns = ns;
    el.innerHTML = `<span class="sb-dot"></span>${ns}<span class="sb-count">${cnt}</span>`;
    nsList.appendChild(el);
  });
}
buildNsList();
nsList.addEventListener('click', e => {
  const item = e.target.closest('.sb-item'); if(!item) return;
  activeNs = item.dataset.ns;
  nsList.querySelectorAll('.sb-item').forEach(i => i.classList.toggle('active', i.dataset.ns===activeNs));
  applyFilter();
});

/* ── Sidebar: Filter buttons ─────────────────────── */
document.getElementById('filter-btns').addEventListener('click', e => {
  const btn = e.target.closest('.sb-btn'); if(!btn) return;
  activeFilter = btn.dataset.filter;
  document.querySelectorAll('#filter-btns .sb-btn').forEach(b => b.classList.toggle('active', b.dataset.filter===activeFilter));
  applyFilter();
});

/* ── Three.js scene ──────────────────────────────── */
const canvasEl = document.getElementById('canvas');
const scene = new THREE.Scene();
scene.background = new THREE.Color(T().bg);
scene.fog = new THREE.FogExp2(T().bg, T().fog);

const cW = ()=> window.innerWidth - 210;
const cH = ()=> window.innerHeight - 48 - document.getElementById('terminal').offsetHeight;
const camera = new THREE.PerspectiveCamera(50, cW()/cH(), 0.1, 3000);
camera.position.set(0, 80, 120);

const renderer = new THREE.WebGLRenderer({canvas: canvasEl, antialias: true});
renderer.setSize(cW(), cH());
renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
renderer.shadowMap.enabled = true;
renderer.shadowMap.type = THREE.PCFSoftShadowMap;
renderer.toneMapping = THREE.ACESFilmicToneMapping;
renderer.toneMappingExposure = 1.15;

const controls = new OrbitControls(camera, renderer.domElement);
controls.enableDamping = true;
controls.dampingFactor = 0.06;
controls.minDistance = 20;
controls.maxDistance = 350;
controls.maxPolarAngle = Math.PI / 2.05;

function smoothZoom(f){
  const dir = new THREE.Vector3().subVectors(camera.position, controls.target).normalize();
  const d = camera.position.distanceTo(controls.target);
  const nd = THREE.MathUtils.clamp(d*f, controls.minDistance, controls.maxDistance);
  animateCam(dir.multiplyScalar(nd).add(controls.target), null);
}
function animateCam(pos, tgt){
  const sP = camera.position.clone(), sT = controls.target.clone();
  const eP = pos ? new THREE.Vector3(pos.x,pos.y,pos.z) : sP.clone();
  const eT = tgt ? new THREE.Vector3(tgt.x,tgt.y,tgt.z) : sT.clone();
  let t = 0;
  (function step(){ t = Math.min(t+0.06, 1);
    const e = t<.5 ? 2*t*t : -1+(4-2*t)*t;
    camera.position.lerpVectors(sP,eP,e); controls.target.lerpVectors(sT,eT,e);
    controls.update(); if(t<1) requestAnimationFrame(step);
  })();
}

document.getElementById('zoomIn').addEventListener('click', ()=> smoothZoom(0.7));
document.getElementById('zoomOut').addEventListener('click', ()=> smoothZoom(1.4));
document.getElementById('viewReset').addEventListener('click', ()=> animateCam({x:0,y:80,z:120},{x:0,y:0,z:0}));

/* ── Lighting ────────────────────────────────────── */
const ambientLight = new THREE.AmbientLight(0xffffff, T().ambient);
scene.add(ambientLight);
const dirLight = new THREE.DirectionalLight(0xffffff, T().dir);
dirLight.position.set(50,80,40); dirLight.castShadow = true;
dirLight.shadow.mapSize.set(2048,2048); dirLight.shadow.camera.far = 300;
dirLight.shadow.camera.left = -120; dirLight.shadow.camera.right = 120;
dirLight.shadow.camera.top = 120; dirLight.shadow.camera.bottom = -120;
scene.add(dirLight);
scene.add(new THREE.HemisphereLight(0xffffff, 0x444444, 0.35));

/* ── Ground + Grid ───────────────────────────────── */
const groundMat = new THREE.MeshStandardMaterial({color:T().ground, roughness:.95, metalness:0});
const groundPlane = new THREE.Mesh(new THREE.PlaneGeometry(600,600), groundMat);
groundPlane.rotation.x = -Math.PI/2; groundPlane.position.y = -0.5; groundPlane.receiveShadow = true;
scene.add(groundPlane);
const gridHelper = new THREE.GridHelper(300,50,T().grid,T().grid);
gridHelper.material.transparent = true; gridHelper.material.opacity = T().gridOp;
gridHelper.position.y = -0.4; scene.add(gridHelper);

/* ── Labels ──────────────────────────────────────── */
const labelSprites = [];
function makeSprite(text, accent, size, isNs){
  const c = document.createElement('canvas');
  const W = 512, H = isNs ? 52 : 44;
  c.width = W; c.height = H;
  const ctx = c.getContext('2d');
  const fs = isNs ? 24 : 20;
  ctx.font = (isNs ? '700 ' : '500 ') + fs + 'px -apple-system,BlinkMacSystemFont,Inter,sans-serif';
  ctx.textAlign = 'center'; ctx.textBaseline = 'middle';
  const t = text.length > 26 ? text.slice(0,23)+'...' : text;
  const tw = Math.min(ctx.measureText(t).width + 20, W-8);
  const x0 = (W-tw)/2, rr = H/2-2;
  ctx.beginPath(); ctx.roundRect(x0,2,tw,H-4,rr);
  ctx.fillStyle = T().labelBg; ctx.fill();
  if(isNs){ ctx.strokeStyle = accent; ctx.lineWidth = 1.5; ctx.stroke(); }
  ctx.fillStyle = isNs ? accent : T().labelText;
  ctx.fillText(t, W/2, H/2+1);
  const tex = new THREE.CanvasTexture(c); tex.minFilter = THREE.LinearFilter;
  const mat = new THREE.SpriteMaterial({map:tex, transparent:true, depthTest:false, sizeAttenuation:true});
  const sp = new THREE.Sprite(mat);
  sp.scale.set(size||12, (H/W)*(size||12), 1);
  sp.userData._labelInfo = {text, accent, size, isNs, canvas:c, texture:tex};
  labelSprites.push(sp); return sp;
}
function refreshLabels(){
  labelSprites.forEach(sp => {
    const i = sp.userData._labelInfo; if(!i) return;
    const c = i.canvas, ctx = c.getContext('2d'), W = c.width, H = c.height;
    const fs = i.isNs ? 24 : 20;
    ctx.clearRect(0,0,W,H);
    ctx.font = (i.isNs ? '700 ' : '500 ') + fs + 'px -apple-system,BlinkMacSystemFont,Inter,sans-serif';
    ctx.textAlign = 'center'; ctx.textBaseline = 'middle';
    const t = i.text.length > 26 ? i.text.slice(0,23)+'...' : i.text;
    const tw = Math.min(ctx.measureText(t).width+20,W-8);
    const x0 = (W-tw)/2, rr = H/2-2;
    ctx.beginPath(); ctx.roundRect(x0,2,tw,H-4,rr);
    ctx.fillStyle = T().labelBg; ctx.fill();
    if(i.isNs){ ctx.strokeStyle = i.accent; ctx.lineWidth = 1.5; ctx.stroke(); }
    ctx.fillStyle = i.isNs ? i.accent : T().labelText;
    ctx.fillText(t, W/2, H/2+1);
    i.texture.needsUpdate = true;
  });
}

/* ── Concentric ring layout ──────────────────────── */
const nsPodCounts = {};
DATA.namespaces.forEach(ns => { nsPodCounts[ns] = DATA.pods.filter(p=>p.namespace===ns).length; });
const sortedNs = [...DATA.namespaces].sort((a,b)=> nsPodCounts[b]-nsPodCounts[a]);
const nsRingMap = {};
const BASE_R = 22, RING_GAP = 18;
sortedNs.forEach((ns, i) => { nsRingMap[ns] = BASE_R + i * RING_GAP; });

const clickables = [], allObj = [], edges = [];
const nsRings = [], nsDiscs = [];
const nsColors = ['#2dd4bf','#06b6d4','#818cf8','#f59e0b','#a855f7','#f43f5e','#10b981','#ec4899'];

/* ── Namespace concentric rings ──────────────────── */
sortedNs.forEach((ns, i) => {
  const r = nsRingMap[ns];
  const c = nsColors[i % nsColors.length];
  const cHex = parseInt(c.replace('#',''), 16);
  const geo = new THREE.RingGeometry(r-0.3, r+0.3, 128);
  const mat = new THREE.MeshBasicMaterial({color:cHex, transparent:true, opacity:T().nsRing, side:THREE.DoubleSide});
  const ring = new THREE.Mesh(geo, mat); ring.rotation.x = -Math.PI/2; ring.position.y = 0.02;
  ring.userData = {ns, noClick:true}; scene.add(ring); allObj.push(ring); nsRings.push({mesh:ring, color:cHex});

  const dGeo = new THREE.RingGeometry(0.01, r-0.3, 128);
  const dMat = new THREE.MeshBasicMaterial({color:cHex, transparent:true, opacity:T().nsFill, side:THREE.DoubleSide});
  const disc = new THREE.Mesh(dGeo, dMat); disc.rotation.x = -Math.PI/2; disc.position.y = 0.01;
  disc.userData = {ns, noClick:true}; scene.add(disc); allObj.push(disc); nsDiscs.push({mesh:disc, color:cHex});

  const lbl = makeSprite(ns, c, 16, true);
  const la = -Math.PI/2 + i*0.35;
  lbl.position.set(Math.cos(la)*(r+3), 1.2, Math.sin(la)*(r+3));
  lbl.userData = {ns, noClick:true}; scene.add(lbl); allObj.push(lbl);
});

/* ── Nodes — cubes at center ─────────────────────── */
DATA.nodes.forEach((node, i) => {
  const geo = new THREE.BoxGeometry(4, 4, 4);
  const mat = new THREE.MeshPhysicalMaterial({color:CLR.node, metalness:.3, roughness:.4, transparent:true, opacity:.92,
    emissive:CLR.node, emissiveIntensity:0.08});
  const mesh = new THREE.Mesh(geo, mat); mesh.castShadow = true;
  const a = (i/Math.max(DATA.nodes.length,1)) * Math.PI*2;
  const nr = Math.min(BASE_R*0.4, 8);
  mesh.position.set(Math.cos(a)*nr, 2, Math.sin(a)*nr);
  mesh.userData = {type:'node', data:node, ns:'__all__'};
  scene.add(mesh);
  const lbl = makeSprite(node.name, CLR_HEX.node, 12, false);
  lbl.position.set(mesh.position.x, 5.5, mesh.position.z);
  lbl.userData = {ns:'__all__', noClick:true};
  scene.add(lbl); allObj.push(mesh, lbl); clickables.push(mesh);
});

/* ── Place resources on rings ────────────────────── */
const podMeshes = {}, svcMeshes = {}, depMeshes = {};
const dsMeshes = {}, stsMeshes = {}, rsMeshes = {}, ingMeshes = {};
const cmMeshes = {}, secMeshes = {}, pvcMeshes = {}, npMeshes = {};
const jobMeshes = {}, cjMeshes = {};
const nsItemIdx = {};
DATA.namespaces.forEach(ns => { nsItemIdx[ns] = 0; });

const nsTotalItems = {};
const allResArrays = [DATA.pods, DATA.services, DATA.deployments,
  DATA.daemonsets||[], DATA.statefulsets||[], DATA.replicasets||[],
  DATA.ingresses||[], DATA.configmaps||[], DATA.secrets||[],
  DATA.pvcs||[], DATA.networkpolicies||[], DATA.jobs||[], DATA.cronjobs||[]];
DATA.namespaces.forEach(ns => {
  nsTotalItems[ns] = allResArrays.reduce((sum, arr) => sum + arr.filter(r=>r.namespace===ns).length, 0);
});

/* Helper: place a resource mesh on a namespace ring */
function placeOnRing(ns, rOff, y) {
  const r = nsRingMap[ns]; if(r===undefined) return null;
  const total = nsTotalItems[ns] || 1;
  const idx = nsItemIdx[ns]++;
  const a = (idx / total) * Math.PI * 2 + 0.1;
  return {x: Math.cos(a)*(r+rOff), y, z: Math.sin(a)*(r+rOff)};
}

/* Pods — spheres on the ring */
DATA.pods.forEach(pod => {
  const ns = pod.namespace; const p = placeOnRing(ns, 0, 2); if(!p) return;
  const geo = new THREE.SphereGeometry(1.2, 18, 12);
  const mat = new THREE.MeshPhysicalMaterial({color:podClr(pod.status), metalness:.15, roughness:.45,
    transparent:true, opacity:.94, emissive:podClr(pod.status), emissiveIntensity:0.1});
  const mesh = new THREE.Mesh(geo, mat); mesh.castShadow = true;
  mesh.position.set(p.x, p.y, p.z);
  mesh.userData = {type:'pod', data:pod, ns};
  scene.add(mesh); allObj.push(mesh); clickables.push(mesh);
  podMeshes[`${ns}/${pod.name}`] = mesh;
  const lbl = makeSprite(pod.name.replace(/^(.{16}).+/, '$1…'), podHex(pod.status), 10, false);
  lbl.position.set(p.x, p.y+2.5, p.z);
  lbl.userData = {ns, noClick:true, _resType:'pod'}; scene.add(lbl); allObj.push(lbl);
});

/* Services — octahedrons slightly inside ring */
DATA.services.forEach(svc => {
  const ns = svc.namespace; const p = placeOnRing(ns, -3, 3); if(!p) return;
  const geo = new THREE.OctahedronGeometry(1.6, 0);
  const mat = new THREE.MeshPhysicalMaterial({color:CLR.svc, metalness:.3, roughness:.35,
    transparent:true, opacity:.9, emissive:CLR.svc, emissiveIntensity:0.1});
  const mesh = new THREE.Mesh(geo, mat); mesh.castShadow = true;
  mesh.position.set(p.x, p.y, p.z);
  mesh.userData = {type:'service', data:svc, ns};
  scene.add(mesh); allObj.push(mesh); clickables.push(mesh);
  svcMeshes[`${ns}/${svc.name}`] = mesh;
  const lbl = makeSprite(svc.name, CLR_HEX.svc, 10, false);
  lbl.position.set(p.x, p.y+2.8, p.z);
  lbl.userData = {ns, noClick:true, _resType:'service'}; scene.add(lbl); allObj.push(lbl);
});

/* Deployments — hexagonal prisms outside ring */
DATA.deployments.forEach(dep => {
  const ns = dep.namespace; const p = placeOnRing(ns, 3, 2); if(!p) return;
  const geo = new THREE.CylinderGeometry(1.8, 1.8, 1.8, 6);
  const mat = new THREE.MeshPhysicalMaterial({color:CLR.deploy, metalness:.2, roughness:.45,
    transparent:true, opacity:.9, emissive:CLR.deploy, emissiveIntensity:0.08});
  const mesh = new THREE.Mesh(geo, mat); mesh.castShadow = true;
  mesh.position.set(p.x, p.y, p.z);
  mesh.userData = {type:'deployment', data:dep, ns};
  scene.add(mesh); allObj.push(mesh); clickables.push(mesh);
  depMeshes[`${ns}/${dep.name}`] = mesh;
});

/* DaemonSets — diamond (double cone) */
(DATA.daemonsets||[]).forEach(ds => {
  const ns = ds.namespace; const p = placeOnRing(ns, 4, 2.5); if(!p) return;
  const geo = new THREE.OctahedronGeometry(1.4, 0);
  const mat = new THREE.MeshPhysicalMaterial({color:CLR.daemonset, metalness:.25, roughness:.4,
    transparent:true, opacity:.9, emissive:CLR.daemonset, emissiveIntensity:0.1});
  const mesh = new THREE.Mesh(geo, mat); mesh.castShadow = true;
  mesh.position.set(p.x, p.y, p.z); mesh.rotation.y = Math.PI/4;
  mesh.userData = {type:'daemonset', data:ds, ns};
  scene.add(mesh); allObj.push(mesh); clickables.push(mesh);
  dsMeshes[`${ns}/${ds.name}`] = mesh;
  const lbl = makeSprite(ds.name.replace(/^(.{16}).+/, '$1…'), CLR_HEX.daemonset, 10, false);
  lbl.position.set(p.x, p.y+2.5, p.z);
  lbl.userData = {ns, noClick:true, _resType:'daemonset'}; scene.add(lbl); allObj.push(lbl);
});

/* StatefulSets — tall cylinder */
(DATA.statefulsets||[]).forEach(ss => {
  const ns = ss.namespace; const p = placeOnRing(ns, -4, 2); if(!p) return;
  const geo = new THREE.CylinderGeometry(1.2, 1.2, 3, 12);
  const mat = new THREE.MeshPhysicalMaterial({color:CLR.statefulset, metalness:.3, roughness:.35,
    transparent:true, opacity:.9, emissive:CLR.statefulset, emissiveIntensity:0.1});
  const mesh = new THREE.Mesh(geo, mat); mesh.castShadow = true;
  mesh.position.set(p.x, p.y, p.z);
  mesh.userData = {type:'statefulset', data:ss, ns};
  scene.add(mesh); allObj.push(mesh); clickables.push(mesh);
  stsMeshes[`${ns}/${ss.name}`] = mesh;
  const lbl = makeSprite(ss.name.replace(/^(.{16}).+/, '$1…'), CLR_HEX.statefulset, 10, false);
  lbl.position.set(p.x, p.y+3.5, p.z);
  lbl.userData = {ns, noClick:true, _resType:'statefulset'}; scene.add(lbl); allObj.push(lbl);
});

/* ReplicaSets — small pentagon prism (hidden if owned by a Deployment) */
(DATA.replicasets||[]).forEach(rs => {
  if(rs.ownerKind === 'Deployment') return;
  const ns = rs.namespace; const p = placeOnRing(ns, 2, 1.8); if(!p) return;
  const geo = new THREE.CylinderGeometry(1.3, 1.3, 1.2, 5);
  const mat = new THREE.MeshPhysicalMaterial({color:CLR.replicaset, metalness:.2, roughness:.45,
    transparent:true, opacity:.85, emissive:CLR.replicaset, emissiveIntensity:0.08});
  const mesh = new THREE.Mesh(geo, mat); mesh.castShadow = true;
  mesh.position.set(p.x, p.y, p.z);
  mesh.userData = {type:'replicaset', data:rs, ns};
  scene.add(mesh); allObj.push(mesh); clickables.push(mesh);
  rsMeshes[`${ns}/${rs.name}`] = mesh;
});

/* Ingresses — flat wide arrow-like prism */
(DATA.ingresses||[]).forEach(ing => {
  const ns = ing.namespace; const p = placeOnRing(ns, -5, 3.5); if(!p) return;
  const geo = new THREE.ConeGeometry(1.6, 1.2, 4);
  const mat = new THREE.MeshPhysicalMaterial({color:CLR.ingress, metalness:.3, roughness:.3,
    transparent:true, opacity:.9, emissive:CLR.ingress, emissiveIntensity:0.12});
  const mesh = new THREE.Mesh(geo, mat); mesh.castShadow = true;
  mesh.position.set(p.x, p.y, p.z); mesh.rotation.z = Math.PI;
  mesh.userData = {type:'ingress', data:ing, ns};
  scene.add(mesh); allObj.push(mesh); clickables.push(mesh);
  ingMeshes[`${ns}/${ing.name}`] = mesh;
  const lbl = makeSprite(ing.name.replace(/^(.{16}).+/, '$1…'), CLR_HEX.ingress, 10, false);
  lbl.position.set(p.x, p.y+2, p.z);
  lbl.userData = {ns, noClick:true, _resType:'ingress'}; scene.add(lbl); allObj.push(lbl);
});

/* ConfigMaps — small flat disc */
(DATA.configmaps||[]).forEach(cm => {
  const ns = cm.namespace; const p = placeOnRing(ns, 5, 1); if(!p) return;
  const geo = new THREE.CylinderGeometry(0.9, 0.9, 0.4, 16);
  const mat = new THREE.MeshPhysicalMaterial({color:CLR.configmap, metalness:.1, roughness:.6,
    transparent:true, opacity:.75, emissive:CLR.configmap, emissiveIntensity:0.06});
  const mesh = new THREE.Mesh(geo, mat); mesh.castShadow = true;
  mesh.position.set(p.x, p.y, p.z);
  mesh.userData = {type:'configmap', data:cm, ns};
  scene.add(mesh); allObj.push(mesh); clickables.push(mesh);
  cmMeshes[`${ns}/${cm.name}`] = mesh;
});

/* Secrets — small tetrahedron with glow */
(DATA.secrets||[]).forEach(sec => {
  const ns = sec.namespace; const p = placeOnRing(ns, -2, 1.5); if(!p) return;
  const geo = new THREE.TetrahedronGeometry(0.9, 0);
  const mat = new THREE.MeshPhysicalMaterial({color:CLR.secret, metalness:.4, roughness:.3,
    transparent:true, opacity:.8, emissive:CLR.secret, emissiveIntensity:0.15});
  const mesh = new THREE.Mesh(geo, mat); mesh.castShadow = true;
  mesh.position.set(p.x, p.y, p.z);
  mesh.userData = {type:'secret', data:sec, ns};
  scene.add(mesh); allObj.push(mesh); clickables.push(mesh);
  secMeshes[`${ns}/${sec.name}`] = mesh;
});

/* PVCs — torus (ring shape, symbolizing storage) */
(DATA.pvcs||[]).forEach(pvc => {
  const ns = pvc.namespace; const p = placeOnRing(ns, 6, 2); if(!p) return;
  const geo = new THREE.TorusGeometry(1, 0.4, 10, 16);
  const mat = new THREE.MeshPhysicalMaterial({color:CLR.pvc, metalness:.3, roughness:.35,
    transparent:true, opacity:.9, emissive:CLR.pvc, emissiveIntensity:0.1});
  const mesh = new THREE.Mesh(geo, mat); mesh.castShadow = true;
  mesh.position.set(p.x, p.y, p.z); mesh.rotation.x = Math.PI/2;
  mesh.userData = {type:'pvc', data:pvc, ns};
  scene.add(mesh); allObj.push(mesh); clickables.push(mesh);
  pvcMeshes[`${ns}/${pvc.name}`] = mesh;
  const lbl = makeSprite(pvc.name.replace(/^(.{16}).+/, '$1…'), CLR_HEX.pvc, 10, false);
  lbl.position.set(p.x, p.y+2, p.z);
  lbl.userData = {ns, noClick:true, _resType:'pvc'}; scene.add(lbl); allObj.push(lbl);
});

/* NetworkPolicies — dodecahedron (complex, security) */
(DATA.networkpolicies||[]).forEach(np => {
  const ns = np.namespace; const p = placeOnRing(ns, -6, 2.5); if(!p) return;
  const geo = new THREE.DodecahedronGeometry(1.1, 0);
  const mat = new THREE.MeshPhysicalMaterial({color:CLR.netpol, metalness:.25, roughness:.4,
    transparent:true, opacity:.88, emissive:CLR.netpol, emissiveIntensity:0.1});
  const mesh = new THREE.Mesh(geo, mat); mesh.castShadow = true;
  mesh.position.set(p.x, p.y, p.z);
  mesh.userData = {type:'networkpolicy', data:np, ns};
  scene.add(mesh); allObj.push(mesh); clickables.push(mesh);
  npMeshes[`${ns}/${np.name}`] = mesh;
  const lbl = makeSprite(np.name.replace(/^(.{16}).+/, '$1…'), CLR_HEX.netpol, 10, false);
  lbl.position.set(p.x, p.y+2.5, p.z);
  lbl.userData = {ns, noClick:true, _resType:'networkpolicy'}; scene.add(lbl); allObj.push(lbl);
});

/* Jobs — icosahedron (many-faceted, work units) */
(DATA.jobs||[]).forEach(j => {
  const ns = j.namespace; const p = placeOnRing(ns, 2, 2.2); if(!p) return;
  const geo = new THREE.IcosahedronGeometry(1, 0);
  const c = j.succeeded > 0 ? CLR.job : (j.failed > 0 ? CLR.failed : CLR.pending);
  const mat = new THREE.MeshPhysicalMaterial({color:c, metalness:.2, roughness:.4,
    transparent:true, opacity:.88, emissive:c, emissiveIntensity:0.1});
  const mesh = new THREE.Mesh(geo, mat); mesh.castShadow = true;
  mesh.position.set(p.x, p.y, p.z);
  mesh.userData = {type:'job', data:j, ns};
  scene.add(mesh); allObj.push(mesh); clickables.push(mesh);
  jobMeshes[`${ns}/${j.name}`] = mesh;
});

/* CronJobs — torus knot (cyclic) */
(DATA.cronjobs||[]).forEach(cj => {
  const ns = cj.namespace; const p = placeOnRing(ns, -2, 2.2); if(!p) return;
  const geo = new THREE.TorusKnotGeometry(0.8, 0.25, 48, 8, 2, 3);
  const mat = new THREE.MeshPhysicalMaterial({color:CLR.cronjob, metalness:.2, roughness:.4,
    transparent:true, opacity:.88, emissive:CLR.cronjob, emissiveIntensity:0.1});
  const mesh = new THREE.Mesh(geo, mat); mesh.castShadow = true;
  mesh.position.set(p.x, p.y, p.z);
  mesh.userData = {type:'cronjob', data:cj, ns};
  scene.add(mesh); allObj.push(mesh); clickables.push(mesh);
  cjMeshes[`${ns}/${cj.name}`] = mesh;
});

/* ── Edges ───────────────────────────────────────── */
function addEdge(from, to, color, dashed){
  const mid = from.position.clone().lerp(to.position.clone(), 0.5);
  mid.y += 3;
  const curve = new THREE.QuadraticBezierCurve3(from.position.clone(), mid, to.position.clone());
  const pts = curve.getPoints(20);
  const geo = new THREE.BufferGeometry().setFromPoints(pts);
  const mat = dashed
    ? new THREE.LineDashedMaterial({color, transparent:true, opacity:T().edgeOp, dashSize:.8, gapSize:.4})
    : new THREE.LineBasicMaterial({color, transparent:true, opacity:T().edgeOp});
  const line = new THREE.Line(geo, mat);
  if(dashed) line.computeLineDistances();
  line.userData = {ns:from.userData.ns, noClick:true};
  scene.add(line); allObj.push(line); edges.push(line);
}

/* Edges: owner -> pod by label selector */
function connectSelectorToPods(ownerArr, meshMap, color, dashed) {
  (ownerArr||[]).forEach(owner => {
    const om = meshMap[`${owner.namespace}/${owner.name}`]; if(!om) return;
    if(!owner.selector || !Object.keys(owner.selector).length) return;
    DATA.pods.forEach(pod => {
      if(pod.namespace !== owner.namespace) return;
      if(!Object.entries(owner.selector).every(([k,v])=> pod.labels[k]===v)) return;
      const pm = podMeshes[`${pod.namespace}/${pod.name}`];
      if(pm) addEdge(om, pm, color, dashed);
    });
  });
}
connectSelectorToPods(DATA.deployments, depMeshes, CLR.deploy, false);
connectSelectorToPods(DATA.services, svcMeshes, CLR.svc, true);
connectSelectorToPods(DATA.daemonsets||[], dsMeshes, CLR.daemonset, false);
connectSelectorToPods(DATA.statefulsets||[], stsMeshes, CLR.statefulset, false);

/* Edges: ingress -> service */
(DATA.ingresses||[]).forEach(ing => {
  const im = ingMeshes[`${ing.namespace}/${ing.name}`]; if(!im) return;
  DATA.services.forEach(svc => {
    if(svc.namespace !== ing.namespace) return;
    const sm = svcMeshes[`${svc.namespace}/${svc.name}`];
    if(sm) addEdge(im, sm, CLR.ingress, true);
  });
});

/* ── Theme toggle ────────────────────────────────── */
const themeDark = document.getElementById('themeDark');
const themeLight = document.getElementById('themeLight');
function setTheme(dark){
  isDark = dark;
  document.body.classList.toggle('light', !isDark);
  themeDark.className = 'sb-btn' + (isDark?' active':'');
  themeLight.className = 'sb-btn' + (!isDark?' active':'');
  themeDark.textContent = isDark ? 'Dark [Active]' : 'Dark';
  themeLight.textContent = !isDark ? 'Light [Active]' : 'Light';
  const t = T();
  scene.background.set(t.bg); scene.fog.color.set(t.bg); scene.fog.density = t.fog;
  gridHelper.material.color.set(t.grid); gridHelper.material.opacity = t.gridOp;
  groundPlane.material.color.set(t.ground);
  ambientLight.intensity = t.ambient; dirLight.intensity = t.dir;
  nsRings.forEach(r=>{ r.mesh.material.opacity = t.nsRing; });
  nsDiscs.forEach(d=>{ d.mesh.material.opacity = t.nsFill; });
  edges.forEach(e=>{ e.material.opacity = t.edgeOp; });
  refreshLabels();
}
themeDark.addEventListener('click', ()=> setTheme(true));
themeLight.addEventListener('click', ()=> setTheme(false));

/* ── Filtering ───────────────────────────────────── */
function applyFilter(){
  const q = document.getElementById('search').value.toLowerCase();
  allObj.forEach(m => {
    const mns = m.userData.ns;
    let nsOk = activeNs==='__all__' || mns==='__all__' || mns===activeNs;
    let typeOk = true;
    if(activeFilter!=='all'){
      if(m.userData.type) typeOk = m.userData.type === activeFilter;
      else if(m.userData._resType) typeOk = m.userData._resType === activeFilter;
      else if(m.userData.noClick) typeOk = true;
    }
    let searchOk = true;
    if(q && m.userData.data) searchOk = (m.userData.data.name||'').toLowerCase().includes(q);
    m.visible = nsOk && typeOk && searchOk;
  });
}
document.getElementById('search').addEventListener('input', applyFilter);

/* ── Hover tooltip ───────────────────────────────── */
const tooltip = document.getElementById('tooltip');
const raycaster = new THREE.Raycaster();
const mouse = new THREE.Vector2();
const canvasRect = ()=> canvasEl.getBoundingClientRect();

canvasEl.addEventListener('mousemove', e => {
  const rect = canvasRect();
  mouse.x = ((e.clientX - rect.left) / rect.width) * 2 - 1;
  mouse.y = -((e.clientY - rect.top) / rect.height) * 2 + 1;
  raycaster.setFromCamera(mouse, camera);
  const hits = raycaster.intersectObjects(clickables).filter(h=>h.object.visible);
  if(hits.length > 0){
    const d = hits[0].object.userData.data;
    tooltip.style.display = 'block';
    tooltip.style.left = (e.clientX+14)+'px'; tooltip.style.top = (e.clientY-10)+'px';
    tooltip.innerHTML = `<b style="text-transform:capitalize">${hits[0].object.userData.type}</b> &middot; ${d.name}`;
    canvasEl.style.cursor = 'pointer';
  } else { tooltip.style.display = 'none'; canvasEl.style.cursor = 'default'; }
});

/* ── Click inspect ───────────────────────────────── */
canvasEl.addEventListener('click', e => {
  const rect = canvasRect();
  mouse.x = ((e.clientX - rect.left) / rect.width) * 2 - 1;
  mouse.y = -((e.clientY - rect.top) / rect.height) * 2 + 1;
  raycaster.setFromCamera(mouse, camera);
  const hits = raycaster.intersectObjects(clickables).filter(h=>h.object.visible);
  if(!hits.length){document.getElementById('info').style.display='none'; return;}
  const obj = hits[0].object, d = obj.userData.data, typ = obj.userData.type;
  const badges = {node:CLR_HEX.node, pod:podHex(d.status||'Running'), deployment:CLR_HEX.deploy, service:CLR_HEX.svc,
    daemonset:CLR_HEX.daemonset, statefulset:CLR_HEX.statefulset, replicaset:CLR_HEX.replicaset,
    ingress:CLR_HEX.ingress, configmap:CLR_HEX.configmap, secret:CLR_HEX.secret,
    pvc:CLR_HEX.pvc, networkpolicy:CLR_HEX.netpol, job:CLR_HEX.job, cronjob:CLR_HEX.cronjob};
  document.getElementById('infoTitle').innerHTML =
    `${d.name}<span class="type-badge" style="background:${badges[typ]||'#9ca3af'}">${typ}</span>`;
  const R = (l,v) => `<div class="row"><span class="label">${l}</span><span class="value">${v}</span></div>`;
  let body = '';
  if(typ==='node'){
    body = R('Roles',d.roles.join(', '))+R('CPU',d.cpu)+R('Memory',d.memory);
  } else if(typ==='pod'){
    body = R('Namespace',d.namespace)+R('Status',`<span style="color:${podHex(d.status)}">${d.status}</span>`)+R('Node',d.node||'unscheduled');
  } else if(typ==='deployment'){
    body = R('Namespace',d.namespace)+R('Replicas',`${d.readyReplicas}/${d.replicas}`);
  } else if(typ==='service'){
    body = R('Namespace',d.namespace)+R('Type',d.type)+R('Ports',d.ports.map(p=>p.port+'/'+p.protocol).join(', '));
  } else if(typ==='daemonset'){
    body = R('Namespace',d.namespace)+R('Ready',`${d.ready}/${d.desired}`);
  } else if(typ==='statefulset'){
    body = R('Namespace',d.namespace)+R('Replicas',`${d.readyReplicas}/${d.replicas}`);
  } else if(typ==='replicaset'){
    body = R('Namespace',d.namespace)+R('Replicas',`${d.readyReplicas}/${d.replicas}`)+R('Owner',d.ownerKind||'none');
  } else if(typ==='ingress'){
    body = R('Namespace',d.namespace)+R('Rules',d.rules.map(r=>`${r.host}${r.path}`).join(', ')||'none');
  } else if(typ==='configmap'){
    body = R('Namespace',d.namespace)+R('Keys',d.keys);
  } else if(typ==='secret'){
    body = R('Namespace',d.namespace)+R('Type',d.type)+R('Keys',d.keys);
  } else if(typ==='pvc'){
    body = R('Namespace',d.namespace)+R('Status',d.status)+R('Capacity',d.capacity)+R('StorageClass',d.storageClass);
  } else if(typ==='networkpolicy'){
    body = R('Namespace',d.namespace)+R('Types',d.policyTypes.join(', ')||'none');
  } else if(typ==='job'){
    body = R('Namespace',d.namespace)+R('Succeeded',d.succeeded)+R('Failed',d.failed)+R('Active',d.active);
  } else if(typ==='cronjob'){
    body = R('Namespace',d.namespace)+R('Schedule',d.schedule)+R('Suspended',d.suspended?'Yes':'No');
  }
  document.getElementById('infoBody').innerHTML = body;
  document.getElementById('info').style.display = 'block';
});

/* ── Animation ───────────────────────────────────── */
const podArr = Object.values(podMeshes);
let time = 0;

window.addEventListener('resize', () => {
  camera.aspect = cW()/cH(); camera.updateProjectionMatrix();
  renderer.setSize(cW(), cH());
});

(function animate(){
  requestAnimationFrame(animate);
  time += 0.008;
  podArr.forEach((m,i)=>{ m.position.y = 2 + Math.sin(time + i*0.7)*0.25; });
  controls.update(); renderer.render(scene, camera);
})();
</script>
</body>
</html>"""


def render_3d_topology() -> tuple[str, str]:
    """Generate a 3D interactive cluster topology HTML file.

    Writes under KUBECRAFT_OUTPUT_DIR when set and writable; otherwise falls back to
    the process temp directory so the tool still succeeds without a host mount.

    Returns (summary_text, html_content) so callers can embed the HTML in MCP
    EmbeddedResource responses.
    """
    data = _collect_cluster_data()
    data_json = json.dumps(data, separators=(",", ":"))
    html = _HTML_TEMPLATE.replace("__CLUSTER_DATA__", data_json)

    ts = time.strftime("%Y%m%d-%H%M%S")
    filename = f"topology-3d-{ts}.html"

    path: Path | None = None
    candidates: list[str] = []
    if OUTPUT_DIR:
        candidates.append(OUTPUT_DIR)
    candidates.append(tempfile.gettempdir())

    last_err: OSError | None = None
    for out_dir in candidates:
        try:
            out = Path(out_dir)
            out.mkdir(parents=True, exist_ok=True)
            candidate = out / filename
            candidate.write_text(html, encoding="utf-8")
            path = candidate
            logger.info("Saved 3D topology to %s", path)
            break
        except OSError as exc:
            last_err = exc
            logger.warning("Could not write 3D topology to %s: %s", out_dir, exc)

    if path is None:
        raise OSError(
            f"Could not save 3D topology HTML ({last_err}). "
            "Fix permissions on KUBECRAFT_OUTPUT_DIR or use a writable temp directory."
        ) from last_err

    # Auto-open in the user's default browser
    try:
        file_url = path.as_uri()
        webbrowser.open(file_url)
        logger.info("Opened 3D topology in browser: %s", file_url)
        browser_opened = True
    except Exception as exc:
        logger.warning("Could not auto-open browser: %s", exc)
        browser_opened = False

    res_counts = (
        f"{len(data['nodes'])} nodes, {len(data['pods'])} pods, "
        f"{len(data['services'])} services, {len(data['deployments'])} deployments, "
        f"{len(data['daemonsets'])} daemonsets, {len(data['statefulsets'])} statefulsets, "
        f"{len(data['replicasets'])} replicasets, {len(data['ingresses'])} ingresses, "
        f"{len(data['configmaps'])} configmaps, {len(data['secrets'])} secrets, "
        f"{len(data['pvcs'])} pvcs, {len(data['networkpolicies'])} networkpolicies, "
        f"{len(data['jobs'])} jobs, {len(data['cronjobs'])} cronjobs"
    )
    summary_parts = [
        f"## 3D Cluster Topology",
        f"Generated interactive 3D viewer with {res_counts} "
        f"across {len(data['namespaces'])} namespaces.",
        f"",
        f"**File saved to:** {path}",
    ]

    if browser_opened:
        summary_parts.append("**Opened automatically in your default browser.**")
    else:
        summary_parts.append("Open this file in any web browser to explore the 3D topology.")

    summary_parts.extend([
        f"",
        f"Features: orbit/zoom/pan, namespace filtering, resource type filtering, search, "
        f"click-to-inspect, hover tooltips, dark/light theme toggle, interactive AI terminal.",
    ])

    if VIEWER_BIND:
        try:
            viewer_url = _register_viewer_route(path)
        except Exception as exc:
            logger.warning("Could not register HTTP topology viewer: %s", exc)
            summary_parts.extend(
                [
                    "",
                    f"HTTP viewer unavailable: {exc}",
                    "Set KUBECRAFT_VIEWER_BIND to a valid localhost bind, e.g. 127.0.0.1:0.",
                ]
            )
        else:
            if viewer_url:
                summary_parts.extend(
                    [
                        "",
                        f"**Viewer URL:** {viewer_url}",
                        "Open this URL while the Kubecraft MCP process is still running.",
                        "If the browser shows **connection refused**, the HTTP server has already "
                        "stopped (e.g. one-shot CLI) or cannot be reached from your OS "
                        "(Docker Desktop on Windows: use `-p host:port` with "
                        "`KUBECRAFT_VIEWER_EXPOSE=1` and `KUBECRAFT_VIEWER_BIND=0.0.0.0:PORT`, "
                        "or open the **saved HTML file** above).",
                        "Copy the URL exactly — the path token is **case-sensitive**.",
                    ]
                )

    return "\n".join(summary_parts), html
