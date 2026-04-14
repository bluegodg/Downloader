import httpx

from app.config import DEFAULT_USER_AGENT, REQUEST_TIMEOUT


def make_async_client(**kwargs) -> httpx.AsyncClient:
    headers = kwargs.pop('headers', {}) or {}
    headers.setdefault('user-agent', DEFAULT_USER_AGENT)
    return httpx.AsyncClient(
        timeout=kwargs.pop('timeout', REQUEST_TIMEOUT),
        follow_redirects=kwargs.pop('follow_redirects', True),
        headers=headers,
        **kwargs,
    )
