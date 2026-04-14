# Adapter Plugins

Downloader 现在支持通过环境变量按需加载额外平台适配器，用于后续扩展 T050「平台适配器插件化机制」。

## 启用方式

设置环境变量 `DOWNLOADER_ADAPTER_PLUGINS`，值为一个或多个逗号分隔的 Python 导入路径：

```bash
export DOWNLOADER_ADAPTER_PLUGINS="your_package.demo:DemoAdapter"
uvicorn app.main:app --reload
```

## 支持的导出形式

每个插件 spec 可以是：

- `module:AdapterClass`
- `module`（模块内导出 `get_adapters()`）
- `module`（模块内导出 `ADAPTERS` 列表）
- `module`（模块里直接定义一个或多个 `BaseAdapter` 子类）

## 行为约束

- 内置适配器仍然默认加载：`bilibili / douyin / xiaohongshu`
- 若插件声明了与已加载适配器相同的 `platform`，当前会跳过重复平台，避免覆盖已有实现
- 插件加载失败时应用会在启动阶段直接报错，便于尽早发现配置问题

## 示例

```python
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
```
