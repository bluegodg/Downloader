import os
from pathlib import Path

import httpx
import pytest

from app.services.file_service import FileService


def test_cleanup_stale_temp_entries_removes_only_old_paths(tmp_path):
    service = FileService()
    temp_dir = tmp_path / "temp"

    stale_dir = temp_dir / "stale-dir"
    stale_dir.mkdir(parents=True, exist_ok=True)
    (stale_dir / "artifact.txt").write_text("old")

    stale_file = temp_dir / "stale-file.tmp"
    stale_file.parent.mkdir(parents=True, exist_ok=True)
    stale_file.write_text("old-file")

    fresh_dir = temp_dir / "fresh-dir"
    fresh_dir.mkdir(parents=True, exist_ok=True)
    (fresh_dir / "artifact.txt").write_text("fresh")

    now = 1_700_000_000
    old_timestamp = now - 7_200
    fresh_timestamp = now - 60

    for path in (stale_dir, stale_dir / "artifact.txt", stale_file):
        os.utime(path, (old_timestamp, old_timestamp))

    for path in (fresh_dir, fresh_dir / "artifact.txt"):
        os.utime(path, (fresh_timestamp, fresh_timestamp))

    removed = service.cleanup_stale_temp_entries(max_age_seconds=3_600, now=now, base=temp_dir)

    assert stale_dir in removed
    assert stale_file in removed
    assert not stale_dir.exists()
    assert not stale_file.exists()
    assert fresh_dir.exists()


def test_managed_temp_dir_cleans_workspace_even_after_exception(tmp_path, monkeypatch):
    service = FileService()
    monkeypatch.setattr(service, "temp_dir", lambda: tmp_path / "temp")

    workspace_path: Path | None = None

    try:
        with service.managed_temp_dir("demo-workspace") as workspace:
            workspace_path = workspace
            (workspace / "artifact.txt").write_text("payload")
            raise RuntimeError("boom")
    except RuntimeError:
        pass

    assert workspace_path is not None
    assert not workspace_path.exists()


@pytest.mark.asyncio
async def test_download_file_retries_after_timeout(tmp_path, monkeypatch):
    service = FileService()
    calls = []

    class FakeResponse:
        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return False

        def raise_for_status(self):
            return None

        async def aiter_bytes(self):
            yield b"payload"

    class FakeClient:
        def __init__(self, call_index: int):
            self.call_index = call_index

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return False

        def stream(self, method: str, url: str):
            calls.append((self.call_index, method, url))
            if self.call_index == 0:
                raise httpx.ConnectTimeout("timeout")
            return FakeResponse()

    state = {"index": 0}

    def fake_make_async_client(**kwargs):
        client = FakeClient(state["index"])
        state["index"] += 1
        return client

    monkeypatch.setattr("app.services.file_service.make_async_client", fake_make_async_client)

    destination = tmp_path / "download.bin"
    output = await service.download_file("https://example.com/file.bin", destination)

    assert output == destination
    assert destination.read_bytes() == b"payload"
    assert calls == [
        (0, "GET", "https://example.com/file.bin"),
        (1, "GET", "https://example.com/file.bin"),
    ]
