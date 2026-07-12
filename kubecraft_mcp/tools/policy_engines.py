"""Read-only summaries for Kyverno and Gatekeeper policy engines."""

from __future__ import annotations

from typing import Any, Optional

from kubernetes.client import ApiextensionsV1Api

from kubecraft_mcp.k8s.client import get_client
from kubecraft_mcp.k8s.formatters import format_table, truncate

_WGPOLICY_GROUP = "wgpolicyk8s.io"
_KYVERNO_GROUP = "kyverno.io"
_GATEKEEPER_CONSTRAINT_GROUP = "constraints.gatekeeper.sh"
_GATEKEEPER_TEMPLATE_GROUP = "templates.gatekeeper.sh"


def _try_list_cluster(k, group: str, version: str, plural: str) -> tuple[list, Optional[str]]:
    try:
        r = k.custom_objects.list_cluster_custom_object(group, version, plural)
        return list(r.get("items", [])), None
    except Exception as exc:
        return [], str(exc)


def _try_list_all_ns(k, group: str, version: str, plural: str) -> tuple[list, Optional[str]]:
    items: list = []
    err: Optional[str] = None
    try:
        nss = k.core_v1.list_namespace().items
    except Exception as exc:
        return [], str(exc)
    for ns_obj in nss:
        ns = ns_obj.metadata.name
        try:
            r = k.custom_objects.list_namespaced_custom_object(group, version, ns, plural)
            items.extend(r.get("items", []))
        except Exception as e:
            err = str(e)
    return items, err


def _kyverno_policy_reports(k) -> tuple[str, list[list[str]]]:
    rows: list[list[str]] = []
    note = ""
    for version in ("v1alpha2", "v1beta1"):
        cpr, err = _try_list_cluster(k, _WGPOLICY_GROUP, version, "clusterpolicyreports")
        if cpr:
            for obj in cpr:
                meta = obj.get("metadata", {})
                status = obj.get("status", {}) or {}
                summ = status.get("summary") or {}
                rows.append([
                    "ClusterPolicyReport",
                    "—",
                    meta.get("name", "?"),
                    str(summ.get("pass", "—")),
                    str(summ.get("fail", "—")),
                    str(summ.get("warn", "—")),
                    str(summ.get("error", "—")),
                    truncate(str(summ.get("skip", "—")), 8),
                ])
            note = f"`{_WGPOLICY_GROUP}/{version}`"
            break
        if err and "404" not in err.lower():
            note = err[:200]

    pr_err: Optional[str] = None
    for version in ("v1alpha2", "v1beta1"):
        prs, pr_err = _try_list_all_ns(k, _WGPOLICY_GROUP, version, "policyreports")
        if prs:
            for obj in prs:
                meta = obj.get("metadata", {})
                status = obj.get("status", {}) or {}
                summ = status.get("summary") or {}
                rows.append([
                    "PolicyReport",
                    meta.get("namespace", "?"),
                    meta.get("name", "?"),
                    str(summ.get("pass", "—")),
                    str(summ.get("fail", "—")),
                    str(summ.get("warn", "—")),
                    str(summ.get("error", "—")),
                    truncate(str(summ.get("skip", "—")), 8),
                ])
            note = (note + " " if note else "") + f"`policyreports {_WGPOLICY_GROUP}/{version}`"
            break

    if not rows and pr_err:
        return f"*Could not list Kyverno policy reports: {pr_err}*", []

    header = "## Kyverno (PolicyReport API)\n\n"
    if not rows:
        header += (
            f"No PolicyReport / ClusterPolicyReport resources found (`{_WGPOLICY_GROUP}`). "
            "Kyverno may be absent or policy reporting not installed.\n\n"
        )
    else:
        header += f"API {note}\n\n"
        header += format_table(
            ["KIND", "NAMESPACE", "NAME", "PASS", "FAIL", "WARN", "ERR", "SKIP"],
            rows[:150],
        )
        if len(rows) > 150:
            header += f"\n\n_(Showing 150 of {len(rows)}.)_"
        header += "\n\n"
    return header, rows


def _kyverno_policies_count(k) -> str:
    lines: list[str] = []
    for version in ("v1", "v2"):
        try:
            r = k.custom_objects.list_cluster_custom_object(
                _KYVERNO_GROUP, version, "clusterpolicies",
            )
            n = len(r.get("items", []))
            if n:
                lines.append(f"- **ClusterPolicy** (`{_KYVERNO_GROUP}/{version}`): {n}")
                break
        except Exception:
            continue
    for version in ("v1", "v2"):
        items, _ = _try_list_all_ns(k, _KYVERNO_GROUP, version, "policies")
        if items:
            lines.append(f"- **Policy** (`{_KYVERNO_GROUP}/{version}`): {len(items)}")
            break
    if not lines:
        return ""
    return "### Kyverno policies\n" + "\n".join(lines) + "\n\n"


def _gatekeeper_summary(k) -> str:
    crd_api = ApiextensionsV1Api(k.api_client)
    constraint_kinds: list[tuple[str, str, str]] = []
    try:
        for crd in crd_api.list_custom_resource_definition().items or []:
            spec = crd.spec
            if not spec or spec.group != _GATEKEEPER_CONSTRAINT_GROUP:
                continue
            kind = (spec.names.kind or "") if spec.names else ""
            if kind.endswith("Template") or kind in ("Config", "Provider"):
                continue
            plural = spec.names.plural if spec.names else ""
            ver = ""
            if spec.versions:
                ver = next(
                    (v.name for v in spec.versions if v.storage),
                    spec.versions[0].name,
                )
            if plural and ver:
                constraint_kinds.append((plural, ver, spec.scope or "Cluster"))
    except Exception as exc:
        return f"### Gatekeeper\n\n*CRD list error: {exc}*\n\n"

    if not constraint_kinds:
        if not k.has_api_group(_GATEKEEPER_TEMPLATE_GROUP):
            return ""
        return (
            "### Gatekeeper\n\n"
            f"`{_GATEKEEPER_CONSTRAINT_GROUP}` CRDs not found; "
            "Gatekeeper may use a different version.\n\n"
        )

    rows = []
    for plural, version, scope in constraint_kinds[:40]:
        try:
            if (scope or "").lower() == "namespaced":
                items, _ = _try_list_all_ns(k, _GATEKEEPER_CONSTRAINT_GROUP, version, plural)
            else:
                r = k.custom_objects.list_cluster_custom_object(
                    _GATEKEEPER_CONSTRAINT_GROUP, version, plural,
                )
                items = r.get("items", [])
            for obj in items:
                meta = obj.get("metadata", {}) or {}
                status = obj.get("status", {}) or {}
                tv = status.get("totalViolations")
                if tv is None:
                    tv = status.get("total_violations")
                rows.append([
                    plural,
                    meta.get("name", "?"),
                    str(tv if tv is not None else "—"),
                    truncate(str(status.get("violation", "") or ""), 36),
                ])
        except Exception as exc:
            rows.append([plural, "—", "—", truncate(str(exc), 36)])

    if not rows:
        return "### Gatekeeper\n\n_No constraint objects listed._\n\n"

    section = "### Gatekeeper constraints (sample)\n\n"
    section += format_table(["RESOURCE", "NAME", "TOTAL_VIOLATIONS", "NOTE"], rows[:120])
    if len(rows) > 120:
        section += f"\n\n_(Truncated; {len(rows)} rows sampled.)_"
    section += "\n\n"
    return section


def summarize_policy_engines() -> str:
    """Summarize Kyverno PolicyReports and Gatekeeper constraint violations when CRDs exist."""
    k = get_client()
    parts: list[str] = ["## Policy engines (read-only)", ""]

    kyverno_installed = k.has_api_group(_KYVERNO_GROUP) or k.has_api_group(_WGPOLICY_GROUP)
    gk_installed = k.has_api_group(_GATEKEEPER_CONSTRAINT_GROUP)

    if not kyverno_installed and not gk_installed:
        return (
            "## Policy engines (read-only)\n\n"
            "Neither **Kyverno** (`kyverno.io` / `wgpolicyk8s.io`) nor "
            "**Gatekeeper** (`constraints.gatekeeper.sh`) API groups were detected.\n\n"
            "Install Kyverno and/or Gatekeeper to populate this summary."
        )

    if kyverno_installed:
        parts.append(_kyverno_policies_count(k))
        hdr, _ = _kyverno_policy_reports(k)
        parts.append(hdr)

    if gk_installed:
        parts.append(_gatekeeper_summary(k))

    parts.append(
        "_Violation details may require `kubectl describe` or the engine UI; "
        "this tool aggregates CR status only._"
    )
    return "\n".join(parts).strip()
