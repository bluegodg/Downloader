import json
import re
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit
from zipfile import ZIP_DEFLATED, ZipFile

from app.adapters.base import BaseAdapter
from app.schemas.common import ParseResult, ResourceItem, ResourceType
from app.schemas.download import DownloadRequest, DownloadResponseData
from app.services.file_service import file_service
from app.utils.errors import DownloadFailedError, ParseFailedError
from app.utils.http import make_async_client
from app.utils.media import format_video_quality_label, sort_video_resources, unique_quality_labels
from app.utils.naming import build_output_basename, ensure_unique_path
from app.utils.text_export import write_text_export
from app.utils.url import build_download_url

STATE_MARKERS = ("window.__INITIAL_STATE__", "window.__INITIAL_SSR_STATE__")
OG_TITLE_RE = re.compile(r'<meta\s+property="og:title"\s+content="([^"]+)"', re.I)
OG_IMAGE_RE = re.compile(r'<meta\s+property="og:image"\s+content="([^"]+)"', re.I)
VIDEO_SUFFIXES = {".mp4", ".m4s", ".m3u8", ".mov", ".flv", ".ts", ".webm"}
IMAGE_SUFFIXES = {".jpg", ".jpeg", ".png", ".webp", ".gif", ".bmp"}
IMAGE_QUALITY_LABEL_ORDER = ("原图优先", "标准质量", "预览质量", "压缩质量")
IMAGE_QUALITY_LABEL_RANKS = {
    label: len(IMAGE_QUALITY_LABEL_ORDER) - index for index, label in enumerate(IMAGE_QUALITY_LABEL_ORDER)
}
IMAGE_QUALITY_ALIASES = {
    "originimageurl": "原图优先",
    "origin": "原图优先",
    "original": "原图优先",
    "raw": "原图优先",
    "ori": "原图优先",
    "urllarge": "标准质量",
    "large": "标准质量",
    "urldefault": "标准质量",
    "default": "标准质量",
    "dft": "标准质量",
    "wb_dft": "标准质量",
    "urlpre": "预览质量",
    "preview": "预览质量",
    "pre": "预览质量",
    "prv": "预览质量",
    "wb_prv": "预览质量",
    "compress": "压缩质量",
    "compressed": "压缩质量",
}


class XiaoHongShuAdapter(BaseAdapter):
    platform = "xiaohongshu"

    def can_handle(self, url: str) -> bool:
        return "xiaohongshu.com" in url or "xhslink.com" in url or "xhscdn.com" in url

    async def parse(self, url: str) -> ParseResult:
        async with make_async_client(headers={"referer": "https://www.xiaohongshu.com/"}) as client:
            response = await client.get(url)
            response.raise_for_status()
            html = response.text

        state = self._extract_state_payload(html)
        note = self._extract_note_payload(state) if state else None
        if not note:
            raise ParseFailedError("小红书页面解析失败，未找到可用的笔记详情。")

        title = note.get("title") or self._extract_meta(OG_TITLE_RE, html) or "小红书笔记"
        description = note.get("desc") or note.get("description")
        author = self._extract_author(note)
        publish_time = self._extract_publish_time(note)

        image_resources, image_resource_variants, image_quality_options = self._extract_image_resources(note)
        video_resources = sort_video_resources(self._extract_video_resources(note))
        content_type = "video" if video_resources else "image_post"
        resources = video_resources or image_resources
        if not resources:
            raise ParseFailedError("小红书页面解析成功，但未提取到可下载资源。")

        cover_url = self._extract_cover_url(note, resources, html)
        if content_type == "video" and cover_url:
            resources.append(
                ResourceItem(
                    id="cover-1",
                    type=ResourceType.COVER,
                    url=cover_url,
                )
            )

        image_urls = {item.url for item in image_resources}
        supports_include_cover = bool(cover_url) and (content_type == "video" or cover_url not in image_urls)
        supports_output_modes = ["single", "zip"]

        if content_type == "video":
            watermark_capability = "unsupported"
            watermark_status_text = "当前小红书基础版暂不提供去水印能力，下载将保持平台当前公开源状态。"
        else:
            watermark_capability = "not_applicable"
            watermark_status_text = "当前内容为图文，不涉及去水印视频下载。"

        options = {
            "qualities": unique_quality_labels(video_resources) if content_type == "video" else image_quality_options,
            "can_remove_watermark": False,
            "watermark_capability": watermark_capability,
            "watermark_status_text": watermark_status_text,
            "supports_output_modes": supports_output_modes,
            "supports_include_cover": supports_include_cover,
            "supports_include_text": bool(description),
            "supported_text_formats": ["txt", "md"] if description else [],
            "supports_image_selection": content_type == "image_post" and len(image_resources) > 1,
            "image_resource_variants": image_resource_variants if content_type == "image_post" else {},
            "note": (
                "当前小红书视频已支持基础公开内容解析与下载：会优先输出当前解析到的最高质量资源；暂不提供去水印能力。"
                if content_type == "video"
                else "当前小红书图文已支持基础公开内容解析与下载：若解析出多档图片图源，自动会优先选择最高可用图源，并支持按图片勾选后打包下载图片与文案。"
            ),
        }

        return ParseResult(
            platform="xiaohongshu",
            content_type=content_type,
            title=title,
            author=author,
            description=description,
            cover_url=cover_url,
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

            if parse_result.content_type == "video":
                return await self._download_video_note(parse_result, options, basename, output_dir, temp_dir, text_path)
            return await self._download_image_note(parse_result, options, basename, output_dir, temp_dir, text_path)

    async def _download_video_note(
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

        video_suffix = self._guess_suffix(video_resource.url, default=".mp4")
        video_path = await file_service.download_file(video_resource.url, temp_dir / f"{basename}{video_suffix}")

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
            note = "当前基础版已支持小红书视频主文件下载，并可按需打包封面与文案。"
        else:
            final_path = ensure_unique_path(output_dir / video_path.name)
            final_path.write_bytes(video_path.read_bytes())
            note = "当前基础版直接输出小红书视频主文件。"

        return DownloadResponseData(
            filename=final_path.name,
            download_url=build_download_url(final_path.name),
            size=final_path.stat().st_size if final_path.exists() else None,
            note=note,
        )

    async def _download_image_note(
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
            image_url = self._resolve_image_download_url(parse_result, image, options.target_quality)
            image_suffix = self._guess_suffix(image_url, default=".jpg")
            image_path = await file_service.download_file(
                image_url,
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
            note = "当前基础版直接输出单张小红书图片。"
        else:
            final_path = ensure_unique_path(output_dir / f"{basename}.zip")
            with ZipFile(final_path, "w", compression=ZIP_DEFLATED) as zf:
                for image_path in downloaded_images:
                    zf.write(image_path, arcname=image_path.name)
                if cover_path:
                    zf.write(cover_path, arcname=cover_path.name)
                if text_path:
                    zf.write(text_path, arcname=text_path.name)
            note = "当前基础版已支持小红书图文 ZIP 打包下载，并可附带文案。"

        return DownloadResponseData(
            filename=final_path.name,
            download_url=build_download_url(final_path.name),
            size=final_path.stat().st_size if final_path.exists() else None,
            note=note,
        )

    def _select_video_resource(self, resources: list[ResourceItem], target_quality: str):
        videos = [item for item in resources if item.type == ResourceType.VIDEO]
        if not videos:
            return None
        if target_quality and target_quality != "auto":
            for item in videos:
                if item.quality_label == target_quality:
                    return item
        return sorted(videos, key=self._video_sort_key, reverse=True)[0]

    def _extract_state_payload(self, html: str):
        for marker in STATE_MARKERS:
            payload = self._extract_json_object_after_marker(html, marker)
            if payload:
                return payload
        return None

    @classmethod
    def _extract_note_payload(cls, payload):
        if isinstance(payload, dict):
            detail_map = payload.get("noteDetailMap")
            if isinstance(detail_map, dict):
                for item in detail_map.values():
                    if not isinstance(item, dict):
                        continue
                    for key in ("note", "noteCard", "item"):
                        candidate = item.get(key)
                        if cls._looks_like_note(candidate):
                            return candidate
                    if cls._looks_like_note(item):
                        return item

            for key in ("note", "noteCard", "noteInfo", "detail", "item"):
                candidate = payload.get(key)
                if cls._looks_like_note(candidate):
                    return candidate

            if cls._looks_like_note(payload):
                return payload

            for value in payload.values():
                found = cls._extract_note_payload(value)
                if found:
                    return found

        if isinstance(payload, list):
            for value in payload:
                found = cls._extract_note_payload(value)
                if found:
                    return found

        return None

    @staticmethod
    def _looks_like_note(candidate) -> bool:
        if not isinstance(candidate, dict):
            return False
        has_media = any(key in candidate for key in ("imageList", "imagesList", "video", "videoInfo", "cover"))
        has_content = any(key in candidate for key in ("title", "desc", "description", "type", "noteId"))
        return has_media and has_content

    def _extract_video_resources(self, note: dict) -> list[ResourceItem]:
        resources: list[ResourceItem] = []
        seen_urls: set[str] = set()
        for key in ("video", "videoInfo", "videoInfoV2", "noteVideo"):
            payload = note.get(key)
            if not payload:
                continue
            for candidate in self._iter_video_candidates(payload):
                url = candidate["url"]
                if not url or url in seen_urls:
                    continue
                seen_urls.add(url)
                width = candidate.get("width")
                height = candidate.get("height")
                resources.append(
                    ResourceItem(
                        id=f"video-{len(resources) + 1}",
                        type=ResourceType.VIDEO,
                        url=url,
                        quality_label=self._format_quality_label(candidate.get("quality_label"), width, height),
                        width=width,
                        height=height,
                        watermark=False,
                    )
                )
        return sorted(resources, key=self._video_sort_key, reverse=True)

    def _iter_video_candidates(self, payload):
        if isinstance(payload, dict):
            url, key_name = self._extract_video_url(payload)
            if url:
                yield {
                    "url": url,
                    "quality_label": self._extract_quality_label(payload),
                    "width": self._as_int(payload.get("width")),
                    "height": self._as_int(payload.get("height")),
                    "key_name": key_name,
                }
            for value in payload.values():
                yield from self._iter_video_candidates(value)
        elif isinstance(payload, list):
            for item in payload:
                yield from self._iter_video_candidates(item)

    def _extract_video_url(self, payload: dict) -> tuple[str | None, str | None]:
        for key in ("masterUrl", "master_url", "baseUrl", "base_url", "playUrl", "play_url", "backupUrl", "backup_url"):
            value = payload.get(key)
            if isinstance(value, str) and value.startswith("http"):
                return value, key
            if isinstance(value, list):
                for item in value:
                    if isinstance(item, str) and item.startswith("http"):
                        return item, key

        raw_url = payload.get("url")
        if isinstance(raw_url, str) and raw_url.startswith("http") and self._looks_like_video_url(raw_url):
            return raw_url, "url"
        return None, None

    def _extract_quality_label(self, payload: dict) -> str | None:
        for key in ("qualityLabel", "qualityDesc", "definition", "label"):
            value = payload.get(key)
            if isinstance(value, str) and value.strip():
                return value.strip()
        quality_type = payload.get("qualityType")
        if isinstance(quality_type, int):
            return f"{quality_type}p"
        if isinstance(quality_type, str) and quality_type.strip():
            return quality_type.strip()
        height = self._as_int(payload.get("height"))
        if height:
            return f"{height}p"
        return None

    @staticmethod
    def _format_quality_label(label: str | None, width: int | None, height: int | None) -> str | None:
        return format_video_quality_label(label, width, height)

    @staticmethod
    def _video_sort_key(item: ResourceItem) -> tuple[int, int, str]:
        width = item.width or 0
        height = item.height or 0
        return (width * height, max(width, height), item.quality_label or "")

    def _extract_image_resources(self, note: dict) -> tuple[list[ResourceItem], dict[str, dict[str, str]], list[str]]:
        resources: list[ResourceItem] = []
        seen_urls: set[str] = set()
        image_entries: list[dict] = []
        image_resource_variants: dict[str, dict[str, str]] = {}
        quality_sets: list[set[str]] = []
        for key in ("imageList", "imagesList", "images"):
            payload = note.get(key)
            if isinstance(payload, list):
                image_entries.extend(item for item in payload if isinstance(item, dict))
            elif isinstance(payload, dict):
                for value in payload.values():
                    if isinstance(value, list):
                        image_entries.extend(item for item in value if isinstance(item, dict))

        for entry in image_entries:
            variants = self._extract_image_variants(entry)
            quality_sets.append(set(variants))
            url = self._select_image_variant_url(variants, "auto") or self._extract_image_url(entry)
            if not url or url in seen_urls:
                continue
            seen_urls.add(url)
            resource_id = f"image-{len(resources) + 1}"
            if variants:
                image_resource_variants[resource_id] = variants
            resources.append(
                ResourceItem(
                    id=resource_id,
                    type=ResourceType.IMAGE,
                    url=url,
                    width=self._as_int(entry.get("width")),
                    height=self._as_int(entry.get("height")),
                )
            )

        qualities = self._shared_image_quality_labels(quality_sets)
        return resources, image_resource_variants, qualities

    def _extract_image_variants(self, payload: dict) -> dict[str, str]:
        variants: dict[str, str] = {}

        def remember(label: str | None, url: str | None) -> None:
            if not label or not isinstance(url, str) or not url.startswith("http"):
                return
            variants.setdefault(label, url)

        for key in ("originImageUrl", "urlLarge", "urlDefault", "urlPre"):
            remember(self._normalize_image_quality_label(key), payload.get(key))

        raw_url = payload.get("url")
        if isinstance(raw_url, str) and raw_url.startswith("http"):
            remember("标准质量", raw_url)

        for key in ("urlInfoList", "infoList", "urlList"):
            value = payload.get(key)
            if not isinstance(value, list):
                continue
            for item in value:
                if not isinstance(item, dict):
                    continue
                label = self._normalize_image_quality_label(
                    item.get("imageScene") or item.get("scene") or item.get("quality") or item.get("name")
                )
                for nested_key in ("url", "masterUrl", "urlDefault"):
                    nested_value = item.get(nested_key)
                    if isinstance(nested_value, str) and nested_value.startswith("http"):
                        remember(label, nested_value)
                        break

        return variants

    @classmethod
    def _shared_image_quality_labels(cls, quality_sets: list[set[str]]) -> list[str]:
        if not quality_sets:
            return []
        shared = set.intersection(*quality_sets) if quality_sets else set()
        if len(shared) < 2:
            return []
        return sorted(shared, key=lambda label: cls._image_quality_rank(label), reverse=True)

    def _resolve_image_download_url(self, parse_result: ParseResult, image: ResourceItem, target_quality: str) -> str:
        options = parse_result.options if isinstance(parse_result.options, dict) else {}
        variants_map = options.get("image_resource_variants") if isinstance(options, dict) else {}
        variants = variants_map.get(image.id) if isinstance(variants_map, dict) else None
        return self._select_image_variant_url(variants, target_quality) or image.url

    @classmethod
    def _select_image_variant_url(cls, variants: dict[str, str] | None, target_quality: str) -> str | None:
        if not isinstance(variants, dict) or not variants:
            return None
        if target_quality and target_quality != "auto":
            selected = variants.get(target_quality)
            if isinstance(selected, str) and selected.startswith("http"):
                return selected
        for label in sorted(variants, key=lambda item: cls._image_quality_rank(item), reverse=True):
            candidate = variants.get(label)
            if isinstance(candidate, str) and candidate.startswith("http"):
                return candidate
        return None

    @classmethod
    def _normalize_image_quality_label(cls, raw_label: str | None) -> str | None:
        if not isinstance(raw_label, str):
            return None
        normalized = raw_label.strip().lower().replace("-", "_").replace(" ", "")
        if not normalized:
            return None
        return IMAGE_QUALITY_ALIASES.get(normalized)

    @staticmethod
    def _image_quality_rank(label: str) -> int:
        return IMAGE_QUALITY_LABEL_RANKS.get(label, 0)

    def _extract_image_url(self, payload: dict) -> str | None:
        for key in ("urlDefault", "urlPre", "url", "urlLarge", "originImageUrl"):
            value = payload.get(key)
            if isinstance(value, str) and value.startswith("http"):
                return value

        for key in ("urlInfoList", "infoList", "urlList"):
            value = payload.get(key)
            if isinstance(value, list):
                for item in value:
                    if not isinstance(item, dict):
                        continue
                    for nested_key in ("url", "masterUrl", "urlDefault"):
                        nested_value = item.get(nested_key)
                        if isinstance(nested_value, str) and nested_value.startswith("http"):
                            return nested_value
        return None

    def _extract_cover_url(self, note: dict, resources: list[ResourceItem], html: str) -> str | None:
        cover = note.get("cover")
        if isinstance(cover, dict):
            for key in ("urlDefault", "urlPre", "url", "urlLarge"):
                value = cover.get(key)
                if isinstance(value, str) and value.startswith("http"):
                    return value
        if isinstance(cover, str) and cover.startswith("http"):
            return cover
        if resources:
            for resource in resources:
                if resource.type in {ResourceType.IMAGE, ResourceType.COVER}:
                    return resource.url
        return self._extract_meta(OG_IMAGE_RE, html)

    @staticmethod
    def _extract_author(note: dict) -> str | None:
        for key in ("user", "author", "publisher"):
            value = note.get(key)
            if not isinstance(value, dict):
                continue
            for field in ("nickname", "name", "userNickname"):
                name = value.get(field)
                if isinstance(name, str) and name.strip():
                    return name.strip()
        return None

    @classmethod
    def _extract_publish_time(cls, note: dict) -> datetime | None:
        for key in ("publishTime", "time", "lastUpdateTime", "createTime"):
            value = note.get(key)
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
            return XiaoHongShuAdapter._normalize_timestamp(int(value))
        return None

    def _guess_suffix(self, url: str, default: str) -> str:
        suffix = Path(urlsplit(url).path).suffix.lower()
        return suffix or default

    @staticmethod
    def _looks_like_video_url(url: str) -> bool:
        suffix = Path(urlsplit(url).path).suffix.lower()
        if suffix in VIDEO_SUFFIXES:
            return True
        return suffix not in IMAGE_SUFFIXES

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
            sanitized = cls._sanitize_js_object_literal(raw)
            try:
                return json.loads(sanitized)
            except json.JSONDecodeError:
                return None

    @classmethod
    def _sanitize_js_object_literal(cls, raw: str) -> str:
        parts: list[str] = []
        index = 0
        in_string = False
        escaped = False

        while index < len(raw):
            char = raw[index]

            if in_string:
                parts.append(char)
                if escaped:
                    escaped = False
                elif char == "\\":
                    escaped = True
                elif char == '"':
                    in_string = False
                index += 1
                continue

            if char == '"':
                in_string = True
                parts.append(char)
                index += 1
                continue

            for token in ("undefined", "NaN", "Infinity", "-Infinity"):
                if raw.startswith(token, index) and cls._is_js_token_boundary(raw, index, len(token)):
                    parts.append("null")
                    index += len(token)
                    break
            else:
                if char == ",":
                    lookahead = index + 1
                    while lookahead < len(raw) and raw[lookahead].isspace():
                        lookahead += 1
                    if lookahead < len(raw) and raw[lookahead] in "}]":
                        index += 1
                        continue

                parts.append(char)
                index += 1

        return "".join(parts)

    @staticmethod
    def _is_js_token_boundary(text: str, start: int, token_len: int) -> bool:
        before = text[start - 1] if start > 0 else ""
        after_index = start + token_len
        after = text[after_index] if after_index < len(text) else ""
        token_chars = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_$"
        return before not in token_chars and after not in token_chars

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
    def _as_int(value) -> int | None:
        if isinstance(value, int):
            return value
        if isinstance(value, float):
            return int(value)
        if isinstance(value, str) and value.isdigit():
            return int(value)
        return None
