from urllib.parse import urlsplit

from app.adapters import get_adapters
from app.schemas.common import ParseResult
from app.utils.errors import ParseFailedError, UnsupportedPlatformError
from app.utils.url import detect_platform, extract_first_url, normalize_host, normalize_url, resolve_final_url

SHORT_LINK_HOSTS = {"b23.tv", "v.douyin.com", "xhslink.com"}


class ParseService:
    def __init__(self):
        self.adapters = get_adapters()

    async def parse_source(self, source: str) -> ParseResult:
        url = extract_first_url(source)
        normalized = normalize_url(url)
        host = normalize_host(urlsplit(normalized).netloc)
        if host in SHORT_LINK_HOSTS:
            try:
                final_url = normalize_url(await resolve_final_url(normalized))
            except Exception as exc:
                raise ParseFailedError("短链接解析失败，请稍后重试。") from exc
        else:
            final_url = normalized

        platform = detect_platform(final_url)
        adapter = self._select_adapter(final_url)
        if not adapter:
            raise UnsupportedPlatformError(f"未找到 {platform} 对应适配器。")
        try:
            result = await adapter.parse(final_url)
        except ParseFailedError:
            raise
        except Exception as exc:
            raise ParseFailedError(f"{platform} 解析失败，请稍后重试。") from exc
        return result

    def _select_adapter(self, url: str):
        for adapter in self.adapters:
            if adapter.can_handle(url):
                return adapter
        return None


parse_service = ParseService()
