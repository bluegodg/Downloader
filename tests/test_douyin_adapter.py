import base64
import hashlib
import json
from pathlib import Path
from urllib.parse import quote
from zipfile import ZipFile

import pytest

from app.adapters.douyin import DouyinAdapter
from app.schemas.common import ParseResult, ResourceItem, ResourceType
from app.schemas.download import DownloadRequest
from app.utils.errors import ParseFailedError


class FakeResponse:
    def __init__(
        self,
        text: str,
        url: str,
        *,
        status_code: int = 200,
        headers: dict | None = None,
        content: bytes = b"",
    ):
        self.text = text
        self.url = url
        self.status_code = status_code
        self.headers = headers or {}
        self.content = content

    def raise_for_status(self):
        return None


class FakeAsyncClient:
    def __init__(self, response: FakeResponse):
        self.response = response
        self.seen_urls = []

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return False

    async def get(self, url: str, **kwargs):
        self.seen_urls.append(url)
        return self.response


class SequenceAsyncClient:
    def __init__(self, responses: list[FakeResponse]):
        self.responses = list(responses)
        self.seen_urls: list[str] = []
        self.seen_cookies: list[dict] = []

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return False

    async def get(self, url: str, **kwargs):
        self.seen_urls.append(url)
        self.seen_cookies.append(kwargs.get("cookies") or {})
        if not self.responses:
            raise AssertionError(f"unexpected extra request: {url}")
        return self.responses.pop(0)


def make_client_factory(*clients):
    queue = list(clients)

    def factory(**kwargs):
        if not queue:
            raise AssertionError("unexpected make_async_client call")
        return queue.pop(0)

    return factory


def build_render_data(payload: dict) -> str:
    return quote(json.dumps(payload, ensure_ascii=False))


def build_router_data_html(loader_key: str, aweme: dict) -> str:
    payload = {
        "loaderData": {
            loader_key: {
                "videoInfoRes": {
                    "item_list": [aweme],
                    "filter_list": [],
                    "status_code": 0,
                },
                "itemId": aweme.get("aweme_id", "123"),
            }
        },
        "errors": None,
    }
    return f'<html><body><script>window._ROUTER_DATA = {json.dumps(payload, ensure_ascii=False)}</script></body></html>'


def build_waf_challenge_html(cookie_name: str = "_wafchallengeid", answer: int = 2) -> str:
    prefix = b"douyin-note-test"
    expect = hashlib.sha256(prefix + str(answer).encode("utf-8")).digest()
    challenge = {
        "v": {
            "a": base64.b64encode(prefix).decode("utf-8"),
            "b": 1773984315,
            "c": base64.b64encode(expect).decode("utf-8"),
        },
        "s": base64.b64encode(b"sig").decode("utf-8"),
    }
    state = base64.b64encode(
        json.dumps(challenge, separators=(",", ":")).encode("utf-8")
    ).decode("utf-8").rstrip("=")
    return f'<html><body><script>var wci="{cookie_name}",cs="{state}"</script>Please wait...</body></html>'


@pytest.mark.asyncio
async def test_douyin_adapter_parse_video_aweme(monkeypatch):
    render_data = build_render_data(
        {
            "loaderData": {
                "video_(id)/page": {
                    "aweme": {
                        "detail": {
                            "desc": "抖音视频标题",
                            "createTime": 1713333333,
                            "author": {"nickname": "抖音作者"},
                            "video": {
                                "cover": {"urlList": ["https://img.example.com/douyin-cover.jpg"]},
                                "bitRate": [
                                    {
                                        "gearName": "1080p",
                                        "playAddr": {
                                            "urlList": ["https://cdn.example.com/douyin-1080.mp4"]
                                        },
                                        "width": 1080,
                                        "height": 1920,
                                    },
                                    {
                                        "gearName": "720p",
                                        "playAddr": {
                                            "urlList": ["https://cdn.example.com/douyin-720.mp4"]
                                        },
                                        "width": 720,
                                        "height": 1280,
                                    },
                                ]
                            },
                        }
                    }
                }
            }
        }
    )
    html = f'''
    <html>
      <head>
        <meta property="og:title" content="备用标题" />
        <meta property="og:image" content="https://img.example.com/fallback.jpg" />
      </head>
      <body>
        <script id="RENDER_DATA" type="application/json">{render_data}</script>
      </body>
    </html>
    '''
    client = FakeAsyncClient(
        FakeResponse(
            text=html,
            url="https://www.douyin.com/video/1234567890",
        )
    )
    monkeypatch.setattr("app.adapters.douyin.make_async_client", lambda **kwargs: client)

    adapter = DouyinAdapter()
    result = await adapter.parse("https://www.douyin.com/video/1234567890")

    assert client.seen_urls == ["https://www.douyin.com/video/1234567890"]
    assert result.platform == "douyin"
    assert result.content_type == "video"
    assert result.title == "抖音视频标题"
    assert result.author == "抖音作者"
    assert result.cover_url == "https://img.example.com/douyin-cover.jpg"
    assert result.options["qualities"] == ["1080p · 1080×1920", "720p · 720×1280"]
    assert result.options["supports_include_cover"] is True
    assert result.options["watermark_capability"] == "unsupported"
    assert result.options["watermark_status_text"] == "当前作品未提供可切换的去水印主文件，下载将保持平台当前公开源状态。"

    video_resources = [item for item in result.resources if item.type == ResourceType.VIDEO]
    cover_resources = [item for item in result.resources if item.type == ResourceType.COVER]
    assert [item.quality_label for item in video_resources] == ["1080p · 1080×1920", "720p · 720×1280"]
    assert all(item.watermark is False for item in video_resources)
    assert len(cover_resources) == 1


@pytest.mark.asyncio
async def test_douyin_adapter_marks_playwm_video_as_watermarked_and_removable(monkeypatch):
    render_data = build_render_data(
        {
            "loaderData": {
                "video_(id)/page": {
                    "aweme": {
                        "detail": {
                            "desc": "抖音公开视频",
                            "author": {"nickname": "抖音作者"},
                            "video": {
                                "play_addr": {
                                    "url_list": [
                                        "https://aweme.snssdk.com/aweme/v1/playwm/?video_id=video123&ratio=720p&line=0"
                                    ]
                                },
                                "width": 3840,
                                "height": 3544,
                            },
                        }
                    }
                }
            }
        }
    )
    html = f'''
    <html>
      <body>
        <script id="RENDER_DATA" type="application/json">{render_data}</script>
      </body>
    </html>
    '''
    html_client = FakeAsyncClient(
        FakeResponse(
            text=html,
            url="https://www.douyin.com/video/1234567890",
        )
    )
    verification_client = FakeAsyncClient(
        FakeResponse(
            text="",
            url="https://cdn.example.com/douyin-play.mp4",
            status_code=206,
            headers={"content-type": "video/mp4", "content-range": "bytes 0-0/123"},
            content=b"\x00",
        )
    )
    monkeypatch.setattr(
        "app.adapters.douyin.make_async_client",
        make_client_factory(html_client, verification_client),
    )

    adapter = DouyinAdapter()
    result = await adapter.parse("https://www.douyin.com/video/1234567890")

    video_resources = [item for item in result.resources if item.type == ResourceType.VIDEO]
    assert result.options["can_remove_watermark"] is True
    assert result.options["watermark_capability"] == "supported"
    assert result.options["watermark_status_text"] == "当前命中 playwm 分享源，且已验证可切换到无水印 play 主文件下载。"
    assert result.options["verified_no_watermark_urls"] == {"video-1": "https://cdn.example.com/douyin-play.mp4"}
    assert result.options["qualities"] == ["720p · 3840×3544"]
    assert video_resources[0].quality_label == "720p · 3840×3544"
    assert video_resources[0].watermark is True
    assert adapter._derive_no_watermark_url(video_resources[0].url) == (
        "https://aweme.snssdk.com/aweme/v1/play/?video_id=video123&ratio=720p&line=0"
    )
    assert verification_client.seen_urls == [
        "https://aweme.snssdk.com/aweme/v1/play/?video_id=video123&ratio=720p&line=0"
    ]


@pytest.mark.asyncio
async def test_douyin_adapter_marks_playwm_video_as_watermarked_only_when_no_verified_play_url(monkeypatch):
    render_data = build_render_data(
        {
            "loaderData": {
                "video_(id)/page": {
                    "aweme": {
                        "detail": {
                            "desc": "抖音公开视频",
                            "author": {"nickname": "抖音作者"},
                            "video": {
                                "play_addr": {
                                    "url_list": [
                                        "https://aweme.snssdk.com/aweme/v1/playwm/?video_id=video123&ratio=720p&line=0"
                                    ]
                                },
                                "width": 3840,
                                "height": 3544,
                            },
                        }
                    }
                }
            }
        }
    )
    html = f'''
    <html>
      <body>
        <script id="RENDER_DATA" type="application/json">{render_data}</script>
      </body>
    </html>
    '''
    html_client = FakeAsyncClient(
        FakeResponse(
            text=html,
            url="https://www.douyin.com/video/1234567890",
        )
    )
    verification_client = FakeAsyncClient(
        FakeResponse(
            text="not-video",
            url="https://aweme.snssdk.com/aweme/v1/play/?video_id=video123&ratio=720p&line=0",
            status_code=200,
            headers={"content-type": "text/html"},
        )
    )
    monkeypatch.setattr(
        "app.adapters.douyin.make_async_client",
        make_client_factory(html_client, verification_client),
    )

    adapter = DouyinAdapter()
    result = await adapter.parse("https://www.douyin.com/video/1234567890")

    assert result.options["can_remove_watermark"] is False
    assert result.options["watermark_capability"] == "watermarked_only"
    assert result.options["watermark_status_text"] == "当前仅解析到带水印公开视频地址，暂未验证到可用的无水印主文件。"
    assert result.options["verified_no_watermark_urls"] == {}
    assert "暂未验证到可用的无水印主文件" in result.options["note"]


def test_douyin_adapter_extracts_quality_label_from_play_url_ratio():
    adapter = DouyinAdapter()

    assert adapter._extract_quality_label_from_url(
        "https://aweme.snssdk.com/aweme/v1/playwm/?video_id=video123&ratio=720p&line=0"
    ) == "720p"
    assert adapter._extract_quality_label_from_url(
        "https://aweme.snssdk.com/aweme/v1/play/?video_id=video123&ratio=adapt&line=0"
    ) is None


@pytest.mark.asyncio
async def test_douyin_adapter_parse_image_aweme(monkeypatch):
    render_data = build_render_data(
        {
            "loaderData": {
                "note": {
                    "aweme": {
                        "detail": {
                            "desc": "抖音图文标题",
                            "author": {"nickname": "图文作者"},
                            "images": [
                                {
                                    "urlList": ["https://img.example.com/douyin-1.jpg"],
                                    "width": 1080,
                                    "height": 1440,
                                },
                                {
                                    "urlList": ["https://img.example.com/douyin-2.jpg"],
                                    "width": 1080,
                                    "height": 1080,
                                },
                            ],
                        }
                    }
                }
            }
        }
    )
    html = f'''
    <html>
      <body>
        <script id="RENDER_DATA" type="application/json">{render_data}</script>
      </body>
    </html>
    '''
    client = FakeAsyncClient(
        FakeResponse(
            text=html,
            url="https://www.douyin.com/note/1234567890",
        )
    )
    monkeypatch.setattr("app.adapters.douyin.make_async_client", lambda **kwargs: client)

    adapter = DouyinAdapter()
    result = await adapter.parse("https://www.douyin.com/note/1234567890")

    assert result.content_type == "image_post"
    assert result.title == "抖音图文标题"
    assert result.author == "图文作者"
    assert result.cover_url == "https://img.example.com/douyin-1.jpg"
    assert result.options["supports_output_modes"] == ["single", "zip"]
    assert result.options["qualities"] == []
    assert result.options["can_remove_watermark"] is False
    assert result.options["supports_include_text"] is True
    assert result.options["supported_text_formats"] == ["txt", "md"]
    assert result.options["supports_image_selection"] is True

    image_resources = [item for item in result.resources if item.type == ResourceType.IMAGE]
    assert [item.url for item in image_resources] == [
        "https://img.example.com/douyin-1.jpg",
        "https://img.example.com/douyin-2.jpg",
    ]


@pytest.mark.asyncio
async def test_douyin_adapter_parse_raises_when_no_aweme_resources(monkeypatch):
    render_data = build_render_data(
        {
            "loaderData": {
                "video": {
                    "aweme": {
                        "detail": {
                            "desc": "空作品",
                            "author": {"nickname": "作者"},
                        }
                    }
                }
            }
        }
    )
    html = f'''
    <html>
      <body>
        <script id="RENDER_DATA" type="application/json">{render_data}</script>
      </body>
    </html>
    '''
    client = FakeAsyncClient(
        FakeResponse(
            text=html,
            url="https://www.douyin.com/video/empty",
        )
    )
    monkeypatch.setattr("app.adapters.douyin.make_async_client", lambda **kwargs: client)

    adapter = DouyinAdapter()
    with pytest.raises(ParseFailedError, match="作品详情"):
        await adapter.parse("https://www.douyin.com/video/empty")


def test_douyin_adapter_solves_waf_challenge_cookie():
    adapter = DouyinAdapter()
    cookie_name, cookie_value = adapter._solve_waf_challenge(build_waf_challenge_html())

    assert cookie_name == "_wafchallengeid"
    decoded = json.loads(base64.b64decode(cookie_value))
    assert base64.b64decode(decoded["d"]).decode("utf-8") == "2"


@pytest.mark.asyncio
async def test_douyin_adapter_parse_note_via_mobile_share_router_data(monkeypatch):
    challenge_html = build_waf_challenge_html()
    note_html = build_router_data_html(
        "note_(id)/page",
        {
            "aweme_id": "7473361654441331977",
            "desc": "抖音图文在线样例",
            "create_time": 1740027629,
            "author": {"nickname": "样例作者"},
            "video": {"playAddr": {"urlList": ["https://cdn.example.com/douyin-slides.mp4"]}},
            "images": [
                {
                    "urlList": ["https://img.example.com/douyin-note-1.jpg"],
                    "width": 1080,
                    "height": 1440,
                },
                {
                    "urlList": ["https://img.example.com/douyin-note-2.jpg"],
                    "width": 1080,
                    "height": 1080,
                },
            ],
        },
    )
    client = SequenceAsyncClient(
        [
            FakeResponse("<html><body>challenge</body></html>", "https://www.douyin.com/note/7473361654441331977"),
            FakeResponse(challenge_html, "https://www.iesdouyin.com/share/note/7473361654441331977"),
            FakeResponse(note_html, "https://www.iesdouyin.com/share/note/7473361654441331977"),
        ]
    )
    monkeypatch.setattr("app.adapters.douyin.make_async_client", lambda **kwargs: client)

    adapter = DouyinAdapter()
    result = await adapter.parse("https://www.douyin.com/note/7473361654441331977")

    assert result.content_type == "image_post"
    assert result.title == "抖音图文在线样例"
    assert result.author == "样例作者"
    assert [item.url for item in result.resources if item.type == ResourceType.IMAGE] == [
        "https://img.example.com/douyin-note-1.jpg",
        "https://img.example.com/douyin-note-2.jpg",
    ]
    assert client.seen_urls == [
        "https://www.douyin.com/note/7473361654441331977",
        "https://www.iesdouyin.com/share/note/7473361654441331977",
        "https://www.iesdouyin.com/share/note/7473361654441331977",
    ]
    assert client.seen_cookies[2].get("_wafchallengeid")


@pytest.mark.asyncio
async def test_douyin_adapter_parse_video_via_mobile_share_router_data(monkeypatch):
    challenge_html = build_waf_challenge_html()
    video_html = build_router_data_html(
        "video_(id)/page",
        {
            "aweme_id": "7525082444551310602",
            "desc": "抖音视频在线样例",
            "create_time": 1740027629,
            "author": {"nickname": "样例作者"},
            "video": {
                "cover": {"urlList": ["https://img.example.com/douyin-video-cover.jpg"]},
                "bitRate": [
                    {
                        "gearName": "1080p",
                        "playAddr": {
                            "urlList": [
                                "https://aweme.snssdk.com/aweme/v1/playwm/?video_id=video1080&ratio=1080p&line=0"
                            ]
                        },
                        "width": 1080,
                        "height": 1920,
                    },
                    {
                        "gearName": "720p",
                        "playAddr": {
                            "urlList": [
                                "https://aweme.snssdk.com/aweme/v1/playwm/?video_id=video720&ratio=720p&line=0"
                            ]
                        },
                        "width": 720,
                        "height": 1280,
                    },
                ],
            },
        },
    )
    html_client = FakeAsyncClient(
        FakeResponse("<html><body>challenge</body></html>", "https://www.douyin.com/video/7525082444551310602")
    )
    mobile_client = SequenceAsyncClient(
        [
            FakeResponse(challenge_html, "https://www.iesdouyin.com/share/video/7525082444551310602"),
            FakeResponse(video_html, "https://www.iesdouyin.com/share/video/7525082444551310602"),
        ]
    )
    verification_client = SequenceAsyncClient(
        [
            FakeResponse(
                text="",
                url="https://cdn.example.com/video1080.mp4",
                status_code=206,
                headers={"content-type": "video/mp4", "content-range": "bytes 0-0/123"},
                content=b"\x00",
            ),
            FakeResponse(
                text="",
                url="https://cdn.example.com/video720.mp4",
                status_code=206,
                headers={"content-type": "video/mp4", "content-range": "bytes 0-0/123"},
                content=b"\x00",
            ),
        ]
    )
    monkeypatch.setattr(
        "app.adapters.douyin.make_async_client",
        make_client_factory(html_client, mobile_client, verification_client),
    )

    adapter = DouyinAdapter()
    result = await adapter.parse("https://www.douyin.com/video/7525082444551310602")

    assert result.content_type == "video"
    assert result.title == "抖音视频在线样例"
    assert result.author == "样例作者"
    assert result.cover_url == "https://img.example.com/douyin-video-cover.jpg"
    assert result.options["qualities"] == ["1080p · 1080×1920", "720p · 720×1280"]
    assert result.options["watermark_capability"] == "supported"
    assert result.options["can_remove_watermark"] is True
    assert result.options["verified_no_watermark_urls"] == {
        "video-1": "https://cdn.example.com/video1080.mp4",
        "video-2": "https://cdn.example.com/video720.mp4",
    }
    assert html_client.seen_urls == ["https://www.douyin.com/video/7525082444551310602"]
    assert mobile_client.seen_urls == [
        "https://www.iesdouyin.com/share/video/7525082444551310602",
        "https://www.iesdouyin.com/share/video/7525082444551310602",
    ]
    assert mobile_client.seen_cookies[1].get("_wafchallengeid")
    assert verification_client.seen_urls == [
        "https://aweme.snssdk.com/aweme/v1/play/?video_id=video1080&ratio=1080p&line=0",
        "https://aweme.snssdk.com/aweme/v1/play/?video_id=video720&ratio=720p&line=0",
    ]

    video_resources = [item for item in result.resources if item.type == ResourceType.VIDEO]
    assert [item.quality_label for item in video_resources] == ["1080p · 1080×1920", "720p · 720×1280"]
    assert all(item.watermark is True for item in video_resources)


@pytest.mark.asyncio
async def test_douyin_adapter_download_video_zip_with_cover_and_text(tmp_path, monkeypatch):
    parse_result = ParseResult(
        platform="douyin",
        content_type="video",
        title="抖音打包测试",
        description="这里是抖音视频文案",
        cover_url="https://img.example.com/douyin-cover.jpg",
        resources=[
            ResourceItem(
                id="video-1",
                type=ResourceType.VIDEO,
                url="https://cdn.example.com/douyin-1080.mp4",
                quality_label="1080p",
            )
        ],
        options={"qualities": ["1080p"]},
    )

    async def fake_download_file(url: str, destination: Path) -> Path:
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(url.encode("utf-8"))
        return destination

    monkeypatch.setattr("app.adapters.douyin.file_service.output_dir", lambda: tmp_path / "output")
    monkeypatch.setattr("app.adapters.douyin.file_service.temp_dir", lambda: tmp_path / "temp")
    monkeypatch.setattr("app.adapters.douyin.file_service.download_file", fake_download_file)

    adapter = DouyinAdapter()
    result = await adapter.download(
        parse_result,
        DownloadRequest(
            source_url="https://www.douyin.com/video/1234567890",
            platform="douyin",
            content_type="video",
            target_quality="1080p",
            include_cover=True,
            include_text=True,
            text_format="md",
            output_mode="zip",
        ),
    )

    final_path = tmp_path / "output" / result.filename
    assert final_path.exists()
    assert final_path.suffix == ".zip"
    with ZipFile(final_path) as zf:
        names = set(zf.namelist())
    assert any(name.endswith(".mp4") for name in names)
    assert any(name.endswith("_cover.jpg") for name in names)
    assert any(name.endswith(".md") for name in names)
    with ZipFile(final_path) as zf:
        markdown_name = next(name for name in names if name.endswith(".md"))
        markdown_text = zf.read(markdown_name).decode("utf-8")
    assert "# 抖音打包测试" in markdown_text
    assert "## 文案" in markdown_text
    assert "打包封面与文案" in (result.note or "")


@pytest.mark.asyncio
async def test_douyin_adapter_download_video_respects_selected_quality(tmp_path, monkeypatch):
    parse_result = ParseResult(
        platform="douyin",
        content_type="video",
        title="抖音清晰度选择测试",
        resources=[
            ResourceItem(
                id="video-1",
                type=ResourceType.VIDEO,
                url="https://cdn.example.com/douyin-1080.mp4",
                quality_label="1080p · 1920×1080",
                width=1920,
                height=1080,
                watermark=False,
            ),
            ResourceItem(
                id="video-2",
                type=ResourceType.VIDEO,
                url="https://cdn.example.com/douyin-720.mp4",
                quality_label="720p · 1280×720",
                width=1280,
                height=720,
                watermark=False,
            ),
        ],
        options={"qualities": ["1080p · 1920×1080", "720p · 1280×720"]},
    )

    seen_urls: list[str] = []

    async def fake_download_file(url: str, destination: Path) -> Path:
        seen_urls.append(url)
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(url.encode("utf-8"))
        return destination

    monkeypatch.setattr("app.adapters.douyin.file_service.output_dir", lambda: tmp_path / "output")
    monkeypatch.setattr("app.adapters.douyin.file_service.temp_dir", lambda: tmp_path / "temp")
    monkeypatch.setattr("app.adapters.douyin.file_service.download_file", fake_download_file)

    adapter = DouyinAdapter()
    result = await adapter.download(
        parse_result,
        DownloadRequest(
            source_url="https://www.douyin.com/video/1234567890",
            platform="douyin",
            content_type="video",
            target_quality="720p · 1280×720",
            output_mode="single",
        ),
    )

    assert result.filename.endswith(".mp4")
    assert seen_urls == ["https://cdn.example.com/douyin-720.mp4"]


@pytest.mark.asyncio
async def test_douyin_adapter_download_video_remove_watermark_uses_play_url(tmp_path, monkeypatch):
    parse_result = ParseResult(
        platform="douyin",
        content_type="video",
        title="抖音去水印测试",
        resources=[
            ResourceItem(
                id="video-1",
                type=ResourceType.VIDEO,
                url="https://aweme.snssdk.com/aweme/v1/playwm/?video_id=video123&ratio=720p&line=0",
                quality_label="720p",
                watermark=True,
            )
        ],
        options={
            "qualities": ["720p"],
            "can_remove_watermark": True,
            "verified_no_watermark_urls": {"video-1": "https://cdn.example.com/douyin-play.mp4"},
        },
    )

    seen_urls: list[str] = []

    async def fake_download_file(url: str, destination: Path) -> Path:
        seen_urls.append(url)
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(url.encode("utf-8"))
        return destination

    monkeypatch.setattr("app.adapters.douyin.file_service.output_dir", lambda: tmp_path / "output")
    monkeypatch.setattr("app.adapters.douyin.file_service.temp_dir", lambda: tmp_path / "temp")
    monkeypatch.setattr("app.adapters.douyin.file_service.download_file", fake_download_file)

    adapter = DouyinAdapter()
    result = await adapter.download(
        parse_result,
        DownloadRequest(
            source_url="https://www.douyin.com/video/1234567890",
            platform="douyin",
            content_type="video",
            remove_watermark=True,
            output_mode="single",
        ),
    )

    assert result.filename.endswith(".mp4")
    assert seen_urls == ["https://cdn.example.com/douyin-play.mp4"]
    assert "去水印" in (result.note or "")
    assert "经验证可用" in (result.note or "")


@pytest.mark.asyncio
async def test_douyin_adapter_download_video_without_remove_watermark_tells_user_capability(tmp_path, monkeypatch):
    parse_result = ParseResult(
        platform="douyin",
        content_type="video",
        title="抖音保留水印测试",
        resources=[
            ResourceItem(
                id="video-1",
                type=ResourceType.VIDEO,
                url="https://aweme.snssdk.com/aweme/v1/playwm/?video_id=video123&ratio=720p&line=0",
                quality_label="720p",
                watermark=True,
            )
        ],
        options={"qualities": ["720p"], "can_remove_watermark": True},
    )

    async def fake_download_file(url: str, destination: Path) -> Path:
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(url.encode("utf-8"))
        return destination

    monkeypatch.setattr("app.adapters.douyin.file_service.output_dir", lambda: tmp_path / "output")
    monkeypatch.setattr("app.adapters.douyin.file_service.temp_dir", lambda: tmp_path / "temp")
    monkeypatch.setattr("app.adapters.douyin.file_service.download_file", fake_download_file)

    adapter = DouyinAdapter()
    result = await adapter.download(
        parse_result,
        DownloadRequest(
            source_url="https://www.douyin.com/video/1234567890",
            platform="douyin",
            content_type="video",
            remove_watermark=False,
            output_mode="single",
        ),
    )

    assert result.filename.endswith(".mp4")
    assert "保留带水印公开视频地址" in (result.note or "")
    assert "勾选去水印后重试" in (result.note or "")


@pytest.mark.asyncio
async def test_douyin_adapter_marks_playwm_video_as_watermarked(monkeypatch):
    render_data = build_render_data(
        {
            "loaderData": {
                "video_(id)/page": {
                    "aweme": {
                        "detail": {
                            "desc": "抖音公开视频",
                            "author": {"nickname": "作者"},
                            "video": {
                                "width": 3840,
                                "height": 2160,
                                "play_addr": {
                                    "url_list": [
                                        "https://aweme.snssdk.com/aweme/v1/playwm/?video_id=test123&ratio=1080p&line=0"
                                    ]
                                },
                            },
                        }
                    }
                }
            }
        }
    )
    html = f'''
    <html>
      <body>
        <script id="RENDER_DATA" type="application/json">{render_data}</script>
      </body>
    </html>
    '''
    html_client = FakeAsyncClient(
        FakeResponse(
            text=html,
            url="https://www.douyin.com/video/1234567890",
        )
    )
    verification_client = FakeAsyncClient(
        FakeResponse(
            text="",
            url="https://cdn.example.com/douyin-play-2160.mp4",
            status_code=206,
            headers={"content-type": "video/mp4", "content-range": "bytes 0-0/123"},
            content=b"\x00",
        )
    )
    monkeypatch.setattr(
        "app.adapters.douyin.make_async_client",
        make_client_factory(html_client, verification_client),
    )

    adapter = DouyinAdapter()
    result = await adapter.parse("https://www.douyin.com/video/1234567890")

    video_resource = next(item for item in result.resources if item.type == ResourceType.VIDEO)
    assert video_resource.watermark is True
    assert video_resource.quality_label == "2160p · 3840×2160"
    assert result.options["can_remove_watermark"] is True
    assert result.options["verified_no_watermark_urls"] == {"video-1": "https://cdn.example.com/douyin-play-2160.mp4"}
    assert "已验证无水印主文件可用" in result.options["note"]
