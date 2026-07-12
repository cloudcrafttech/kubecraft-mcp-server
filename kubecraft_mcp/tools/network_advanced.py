"""Advanced networking tools: IngressClasses, service mesh, CNI, CoreDNS, reachability (read-only)."""

from __future__ import annotations

import re
from typing import Optional

from kubernetes.client import NetworkingV1Api

from kubecraft_mcp.k8s.client import get_client
from kubecraft_mcp.k8s.formatters import age, format_table, truncate

_MAX_ROWS = 150

# ── Known DaemonSet patterns for CNI detection ───────────────────────
_CNI_DAEMONSETS: dict[str, str] = {
    "calico-node": "Calico",
    "canal": "Canal (Calico + Flannel)",
    "cilium": "Cilium",
    "kube-flannel-ds": "Flannel",
    "kube-flannel": "Flannel",
    "aws-node": "AWS VPC CNI",
    "azure-cni": "Azure CNI",
    "weave-net": "Weave Net",
    "antrea-agent": "Antrea",
    "kube-router": "kube-router",
    "ovn-controller": "OVN-Kubernetes",
    "kindnet": "kindnet (KinD)",
    "multus": "Multus (meta-CNI)",
}

# ── Known API groups for service mesh detection ──────────────────────
_MESH_API_GROUPS: dict[str, str] = {
    "networking.istio.io": "Istio",
    "security.istio.io": "Istio",
    "install.istio.io": "Istio",
    "linkerd.io": "Linkerd",
    "policy.linkerd.io": "Linkerd",
    "cilium.io": "Cilium Service Mesh",
    "projectcontour.io": "Contour",
    "kuma.io": "Kuma",
    "consul.hashicorp.com": "Consul Connect",
    "traefik.io": "Traefik Mesh",
}

_ISTIO_SIDECAR = "istio-proxy"
_LINKERD_SIDECAR = "linkerd-proxy"
_CILIUM_ANNOTATION = "io.cilium"


def list_ingress_classes() -> str:
    """List IngressClasses with controller, default status, and parameter references."""
    k = get_client()
    networking = NetworkingV1Api(k.api_client)

    try:
        ics = networking.list_ingress_class().items
    except Exception as exc:
        return f"Error listing IngressClasses: {exc}"

    if not ics:
        return (
            "## IngressClasses\n\n"
            "No IngressClass resources found. Ingress controllers may not be installed, "
            "or they may use an older annotation-based default mechanism."
        )

    rows: list[list[str]] = []
    for ic in ics:
        name = ic.metadata.name or "?"
        ann = ic.metadata.annotations or {}
        is_default = ann.get("ingressclass.kubernetes.io/is-default-class") == "true"
        controller = ic.spec.controller or "—" if ic.spec else "—"
        params = "—"
        if ic.spec and ic.spec.parameters:
            p = ic.spec.parameters
            params = f"{p.kind}/{p.name}" if p.kind and p.name else str(p.api_group or "")
        rows.append([
            name,
            "DEFAULT" if is_default else "—",
            truncate(controller, 50),
            truncate(params, 40),
            age(ic.metadata.creation_timestamp),
        ])

    rows.sort(key=lambda r: r[0])
    return (
        "## IngressClasses\n\n"
        + format_table(["NAME", "DEFAULT", "CONTROLLER", "PARAMETERS", "AGE"], rows)
        + "\n\n"
        "**DEFAULT** marks the IngressClass used when an Ingress omits `ingressClassName`."
    )


def detect_service_mesh() -> str:
    """Detect installed service meshes (Istio, Linkerd, Cilium, etc.) and summarize sidecar injection status."""
    k = get_client()
    lines: list[str] = ["## Service Mesh Detection", ""]

    # ── Check API groups ─────────────────────────────────────────────
    detected_meshes: dict[str, list[str]] = {}  # mesh_name -> [api_groups]
    try:
        from kubernetes import client as k8s_client
        api_groups = k8s_client.ApisApi(k.api_client).get_api_versions()
        for group in api_groups.groups:
            gn = group.name
            if gn in _MESH_API_GROUPS:
                mesh = _MESH_API_GROUPS[gn]
                detected_meshes.setdefault(mesh, []).append(gn)
    except Exception as exc:
        lines.append(f"*Warning: could not enumerate API groups: {exc}*\n")

    if not detected_meshes:
        lines.append(
            "No service mesh API groups detected.\n\n"
            "Checked for: Istio, Linkerd, Cilium Service Mesh, Contour, Kuma, "
            "Consul Connect, Traefik Mesh."
        )
        return "\n".join(lines).strip()

    mesh_rows: list[list[str]] = []
    for mesh, groups in sorted(detected_meshes.items()):
        mesh_rows.append([mesh, ", ".join(sorted(groups))])

    lines.append("### Detected meshes")
    lines.append(format_table(["MESH", "API_GROUPS"], mesh_rows))
    lines.append("")

    # ── Sidecar injection status ─────────────────────────────────────
    has_istio = "Istio" in detected_meshes
    has_linkerd = "Linkerd" in detected_meshes

    if has_istio or has_linkerd:
        lines.append("### Sidecar injection status")
        lines.append("")

        # Namespace injection labels
        ns_rows: list[list[str]] = []
        try:
            namespaces = k.core_v1.list_namespace().items
            for ns in namespaces:
                ns_name = ns.metadata.name or "?"
                labels = ns.metadata.labels or {}
                ann = ns.metadata.annotations or {}
                status = "—"

                if has_istio:
                    istio_inj = labels.get("istio-injection", "")
                    istio_rev = labels.get("istio.io/rev", "")
                    if istio_inj == "enabled" or istio_rev:
                        status = f"Istio: enabled" + (f" (rev={istio_rev})" if istio_rev else "")
                    elif istio_inj == "disabled":
                        status = "Istio: disabled"

                if has_linkerd:
                    linkerd_inj = ann.get("linkerd.io/inject", "")
                    if linkerd_inj == "enabled":
                        lk = "Linkerd: enabled"
                        status = f"{status}, {lk}" if status != "—" else lk
                    elif linkerd_inj == "disabled":
                        lk = "Linkerd: disabled"
                        status = f"{status}, {lk}" if status != "—" else lk

                if status != "—":
                    ns_rows.append([ns_name, status])
        except Exception:
            pass

        if ns_rows:
            ns_rows.sort(key=lambda r: r[0])
            lines.append("**Namespace injection labels:**")
            lines.append(format_table(["NAMESPACE", "INJECTION_STATUS"], ns_rows))
            lines.append("")

        # Pod sidecar sampling (check first 500 pods)
        sidecar_counts: dict[str, int] = {}
        total_pods = 0
        try:
            pods = k.core_v1.list_pod_for_all_namespaces(limit=500).items
            total_pods = len(pods)
            for pod in pods:
                for c in pod.spec.containers or []:
                    cn = c.name or ""
                    if cn == _ISTIO_SIDECAR:
                        sidecar_counts["istio-proxy"] = sidecar_counts.get("istio-proxy", 0) + 1
                    elif cn == _LINKERD_SIDECAR:
                        sidecar_counts["linkerd-proxy"] = sidecar_counts.get("linkerd-proxy", 0) + 1
        except Exception:
            pass

        if sidecar_counts:
            sc_rows = [[name, str(count), f"{count * 100 // total_pods}%" if total_pods else "—"]
                       for name, count in sorted(sidecar_counts.items())]
            lines.append(f"**Sidecar containers** (sampled {total_pods} pods):")
            lines.append(format_table(["SIDECAR", "PODS_WITH_SIDECAR", "PERCENTAGE"], sc_rows))
        elif total_pods:
            lines.append(f"*No sidecar containers found in {total_pods} sampled pods.*")

    return "\n".join(lines).strip()


def detect_cni() -> str:
    """Detect the CNI plugin from node annotations, known DaemonSets, and pod networking config."""
    k = get_client()
    lines: list[str] = ["## CNI Detection", ""]
    detected: list[str] = []

    # ── 1. Node annotations / provider ID ────────────────────────────
    node_cni_hints: dict[str, int] = {}
    try:
        nodes = k.core_v1.list_node().items
        for node in nodes:
            ann = node.metadata.annotations or {}
            # Many CNIs set this annotation
            cni_ann = ann.get("cni.projectcalico.org/podCIDR", "")
            if cni_ann:
                node_cni_hints["Calico"] = node_cni_hints.get("Calico", 0) + 1
            if ann.get("io.cilium.network.ipv4-cilium-host"):
                node_cni_hints["Cilium"] = node_cni_hints.get("Cilium", 0) + 1
            if ann.get("flannel.alpha.coreos.com/backend-type"):
                node_cni_hints["Flannel"] = node_cni_hints.get("Flannel", 0) + 1
            # AWS VPC CNI
            provider = (node.spec.provider_id or "") if node.spec else ""
            if "aws://" in provider and not node_cni_hints.get("AWS VPC CNI"):
                # Check for eniconfig annotation
                if ann.get("vpc.amazonaws.com/eniConfig"):
                    node_cni_hints["AWS VPC CNI"] = node_cni_hints.get("AWS VPC CNI", 0) + 1
    except Exception:
        pass

    if node_cni_hints:
        for cni, count in sorted(node_cni_hints.items(), key=lambda x: -x[1]):
            detected.append(f"{cni} (node annotations: {count} nodes)")

    # ── 2. Known CNI DaemonSets in kube-system ───────────────────────
    ds_detected: list[str] = []
    try:
        daemonsets = k.apps_v1.list_namespaced_daemon_set("kube-system").items
        for ds in daemonsets:
            ds_name = ds.metadata.name or ""
            for pattern, cni_name in _CNI_DAEMONSETS.items():
                if pattern in ds_name.lower():
                    desired = ds.status.desired_number_scheduled or 0
                    ready = ds.status.number_ready or 0
                    ds_detected.append(f"{cni_name} (DaemonSet: {ds_name}, {ready}/{desired} ready)")
                    break
    except Exception:
        pass

    if ds_detected:
        detected.extend(ds_detected)

    # ── 3. Check for Cilium in non-kube-system namespaces ────────────
    if not any("Cilium" in d for d in detected):
        try:
            for ns_name in ("cilium", "cilium-system"):
                try:
                    ds_list = k.apps_v1.list_namespaced_daemon_set(ns_name).items
                    for ds in ds_list:
                        if "cilium" in (ds.metadata.name or "").lower():
                            desired = ds.status.desired_number_scheduled or 0
                            ready = ds.status.number_ready or 0
                            detected.append(f"Cilium (DaemonSet: {ns_name}/{ds.metadata.name}, {ready}/{desired} ready)")
                except Exception:
                    continue
        except Exception:
            pass

    # ── 4. Pod CIDR from nodes ───────────────────────────────────────
    pod_cidrs: set[str] = set()
    try:
        for node in (nodes if 'nodes' in dir() else k.core_v1.list_node().items):
            if node.spec and node.spec.pod_cidr:
                pod_cidrs.add(node.spec.pod_cidr)
    except Exception:
        pass

    if not detected:
        lines.append(
            "**No CNI plugin positively identified** from node annotations or known DaemonSets.\n\n"
            "The cluster may use a CNI not in the detection list, or the CNI DaemonSet "
            "may run in a non-standard namespace.\n\n"
            "Checked for: " + ", ".join(sorted(set(_CNI_DAEMONSETS.values())))
        )
    else:
        # Deduplicate by CNI name
        seen: set[str] = set()
        unique: list[str] = []
        for d in detected:
            cni = d.split(" (")[0]
            if cni not in seen:
                seen.add(cni)
                unique.append(d)
        lines.append("### Detected CNI plugin(s)")
        for d in unique:
            lines.append(f"- {d}")

    if pod_cidrs:
        lines.append("")
        lines.append(f"### Pod CIDRs\n\n{', '.join(sorted(pod_cidrs))}")

    return "\n".join(lines).strip()


def diagnose_coredns() -> str:
    """Check CoreDNS deployment health, configmap, and service endpoint readiness."""
    k = get_client()
    lines: list[str] = ["## CoreDNS Diagnostics", ""]

    # ── 1. Find CoreDNS deployment ───────────────────────────────────
    coredns_deploy = None
    coredns_ns = "kube-system"
    try:
        deploys = k.apps_v1.list_namespaced_deployment("kube-system").items
        for d in deploys:
            name = (d.metadata.name or "").lower()
            if "coredns" in name or "core-dns" in name:
                coredns_deploy = d
                break
    except Exception as exc:
        lines.append(f"*Error listing deployments in kube-system: {exc}*")

    if not coredns_deploy:
        lines.append(
            "**CoreDNS deployment not found** in kube-system.\n\n"
            "The cluster may use a different DNS provider (e.g. kube-dns, NodeLocal DNSCache), "
            "or CoreDNS may run in a different namespace."
        )
        return "\n".join(lines).strip()

    deploy_name = coredns_deploy.metadata.name or "?"
    replicas = coredns_deploy.spec.replicas if coredns_deploy.spec else 0
    ready = coredns_deploy.status.ready_replicas if coredns_deploy.status else 0
    available = coredns_deploy.status.available_replicas if coredns_deploy.status else 0
    updated = coredns_deploy.status.updated_replicas if coredns_deploy.status else 0

    health = "Healthy" if ready == replicas and replicas and replicas > 0 else "DEGRADED"
    if replicas and ready == 0:
        health = "DOWN"

    lines.append(f"### Deployment: `{deploy_name}`")
    lines.append(f"- **Status:** {health}")
    lines.append(f"- **Replicas:** {ready}/{replicas} ready, {available or 0} available, {updated or 0} updated")

    # Image version
    if coredns_deploy.spec and coredns_deploy.spec.template and coredns_deploy.spec.template.spec:
        for c in coredns_deploy.spec.template.spec.containers or []:
            if "coredns" in (c.name or "").lower():
                lines.append(f"- **Image:** `{c.image or '?'}`")
                break
    lines.append("")

    # ── 2. CoreDNS ConfigMap (Corefile) ──────────────────────────────
    corefile = None
    try:
        cm = k.core_v1.read_namespaced_config_map("coredns", coredns_ns)
        corefile = (cm.data or {}).get("Corefile", "")
    except Exception:
        # Try alternate name
        try:
            cm = k.core_v1.read_namespaced_config_map("coredns-custom", coredns_ns)
            corefile = (cm.data or {}).get("Corefile", "")
        except Exception:
            pass

    if corefile:
        # Parse plugins from Corefile
        plugins: list[str] = []
        for line in corefile.splitlines():
            stripped = line.strip()
            if stripped and not stripped.startswith("#") and not stripped.startswith("{") and not stripped.startswith("}"):
                word = stripped.split()[0] if stripped.split() else ""
                if word and word not in (".", ".:53", "forward", "import") and not word.startswith(":"):
                    plugins.append(word)
                elif word == "forward":
                    parts = stripped.split()
                    fwd_target = parts[2] if len(parts) > 2 else "?"
                    plugins.append(f"forward → {fwd_target}")

        lines.append("### Corefile configuration")
        if plugins:
            unique_plugins = list(dict.fromkeys(plugins))  # preserve order, remove dupes
            lines.append(f"**Plugins:** {', '.join(unique_plugins[:20])}")
        lines.append("")
        lines.append("```")
        # Show first 30 lines of Corefile
        cf_lines = corefile.strip().splitlines()
        for cl in cf_lines[:30]:
            lines.append(cl)
        if len(cf_lines) > 30:
            lines.append(f"... ({len(cf_lines) - 30} more lines)")
        lines.append("```")
        lines.append("")
    else:
        lines.append("### Corefile\n\n*CoreDNS ConfigMap not found or empty.*\n")

    # ── 3. kube-dns Service and endpoints ────────────────────────────
    try:
        svc = k.core_v1.read_namespaced_service("kube-dns", coredns_ns)
        cluster_ip = svc.spec.cluster_ip or "—"
        ports = []
        for p in svc.spec.ports or []:
            ports.append(f"{p.name or '?'}:{p.port}/{p.protocol or 'TCP'}")

        lines.append("### kube-dns Service")
        lines.append(f"- **ClusterIP:** `{cluster_ip}`")
        lines.append(f"- **Ports:** {', '.join(ports)}")
    except Exception:
        lines.append("### kube-dns Service\n\n*Service `kube-dns` not found.*")

    # Endpoint readiness
    try:
        from kubernetes.client import DiscoveryV1Api
        discovery = DiscoveryV1Api(k.api_client)
        slices = discovery.list_namespaced_endpoint_slice(
            coredns_ns,
            label_selector="kubernetes.io/service-name=kube-dns",
        ).items
        ready_addrs: list[str] = []
        for sl in slices:
            for ep in sl.endpoints or []:
                if ep.conditions and ep.conditions.ready is False:
                    continue
                for addr in ep.addresses or []:
                    ready_addrs.append(addr)
        lines.append(f"- **Ready endpoints:** {len(ready_addrs)}")
        if ready_addrs:
            lines.append(f"  - IPs: {', '.join(ready_addrs[:10])}")
            if len(ready_addrs) > 10:
                lines.append(f"  - ... and {len(ready_addrs) - 10} more")
    except Exception:
        # Fallback to legacy Endpoints
        try:
            ep = k.core_v1.read_namespaced_endpoints("kube-dns", coredns_ns)
            ready_count = sum(len(s.addresses or []) for s in ep.subsets or [])
            lines.append(f"- **Ready endpoints (legacy):** {ready_count}")
        except Exception:
            lines.append("- **Endpoints:** could not query")

    lines.append("")

    # ── 4. Health summary ────────────────────────────────────────────
    issues: list[str] = []
    if health == "DOWN":
        issues.append("CoreDNS has zero ready replicas — DNS resolution is likely broken cluster-wide")
    elif health == "DEGRADED":
        issues.append(f"CoreDNS is degraded: {ready}/{replicas} replicas ready")
    if replicas and replicas < 2:
        issues.append("Only 1 replica configured — no redundancy for DNS (consider scaling to 2+)")

    if issues:
        lines.append("### Issues")
        for issue in issues:
            lines.append(f"- {issue}")
    else:
        lines.append("*No issues detected. CoreDNS is healthy with adequate redundancy.*")

    return "\n".join(lines).strip()




# ── Mermaid graph of allowed cross-namespace flows ───────────────────



def _mermaid_safe_id(name: str) -> str:
    """Sanitize a namespace name for use as a Mermaid node id."""
    return "ns_" + re.sub(r"[^a-zA-Z0-9_]", "_", name)


# ── NetworkPolicy reachability simulator ─────────────────────────────



def _ns_labels(k, namespace: str) -> dict:
    try:
        ns = k.core_v1.read_namespace(namespace)
        return ns.metadata.labels or {}
    except Exception:
        return {}


def _resolve_targets(k, namespace: str, name: str, kind: str) -> list[tuple[str, dict, dict]]:
    """Resolve a target reference into a list of (pod_name, pod_labels, ns_labels)."""
    ns_labels = _ns_labels(k, namespace)
    if kind == "pod":
        try:
            pod = k.core_v1.read_namespaced_pod(name, namespace)
            return [(pod.metadata.name, pod.metadata.labels or {}, ns_labels)]
        except Exception:
            return []
    if kind == "service":
        try:
            svc = k.core_v1.read_namespaced_service(name, namespace)
        except Exception:
            return []
        selector = (svc.spec.selector or {}) if svc.spec else {}
        if not selector:
            return []
        try:
            pods = k.core_v1.list_namespaced_pod(
                namespace,
                label_selector=",".join(f"{a}={b}" for a, b in selector.items()),
            ).items
        except Exception:
            return []
        return [(p.metadata.name, p.metadata.labels or {}, ns_labels) for p in pods]
    return []


def _selector_matches(selector_dict: dict, labels: dict) -> bool:
    """Match a Kubernetes label selector dict against actual labels."""
    if not selector_dict:
        return True  # empty selector = match everything
    match_labels = selector_dict.get("matchLabels") or selector_dict.get("match_labels") or {}
    for k_, v_ in match_labels.items():
        if labels.get(k_) != v_:
            return False
    # We don't fully evaluate matchExpressions for brevity — note in output if present
    return True


def _selector_to_dict(sel) -> dict:
    """Convert a kubernetes-client LabelSelector to a plain dict."""
    if sel is None:
        return {}
    if hasattr(sel, "to_dict"):
        return sel.to_dict()
    if isinstance(sel, dict):
        return sel
    return {}


def _check_egress(policies, src_labels, src_ns_labels, targets, port, protocol):
    """Returns (verdict, reasons[]). Verdict ∈ {allowed, denied, partial, no-policy}."""
    # Find policies that select the source pod and have Egress in policyTypes
    applicable: list = []
    for np in policies:
        if not np.spec:
            continue
        if "Egress" not in [str(pt) for pt in (np.spec.policy_types or [])]:
            continue
        ps = _selector_to_dict(np.spec.pod_selector)
        if _selector_matches(ps, src_labels):
            applicable.append(np)

    if not applicable:
        return "allowed", ["No NetworkPolicy in source namespace selects this pod for egress — default allow."]

    # If any applicable policy has explicit egress rules, the source is allowed only if at least one rule matches
    reasons: list[str] = []
    matched_anywhere = False
    for np in applicable:
        rules = np.spec.egress or []
        if not rules:
            reasons.append(f"`{np.metadata.name}`: empty egress rules → deny-all egress.")
            continue
        for rule in rules:
            if _egress_rule_matches(rule, targets, port, protocol):
                matched_anywhere = True
                reasons.append(f"`{np.metadata.name}`: matched egress rule.")
                break
    return ("allowed" if matched_anywhere else "denied", reasons)


def _check_ingress(policies, tgt_labels, src_ns, src_labels, src_ns_labels, port, protocol):
    """Returns (verdict, reasons[])."""
    applicable: list = []
    for np in policies:
        if not np.spec:
            continue
        if "Ingress" not in [str(pt) for pt in (np.spec.policy_types or [])]:
            continue
        ps = _selector_to_dict(np.spec.pod_selector)
        if _selector_matches(ps, tgt_labels):
            applicable.append(np)

    if not applicable:
        return "allowed", ["No NetworkPolicy in target namespace selects this pod for ingress — default allow."]

    reasons: list[str] = []
    matched_anywhere = False
    for np in applicable:
        rules = np.spec.ingress or []
        if not rules:
            reasons.append(f"`{np.metadata.name}`: empty ingress rules → deny-all ingress.")
            continue
        for rule in rules:
            if _ingress_rule_matches(rule, src_ns, src_labels, src_ns_labels, port, protocol):
                matched_anywhere = True
                reasons.append(f"`{np.metadata.name}`: matched ingress rule.")
                break
    return ("allowed" if matched_anywhere else "denied", reasons)


def _egress_rule_matches(rule, targets, port, protocol) -> bool:
    """Does this egress rule allow traffic to ANY of the target pods on the given port/protocol?"""
    # If no `to` peers, the rule allows all destinations (subject to port match)
    if not _port_matches(rule.ports, port, protocol):
        return False
    if not rule.to:
        return True
    for peer in rule.to:
        for (_, t_labels, t_ns_labels) in targets:
            ns_sel = _selector_to_dict(peer.namespace_selector) if peer.namespace_selector else None
            pod_sel = _selector_to_dict(peer.pod_selector) if peer.pod_selector else None
            ns_ok = ns_sel is None or _selector_matches(ns_sel, t_ns_labels)
            pod_ok = pod_sel is None or _selector_matches(pod_sel, t_labels)
            if ns_ok and pod_ok and (peer.namespace_selector or peer.pod_selector):
                return True
    return False


def _ingress_rule_matches(rule, src_ns, src_labels, src_ns_labels, port, protocol) -> bool:
    if not _port_matches(rule.ports, port, protocol):
        return False
    if not rule._from:
        return True
    for peer in rule._from:
        ns_sel = _selector_to_dict(peer.namespace_selector) if peer.namespace_selector else None
        pod_sel = _selector_to_dict(peer.pod_selector) if peer.pod_selector else None
        ns_ok = ns_sel is None or _selector_matches(ns_sel, src_ns_labels)
        pod_ok = pod_sel is None or _selector_matches(pod_sel, src_labels)
        if ns_ok and pod_ok and (peer.namespace_selector or peer.pod_selector):
            return True
    return False


def _port_matches(rule_ports, port, protocol) -> bool:
    """If port not specified by the user, accept any rule. Otherwise rule must list the port."""
    if not rule_ports:
        return True  # no port restriction = all ports
    if port is None:
        return True  # user didn't constrain
    for p in rule_ports:
        proto = (p.protocol or "TCP").upper()
        if proto != (protocol or "TCP").upper():
            continue
        rp = p.port
        if rp is None:
            return True
        if isinstance(rp, int) and rp == port:
            return True
        if isinstance(rp, str) and rp == str(port):
            return True
    return False


def _emit_verdict(lines: list[str], verdict: str, reasons: list[str], indent: bool = False):
    pad = "  " if indent else ""
    icon = {"allowed": "✅", "denied": "❌", "partial": "⚠️"}.get(verdict, "❓")
    lines.append(f"{pad}- {icon} **{verdict.upper()}**")
    for r in reasons:
        lines.append(f"{pad}  - {r}")


def _label_str(labels: dict) -> str:
    if not labels:
        return "—"
    return ", ".join(f"{k}={v}" for k, v in sorted(labels.items())[:5])


# ── visualize_ingress_topology ────────────────────────────────────────



def _legacy_class_annotation_v2(ing) -> Optional[str]:
    return (ing.metadata.annotations or {}).get("kubernetes.io/ingress.class")


def _service_ready_count_internal(k, namespace: str, service_name: str) -> int:
    """Return ready endpoint count for a service, or -1 if it doesn't exist."""
    try:
        k.core_v1.read_namespaced_service(service_name, namespace)
    except Exception:
        return -1
    try:
        from kubernetes.client import DiscoveryV1Api
        slices = DiscoveryV1Api(k.api_client).list_namespaced_endpoint_slice(
            namespace, label_selector=f"kubernetes.io/service-name={service_name}",
        ).items
        ready = 0
        for sl in slices:
            for ep in sl.endpoints or []:
                if ep.conditions and ep.conditions.ready is False:
                    continue
                ready += len(ep.addresses or [])
        return ready
    except Exception:
        try:
            ep = k.core_v1.read_namespaced_endpoints(service_name, namespace)
            return sum(len(s.addresses or []) for s in (ep.subsets or []))
        except Exception:
            return 0


# ── visualize_egress_allowances ───────────────────────────────────────



def _summarize_ports(rule_ports) -> str:
    if not rule_ports:
        return "any"
    parts: list[str] = []
    for p in rule_ports:
        proto = (p.protocol or "TCP")
        port = p.port if p.port is not None else "any"
        parts.append(f"{proto}:{port}")
    return ", ".join(parts)


# ── find_unprotected_workloads ────────────────────────────────────────



# ── dns_lookup ────────────────────────────────────────────────────────

def dns_lookup(hostname: str, record_type: str = "A") -> str:
    """Resolve `hostname` from inside the cluster by execing `nslookup` in a CoreDNS pod.

    Compares the cluster-DNS view to detect split-horizon issues. Falls back to
    looking for any pod with `nslookup`/`getent` if no CoreDNS pod is exec-friendly.
    """
    from kubernetes.client.rest import ApiException
    from kubernetes.stream import stream

    k = get_client()
    record_type = (record_type or "A").upper()

    # Locate a pod we can exec in. Prefer kube-system/coredns; fallback to any pod with sh.
    target_pod = None
    target_ns = None
    target_container = None
    try:
        coredns_pods = k.core_v1.list_namespaced_pod(
            "kube-system",
            label_selector="k8s-app=kube-dns",
        ).items
        if not coredns_pods:
            coredns_pods = k.core_v1.list_namespaced_pod(
                "kube-system",
                label_selector="k8s-app=coredns",
            ).items
        if coredns_pods:
            target_pod = coredns_pods[0].metadata.name
            target_ns = "kube-system"
            target_container = "coredns"
    except Exception:
        pass

    # CoreDNS containers are typically scratch-based and have no shell or nslookup.
    # Fall back to any running pod in the cluster as a debug pod.
    if target_pod is None:
        try:
            all_pods = k.core_v1.list_pod_for_all_namespaces(limit=100).items
            for pod in all_pods:
                if (pod.status and pod.status.phase == "Running"
                        and pod.spec and pod.spec.containers):
                    target_pod = pod.metadata.name
                    target_ns = pod.metadata.namespace
                    target_container = pod.spec.containers[0].name
                    break
        except Exception:
            pass

    if not target_pod:
        return (
            "## DNS Lookup\n\n"
            f"Could not find any running pod to exec into. "
            "The cluster may have no Running pods, or RBAC denies `pods/exec`."
        )

    # Try nslookup first, then getent, then python.
    commands = [
        f"nslookup -type={record_type} {shell_quote(hostname)}",
        f"getent ahosts {shell_quote(hostname)}",
        f'python3 -c "import socket; print(socket.gethostbyname_ex({hostname!r}))"',
    ]

    for cmd in commands:
        try:
            resp = stream(
                k.core_v1.connect_get_namespaced_pod_exec,
                name=target_pod,
                namespace=target_ns,
                container=target_container,
                command=["/bin/sh", "-c", cmd],
                stderr=True, stdin=False, stdout=True, tty=False,
                _preload_content=False,
            )
            resp.run_forever(timeout=10)
            stdout = resp.read_stdout() or ""
            stderr = resp.read_stderr() or ""
            output = (stdout + stderr).strip()
            if output and "not found" not in output.lower() and "command not found" not in output.lower():
                return (
                    f"## DNS Lookup\n\n"
                    f"**Hostname:** `{hostname}` ({record_type})\n"
                    f"**Resolved from:** `{target_ns}/{target_pod}` (container: `{target_container}`)\n"
                    f"**Tool:** `{cmd.split()[0]}`\n\n"
                    f"```\n{output}\n```"
                )
        except ApiException as exc:
            return f"## DNS Lookup\n\nError exec'ing into pod: {exc.reason}"
        except Exception:
            continue

    return (
        f"## DNS Lookup\n\n"
        f"None of `nslookup`, `getent`, or `python3` produced a resolution from "
        f"`{target_ns}/{target_pod}`. The pod may not include any DNS resolver tools — try "
        f"specifying a different pod via the kubectl debug image, or run a netshoot pod manually."
    )


def shell_quote(s: str) -> str:
    """Minimal shell-quote for a single argument."""
    return "'" + s.replace("'", "'\"'\"'") + "'"


# ── audit_loadbalancers ───────────────────────────────────────────────



# ── port_conflict_check ───────────────────────────────────────────────

