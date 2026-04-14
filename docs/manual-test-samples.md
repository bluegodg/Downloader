# 手工测试样例集

## 目标

这份样例集服务于 `task.md` 的 T043（准备手工测试样例集），用于补齐**在线手工验证**，并与现有的单元测试 / 结构测试配合使用。

> 说明：社交平台公开内容链接天然会失效或跳转，因此这里把样例分成两类：
>
> 1. **已验证在线样例**：当前仍可直接拿来跑 `parse` / `download` 主链路。
> 2. **固定结构样例映射**：对应现有测试文件里的结构化场景，避免完全依赖线上链接稳定性。

## 已验证在线样例（2026-03-20）

目前已补到可直接复测的六条公开在线样例。

### Bilibili

- **视频**
  - URL: `https://www.bilibili.com/video/BV1HVNjzjEbs`
  - 期望平台：`bilibili`
  - 期望类型：`video`
  - 期望结果：可解析出标题、视频资源列表，并允许继续配置下载参数
  - 验证时间：2026-03-20
  - 验证方式：`app.services.parse_service.parse_source()` 实测通过

- **图文（专栏）**
  - URL: `https://www.bilibili.com/read/cv19044402`
  - 期望平台：`bilibili`
  - 期望类型：`image_post`
  - 期望结果：可解析出专栏标题、图片资源列表，并允许继续配置图文下载参数
  - 验证时间：2026-03-20
  - 验证方式：`app.services.parse_service.parse_source()` 实测通过

### 抖音

> 说明：桌面端 `www.douyin.com` 直链在当前环境下容易触发页面挑战，因此这里优先记录 **`www.iesdouyin.com/share/...` 移动分享页** 样例；本轮已为适配器补齐 `_ROUTER_DATA` 解析和 `_wafchallengeid` 挑战求解兼容，可稳定用于在线复测。

- **视频**
  - URL: `https://www.iesdouyin.com/share/video/7525082444551310602`
  - 期望平台：`douyin`
  - 期望类型：`video`
  - 期望结果：可解析出标题、视频资源列表，并允许继续配置下载参数
  - 验证时间：2026-03-20
  - 验证方式：补齐移动分享页 `_ROUTER_DATA` 解析后，用 `app.services.parse_service.parse_source()` 实测通过

- **图文**
  - URL: `https://www.iesdouyin.com/share/note/7144312918660746508`
  - 期望平台：`douyin`
  - 期望类型：`image_post`
  - 期望结果：可解析出图文标题、图片资源列表，并允许继续配置图文下载参数
  - 验证时间：2026-03-20
  - 验证方式：补齐移动分享页 `_ROUTER_DATA` 解析、`_wafchallengeid` 挑战求解，并将“图集 + 配套视频字段”的作品按图文优先识别后，用 `app.services.parse_service.parse_source()` 实测通过

### 小红书

- **视频**
  - URL: `https://www.xiaohongshu.com/explore/6413e212000000000800d70d`
  - 期望平台：`xiaohongshu`
  - 期望类型：`video`
  - 期望结果：可解析出标题、视频资源列表，并允许继续配置下载参数
  - 验证时间：2026-03-20
  - 验证方式：修复 `window.__INITIAL_STATE__` 中 `undefined` 字段兼容后，用 `app.services.parse_service.parse_source()` 实测通过

- **图文**
  - URL: `https://www.xiaohongshu.com/explore/63cd326a000000001e03fbbc`
  - 期望平台：`xiaohongshu`
  - 期望类型：`image_post`
  - 期望结果：可解析出标题、图片资源列表，并允许继续配置图文下载参数
  - 验证时间：2026-03-20
  - 验证方式：修复 `window.__INITIAL_STATE__` 中 `undefined` 字段兼容后，用 `app.services.parse_service.parse_source()` 实测通过

## 固定结构样例映射（已有测试覆盖）

这些不是线上手工 URL，而是当前仓库里已经存在的结构化测试场景，对应实现层支持范围：

### Bilibili

- 视频解析：`tests/test_bilibili_adapter.py::test_bilibili_adapter_parses_video_page`
- 专栏图文解析：`tests/test_bilibili_adapter.py::test_bilibili_adapter_parses_article_page`
- 视频下载：`tests/test_bilibili_adapter.py::test_bilibili_adapter_download_video_single_file`
- 图文下载：`tests/test_bilibili_adapter.py::test_bilibili_adapter_download_article_zip_with_cover_and_text`

### 抖音

- 视频解析：`tests/test_douyin_adapter.py::test_douyin_adapter_parse_video_aweme`
- 图文解析：`tests/test_douyin_adapter.py::test_douyin_adapter_parse_image_aweme`
- 移动分享页 / 视频挑战兼容：`tests/test_douyin_adapter.py::test_douyin_adapter_parse_video_via_mobile_share_router_data`
- 移动分享页 / 图文挑战兼容：`tests/test_douyin_adapter.py::test_douyin_adapter_parse_note_via_mobile_share_router_data`
- 视频下载：`tests/test_douyin_adapter.py::test_douyin_adapter_download_video_zip_with_cover_and_text`

### 小红书

- 视频解析：`tests/test_xiaohongshu_adapter.py::test_xiaohongshu_adapter_parses_video_note`
- 图文解析：`tests/test_xiaohongshu_adapter.py::test_xiaohongshu_adapter_parses_image_note`
- 图文下载：`tests/test_xiaohongshu_adapter.py::test_xiaohongshu_adapter_download_image_note_zip`

## 当前缺口

按 `task.md` 的 T043 验收标准，三平台在线公开样例已补齐：

- [x] Bilibili 视频至少 1 条
- [x] Bilibili 图文（专栏）至少 1 条
- [x] 抖音 视频至少 1 条
- [x] 抖音 图文至少 1 条
- [x] 小红书 视频至少 1 条
- [x] 小红书 图文至少 1 条

## 建议收集规则

为了让后续样例更耐用，建议新样例满足：

1. 使用**公开可访问**链接，不依赖登录态。
2. 尽量选择官方账号、品牌号或长期存在的内容。
3. 每次新增样例时，同步记录：
   - URL
   - 平台
   - 内容类型
   - 验证日期
   - 是否通过 parse
   - 是否通过 download
4. 若线上样例失效，不删除记录来源，改为标记“已失效”并补新样例。

## 快速验证

当前可以直接运行：

```bash
cd downloader
./.venv/bin/python scripts/validate_live_samples.py
```

脚本会读取 `samples/live_samples.json` 并依次验证在线样例是否仍能被当前实现正确解析。
