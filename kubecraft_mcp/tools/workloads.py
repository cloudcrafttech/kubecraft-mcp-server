"""Wave 6 workload tools: DaemonSet, StatefulSet, CronJob/Job, pod disruption analysis."""

from __future__ import annotations

import time
from typing import Optional

from kubernetes.client import PolicyV1Api
from kubernetes.client.rest import ApiException

from kubecraft_mcp.k8s.client import get_client
from kubecraft_mcp.k8s.formatters import age, format_table, truncate

_MAX_ROWS = 200


def _dry_run_param(dry_run: bool) -> Optional[str]:
    return "All" if dry_run else None


# ── DaemonSet ─────────────────────────────────────────────────────────

def list_daemonsets(namespace: Optional[str] = None) -> str:
    """List DaemonSets with desired/ready/available counts, node selector, and update strategy."""
    k = get_client()

    try:
        if namespace:
            items = k.apps_v1.list_namespaced_daemon_set(namespace).items
            scope = f"namespace `{namespace}`"
        else:
            items = k.apps_v1.list_daemon_set_for_all_namespaces().items
            scope = "all namespaces"
    except ApiException as exc:
        return f"Error listing DaemonSets: {exc.reason}"

    if not items:
        return f"No DaemonSets found in {scope}."

    rows = []
    for ds in items:
        ns = ds.metadata.namespace or "?"
        name = ds.metadata.name or "?"
        st = ds.status or type("S", (), {
            "desired_number_scheduled": 0, "number_ready": 0,
            "number_available": 0, "updated_number_scheduled": 0,
        })()
        desired = st.desired_number_scheduled or 0
        ready = st.number_ready or 0
        avail = st.number_available or 0
        updated = st.updated_number_scheduled or 0

        node_sel = "—"
        if ds.spec and ds.spec.template and ds.spec.template.spec and ds.spec.template.spec.node_selector:
            node_sel = truncate(
                ",".join(f"{k_}={v}" for k_, v in sorted(ds.spec.template.spec.node_selector.items())),
                36,
            )

        strategy = "—"
        if ds.spec and ds.spec.update_strategy:
            strategy = ds.spec.update_strategy.type or "—"

        rows.append([ns, name, str(desired), str(ready), str(avail), str(updated), node_sel, strategy, age(ds.metadata.creation_timestamp)])

    rows.sort(key=lambda r: (r[0], r[1]))
    table = format_table(
        ["NAMESPACE", "NAME", "DESIRED", "READY", "AVAILABLE", "UPDATED", "NODE_SELECTOR", "STRATEGY", "AGE"],
        rows[:_MAX_ROWS],
    )
    if len(rows) > _MAX_ROWS:
        table += f"\n\n*(Showing {_MAX_ROWS} of {len(rows)} DaemonSets.)*"
    return table




# ── StatefulSet ───────────────────────────────────────────────────────

def list_statefulsets(namespace: Optional[str] = None) -> str:
    """List StatefulSets with ready/updated counts, update strategy, and headless service."""
    k = get_client()

    try:
        if namespace:
            items = k.apps_v1.list_namespaced_stateful_set(namespace).items
            scope = f"namespace `{namespace}`"
        else:
            items = k.apps_v1.list_stateful_set_for_all_namespaces().items
            scope = "all namespaces"
    except ApiException as exc:
        return f"Error listing StatefulSets: {exc.reason}"

    if not items:
        return f"No StatefulSets found in {scope}."

    rows = []
    for sts in items:
        ns = sts.metadata.namespace or "?"
        name = sts.metadata.name or "?"
        replicas = sts.spec.replicas if sts.spec else 0
        st = sts.status
        ready = (st.ready_replicas or 0) if st else 0
        updated = (st.updated_replicas or 0) if st else 0

        strategy = "—"
        if sts.spec and sts.spec.update_strategy:
            strategy = sts.spec.update_strategy.type or "—"

        service = (sts.spec.service_name if sts.spec else None) or "—"

        rows.append([
            ns, name, f"{ready}/{replicas or 0}", str(updated),
            strategy, service, age(sts.metadata.creation_timestamp),
        ])

    rows.sort(key=lambda r: (r[0], r[1]))
    table = format_table(
        ["NAMESPACE", "NAME", "READY", "UPDATED", "STRATEGY", "SERVICE", "AGE"],
        rows[:_MAX_ROWS],
    )
    if len(rows) > _MAX_ROWS:
        table += f"\n\n*(Showing {_MAX_ROWS} of {len(rows)} StatefulSets.)*"
    return table






# ── CronJob / Job ─────────────────────────────────────────────────────

def list_cronjobs(namespace: Optional[str] = None) -> str:
    """List CronJobs with schedule, suspend status, active count, and last schedule time."""
    k = get_client()

    try:
        if namespace:
            items = k.batch_v1.list_namespaced_cron_job(namespace).items
            scope = f"namespace `{namespace}`"
        else:
            items = k.batch_v1.list_cron_job_for_all_namespaces().items
            scope = "all namespaces"
    except ApiException as exc:
        return f"Error listing CronJobs: {exc.reason}"

    if not items:
        return f"No CronJobs found in {scope}."

    rows = []
    for cj in items:
        ns = cj.metadata.namespace or "?"
        name = cj.metadata.name or "?"
        schedule = (cj.spec.schedule if cj.spec else None) or "—"
        suspend = "true" if (cj.spec and cj.spec.suspend) else "false"
        active = len(cj.status.active or []) if cj.status else 0
        last_schedule = age(cj.status.last_schedule_time) if (cj.status and cj.status.last_schedule_time) else "—"

        rows.append([ns, name, schedule, suspend, str(active), last_schedule, age(cj.metadata.creation_timestamp)])

    rows.sort(key=lambda r: (r[0], r[1]))
    return format_table(
        ["NAMESPACE", "NAME", "SCHEDULE", "SUSPEND", "ACTIVE", "LAST_SCHEDULE", "AGE"],
        rows[:_MAX_ROWS],
    )


def list_jobs(namespace: Optional[str] = None) -> str:
    """List Jobs with completion status, duration, and succeeded/failed counts."""
    k = get_client()

    try:
        if namespace:
            items = k.batch_v1.list_namespaced_job(namespace).items
            scope = f"namespace `{namespace}`"
        else:
            items = k.batch_v1.list_job_for_all_namespaces().items
            scope = "all namespaces"
    except ApiException as exc:
        return f"Error listing Jobs: {exc.reason}"

    if not items:
        return f"No Jobs found in {scope}."

    rows = []
    for job in items:
        ns = job.metadata.namespace or "?"
        name = job.metadata.name or "?"

        completions = (job.spec.completions if job.spec else None) or 1
        succeeded = (job.status.succeeded or 0) if job.status else 0
        failed = (job.status.failed or 0) if job.status else 0
        comp_str = f"{succeeded}/{completions}"

        # Duration
        duration = "—"
        if job.status and job.status.start_time:
            end = job.status.completion_time or None
            if end:
                delta = end - job.status.start_time
                secs = int(delta.total_seconds())
                if secs < 60:
                    duration = f"{secs}s"
                elif secs < 3600:
                    duration = f"{secs // 60}m{secs % 60}s"
                else:
                    duration = f"{secs // 3600}h{(secs % 3600) // 60}m"
            else:
                duration = "running"

        # Status
        status = "Running"
        if job.status and job.status.conditions:
            for cond in job.status.conditions:
                if cond.type == "Complete" and cond.status == "True":
                    status = "Complete"
                    break
                if cond.type == "Failed" and cond.status == "True":
                    status = "Failed"
                    break

        rows.append([ns, name, comp_str, str(failed), duration, status, age(job.metadata.creation_timestamp)])

    rows.sort(key=lambda r: (r[0], r[1]))
    return format_table(
        ["NAMESPACE", "NAME", "COMPLETIONS", "FAILED", "DURATION", "STATUS", "AGE"],
        rows[:_MAX_ROWS],
    )




# ── Pod Disruption Analysis ───────────────────────────────────────────

def _match_labels(selector_labels: dict[str, str], pod_labels: dict[str, str]) -> bool:
    """Return True if all selector labels match the pod labels."""
    for k_, v in selector_labels.items():
        if pod_labels.get(k_) != v:
            return False
    return True


