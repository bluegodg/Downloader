from datetime import datetime
from enum import Enum
from typing import Any, Literal

from pydantic import BaseModel, Field


class Platform(str, Enum):
    DOUYIN = 'douyin'
    XIAOHONGSHU = 'xiaohongshu'
    BILIBILI = 'bilibili'


class ContentType(str, Enum):
    VIDEO = 'video'
    IMAGE_POST = 'image_post'


class ResourceType(str, Enum):
    VIDEO = 'video'
    IMAGE = 'image'
    COVER = 'cover'
    TEXT = 'text'
    AUDIO = 'audio'


class ResourceItem(BaseModel):
    id: str
    type: ResourceType
    url: str
    quality_label: str | None = None
    width: int | None = None
    height: int | None = None
    watermark: bool | None = None
    size: int | None = None


class ParseResult(BaseModel):
    platform: Literal['douyin', 'xiaohongshu', 'bilibili']
    content_type: Literal['video', 'image_post']
    title: str
    author: str | None = None
    description: str | None = None
    cover_url: str | None = None
    publish_time: datetime | None = None
    resources: list[ResourceItem] = Field(default_factory=list)
    options: dict[str, Any] = Field(default_factory=dict)
