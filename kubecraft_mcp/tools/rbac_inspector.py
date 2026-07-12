"""Read-only RBAC inspection: risky rules and binding overview."""

from __future__ import annotations

from typing import Optional

from kubernetes.client import RbacAuthorizationV1Api

from kubecraft_mcp.k8s.client import get_client
from kubecraft_mcp.k8s.formatters import format_table


_MAX_RISKY = 80
_MAX_BINDINGS = 40


def _rule_risks(api_groups: list[str], resources: list[str], verbs: list[str]) -> list[str]:
    risks: list[str] = []
    ag = set(api_groups or [])
    rs = set(resources or [])
    vb = set(verbs or [])
    if "*" in vb:
        risks.append("wildcard verb")
    if "*" in rs:
        risks.append("wildcard resource")
    if "*" in ag:
        risks.append("wildcard apiGroup")
    for priv in ("escalate", "bind", "impersonate"):
        if priv in vb:
            risks.append(f"verb:{priv}")
    if "*" in rs and "*" in vb:
        risks.append("cluster-admin-like rule")
    return risks


def inspect_rbac(namespace: Optional[str] = None) -> str:
    """Summarize RBAC: risky ClusterRole/Role rules and a sample of bindings."""
    k = get_client()
    rbac = RbacAuthorizationV1Api(k.api_client)

    risky_cluster: list[list[str]] = []
    try:
        crs = rbac.list_cluster_role().items
    except Exception as exc:
        return f"Error listing ClusterRoles: {exc}"

    for cr in crs:
        name = cr.metadata.name or "?"
        for i, rule in enumerate(cr.rules or []):
            risks = _rule_risks(
                list(rule.api_groups or []),
                list(rule.resources or []),
                list(rule.verbs or []),
            )
            if risks:
                risky_cluster.append([name, str(i), ", ".join(risks)])

    risky_roles: list[list[str]] = []
    scope = "all namespaces"
    try:
        if namespace:
            rl = rbac.list_namespaced_role(namespace).items
            scope = f"namespace `{namespace}`"
        else:
            rl = rbac.list_role_for_all_namespaces().items
    except Exception as exc:
        rl = []
        scope = f"could not list Roles: {exc}"

    for role in rl:
        ns = role.metadata.namespace or "?"
        nm = role.metadata.name or "?"
        for i, rule in enumerate(role.rules or []):
            risks = _rule_risks(
                list(rule.api_groups or []),
                list(rule.resources or []),
                list(rule.verbs or []),
            )
            if risks:
                risky_roles.append([ns, nm, str(i), ", ".join(risks)])

    risky_cluster.sort(key=lambda r: (r[0], int(r[1])))
    risky_roles.sort(key=lambda r: (r[0], r[1], int(r[2])))

    cr_trunc = ""
    if len(risky_cluster) > _MAX_RISKY:
        cr_trunc = f"\n(showing first {_MAX_RISKY} of {len(risky_cluster)} risky ClusterRole rules)\n"
        risky_cluster = risky_cluster[:_MAX_RISKY]

    rr_trunc = ""
    if len(risky_roles) > _MAX_RISKY:
        rr_trunc = f"\n(showing first {_MAX_RISKY} of {len(risky_roles)} risky Role rules)\n"
        risky_roles = risky_roles[:_MAX_RISKY]

    lines: list[str] = [
        "## RBAC inspection (read-only)",
        "",
        "Highlights rules with wildcard apiGroups/resources/verbs or sensitive verbs "
        "(escalate, bind, impersonate). Review in cluster context — some are expected "
        "(e.g. `system:` ClusterRoles).",
        "",
        "### Risky ClusterRole rules",
        cr_trunc or "",
    ]
    if risky_cluster:
        lines.append(
            format_table(["CLUSTERROLE", "RULE#", "RISKS"], risky_cluster),
        )
    else:
        lines.append("*No ClusterRole rules matched the risk heuristics.*")

    lines.extend(["", f"### Risky Role rules ({scope})", rr_trunc or ""])
    if risky_roles:
        lines.append(
            format_table(["NAMESPACE", "ROLE", "RULE#", "RISKS"], risky_roles),
        )
    else:
        lines.append("*No Role rules matched the risk heuristics.*")

    # Bindings sample
    lines.extend(["", "### ClusterRoleBindings (sample)"])
    try:
        crbs = rbac.list_cluster_role_binding().items
    except Exception as exc:
        lines.append(f"Could not list ClusterRoleBindings: {exc}")
        return "\n".join(lines)

    bind_rows: list[list[str]] = []
    for crb in crbs[:_MAX_BINDINGS]:
        ref = crb.role_ref
        role = f"{ref.kind}/{ref.name}" if ref else "?"
        subs = crb.subjects or []
        kinds = ",".join(sorted({s.kind for s in subs})) or "—"
        bind_rows.append([crb.metadata.name or "?", role, str(len(subs)), kinds])

    lines.append(
        format_table(["BINDING", "ROLE_REF", "SUBJECTS", "SUBJECT_KINDS"], bind_rows),
    )
    if len(crbs) > _MAX_BINDINGS:
        lines.append(f"\n*(Showing {_MAX_BINDINGS} of {len(crbs)} ClusterRoleBindings.)*")

    return "\n".join(lines)
