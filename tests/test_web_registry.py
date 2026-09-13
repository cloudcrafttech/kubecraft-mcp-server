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

@pytest.fixture
def web_client(monkeypatch, tmp_path):
    """`web_client(plugin)` → context manager yielding a TestClient whose real
    lifespan (the app's startup hook) has run with `plugin` as the only entry point.
    Web storage is redirected to tmp_path."""
    testclient = pytest.importorskip("fastapi.testclient")
    from contextlib import contextmanager

    from kubecraft_mcp.web import app as web_app
    from kubecraft_mcp.web import storage

    monkeypatch.setenv("KUBECRAFT_OUTPUT_DIR", str(tmp_path))
    monkeypatch.setattr(storage, "_storage_singleton", storage.Storage(tmp_path / "web.sqlite"))

    @contextmanager
    def _client(plugin):
        with _entry_points(plugin), testclient.TestClient(web_app.app) as client:
            yield client

    return _client


def test_http_tools_listing_reports_tier_after_app_startup(web_client, pro_call_log):
    with web_client(_pro_plugin(_expired(), pro_call_log)) as client:
        tools = client.get("/api/v1/tools").json()
        config = client.get("/api/v1/config").json()

    by_name = {t["name"]: t for t in tools["tools"]}
    assert by_name[PRO_TOOL]["tier"] == "pro"
    assert {t["tier"] for n, t in by_name.items() if n != PRO_TOOL} == {"free"}
    assert tools["count"] == len(tools["tools"]) == len(registry.all_tools())
    assert config["toolCount"] == len(registry.all_tools())
    assert config["version"] == "0.2.0"


# ── License registration via REST refreshes the shared gate cache ─────────────

class _UpgradableProvider:
    """Expired until a license key is registered, then a valid paid license —
    like the real Pro provider after `register_license(email, key)`."""

    def __init__(self):
        self.info = licensing.LicenseInfo(False, "expired", 0, "Trial expired.")

    def validate_or_create(self):
        return self.info

    def get_license_info_text(self):
        return "info"

    def register_license(self, email, license_key=None):
        self.info = licensing.LicenseInfo(True, "paid", 365, "Paid license active", email=email)
        return "## License Registered"


def test_web_license_registration_refreshes_shared_gate(web_client, pro_call_log):
    """Regression: POST /api/v1/license/register never invalidated the gate cache,
    so Pro tools stayed "Pro Required" until restart while the badge said LICENSED."""
    provider = _UpgradableProvider()
    with web_client(_pro_plugin(provider, pro_call_log)) as client:
        assert _execute(PRO_TOOL).gated is True
        assert client.get("/api/v1/license").json()["valid"] is False

        resp = client.post(
            "/api/v1/license/register",
            json={"email": "buyer@example.com", "licenseKey": "KCL2.claims.sig"},
        )
        assert resp.status_code == 200
        assert resp.json() == {"ok": True, "message": "## License Registered"}

        after = _execute(PRO_TOOL)
        badge = client.get("/api/v1/license").json()

    assert after.gated is False
    assert after.output_text == "PRO RAN"
    assert pro_call_log == [{}]
    assert badge["valid"] is True
    assert badge["status"] == "[LICENSED]"
    assert badge["tier"] == "paid"


def test_license_badge_reads_the_gate_license(web_client, pro_call_log):
    """Badge and gate share one source: GET /api/v1/license reports exactly what
    the gate enforces, never a fresher (or staler) independent validation."""
    provider = _UpgradableProvider()
    with web_client(_pro_plugin(provider, pro_call_log)) as client:
        # License state changes behind the server's back (no registration call).
        provider.info = licensing.LicenseInfo(True, "paid", 365, "Paid license active")
        badge = client.get("/api/v1/license").json()
        gated = _execute(PRO_TOOL).gated

    assert gated is True
    assert badge["valid"] is False
    assert badge["status"] == "[EXPIRED] Trial expired."


class _StatusTextProvider(_UpgradableProvider):
    """Like the real Pro provider: `get_license_info_text` validates fresh."""

    def get_license_info_text(self):
        return f"**Status:** {self.validate_or_create().status_text()}"


@pytest.mark.parametrize("before, after", [
    (licensing.LicenseInfo(False, "expired", 0, "Trial expired."),
     licensing.LicenseInfo(True, "paid", 365, "Paid license active")),
    (licensing.LicenseInfo(True, "paid", 365, "Paid license active"),
     licensing.LicenseInfo(False, "expired", 0, "License expired.")),
])
def test_get_license_info_tool_and_gate_agree(pro_call_log, before, after):
    """Regression: the MCP `get_license_info` handler validated fresh while the
    Pro gate kept its cached license, so the tool could say LICENSED while Pro
    tools stayed gated (or say EXPIRED while they still ran)."""
    provider = _StatusTextProvider()
    provider.info = before
    _startup_with(_pro_plugin(provider, pro_call_log))
    assert (server.pro_gate(PRO_TOOL) is None) is before.valid

    provider.info = after  # license changes behind the server's back
    shown = anyio.run(server.handle_call_tool, "get_license_info", {})

    assert shown.isError is False
    assert after.status_text() in shown.content[0].text
    assert (server.pro_gate(PRO_TOOL) is None) is after.valid
    assert server.current_license().status_text() == after.status_text()


def test_stdio_license_registration_refreshes_shared_gate(pro_call_log):
    provider = _UpgradableProvider()
    _startup_with(_pro_plugin(provider, pro_call_log))
    assert server.pro_gate(PRO_TOOL) is not None

    reg = anyio.run(server.handle_call_tool, "register_license",
                    {"email": "buyer@example.com", "license_key": "KCL2.claims.sig"})

    assert reg.isError is False
    assert server.pro_gate(PRO_TOOL) is None
    assert server.refresh_license().status_text() == "[LICENSED]"
    assert _execute(PRO_TOOL).output_text == "PRO RAN"
