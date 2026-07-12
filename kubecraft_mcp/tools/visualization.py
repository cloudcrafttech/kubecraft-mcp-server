"""Visualization tools that produce Mermaid diagrams for cluster topology and networking."""

from __future__ import annotations

from typing import Optional

from kubecraft_mcp.k8s.client import get_client
from kubecraft_mcp.k8s.mermaid import (
    app_architecture_diagram,
    cluster_topology_diagram,
    namespace_diagram,
    network_diagram,
)


def visualize_namespace(namespace: str = "default") -> str:
    """Generate a Mermaid diagram of deployments, services, and pods in a namespace."""
    k = get_client()

    deployments = k.apps_v1.list_namespaced_deployment(namespace=namespace).items
    services = k.core_v1.list_namespaced_service(namespace=namespace).items
    pods = k.core_v1.list_namespaced_pod(namespace=namespace).items

    if not deployments and not services and not pods:
        return f"No resources found in namespace '{namespace}'."

    diagram = namespace_diagram(namespace, deployments, services, pods)
    summary_lines = [
        f"Namespace **{namespace}**: {len(deployments)} deployments, "
        f"{len(services)} services, {len(pods)} pods",
        "",
        "```mermaid",
        diagram,
        "```",
    ]
    return "\n".join(summary_lines)


def visualize_network(namespace: Optional[str] = None) -> str:
    """Generate a Mermaid diagram mapping services to their backend pods via selectors."""
    k = get_client()

    if namespace:
        services = k.core_v1.list_namespaced_service(namespace=namespace).items
        pods = k.core_v1.list_namespaced_pod(namespace=namespace).items
        scope = f"namespace '{namespace}'"
    else:
        services = k.core_v1.list_service_for_all_namespaces().items
        pods = k.core_v1.list_pod_for_all_namespaces().items
        scope = "all namespaces"

    services = [s for s in services if s.spec.selector]

    if not services:
        return f"No services with selectors found in {scope}."

    diagram = network_diagram(services, pods)
    summary_lines = [
        f"Network map for {scope}: {len(services)} services, {len(pods)} pods",
        "",
        "```mermaid",
        diagram,
        "```",
    ]
    return "\n".join(summary_lines)


def visualize_cluster_topology() -> str:
    """Generate a high-level Mermaid diagram of nodes, namespaces, and pod distribution."""
    k = get_client()

    nodes = k.core_v1.list_node().items
    ns_list = k.core_v1.list_namespace().items
    namespaces = [ns.metadata.name for ns in ns_list]

    ns_pod_counts: dict[str, int] = {}
    all_pods = k.core_v1.list_pod_for_all_namespaces().items
    for pod in all_pods:
        ns = pod.metadata.namespace or "default"
        ns_pod_counts[ns] = ns_pod_counts.get(ns, 0) + 1

    diagram = cluster_topology_diagram(nodes, namespaces, ns_pod_counts)

    total_pods = sum(ns_pod_counts.values())
    summary_lines = [
        f"Cluster topology: {len(nodes)} nodes, {len(namespaces)} namespaces, {total_pods} pods",
        "",
        "```mermaid",
        diagram,
        "```",
    ]
    return "\n".join(summary_lines)


def visualize_app_architecture(namespace: str = "default") -> str:
    """Full architecture diagram: Ingress->Service->Deploy->Pod + DS/STS/Jobs/CronJobs/NetPol + Config/Storage."""
    k = get_client()

    ingresses = k.networking_v1.list_namespaced_ingress(namespace=namespace).items
    services = k.core_v1.list_namespaced_service(namespace=namespace).items
    deployments = k.apps_v1.list_namespaced_deployment(namespace=namespace).items
    pods = k.core_v1.list_namespaced_pod(namespace=namespace).items
    configmaps = k.core_v1.list_namespaced_config_map(namespace=namespace).items
    secrets = k.core_v1.list_namespaced_secret(namespace=namespace).items
    pvcs = k.core_v1.list_namespaced_persistent_volume_claim(namespace=namespace).items

    try:
        daemonsets = k.apps_v1.list_namespaced_daemon_set(namespace=namespace).items
    except Exception:
        daemonsets = []
    try:
        statefulsets = k.apps_v1.list_namespaced_stateful_set(namespace=namespace).items
    except Exception:
        statefulsets = []
    try:
        jobs = k.batch_v1.list_namespaced_job(namespace=namespace).items
    except Exception:
        jobs = []
    try:
        cronjobs = k.batch_v1.list_namespaced_cron_job(namespace=namespace).items
    except Exception:
        cronjobs = []
    try:
        networkpolicies = k.networking_v1.list_namespaced_network_policy(namespace=namespace).items
    except Exception:
        networkpolicies = []

    total = len(ingresses) + len(services) + len(deployments) + len(pods)
    if total == 0:
        return f"No resources found in namespace '{namespace}'."

    diagram = app_architecture_diagram(
        namespace, ingresses, services, deployments, pods, configmaps, secrets, pvcs,
        daemonsets=daemonsets, statefulsets=statefulsets, jobs=jobs,
        cronjobs=cronjobs, networkpolicies=networkpolicies,
    )

    parts_items = [
        f"{len(ingresses)} ingresses", f"{len(services)} services",
        f"{len(deployments)} deployments", f"{len(daemonsets)} daemonsets",
        f"{len(statefulsets)} statefulsets", f"{len(pods)} pods",
        f"{len(jobs)} jobs", f"{len(cronjobs)} cronjobs",
        f"{len(configmaps)} configmaps", f"{len(secrets)} secrets",
        f"{len(pvcs)} pvcs", f"{len(networkpolicies)} netpolicies",
    ]
    parts = [
        f"**{namespace}** app architecture: {', '.join(parts_items)}",
        "",
        "```mermaid",
        diagram,
        "```",
    ]
    return "\n".join(parts)




def _icon(resource_type: str) -> str:
    from kubecraft_mcp.k8s.mermaid import ICONS
    return ICONS.get(resource_type, "")
