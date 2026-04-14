# Downloader

A Python + FastAPI web downloader MVP for parsing public share links from:

- 抖音
- 小红书
- Bilibili

Current status:
- Project skeleton initialized
- Home page implemented
- URL extraction / normalization / platform detection implemented
- Parse API implemented
- Bilibili parse/download MVP path implemented for public video pages
- 小红书 parse/download MVP path implemented for公开视频与图文笔记
- 抖音 parse/download MVP path implemented for公开视频与图文作品
- Local download history page implemented at `/history`
- Diagnostics page implemented at `/diagnostics`, showing recent outputs, temp directory state, and recent app logs
- Download form now supports file naming rules: 默认命名 / 仅标题 / 标题+平台+时间
- 图文下载现支持按图片逐张勾选，自定义只下载需要的图片
- 附带文案现在支持 TXT / Markdown 两种导出格式
- Home and history pages now include usage/compliance notes for公开链接、参数能力边界与版权/平台规则提醒
- Added `docs/manual-test-samples.md` and `scripts/validate_live_samples.py` to track/verify live manual samples for current parser coverage
- Download temp workspaces are now auto-cleaned after each task, with stale temp artifacts pruned before new downloads start
- Adapter loading now supports optional plugin discovery via `DOWNLOADER_ADAPTER_PLUGINS`; see `docs/adapter-plugins.md`
- Added `docs/v2-queue-concurrency-evaluation.md` to document the current V2 decision boundary: keep synchronous single-task downloads as the default, and only introduce task queues / bounded concurrency when deployment and latency conditions justify it
- Current video download output stays within MVP scope: it delivers the parsed main video file plus optional bundled cover/text, and does **not** do audio extraction or automatic muxing

## Quick Start

```bash
cd downloader
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --reload
```

Run tests:
```bash
pytest -q
```

Validate currently tracked live manual samples:
```bash
./.venv/bin/python scripts/validate_live_samples.py
```

Load extra adapter plugins (optional):
```bash
export DOWNLOADER_ADAPTER_PLUGINS="your_package.demo:DemoAdapter"
uvicorn app.main:app --reload
```

Open <http://127.0.0.1:8000>

## API

### POST /api/parse
```json
{
  "source": "https://www.bilibili.com/video/BV..."
}
```

### POST /api/download
Currently wired for the Bilibili / 抖音 / 小红书 MVP paths. It validates requested options, downloads the selected primary resource, and can optionally include cover/text in a ZIP package. When `include_text=true`, you can choose `text_format=txt` or `text_format=md`.

Boundary for current version:
- no audio extraction
- no automatic audio/video muxing
- 抖音仅在解析到 `playwm` 公开分享源时支持切换为去水印下载（改用 `play` 主文件地址）
- 小红书 / Bilibili 当前不提供去水印下载
