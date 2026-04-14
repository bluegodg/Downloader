import re
from app.schemas.common import ResourceItem, ResourceType

COMMON_PROGRESSIVE_HEIGHTS = {240, 360, 480, 540, 576, 720, 1080, 1440, 2160, 4320}
SEMANTIC_QUALITY_RANKS = {
    "original": 10_000,
    "source": 10_000,
    "origin": 10_000,
    "raw": 10_000,
    "uhd": 2160,
    "4k": 2160,
    "2k": 1440,
    "qhd": 1440,
    "fhd": 1080,
    "fullhd": 1080,
    "hd": 720,
    "sd": 480,
    "ld": 360,
}
QUALITY_NUMBER_RE = re.compile(r"(\d{3,4})\s*p", re.I)
RESOLUTION_RE = re.compile(r"(\d{2,5})\s*[x×]\s*(\d{2,5})", re.I)


def format_video_quality_label(raw_label: str | None, width: int | None, height: int | None) -> str | None:
    label = raw_label.strip() if isinstance(raw_label, str) and raw_label.strip() else None
    resolution = _format_resolution(width, height)

    if label:
        numeric_match = QUALITY_NUMBER_RE.search(label)
        if numeric_match and int(numeric_match.group(1)) not in COMMON_PROGRESSIVE_HEIGHTS and resolution:
            return resolution
        if resolution and resolution not in label:
            return f"{label} · {resolution}"
        return label

    if resolution:
        progressive = _progressive_label(width, height)
        if progressive:
            return f"{progressive} · {resolution}"
        return resolution
    return None


def sort_video_resources(resources: list[ResourceItem]) -> list[ResourceItem]:
    video_resources = [item for item in resources if item.type == ResourceType.VIDEO]
    other_resources = [item for item in resources if item.type != ResourceType.VIDEO]
    video_resources.sort(key=_video_resource_sort_key, reverse=True)
    return [*video_resources, *other_resources]


def unique_quality_labels(resources: list[ResourceItem]) -> list[str]:
    labels: list[str] = []
    seen: set[str] = set()
    for item in resources:
        if item.type != ResourceType.VIDEO or not item.quality_label or item.quality_label in seen:
            continue
        seen.add(item.quality_label)
        labels.append(item.quality_label)
    return labels


def _video_resource_sort_key(item: ResourceItem) -> tuple[int, int, int, str]:
    width = item.width or 0
    height = item.height or 0
    area = width * height
    label_rank = _quality_label_rank(item.quality_label)
    watermark_preference = 0 if item.watermark else 1
    return (area, label_rank, watermark_preference, item.quality_label or "")


def _quality_label_rank(label: str | None) -> int:
    if not label:
        return 0
    match = QUALITY_NUMBER_RE.search(label)
    if match:
        return int(match.group(1))

    resolution_match = RESOLUTION_RE.search(label)
    if resolution_match:
        width = int(resolution_match.group(1))
        height = int(resolution_match.group(2))
        return max(width, height)

    normalized = label.lower().replace(" ", "")
    return SEMANTIC_QUALITY_RANKS.get(normalized, 0)


def _progressive_label(width: int | None, height: int | None) -> str | None:
    if not width or not height:
        return None
    short_edge = min(width, height)
    if short_edge in COMMON_PROGRESSIVE_HEIGHTS:
        return f"{short_edge}p"
    return None


def _format_resolution(width: int | None, height: int | None) -> str | None:
    if not width or not height:
        return None
    return f"{width}×{height}"
