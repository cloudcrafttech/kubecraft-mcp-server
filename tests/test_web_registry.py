"""Web/HTTP mode dispatches through the plugin registry with the SAME Pro gate as stdio.

Regression: `web/tool_runner.py` dispatched through the static Free tables
(`TOOL_DISPATCH` / `RENDER_DISPATCH` / `server.TOOLS`), never loaded plugins and
never consulted the license, so web mode could neither see nor gate Pro tools.
"""
import base64
import logging
from unittest.mock import patch

import anyio
import pytest
from mcp import types

import kubecraft_mcp.server as server
from kubecraft_mcp import licensing, plugins, registry
from kubecraft_mcp.web import tool_runner
from tests.test_startup_gate import PRO_TOOL, _FakeEP, _Provider, _pro_plugin


@pytest.fixture
def pro_call_log():
    return []


@pytest.fixture(autouse=True)
def _isolate(monkeypatch):
    monkeypatch.delenv("OTEL_EXPORTER_OTLP_ENDPOINT", raising=False)
    monkeypatch.delenv("KUBECRAFT_COST_LEDGER", raising=False)
    monkeypatch.delenv("KUBECRAFT_RESPONSE_COMPRESS", raising=False)
    registry.clear()
    server._bootstrap_registry()
    server._license_info = None
    server._plugins_loaded = False
    yield
    licensing.set_license_provider(None)
    server._license_info = None
    server._plugins_loaded = False
    registry.clear()
    server._bootstrap_registry()


def _expired():
    return _Provider(lambda: licensing.LicenseInfo(False, "expired", 0, "Trial expired."))


def _valid():
    return _Provider(lambda: licensing.LicenseInfo(True, "paid", 300, "Paid license active"))


def _entry_points(plugin):
    return patch.object(plugins, "_iter_entry_points", return_value=[_FakeEP("pro", plugin)])


def _startup_with(plugin):
    with _entry_points(plugin):
        return server.startup()


def _execute(name, args=None, tool_use_id="id1"):
    return anyio.run(tool_runner.execute_tool, name, args or {}, tool_use_id)


# (a) plugin tools reach the web tool list
def test_startup_exposes_plugin_tools_to_web(pro_call_log):
    loaded = _startup_with(_pro_plugin(_valid(), pro_call_log))

    assert loaded == ["pro"]
    names = [t.name for t in tool_runner.list_available_tools()]
    assert PRO_TOOL in names
    assert names == [t.name for t in registry.all_tools()]


# (b) expired license gates the Pro tool in web mode, handler never runs
def test_expired_license_gates_pro_tool_in_web_mode(pro_call_log):
    _startup_with(_pro_plugin(_expired(), pro_call_log))

    result = _execute(PRO_TOOL)

    assert result.gated is True
    assert result.id == "id1"
    assert result.tool_name == PRO_TOOL
    assert "Pro Required" in result.output_text
    assert "Trial expired." in result.output_text
    assert pro_call_log == []  # the Pro handler never ran


def test_web_gate_text_is_the_shared_stdio_gate(pro_call_log):
    """One gate, not a copy: web output is exactly what `server.pro_gate` builds."""
    _startup_with(_pro_plugin(_expired(), pro_call_log))

    assert _execute(PRO_TOOL).output_text == server.pro_gate(PRO_TOOL)
    stdio = anyio.run(server.handle_call_tool, PRO_TOOL, {})
    assert stdio.isError is True
    assert stdio.content[0].text == server.pro_gate(PRO_TOOL)


# (c) valid license runs the Pro tool in web mode
def test_valid_license_runs_pro_tool_in_web_mode(pro_call_log):
    _startup_with(_pro_plugin(_valid(), pro_call_log))

    result = _execute(PRO_TOOL)

    assert result.gated is False
    assert result.error is None
    assert result.output_text == "PRO RAN"
    assert pro_call_log == [{}]


# (d) startup() is idempotent — plugins load exactly once
def test_startup_twice_loads_plugins_once(pro_call_log, caplog):
    plugin = _pro_plugin(_valid(), pro_call_log)
    with _entry_points(plugin), \
         patch.object(plugins, "load_plugins", wraps=plugins.load_plugins) as spy, \
         caplog.at_level(logging.ERROR, logger="kubecraft-mcp.plugins"):
        first = server.startup()
        second = server.startup()

    assert spy.call_count == 1
    assert first == second == ["pro"]
    assert "Failed to load KubeCraft plugin" not in caplog.text


def test_pro_gate_only_fires_for_unlicensed_pro_tools(pro_call_log):
    _startup_with(_pro_plugin(_expired(), pro_call_log))

    assert server.pro_gate(PRO_TOOL) is not None
    assert server.pro_gate("list_namespaces") is None       # free tier
    assert server.pro_gate("get_license_info") is None      # license tools never gated
    assert server.pro_gate("no_such_tool") is None          # unknown → dispatch reports it


def test_community_license_gates_pro_tool_in_web_mode(pro_call_log):
    """No provider installed → Community license → Pro tools fail closed."""
    registry.register_tool(registry.ToolSpec(
        tool=types.Tool(name=PRO_TOOL, description="pro", inputSchema={"type": "object"}),
        handler=lambda args: pro_call_log.append(args) or "PRO RAN",
        tier="pro",
    ))

    result = _execute(PRO_TOOL)

    assert result.gated is True
    assert "Pro Required" in result.output_text
    assert pro_call_log == []


# ── dispatch by ToolSpec.kind (replaces the render_3d_topology special case) ──

def _register(name, handler, kind):
    registry.register_tool(registry.ToolSpec(
        tool=types.Tool(name=name, description=name, inputSchema={"type": "object"}),
        handler=handler,
        kind=kind,
    ))


def test_html_resource_kind_returns_html_b64():
    _register("fake_html", lambda args: ("3D summary", "<html>hi</html>"), "html_resource")

    result = _execute("fake_html")

    assert result.output_text == "3D summary"
    assert base64.standard_b64decode(result.output_html_b64).decode("utf-8") == "<html>hi</html>"
    assert result.output_image_b64 is None
    assert result.error is None


def test_image_kind_returns_png_b64():
    _register("fake_png", lambda args: ("png summary", "UE5HREFUQQ=="), "image")

    result = _execute("fake_png", {"namespace": "default"})

    assert result.output_text == "png summary"
    assert result.output_image_b64 == "UE5HREFUQQ=="
    assert result.output_html_b64 is None


def test_text_kind_extracts_file_markers():
    marker = '<!-- KUBECRAFT_FILES:[{"label": "report.pdf", "url": "/f/1"}] -->'
    _register("fake_text", lambda args: f"report ready\n{marker}", "text")

    result = _execute("fake_text")

    assert result.output_text == "report ready"
    assert result.files == [{"label": "report.pdf", "url": "/f/1"}]


def test_unknown_tool_is_an_error():
    result = _execute("no_such_tool")

    assert result.error == "Unknown tool: no_such_tool"
    assert result.gated is False


def test_handler_exception_is_an_error_result():
    def boom(args):
        raise RuntimeError("kaboom")

    _register("fake_boom", boom, "text")

    result = _execute("fake_boom")

    assert result.error == "kaboom"
    assert result.output_text == ""


# ── HTTP level: the app's startup hook loads plugins; /api/v1/tools reports tier ──

def test_http_tools_listing_reports_tier_after_app_startup(monkeypatch, tmp_path, pro_call_log):
    testclient = pytest.importorskip("fastapi.testclient")
    from kubecraft_mcp.web import app as web_app
    from kubecraft_mcp.web import storage

    monkeypatch.setenv("KUBECRAFT_OUTPUT_DIR", str(tmp_path))
    monkeypatch.setattr(storage, "_storage_singleton", storage.Storage(tmp_path / "web.sqlite"))

    with _entry_points(_pro_plugin(_expired(), pro_call_log)):
        with testclient.TestClient(web_app.app) as client:  # runs the app startup hook
            tools = client.get("/api/v1/tools").json()
            config = client.get("/api/v1/config").json()

    by_name = {t["name"]: t for t in tools["tools"]}
    assert by_name[PRO_TOOL]["tier"] == "pro"
    assert {t["tier"] for n, t in by_name.items() if n != PRO_TOOL} == {"free"}
    assert tools["count"] == len(tools["tools"]) == len(registry.all_tools())
    assert config["toolCount"] == len(registry.all_tools())
    assert config["version"] == "0.2.0"
