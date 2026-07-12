from unittest.mock import patch
from kubecraft_mcp import plugins, registry


class _FakeEP:
    def __init__(self, name, fn):
        self.name = name
        self._fn = fn

    def load(self):
        return self._fn


def test_load_calls_register_hook():
    registry.clear()
    called = {}

    def fake_register(reg):
        called["reg"] = reg

    with patch.object(plugins, "_iter_entry_points", return_value=[_FakeEP("pro", fake_register)]):
        loaded = plugins.load_plugins(registry)
    assert loaded == ["pro"]
    assert called["reg"] is registry


def test_failing_plugin_is_skipped():
    def boom(reg):
        raise RuntimeError("bad plugin")

    with patch.object(plugins, "_iter_entry_points", return_value=[_FakeEP("bad", boom)]):
        loaded = plugins.load_plugins(registry)
    assert loaded == []  # skipped, no exception
