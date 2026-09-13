"""The public Community package must not ship Pro-tier source.

Pro-only code (the 3D topology viewer, the premium Pillow architecture renderer,
the NetworkPolicy reachability engine, and helpers only Pro tools call) lives in
the private kubecraft-mcp-pro package. This guards against it drifting back in.
"""
import ast
import importlib
import importlib.util
from pathlib import Path

import pytest

import kubecraft_mcp

PKG = Path(kubecraft_mcp.__file__).parent

# module -> private helpers that only Pro tools use
PRO_ONLY_HELPERS = {
    "kubecraft_mcp.tools.argocd": ["_argocd_api_call"],
    "kubecraft_mcp.tools.gpu": ["_prom_url"],
    "kubecraft_mcp.tools.helm": ["_run_helm"],
    "kubecraft_mcp.tools.network_advanced": [
        # NetworkPolicy reachability simulation engine (+ its helpers)
        "_mermaid_safe_id", "_ns_labels", "_resolve_targets", "_selector_matches",
        "_selector_to_dict", "_check_egress", "_check_ingress", "_egress_rule_matches",
        "_ingress_rule_matches", "_port_matches", "_emit_verdict", "_label_str",
        "_legacy_class_annotation_v2", "_service_ready_count_internal", "_summarize_ports",
    ],
    "kubecraft_mcp.tools.operators": ["_escape"],
    "kubecraft_mcp.tools.platform_posture": [
        "_fmt_ts", "_cert_manager_version", "_legacy_ep_ready", "_slice_ready_count",
    ],
    "kubecraft_mcp.tools.storage_advanced": ["_SNAPSHOT_GROUP", "_parse_quantity", "_fmt_bytes"],
    "kubecraft_mcp.tools.workloads": ["_dry_run_param", "_match_labels"],
}


def test_no_3d_topology_module():
    assert not (PKG / "k8s" / "topology_3d.py").exists()
    assert importlib.util.find_spec("kubecraft_mcp.k8s.topology_3d") is None


def _premium_renderer_defs(source: str) -> list[str]:
    """Top-level functions in renderer source that belong to the premium renderer."""
    return [
        n.name for n in ast.parse(source).body
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
        and (n.name == "render_architecture" or n.name.startswith("_draw_"))
    ]


def test_no_premium_architecture_renderer():
    if importlib.util.find_spec("kubecraft_mcp.k8s.renderer") is None:
        return  # module removed entirely
    renderer = importlib.import_module("kubecraft_mcp.k8s.renderer")
    assert not hasattr(renderer, "render_architecture")
    # Its card/connection drawing helpers must not linger either.
    assert _premium_renderer_defs((PKG / "k8s" / "renderer.py").read_text()) == []


@pytest.mark.parametrize(
    "module,name",
    [(m, n) for m, names in PRO_ONLY_HELPERS.items() for n in names],
)
def test_no_pro_only_helper(module, name):
    assert not hasattr(importlib.import_module(module), name)


def test_argocd_has_no_insecure_tls():
    assert "CERT_NONE" not in (PKG / "tools" / "argocd.py").read_text()


def test_render_tools_do_not_reference_pro_renderers():
    src = (PKG / "tools" / "render.py").read_text()
    assert "topology_3d" not in src
    assert "render_architecture" not in src
