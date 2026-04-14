import re
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit, quote

from app.utils.errors import InvalidInputError, InvalidUrlError, UnsupportedPlatformError
from app.utils.http import make_async_client

URL_RE = re.compile(r"https?://[^\s<>\"'\u3000]+")
TRAILING_PUNCT = ".,!?:;)]}，。！？、】）》”’'\""
TRACKING_PREFIXES = ("utm_",)
TRACKING_KEYS = {
    "spm",
    "share_from",
    "share_medium",
    "share_plat",
    "share_session_id",
    "share_source",
    "share_tag",
    "timestamp",
    "bbid",
    "ts",
}


def normalize_host(host: str) -> str:
    normalized = (host or "").strip().lower()
    if normalized.startswith("www."):
        return normalized[4:]
    return normalized


def extract_urls(text: str) -> list[str]:
    if not text or not text.strip():
        raise InvalidInputError("请输入分享链接或包含链接的分享文本。")
    matches = [m.group(0).rstrip(TRAILING_PUNCT) for m in URL_RE.finditer(text)]
    if matches:
        return matches
    candidate = text.strip().rstrip(TRAILING_PUNCT)
    if candidate.startswith("http://") or candidate.startswith("https://"):
        return [candidate]
    raise InvalidUrlError("未能从输入中提取到有效链接。")


def extract_first_url(text: str) -> str:
    return extract_urls(text)[0]


def normalize_url(url: str) -> str:
    parsed = urlsplit(url.strip())
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise InvalidUrlError("链接格式无效，仅支持 http/https 链接。")
    filtered_query = []
    for key, value in parse_qsl(parsed.query, keep_blank_values=True):
        if key in TRACKING_KEYS or any(key.startswith(prefix) for prefix in TRACKING_PREFIXES):
            continue
        filtered_query.append((key, value))
    return urlunsplit((parsed.scheme, parsed.netloc, parsed.path, urlencode(filtered_query), ""))


async def resolve_final_url(url: str) -> str:
    async with make_async_client() as client:
        response = await client.get(url)
        response.raise_for_status()
        return str(response.url)


def build_download_url(path: str) -> str:
    normalized = str(path or '').lstrip('/')
    return f"/downloads/{quote(normalized, safe='/')}"


def detect_platform(url: str) -> str:
    host = normalize_host(urlsplit(url).netloc)
    if "bilibili.com" in host or "b23.tv" in host:
        return "bilibili"
    if "douyin.com" in host or "iesdouyin.com" in host or "v.douyin.com" in host:
        return "douyin"
    if "xiaohongshu.com" in host or "xhslink.com" in host or "xhscdn.com" in host:
        return "xiaohongshu"
    raise UnsupportedPlatformError("当前仅支持抖音 / 小红书 / Bilibili 分享链接。")
