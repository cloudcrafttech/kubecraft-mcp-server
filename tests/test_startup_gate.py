"""The Pro gate must hold after the REAL startup sequence in `main()`.

Regression: `main()` used to validate and cache the license before plugins were
loaded, so the cached result was the Community shim's (valid=True) and every
Pro tool ran unlicensed. These tests drive `main()` itself (only the stdio loop
is stubbed out) instead of resetting `server._license_info` by hand.
"""
from unittest.mock import patch

import anyio
import pytest
from mcp import types

import kubecraft_mcp.server as server
from kubecraft_mcp import licensing, plugins, registry

PRO_TOOL = "fake_pro_tool"


class _FakeEP:
    def __init__(self, name, fn):
        self.name = name
        self._fn = fn

    def load(self):
        return self._fn


class _Provider:
    """Minimal license provider whose validate_or_create is supplied per test."""

    def __init__(self, validate):
        self._validate = validate

    def validate_or_create(self):
        return self._validate()

    def get_license_info_text(self):
        return "info"

    def register_license(self, email, license_key=None):
        return "ok"


@pytest.fixture
def pro_call_log():
    return []


@pytest.fixture(autouse=True)
def _isolate(monkeypatch):
    monkeypatch.delenv("OTEL_EXPORTER_OTLP_ENDPOINT", raising=False)
    monkeypatch.delenv("KUBECRAFT_COST_LEDGER", raising=False)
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


def _pro_plugin(provider, call_log):
    """A plugin shaped like kubecraft-mcp-pro: one pro-tier tool + a provider."""

    def register(reg):
        licensing.set_license_provider(provider)
        reg.register_tool(reg.ToolSpec(
            tool=types.Tool(name=PRO_TOOL, description="pro", inputSchema={"type": "object"}),
            handler=lambda args: call_log.append(args) or "PRO RAN",
            tier="pro",
        ))

    return register


def _start_server(plugin):
    """Run the real main() with the fake plugin installed and no stdio loop."""
    with patch.object(plugins, "_iter_entry_points", return_value=[_FakeEP("pro", plugin)]), \
         patch.object(server.anyio, "run", lambda fn: None):
        server.main()


def _call(name):
    return anyio.run(server.handle_call_tool, name, {})


def test_expired_license_gates_pro_tool_after_real_startup(pro_call_log):
    expired = _Provider(lambda: licensing.LicenseInfo(False, "expired", 0, "Trial expired."))
    _start_server(_pro_plugin(expired, pro_call_log))

    result = _call(PRO_TOOL)

    assert result.isError is True
    assert "Pro Required" in result.content[0].text
    assert "Trial expired." in result.content[0].text
    assert pro_call_log == []  # the Pro handler never ran


def test_valid_license_runs_pro_tool_after_real_startup(pro_call_log):
    valid = _Provider(lambda: licensing.LicenseInfo(True, "paid", 300, "Paid license active"))
    _start_server(_pro_plugin(valid, pro_call_log))

    result = _call(PRO_TOOL)

    assert result.isError is False
    assert result.content[0].text == "PRO RAN"


def test_failing_provider_does_not_crash_startup_and_gates_pro_tool(pro_call_log):
    def boom():
        raise RuntimeError("KUBECRAFT_LICENSE_SIGNING_KEY is not set")

    _start_server(_pro_plugin(_Provider(boom), pro_call_log))  # must not raise

    result = _call(PRO_TOOL)

    assert result.isError is True
    assert "Pro Required" in result.content[0].text
    assert pro_call_log == []


def test_pro_tier_tool_without_provider_fails_closed(pro_call_log):
    """A community license must never authorize a pro-tier tool."""
    registry.register_tool(registry.ToolSpec(
        tool=types.Tool(name=PRO_TOOL, description="pro", inputSchema={"type": "object"}),
        handler=lambda args: pro_call_log.append(args) or "PRO RAN",
        tier="pro",
    ))

    result = _call(PRO_TOOL)

    assert result.isError is True
    assert "Pro Required" in result.content[0].text
    assert pro_call_log == []
