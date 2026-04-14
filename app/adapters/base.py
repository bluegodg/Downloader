from abc import ABC, abstractmethod

from app.schemas.common import ParseResult
from app.schemas.download import DownloadRequest


class BaseAdapter(ABC):
    platform: str

    @abstractmethod
    def can_handle(self, url: str) -> bool:
        raise NotImplementedError

    @abstractmethod
    async def parse(self, url: str) -> ParseResult:
        raise NotImplementedError

    @abstractmethod
    async def download(self, parse_result: ParseResult, options: DownloadRequest):
        raise NotImplementedError
