"""Kubernetes client wrapper with kubeconfig/in-cluster auto-detection and multi-context support."""

from __future__ import annotations

import logging
import os
from functools import cached_property
from typing import Optional

from kubernetes import client, config
from kubernetes.client import (
    AppsV1Api,
    AutoscalingV2Api,
    BatchV1Api,
    CoreV1Api,
    CustomObjectsApi,
    NetworkingV1Api,
    VersionApi,
)

logger = logging.getLogger(__name__)


class K8sClient:
    """Thin wrapper around the official kubernetes-client providing typed API accessors."""

    def __init__(
        self,
        kubeconfig: Optional[str] = None,
        context: Optional[str] = None,
    ):
        self._kubeconfig = kubeconfig or os.environ.get("KUBECONFIG")
        self._context = context
        self._api_client: Optional[client.ApiClient] = None

    def _load_config(self) -> client.ApiClient:
        if os.getenv("KUBERNETES_SERVICE_HOST"):
            config.load_incluster_config()
            return client.ApiClient()

        kwargs: dict = {}
        if self._kubeconfig:
            kwargs["config_file"] = self._kubeconfig
        if self._context:
            kwargs["context"] = self._context

        config.load_kube_config(**kwargs)
        return client.ApiClient()

    @property
    def api_client(self) -> client.ApiClient:
        if self._api_client is None:
            self._api_client = self._load_config()
        return self._api_client

    def switch_context(self, context: str) -> None:
        """Switch to a different kubeconfig context and reset cached API instances."""
        self._context = context
        self._api_client = None
        for attr in ("core_v1", "apps_v1", "batch_v1", "autoscaling_v2", "networking_v1", "custom_objects", "version_api"):
            try:
                del self.__dict__[attr]
            except KeyError:
                pass
        self._openshift_cache = None

    @cached_property
    def core_v1(self) -> CoreV1Api:
        return CoreV1Api(self.api_client)

    @cached_property
    def apps_v1(self) -> AppsV1Api:
        return AppsV1Api(self.api_client)

    @cached_property
    def batch_v1(self) -> BatchV1Api:
        return BatchV1Api(self.api_client)

    @cached_property
    def autoscaling_v2(self) -> AutoscalingV2Api:
        return AutoscalingV2Api(self.api_client)

    @cached_property
    def networking_v1(self) -> NetworkingV1Api:
        return NetworkingV1Api(self.api_client)

    @cached_property
    def custom_objects(self) -> CustomObjectsApi:
        return CustomObjectsApi(self.api_client)

    @cached_property
    def version_api(self) -> VersionApi:
        return VersionApi(self.api_client)

    def metrics_available(self) -> bool:
        """Check whether the metrics.k8s.io API group is registered on the cluster."""
        try:
            groups = client.ApisApi(self.api_client).get_api_versions()
            return any(g.name == "metrics.k8s.io" for g in groups.groups)
        except Exception:
            return False

    def has_api_group(self, group_name: str) -> bool:
        """Check whether a specific API group is registered on the cluster."""
        try:
            groups = client.ApisApi(self.api_client).get_api_versions()
            return any(g.name == group_name for g in groups.groups)
        except Exception:
            return False

    def is_openshift(self) -> bool:
        """Check whether the cluster is OpenShift by looking for route.openshift.io API group."""
        return self.has_api_group("route.openshift.io")

    def list_contexts(self) -> list[dict]:
        """Return available kubeconfig contexts.

        `switch_context()` only updates an in-process override (`self._context`)
        — we deliberately don't mutate the kubeconfig file on disk so kubectl and
        other tools running alongside aren't affected. As a result, the kubeconfig
        file's `current-context:` field is *not* the source of truth for which
        context this process is using; `self._context` is. We honor the override
        here so the UI dropdown reflects what the server is actually talking to.
        """
        try:
            contexts, file_active = config.list_kube_config_contexts(
                config_file=self._kubeconfig
            )
            active_name = self._context or (file_active or {}).get("name")
            return [
                {
                    "name": ctx["name"],
                    "cluster": ctx["context"].get("cluster", ""),
                    "user": ctx["context"].get("user", ""),
                    "namespace": ctx["context"].get("namespace", "default"),
                    "active": ctx["name"] == active_name,
                }
                for ctx in contexts
            ]
        except Exception as exc:
            logger.warning("Failed to list contexts: %s", exc)
            return []


_default_client: Optional[K8sClient] = None


def get_client() -> K8sClient:
    """Return the module-level singleton K8sClient, creating it on first call."""
    global _default_client
    if _default_client is None:
        _default_client = K8sClient()
    return _default_client
