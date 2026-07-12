"""HTTP clients for Prometheus and Loki with shared auth, rate limiting, and timeouts."""

from __future__ import annotations

import base64
import json
import logging
import os
import time
import urllib.parse
import urllib.request
from collections import deque
from typing import Any, Optional

logger = logging.getLogger(__name__)

_PROM_URL = os.environ.get("KUBECRAFT_PROMETHEUS_URL", "").rstrip("/")
_PROM_TOKEN = os.environ.get("KUBECRAFT_PROMETHEUS_TOKEN", "").strip()
_PROM_USER = os.environ.get("KUBECRAFT_PROMETHEUS_USER", "").strip()
_PROM_PASS = os.environ.get("KUBECRAFT_PROMETHEUS_PASSWORD", "").strip()

_LOKI_URL = os.environ.get("KUBECRAFT_LOKI_URL", "").rstrip("/")
_LOKI_TOKEN = os.environ.get("KUBECRAFT_LOKI_TOKEN", "").strip()
_LOKI_USER = os.environ.get("KUBECRAFT_LOKI_USER", "").strip()
_LOKI_PASS = os.environ.get("KUBECRAFT_LOKI_PASSWORD", "").strip()
_LOKI_ORG = os.environ.get("KUBECRAFT_LOKI_ORG_ID", "").strip()

_MAX_QUERY_LEN = 8192
_RATE_WINDOW_SEC = 60
_RATE_MAX_CALLS = 45
_call_times: deque[float] = deque()


def prometheus_configured() -> bool:
    return bool(_PROM_URL)


def loki_configured() -> bool:
    return bool(_LOKI_URL)


def _rate_check() -> Optional[str]:
    now = time.monotonic()
    while _call_times and now - _call_times[0] > _RATE_WINDOW_SEC:
        _call_times.popleft()
    if len(_call_times) >= _RATE_MAX_CALLS:
        return (
            f"Rate limit: at most {_RATE_MAX_CALLS} Prometheus/Loki requests per "
            f"{_RATE_WINDOW_SEC}s. Wait a few seconds and retry."
        )
    _call_times.append(now)
    return None


def _prom_headers() -> dict[str, str]:
    headers: dict[str, str] = {"Accept": "application/json"}
    if _PROM_USER and _PROM_PASS:
        b64 = base64.b64encode(f"{_PROM_USER}:{_PROM_PASS}".encode()).decode()
        headers["Authorization"] = f"Basic {b64}"
    elif _PROM_TOKEN:
        headers["Authorization"] = f"Bearer {_PROM_TOKEN}"
    return headers


def _loki_headers() -> dict[str, str]:
    headers: dict[str, str] = {"Accept": "application/json"}
    if _LOKI_USER and _LOKI_PASS:
        b64 = base64.b64encode(f"{_LOKI_USER}:{_LOKI_PASS}".encode()).decode()
        headers["Authorization"] = f"Basic {b64}"
    elif _LOKI_TOKEN:
        headers["Authorization"] = f"Bearer {_LOKI_TOKEN}"
    if _LOKI_ORG:
        headers["X-Scope-OrgID"] = _LOKI_ORG
    return headers


def prometheus_get(path: str, params: dict[str, Any], timeout: int = 30) -> dict | str:
    """GET Prometheus API (e.g. /api/v1/query). Returns parsed JSON or error string."""
    if not _PROM_URL:
        return "not_configured"
    if len(path) > 256:
        return "error:invalid_path"
    rl = _rate_check()
    if rl:
        return f"error:{rl}"
    q = {k: v for k, v in params.items() if v is not None}
    url = f"{_PROM_URL}{path}?" + urllib.parse.urlencode(q, safe="")
    try:
        req = urllib.request.Request(url, headers=_prom_headers(), method="GET")
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode())
    except Exception as exc:
        logger.warning("Prometheus GET failed: %s", exc)
        return f"error:{exc}"


def loki_get(path: str, params: dict[str, Any], timeout: int = 45) -> dict | str:
    """GET Loki API (e.g. /loki/api/v1/query_range)."""
    if not _LOKI_URL:
        return "not_configured"
    rl = _rate_check()
    if rl:
        return f"error:{rl}"
    q = {k: v for k, v in params.items() if v is not None}
    url = f"{_LOKI_URL}{path}?" + urllib.parse.urlencode(q, safe="")
    try:
        req = urllib.request.Request(url, headers=_loki_headers(), method="GET")
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode())
    except Exception as exc:
        logger.warning("Loki GET failed: %s", exc)
        return f"error:{exc}"


def validate_promql(q: str) -> Optional[str]:
    if not q or not str(q).strip():
        return "Query must be non-empty."
    if len(q) > _MAX_QUERY_LEN:
        return f"Query exceeds max length ({_MAX_QUERY_LEN})."
    return None


def validate_logql(q: str) -> Optional[str]:
    return validate_promql(q)


# Re-export for gpu.py migration
def get_prometheus_base_url() -> str:
    return _PROM_URL


def prometheus_instant_query(query: str) -> dict | str:
    """Backward-compatible instant query used by gpu module."""
    if not _PROM_URL:
        return "not_configured"
    err = validate_promql(query)
    if err:
        return f"error:{err}"
    return prometheus_get("/api/v1/query", {"query": query})
