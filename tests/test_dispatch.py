"""Phase-1 invariant: the registry is the dispatch path and mirrors the old
tables exactly (no behavior change)."""
from kubecraft_mcp import server as s, registry, licensing


def test_registry_mirrors_old_tables():
    reg_names = set(registry.names())
    schema_names = {t.name for t in s.TOOLS}
    assert reg_names == schema_names
    assert len(reg_names) == 73


def test_list_tools_returns_registry():
    import anyio
    tools = anyio.run(s.handle_list_tools)
    assert [t.name for t in tools] == registry.names()


def test_kinds_match_dispatch_tables():
    render = set(s.RENDER_DISPATCH)
    for name in registry.names():
        spec = registry.get_spec(name)
        if name == "render_3d_topology":
            assert spec.kind == "html_resource"
        elif name in render:
            assert spec.kind == "image"
        else:
            assert spec.kind == "text"
        assert spec.tier == ("pro" if name in licensing.PRO_TOOLS else "free")
