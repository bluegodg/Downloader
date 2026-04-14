from pathlib import Path
from zipfile import ZipFile

import pytest

from app.adapters.bilibili import BilibiliAdapter
from app.schemas.common import ParseResult, ResourceItem, ResourceType
from app.schemas.download import DownloadRequest
from app.utils.errors import PlatformFeatureNotImplementedError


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
async def test_bilibili_adapter_parse_video_page(monkeypatch):
    html = '''
    <html>
      <head>
        <meta property="og:title" content="备用标题" />
        <meta property="og:image" content="https://img.example.com/fallback.jpg" />
      </head>
      <body>
        <script>
          window.__INITIAL_STATE__ = {
            "videoData": {
              "title": "测试稿件",
              "owner": {"name": "测试 UP 主"},
              "desc": "带 {花括号} 的简介",
              "pic": "https://img.example.com/cover.jpg",
              "ctime": 1711111111
            }
          };
        </script>
        <script>
          window.__playinfo__ = {
            "data": {
              "dash": {
                "video": [
                  {
                    "id": 80,
                    "baseUrl": "https://cdn.example.com/video-1080.m4s",
                    "width": 1920,
                    "height": 1080
                  },
                  {
                    "id": 64,
                    "baseUrl": "https://cdn.example.com/video-720.m4s",
                    "width": 1280,
                    "height": 720
                  },
                  {
                    "id": 32,
                    "baseUrl": "https://cdn.example.com/video-1080-alt.m4s",
                    "width": 1920,
                    "height": 1080
                  }
                ]
              }
            }
          }
        </script>
      </body>
    </html>
    '''
    client = FakeAsyncClient(
        FakeResponse(
            text=html,
            url="https://www.bilibili.com/video/BV1xx411c7mD",
        )
    )
    monkeypatch.setattr(
        "app.adapters.bilibili.make_async_client",
        lambda **kwargs: client,
    )

    adapter = BilibiliAdapter()
    result = await adapter.parse("https://www.bilibili.com/video/BV1xx411c7mD")

    assert client.seen_urls == ["https://www.bilibili.com/video/BV1xx411c7mD"]
    assert result.platform == "bilibili"
    assert result.content_type == "video"
    assert result.title == "测试稿件"
    assert result.author == "测试 UP 主"
    assert result.description == "带 {花括号} 的简介"
    assert result.cover_url == "https://img.example.com/cover.jpg"
    assert result.options["qualities"] == ["1080p", "720p"]

    video_resources = [item for item in result.resources if item.type == ResourceType.VIDEO]
    cover_resources = [item for item in result.resources if item.type == ResourceType.COVER]
    assert [item.quality_label for item in video_resources] == ["1080p", "720p"]
    assert len(cover_resources) == 1


@pytest.mark.asyncio
async def test_bilibili_adapter_parse_article_page(monkeypatch):
    html = '''
    <html>
      <head>
        <meta property="og:title" content="备用专栏标题" />
        <meta property="og:image" content="https://img.example.com/fallback-cover.jpg" />
        <meta name="description" content="备用图文摘要" />
      </head>
      <body>
        <script>
          window.__INITIAL_STATE__ = {
            "readInfo": {
              "title": "B 站图文专栏",
              "author": {"name": "专栏作者"},
              "summary": "这里是专栏摘要",
              "banner_url": "https://img.example.com/article-cover.jpg",
              "publish_time": 1712222222
            }
          };
        </script>
        <article class="article-content">
          <p>第一段内容。</p>
          <figure><img data-src="//img.example.com/article-1.jpg" /></figure>
          <p>第二段内容。</p>
          <img src="https://img.example.com/article-2.png" />
        </article>
      </body>
    </html>
    '''
    client = FakeAsyncClient(
        FakeResponse(
            text=html,
            url="https://www.bilibili.com/read/cv123456",
        )
    )
    monkeypatch.setattr(
        "app.adapters.bilibili.make_async_client",
        lambda **kwargs: client,
    )

    adapter = BilibiliAdapter()
    result = await adapter.parse("https://www.bilibili.com/read/cv123456")

    assert client.seen_urls == ["https://www.bilibili.com/read/cv123456"]
    assert result.platform == "bilibili"
    assert result.content_type == "image_post"
    assert result.title == "B 站图文专栏"
    assert result.author == "专栏作者"
    assert result.description == "这里是专栏摘要"
    assert result.cover_url == "https://img.example.com/article-cover.jpg"
    assert result.options["supports_output_modes"] == ["zip"]
    assert result.options["supports_include_cover"] is True
    assert result.options["supports_include_text"] is True
    assert result.options["supported_text_formats"] == ["txt", "md"]
    assert result.options["supports_image_selection"] is True

    image_resources = [item for item in result.resources if item.type == ResourceType.IMAGE]
    assert [item.url for item in image_resources] == [
        "https://img.example.com/article-1.jpg",
        "https://img.example.com/article-2.png",
    ]


@pytest.mark.asyncio
async def test_bilibili_adapter_parse_article_page_falls_back_to_mobile_opus(monkeypatch):
    desktop_client = FakeAsyncClient(
        FakeResponse(
            text="<html><body><div id='app'></div></body></html>",
            url="https://www.bilibili.com/read/cv13204472/",
        )
    )
    mobile_html = '''
    <html>
      <head>
        <meta property="og:title" content="移动端备用标题" />
      </head>
      <body>
        <script>
          window.__INITIAL_STATE__ = {
            "opus": {
              "detail": {
                "basic": {
                  "title": "移动端专栏标题 - 哔哩哔哩"
                },
                "modules": [
                  {
                    "module_type": "MODULE_TYPE_TITLE",
                    "module_title": {"text": "移动端专栏标题"}
                  },
                  {
                    "module_type": "MODULE_TYPE_AUTHOR",
                    "module_author": {"name": "移动作者", "pub_ts": 1713333333}
                  },
                  {
                    "module_type": "MODULE_TYPE_CONTENT",
                    "module_content": {
                      "paragraphs": [
                        {
                          "para_type": 1,
                          "text": {
                            "nodes": [
                              {"word": {"words": "第一段"}},
                              {"word": {"words": "正文"}}
                            ]
                          }
                        },
                        {
                          "para_type": 2,
                          "pic": {
                            "pics": [
                              {"url": "https://img.example.com/mobile-1.jpg"}
                            ]
                          }
                        },
                        {
                          "para_type": 2,
                          "pic": {
                            "pics": [
                              {"url": "https://img.example.com/mobile-2.png"}
                            ]
                          }
                        }
                      ]
                    }
                  }
                ]
              }
            }
          };
        </script>
      </body>
    </html>
    '''
    mobile_client = FakeAsyncClient(
        FakeResponse(
            text=mobile_html,
            url="https://www.bilibili.com/read/mobile?id=13204472",
        )
    )
    clients = iter([desktop_client, mobile_client])
    monkeypatch.setattr(
        "app.adapters.bilibili.make_async_client",
        lambda **kwargs: next(clients),
    )

    adapter = BilibiliAdapter()
    result = await adapter.parse("https://www.bilibili.com/read/cv13204472")

    assert desktop_client.seen_urls == ["https://www.bilibili.com/read/cv13204472"]
    assert mobile_client.seen_urls == ["https://www.bilibili.com/read/mobile?id=13204472"]
    assert result.platform == "bilibili"
    assert result.content_type == "image_post"
    assert result.title == "移动端专栏标题"
    assert result.author == "移动作者"
    assert result.description == "第一段正文"
    assert result.cover_url == "https://img.example.com/mobile-1.jpg"
    assert result.options["supports_output_modes"] == ["zip"]
    image_resources = [item for item in result.resources if item.type == ResourceType.IMAGE]
    assert [item.url for item in image_resources] == [
        "https://img.example.com/mobile-1.jpg",
        "https://img.example.com/mobile-2.png",
    ]


@pytest.mark.asyncio
async def test_bilibili_adapter_rejects_other_non_video_pages(monkeypatch):
    client = FakeAsyncClient(
        FakeResponse(
            text="<html></html>",
            url="https://www.bilibili.com/bangumi/play/ep123456",
        )
    )
    monkeypatch.setattr(
        "app.adapters.bilibili.make_async_client",
        lambda **kwargs: client,
    )

    adapter = BilibiliAdapter()
    with pytest.raises(PlatformFeatureNotImplementedError, match="视频与专栏图文解析"):
        await adapter.parse("https://www.bilibili.com/bangumi/play/ep123456")


def test_bilibili_extract_json_object_after_marker_handles_nested_braces_in_strings():
    html = '''
    <script>
      window.__INITIAL_STATE__ = {
        "videoData": {
          "title": "测试标题",
          "desc": "简介里有 {brace}，还有 \\\"quoted\\\" 文本"
        }
      };
    </script>
    '''

    payload = BilibiliAdapter._extract_json_object_after_marker(html, "window.__INITIAL_STATE__")

    assert payload == {
        "videoData": {
            "title": "测试标题",
            "desc": '简介里有 {brace}，还有 "quoted" 文本',
        }
    }


@pytest.mark.asyncio
async def test_bilibili_adapter_download_single_file(tmp_path, monkeypatch):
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
            naming_rule="default",
        ),
    )

    final_path = tmp_path / "output" / result.filename
    assert final_path.exists()
    assert final_path.suffix == ".m4s"
    assert final_path.stem.startswith("bilibili_")
    assert downloads[0][0] == "https://example.com/clip.m4s"
    assert "视频轨文件" in (result.note or "")


@pytest.mark.asyncio
async def test_bilibili_adapter_download_zip_with_cover_and_text(tmp_path, monkeypatch):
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
            text_format="md",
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
    assert any(name.endswith(".md") for name in names)
    with ZipFile(final_path) as zf:
        markdown_name = next(name for name in names if name.endswith(".md"))
        markdown_text = zf.read(markdown_name).decode("utf-8")
    assert "# 打包测试" in markdown_text
    assert "## 文案" in markdown_text
    assert "打包" in (result.note or "")


@pytest.mark.asyncio
async def test_bilibili_adapter_download_article_zip_with_cover_and_text(tmp_path, monkeypatch):
    parse_result = ParseResult(
        platform="bilibili",
        content_type="image_post",
        title="专栏打包测试",
        description="这里是专栏文案",
        cover_url="https://img.example.com/article-cover.jpg",
        resources=[
            ResourceItem(
                id="image-1",
                type=ResourceType.IMAGE,
                url="https://img.example.com/article-1.jpg",
            ),
            ResourceItem(
                id="image-2",
                type=ResourceType.IMAGE,
                url="https://img.example.com/article-2.png",
            ),
        ],
        options={"supports_output_modes": ["zip"]},
    )

    async def fake_download_file(url: str, destination: Path) -> Path:
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(url.encode("utf-8"))
        return destination

    monkeypatch.setattr("app.adapters.bilibili.file_service.output_dir", lambda: tmp_path / "output")
    monkeypatch.setattr("app.adapters.bilibili.file_service.temp_dir", lambda: tmp_path / "temp")
    monkeypatch.setattr("app.adapters.bilibili.file_service.download_file", fake_download_file)

    adapter = BilibiliAdapter()
    result = await adapter.download(
        parse_result,
        DownloadRequest(
            source_url="https://www.bilibili.com/read/cv123456",
            platform="bilibili",
            content_type="image_post",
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
    assert any(name.endswith("_01.jpg") for name in names)
    assert any(name.endswith("_02.png") for name in names)
    assert any(name.endswith("_cover.jpg") for name in names)
    assert any(name.endswith(".txt") for name in names)
    assert "专栏图文 ZIP 打包下载" in (result.note or "")


@pytest.mark.asyncio
async def test_bilibili_adapter_download_avoids_output_name_collision(tmp_path, monkeypatch):
    parse_result = ParseResult(
        platform="bilibili",
        content_type="video",
        title="冲突测试",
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
        destination.write_bytes(b"payload")
        return destination

    output_dir = tmp_path / "output"
    temp_dir = tmp_path / "temp"
    output_dir.mkdir(parents=True, exist_ok=True)
    (output_dir / "collision_name.zip").write_bytes(b"existing")

    monkeypatch.setattr(
        "app.adapters.bilibili.build_output_basename",
        lambda platform, title=None, naming_rule="title_platform_time": "collision_name",
    )
    monkeypatch.setattr("app.adapters.bilibili.file_service.output_dir", lambda: output_dir)
    monkeypatch.setattr("app.adapters.bilibili.file_service.temp_dir", lambda: temp_dir)
    monkeypatch.setattr("app.adapters.bilibili.file_service.download_file", fake_download_file)

    adapter = BilibiliAdapter()
    result = await adapter.download(
        parse_result,
        DownloadRequest(
            source_url="https://www.bilibili.com/video/BV1xx411c7mD",
            platform="bilibili",
            content_type="video",
            include_cover=True,
            output_mode="zip",
        ),
    )

    assert result.filename == "collision_name_1.zip"
    assert (output_dir / result.filename).exists()
