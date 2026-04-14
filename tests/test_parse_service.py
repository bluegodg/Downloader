import pytest

from app.schemas.common import ParseResult, ResourceItem, ResourceType
from app.services.parse_service import ParseService
from app.utils.errors import ParseFailedError, UnsupportedPlatformError


class StubAdapter:
    def __init__(self, platform: str = "bilibili", can_handle: bool = True, error: Exception | None = None):
        self.platform = platform
        self._can_handle = can_handle
        self._error = error
        self.seen_urls = []

    def can_handle(self, url: str) -> bool:
        return self._can_handle

    async def parse(self, url: str) -> ParseResult:
        self.seen_urls.append(url)
        if self._error:
            raise self._error
        return ParseResult(
            platform=self.platform,
            content_type="video",
            title="示例",
            resources=[
                ResourceItem(
                    id="video-1",
                    type=ResourceType.VIDEO,
                    url="https://example.com/video.m4s",
                    quality_label="720p",
                )
            ],
            options={"qualities": ["720p"]},
        )


@pytest.mark.asyncio
async def test_parse_service_resolves_short_link(monkeypatch):
    service = ParseService()
    adapter = StubAdapter()
    service.adapters = [adapter]

    async def fake_resolve(url: str) -> str:
        assert url == "https://b23.tv/demo"
        return "https://www.bilibili.com/video/BV1xx411c7mD"

    monkeypatch.setattr("app.services.parse_service.resolve_final_url", fake_resolve)

    result = await service.parse_source("https://b23.tv/demo")

    assert result.platform == "bilibili"
    assert adapter.seen_urls == ["https://www.bilibili.com/video/BV1xx411c7mD"]


@pytest.mark.asyncio
async def test_parse_service_resolves_www_prefixed_short_link_and_renormalizes(monkeypatch):
    service = ParseService()
    adapter = StubAdapter(platform="xiaohongshu")
    service.adapters = [adapter]

    async def fake_resolve(url: str) -> str:
        assert url == "https://www.xhslink.com/abc123"
        return "https://www.xiaohongshu.com/explore/abc123?utm_source=share&spm=foo"

    monkeypatch.setattr("app.services.parse_service.resolve_final_url", fake_resolve)

    result = await service.parse_source("https://www.xhslink.com/abc123?utm_source=share")

    assert result.platform == "xiaohongshu"
    assert adapter.seen_urls == ["https://www.xiaohongshu.com/explore/abc123"]


@pytest.mark.asyncio
async def test_parse_service_resolves_douyin_short_link_and_renormalizes(monkeypatch):
    service = ParseService()
    adapter = StubAdapter(platform="douyin")
    service.adapters = [adapter]

    async def fake_resolve(url: str) -> str:
        assert url == "https://v.douyin.com/AbCdEf"
        return "https://www.iesdouyin.com/share/video/7525082444551310602?share_source=copy_link&region=CN"

    monkeypatch.setattr("app.services.parse_service.resolve_final_url", fake_resolve)

    result = await service.parse_source("https://v.douyin.com/AbCdEf?share_source=copy_link")

    assert result.platform == "douyin"
    assert adapter.seen_urls == ["https://www.iesdouyin.com/share/video/7525082444551310602?region=CN"]


@pytest.mark.asyncio
async def test_parse_service_wraps_unexpected_adapter_error(monkeypatch):
    service = ParseService()
    service.adapters = [StubAdapter(error=RuntimeError("boom"))]
    monkeypatch.setattr(
        "app.services.parse_service.resolve_final_url",
        lambda url: url,
    )

    with pytest.raises(ParseFailedError, match="bilibili 解析失败"):
        await service.parse_source("https://www.bilibili.com/video/BV1xx411c7mD")


@pytest.mark.asyncio
async def test_parse_service_raises_for_missing_adapter(monkeypatch):
    service = ParseService()
    service.adapters = [StubAdapter(can_handle=False)]
    monkeypatch.setattr(
        "app.services.parse_service.resolve_final_url",
        lambda url: url,
    )

    with pytest.raises(UnsupportedPlatformError, match="适配器"):
        await service.parse_source("https://www.bilibili.com/video/BV1xx411c7mD")
