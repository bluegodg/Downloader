from collections.abc import Iterable
from importlib import import_module
from inspect import isclass

from app.adapters.base import BaseAdapter
from app.config import ADAPTER_PLUGIN_SPECS

BUILTIN_ADAPTER_SPECS = (
    'app.adapters.bilibili:BilibiliAdapter',
    'app.adapters.douyin:DouyinAdapter',
    'app.adapters.xiaohongshu:XiaoHongShuAdapter',
)


def _instantiate_adapter(candidate, *, spec: str) -> BaseAdapter:
    if isclass(candidate) and issubclass(candidate, BaseAdapter):
        return candidate()
    if isinstance(candidate, BaseAdapter):
        return candidate
    raise TypeError(f'{spec} 不是有效的适配器类或实例。')


def _normalize_export(exported, *, spec: str) -> list[BaseAdapter]:
    if callable(exported) and not isclass(exported):
        exported = exported()

    if isinstance(exported, Iterable) and not isinstance(exported, (str, bytes, bytearray)):
        return [_instantiate_adapter(item, spec=spec) for item in exported]

    return [_instantiate_adapter(exported, spec=spec)]


def _load_from_spec(spec: str) -> list[BaseAdapter]:
    module_name, sep, attribute_name = spec.partition(':')
    module = import_module(module_name)

    if sep:
        exported = getattr(module, attribute_name)
        return _normalize_export(exported, spec=spec)

    if hasattr(module, 'get_adapters'):
        return _normalize_export(module.get_adapters, spec=spec)
    if hasattr(module, 'ADAPTERS'):
        return _normalize_export(module.ADAPTERS, spec=spec)

    candidates = [
        value
        for value in module.__dict__.values()
        if isclass(value) and issubclass(value, BaseAdapter) and value is not BaseAdapter
    ]
    if not candidates:
        raise TypeError(f'{spec} 未导出任何 BaseAdapter 子类。')
    return [_instantiate_adapter(candidate, spec=spec) for candidate in candidates]


def get_adapters() -> list[BaseAdapter]:
    adapters: list[BaseAdapter] = []
    seen_platforms: set[str] = set()

    for spec in (*BUILTIN_ADAPTER_SPECS, *ADAPTER_PLUGIN_SPECS):
        try:
            loaded = _load_from_spec(spec)
        except Exception as exc:
            raise RuntimeError(f'加载适配器插件失败：{spec}') from exc

        for adapter in loaded:
            if adapter.platform in seen_platforms:
                continue
            adapters.append(adapter)
            seen_platforms.add(adapter.platform)

    return adapters
