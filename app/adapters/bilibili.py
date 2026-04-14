import json
import re
from datetime import datetime
from html import unescape
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlsplit
from zipfile import ZIP_DEFLATED, ZipFile

from app.adapters.base import BaseAdapter
from app.schemas.common import ParseResult, ResourceItem, ResourceType
from app.schemas.download import DownloadRequest, DownloadResponseData
from app.services.file_service import file_service
from app.utils.errors import DownloadFailedError, ParseFailedError, PlatformFeatureNotImplementedError
from app.utils.http import make_async_client
from app.utils.naming import build_output_basename, ensure_unique_path
from app.utils.text_export import write_text_export
from app.utils.url import build_download_url

INITIAL_STATE_MARKER = "window.__INITIAL_STATE__"
PLAYINFO_MARKER = "window.__playinfo__"
OG_TITLE_RE = re.compile(r'<meta\s+property="og:title"\s+content="([^"]+)"', re.I)
OG_IMAGE_RE = re.compile(r'<meta\s+property="og:image"\s+content="([^"]+)"', re.I)
META_DESCRIPTION_RE = re.compile(r'<meta\s+name="description"\s+content="([^"]+)"', re.I)
ARTICLE_ID_RE = re.compile(r"/read/(?:cv)?(?P<id>\d+)", re.I)
ARTICLE_CONTAINER_CLASSES = {"article-holder", "article-content", "read-article-holder", "article-container"}
MOBILE_ARTICLE_USER_AGENT = (
    "Mozilla/5.0 (iPhone; CPU iPhone OS 16_0 like Mac OS X) "
    "AppleWebKit/605.1.15 (KHTML, like Gecko) Version/16.0 "
    "Mobile/15E148 Safari/604.1"
)


class _BilibiliArticleParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.container_stack: list[bool] = []
        self.article_depth = 0
        self.image_urls: list[str] = []
        self.text_fragments: list[str] = []

    def handle_starttag(self, tag: str, attrs):
        attrs_map = dict(attrs)
        classes = set((attrs_map.get("class") or "").split())
        is_container = tag == "article" or bool(classes & ARTICLE_CONTAINER_CLASSES)
        self.container_stack.append(is_container)
        if is_container:
            self.article_depth += 1

        if self.article_depth <= 0:
            return

        if tag == "img":
            image_url = attrs_map.get("data-src") or attrs_map.get("src")
            if image_url:
                self.image_urls.append(image_url)
        elif tag == "br":
            self.text_fragments.append("\n")

    def handle_endtag(self, tag: str):
        if not self.container_stack:
            return
        is_container = self.container_stack.pop()
        if is_container:
            self.article_depth = max(0, self.article_depth - 1)
            if self.text_fragments and self.text_fragments[-1] != "\n":
                self.text_fragments.append("\n")

    def handle_data(self, data: str):
        if self.article_depth <= 0:
            return
        text = data.strip()
        if text:
            self.text_fragments.append(text)

    def build_text(self) -> str:
        cleaned: list[str] = []
        for fragment in self.text_fragments:
            if fragment == "\n":
                if cleaned and cleaned[-1] != "\n":
                    cleaned.append(fragment)
                continue
            if cleaned and cleaned[-1] == fragment:
                continue
            cleaned.append(fragment)

        lines: list[str] = []
        current_parts: list[str] = []
        for fragment in cleaned:
            if fragment == "\n":
                if current_parts:
                    lines.append(" ".join(current_parts).strip())
                    current_parts = []
                continue
            current_parts.append(fragment)
        if current_parts:
            lines.append(" ".join(current_parts).strip())

        return "\n".join(line for line in lines if line)


class BilibiliAdapter(BaseAdapter):
    platform = "bilibili"

    def can_handle(self, url: str) -> bool:
        return "bilibili.com" in url or "b23.tv" in url

    async def parse(self, url: str) -> ParseResult:
        async with make_async_client(headers={"referer": "https://www.bilibili.com/"}) as client:
            response = await client.get(url)
            response.raise_for_status()
            html = response.text
            final_url = str(response.url)

        initial_state = self._extract_json_object_after_marker(html, INITIAL_STATE_MARKER)

        if "/video/" in final_url:
            return self._parse_video_page(html, initial_state)
        if "/read/" in final_url:
            read_info = self._extract_read_info(initial_state or {})
            if not read_info:
                mobile_html, mobile_state = await self._fetch_mobile_article_page(final_url)
                if mobile_html:
                    html = mobile_html
                    initial_state = mobile_state
            return self._parse_article_page(html, initial_state)

        raise PlatformFeatureNotImplementedError(
            "当前版本优先支持 Bilibili 视频与专栏图文解析，其他 Bilibili 内容类型后续补齐。"
        )

    def _parse_video_page(self, html: str, initial_state: dict | None) -> ParseResult:
        playinfo = self._extract_json_object_after_marker(html, PLAYINFO_MARKER)
        video_data = (initial_state or {}).get("videoData", {})
        title = video_data.get("title") or self._extract_meta(OG_TITLE_RE, html) or "Bilibili 视频"
        author = (video_data.get("owner") or {}).get("name") if video_data else None
        description = video_data.get("desc") if video_data else None
        cover = video_data.get("pic") or self._extract_meta(OG_IMAGE_RE, html)
        ctime = video_data.get("ctime")
        publish_time = datetime.fromtimestamp(ctime) if isinstance(ctime, (int, float)) else None

        resources: list[ResourceItem] = []
        seen_quality_labels: set[str] = set()
        dash = ((playinfo or {}).get("data") or {}).get("dash") or {}
        for item in dash.get("video") or []:
            video_url = item.get("baseUrl") or item.get("base_url")
            if not video_url:
                continue
            height = item.get("height")
            quality_label = f"{height}p" if height else str(item.get("id") or "video")
            if quality_label in seen_quality_labels:
                continue
            seen_quality_labels.add(quality_label)
            resources.append(
                ResourceItem(
                    id=f"video-{item.get('id', len(resources) + 1)}",
                    type=ResourceType.VIDEO,
                    url=video_url,
                    quality_label=quality_label,
                    width=item.get("width"),
                    height=height,
                    watermark=False,
                )
            )

        if cover:
            resources.append(
                ResourceItem(
                    id="cover-1",
                    type=ResourceType.COVER,
                    url=cover,
                )
            )

        if not resources:
            raise ParseFailedError("Bilibili 页面解析成功，但未提取到可用资源。")

        available_qualities = [
            r.quality_label for r in resources if r.type == ResourceType.VIDEO and r.quality_label
        ]
        options = {
            "qualities": available_qualities,
            "can_remove_watermark": False,
            "supports_output_modes": ["single", "zip"],
            "supports_include_cover": bool(cover),
            "supports_include_text": bool(description),
            "supported_text_formats": ["txt", "md"] if description else [],
            "note": "当前 Bilibili 已完成基础下载闭环：可下载视频轨，并可按需打包封面/文案；暂不做音频提取或自动合成。",
        }

        return ParseResult(
            platform="bilibili",
            content_type="video",
            title=title,
            author=author,
            description=description,
            cover_url=cover,
            publish_time=publish_time,
            resources=resources,
            options=options,
        )

    def _parse_article_page(self, html: str, initial_state: dict | None) -> ParseResult:
        read_info = self._extract_read_info(initial_state or {})
        opus_detail = self._extract_opus_detail(initial_state or {})
        parser = _BilibiliArticleParser()
        parser.feed(html)
        article_text = parser.build_text()
        image_urls = self._normalize_article_image_urls(parser.image_urls)

        opus_text, opus_image_urls = self._extract_opus_content(opus_detail)
        if opus_text and not article_text:
            article_text = opus_text
        if opus_image_urls and not image_urls:
            image_urls = self._normalize_article_image_urls(opus_image_urls)

        resources = [
            ResourceItem(
                id=f"image-{index}",
                type=ResourceType.IMAGE,
                url=image_url,
            )
            for index, image_url in enumerate(image_urls, start=1)
        ]
        if not resources:
            raise ParseFailedError("Bilibili 专栏解析成功，但未提取到可下载图文资源。")

        title = (
            read_info.get("title")
            or self._extract_opus_title(opus_detail)
            or self._extract_meta(OG_TITLE_RE, html)
            or "Bilibili 专栏图文"
        )
        author = self._extract_article_author(read_info) or self._extract_opus_author(opus_detail)
        description = (
            read_info.get("summary")
            or self._extract_meta(META_DESCRIPTION_RE, html)
            or article_text
            or None
        )
        cover = (
            read_info.get("banner_url")
            or read_info.get("bannerUrl")
            or self._extract_meta(OG_IMAGE_RE, html)
            or image_urls[0]
        )
        publish_time = self._extract_article_publish_time(read_info) or self._extract_opus_publish_time(opus_detail)
        supports_output_modes = ["single", "zip"] if len(resources) == 1 else ["zip"]
        supports_include_cover = bool(cover) and cover not in image_urls

        options = {
            "qualities": [],
            "can_remove_watermark": False,
            "supports_output_modes": supports_output_modes,
            "supports_include_cover": supports_include_cover,
            "supports_include_text": bool(description),
            "supported_text_formats": ["txt", "md"] if description else [],
            "supports_image_selection": len(resources) > 1,
            "note": "当前 Bilibili 已支持专栏图文基础下载：可打包导出图片与文案；单图场景可直接输出原图。",
        }

        return ParseResult(
            platform="bilibili",
            content_type="image_post",
            title=title,
            author=author,
            description=description,
            cover_url=cover,
            publish_time=publish_time,
            resources=resources,
            options=options,
        )

    async def download(self, parse_result: ParseResult, options: DownloadRequest) -> DownloadResponseData:
        basename = build_output_basename(parse_result.platform, parse_result.title, options.naming_rule)
        output_dir = file_service.output_dir()
        output_dir.mkdir(parents=True, exist_ok=True)

        with file_service.managed_temp_dir(basename) as temp_dir:
            basename = temp_dir.name
            text_path = write_text_export(
                parse_result,
                include_text=options.include_text,
                text_format=options.text_format,
                temp_dir=temp_dir,
                basename=basename,
            )
            if parse_result.content_type == "image_post":
                return await self._download_article_images(parse_result, options, basename, output_dir, temp_dir, text_path)
            return await self._download_video(parse_result, options, basename, output_dir, temp_dir, text_path)

    async def _download_video(
        self,
        parse_result: ParseResult,
        options: DownloadRequest,
        basename: str,
        output_dir: Path,
        temp_dir: Path,
        text_path: Path | None,
    ) -> DownloadResponseData:
        video_resource = self._select_video_resource(parse_result.resources, options.target_quality)
        if not video_resource:
            raise DownloadFailedError("当前未找到可下载的视频资源。")

        video_suffix = self._guess_suffix(video_resource.url, default=".m4s")
        video_name = f"{basename}{video_suffix}"
        video_path = await file_service.download_file(video_resource.url, temp_dir / video_name)

        cover_path: Path | None = None
        if options.include_cover and parse_result.cover_url:
            cover_suffix = self._guess_suffix(parse_result.cover_url, default=".jpg")
            cover_path = await file_service.download_file(
                parse_result.cover_url,
                temp_dir / f"{basename}_cover{cover_suffix}",
            )

        should_zip = options.output_mode == "zip" or cover_path is not None or text_path is not None
        if should_zip:
            final_path = ensure_unique_path(output_dir / f"{basename}.zip")
            with ZipFile(final_path, "w", compression=ZIP_DEFLATED) as zf:
                zf.write(video_path, arcname=video_path.name)
                if cover_path:
                    zf.write(cover_path, arcname=cover_path.name)
                if text_path:
                    zf.write(text_path, arcname=text_path.name)
            note = "当前基础版交付 Bilibili 视频轨及可选封面/文案打包；暂不做音频提取或自动合成。"
        else:
            final_path = ensure_unique_path(output_dir / video_path.name)
            final_path.write_bytes(video_path.read_bytes())
            note = "当前基础版直接输出 Bilibili 视频轨文件；暂不做音频提取或自动合成。"

        return DownloadResponseData(
            filename=final_path.name,
            download_url=build_download_url(final_path.name),
            size=final_path.stat().st_size if final_path.exists() else None,
            note=note,
        )

    async def _download_article_images(
        self,
        parse_result: ParseResult,
        options: DownloadRequest,
        basename: str,
        output_dir: Path,
        temp_dir: Path,
        text_path: Path | None,
    ) -> DownloadResponseData:
        image_resources = [item for item in parse_result.resources if item.type == ResourceType.IMAGE]
        if not image_resources:
            raise DownloadFailedError("当前未找到可下载的图文资源。")

        if options.selected_resource_ids:
            selected_ids = set(options.selected_resource_ids)
            image_resources = [item for item in image_resources if item.id in selected_ids]
        if not image_resources:
            raise DownloadFailedError("当前未找到所选图片资源，请重新选择后重试。")

        downloaded_images: list[Path] = []
        for index, image in enumerate(image_resources, start=1):
            image_suffix = self._guess_suffix(image.url, default=".jpg")
            image_path = await file_service.download_file(
                image.url,
                temp_dir / f"{basename}_{index:02d}{image_suffix}",
            )
            downloaded_images.append(image_path)

        cover_path: Path | None = None
        image_urls = {item.url for item in image_resources}
        if options.include_cover and parse_result.cover_url and parse_result.cover_url not in image_urls:
            cover_suffix = self._guess_suffix(parse_result.cover_url, default=".jpg")
            cover_path = await file_service.download_file(
                parse_result.cover_url,
                temp_dir / f"{basename}_cover{cover_suffix}",
            )

        direct_single = (
            options.output_mode == "single"
            and len(downloaded_images) == 1
            and cover_path is None
            and text_path is None
        )
        if direct_single:
            final_path = ensure_unique_path(output_dir / downloaded_images[0].name)
            final_path.write_bytes(downloaded_images[0].read_bytes())
            note = "当前基础版直接输出单张 Bilibili 专栏图片。"
        else:
            final_path = ensure_unique_path(output_dir / f"{basename}.zip")
            with ZipFile(final_path, "w", compression=ZIP_DEFLATED) as zf:
                for image_path in downloaded_images:
                    zf.write(image_path, arcname=image_path.name)
                if cover_path:
                    zf.write(cover_path, arcname=cover_path.name)
                if text_path:
                    zf.write(text_path, arcname=text_path.name)
            note = "当前基础版已支持 Bilibili 专栏图文 ZIP 打包下载，并可附带封面与文案。"

        return DownloadResponseData(
            filename=final_path.name,
            download_url=build_download_url(final_path.name),
            size=final_path.stat().st_size if final_path.exists() else None,
            note=note,
        )

    async def _fetch_mobile_article_page(self, url: str) -> tuple[str | None, dict | None]:
        article_id = self._extract_article_id(url)
        if not article_id:
            return None, None

        mobile_url = f"https://www.bilibili.com/read/mobile?id={article_id}"
        async with make_async_client(
            headers={
                "referer": "https://www.bilibili.com/",
                "user-agent": MOBILE_ARTICLE_USER_AGENT,
            }
        ) as client:
            response = await client.get(mobile_url)
            response.raise_for_status()
            html = response.text

        return html, self._extract_json_object_after_marker(html, INITIAL_STATE_MARKER)

    @staticmethod
    def _extract_article_id(url: str) -> str | None:
        match = ARTICLE_ID_RE.search(url)
        if match:
            return match.group("id")

        query = urlsplit(url).query
        mobile_id_match = re.search(r"(?:^|&)id=(\d+)(?:&|$)", query)
        if mobile_id_match:
            return mobile_id_match.group(1)
        return None

    def _select_video_resource(self, resources: list[ResourceItem], target_quality: str):
        videos = [item for item in resources if item.type == ResourceType.VIDEO]
        if not videos:
            return None
        if target_quality and target_quality != "auto":
            for item in videos:
                if item.quality_label == target_quality:
                    return item
        return videos[0]

    def _guess_suffix(self, url: str, default: str) -> str:
        suffix = Path(urlsplit(url).path).suffix
        return suffix or default

    @classmethod
    def _extract_json_object_after_marker(cls, html: str, marker: str):
        marker_index = html.find(marker)
        if marker_index < 0:
            return None

        start = html.find("{", marker_index + len(marker))
        if start < 0:
            return None

        end = cls._find_matching_brace(html, start)
        if end is None:
            return None

        raw = html[start : end + 1]
        try:
            return json.loads(raw)
        except json.JSONDecodeError:
            return None

    @staticmethod
    def _find_matching_brace(text: str, start_index: int) -> int | None:
        depth = 0
        in_string = False
        escaped = False

        for index in range(start_index, len(text)):
            char = text[index]

            if in_string:
                if escaped:
                    escaped = False
                elif char == "\\":
                    escaped = True
                elif char == '"':
                    in_string = False
                continue

            if char == '"':
                in_string = True
            elif char == "{":
                depth += 1
            elif char == "}":
                depth -= 1
                if depth == 0:
                    return index

        return None

    @staticmethod
    def _extract_meta(pattern: re.Pattern[str], html: str) -> str | None:
        match = pattern.search(html)
        return match.group(1).strip() if match else None

    @staticmethod
    def _extract_read_info(initial_state: dict):
        for key in ("readInfo", "read_info", "articleInfo", "article_info"):
            payload = initial_state.get(key)
            if isinstance(payload, dict):
                return payload
        return {}

    @staticmethod
    def _extract_opus_detail(initial_state: dict):
        opus = initial_state.get("opus")
        if not isinstance(opus, dict):
            return {}
        detail = opus.get("detail")
        return detail if isinstance(detail, dict) else {}

    @classmethod
    def _extract_opus_content(cls, opus_detail: dict) -> tuple[str, list[str]]:
        lines: list[str] = []
        image_urls: list[str] = []

        for module in opus_detail.get("modules") or []:
            if not isinstance(module, dict) or module.get("module_type") != "MODULE_TYPE_CONTENT":
                continue
            for paragraph in (module.get("module_content") or {}).get("paragraphs") or []:
                if not isinstance(paragraph, dict):
                    continue
                text = cls._extract_opus_paragraph_text(paragraph)
                if text:
                    lines.append(text)
                if paragraph.get("para_type") == 2:
                    for pic in (paragraph.get("pic") or {}).get("pics") or []:
                        if not isinstance(pic, dict):
                            continue
                        image_url = pic.get("url") or pic.get("live_url")
                        if image_url:
                            image_urls.append(image_url)

        return "\n".join(line for line in lines if line), image_urls

    @staticmethod
    def _extract_opus_paragraph_text(paragraph: dict) -> str:
        text_nodes = ((paragraph.get("text") or {}).get("nodes") or [])
        parts: list[str] = []
        for node in text_nodes:
            if not isinstance(node, dict):
                continue
            word = node.get("word")
            if isinstance(word, dict):
                words = word.get("words")
                if isinstance(words, str) and words.strip():
                    parts.append(words.strip())
        return "".join(parts).strip()

    @staticmethod
    def _extract_opus_title(opus_detail: dict) -> str | None:
        for module in opus_detail.get("modules") or []:
            if not isinstance(module, dict) or module.get("module_type") != "MODULE_TYPE_TITLE":
                continue
            text = (module.get("module_title") or {}).get("text")
            if isinstance(text, str) and text.strip():
                return text.strip()

        basic_title = (opus_detail.get("basic") or {}).get("title")
        if isinstance(basic_title, str) and basic_title.strip():
            return basic_title.replace(" - 哔哩哔哩", "").strip()
        return None

    @staticmethod
    def _extract_opus_author(opus_detail: dict) -> str | None:
        for module in opus_detail.get("modules") or []:
            if not isinstance(module, dict) or module.get("module_type") != "MODULE_TYPE_AUTHOR":
                continue
            name = (module.get("module_author") or {}).get("name")
            if isinstance(name, str) and name.strip():
                return name.strip()
        return None

    @classmethod
    def _extract_opus_publish_time(cls, opus_detail: dict) -> datetime | None:
        for module in opus_detail.get("modules") or []:
            if not isinstance(module, dict) or module.get("module_type") != "MODULE_TYPE_AUTHOR":
                continue
            timestamp = cls._normalize_timestamp((module.get("module_author") or {}).get("pub_ts"))
            if timestamp is not None:
                return datetime.fromtimestamp(timestamp)
        return None

    @staticmethod
    def _extract_article_author(read_info: dict) -> str | None:
        for key in ("author", "authorInfo", "author_info", "midInfo"):
            value = read_info.get(key)
            if isinstance(value, dict):
                for field in ("name", "uname", "nickname"):
                    name = value.get(field)
                    if isinstance(name, str) and name.strip():
                        return name.strip()
        for field in ("author_name", "authorName"):
            value = read_info.get(field)
            if isinstance(value, str) and value.strip():
                return value.strip()
        return None

    @classmethod
    def _extract_article_publish_time(cls, read_info: dict) -> datetime | None:
        for key in ("publish_time", "publishTime", "ctime"):
            value = read_info.get(key)
            timestamp = cls._normalize_timestamp(value)
            if timestamp is not None:
                return datetime.fromtimestamp(timestamp)
        return None

    @staticmethod
    def _normalize_timestamp(value) -> int | None:
        if isinstance(value, (int, float)):
            timestamp = int(value)
            if timestamp > 10**12:
                timestamp //= 1000
            return timestamp
        if isinstance(value, str) and value.isdigit():
            return BilibiliAdapter._normalize_timestamp(int(value))
        return None

    @classmethod
    def _normalize_article_image_urls(cls, image_urls: list[str]) -> list[str]:
        normalized: list[str] = []
        seen: set[str] = set()
        for image_url in image_urls:
            url = cls._normalize_asset_url(image_url)
            if not url or url in seen or not cls._looks_like_image_url(url):
                continue
            seen.add(url)
            normalized.append(url)
        return normalized

    @staticmethod
    def _normalize_asset_url(url: str) -> str | None:
        cleaned = unescape(url).strip()
        if not cleaned or cleaned.startswith("data:"):
            return None
        if cleaned.startswith("//"):
            return f"https:{cleaned}"
        if cleaned.startswith("http://") or cleaned.startswith("https://"):
            return cleaned
        return None

    @staticmethod
    def _looks_like_image_url(url: str) -> bool:
        lowered = url.lower()
        if any(ext in lowered for ext in (".jpg", ".jpeg", ".png", ".webp", ".gif", ".bmp")):
            return True
        return "hdslb.com" in lowered or "bilibili.com" in lowered
