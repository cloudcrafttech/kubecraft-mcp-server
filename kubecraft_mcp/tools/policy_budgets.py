"""PodDisruptionBudget listing with disruption budget vs current pod health."""

from __future__ import annotations

from typing import Optional

from kubernetes.client import PolicyV1Api

from kubecraft_mcp.k8s.client import get_client
from kubecraft_mcp.k8s.formatters import format_table


def _format_int_or_string(val) -> str:
    if val is None:
        return "—"
    if hasattr(val, "str_val") and val.str_val is not None:
        return val.str_val
    if hasattr(val, "int_val") and val.int_val is not None:
        return str(val.int_val)
    return str(val)


def list_pod_disruption_budgets(namespace: Optional[str] = None) -> str:
    """List PDBs in one namespace or cluster-wide; relate policy to current healthy pods."""
    k = get_client()
    api = PolicyV1Api(k.api_client)

    if namespace:
        try:
            lst = api.list_namespaced_pod_disruption_budget(namespace)
        except Exception as exc:
            return f"Error listing PodDisruptionBudgets in '{namespace}': {exc}"
        items = lst.items
        header_ns = f"namespace `{namespace}`"
    else:
        try:
            lst = api.list_pod_disruption_budget_for_all_namespaces()
        except Exception as exc:
            return f"Error listing PodDisruptionBudgets (all namespaces): {exc}"
        items = lst.items
        header_ns = "all namespaces"

    if not items:
        return f"No PodDisruptionBudgets found in {header_ns}."

    rows = []
    for pdb in items:
        meta = pdb.metadata
        ns = meta.namespace or "?"
        name = meta.name or "?"
        spec = pdb.spec or None
        min_av = _format_int_or_string(spec.min_available if spec else None)
        max_un = _format_int_or_string(spec.max_unavailable if spec else None)
        selector = ""
        if spec and spec.selector and spec.selector.match_labels:
            selector = ",".join(f"{k}={v}" for k, v in sorted(spec.selector.match_labels.items()))

        st = pdb.status or None
        current = getattr(st, "current_healthy", None) if st else None
        desired = getattr(st, "desired_healthy", None) if st else None
        expected = getattr(st, "expected_pods", None) if st else None
        disrupted = getattr(st, "disrupted_pods", None) if st else None
        health_col = f"{current or 0}/{desired or 0} healthy (expected {expected or '?'})"
        if disrupted is not None:
            health_col += f", disrupted {disrupted}"

        ok = True
        if desired is not None and current is not None and current < desired:
            ok = False

        status_flag = "OK" if ok else "WARN"
        rows.append([ns, name, min_av, max_un, status_flag, health_col, selector or "—"])

    rows.sort(key=lambda r: (r[0], r[1]))
    table = format_table(
        ["NAMESPACE", "NAME", "minAvail", "maxUnavail", "STATUS", "HEALTH", "SELECTOR"],
        rows,
    )
    return (
        f"PodDisruptionBudgets ({header_ns}). WARN = current healthy below desired.\n\n"
        + table
    )
