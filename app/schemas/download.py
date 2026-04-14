from typing import Literal

from pydantic import BaseModel, Field


NamingRule = Literal['default', 'title', 'title_platform_time']
OutputMode = Literal['single', 'zip']
TextFormat = Literal['txt', 'md']


class DownloadRequest(BaseModel):
    source_url: str
    platform: str
    content_type: str
    remove_watermark: bool = False
    target_quality: str = 'auto'
    include_cover: bool = False
    include_text: bool = False
    text_format: TextFormat = 'txt'
    output_mode: OutputMode = 'single'
    naming_rule: NamingRule = 'title_platform_time'
    selected_resource_ids: list[str] = Field(default_factory=list)


class DownloadResponseData(BaseModel):
    filename: str
    download_url: str
    size: int | None = None
    note: str | None = None


class DownloadResponse(BaseModel):
    success: bool = True
    data: DownloadResponseData
