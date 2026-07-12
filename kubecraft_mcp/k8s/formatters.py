"""Output formatting helpers for Kubernetes resources — tables, age strings, summaries."""

from __future__ import annotations

import datetime
from typing import Any, Optional, Sequence

from tabulate import tabulate


def age(timestamp: Optional[Any]) -> str:
    """Convert a K8s timestamp (datetime or string) to a human-readable age like '3d12h'."""
    if timestamp is None:
        return "<unknown>"
    if isinstance(timestamp, str):
        try:
            timestamp = datetime.datetime.fromisoformat(timestamp.replace("Z", "+00:00"))
        except ValueError:
            return timestamp

    now = datetime.datetime.now(datetime.timezone.utc)
    if timestamp.tzinfo is None:
        timestamp = timestamp.replace(tzinfo=datetime.timezone.utc)

    delta = now - timestamp
    total_seconds = int(delta.total_seconds())
    if total_seconds < 0:
        return "0s"

    days, remainder = divmod(total_seconds, 86400)
    hours, remainder = divmod(remainder, 3600)
    minutes, seconds = divmod(remainder, 60)

    if days > 0:
        return f"{days}d{hours}h"
    if hours > 0:
        return f"{hours}h{minutes}m"
    if minutes > 0:
        return f"{minutes}m{seconds}s"
    return f"{seconds}s"


def format_table(headers: Sequence[str], rows: Sequence[Sequence[Any]]) -> str:
    """Render a list of rows as an aligned text table."""
    return tabulate(rows, headers=headers, tablefmt="plain")


def format_cpu(value: Optional[str]) -> str:
    """Normalise a Kubernetes CPU quantity to millicores string."""
    if not value:
        return "-"
    if value.endswith("m"):
        return value
    if value.endswith("n"):
        return f"{int(value[:-1]) // 1_000_000}m"
    try:
        return f"{int(float(value) * 1000)}m"
    except ValueError:
        return value


def format_memory(value: Optional[str]) -> str:
    """Normalise a Kubernetes memory quantity to a human-readable string."""
    if not value:
        return "-"
    suffixes = {"Ki": 1024, "Mi": 1024**2, "Gi": 1024**3, "Ti": 1024**4}
    for suffix, multiplier in suffixes.items():
        if value.endswith(suffix):
            num = int(value[: -len(suffix)])
            mib = (num * multiplier) / (1024**2)
            if mib >= 1024:
                return f"{mib / 1024:.1f}Gi"
            return f"{int(mib)}Mi"
    try:
        mib = int(value) / (1024**2)
        return f"{int(mib)}Mi"
    except ValueError:
        return value


def truncate(text: str, max_len: int = 80) -> str:
    """Truncate long strings with an ellipsis."""
    if len(text) <= max_len:
        return text
    return text[: max_len - 3] + "..."


def pod_status_str(pod) -> str:
    """Extract a kubectl-style status string from a V1Pod object."""
    if pod.metadata.deletion_timestamp:
        return "Terminating"
    if pod.status is None:
        return "Unknown"

    phase = pod.status.phase or "Unknown"

    if pod.status.container_statuses:
        for cs in pod.status.container_statuses:
            if cs.state and cs.state.waiting and cs.state.waiting.reason:
                return cs.state.waiting.reason
            if cs.state and cs.state.terminated and cs.state.terminated.reason:
                return cs.state.terminated.reason

    return phase


def pod_restarts(pod) -> int:
    """Sum restart counts across all containers in a pod."""
    if not pod.status or not pod.status.container_statuses:
        return 0
    return sum(cs.restart_count or 0 for cs in pod.status.container_statuses)


def container_images(pod) -> str:
    """Comma-separated list of container images for a pod."""
    if not pod.spec or not pod.spec.containers:
        return "-"
    return ", ".join(c.image for c in pod.spec.containers)
