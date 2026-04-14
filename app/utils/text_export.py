from datetime import datetime
from pathlib import Path

from app.schemas.common import ParseResult
from app.schemas.download import TextFormat


def write_text_export(
    parse_result: ParseResult,
    *,
    include_text: bool,
    text_format: TextFormat,
    temp_dir: Path,
    basename: str,
) -> Path | None:
    if not include_text or not parse_result.description:
        return None

    normalized_format: TextFormat = 'md' if text_format == 'md' else 'txt'
    output_path = temp_dir / f"{basename}.{normalized_format}"
    output_path.write_text(_build_text_content(parse_result, normalized_format), encoding="utf-8")
    return output_path


def _build_text_content(parse_result: ParseResult, text_format: TextFormat) -> str:
    if text_format == 'md':
        return _build_markdown_content(parse_result)
    return parse_result.description or ''


def _build_markdown_content(parse_result: ParseResult) -> str:
    lines = [f"# {parse_result.title}", ""]

    meta_lines: list[str] = []
    if parse_result.platform:
        meta_lines.append(f"- 平台：{parse_result.platform}")
    if parse_result.content_type:
        meta_lines.append(f"- 类型：{parse_result.content_type}")
    if parse_result.author:
        meta_lines.append(f"- 作者：{parse_result.author}")
    if parse_result.publish_time:
        published_at = _format_publish_time(parse_result.publish_time)
        meta_lines.append(f"- 发布时间：{published_at}")

    if meta_lines:
        lines.extend(meta_lines)
        lines.append("")

    lines.append("## 文案")
    lines.append("")
    lines.append(parse_result.description or '')
    lines.append("")

    return "\n".join(lines).strip() + "\n"


def _format_publish_time(value: datetime) -> str:
    return value.strftime('%Y-%m-%d %H:%M:%S')
