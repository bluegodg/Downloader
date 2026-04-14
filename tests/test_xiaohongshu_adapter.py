from pathlib import Path
from zipfile import ZipFile

import pytest

from app.adapters.xiaohongshu import XiaoHongShuAdapter
from app.schemas.common import ParseResult, ResourceItem, ResourceType
from app.schemas.download import DownloadRequest
from app.utils.errors import ParseFailedError


class FakeResponse:
    def __init__(self, text: str, url: str):
        self.text = text
        self.url = url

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

    async def get(self, url: str):
        self.seen_urls.append(url)
        return self.response


@pytest.mark.asyncio
async def test_xiaohongshu_adapter_parse_video_note(monkeypatch):
    html = '''
    <html>
      <head>
        <meta property="og:title" content="备用标题" />
        <meta property="og:image" content="https://img.example.com/fallback.jpg" />
      </head>
      <body>
        <script>
          window.__INITIAL_STATE__ = {
            "note": {
              "noteDetailMap": {
                "note-1": {
                  "note": {
                    "title": "小红书视频笔记",
                    "desc": "笔记里有 {花括号}，也有 \\\"quoted\\\" 文本",
                    "time": 1712222222,
                    "user": {"nickname": "测试作者"},
                    "cover": {"urlDefault": "https://img.example.com/cover.jpg"},
                    "video": {
                      "media": {
                        "stream": {
                          "h264": [
                            {
                              "masterUrl": "https://cdn.example.com/video-1080.mp4",
                              "qualityDesc": "1080p",
                              "width": 1920,
                              "height": 1080
                            },
                            {
                              "masterUrl": "https://cdn.example.com/video-720.mp4",
                              "qualityDesc": "720p",
                              "width": 1280,
                              "height": 720
                            }
                          ]
                        }
                      }
                    }
                  }
                }
              }
            }
          };
        </script>
      </body>
    </html>
    '''
    client = FakeAsyncClient(
        FakeResponse(
            text=html,
            url="https://www.xiaohongshu.com/explore/abc123",
        )
    )
    monkeypatch.setattr("app.adapters.xiaohongshu.make_async_client", lambda **kwargs: client)

    adapter = XiaoHongShuAdapter()
    result = await adapter.parse("https://www.xiaohongshu.com/explore/abc123")

    assert client.seen_urls == ["https://www.xiaohongshu.com/explore/abc123"]
    assert result.platform == "xiaohongshu"
    assert result.content_type == "video"
    assert result.title == "小红书视频笔记"
    assert result.author == "测试作者"
    assert result.description == '笔记里有 {花括号}，也有 "quoted" 文本'
    assert result.cover_url == "https://img.example.com/cover.jpg"
    assert result.options["qualities"] == ["1080p · 1920×1080", "720p · 1280×720"]
    assert result.options["supports_include_cover"] is True
    assert result.options["watermark_capability"] == "unsupported"
    assert result.options["watermark_status_text"] == "当前小红书基础版暂不提供去水印能力，下载将保持平台当前公开源状态。"

    video_resources = [item for item in result.resources if item.type == ResourceType.VIDEO]
    cover_resources = [item for item in result.resources if item.type == ResourceType.COVER]
    assert [item.quality_label for item in video_resources] == ["1080p · 1920×1080", "720p · 1280×720"]
    assert len(cover_resources) == 1


@pytest.mark.asyncio
async def test_xiaohongshu_adapter_formats_semantic_quality_with_resolution(monkeypatch):
    html = '''
    <html>
      <body>
        <script>
          window.__INITIAL_STATE__ = {
            "note": {
              "noteDetailMap": {
                "note-1": {
                  "note": {
                    "title": "小红书语义清晰度",
                    "desc": "测试语义质量标签",
                    "user": {"nickname": "测试作者"},
                    "video": {
                      "media": {
                        "stream": {
                          "h264": [
                            {
                              "masterUrl": "https://cdn.example.com/video-hd.mp4",
                              "qualityType": "HD",
                              "width": 720,
                              "height": 1280
                            }
                          ]
                        }
                      }
                    }
                  }
                }
              }
            }
          };
        </script>
      </body>
    </html>
    '''
    client = FakeAsyncClient(
        FakeResponse(
            text=html,
            url="https://www.xiaohongshu.com/explore/abc-hd",
        )
    )
    monkeypatch.setattr("app.adapters.xiaohongshu.make_async_client", lambda **kwargs: client)

    adapter = XiaoHongShuAdapter()
    result = await adapter.parse("https://www.xiaohongshu.com/explore/abc-hd")

    video_resources = [item for item in result.resources if item.type == ResourceType.VIDEO]
    assert result.options["qualities"] == ["HD · 720×1280"]
    assert video_resources[0].quality_label == "HD · 720×1280"


@pytest.mark.asyncio
async def test_xiaohongshu_adapter_parse_image_note(monkeypatch):
    html = '''
    <html>
      <body>
        <script>
          window.__INITIAL_SSR_STATE__ = {
            "detail": {
              "noteInfo": {
                "title": "图文笔记",
                "desc": "这里是图文正文",
                "user": {"nickname": "图文作者"},
                "imageList": [
                  {
                    "urlDefault": "https://img.example.com/1.jpg",
                    "width": 1080,
                    "height": 1440
                  },
                  {
                    "urlDefault": "https://img.example.com/2.jpg",
                    "width": 1080,
                    "height": 1080
                  }
                ]
              }
            }
          };
        </script>
      </body>
    </html>
    '''
    client = FakeAsyncClient(
        FakeResponse(
            text=html,
            url="https://www.xiaohongshu.com/explore/note-2",
        )
    )
    monkeypatch.setattr("app.adapters.xiaohongshu.make_async_client", lambda **kwargs: client)

    adapter = XiaoHongShuAdapter()
    result = await adapter.parse("https://www.xiaohongshu.com/explore/note-2")

    assert result.content_type == "image_post"
    assert result.title == "图文笔记"
    assert result.author == "图文作者"
    assert result.cover_url == "https://img.example.com/1.jpg"
    assert result.options["supports_output_modes"] == ["single", "zip"]
    assert result.options["supports_include_text"] is True
    assert result.options["supported_text_formats"] == ["txt", "md"]
    assert result.options["supports_image_selection"] is True

    image_resources = [item for item in result.resources if item.type == ResourceType.IMAGE]
    assert [item.url for item in image_resources] == [
        "https://img.example.com/1.jpg",
        "https://img.example.com/2.jpg",
    ]


@pytest.mark.asyncio
async def test_xiaohongshu_adapter_exposes_shared_image_quality_options(monkeypatch):
    html = '''
    <html>
      <body>
        <script>
          window.__INITIAL_STATE__ = {
            "note": {
              "noteDetailMap": {
                "note-variants": {
                  "note": {
                    "title": "图文多档图源",
                    "desc": "测试图片质量切换",
                    "user": {"nickname": "测试作者"},
                    "imageList": [
                      {
                        "width": 1440,
                        "height": 1920,
                        "urlDefault": "https://img.example.com/1-default.jpg",
                        "urlPre": "https://img.example.com/1-preview.jpg",
                        "infoList": [
                          {"imageScene": "WB_DFT", "url": "https://img.example.com/1-default.jpg"},
                          {"imageScene": "WB_PRV", "url": "https://img.example.com/1-preview.jpg"}
                        ]
                      },
                      {
                        "width": 1440,
                        "height": 1920,
                        "urlDefault": "https://img.example.com/2-default.jpg",
                        "urlPre": "https://img.example.com/2-preview.jpg",
                        "infoList": [
                          {"imageScene": "WB_DFT", "url": "https://img.example.com/2-default.jpg"},
                          {"imageScene": "WB_PRV", "url": "https://img.example.com/2-preview.jpg"}
                        ]
                      }
                    ]
                  }
                }
              }
            }
          };
        </script>
      </body>
    </html>
    '''
    client = FakeAsyncClient(
        FakeResponse(
            text=html,
            url="https://www.xiaohongshu.com/explore/note-variants",
        )
    )
    monkeypatch.setattr("app.adapters.xiaohongshu.make_async_client", lambda **kwargs: client)

    adapter = XiaoHongShuAdapter()
    result = await adapter.parse("https://www.xiaohongshu.com/explore/note-variants")

    assert result.content_type == "image_post"
    assert result.options["qualities"] == ["标准质量", "预览质量"]
    assert result.options["image_resource_variants"] == {
        "image-1": {
            "标准质量": "https://img.example.com/1-default.jpg",
            "预览质量": "https://img.example.com/1-preview.jpg",
        },
        "image-2": {
            "标准质量": "https://img.example.com/2-default.jpg",
            "预览质量": "https://img.example.com/2-preview.jpg",
        },
    }
    image_resources = [item for item in result.resources if item.type == ResourceType.IMAGE]
    assert [item.url for item in image_resources] == [
        "https://img.example.com/1-default.jpg",
        "https://img.example.com/2-default.jpg",
    ]


@pytest.mark.asyncio
async def test_xiaohongshu_adapter_parse_real_world_state_with_undefined(monkeypatch):
    html = '''
    <html>
      <body>
        <script>
          window.__INITIAL_STATE__ = {
            "noteDetailMap": {
              "note-real": {
                "note": {
                  "title": "真实页面图文笔记",
                  "desc": "正文里保留 undefined 文本不应被误替换",
                  "time": 1712222222,
                  "user": {"nickname": "真实作者"},
                  "shareInfo": undefined,
                  "pwaAddDesktopPrompt": undefined,
                  "imageList": [
                    {
                      "urlDefault": "https://img.example.com/real-1.jpg",
                      "width": 1080,
                      "height": 1440,
                    }
                  ],
                }
              }
            }
          };
        </script>
      </body>
    </html>
    '''
    client = FakeAsyncClient(
        FakeResponse(
            text=html,
            url="https://www.xiaohongshu.com/explore/note-real",
        )
    )
    monkeypatch.setattr("app.adapters.xiaohongshu.make_async_client", lambda **kwargs: client)

    adapter = XiaoHongShuAdapter()
    result = await adapter.parse("https://www.xiaohongshu.com/explore/note-real")

    assert result.content_type == "image_post"
    assert result.title == "真实页面图文笔记"
    assert result.author == "真实作者"
    assert result.description == "正文里保留 undefined 文本不应被误替换"
    assert result.resources[0].url == "https://img.example.com/real-1.jpg"


@pytest.mark.asyncio
async def test_xiaohongshu_adapter_parse_raises_when_no_resources(monkeypatch):
    html = '''
    <html>
      <body>
        <script>
          window.__INITIAL_STATE__ = {
            "note": {
              "noteDetailMap": {
                "note-3": {
                  "note": {
                    "title": "空笔记",
                    "desc": "没有资源"
                  }
                }
              }
            }
          };
        </script>
      </body>
    </html>
    '''
    client = FakeAsyncClient(
        FakeResponse(
            text=html,
            url="https://www.xiaohongshu.com/explore/note-3",
        )
    )
    monkeypatch.setattr("app.adapters.xiaohongshu.make_async_client", lambda **kwargs: client)

    adapter = XiaoHongShuAdapter()
    with pytest.raises(ParseFailedError, match="笔记详情"):
        await adapter.parse("https://www.xiaohongshu.com/explore/note-3")


@pytest.mark.asyncio
async def test_xiaohongshu_adapter_download_video_respects_selected_quality(tmp_path, monkeypatch):
    parse_result = ParseResult(
        platform="xiaohongshu",
        content_type="video",
        title="小红书视频清晰度选择",
        resources=[
            ResourceItem(
                id="video-1",
                type=ResourceType.VIDEO,
                url="https://cdn.example.com/xhs-1080.mp4",
                quality_label="1080p · 1920×1080",
                width=1920,
                height=1080,
                watermark=False,
            ),
            ResourceItem(
                id="video-2",
                type=ResourceType.VIDEO,
                url="https://cdn.example.com/xhs-720.mp4",
                quality_label="720p · 1280×720",
                width=1280,
                height=720,
                watermark=False,
            ),
        ],
        options={"qualities": ["1080p · 1920×1080", "720p · 1280×720"]},
    )

    downloads: list[str] = []

    async def fake_download_file(url: str, destination: Path) -> Path:
        downloads.append(url)
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(url.encode("utf-8"))
        return destination

    monkeypatch.setattr("app.adapters.xiaohongshu.file_service.output_dir", lambda: tmp_path / "output")
    monkeypatch.setattr("app.adapters.xiaohongshu.file_service.temp_dir", lambda: tmp_path / "temp")
    monkeypatch.setattr("app.adapters.xiaohongshu.file_service.download_file", fake_download_file)

    adapter = XiaoHongShuAdapter()
    result = await adapter.download(
        parse_result,
        DownloadRequest(
            source_url="https://www.xiaohongshu.com/explore/note-video-quality",
            platform="xiaohongshu",
            content_type="video",
            target_quality="720p · 1280×720",
            output_mode="single",
        ),
    )

    final_path = tmp_path / "output" / result.filename
    assert final_path.exists()
    assert final_path.suffix == ".mp4"
    assert downloads == ["https://cdn.example.com/xhs-720.mp4"]


@pytest.mark.asyncio
async def test_xiaohongshu_adapter_download_single_image(tmp_path, monkeypatch):
    parse_result = ParseResult(
        platform="xiaohongshu",
        content_type="image_post",
        title="单图笔记",
        description="单图正文",
        cover_url="https://img.example.com/1.jpg",
        resources=[
            ResourceItem(
                id="image-1",
                type=ResourceType.IMAGE,
                url="https://img.example.com/1.jpg",
            )
        ],
        options={"supports_output_modes": ["single", "zip"]},
    )

    async def fake_download_file(url: str, destination: Path) -> Path:
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(b"image-bytes")
        return destination

    monkeypatch.setattr("app.adapters.xiaohongshu.file_service.output_dir", lambda: tmp_path / "output")
    monkeypatch.setattr("app.adapters.xiaohongshu.file_service.temp_dir", lambda: tmp_path / "temp")
    monkeypatch.setattr("app.adapters.xiaohongshu.file_service.download_file", fake_download_file)

    adapter = XiaoHongShuAdapter()
    result = await adapter.download(
        parse_result,
        DownloadRequest(
            source_url="https://www.xiaohongshu.com/explore/note-4",
            platform="xiaohongshu",
            content_type="image_post",
            output_mode="single",
        ),
    )

    final_path = tmp_path / "output" / result.filename
    assert final_path.exists()
    assert final_path.suffix == ".jpg"
    assert "单张小红书图片" in (result.note or "")


@pytest.mark.asyncio
async def test_xiaohongshu_adapter_download_image_zip_with_text(tmp_path, monkeypatch):
    parse_result = ParseResult(
        platform="xiaohongshu",
        content_type="image_post",
        title="图文打包",
        description="这里是图文正文",
        cover_url="https://img.example.com/cover.jpg",
        resources=[
            ResourceItem(
                id="image-1",
                type=ResourceType.IMAGE,
                url="https://img.example.com/1.jpg",
            ),
            ResourceItem(
                id="image-2",
                type=ResourceType.IMAGE,
                url="https://img.example.com/2.jpg",
            ),
        ],
        options={"supports_output_modes": ["zip"]},
    )

    async def fake_download_file(url: str, destination: Path) -> Path:
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(url.encode("utf-8"))
        return destination

    monkeypatch.setattr("app.adapters.xiaohongshu.file_service.output_dir", lambda: tmp_path / "output")
    monkeypatch.setattr("app.adapters.xiaohongshu.file_service.temp_dir", lambda: tmp_path / "temp")
    monkeypatch.setattr("app.adapters.xiaohongshu.file_service.download_file", fake_download_file)

    adapter = XiaoHongShuAdapter()
    result = await adapter.download(
        parse_result,
        DownloadRequest(
            source_url="https://www.xiaohongshu.com/explore/note-5",
            platform="xiaohongshu",
            content_type="image_post",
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
    assert any(name.endswith("_01.jpg") for name in names)
    assert any(name.endswith("_02.jpg") for name in names)
    assert any(name.endswith(".md") for name in names)
    with ZipFile(final_path) as zf:
        markdown_name = next(name for name in names if name.endswith(".md"))
        markdown_text = zf.read(markdown_name).decode("utf-8")
    assert "# 图文打包" in markdown_text
    assert "## 文案" in markdown_text
    assert "ZIP 打包" in (result.note or "")


@pytest.mark.asyncio
async def test_xiaohongshu_adapter_download_image_uses_selected_quality_variants(tmp_path, monkeypatch):
    parse_result = ParseResult(
        platform="xiaohongshu",
        content_type="image_post",
        title="图文质量切换",
        resources=[
            ResourceItem(
                id="image-1",
                type=ResourceType.IMAGE,
                url="https://img.example.com/1-default.jpg",
            ),
            ResourceItem(
                id="image-2",
                type=ResourceType.IMAGE,
                url="https://img.example.com/2-default.jpg",
            ),
        ],
        options={
            "supports_output_modes": ["zip"],
            "qualities": ["标准质量", "预览质量"],
            "image_resource_variants": {
                "image-1": {
                    "标准质量": "https://img.example.com/1-default.jpg",
                    "预览质量": "https://img.example.com/1-preview.jpg",
                },
                "image-2": {
                    "标准质量": "https://img.example.com/2-default.jpg",
                    "预览质量": "https://img.example.com/2-preview.jpg",
                },
            },
        },
    )

    downloads: list[str] = []

    async def fake_download_file(url: str, destination: Path) -> Path:
        downloads.append(url)
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(url.encode("utf-8"))
        return destination

    monkeypatch.setattr("app.adapters.xiaohongshu.file_service.output_dir", lambda: tmp_path / "output")
    monkeypatch.setattr("app.adapters.xiaohongshu.file_service.temp_dir", lambda: tmp_path / "temp")
    monkeypatch.setattr("app.adapters.xiaohongshu.file_service.download_file", fake_download_file)

    adapter = XiaoHongShuAdapter()
    result = await adapter.download(
        parse_result,
        DownloadRequest(
            source_url="https://www.xiaohongshu.com/explore/note-quality",
            platform="xiaohongshu",
            content_type="image_post",
            output_mode="zip",
            target_quality="预览质量",
        ),
    )

    final_path = tmp_path / "output" / result.filename
    assert final_path.exists()
    assert final_path.suffix == ".zip"
    assert downloads == [
        "https://img.example.com/1-preview.jpg",
        "https://img.example.com/2-preview.jpg",
    ]


@pytest.mark.asyncio
async def test_xiaohongshu_adapter_download_selected_subset_as_single_image(tmp_path, monkeypatch):
    parse_result = ParseResult(
        platform="xiaohongshu",
        content_type="image_post",
        title="图文筛选",
        description="这里是图文正文",
        cover_url="https://img.example.com/cover.jpg",
        resources=[
            ResourceItem(
                id="image-1",
                type=ResourceType.IMAGE,
                url="https://img.example.com/1.jpg",
            ),
            ResourceItem(
                id="image-2",
                type=ResourceType.IMAGE,
                url="https://img.example.com/2.jpg",
            ),
        ],
        options={"supports_output_modes": ["single", "zip"]},
    )

    downloads: list[str] = []

    async def fake_download_file(url: str, destination: Path) -> Path:
        downloads.append(url)
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(url.encode("utf-8"))
        return destination

    monkeypatch.setattr("app.adapters.xiaohongshu.file_service.output_dir", lambda: tmp_path / "output")
    monkeypatch.setattr("app.adapters.xiaohongshu.file_service.temp_dir", lambda: tmp_path / "temp")
    monkeypatch.setattr("app.adapters.xiaohongshu.file_service.download_file", fake_download_file)

    adapter = XiaoHongShuAdapter()
    result = await adapter.download(
        parse_result,
        DownloadRequest(
            source_url="https://www.xiaohongshu.com/explore/note-6",
            platform="xiaohongshu",
            content_type="image_post",
            output_mode="single",
            selected_resource_ids=["image-2"],
        ),
    )

    final_path = tmp_path / "output" / result.filename
    assert final_path.exists()
    assert final_path.suffix == ".jpg"
    assert downloads == ["https://img.example.com/2.jpg"]
    assert "单张小红书图片" in (result.note or "")
