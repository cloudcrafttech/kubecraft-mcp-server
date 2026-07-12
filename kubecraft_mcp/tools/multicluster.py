"""Multi-cluster tools: list contexts, switch context, cross-cluster overview."""

from __future__ import annotations

import logging
import socket
from typing import Optional

from kubernetes import client, config
from kubernetes.client.rest import ApiException

from kubecraft_mcp.k8s.client import K8sClient, get_client
from kubecraft_mcp.k8s.formatters import format_table

logger = logging.getLogger(__name__)


def list_contexts() -> str:
    """List all kubeconfig contexts with cluster, user, namespace, and active flag."""
    k = get_client()
    contexts = k.list_contexts()
    if not contexts:
        return "No kubeconfig contexts found."

    rows = []
    for ctx in contexts:
        active = "*" if ctx.get("active") else ""
        rows.append([
            active,
            ctx["name"],
            ctx.get("cluster", ""),
            ctx.get("user", ""),
            ctx.get("namespace", "default"),
        ])

    return format_table(["ACTIVE", "CONTEXT", "CLUSTER", "USER", "NAMESPACE"], rows)


def switch_context(context: str) -> str:
    """Switch the active kubeconfig context for all subsequent tool calls."""
    k = get_client()
    contexts = k.list_contexts()
    names = [c["name"] for c in contexts]

    if context not in names:
        return (
            f"Context '{context}' not found.\n"
            f"Available contexts: {', '.join(names)}"
        )

    k.switch_context(context)
    return f"Switched to context '{context}'. All subsequent calls will use this cluster."


