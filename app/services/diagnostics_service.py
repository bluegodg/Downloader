from __future__ import annotations

from collections import deque
from datetime import datetime
from pathlib import Path

from app.config import (
    APP_LOG_FILE,
    APP_NAME,
    DIAGNOSTICS_RECENT_LOG_LINES,
    OUTPUT_DIR,
    SUPPORTED_PLATFORMS,
    TEMP_DIR,
    TEMP_RETENTION_SECONDS,
)
from app.services.file_service import file_service
from app.utils.url import build_download_url


class DiagnosticsService:
    def build_snapshot(self) -> dict:
        return {
            'app_name': APP_NAME,
            'generated_at_text': datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
            'supported_platforms': ' / '.join(SUPPORTED_PLATFORMS),
            'temp_retention_text': self._format_duration(TEMP_RETENTION_SECONDS),
            'sections': [
                self._build_directory_section('输出目录', OUTPUT_DIR, empty_text='当前还没有下载产物。'),
                self._build_directory_section('临时目录', TEMP_DIR, empty_text='当前没有残留临时文件。'),
                self._build_log_section(APP_LOG_FILE),
            ],
            'recent_outputs': [
                {
                    'filename': item.filename,
                    'download_url': build_download_url(item.relative_path),
                    'size_text': self._format_file_size(item.size),
                    'modified_at_text': item.modified_at.strftime('%Y-%m-%d %H:%M:%S'),
                }
                for item in file_service.list_output_files(limit=10)
            ],
        }

    def _build_directory_section(self, title: str, path: Path, *, empty_text: str) -> dict:
        summary = self._summarize_directory(path)
        return {
            'title': title,
            'path': str(path),
            'exists': path.exists(),
            'meta': [
                f"文件数：{summary['file_count']}",
                f"总大小：{self._format_file_size(summary['total_size'])}",
                f"最近修改：{summary['latest_modified_at_text']}",
            ],
            'items': summary['items'],
            'empty_text': empty_text,
        }

    def _build_log_section(self, path: Path) -> dict:
        lines = self._tail_lines(path, limit=DIAGNOSTICS_RECENT_LOG_LINES)
        size = path.stat().st_size if path.exists() else 0
        return {
            'title': '应用日志',
            'path': str(path),
            'exists': path.exists(),
            'meta': [
                f"日志行数：{len(lines)}（最近 {DIAGNOSTICS_RECENT_LOG_LINES} 行）",
                f"文件大小：{self._format_file_size(size)}",
            ],
            'items': lines,
            'empty_text': '当前还没有日志记录。',
            'is_log': True,
        }

    def _summarize_directory(self, path: Path) -> dict:
        if not path.exists():
            return {
                'file_count': 0,
                'total_size': 0,
                'latest_modified_at_text': '暂无',
                'items': [],
            }

        files = [item for item in path.rglob('*') if item.is_file()]
        files.sort(key=lambda item: item.stat().st_mtime, reverse=True)
        total_size = sum(item.stat().st_size for item in files)
        latest_modified_at_text = '暂无'
        if files:
            latest_modified_at_text = datetime.fromtimestamp(files[0].stat().st_mtime).strftime('%Y-%m-%d %H:%M:%S')

        items = [
            f"{item.relative_to(path).as_posix()} · {self._format_file_size(item.stat().st_size)}"
            for item in files[:10]
        ]
        return {
            'file_count': len(files),
            'total_size': total_size,
            'latest_modified_at_text': latest_modified_at_text,
            'items': items,
        }

    def _tail_lines(self, path: Path, *, limit: int) -> list[str]:
        if limit <= 0 or not path.exists():
            return []
        with path.open('r', encoding='utf-8', errors='replace') as fh:
            return [line.rstrip() for line in deque(fh, maxlen=limit)]

    def _format_file_size(self, size: int) -> str:
        if size < 1024:
            return f'{size} B'
        units = ['KB', 'MB', 'GB']
        value = size / 1024
        unit_index = 0
        while value >= 1024 and unit_index < len(units) - 1:
            value /= 1024
            unit_index += 1
        precision = 1 if value >= 10 or unit_index == 0 else 2
        return f'{value:.{precision}f} {units[unit_index]}'

    def _format_duration(self, seconds: int) -> str:
        hours, remainder = divmod(seconds, 3600)
        minutes, _ = divmod(remainder, 60)
        if hours and minutes:
            return f'{hours} 小时 {minutes} 分钟'
        if hours:
            return f'{hours} 小时'
        if minutes:
            return f'{minutes} 分钟'
        return f'{seconds} 秒'


diagnostics_service = DiagnosticsService()
