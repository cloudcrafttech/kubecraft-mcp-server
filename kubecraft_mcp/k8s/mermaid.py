"""Mermaid diagram builder utilities for Kubernetes cluster visualization.

Uses colored classDefs, distinct node shapes, and emoji icons:
  - Services:    stadium ([...])  blue     🔗
  - Deployments: hexagon {{...}}  purple   🚀
  - Pods:        rounded (...)    green+   📦
  - Nodes:       trapezoid        sky      🖥️
  - Namespaces:  rectangle        teal     📁
  - Ingresses:   parallelogram    cyan     🌐

Subgraph containers get dark-themed background fills.
"""

from __future__ import annotations

import re
from typing import Any

ICONS = {
    "service": "\U0001f517",      # 🔗 link
    "deployment": "\U0001f680",   # 🚀 rocket
    "pod": "\U0001f4e6",          # 📦 package
    "node": "\U0001f5a5\ufe0f",   # 🖥️ desktop
    "namespace": "\U0001f4c1",    # 📁 folder
    "ingress": "\U0001f310",      # 🌐 globe
    "configmap": "\U0001f4c4",    # 📄 document
    "secret": "\U0001f511",       # 🔑 key
    "volume": "\U0001f4be",       # 💾 floppy disk
    "cluster": "\u2638\ufe0f",    # ☸️ kubernetes wheel
    "daemonset": "\U0001f3ed",    # 🏭 factory
    "statefulset": "\U0001f4ca",  # 📊 bar chart
    "job": "\u2699\ufe0f",        # ⚙️ gear
    "cronjob": "\u23f0",          # ⏰ alarm clock
    "networkpolicy": "\U0001f6e1\ufe0f",  # 🛡️ shield
}

NODE_STYLE_DEFS = """
    classDef svc fill:#3b82f6,stroke:#1d4ed8,color:#fff,stroke-width:2px,rx:8,ry:8
    classDef deploy fill:#a855f7,stroke:#7e22ce,color:#fff,stroke-width:2px,rx:8,ry:8
    classDef podRunning fill:#22c55e,stroke:#15803d,color:#fff,stroke-width:2px,rx:12,ry:12
    classDef podFailed fill:#ef4444,stroke:#b91c1c,color:#fff,stroke-width:2px,rx:12,ry:12
    classDef podPending fill:#f59e0b,stroke:#b45309,color:#fff,stroke-width:2px,rx:12,ry:12
    classDef podOther fill:#64748b,stroke:#475569,color:#fff,stroke-width:2px,rx:12,ry:12
    classDef nodeStyle fill:#0ea5e9,stroke:#0369a1,color:#fff,stroke-width:2px,rx:6,ry:6
    classDef nsStyle fill:#14b8a6,stroke:#0f766e,color:#fff,stroke-width:2px,rx:8,ry:8
    classDef ingStyle fill:#06b6d4,stroke:#0e7490,color:#fff,stroke-width:2px,rx:8,ry:8
    classDef cmStyle fill:#f97316,stroke:#c2410c,color:#fff,stroke-width:2px,rx:6,ry:6
    classDef secStyle fill:#e11d48,stroke:#9f1239,color:#fff,stroke-width:2px,rx:6,ry:6
    classDef pvcStyle fill:#8b5cf6,stroke:#6d28d9,color:#fff,stroke-width:2px,rx:6,ry:6
    classDef dsStyle fill:#0891b2,stroke:#0e7490,color:#fff,stroke-width:2px,rx:6,ry:6
    classDef stsStyle fill:#db2777,stroke:#be185d,color:#fff,stroke-width:2px,rx:6,ry:6
    classDef jobStyle fill:#06b6d4,stroke:#0891b2,color:#fff,stroke-width:2px,rx:6,ry:6
    classDef cjStyle fill:#059669,stroke:#047857,color:#fff,stroke-width:2px,rx:6,ry:6
    classDef netpolStyle fill:#ea580c,stroke:#c2410c,color:#fff,stroke-width:2px,rx:6,ry:6"""

SUBGRAPH_THEMES = {
    "namespace": "fill:#0f172a,stroke:#3b82f6,stroke-width:2px,color:#e2e8f0,rx:12,ry:12",
    "nodes": "fill:#1e1b4b,stroke:#818cf8,stroke-width:2px,color:#e0e7ff,rx:12,ry:12",
    "namespaces": "fill:#042f2e,stroke:#2dd4bf,stroke-width:2px,color:#ccfbf1,rx:12,ry:12",
    "services": "fill:#172554,stroke:#60a5fa,stroke-width:2px,color:#dbeafe,rx:12,ry:12",
    "pods": "fill:#052e16,stroke:#4ade80,stroke-width:2px,color:#dcfce7,rx:12,ry:12",
    "ingress": "fill:#164e63,stroke:#22d3ee,stroke-width:2px,color:#cffafe,rx:12,ry:12",
    "config": "fill:#431407,stroke:#fb923c,stroke-width:2px,color:#ffedd5,rx:12,ry:12",
    "storage": "fill:#2e1065,stroke:#a78bfa,stroke-width:2px,color:#ede9fe,rx:12,ry:12",
    "workloads": "fill:#1a0533,stroke:#c084fc,stroke-width:2px,color:#f3e8ff,rx:12,ry:12",
    "default": "fill:#1e293b,stroke:#475569,stroke-width:2px,color:#e2e8f0,rx:12,ry:12",
}

LINK_STYLE_DEFS = """
    linkStyle default stroke:#94a3b8,stroke-width:1.5px"""


def _pod_class(phase: str) -> str:
    phase_lower = phase.lower() if phase else ""
    if phase_lower == "running":
        return "podRunning"
    if phase_lower in ("failed", "error", "crashloopbackoff", "imagepullbackoff"):
        return "podFailed"
    if phase_lower in ("pending", "containercreating"):
        return "podPending"
    return "podOther"


def _safe_id(raw: str) -> str:
    return re.sub(r"[^a-zA-Z0-9_]", "_", raw)


def _quote(label: str) -> str:
    return '"' + label.replace('"', "#quot;") + '"'


def _icon(resource_type: str) -> str:
    return ICONS.get(resource_type, "")


class MermaidGraph:
    """Fluent builder for Mermaid flowchart diagrams with styling and icons."""

    def __init__(self, direction: str = "TD"):
        self._direction = direction
        self._lines: list[str] = []
        self._class_assignments: list[str] = []
        self._subgraph_styles: list[str] = []
        self._subgraph_depth = 0

    def node(
        self,
        node_id: str,
        label: str | None = None,
        shape: str = "rect",
        css_class: str | None = None,
    ) -> "MermaidGraph":
        safe = _safe_id(node_id)
        lbl = label or node_id
        shaped = _shape_wrap(safe, lbl, shape)
        self._lines.append(f"    {shaped}")
        if css_class:
            self._class_assignments.append(f"    class {safe} {css_class}")
        return self

    def edge(
        self,
        from_id: str,
        to_id: str,
        label: str | None = None,
        style: str = "-->",
    ) -> "MermaidGraph":
        src, dst = _safe_id(from_id), _safe_id(to_id)
        if label:
            self._lines.append(f"    {src} {style}|{_quote(label)}| {dst}")
        else:
            self._lines.append(f"    {src} {style} {dst}")
        return self

    def subgraph_start(
        self,
        sg_id: str,
        title: str,
        theme: str = "default",
    ) -> "MermaidGraph":
        safe = _safe_id(sg_id)
        self._lines.append(f"    subgraph {safe} [{_quote(title)}]")
        self._subgraph_depth += 1
        sg_style = SUBGRAPH_THEMES.get(theme, SUBGRAPH_THEMES["default"])
        self._subgraph_styles.append(f"    style {safe} {sg_style}")
        return self

    def subgraph_end(self) -> "MermaidGraph":
        if self._subgraph_depth > 0:
            self._lines.append("    end")
            self._subgraph_depth -= 1
        return self

    def render(self) -> str:
        header = f"graph {self._direction}"
        parts = [
            header,
            *self._lines,
            NODE_STYLE_DEFS,
            LINK_STYLE_DEFS,
            *self._class_assignments,
            *self._subgraph_styles,
        ]
        return "\n".join(parts)


def _shape_wrap(node_id: str, label: str, shape: str) -> str:
    ql = _quote(label)
    shapes = {
        "rect": f"{node_id}[{ql}]",
        "stadium": f"{node_id}([{ql}])",
        "hexagon": f'{node_id}{{{{{ql}}}}}',
        "rounded": f"{node_id}({ql})",
        "trapezoid": f"{node_id}[/{ql}\\]",
        "parallelogram": f"{node_id}[/{ql}/]",
        "subroutine": f"{node_id}[[{ql}]]",
        "diamond": f"{node_id}{{{ql}}}",
    }
    return shapes.get(shape, f"{node_id}[{ql}]")


def namespace_diagram(
    namespace: str,
    deployments: list[Any],
    services: list[Any],
    pods: list[Any],
) -> str:
    """Build a styled Mermaid diagram with icons showing resources in a namespace."""
    g = MermaidGraph("TD")
    ns_icon = _icon("cluster")
    g.subgraph_start(f"ns_{namespace}", f"{ns_icon} {namespace}", theme="namespace")

    deploy_selectors: dict[str, dict[str, str]] = {}
    dep_icon = _icon("deployment")
    for dep in deployments:
        name = dep.metadata.name
        ready = dep.status.ready_replicas or 0
        desired = dep.spec.replicas or 0
        nid = f"deploy_{namespace}_{name}"
        g.node(nid, f"{dep_icon} deploy/{name} ({ready}/{desired})", shape="hexagon", css_class="deploy")
        selector = dep.spec.selector.match_labels or {}
        deploy_selectors[nid] = selector

    svc_selectors: dict[str, dict[str, str]] = {}
    svc_icon = _icon("service")
    for svc in services:
        name = svc.metadata.name
        svc_type = svc.spec.type or "ClusterIP"
        ports = ", ".join(
            f":{p.port}" + (f"→{p.target_port}" if p.target_port else "")
            for p in (svc.spec.ports or [])
        )
        nid = f"svc_{namespace}_{name}"
        g.node(nid, f"{svc_icon} svc/{name} {svc_type} {ports}", shape="stadium", css_class="svc")
        svc_selectors[nid] = svc.spec.selector or {}

    pod_labels_map: dict[str, dict[str, str]] = {}
    pod_icon = _icon("pod")
    for pod in pods:
        name = pod.metadata.name
        phase = pod.status.phase if pod.status else "Unknown"
        nid = f"pod_{namespace}_{name}"
        g.node(nid, f"{pod_icon} pod/{name} {phase}", shape="rounded", css_class=_pod_class(phase))
        pod_labels_map[nid] = pod.metadata.labels or {}

    for svc_nid, sel in svc_selectors.items():
        if not sel:
            continue
        for dep_nid, dep_sel in deploy_selectors.items():
            if sel.items() <= dep_sel.items():
                g.edge(svc_nid, dep_nid, "selector", "-.->")

    for dep_nid, dep_sel in deploy_selectors.items():
        if not dep_sel:
            continue
        for pod_nid, pod_labels in pod_labels_map.items():
            if dep_sel.items() <= pod_labels.items():
                g.edge(dep_nid, pod_nid, "owns", "-->")

    g.subgraph_end()
    return g.render()


def network_diagram(
    services: list[Any],
    pods: list[Any],
) -> str:
    """Build a styled Mermaid diagram with icons mapping services to pods."""
    g = MermaidGraph("LR")
    svc_icon = _icon("service")
    pod_icon = _icon("pod")

    g.subgraph_start("services", f"{svc_icon} Services", theme="services")
    for svc in services:
        ns = svc.metadata.namespace
        name = svc.metadata.name
        nid = f"svc_{ns}_{name}"
        ports = ", ".join(f":{p.port}" for p in (svc.spec.ports or []))
        g.node(nid, f"{svc_icon} svc/{ns}/{name} {ports}", shape="stadium", css_class="svc")
    g.subgraph_end()

    g.subgraph_start("pods", f"{pod_icon} Pods", theme="pods")
    for pod in pods:
        ns = pod.metadata.namespace
        name = pod.metadata.name
        nid = f"pod_{ns}_{name}"
        phase = pod.status.phase if pod.status else "?"
        g.node(nid, f"{pod_icon} pod/{ns}/{name} {phase}", shape="rounded", css_class=_pod_class(phase))
    g.subgraph_end()

    for svc in services:
        sel = svc.spec.selector or {}
        if not sel:
            continue
        svc_nid = f"svc_{svc.metadata.namespace}_{svc.metadata.name}"
        for pod in pods:
            pod_labels = pod.metadata.labels or {}
            if sel.items() <= pod_labels.items():
                pod_nid = f"pod_{pod.metadata.namespace}_{pod.metadata.name}"
                g.edge(svc_nid, pod_nid, style="-.->")

    return g.render()


def cluster_topology_diagram(
    nodes: list[Any],
    namespaces: list[str],
    ns_pod_counts: dict[str, int],
) -> str:
    """Build a styled Mermaid diagram with icons: nodes → namespaces → workloads."""
    g = MermaidGraph("TD")
    node_icon = _icon("node")
    ns_icon = _icon("namespace")

    g.subgraph_start("nodes_sg", f"{node_icon} Nodes", theme="nodes")
    for node in nodes:
        name = node.metadata.name
        roles = _node_roles(node)
        nid = f"node_{name}"
        g.node(nid, f"{node_icon} node/{name} [{roles}]", shape="trapezoid", css_class="nodeStyle")
    g.subgraph_end()

    g.subgraph_start("ns_sg", f"{ns_icon} Namespaces", theme="namespaces")
    for ns in namespaces:
        count = ns_pod_counts.get(ns, 0)
        nid = f"ns_{ns}"
        g.node(nid, f"{ns_icon} {ns} ({count} pods)", shape="rect", css_class="nsStyle")
    g.subgraph_end()

    for node in nodes:
        node_nid = f"node_{node.metadata.name}"
        for ns in namespaces:
            ns_nid = f"ns_{ns}"
            g.edge(node_nid, ns_nid, style="-->")

    return g.render()


def _node_roles(node) -> str:
    labels = node.metadata.labels or {}
    roles = []
    for key in labels:
        if key.startswith("node-role.kubernetes.io/"):
            roles.append(key.split("/")[1])
    return ", ".join(roles) if roles else "worker"


def app_architecture_diagram(
    namespace: str,
    ingresses: list[Any],
    services: list[Any],
    deployments: list[Any],
    pods: list[Any],
    configmaps: list[Any],
    secrets: list[Any],
    pvcs: list[Any],
    daemonsets: list[Any] | None = None,
    statefulsets: list[Any] | None = None,
    jobs: list[Any] | None = None,
    cronjobs: list[Any] | None = None,
    networkpolicies: list[Any] | None = None,
) -> str:
    """Full architecture diagram: Ingress->Service->Deploy->Pod + DS/STS/Jobs/CronJobs/NetPol + Config/Storage.

    Shows every resource type and how they wire together via selectors,
    env refs, volume mounts, and ingress rules.
    """
    daemonsets = daemonsets or []
    statefulsets = statefulsets or []
    jobs = jobs or []
    cronjobs = cronjobs or []
    networkpolicies = networkpolicies or []

    g = MermaidGraph("LR")
    ing_icon = _icon("ingress")
    svc_icon = _icon("service")
    dep_icon = _icon("deployment")
    pod_icon = _icon("pod")
    cm_icon = _icon("configmap")
    sec_icon = _icon("secret")
    vol_icon = _icon("volume")
    ds_icon = _icon("daemonset")
    sts_icon = _icon("statefulset")
    job_icon = _icon("job")
    cj_icon = _icon("cronjob")
    np_icon = _icon("networkpolicy")

    # --- Ingress layer ---
    if ingresses:
        g.subgraph_start(f"ing_{namespace}", f"{ing_icon} Ingress", theme="ingress")
        for ing in ingresses:
            name = ing.metadata.name
            hosts = []
            for rule in (ing.spec.rules or []):
                hosts.append(rule.host or "*")
            nid = f"ing_{namespace}_{name}"
            host_str = ", ".join(hosts[:3]) if hosts else "no-host"
            g.node(nid, f"{ing_icon} {name} ({host_str})", shape="parallelogram", css_class="ingStyle")
        g.subgraph_end()

    # --- Service layer ---
    svc_selectors: dict[str, dict[str, str]] = {}
    if services:
        g.subgraph_start(f"svc_{namespace}", f"{svc_icon} Services", theme="services")
        for svc in services:
            name = svc.metadata.name
            svc_type = svc.spec.type or "ClusterIP"
            ports = ", ".join(f":{p.port}" for p in (svc.spec.ports or []))
            nid = f"svc_{namespace}_{name}"
            g.node(nid, f"{svc_icon} {name} {svc_type} {ports}", shape="stadium", css_class="svc")
            svc_selectors[nid] = svc.spec.selector or {}
        g.subgraph_end()

    # --- Workload layer (Deployments + DaemonSets + StatefulSets + Pods) ---
    deploy_selectors: dict[str, dict[str, str]] = {}
    deploy_pod_spec: dict[str, Any] = {}
    ds_selectors: dict[str, dict[str, str]] = {}
    sts_selectors: dict[str, dict[str, str]] = {}

    g.subgraph_start(f"wl_{namespace}", f"{dep_icon} Workloads", theme="workloads")

    for dep in deployments:
        name = dep.metadata.name
        ready = dep.status.ready_replicas or 0
        desired = dep.spec.replicas or 0
        nid = f"deploy_{namespace}_{name}"
        g.node(nid, f"{dep_icon} {name} ({ready}/{desired})", shape="hexagon", css_class="deploy")
        selector = dep.spec.selector.match_labels or {}
        deploy_selectors[nid] = selector
        deploy_pod_spec[nid] = dep.spec.template.spec

    for ds in daemonsets:
        name = ds.metadata.name
        desired = ds.status.desired_number_scheduled or 0
        ready = ds.status.number_ready or 0
        nid = f"ds_{namespace}_{name}"
        g.node(nid, f"{ds_icon} ds/{name} ({ready}/{desired})", shape="subroutine", css_class="dsStyle")
        selector = (ds.spec.selector.match_labels or {}) if ds.spec.selector else {}
        ds_selectors[nid] = selector
        deploy_pod_spec[nid] = ds.spec.template.spec

    for sts in statefulsets:
        name = sts.metadata.name
        desired = sts.spec.replicas or 0
        ready = sts.status.ready_replicas or 0
        nid = f"sts_{namespace}_{name}"
        g.node(nid, f"{sts_icon} sts/{name} ({ready}/{desired})", shape="subroutine", css_class="stsStyle")
        selector = (sts.spec.selector.match_labels or {}) if sts.spec.selector else {}
        sts_selectors[nid] = selector
        deploy_pod_spec[nid] = sts.spec.template.spec

    pod_labels_map: dict[str, dict[str, str]] = {}
    for pod in pods:
        name = pod.metadata.name
        phase = pod.status.phase if pod.status else "Unknown"
        nid = f"pod_{namespace}_{name}"
        g.node(nid, f"{pod_icon} {name} {phase}", shape="rounded", css_class=_pod_class(phase))
        pod_labels_map[nid] = pod.metadata.labels or {}

    g.subgraph_end()

    # --- Jobs / CronJobs layer ---
    if jobs or cronjobs:
        g.subgraph_start(f"batch_{namespace}", f"{job_icon} Batch", theme="default")
        for job in jobs:
            name = job.metadata.name
            succeeded = job.status.succeeded or 0
            failed = job.status.failed or 0
            nid = f"job_{namespace}_{name}"
            status_str = f"{succeeded} ok"
            if failed:
                status_str += f", {failed} fail"
            g.node(nid, f"{job_icon} job/{name} ({status_str})", shape="diamond", css_class="jobStyle")
        for cj in cronjobs:
            name = cj.metadata.name
            schedule = cj.spec.schedule or "?"
            nid = f"cj_{namespace}_{name}"
            g.node(nid, f"{cj_icon} cron/{name} ({schedule})", shape="diamond", css_class="cjStyle")
        g.subgraph_end()

    # --- Config layer (ConfigMaps + Secrets) ---
    cm_names = set()
    sec_names = set()
    if configmaps or secrets:
        g.subgraph_start(f"cfg_{namespace}", f"{cm_icon} Configuration", theme="config")
        for cm in configmaps:
            name = cm.metadata.name
            cm_names.add(name)
            nid = f"cm_{namespace}_{name}"
            keys = len(cm.data) if cm.data else 0
            g.node(nid, f"{cm_icon} cm/{name} ({keys} keys)", shape="rect", css_class="cmStyle")
        for sec in secrets:
            name = sec.metadata.name
            sec_names.add(name)
            nid = f"sec_{namespace}_{name}"
            sec_type = (sec.type or "Opaque").split("/")[-1]
            g.node(nid, f"{sec_icon} secret/{name} ({sec_type})", shape="rect", css_class="secStyle")
        g.subgraph_end()

    # --- Storage layer (PVCs) ---
    pvc_names = set()
    if pvcs:
        g.subgraph_start(f"sto_{namespace}", f"{vol_icon} Storage", theme="storage")
        for pvc in pvcs:
            name = pvc.metadata.name
            pvc_names.add(name)
            nid = f"pvc_{namespace}_{name}"
            capacity = ""
            if pvc.spec.resources and pvc.spec.resources.requests:
                capacity = pvc.spec.resources.requests.get("storage", "")
            phase = pvc.status.phase if pvc.status else "?"
            g.node(nid, f"{vol_icon} pvc/{name} {capacity} ({phase})", shape="rect", css_class="pvcStyle")
        g.subgraph_end()

    # --- NetworkPolicy layer ---
    if networkpolicies:
        g.subgraph_start(f"np_{namespace}", f"{np_icon} Network Policies", theme="default")
        for np in networkpolicies:
            name = np.metadata.name
            nid = f"np_{namespace}_{name}"
            ingress_rules = len(np.spec.ingress or []) if np.spec else 0
            egress_rules = len(np.spec.egress or []) if np.spec else 0
            g.node(nid, f"{np_icon} {name} (in:{ingress_rules} eg:{egress_rules})", shape="rect", css_class="netpolStyle")
        g.subgraph_end()

    # --- Edges: Ingress → Service ---
    for ing in ingresses:
        ing_nid = f"ing_{namespace}_{ing.metadata.name}"
        for rule in (ing.spec.rules or []):
            for path in (rule.http.paths if rule.http else []):
                backend = path.backend
                svc_name = None
                if hasattr(backend, "service") and backend.service:
                    svc_name = backend.service.name
                elif hasattr(backend, "service_name"):
                    svc_name = backend.service_name
                if svc_name:
                    target = f"svc_{namespace}_{svc_name}"
                    route = path.path or "/"
                    g.edge(ing_nid, target, route, "==>")

    # --- Edges: Service → Deployment/DS/STS (selector match) ---
    all_workload_selectors = {**deploy_selectors, **ds_selectors, **sts_selectors}
    for svc_nid, sel in svc_selectors.items():
        if not sel:
            continue
        for wl_nid, wl_sel in all_workload_selectors.items():
            if sel.items() <= wl_sel.items():
                g.edge(svc_nid, wl_nid, "selector", "-.->")

    # --- Edges: Deployment/DS/STS → Pods (label match) ---
    for wl_nid, wl_sel in all_workload_selectors.items():
        if not wl_sel:
            continue
        for pod_nid, pod_labels in pod_labels_map.items():
            if wl_sel.items() <= pod_labels.items():
                g.edge(wl_nid, pod_nid, "owns", "-->")

    # --- Edges: CronJob → Job (ownership) ---
    for cj in cronjobs:
        cj_nid = f"cj_{namespace}_{cj.metadata.name}"
        cj_uid = cj.metadata.uid
        for job in jobs:
            for ref in (job.metadata.owner_references or []):
                if ref.uid == cj_uid:
                    job_nid = f"job_{namespace}_{job.metadata.name}"
                    g.edge(cj_nid, job_nid, "schedules", "-->")

    # --- Edges: NetworkPolicy → target pods (pod selector match) ---
    for np in networkpolicies:
        np_nid = f"np_{namespace}_{np.metadata.name}"
        np_sel = (np.spec.pod_selector.match_labels or {}) if np.spec and np.spec.pod_selector else {}
        if not np_sel:
            continue
        for pod_nid, pod_labels in pod_labels_map.items():
            if np_sel.items() <= pod_labels.items():
                g.edge(np_nid, pod_nid, "policy", "-.->")

    # --- Edges: Workloads → ConfigMaps/Secrets/PVCs (env refs + volume mounts) ---
    for wl_nid, pod_spec in deploy_pod_spec.items():
        _wire_pod_spec_refs(g, wl_nid, namespace, pod_spec, cm_names, sec_names, pvc_names)

    return g.render()


def _wire_pod_spec_refs(
    g: MermaidGraph,
    owner_nid: str,
    namespace: str,
    pod_spec: Any,
    cm_names: set[str],
    sec_names: set[str],
    pvc_names: set[str],
) -> None:
    """Trace env var refs and volume mounts from a pod spec to ConfigMaps/Secrets/PVCs."""
    seen: set[str] = set()

    for container in (pod_spec.containers or []):
        # envFrom references
        for env_from in (container.env_from or []):
            if env_from.config_map_ref and env_from.config_map_ref.name in cm_names:
                key = ("cm", env_from.config_map_ref.name)
                if key not in seen:
                    seen.add(key)
                    g.edge(f"cm_{namespace}_{env_from.config_map_ref.name}", owner_nid, "envFrom", "-.->")
            if env_from.secret_ref and env_from.secret_ref.name in sec_names:
                key = ("sec", env_from.secret_ref.name)
                if key not in seen:
                    seen.add(key)
                    g.edge(f"sec_{namespace}_{env_from.secret_ref.name}", owner_nid, "envFrom", "-.->")

        # individual env var valueFrom references
        for env_var in (container.env or []):
            vf = env_var.value_from
            if not vf:
                continue
            if vf.config_map_key_ref and vf.config_map_key_ref.name in cm_names:
                key = ("cm", vf.config_map_key_ref.name)
                if key not in seen:
                    seen.add(key)
                    g.edge(f"cm_{namespace}_{vf.config_map_key_ref.name}", owner_nid, "env", "-.->")
            if vf.secret_key_ref and vf.secret_key_ref.name in sec_names:
                key = ("sec", vf.secret_key_ref.name)
                if key not in seen:
                    seen.add(key)
                    g.edge(f"sec_{namespace}_{vf.secret_key_ref.name}", owner_nid, "env", "-.->")

    # volume mounts → PVCs, ConfigMap volumes, Secret volumes
    for vol in (pod_spec.volumes or []):
        if vol.persistent_volume_claim and vol.persistent_volume_claim.claim_name in pvc_names:
            key = ("pvc", vol.persistent_volume_claim.claim_name)
            if key not in seen:
                seen.add(key)
                g.edge(f"pvc_{namespace}_{vol.persistent_volume_claim.claim_name}", owner_nid, "mount", "-.->")
        if vol.config_map and vol.config_map.name in cm_names:
            key = ("cm_vol", vol.config_map.name)
            if key not in seen:
                seen.add(key)
                g.edge(f"cm_{namespace}_{vol.config_map.name}", owner_nid, "volume", "-.->")
        if vol.secret and vol.secret.secret_name in sec_names:
            key = ("sec_vol", vol.secret.secret_name)
            if key not in seen:
                seen.add(key)
                g.edge(f"sec_{namespace}_{vol.secret.secret_name}", owner_nid, "volume", "-.->")
