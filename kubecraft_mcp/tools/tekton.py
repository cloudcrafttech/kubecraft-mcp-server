"""Tekton CI/CD integration tools: detect, list pipelines/tasks/runs, and visualize.

All tools use Kubernetes CRDs (tekton.dev) and work without extra config.
"""

from __future__ import annotations

import logging
from typing import Optional

from kubecraft_mcp.k8s.client import get_client
from kubecraft_mcp.k8s.formatters import age, format_table

logger = logging.getLogger(__name__)

TEKTON_GROUP = "tekton.dev"
TEKTON_VERSION = "v1"

_NOT_INSTALLED = (
    "Tekton is not installed on this cluster. "
    "The `tekton.dev` API group is not registered.\n\n"
    "All standard KubeCraft tools work on this cluster."
)


def _require_tekton() -> str | None:
    k = get_client()
    if not k.has_api_group(TEKTON_GROUP):
        return _NOT_INSTALLED
    return None


def _condition_status(obj: dict) -> tuple[str, str]:
    """Extract the Succeeded condition from a Tekton resource."""
    conditions = obj.get("status", {}).get("conditions", [])
    for c in conditions:
        if c.get("type") == "Succeeded":
            return c.get("status", "?"), c.get("reason", "")
    return "?", ""


def tekton_detect() -> str:
    """Detect whether Tekton is installed and report capabilities."""
    k = get_client()
    if not k.has_api_group(TEKTON_GROUP):
        version = k.version_api.get_code()
        return (
            f"This is a vanilla Kubernetes cluster (v{version.major}.{version.minor}).\n"
            f"Tekton (`{TEKTON_GROUP}`) is not installed.\n\n"
            "All standard KubeCraft tools work. Tekton tools will return a notice."
        )

    counts = {}
    for plural, label in [
        ("pipelines", "Pipelines"),
        ("pipelineruns", "PipelineRuns"),
        ("tasks", "Tasks"),
        ("taskruns", "TaskRuns"),
    ]:
        try:
            result = k.custom_objects.list_cluster_custom_object(
                group=TEKTON_GROUP, version=TEKTON_VERSION, plural=plural,
            )
            counts[label] = len(result.get("items", []))
        except Exception:
            counts[label] = "?"

    lines = ["## Tekton Detected", ""]
    for label, count in counts.items():
        lines.append(f"**{label}:** {count}")

    lines.append("")
    lines.append(
        "Available tools: `tekton_list_pipelines`, `tekton_list_runs`, "
        "`tekton_list_tasks`, `visualize_tekton`"
    )
    return "\n".join(lines)


def tekton_list_pipelines(namespace: Optional[str] = None) -> str:
    """List Tekton Pipelines with task count and last run status."""
    err = _require_tekton()
    if err:
        return err

    k = get_client()
    try:
        if namespace:
            result = k.custom_objects.list_namespaced_custom_object(
                group=TEKTON_GROUP, version=TEKTON_VERSION,
                namespace=namespace, plural="pipelines",
            )
        else:
            result = k.custom_objects.list_cluster_custom_object(
                group=TEKTON_GROUP, version=TEKTON_VERSION, plural="pipelines",
            )
    except Exception as exc:
        return f"Error listing Tekton pipelines: {exc}"

    items = result.get("items", [])
    if not items:
        scope = f"namespace '{namespace}'" if namespace else "all namespaces"
        return f"No Tekton pipelines found in {scope}."

    try:
        if namespace:
            runs_result = k.custom_objects.list_namespaced_custom_object(
                group=TEKTON_GROUP, version=TEKTON_VERSION,
                namespace=namespace, plural="pipelineruns",
            )
        else:
            runs_result = k.custom_objects.list_cluster_custom_object(
                group=TEKTON_GROUP, version=TEKTON_VERSION, plural="pipelineruns",
            )
        all_runs = runs_result.get("items", [])
    except Exception:
        all_runs = []

    pipeline_last_run: dict[str, dict] = {}
    for run in all_runs:
        ref = run.get("spec", {}).get("pipelineRef", {}).get("name", "")
        if not ref:
            continue
        ts = run.get("metadata", {}).get("creationTimestamp", "")
        existing_ts = pipeline_last_run.get(ref, {}).get("metadata", {}).get("creationTimestamp", "")
        if ts > existing_ts:
            pipeline_last_run[ref] = run

    rows = []
    for pipeline in items:
        meta = pipeline.get("metadata", {})
        spec = pipeline.get("spec", {})
        name = meta.get("name", "")
        task_count = len(spec.get("tasks", []))
        last_run = pipeline_last_run.get(name)
        if last_run:
            status, reason = _condition_status(last_run)
            run_status = f"{status} ({reason})" if reason else status
        else:
            run_status = "No runs"

        rows.append([
            meta.get("namespace", ""),
            name,
            str(task_count),
            run_status,
            age(meta.get("creationTimestamp")),
        ])

    return format_table(["NAMESPACE", "NAME", "TASKS", "LAST RUN", "AGE"], rows)


def tekton_list_runs(namespace: Optional[str] = None, limit: int = 20) -> str:
    """List recent Tekton PipelineRuns with status, duration, and start time."""
    err = _require_tekton()
    if err:
        return err

    k = get_client()
    try:
        if namespace:
            result = k.custom_objects.list_namespaced_custom_object(
                group=TEKTON_GROUP, version=TEKTON_VERSION,
                namespace=namespace, plural="pipelineruns",
            )
        else:
            result = k.custom_objects.list_cluster_custom_object(
                group=TEKTON_GROUP, version=TEKTON_VERSION, plural="pipelineruns",
            )
    except Exception as exc:
        return f"Error listing Tekton PipelineRuns: {exc}"

    items = result.get("items", [])
    if not items:
        scope = f"namespace '{namespace}'" if namespace else "all namespaces"
        return f"No Tekton PipelineRuns found in {scope}."

    items.sort(key=lambda x: x.get("metadata", {}).get("creationTimestamp", ""), reverse=True)

    rows = []
    for run in items[:limit]:
        meta = run.get("metadata", {})
        spec = run.get("spec", {})
        status_obj = run.get("status", {})
        status, reason = _condition_status(run)

        pipeline_name = spec.get("pipelineRef", {}).get("name", "inline")
        start = status_obj.get("startTime", "")
        completion = status_obj.get("completionTime", "")
        if start and completion:
            from datetime import datetime
            try:
                t1 = datetime.fromisoformat(start.replace("Z", "+00:00"))
                t2 = datetime.fromisoformat(completion.replace("Z", "+00:00"))
                duration = str(t2 - t1)
            except Exception:
                duration = "?"
        elif start:
            duration = "running"
        else:
            duration = "?"

        task_runs = status_obj.get("childReferences", [])

        rows.append([
            meta.get("namespace", ""),
            meta.get("name", ""),
            pipeline_name,
            f"{status} ({reason})" if reason else status,
            duration,
            str(len(task_runs)),
            age(meta.get("creationTimestamp")),
        ])

    return format_table(
        ["NAMESPACE", "NAME", "PIPELINE", "STATUS", "DURATION", "TASK RUNS", "AGE"], rows,
    )


def tekton_list_tasks(namespace: Optional[str] = None) -> str:
    """List Tekton Tasks with step count."""
    err = _require_tekton()
    if err:
        return err

    k = get_client()
    try:
        if namespace:
            result = k.custom_objects.list_namespaced_custom_object(
                group=TEKTON_GROUP, version=TEKTON_VERSION,
                namespace=namespace, plural="tasks",
            )
        else:
            result = k.custom_objects.list_cluster_custom_object(
                group=TEKTON_GROUP, version=TEKTON_VERSION, plural="tasks",
            )
    except Exception as exc:
        return f"Error listing Tekton tasks: {exc}"

    items = result.get("items", [])
    if not items:
        scope = f"namespace '{namespace}'" if namespace else "all namespaces"
        return f"No Tekton tasks found in {scope}."

    rows = []
    for task in items:
        meta = task.get("metadata", {})
        spec = task.get("spec", {})
        steps = spec.get("steps", [])
        params = spec.get("params", [])

        rows.append([
            meta.get("namespace", ""),
            meta.get("name", ""),
            str(len(steps)),
            str(len(params)),
            age(meta.get("creationTimestamp")),
        ])

    return format_table(["NAMESPACE", "NAME", "STEPS", "PARAMS", "AGE"], rows)


