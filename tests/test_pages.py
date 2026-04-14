import os

from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def test_homepage_returns_html_shell():
    response = client.get("/")

    assert response.status_code == 200
    assert "text/html" in response.headers["content-type"]
    body = response.text
    assert "Downloader" in body
    assert "分享链接 / 分享文本" in body
    assert "解析结果" in body
    assert "下载参数" in body
    assert "文件命名" in body
    assert "文案格式" in body
    assert "图片选择" in body
    assert "全选 / 反选" in body
    assert "暂无下载结果" in body
    assert "使用说明与边界" in body
    assert "仅处理用户主动提供的公开分享链接" in body
    assert 'href="/history"' in body
    assert 'href="/diagnostics"' in body


def test_health_endpoint_returns_ok():
    response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_history_page_lists_recent_outputs(tmp_path, monkeypatch):
    output_dir = tmp_path / "output"
    nested_dir = output_dir / "nested"
    nested_dir.mkdir(parents=True, exist_ok=True)
    older = output_dir / "older.zip"
    newer = nested_dir / "newer.mp4"
    older.write_text("old", encoding="utf-8")
    newer.write_text("new-data", encoding="utf-8")
    os.utime(older, (1_700_000_000, 1_700_000_000))
    os.utime(newer, (1_700_000_100, 1_700_000_100))
    monkeypatch.setattr("app.services.file_service.OUTPUT_DIR", output_dir)

    response = client.get("/history")

    assert response.status_code == 200
    body = response.text
    assert "下载历史" in body
    assert "newer.mp4" in body
    assert "older.zip" in body
    assert "历史记录只展示本地输出目录中的文件" in body
    assert body.index("newer.mp4") < body.index("older.zip")
    assert 'href="/downloads/nested/newer.mp4"' in body
    assert "8 B" in body


def test_history_page_shows_empty_state(tmp_path, monkeypatch):
    output_dir = tmp_path / "output"
    output_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr("app.services.file_service.OUTPUT_DIR", output_dir)

    response = client.get("/history")

    assert response.status_code == 200
    assert "暂无下载历史" in response.text


def test_diagnostics_page_renders_snapshot(monkeypatch):
    monkeypatch.setattr(
        "app.routers.pages.diagnostics_service",
        type(
            "StubDiagnosticsService",
            (),
            {
                "build_snapshot": lambda self: {
                    "app_name": "Downloader",
                    "generated_at_text": "2026-03-20 14:10:00",
                    "supported_platforms": "douyin / xiaohongshu / bilibili",
                    "temp_retention_text": "6 小时",
                    "sections": [
                        {
                            "title": "应用日志",
                            "path": "/tmp/app.log",
                            "meta": ["日志行数：2（最近 80 行）", "文件大小：128 B"],
                            "items": ["line-a", "line-b"],
                            "empty_text": "当前还没有日志记录。",
                            "is_log": True,
                        }
                    ],
                    "recent_outputs": [
                        {
                            "filename": "demo.zip",
                            "download_url": "/downloads/demo.zip",
                            "size_text": "12 KB",
                            "modified_at_text": "2026-03-20 14:00:00",
                        }
                    ],
                }
            },
        )(),
    )

    response = client.get("/diagnostics")

    assert response.status_code == 200
    body = response.text
    assert "诊断面板" in body
    assert "应用日志" in body
    assert "line-a" in body
    assert "demo.zip" in body
    assert 'href="/history"' in body


def test_download_route_serves_existing_output_file(tmp_path, monkeypatch):
    output_dir = tmp_path / "output"
    output_dir.mkdir(parents=True, exist_ok=True)
    file_path = output_dir / "demo.txt"
    file_path.write_text("hello downloader", encoding="utf-8")
    monkeypatch.setattr("app.routers.pages.OUTPUT_DIR", output_dir)

    response = client.get("/downloads/demo.txt")

    assert response.status_code == 200
    assert response.headers["content-disposition"].startswith('attachment; filename="demo.txt"')
    assert response.text == "hello downloader"


def test_download_route_rejects_missing_file(tmp_path, monkeypatch):
    output_dir = tmp_path / "output"
    output_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr("app.routers.pages.OUTPUT_DIR", output_dir)

    response = client.get("/downloads/missing.txt")

    assert response.status_code == 404
    assert response.json() == {"detail": "file not found"}


def test_download_route_supports_urlencoded_filename(tmp_path, monkeypatch):
    output_dir = tmp_path / "output"
    output_dir.mkdir(parents=True, exist_ok=True)
    file_path = output_dir / "demo_#标签?.txt"
    file_path.write_text("encoded ok", encoding="utf-8")
    monkeypatch.setattr("app.routers.pages.OUTPUT_DIR", output_dir)

    response = client.get("/downloads/demo_%23%E6%A0%87%E7%AD%BE%3F.txt")

    assert response.status_code == 200
    assert response.text == "encoded ok"


def test_download_route_blocks_path_traversal(tmp_path, monkeypatch):
    output_dir = tmp_path / "output"
    output_dir.mkdir(parents=True, exist_ok=True)
    outside_file = tmp_path / "secret.txt"
    outside_file.write_text("should stay private", encoding="utf-8")
    monkeypatch.setattr("app.routers.pages.OUTPUT_DIR", output_dir)

    response = client.get("/downloads/../secret.txt")

    assert response.status_code == 404
