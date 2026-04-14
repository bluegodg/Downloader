import base64
import hashlib
import json
import re
from datetime import datetime
from html import unescape
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit, urlunsplit
from zipfile import ZIP_DEFLATED, ZipFile

from app.adapters.base import BaseAdapter
from app.schemas.common import ParseResult, ResourceItem, ResourceType
from app.schemas.download import DownloadRequest, DownloadResponseData
from app.services.file_service import file_service
from app.utils.errors import DownloadFailedError, ParseFailedError
from app.utils.http import make_async_client
from app.utils.media import COMMON_PROGRESSIVE_HEIGHTS, format_video_quality_label, sort_video_resources, unique_quality_labels
from app.utils.naming import build_output_basename, ensure_unique_path
from app.utils.text_export import write_text_export
from app.utils.url import build_download_url

RENDER_DATA_RE = re.compile(
    r'<script[^>]+id=["\']RENDER_DATA["\'][^>]*>(.*?)</script>',
    re.I | re.S,
)
ROUTER_DATA_RE = re.compile(r'window\._ROUTER_DATA\s*=\s*(\{.*?\})</script>', re.I | re.S)
WAF_CHALLENGE_RE = re.compile(r'var\s+wci="([^"]+)",cs="([^"]+)"', re.I)
MOBILE_SHARE_PATH_RE = re.compile(r'/(?:share/)?(video|note)/(\d+)', re.I)
OG_TITLE_RE = re.compile(r'<meta\s+property="og:title"\s+content="([^"]+)"', re.I)
OG_IMAGE_RE = re.compile(r'<meta\s+property="og:image"\s+content="([^"]+)"', re.I)
VIDEO_SUFFIXES = {".mp4", ".m4s", ".mov", ".webm", ".ts"}
IMAGE_SUFFIXES = {".jpg", ".jpeg", ".png", ".webp", ".gif", ".bmp"}
MOBILE_SHARE_USER_AGENT = (
    "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) "
    "AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1"
)


class DouyinAdapter(BaseAdapter):
    platform = "douyin"

    def can_handle(self, url: str) -> bool:
        return "douyin.com" in url or "iesdouyin.com" in url or "v.douyin.com" in url

    async def parse(self, url: str) -> ParseResult:
        html = await self._fetch_html(url)
        state = self._extract_page_state(html)
        aweme = self._extract_aweme_payload(state) if state else None

        if not aweme:
            mobile_html = await self._fetch_mobile_share_html(url)
            if mobile_html:
                html = mobile_html
                state = self._extract_page_state(mobile_html)
                aweme = self._extract_aweme_payload(state) if state else None

        if not aweme:
            raise ParseFailedError("抖音页面解析失败，未找到可用的作品详情。")

        title = aweme.get("desc") or self._extract_meta(OG_TITLE_RE, html) or "抖音作品"
        author = self._extract_author(aweme)
        description = aweme.get("desc") or aweme.get("description")
        publish_time = self._extract_publish_time(aweme)

        video_resources = self._extract_video_resources(aweme)
        verified_no_watermark_urls = await self._resolve_verified_no_watermark_urls(video_resources)
        image_resources = self._extract_image_resources(aweme)
        if image_resources:
            content_type = "image_post"
            resources = image_resources
        else:
            content_type = "video"
            resources = sort_video_resources(video_resources)
        if not resources:
            raise ParseFailedError("抖音页面解析成功，但未提取到可下载资源。")

        cover_url = self._extract_cover_url(aweme, resources, html)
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

        has_watermarked_video = any(
            item.type == ResourceType.VIDEO and item.watermark for item in video_resources
        )
        can_remove_watermark = any(
            item.type == ResourceType.VIDEO and item.id in verified_no_watermark_urls
            for item in video_resources
        )
        if content_type == "video":
            if can_remove_watermark:
                watermark_capability = "supported"
                watermark_status_text = "当前命中 playwm 分享源，且已验证可切换到无水印 play 主文件下载。"
            elif has_watermarked_video:
                watermark_capability = "watermarked_only"
                watermark_status_text = "当前仅解析到带水印公开视频地址，暂未验证到可用的无水印主文件。"
            else:
                watermark_capability = "unsupported"
                watermark_status_text = "当前作品未提供可切换的去水印主文件，下载将保持平台当前公开源状态。"
        else:
            watermark_capability = "not_applicable"
            watermark_status_text = "当前内容为图文，不涉及去水印视频下载。"

        options = {
            "qualities": unique_quality_labels(resources) if content_type == "video" else [],
            "can_remove_watermark": can_remove_watermark if content_type == "video" else False,
            "verified_no_watermark_urls": verified_no_watermark_urls if content_type == "video" else {},
            "watermark_capability": watermark_capability,
            "watermark_status_text": watermark_status_text,
            "supports_output_modes": supports_output_modes,
            "supports_include_cover": supports_include_cover,
            "supports_include_text": bool(description),
            "supported_text_formats": ["txt", "md"] if description else [],
            "supports_image_selection": content_type == "image_post" and len(image_resources) > 1,
            "note": (
                (
                    "当前抖音视频已支持基础公开内容解析与下载：会优先输出当前解析到的最高质量资源；"
                    + (
                        "命中 playwm 分享源且已验证无水印主文件可用时，可切换去水印下载；"
                        if can_remove_watermark
                        else ("该作品当前仅解析到带水印公开视频地址，暂未验证到可用的无水印主文件；" if has_watermarked_video else "")
                    )
                )
                if content_type == "video"
                else "当前抖音图文已支持基础公开内容解析与下载：当前仅按解析到的公开图片源下载，并支持按图片勾选后打包导出图片与文案。"
            ),
        }

        return ParseResult(
            platform="douyin",
            content_type=content_type,
            title=title,
            author=author,
            description=description,
            cover_url=cover_url,
            publish_time=publish_time,
            resources=resources,
            options=options,
        )

    async def _fetch_html(self, url: str) -> str:
        async with make_async_client(headers={"referer": "https://www.douyin.com/"}) as client:
            response = await client.get(url)
            response.raise_for_status()
            return response.text

    async def _fetch_mobile_share_html(self, url: str) -> str | None:
        share_url = self._build_mobile_share_url(url)
        if not share_url:
            return None

        async with make_async_client(headers={"user-agent": MOBILE_SHARE_USER_AGENT}) as client:
            response = await client.get(share_url)
            response.raise_for_status()
            html = response.text

            challenge_cookie = self._solve_waf_challenge(html)
            if challenge_cookie:
                cookie_name, cookie_value = challenge_cookie
                response = await client.get(share_url, cookies={cookie_name: cookie_value})
                response.raise_for_status()
                html = response.text

        return html

    async def _resolve_verified_no_watermark_urls(self, video_resources: list[ResourceItem]) -> dict[str, str]:
        verified: dict[str, str] = {}
        candidates: list[tuple[str, str]] = []
        for item in video_resources:
            if item.type != ResourceType.VIDEO or item.watermark is not True:
                continue
            candidate_url = self._derive_no_watermark_url(item.url)
            if candidate_url:
                candidates.append((item.id, candidate_url))

        if not candidates:
            return verified

        try:
            async with make_async_client(
                headers={
                    "referer": "https://www.douyin.com/",
                    "range": "bytes=0-0",
                },
                timeout=15,
            ) as client:
                for resource_id, candidate_url in candidates:
                    validated_url = await self._verify_no_watermark_url(candidate_url, client=client)
                    if validated_url:
                        verified[resource_id] = validated_url
        except Exception:
            return verified

        return verified

    async def _verify_no_watermark_url(self, url: str, client=None) -> str | None:
        owns_client = client is None
        if owns_client:
            try:
                client = make_async_client(
                    headers={
                        "referer": "https://www.douyin.com/",
                        "range": "bytes=0-0",
                    },
                    timeout=15,
                )
                await client.__aenter__()
            except Exception:
                return None

        try:
            response = await client.get(url)
            response.raise_for_status()
        except Exception:
            return None
        finally:
            if owns_client and client is not None:
                await client.__aexit__(None, None, None)

        content_type = (response.headers.get("content-type") or "").lower()
        if "video" in content_type or response.headers.get("content-range"):
            return str(response.url)

        final_url = str(response.url)
        if final_url != url and self._looks_like_video_url(final_url):
            return final_url
        return None

    @staticmethod
    def _select_verified_no_watermark_url(parse_result: ParseResult, video_resource: ResourceItem) -> str | None:
        options = parse_result.options if isinstance(parse_result.options, dict) else {}
        verified_map = options.get("verified_no_watermark_urls") if isinstance(options, dict) else None
        if isinstance(verified_map, dict):
            verified_url = verified_map.get(video_resource.id)
            if isinstance(verified_url, str) and verified_url.startswith("http"):
                return verified_url
        return None

    @classmethod
    def _extract_page_state(cls, html: str):
        return cls._extract_render_data(html) or cls._extract_router_data(html)

    @staticmethod
    def _build_mobile_share_url(url: str) -> str | None:
        match = MOBILE_SHARE_PATH_RE.search(urlsplit(url).path)
        if not match:
            return None
        content_type, item_id = match.groups()
        return f"https://www.iesdouyin.com/share/{content_type.lower()}/{item_id}"

    @classmethod
    def _solve_waf_challenge(cls, html: str) -> tuple[str, str] | None:
        match = WAF_CHALLENGE_RE.search(html)
        if not match:
            return None

        cookie_name, challenge_state = match.groups()
        payload = json.loads(base64.b64decode(cls._pad_base64(challenge_state)))
        prefix = base64.b64decode(payload["v"]["a"])
        expect = base64.b64decode(payload["v"]["c"]).hex()

        for attempt in range(1_000_001):
            digest = hashlib.sha256(prefix + str(attempt).encode("utf-8")).hexdigest()
            if digest != expect:
                continue
            payload["d"] = base64.b64encode(str(attempt).encode("utf-8")).decode("utf-8")
            cookie_value = base64.b64encode(
                json.dumps(payload, separators=(",", ":")).encode("utf-8")
            ).decode("utf-8")
            return cookie_name, cookie_value

        return None

    @staticmethod
    def _pad_base64(value: str) -> str:
        return value + ("=" * (-len(value) % 4))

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
                return await self._download_video_aweme(parse_result, options, basename, output_dir, temp_dir, text_path)
            return await self._download_image_aweme(parse_result, options, basename, output_dir, temp_dir, text_path)

    async def _download_video_aweme(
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

        video_url = video_resource.url
        if options.remove_watermark:
            no_watermark_url = self._select_verified_no_watermark_url(parse_result, video_resource)
            if not no_watermark_url:
                raise DownloadFailedError("当前视频资源没有经过验证的去水印主文件地址。")
            video_url = no_watermark_url

        video_suffix = self._guess_suffix(video_url, default=".mp4")
        video_path = await file_service.download_file(video_url, temp_dir / f"{basename}{video_suffix}")

        cover_path: Path | None = None
        if options.include_cover and parse_result.cover_url:
            cover_suffix = self._guess_suffix(parse_result.cover_url, default=".jpg")
            cover_path = await file_service.download_file(
                parse_result.cover_url,
                temp_dir / f"{basename}_cover{cover_suffix}",
            )

        should_zip = options.output_mode == "zip" or cover_path is not None or text_path is not None
        can_remove_watermark = bool((parse_result.options or {}).get("can_remove_watermark"))
        if video_resource.watermark and not options.remove_watermark:
            if can_remove_watermark:
                watermark_note = "当前按你的选择保留带水印公开视频地址；如需去水印，可勾选去水印后重试。"
            else:
                watermark_note = "当前仅解析到带水印视频地址。"
        else:
            watermark_note = ""
        if should_zip:
            final_path = ensure_unique_path(output_dir / f"{basename}.zip")
            with ZipFile(final_path, "w", compression=ZIP_DEFLATED) as zf:
                zf.write(video_path, arcname=video_path.name)
                if cover_path:
                    zf.write(cover_path, arcname=cover_path.name)
                if text_path:
                    zf.write(text_path, arcname=text_path.name)
            note = (
                "当前基础版已支持抖音视频主文件下载，并可按需打包封面与文案。"
                if not options.remove_watermark
                else "当前已按去水印选项改用经验证可用的抖音 play 主文件地址下载，并可按需打包封面与文案。"
            )
        else:
            final_path = ensure_unique_path(output_dir / video_path.name)
            final_path.write_bytes(video_path.read_bytes())
            note = (
                "当前基础版直接输出抖音视频主文件。"
                if not options.remove_watermark
                else "当前已按去水印选项改用经验证可用的抖音 play 主文件地址直接输出视频主文件。"
            )

        if watermark_note:
            note = f"{note} {watermark_note}".strip()

        return DownloadResponseData(
            filename=final_path.name,
            download_url=build_download_url(final_path.name),
            size=final_path.stat().st_size if final_path.exists() else None,
            note=note,
        )

    async def _download_image_aweme(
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
            note = "当前基础版直接输出单张抖音图片。"
        else:
            final_path = ensure_unique_path(output_dir / f"{basename}.zip")
            with ZipFile(final_path, "w", compression=ZIP_DEFLATED) as zf:
                for image_path in downloaded_images:
                    zf.write(image_path, arcname=image_path.name)
                if cover_path:
                    zf.write(cover_path, arcname=cover_path.name)
                if text_path:
                    zf.write(text_path, arcname=text_path.name)
            note = "当前基础版已支持抖音图文 ZIP 打包下载，并可附带文案。"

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
        return videos[0]

    @classmethod
    def _extract_render_data(cls, html: str):
        match = RENDER_DATA_RE.search(html)
        if not match:
            return None

        raw = unescape(match.group(1)).strip()
        if not raw:
            return None

        decoded = raw
        for _ in range(2):
            if decoded.startswith("%7B") or "%22" in decoded:
                decoded = unquote(decoded)
            else:
                break

        try:
            return json.loads(decoded)
        except json.JSONDecodeError:
            return None

    @classmethod
    def _extract_router_data(cls, html: str):
        match = ROUTER_DATA_RE.search(html)
        if not match:
            return None

        raw = unescape(match.group(1)).strip()
        if not raw:
            return None

        try:
            return json.loads(raw)
        except json.JSONDecodeError:
            return None

    @classmethod
    def _extract_aweme_payload(cls, payload):
        if isinstance(payload, str):
            stripped = payload.strip()
            if stripped.startswith("{") or stripped.startswith("["):
                try:
                    return cls._extract_aweme_payload(json.loads(stripped))
                except json.JSONDecodeError:
                    return None
            return None

        if isinstance(payload, dict):
            for key in ("aweme", "awemeDetail", "aweme_detail", "detail", "post"):
                candidate = payload.get(key)
                if cls._looks_like_aweme(candidate):
                    return candidate

            if cls._looks_like_aweme(payload):
                return payload

            for value in payload.values():
                found = cls._extract_aweme_payload(value)
                if found:
                    return found

        if isinstance(payload, list):
            for value in payload:
                found = cls._extract_aweme_payload(value)
                if found:
                    return found

        return None

    @staticmethod
    def _looks_like_aweme(candidate) -> bool:
        if not isinstance(candidate, dict):
            return False
        has_content = any(key in candidate for key in ("desc", "description", "awemeType", "aweme_type"))
        has_media = any(key in candidate for key in ("video", "images", "imageInfos", "image_info"))
        return has_content and has_media

    def _extract_video_resources(self, aweme: dict) -> list[ResourceItem]:
        video = aweme.get("video")
        if not isinstance(video, dict):
            return []

        resources: list[ResourceItem] = []
        seen_urls: set[str] = set()

        bitrates = video.get("bitRate") or video.get("bit_rate") or []
        if isinstance(bitrates, list):
            for index, item in enumerate(bitrates, start=1):
                if not isinstance(item, dict):
                    continue
                url = self._extract_media_url(item)
                if not url or url in seen_urls:
                    continue
                seen_urls.add(url)
                width = self._as_int(item.get("width")) or self._as_int(video.get("width"))
                height = self._as_int(item.get("height")) or self._as_int(video.get("height"))
                quality_label = self._extract_quality_label(item) or self._extract_quality_label_from_url(url)
                resources.append(
                    ResourceItem(
                        id=f"video-{index}",
                        type=ResourceType.VIDEO,
                        url=url,
                        quality_label=self._format_quality_label(quality_label, width, height),
                        width=width,
                        height=height,
                        watermark=self._is_watermarked_video_url(url),
                    )
                )

        if not resources:
            url = self._extract_media_url(video)
            if not url:
                return []
            width = self._as_int(video.get("width"))
            height = self._as_int(video.get("height"))
            quality_label = self._extract_quality_label(video) or self._extract_quality_label_from_url(url)
            resources = [
                ResourceItem(
                    id="video-1",
                    type=ResourceType.VIDEO,
                    url=url,
                    quality_label=self._format_quality_label(quality_label, width, height),
                    width=width,
                    height=height,
                    watermark=self._is_watermarked_video_url(url),
                )
            ]

        return sorted(resources, key=self._video_sort_key, reverse=True)

    def _extract_image_resources(self, aweme: dict) -> list[ResourceItem]:
        entries: list[dict] = []
        for key in ("images", "imageInfos", "image_info"):
            value = aweme.get(key)
            if isinstance(value, list):
                entries.extend(item for item in value if isinstance(item, dict))

        resources: list[ResourceItem] = []
        seen_urls: set[str] = set()
        for entry in entries:
            url = self._extract_image_url(entry)
            if not url or url in seen_urls:
                continue
            seen_urls.add(url)
            resources.append(
                ResourceItem(
                    id=f"image-{len(resources) + 1}",
                    type=ResourceType.IMAGE,
                    url=url,
                    width=self._as_int(entry.get("width")),
                    height=self._as_int(entry.get("height")),
                )
            )
        return resources

    def _extract_cover_url(self, aweme: dict, resources: list[ResourceItem], html: str) -> str | None:
        video = aweme.get("video")
        if isinstance(video, dict):
            for key in ("cover", "originCover", "dynamicCover", "cover_original"):
                cover = video.get(key)
                url = self._extract_image_url(cover) if isinstance(cover, dict) else None
                if url:
                    return url

        for key in ("images", "imageInfos", "image_info"):
            value = aweme.get(key)
            if isinstance(value, list) and value:
                url = self._extract_image_url(value[0])
                if url:
                    return url

        for resource in resources:
            if resource.type in {ResourceType.IMAGE, ResourceType.COVER}:
                return resource.url
        return self._extract_meta(OG_IMAGE_RE, html)

    @staticmethod
    def _extract_author(aweme: dict) -> str | None:
        author = aweme.get("author")
        if isinstance(author, dict):
            for key in ("nickname", "name", "authorName"):
                value = author.get(key)
                if isinstance(value, str) and value.strip():
                    return value.strip()
        return None

    @classmethod
    def _extract_publish_time(cls, aweme: dict) -> datetime | None:
        for key in ("createTime", "create_time"):
            value = aweme.get(key)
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
            return DouyinAdapter._normalize_timestamp(int(value))
        return None

    def _extract_media_url(self, payload: dict) -> str | None:
        for key in (
            "playAddr",
            "play_addr",
            "downloadAddr",
            "download_addr",
            "playApi",
            "play_api",
            "url",
        ):
            value = payload.get(key)
            if isinstance(value, str) and value.startswith("http") and self._looks_like_video_url(value):
                return value
            if isinstance(value, dict):
                url = self._extract_url_from_container(value, video_only=True)
                if url:
                    return url
            if isinstance(value, list):
                for item in value:
                    if isinstance(item, str) and item.startswith("http") and self._looks_like_video_url(item):
                        return item
                    if isinstance(item, dict):
                        url = self._extract_url_from_container(item, video_only=True)
                        if url:
                            return url
        return None

    def _extract_image_url(self, payload) -> str | None:
        if not isinstance(payload, dict):
            return None
        for key in (
            "url",
            "urlDefault",
            "originUrl",
            "downloadUrl",
            "download_url",
            "displayImage",
        ):
            value = payload.get(key)
            if isinstance(value, str) and value.startswith("http"):
                return value
            if isinstance(value, dict):
                url = self._extract_url_from_container(value, video_only=False)
                if url:
                    return url
        return self._extract_url_from_container(payload, video_only=False)

    def _extract_url_from_container(self, payload: dict, *, video_only: bool) -> str | None:
        for key in ("urlList", "url_list", "originUrlList", "downloadUrlList", "src"):
            value = payload.get(key)
            if isinstance(value, list):
                for item in value:
                    if isinstance(item, str) and item.startswith("http"):
                        if not video_only or self._looks_like_video_url(item):
                            return item
            elif isinstance(value, str) and value.startswith("http"):
                if not video_only or self._looks_like_video_url(value):
                    return value
        return None

    def _extract_quality_label(self, payload: dict) -> str | None:
        for key in ("gearName", "qualityDesc", "qualityLabel", "definition", "label"):
            value = payload.get(key)
            if isinstance(value, str) and value.strip():
                return value.strip()
        height = self._as_int(payload.get("height"))
        if height and height in COMMON_PROGRESSIVE_HEIGHTS:
            return f"{height}p"
        bit_rate = self._as_int(payload.get("bitRate") or payload.get("bit_rate"))
        if bit_rate:
            return f"{bit_rate // 1000}k"
        return None

    @staticmethod
    def _extract_quality_label_from_url(url: str | None) -> str | None:
        if not isinstance(url, str) or not url:
            return None

        query = parse_qs(urlsplit(url).query)
        for key in ("ratio", "quality", "definition", "label"):
            values = query.get(key)
            if not values:
                continue
            value = values[0].strip()
            if not value:
                continue
            normalized = value.replace("_", "-")
            if normalized.lower() in {"auto", "adapt"}:
                return None
            return normalized
        return None

    @staticmethod
    def _format_quality_label(label: str | None, width: int | None, height: int | None) -> str | None:
        return format_video_quality_label(label, width, height)

    @staticmethod
    def _is_watermarked_video_url(url: str | None) -> bool:
        return bool(url and "playwm" in url)

    @classmethod
    def _derive_no_watermark_url(cls, url: str | None) -> str | None:
        if not url or not cls._is_watermarked_video_url(url):
            return None
        parsed = urlsplit(url)
        if "/playwm/" not in parsed.path:
            return None
        return urlunsplit(
            (
                parsed.scheme,
                parsed.netloc,
                parsed.path.replace("/playwm/", "/play/", 1),
                parsed.query,
                parsed.fragment,
            )
        )

    @staticmethod
    def _video_sort_key(item: ResourceItem) -> tuple[int, int, int, str]:
        width = item.width or 0
        height = item.height or 0
        watermark_preference = 0 if item.watermark else 1
        return (width * height, max(width, height), watermark_preference, item.quality_label or "")

    def _guess_suffix(self, url: str, default: str) -> str:
        suffix = Path(urlsplit(url).path).suffix.lower()
        return suffix or default

    @staticmethod
    def _looks_like_video_url(url: str) -> bool:
        suffix = Path(urlsplit(url).path).suffix.lower()
        if suffix in VIDEO_SUFFIXES:
            return True
        return suffix not in IMAGE_SUFFIXES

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
