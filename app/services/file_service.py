import asyncio
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
import shutil
import time

import httpx

from app.config import OUTPUT_DIR, TEMP_DIR, TEMP_RETENTION_SECONDS
from app.utils.http import make_async_client
from app.utils.logging import get_logger
from app.utils.naming import ensure_unique_path

logger = get_logger(__name__)


@dataclass(frozen=True)
class OutputFileEntry:
    filename: str
    relative_path: str
    size: int
    modified_at: datetime


class FileService:
    async def download_file(self, url: str, destination: Path, *, retries: int = 2) -> Path:
        destination.parent.mkdir(parents=True, exist_ok=True)

        last_error: Exception | None = None
        for attempt in range(retries + 1):
            try:
                async with make_async_client() as client:
                    async with client.stream('GET', url) as response:
                        response.raise_for_status()
                        with destination.open('wb') as fh:
                            async for chunk in response.aiter_bytes():
                                fh.write(chunk)
                return destination
            except (httpx.TimeoutException, httpx.TransportError) as exc:
                last_error = exc
                destination.unlink(missing_ok=True)
                if attempt >= retries:
                    raise
                logger.warning(
                    'download retry attempt=%s/%s url=%s error=%s',
                    attempt + 1,
                    retries + 1,
                    url,
                    type(exc).__name__,
                )
                await asyncio.sleep(0.5 * (attempt + 1))

        if last_error:
            raise last_error
        return destination

    def temp_dir(self) -> Path:
        TEMP_DIR.mkdir(parents=True, exist_ok=True)
        return TEMP_DIR

    def output_dir(self) -> Path:
        OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
        return OUTPUT_DIR

    def create_temp_workspace(self, basename: str) -> Path:
        base = self.temp_dir()
        base.mkdir(parents=True, exist_ok=True)
        self.cleanup_stale_temp_entries(base=base)
        workspace = ensure_unique_path(base / basename)
        workspace.mkdir(parents=True, exist_ok=True)
        return workspace

    @contextmanager
    def managed_temp_dir(self, basename: str):
        workspace = self.create_temp_workspace(basename)
        try:
            yield workspace
        finally:
            self.remove_path(workspace)

    def cleanup_stale_temp_entries(
        self,
        max_age_seconds: int = TEMP_RETENTION_SECONDS,
        *,
        now: float | None = None,
        base: Path | None = None,
    ) -> list[Path]:
        if max_age_seconds <= 0:
            return []

        temp_base = base or self.temp_dir()
        temp_base.mkdir(parents=True, exist_ok=True)
        cutoff = (time.time() if now is None else now) - max_age_seconds

        removed: list[Path] = []
        for path in temp_base.iterdir():
            try:
                modified_at = path.stat().st_mtime
            except FileNotFoundError:
                continue
            if modified_at >= cutoff:
                continue
            self.remove_path(path)
            removed.append(path)
        if removed:
            logger.info('temp cleanup removed=%s base=%s', len(removed), temp_base)
        return removed

    def remove_path(self, path: Path) -> None:
        if not path.exists():
            return
        if path.is_dir():
            shutil.rmtree(path, ignore_errors=True)
            return
        path.unlink(missing_ok=True)

    def list_output_files(self, limit: int = 50) -> list[OutputFileEntry]:
        base = self.output_dir()
        items: list[OutputFileEntry] = []
        for path in base.rglob('*'):
            if not path.is_file():
                continue
            stat = path.stat()
            items.append(
                OutputFileEntry(
                    filename=path.name,
                    relative_path=path.relative_to(base).as_posix(),
                    size=stat.st_size,
                    modified_at=datetime.fromtimestamp(stat.st_mtime),
                )
            )
        items.sort(key=lambda item: item.modified_at, reverse=True)
        return items[:limit]


file_service = FileService()
