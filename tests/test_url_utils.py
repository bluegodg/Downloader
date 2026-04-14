import pytest

from app.utils.errors import UnsupportedPlatformError
from app.utils.url import build_download_url, detect_platform, extract_first_url, normalize_host, normalize_url


def test_extract_first_url_from_share_text():
    text = '复制这条信息，打开哔哩哔哩 https://www.bilibili.com/video/BV1xx411c7mD/?spm_id_from=333.999.0.0 观看视频'
    assert extract_first_url(text).startswith('https://www.bilibili.com/video/')


@pytest.mark.parametrize(
    ('url', 'platform'),
    [
        ('https://www.bilibili.com/video/BV1xx411c7mD', 'bilibili'),
        ('https://b23.tv/demo', 'bilibili'),
        ('https://www.b23.tv/demo', 'bilibili'),
        ('https://www.douyin.com/video/1234567890', 'douyin'),
        ('https://v.douyin.com/abcdEFG/', 'douyin'),
        ('https://www.xiaohongshu.com/explore/abc123', 'xiaohongshu'),
        ('https://xhslink.com/xyz987', 'xiaohongshu'),
        ('https://www.xhslink.com/xyz987', 'xiaohongshu'),
    ],
)
def test_detect_platform_supported_hosts(url, platform):
    assert detect_platform(url) == platform


def test_detect_platform_rejects_unsupported_host():
    with pytest.raises(UnsupportedPlatformError, match='当前仅支持'):
        detect_platform('https://example.com/post/123')


def test_normalize_host_strips_www_prefix():
    assert normalize_host('www.xhslink.com') == 'xhslink.com'
    assert normalize_host('b23.tv') == 'b23.tv'


def test_normalize_url_removes_tracking():
    out = normalize_url('https://www.bilibili.com/video/BV1xx411c7mD/?utm_source=foo&spm=abc&p=1')
    assert 'utm_source' not in out
    assert 'spm=' not in out
    assert 'p=1' in out


def test_build_download_url_encodes_reserved_characters():
    out = build_download_url('南大西洋_#标签?.mp4')
    assert out == '/downloads/%E5%8D%97%E5%A4%A7%E8%A5%BF%E6%B4%8B_%23%E6%A0%87%E7%AD%BE%3F.mp4'
