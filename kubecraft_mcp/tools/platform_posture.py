"""Wave 2: storage, cert-manager, NetworkPolicy, and service endpoint readiness (read-only)."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional

from kubernetes.client import DiscoveryV1Api, StorageV1Api

from kubecraft_mcp.k8s.client import get_client
from kubecraft_mcp.k8s.formatters import format_table, truncate

CERT_MANAGER_GROUP = "cert-manager.io"
_MAX_ROWS = 200


def _fmt_ts(ts) -> str:
    if ts is None:
        return "—"
    if isinstance(ts, datetime):
        if ts.tzinfo is None:
            ts = ts.replace(tzinfo=timezone.utc)
        return ts.strftime("%Y-%m-%d %H:%M UTC")
    return str(ts)[:32]


def list_storage_overview(namespace: Optional[str] = None) -> str:
    """PVCs, PVs, StorageClasses, and VolumeAttachments with problem flags."""
    k = get_client()
    storage = StorageV1Api(k.api_client)
    lines: list[str] = ["## Storage overview", ""]

    # StorageClasses
    try:
        scs = storage.list_storage_class().items
    except Exception as exc:
        lines.append(f"### StorageClasses\n\n*Error: {exc}*")
        scs = []

    if scs:
        rows = []
        for sc in scs:
            meta = sc.metadata
            ann = meta.annotations or {}
            is_default = ann.get("storageclass.kubernetes.io/is-default-class") == "true"
            prov = sc.provisioner or "—"
            rp = getattr(sc, "reclaim_policy", None) or "—"
            vbm = getattr(sc, "volume_binding_mode", None) or "—"
            rows.append([
                meta.name or "?",
                "default" if is_default else "—",
                truncate(prov, 40),
                str(rp),
                str(vbm),
            ])
        rows.sort(key=lambda r: r[0])
        lines.append("### StorageClasses")
        lines.append(format_table(["NAME", "DEFAULT", "PROVISIONER", "RECLAIM", "BINDING"], rows[:_MAX_ROWS]))
        lines.append("")

    # PVCs
    try:
        if namespace:
            pvcs = k.core_v1.list_namespaced_persistent_volume_claim(namespace).items
            scope = f"namespace `{namespace}`"
        else:
            pvcs = k.core_v1.list_persistent_volume_claim_for_all_namespaces().items
            scope = "all namespaces"
    except Exception as exc:
        lines.append(f"### PersistentVolumeClaims\n\n*Error: {exc}*")
        pvcs = []

    if pvcs:
        rows = []
        for pvc in pvcs:
            ns = pvc.metadata.namespace or "?"
            name = pvc.metadata.name or "?"
            ph = (pvc.status.phase if pvc.status else None) or "?"
            vol = (pvc.spec.volume_name if pvc.spec else None) or "—"
            cap = "—"
            if pvc.status and pvc.status.capacity:
                cap = pvc.status.capacity.get("storage", "—")
            sc = (pvc.spec.storage_class_name if pvc.spec else None) or "—"
            flag = "—"
            if ph == "Pending":
                flag = "PENDING"
            elif ph == "Lost":
                flag = "LOST"
            elif ph == "Bound" and not vol:
                flag = "?"
            rows.append([ns, name, ph, vol, str(cap), sc, flag])
        rows.sort(key=lambda r: (r[0], r[1]))
        trunc = f" (showing up to {_MAX_ROWS})" if len(rows) > _MAX_ROWS else ""
        lines.append(f"### PersistentVolumeClaims ({scope}){trunc}")
        lines.append(format_table(["NAMESPACE", "NAME", "PHASE", "VOLUME", "CAP", "SC", "FLAG"], rows[:_MAX_ROWS]))
        lines.append("")

    # PVs (cluster-scoped)
    try:
        pvs = k.core_v1.list_persistent_volume().items
    except Exception as exc:
        lines.append(f"### PersistentVolumes\n\n*Error: {exc}*")
        pvs = []

    if pvs:
        rows = []
        for pv in pvs:
            name = pv.metadata.name or "?"
            ph = (pv.status.phase if pv.status else None) or "?"
            ref = pv.spec.claim_ref if pv.spec else None
            claim = f"{ref.namespace}/{ref.name}" if ref else "—"
            cap = "—"
            if pv.spec.capacity:
                cap = pv.spec.capacity.get("storage", "—")
            sc = (pv.spec.storage_class_name if pv.spec else None) or "—"
            flag = "—"
            if ph == "Released":
                flag = "RELEASED"
            elif ph == "Available":
                flag = "UNBOUND"
            rows.append([name, ph, claim, str(cap), sc, flag])
        rows.sort(key=lambda r: r[0])
        lines.append("### PersistentVolumes")
        lines.append(format_table(["NAME", "PHASE", "CLAIM", "CAP", "SC", "FLAG"], rows[:_MAX_ROWS]))
        lines.append("")

    # VolumeAttachments
    try:
        vas = storage.list_volume_attachment().items
    except Exception as exc:
        lines.append(f"### VolumeAttachments\n\n*Error: {exc}*")
        vas = []

    if vas:
        rows = []
        for va in vas:
            name = va.metadata.name or "?"
            node = getattr(va.spec, "node_name", None) or "—"
            att = getattr(va.spec, "attacher", None) or "—"
            pv_name = "—"
            if va.spec and va.spec.source and va.spec.source.persistent_volume_name:
                pv_name = va.spec.source.persistent_volume_name
            attached = getattr(va.status, "attached", None)
            rows.append([name, node, truncate(att, 28), pv_name, str(attached) if attached is not None else "—"])
        rows.sort(key=lambda r: r[0])
        lines.append("### VolumeAttachments")
        lines.append(format_table(["NAME", "NODE", "ATTACHER", "PV", "ATTACHED"], rows[:_MAX_ROWS]))
        lines.append("")

    lines.append(
        "**Flags:** PENDING/LOST (PVC), RELEASED/UNBOUND (PV) warrant follow-up. "
        "UNBOUND PVs are reclaimable capacity."
    )
    return "\n".join(lines).strip()


def _cert_manager_version(k) -> str:
    try:
        from kubernetes import client as k8s_client

        for g in k8s_client.ApisApi(k.api_client).get_api_versions().groups:
            if g.name == CERT_MANAGER_GROUP and g.preferred_version:
                return g.preferred_version.version
    except Exception:
        pass
    return "v1"




def _np_selector_summary(spec: dict) -> str:
    ps = (spec or {}).get("podSelector") or {}
    match_labels = ps.get("matchLabels") or {}
    match_exprs = ps.get("matchExpressions") or []
    if not match_labels and not match_exprs:
        return "all pods"
    if match_labels:
        return truncate(",".join(f"{k}={v}" for k, v in sorted(match_labels.items())), 36)
    return f"{len(match_exprs)} expr(s)"


def _np_might_deny_all(spec: dict, policy_types: list) -> bool:
    """Heuristic: podSelector matches all pods in namespace and no ingress rules when Ingress is in policyTypes."""
    spec = spec or {}
    pt = policy_types or spec.get("policyTypes") or []
    if "Ingress" not in pt:
        return False
    ps = spec.get("podSelector") or {}
    if ps.get("matchLabels") or ps.get("matchExpressions"):
        return False
    ingress = spec.get("ingress")
    if ingress is None:
        return True
    return len(ingress) == 0


def summarize_network_policies(namespace: Optional[str] = None) -> str:
    """Per-namespace NetworkPolicy counts, selectors, and possible default-deny ingress heuristics."""
    k = get_client()
    try:
        if namespace:
            nps = k.networking_v1.list_namespaced_network_policy(namespace).items
            scope = f"namespace `{namespace}`"
        else:
            nps = k.networking_v1.list_network_policy_for_all_namespaces().items
            scope = "all namespaces"
    except Exception as exc:
        return f"Error listing NetworkPolicies: {exc}"

    if not nps:
        return f"No NetworkPolicies in {scope}."

    rows = []
    by_ns: dict[str, int] = {}
    for np in nps:
        ns = np.metadata.namespace or "?"
        name = np.metadata.name or "?"
        spec = np.spec
        policy_types = [str(p) for p in (spec.policy_types or [])] if spec else []
        spec_dict: dict
        if not spec:
            spec_dict = {"podSelector": {}, "ingress": None, "policyTypes": policy_types}
            ing, egr = 0, 0
        else:
            ps_dict = spec.pod_selector.to_dict() if spec.pod_selector else {}
            if spec.ingress is None:
                ing = -1
                spec_dict = {"podSelector": ps_dict, "ingress": None, "policyTypes": policy_types}
            else:
                ing = len(spec.ingress)
                spec_dict = {
                    "podSelector": ps_dict,
                    "ingress": [x.to_dict() for x in spec.ingress],
                    "policyTypes": policy_types,
                }
            if spec.egress is None:
                egr = -1
            else:
                egr = len(spec.egress)
        note = ""
        if _np_might_deny_all(spec_dict, policy_types):
            note = "possible deny-all ingress"
        rows.append([ns, name, _np_selector_summary(spec_dict), ing, egr, ",".join(policy_types) or "—", note])
        by_ns[ns] = by_ns.get(ns, 0) + 1

    rows.sort(key=lambda r: (r[0], r[1]))
    summary = ", ".join(f"{n}={c}" for n, c in sorted(by_ns.items())[:40])
    if len(by_ns) > 40:
        summary += ", …"

    header = (
        f"## NetworkPolicies ({scope})\n\n"
        f"**Counts by namespace:** {summary}\n\n"
        "Ingress rule count **-1** means omitted (often treated as no ingress rules). "
        "`possible deny-all ingress` is a heuristic (empty podSelector + no ingress).\n\n"
    )
    table = format_table(
        ["NAMESPACE", "NAME", "POD_SELECTOR", "ING_RULES", "EGR_RULES", "POLICY_TYPES", "NOTE"],
        rows[:_MAX_ROWS],
    )
    if len(rows) > _MAX_ROWS:
        table += f"\n\n*(Truncated; showing {_MAX_ROWS} of {len(rows)} policies.)*"
    return header + table


def _legacy_ep_ready(ep) -> tuple[int, int]:
    """Return (ready_addresses, not_ready_addresses) from v1 Endpoints."""
    ready, not_ready = 0, 0
    for s in ep.subsets or []:
        ready += len(s.addresses or [])
        not_ready += len(s.not_ready_addresses or [])
    return ready, not_ready


def _slice_ready_count(slices: list) -> int:
    """Sum addresses on EndpointSlice endpoints marked Ready (missing Ready → treat as ready)."""
    total = 0
    for sl in slices:
        for ep in sl.endpoints or []:
            ready_ok = True
            for c in ep.conditions or []:
                if getattr(c, "type", None) == "Ready" and getattr(c, "status", None) == "False":
                    ready_ok = False
                    break
            if ready_ok:
                total += len(ep.addresses or [])
    return total


