import pytest
from mcp import types
from kubecraft_mcp import registry


@pytest.fixture(autouse=True)
def _clean():
    registry.clear()
    yield
    registry.clear()


def _tool(name):
    return types.Tool(name=name, description="x", inputSchema={"type": "object", "properties": {}})


def test_register_and_query():
    registry.register_tool(registry.ToolSpec(tool=_tool("a"), handler=lambda args: "A"))
    assert registry.names() == ["a"]
    assert registry.get_handler("a")({}) == "A"
    assert [t.name for t in registry.all_tools()] == ["a"]
    assert registry.get_spec("a").tier == "free"
    assert registry.get_spec("a").kind == "text"


def test_duplicate_rejected():
    registry.register_tool(registry.ToolSpec(tool=_tool("a"), handler=lambda args: "A"))
    with pytest.raises(ValueError):
        registry.register_tool(registry.ToolSpec(tool=_tool("a"), handler=lambda args: "B"))


def test_unknown_returns_none():
    assert registry.get_spec("nope") is None
    assert registry.get_handler("nope") is None


def test_insertion_order_preserved():
    for n in ["z", "a", "m"]:
        registry.register_tool(registry.ToolSpec(tool=_tool(n), handler=lambda args, n=n: n))
    assert registry.names() == ["z", "a", "m"]
