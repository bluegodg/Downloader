from datetime import datetime
from pathlib import Path
import re

from app.schemas.download import NamingRule


_ILLEGAL = re.compile(r'[\/:*?"<>|]+')
_WS = re.compile(r'\s+')
MAX_FILENAME_BYTES = 120


def sanitize_filename(name: str, fallback: str = 'download', *, max_bytes: int = MAX_FILENAME_BYTES) -> str:
    value = _ILLEGAL.sub('_', name or '').strip(' ._')
    value = _WS.sub('_', value)
    if not value:
        value = fallback

    encoded = bytearray()
    for char in value:
        chunk = char.encode('utf-8')
        if encoded and len(encoded) + len(chunk) > max_bytes:
            break
        if not encoded and len(chunk) > max_bytes:
            continue
        encoded.extend(chunk)

    truncated = encoded.decode('utf-8', errors='ignore').strip(' ._')
    return truncated or fallback


def build_output_basename(
    platform: str,
    title: str | None = None,
    naming_rule: NamingRule = 'title_platform_time',
) -> str:
    stamp = datetime.now().strftime('%Y%m%d_%H%M%S')
    safe_title = sanitize_filename(title or '', fallback='')

    if naming_rule == 'default':
        return f'{platform}_{stamp}'
    if naming_rule == 'title':
        return safe_title or f'{platform}_{stamp}'
    if safe_title:
        return f'{safe_title}_{platform}_{stamp}'
    return f'{platform}_{stamp}'


def ensure_unique_path(path: Path) -> Path:
    if not path.exists():
        return path

    suffix = path.suffix
    base_name = path.stem if suffix else path.name
    counter = 1
    while True:
        candidate = path.with_name(f'{base_name}_{counter}{suffix}')
        if not candidate.exists():
            return candidate
        counter += 1
