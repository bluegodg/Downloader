from app.adapters import get_adapters
from app.schemas.common import ResourceType
from app.schemas.download import DownloadRequest, DownloadResponseData
from app.services.parse_service import parse_service
from app.utils.errors import DownloadFailedError, PlatformFeatureNotImplementedError


class DownloadService:
    def __init__(self):
        self.adapters = get_adapters()

    async def execute(self, request: DownloadRequest) -> DownloadResponseData:
        parse_result = await parse_service.parse_source(request.source_url)
        request = request.model_copy(update={"platform": parse_result.platform, "content_type": parse_result.content_type})

        self._validate_request(parse_result, request)

        adapter = self._select_adapter(parse_result.platform)
        if not adapter:
            raise PlatformFeatureNotImplementedError(f"当前未找到 {parse_result.platform} 下载适配器。")

        return await adapter.download(parse_result, request)

    def _select_adapter(self, platform: str):
        for adapter in self.adapters:
            if adapter.platform == platform:
                return adapter
        return None

    def _validate_request(self, parse_result, request: DownloadRequest) -> None:
        parse_options = parse_result.options or {}

        if request.remove_watermark and not parse_options.get("can_remove_watermark", False):
            raise PlatformFeatureNotImplementedError("当前资源暂不支持去水印下载，请关闭该选项后重试。")

        supported_output_modes = [mode for mode in parse_options.get("supports_output_modes", ["single", "zip"]) if mode]
        allowed_output_modes = set(supported_output_modes or ["single", "zip"])
        if request.output_mode not in allowed_output_modes:
            supported_text = " / ".join(supported_output_modes or ["single", "zip"])
            raise DownloadFailedError(f"当前资源不支持所选输出模式，请改用：{supported_text}。")

        available_qualities = [q for q in parse_options.get("qualities", []) if q]
        if request.target_quality not in {"", "auto", *available_qualities}:
            raise DownloadFailedError("所选清晰度当前资源不可用，请重新选择。")

        supports_include_cover = parse_options.get("supports_include_cover", bool(parse_result.cover_url))
        if request.include_cover and not supports_include_cover:
            raise DownloadFailedError("当前内容不支持附带封面输出。")
        if request.include_cover and not parse_result.cover_url:
            raise DownloadFailedError("当前内容没有可用封面，无法附带封面输出。")

        supports_include_text = parse_options.get("supports_include_text", bool(parse_result.description))
        if request.include_text and not supports_include_text:
            raise DownloadFailedError("当前内容不支持导出文案。")
        if request.include_text and not parse_result.description:
            raise DownloadFailedError("当前内容没有可导出的文案。")

        supported_text_formats = [fmt for fmt in parse_options.get("supported_text_formats", ["txt", "md"]) if fmt]
        allowed_text_formats = set(supported_text_formats or ["txt", "md"])
        if request.include_text and request.text_format not in allowed_text_formats:
            supported_text = " / ".join(supported_text_formats or ["txt", "md"])
            raise DownloadFailedError(f"当前内容不支持所选文案格式，请改用：{supported_text}。")

        selected_resource_ids = [resource_id for resource_id in request.selected_resource_ids if resource_id]
        if request.content_type != "image_post" and selected_resource_ids:
            raise DownloadFailedError("当前内容不是图文资源，暂不支持自定义图片选择。")
        if request.content_type == "image_post" and selected_resource_ids:
            available_image_ids = {
                item.id for item in parse_result.resources if item.type == ResourceType.IMAGE and item.id
            }
            if not available_image_ids:
                raise DownloadFailedError("当前内容没有可选图片资源。")
            invalid_ids = [resource_id for resource_id in selected_resource_ids if resource_id not in available_image_ids]
            if invalid_ids:
                raise DownloadFailedError("所选图片不存在或当前不可下载，请重新选择。")
download_service = DownloadService()
