from fastapi.testclient import TestClient

from app.main import app
from app.schemas.common import ParseResult, ResourceItem, ResourceType
from app.schemas.download import DownloadResponseData
from app.utils.errors import DownloadFailedError, UnsupportedPlatformError


class StubParseService:
    def __init__(self, result: ParseResult | None = None, error: Exception | None = None):
        self.result = result
        self.error = error
        self.calls = []

    async def parse_source(self, source: str) -> ParseResult:
        self.calls.append(source)
        if self.error:
            raise self.error
        assert self.result is not None
        return self.result


class StubDownloadService:
    def __init__(self, result: DownloadResponseData | None = None, error: Exception | None = None):
        self.result = result
        self.error = error
        self.calls = []

    async def execute(self, request):
        self.calls.append(request)
        if self.error:
            raise self.error
        assert self.result is not None
        return self.result


client = TestClient(app)


def build_parse_result() -> ParseResult:
    return ParseResult(
        platform="bilibili",
        content_type="video",
        title="接口测试视频",
        author="测试作者",
        description="测试简介",
        cover_url="https://example.com/cover.jpg",
        resources=[
            ResourceItem(
                id="video-80",
                type=ResourceType.VIDEO,
                url="https://example.com/video.m4s",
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
        },
    )


def test_parse_endpoint_returns_success_shape(monkeypatch):
    stub = StubParseService(result=build_parse_result())
    monkeypatch.setattr("app.routers.api.parse_service", stub)

    response = client.post("/api/parse", json={"source": "https://www.bilibili.com/video/BV1xx411c7mD"})

    assert response.status_code == 200
    body = response.json()
    assert body["success"] is True
    assert body["data"]["platform"] == "bilibili"
    assert body["data"]["content_type"] == "video"
    assert body["data"]["resources"][0]["quality_label"] == "1080p"
    assert stub.calls == ["https://www.bilibili.com/video/BV1xx411c7mD"]


def test_parse_endpoint_returns_downloader_error_shape(monkeypatch):
    stub = StubParseService(error=UnsupportedPlatformError("当前暂不支持该平台链接。"))
    monkeypatch.setattr("app.routers.api.parse_service", stub)

    response = client.post("/api/parse", json={"source": "https://example.com/unsupported"})

    assert response.status_code == 400
    assert response.json() == {
        "success": False,
        "error": {
            "code": "unsupported_platform",
            "message": "当前暂不支持该平台链接。",
        },
    }


def test_download_endpoint_returns_success_shape(monkeypatch):
    stub = StubDownloadService(
        result=DownloadResponseData(
            filename="demo.zip",
            download_url="/downloads/demo.zip",
            size=321,
            note="ok",
        )
    )
    monkeypatch.setattr("app.routers.api.download_service", stub)

    response = client.post(
        "/api/download",
        json={
            "source_url": "https://www.bilibili.com/video/BV1xx411c7mD",
            "platform": "bilibili",
            "content_type": "video",
            "remove_watermark": False,
            "target_quality": "1080p",
            "include_cover": True,
            "include_text": True,
            "text_format": "md",
            "output_mode": "zip",
            "naming_rule": "title",
        },
    )

    assert response.status_code == 200
    body = response.json()
    assert body["success"] is True
    assert body["data"] == {
        "filename": "demo.zip",
        "download_url": "/downloads/demo.zip",
        "size": 321,
        "note": "ok",
    }
    assert len(stub.calls) == 1
    assert stub.calls[0].output_mode == "zip"
    assert stub.calls[0].include_cover is True
    assert stub.calls[0].text_format == "md"
    assert stub.calls[0].naming_rule == "title"


def test_download_endpoint_returns_downloader_error_shape(monkeypatch):
    stub = StubDownloadService(error=DownloadFailedError("下载失败，请稍后重试。"))
    monkeypatch.setattr("app.routers.api.download_service", stub)

    response = client.post(
        "/api/download",
        json={
            "source_url": "https://www.bilibili.com/video/BV1xx411c7mD",
            "platform": "bilibili",
            "content_type": "video",
            "output_mode": "single",
        },
    )

    assert response.status_code == 500
    assert response.json() == {
        "success": False,
        "error": {
            "code": "download_failed",
            "message": "下载失败，请稍后重试。",
        },
    }


def test_download_endpoint_returns_internal_error_shape(monkeypatch):
    stub = StubDownloadService(error=RuntimeError("boom"))
    monkeypatch.setattr("app.routers.api.download_service", stub)

    response = client.post(
        "/api/download",
        json={
            "source_url": "https://www.bilibili.com/video/BV1xx411c7mD",
            "platform": "bilibili",
            "content_type": "video",
            "output_mode": "single",
        },
    )

    assert response.status_code == 500
    assert response.json() == {
        "success": False,
        "error": {
            "code": "internal_error",
            "message": "服务内部错误，请稍后重试。",
        },
    }
