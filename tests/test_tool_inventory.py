"""Golden snapshot of the full tool inventory. This is the regression net for
the open-core split: it must stay green through Phase 1 (registry seam, no
behavior change) and is updated deliberately when tools physically move to Pro.
"""
import json
from pathlib import Path

SNAPSHOT = Path(__file__).parent / "data" / "tool_inventory.json"


def _live_inventory():
    from kubecraft_mcp import server as s, licensing
    render = set(s.RENDER_DISPATCH)
    inv = {}
    for t in s.TOOLS:
        n = t.name
        kind = "html_resource" if n == "render_3d_topology" else ("image" if n in render else "text")
        inv[n] = {"tier": "pro" if n in licensing.PRO_TOOLS else "free", "kind": kind}
    return dict(sorted(inv.items()))


def test_full_inventory_matches_snapshot():
    expected = json.loads(SNAPSHOT.read_text())
    assert _live_inventory() == expected


def test_counts():
    inv = _live_inventory()
    # Community build: exactly the 73 Free tools, zero Pro.
    assert len(inv) == 73
    assert sum(1 for v in inv.values() if v["tier"] == "pro") == 0
    assert sum(1 for v in inv.values() if v["tier"] == "free") == 73


def test_no_pro_names_leaked():
    inv = _live_inventory()
    assert all(v["tier"] == "free" for v in inv.values())
    leaked = {"generate_compliance_report", "apply_manifest", "render_3d_topology",
              "analyze_cost", "helm_install", "grant_namespace_access"}
    assert leaked.isdisjoint(inv)
