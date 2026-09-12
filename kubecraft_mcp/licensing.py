"""KubeCraft licensing — Community edition shim + Pro provider hook.

The public Community build ships **no Pro tools and no license secret**. Real
trial/paid token signing and validation live in the private ``kubecraft-mcp-pro``
package, which registers itself here via :func:`set_license_provider` at import
time. When no provider is installed, every license call reports the Community
edition.

A provider is any object exposing three methods:
    validate_or_create() -> LicenseInfo
    get_license_info_text() -> str
    register_license(email: str, license_key: str | None = None) -> str
"""
from __future__ import annotations

import logging
import re
from pathlib import Path
from typing import Optional

logger = logging.getLogger("kubecraft-mcp.licensing")

TRIAL_DAYS = 30
LICENSE_DIR = Path.home() / ".kubecraft"
LICENSE_FILE = LICENSE_DIR / "license.json"

PURCHASE_URL = "https://cloudcraftlabs.io/pricing"

_EMAIL_RE = re.compile(r"^[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}$")


# ── Edition tier registry ─────────────────────────────────────────────────
#
# The Free/Pro tiering now lives on each tool's ToolSpec.tier in the plugin that
# registers it. The public Community build ships no Pro tools, so this set is
# empty and `is_pro_tool` returns False for everything. The private
# kubecraft-mcp-pro package registers Pro tools with tier="pro" and enforces
# licensing via the provider installed below.
PRO_TOOLS: set[str] = set()


def is_pro_tool(name: str) -> bool:
    """Return True if `name` is a Pro-tier tool. Always False in Community build."""
    return name in PRO_TOOLS


# ── License info value type (shared with the Pro provider) ────────────────


class LicenseInfo:
    def __init__(
        self,
        valid: bool,
        license_type: str,
        days_remaining: int,
        message: str,
        email: Optional[str] = None,
        hardware_match: bool = True,
        hardware_detail: str = "",
    ):
        self.valid = valid
        self.license_type = license_type
        self.days_remaining = days_remaining
        self.message = message
        self.email = email
        self.hardware_match = hardware_match
        self.hardware_detail = hardware_detail

    def status_text(self) -> str:
        if self.valid and self.license_type == "trial":
            return f"[TRIAL] {self.days_remaining} days remaining"
        if self.valid and self.license_type in ("paid", "enterprise"):
            return "[LICENSED]"
        if self.valid and self.license_type == "community":
            return "[COMMUNITY]"
        return f"[EXPIRED] {self.message}"


# ── Pro provider hook ─────────────────────────────────────────────────────

_license_provider = None

_COMMUNITY_MSG = "Community Edition — no Pro tools installed."


def set_license_provider(provider) -> None:
    """Install (or clear, with None) the Pro licensing provider."""
    global _license_provider
    _license_provider = provider


def get_license_provider():
    return _license_provider


def validate_or_create() -> LicenseInfo:
    if _license_provider is not None:
        return _license_provider.validate_or_create()
    return LicenseInfo(
        True, "community", 0,
        f"{_COMMUNITY_MSG} Get Pro at {PURCHASE_URL}",
    )


def get_license_info_text() -> str:
    if _license_provider is not None:
        return _license_provider.get_license_info_text()
    return "\n".join([
        "## KubeCraft License Information",
        "",
        "**Edition:** Community",
        f"**Status:** {_COMMUNITY_MSG}",
        "",
        "The Community build includes 73 free Kubernetes tools (cluster discovery,",
        "workloads, diagnostics, basic visualization, RBAC inspection, GitOps",
        "detection). Professional tools — compliance reports, security posture",
        "audits, cost analysis, mutating operations, advanced networking/operator",
        "audits, 3D topology, and observability bridges — require KubeCraft Pro.",
        "",
        f"**Get Pro:** {PURCHASE_URL}",
        "**Install:** `pip install kubecraft-mcp-pro` (or pull the Pro image).",
    ])


def register_license(email: str, license_key: Optional[str] = None) -> str:
    if _license_provider is not None:
        return _license_provider.register_license(email, license_key)
    email = (email or "").strip()
    if not _EMAIL_RE.match(email):
        return (
            f"## Invalid Email\n\n"
            f"`{email}` is not a valid email address. Please provide a valid email."
        )
    return "\n".join([
        "## Community Edition",
        "",
        f"**Email noted:** {email}",
        "",
        "License registration applies to **KubeCraft Pro**, which is not installed.",
        f"Install Pro to activate a 30-day trial or a paid license: {PURCHASE_URL}",
    ])
