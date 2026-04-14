from pathlib import Path

import pytest

from app.adapters import get_adapters


@pytest.fixture
def plugin_module(tmp_path, monkeypatch) -> str:
    package_dir = tmp_path / "adapter_plugins"
    package_dir.mkdir()
    (package_dir / "__init__.py").write_text("", encoding="utf-8")
    (package_dir / "demo.py").write_text(
        """
from app.adapters.base import BaseAdapter
from app.schemas.common import ParseResult


class DemoAdapter(BaseAdapter):
    platform = "demo"

    def can_handle(self, url: str) -> bool:
        return "demo.example.com" in url

    async def parse(self, url: str) -> ParseResult:
        raise NotImplementedError

    async def download(self, parse_result: ParseResult, options):
        raise NotImplementedError
""".strip(),
        encoding="utf-8",
    )
    monkeypatch.syspath_prepend(str(tmp_path))
    return "adapter_plugins.demo:DemoAdapter"


def test_get_adapters_keeps_builtin_platforms(monkeypatch):
    monkeypatch.setattr("app.adapters.ADAPTER_PLUGIN_SPECS", ())

    adapters = get_adapters()
    platforms = {adapter.platform for adapter in adapters}

    assert {"bilibili", "douyin", "xiaohongshu"}.issubset(platforms)


def test_get_adapters_loads_external_plugin(plugin_module, monkeypatch):
    monkeypatch.setattr("app.adapters.ADAPTER_PLUGIN_SPECS", (plugin_module,))

    adapters = get_adapters()
    platforms = [adapter.platform for adapter in adapters]

    assert "demo" in platforms


def test_get_adapters_ignores_duplicate_platform(plugin_module, monkeypatch):
    monkeypatch.setattr(
        "app.adapters.ADAPTER_PLUGIN_SPECS",
        (plugin_module, plugin_module),
    )

    adapters = get_adapters()
    platforms = [adapter.platform for adapter in adapters]

    assert platforms.count("demo") == 1


def test_get_adapters_raises_for_invalid_plugin(monkeypatch):
    monkeypatch.setattr("app.adapters.ADAPTER_PLUGIN_SPECS", ("adapter_plugins.missing:Nope",))

    with pytest.raises(RuntimeError, match="加载适配器插件失败"):
        get_adapters()
