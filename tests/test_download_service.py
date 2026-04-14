from pathlib import Path
from zipfile import ZipFile

import pytest

from app.schemas.common import ParseResult, ResourceItem, ResourceType
from app.schemas.download import DownloadRequest
from app.services.download_service import DownloadService
from app.utils.errors import DownloadFailedError, PlatformFeatureNotImplementedError


class StubParseService:
    def __init__(self, parse_result: ParseResult):
        self.parse_result = parse_result

    async def parse_source(self, source_url: str) -> ParseResult:
        return self.parse_result


class StubAdapter:
    platform = "bilibili"

    def __init__(self):
        self.calls = []

    async def download(self, parse_result: ParseResult, options: DownloadRequest):
        self.calls.append((parse_result, options))
        return type(
            "Resp",
            (),
            {
                "filename": "stub.zip",
                "download_url": "/downloads/stub.zip",
                "size": 123,
                "note": "ok",
            },
        )()


@pytest.fixture
def sample_parse_result() -> ParseResult:
    return ParseResult(
        platform="bilibili",
        content_type="video",
        title="示例视频",
        author="UP主",
        description="示例简介",
        cover_url="https://example.com/cover.jpg",
        resources=[
            ResourceItem(
                id="video-80",
                type=ResourceType.VIDEO,
                url="https://example.com/video-80.m4s",
                quality_label="1080p",
                width=1920,
                height=1080,
                watermark=False,
            )
        ],
        options={
            "qualities": ["1080p"],
            "supports_output_modes": ["single", "zip"],
            "supports_include_cover": True,
            "supports_include_text": True,
            "supported_text_formats": ["txt", "md"],
            "can_remove_watermark": False,
        },
    )


@pytest.mark.asyncio
async def test_download_service_validates_quality(monkeypatch, sample_parse_result):
    service = DownloadService()
    adapter = StubAdapter()
    service.adapters = [adapter]
    monkeypatch.setattr("app.services.download_service.parse_service", StubParseService(sample_parse_result))

    request = DownloadRequest(
        source_url="https://www.bilibili.com/video/BV1xx411c7mD",
        platform="bilibili",
        content_type="video",
        target_quality="720p",
    )

    with pytest.raises(DownloadFailedError, match="清晰度"):
        await service.execute(request)


@pytest.mark.asyncio
async def test_download_service_rejects_remove_watermark_when_parse_result_marks_it_unavailable(monkeypatch, sample_parse_result):
    service = DownloadService()
    adapter = StubAdapter()
    service.adapters = [adapter]
    monkeypatch.setattr("app.services.download_service.parse_service", StubParseService(sample_parse_result))

    request = DownloadRequest(
        source_url="https://www.bilibili.com/video/BV1xx411c7mD",
        platform="bilibili",
        content_type="video",
        remove_watermark=True,
    )

    with pytest.raises(PlatformFeatureNotImplementedError, match="去水印"):
        await service.execute(request)


@pytest.mark.asyncio
async def test_download_service_allows_remove_watermark_when_parse_result_supports_it(monkeypatch, sample_parse_result):
    service = DownloadService()
    adapter = StubAdapter()
    adapter.platform = sample_parse_result.platform
    service.adapters = [adapter]
    sample_parse_result.options["can_remove_watermark"] = True
    monkeypatch.setattr("app.services.download_service.parse_service", StubParseService(sample_parse_result))

    request = DownloadRequest(
        source_url="https://www.bilibili.com/video/BV1xx411c7mD",
        platform="bilibili",
        content_type="video",
        remove_watermark=True,
    )

    result = await service.execute(request)

    assert result.filename == "stub.zip"
    assert adapter.calls
    assert adapter.calls[0][1].remove_watermark is True


@pytest.mark.asyncio
async def test_download_service_rejects_output_mode_not_supported_by_parse_result(monkeypatch, sample_parse_result):
    service = DownloadService()
    adapter = StubAdapter()
    service.adapters = [adapter]
    sample_parse_result.options["supports_output_modes"] = ["zip"]
    monkeypatch.setattr("app.services.download_service.parse_service", StubParseService(sample_parse_result))

    request = DownloadRequest(
        source_url="https://www.bilibili.com/video/BV1xx411c7mD",
        platform="bilibili",
        content_type="video",
        output_mode="single",
    )

    with pytest.raises(DownloadFailedError, match="输出模式"):
        await service.execute(request)


@pytest.mark.asyncio
async def test_download_service_rejects_cover_when_parse_result_marks_it_unavailable(monkeypatch, sample_parse_result):
    service = DownloadService()
    adapter = StubAdapter()
    service.adapters = [adapter]
    sample_parse_result.options["supports_include_cover"] = False
    monkeypatch.setattr("app.services.download_service.parse_service", StubParseService(sample_parse_result))

    request = DownloadRequest(
        source_url="https://www.bilibili.com/video/BV1xx411c7mD",
        platform="bilibili",
        content_type="video",
        include_cover=True,
    )

    with pytest.raises(DownloadFailedError, match="封面"):
        await service.execute(request)


@pytest.mark.asyncio
async def test_download_service_rejects_text_when_parse_result_marks_it_unavailable(monkeypatch, sample_parse_result):
    service = DownloadService()
    adapter = StubAdapter()
    service.adapters = [adapter]
    sample_parse_result.options["supports_include_text"] = False
    monkeypatch.setattr("app.services.download_service.parse_service", StubParseService(sample_parse_result))

    request = DownloadRequest(
        source_url="https://www.bilibili.com/video/BV1xx411c7mD",
        platform="bilibili",
        content_type="video",
        include_text=True,
    )

    with pytest.raises(DownloadFailedError, match="文案"):
        await service.execute(request)


@pytest.mark.asyncio
async def test_download_service_rejects_unsupported_text_format(monkeypatch, sample_parse_result):
    service = DownloadService()
    adapter = StubAdapter()
    service.adapters = [adapter]
    sample_parse_result.options["supported_text_formats"] = ["txt"]
    monkeypatch.setattr("app.services.download_service.parse_service", StubParseService(sample_parse_result))

    request = DownloadRequest(
        source_url="https://www.bilibili.com/video/BV1xx411c7mD",
        platform="bilibili",
        content_type="video",
        include_text=True,
        text_format="md",
    )

    with pytest.raises(DownloadFailedError, match="文案格式"):
        await service.execute(request)


@pytest.mark.asyncio
async def test_download_service_rejects_unknown_selected_images(monkeypatch):
    image_parse_result = ParseResult(
        platform="bilibili",
        content_type="image_post",
        title="图文示例",
        description="图文简介",
        resources=[
            ResourceItem(
                id="image-1",
                type=ResourceType.IMAGE,
                url="https://example.com/image-1.jpg",
            )
        ],
        options={
            "supports_output_modes": ["single", "zip"],
            "supports_include_text": True,
            "supported_text_formats": ["txt", "md"],
            "can_remove_watermark": False,
        },
    )
    service = DownloadService()
    adapter = StubAdapter()
    service.adapters = [adapter]
    monkeypatch.setattr("app.services.download_service.parse_service", StubParseService(image_parse_result))

    request = DownloadRequest(
        source_url="https://www.bilibili.com/read/cv123456",
        platform="bilibili",
        content_type="image_post",
        selected_resource_ids=["image-404"],
        output_mode="single",
    )

    with pytest.raises(DownloadFailedError, match="所选图片"):
        await service.execute(request)


@pytest.mark.asyncio
async def test_download_service_delegates_selected_images_to_platform_adapter(monkeypatch):
    image_parse_result = ParseResult(
        platform="bilibili",
        content_type="image_post",
        title="图文示例",
        description="图文简介",
        resources=[
            ResourceItem(
                id="image-1",
                type=ResourceType.IMAGE,
                url="https://example.com/image-1.jpg",
            ),
            ResourceItem(
                id="image-2",
                type=ResourceType.IMAGE,
                url="https://example.com/image-2.jpg",
            ),
        ],
        options={
            "supports_output_modes": ["single", "zip"],
            "supports_include_text": True,
            "supported_text_formats": ["txt", "md"],
            "can_remove_watermark": False,
        },
    )
    service = DownloadService()
    adapter = StubAdapter()
    service.adapters = [adapter]
    monkeypatch.setattr("app.services.download_service.parse_service", StubParseService(image_parse_result))

    request = DownloadRequest(
        source_url="https://www.bilibili.com/read/cv123456",
        platform="douyin",
        content_type="video",
        selected_resource_ids=["image-2"],
        output_mode="single",
    )

    result = await service.execute(request)

    assert result.filename == "stub.zip"
    assert len(adapter.calls) == 1
    _, delegated_request = adapter.calls[0]
    assert delegated_request.platform == "bilibili"
    assert delegated_request.content_type == "image_post"
    assert delegated_request.selected_resource_ids == ["image-2"]


@pytest.mark.asyncio
async def test_download_service_delegates_to_platform_adapter(monkeypatch, sample_parse_result):
    service = DownloadService()
    adapter = StubAdapter()
    service.adapters = [adapter]
    monkeypatch.setattr("app.services.download_service.parse_service", StubParseService(sample_parse_result))

    request = DownloadRequest(
        source_url="https://www.bilibili.com/video/BV1xx411c7mD",
        platform="douyin",
        content_type="image_post",
        target_quality="1080p",
        include_cover=True,
        include_text=True,
        text_format="md",
        output_mode="zip",
        naming_rule="title",
    )

    result = await service.execute(request)

    assert result.filename == "stub.zip"
    assert len(adapter.calls) == 1
    _, delegated_request = adapter.calls[0]
    assert delegated_request.platform == "bilibili"
    assert delegated_request.content_type == "video"
    assert delegated_request.output_mode == "zip"
    assert delegated_request.text_format == "md"
    assert delegated_request.naming_rule == "title"


@pytest.mark.asyncio
async def test_bilibili_adapter_download_single_file(tmp_path, monkeypatch):
    from app.adapters.bilibili import BilibiliAdapter

    parse_result = ParseResult(
        platform="bilibili",
        content_type="video",
        title="单文件测试",
        description="简介",
        resources=[
            ResourceItem(
                id="video-64",
                type=ResourceType.VIDEO,
                url="https://example.com/clip.m4s",
                quality_label="720p",
            )
        ],
        options={"qualities": ["720p"]},
    )

    downloads = []

    async def fake_download_file(url: str, destination: Path) -> Path:
        downloads.append((url, destination))
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(b"video-bytes")
        return destination

    monkeypatch.setattr("app.adapters.bilibili.file_service.output_dir", lambda: tmp_path / "output")
    monkeypatch.setattr("app.adapters.bilibili.file_service.temp_dir", lambda: tmp_path / "temp")
    monkeypatch.setattr("app.adapters.bilibili.file_service.download_file", fake_download_file)

    adapter = BilibiliAdapter()
    result = await adapter.download(
        parse_result,
        DownloadRequest(
            source_url="https://www.bilibili.com/video/BV1xx411c7mD",
            platform="bilibili",
            content_type="video",
            target_quality="720p",
            output_mode="single",
        ),
    )

    final_path = tmp_path / "output" / result.filename
    assert final_path.exists()
    assert final_path.suffix == ".m4s"
    assert downloads[0][0] == "https://example.com/clip.m4s"
    assert "视频轨文件" in (result.note or "")


@pytest.mark.asyncio
async def test_bilibili_adapter_download_zip_with_cover_and_text(tmp_path, monkeypatch):
    from app.adapters.bilibili import BilibiliAdapter

    parse_result = ParseResult(
        platform="bilibili",
        content_type="video",
        title="打包测试",
        description="这里是简介",
        cover_url="https://example.com/cover.jpg",
        resources=[
            ResourceItem(
                id="video-80",
                type=ResourceType.VIDEO,
                url="https://example.com/clip.m4s",
                quality_label="1080p",
            )
        ],
        options={"qualities": ["1080p"]},
    )

    async def fake_download_file(url: str, destination: Path) -> Path:
        destination.parent.mkdir(parents=True, exist_ok=True)
        if url.endswith(".jpg"):
            destination.write_bytes(b"cover-bytes")
        else:
            destination.write_bytes(b"video-bytes")
        return destination

    monkeypatch.setattr("app.adapters.bilibili.file_service.output_dir", lambda: tmp_path / "output")
    monkeypatch.setattr("app.adapters.bilibili.file_service.temp_dir", lambda: tmp_path / "temp")
    monkeypatch.setattr("app.adapters.bilibili.file_service.download_file", fake_download_file)

    adapter = BilibiliAdapter()
    result = await adapter.download(
        parse_result,
        DownloadRequest(
            source_url="https://www.bilibili.com/video/BV1xx411c7mD",
            platform="bilibili",
            content_type="video",
            target_quality="1080p",
            include_cover=True,
            include_text=True,
            output_mode="zip",
        ),
    )

    final_path = tmp_path / "output" / result.filename
    assert final_path.exists()
    assert final_path.suffix == ".zip"
    with ZipFile(final_path) as zf:
        names = set(zf.namelist())
    assert any(name.endswith(".m4s") for name in names)
    assert any(name.endswith("_cover.jpg") for name in names)
    assert any(name.endswith(".txt") for name in names)
    assert "打包" in (result.note or "")
