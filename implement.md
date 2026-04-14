# implement.md — Downloader 实现方案

## 1. 目标

基于 `PRD.md`，实现一个 Python Web 下载器 MVP，支持：

- 抖音 / 小红书 / Bilibili 分享链接解析
- 视频 / 图文内容展示
- 下载参数选择
- 内容下载与结果交付

本实现方案聚焦 **MVP 可落地**，优先做出一条可工作的主链路，而不是一次性堆满全部扩展能力。

---

## 2. 实现原则

### 2.1 先做闭环，再做增强
优先完成：

1. 链接输入
2. 平台识别
3. 内容解析
4. 参数展示
5. 下载交付

先把端到端流程跑通，再补：
- 更复杂的参数
- 更强的稳定性策略
- 下载历史
- 多任务和队列

### 2.2 平台适配器解耦
抖音 / 小红书 / Bilibili 的解析逻辑必须解耦，不允许把平台判断和抓取逻辑散落在 Web 层。

### 2.3 产品参数和底层抓取能力分离
前端看到的是统一参数模型，底层平台差异由适配器层消化。

### 2.4 先支持公开可访问内容
MVP 只处理用户提交的公开分享链接，不处理登录态、私密内容、权限绕过等场景。

---

## 3. 推荐技术栈

## 3.1 后端
- **Python 3.11+**
- **FastAPI**：提供 API 与页面服务
- **Uvicorn**：本地开发与运行
- **Pydantic v2**：请求/响应模型校验
- **httpx**：HTTP 请求
- **Jinja2**：服务端模板渲染（MVP 足够）

## 3.2 前端
MVP 推荐：
- **Jinja2 + 原生 HTML/CSS/JS**
- 如需更快出 UI，可配合：
  - Tailwind CSS（CDN 或本地构建）

原因：
- 交互复杂度尚可控
- 不必先上前后端分离
- 更利于快速把核心流程做通

## 3.3 文件处理
- Python 标准库 `pathlib` / `zipfile`
- 本地文件系统存储临时文件和导出结果

## 3.4 可选增强（不是 MVP 必需）
- `playwright`：用于部分需要浏览器环境的页面提取
- `celery` / `rq`：用于异步任务队列
- Redis：任务状态缓存

---

## 4. 总体架构

```text
Browser UI
   ↓
FastAPI Web Layer
   ↓
Parse / Download Service Layer
   ↓
Platform Adapter Layer
   ├─ DouyinAdapter
   ├─ XiaoHongShuAdapter
   └─ BilibiliAdapter
   ↓
Resource Resolver / Downloader
   ↓
Local Storage (temp / output)
```

### 4.1 分层说明

#### Web Layer
职责：
- 接收用户输入
- 渲染页面
- 提供 API
- 返回解析结果与下载结果

#### Service Layer
职责：
- 组织业务流程
- 做参数校验
- 统一调用各平台适配器
- 统一错误处理

#### Adapter Layer
职责：
- 平台识别
- 平台内容解析
- 输出统一内容模型

#### Downloader Layer
职责：
- 下载资源
- 根据选项筛选资源
- 打包导出

#### Storage Layer
职责：
- 临时目录管理
- 输出目录管理
- 文件命名与清理

---

## 5. 建议目录结构

```text
downloader/
├─ PRD.md
├─ implement.md
├─ task.md
├─ requirements.txt
├─ README.md
├─ app/
│  ├─ main.py                  # FastAPI 入口
│  ├─ config.py                # 配置项
│  ├─ schemas/
│  │  ├─ common.py             # 通用模型
│  │  ├─ parse.py              # 解析模型
│  │  └─ download.py           # 下载请求/响应模型
│  ├─ routers/
│  │  ├─ pages.py              # 页面路由
│  │  └─ api.py                # API 路由
│  ├─ services/
│  │  ├─ parse_service.py
│  │  ├─ download_service.py
│  │  └─ file_service.py
│  ├─ adapters/
│  │  ├─ base.py
│  │  ├─ douyin.py
│  │  ├─ xiaohongshu.py
│  │  └─ bilibili.py
│  ├─ utils/
│  │  ├─ url.py
│  │  ├─ naming.py
│  │  ├─ errors.py
│  │  └─ http.py
│  ├─ templates/
│  │  ├─ index.html
│  │  ├─ partials/
│  │  │  ├─ parse_result.html
│  │  │  └─ download_result.html
│  └─ static/
│     ├─ css/
│     └─ js/
├─ data/
│  ├─ temp/
│  └─ output/
└─ tests/
   ├─ test_url_utils.py
   ├─ test_parse_service.py
   ├─ test_download_service.py
   └─ adapters/
```

---

## 6. 页面与接口设计

## 6.1 页面

### `/`
首页，包含：
- 链接输入框
- 解析按钮
- 解析结果区域
- 参数表单区域
- 下载结果区域

---

## 6.2 API 设计（MVP）

### `POST /api/parse`
输入：
```json
{
  "source": "用户输入的链接或分享文本"
}
```

输出：
```json
{
  "success": true,
  "data": {
    "platform": "douyin",
    "content_type": "video",
    "title": "示例标题",
    "author": "示例作者",
    "description": "示例描述",
    "cover_url": "...",
    "publish_time": null,
    "resources": [],
    "options": {}
  }
}
```

### `POST /api/download`
输入：
```json
{
  "source_url": "原始链接",
  "platform": "douyin",
  "content_type": "video",
  "remove_watermark": true,
  "target_quality": "1080p",
  "include_cover": true,
  "include_text": false,
  "output_mode": "single"
}
```

输出：
```json
{
  "success": true,
  "data": {
    "task_id": "optional-for-future",
    "filename": "example.mp4",
    "download_url": "/downloads/example.mp4",
    "size": 12345678
  }
}
```

### `GET /downloads/{filename}`
用于返回导出文件。

---

## 7. 数据模型实现建议

## 7.1 统一内容模型

```python
class ResourceType(str, Enum):
    VIDEO = "video"
    IMAGE = "image"
    COVER = "cover"
    TEXT = "text"

class ResourceItem(BaseModel):
    id: str
    type: ResourceType
    url: str
    quality_label: str | None = None
    width: int | None = None
    height: int | None = None
    watermark: bool | None = None
    size: int | None = None

class ParseResult(BaseModel):
    platform: Literal["douyin", "xiaohongshu", "bilibili"]
    content_type: Literal["video", "image_post"]
    title: str
    author: str | None = None
    description: str | None = None
    cover_url: str | None = None
    publish_time: datetime | None = None
    resources: list[ResourceItem]
    options: dict
```

---

## 7.2 下载请求模型

说明：根据最新 PRD，MVP **不做音频提取**，因此实现层不保留 `extract_audio`。

```python
class DownloadRequest(BaseModel):
    source_url: str
    platform: Literal["douyin", "xiaohongshu", "bilibili"]
    content_type: Literal["video", "image_post"]
    remove_watermark: bool = False
    target_quality: str = "auto"
    include_cover: bool = False
    include_text: bool = False
    output_mode: Literal["single", "zip"] = "single"
```

---

## 8. 平台适配器设计

## 8.1 统一接口

```python
class BaseAdapter(Protocol):
    def can_handle(self, url: str) -> bool: ...
    async def parse(self, url: str) -> ParseResult: ...
    async def download(self, parse_result: ParseResult, options: DownloadRequest) -> Path: ...
```

## 8.2 平台职责

### DouyinAdapter
负责：
- 抖音链接识别
- 短链跳转解析
- 视频/图文资源提取
- 可用清晰度识别
- 去水印资源识别（若技术上可行）

### XiaoHongShuAdapter
负责：
- 小红书笔记链接识别
- 图文与视频笔记区分
- 图片资源列表提取
- 文案提取
- 视频资源提取

### BilibiliAdapter
负责：
- Bilibili 视频链接识别
- BV/av/短链兼容
- 视频资源提取
- 清晰度选择映射
- 封面提取

---

## 9. 核心流程设计

## 9.1 解析流程

```text
输入原始文本
→ 提取 URL
→ 标准化 URL
→ 识别平台
→ 选择适配器
→ 适配器抓取内容元信息
→ 统一转换为 ParseResult
→ 返回前端展示
```

### 关键点
- 支持从分享文案中抽取 URL
- 支持短链接解析
- 不在 Web 层写平台逻辑

---

## 9.2 下载流程

```text
接收下载请求
→ 校验参数
→ 根据 parse_result 过滤资源
→ 选择下载目标
→ 下载到临时目录
→ 如需封面/文案则一并生成
→ 如为图文或多资源则打 ZIP
→ 输出最终文件
→ 返回下载地址
```

### 关键点
- 视频优先单文件交付
- 图文默认 ZIP 更稳
- 文件输出后需要可下载 URL

---

## 10. 参数实现规则

## 10.1 视频参数

### 去水印
- 前端是一个布尔开关
- 后端只在适配器明确支持时执行
- 若当前资源不支持，则：
  - 返回参数不可用提示
  - 或自动降级为普通下载，并明确告知

### 分辨率/清晰度
- 前端只展示当前资源真实可用选项
- `auto` 表示适配器返回的推荐资源
- 不允许前端自由填写任意质量值

---

## 10.2 图文参数

### 图片质量
- 实现为对资源来源的优先级选择
- 若无原图，则自动降级至可用图源

### 文案导出
- 如果平台解析出了正文，则可生成 `txt` 或 `md`
- 若正文不存在，则前端禁用该项或后端返回不可用说明

### 输出模式
- 图文内容默认建议 `zip`
- 若只有单图且用户未选文案/封面，可允许直接输出原图

---

## 11. 文件命名与存储策略

## 11.1 命名规则
MVP 建议先提供三种：
- 默认命名：`platform_timestamp`
- 标题命名：`sanitized_title`
- 标题 + 平台 + 时间

需要做：
- 文件名非法字符清理
- 长文件名截断
- 重名冲突自动加后缀

## 11.2 存储目录

```text
data/
├─ temp/      # 中间下载文件
└─ output/    # 最终交付文件
```

## 11.3 清理策略
MVP 建议：
- 临时目录任务完成后可清理
- 输出目录文件保留一段时间，后续可增加定时清理

---

## 12. 错误处理策略

## 12.1 错误分类

### 用户输入错误
- 链接为空
- 链接格式错误
- 不支持的平台链接

### 内容访问错误
- 内容不存在
- 内容被删除
- 内容仅自己可见
- 链接失效

### 平台解析错误
- 页面结构变化
- 接口返回异常
- 平台风控拦截

### 下载执行错误
- 资源地址失效
- 下载超时
- 文件写入失败
- 打包失败

## 12.2 错误返回原则
- 对用户展示可理解错误
- 服务端保留详细日志
- 不把堆栈直接暴露给前端

---

## 13. 安全与边界

### 13.1 输入安全
- 仅接受 HTTP/HTTPS URL
- 限制最大输入长度
- 拒绝本地文件路径和特殊协议

### 13.2 下载安全
- 限制单次下载文件大小（可后续配置）
- 限制输出目录访问范围
- 防止路径穿越

### 13.3 合规边界
- 不为私有内容绕过权限
- 不承诺所有链接都支持去水印
- 页面应加入使用说明与免责提示

---

## 14. 测试策略

## 14.1 单元测试
覆盖：
- URL 提取
- URL 标准化
- 平台识别
- 文件命名规则
- 参数校验逻辑

## 14.2 服务测试
覆盖：
- 解析接口返回结构
- 下载接口参数合法性
- 错误返回结构

## 14.3 适配器测试
覆盖：
- 每个平台至少 1~2 个公开样例
- 视频样例
- 图文样例

> 注意：平台样例容易失效，测试中要区分“固定结构测试”和“在线集成测试”。

---

## 15. MVP 落地建议

### 第 1 阶段：跑通解析
目标：先实现 `/api/parse`
- 输入链接
- 正确识别平台
- 正确返回统一结构

### 第 2 阶段：跑通下载
目标：先实现最小下载闭环
- 视频先支持单文件下载
- 图文先支持 ZIP 下载

### 第 3 阶段：补参数与错误体验
目标：把页面变成真正可用
- 参数联动
- 状态提示
- 失败重试

---

## 16. 当前实现决策（基于 PRD 的收敛）

1. **MVP 采用 FastAPI + Jinja2**，不先做前后端分离。
2. **MVP 不做音频提取**。
3. **视频只保留两个核心参数：去水印、清晰度**。
4. **图文默认优先 ZIP 交付**。
5. **平台能力由适配器层收口，前端只消费统一模型**。
6. **先做同步下载**，不在第一版引入异步任务队列。

---

## 17. V2 增强项收敛结论

结合当前 MVP 已交付能力与 `docs/v2-queue-concurrency-evaluation.md` 的评估结果，V2 增强项在现阶段做如下收敛：

### 17.1 异步任务队列化（T048）

当前结论：**完成评估，但暂不立即实现。**

原因：
- 当前项目目标仍以单页同步下载闭环为主
- 本地/低并发场景下，同步模式复杂度最低
- 若提前引入队列，还需要补任务状态持久化、worker、前端轮询、超时/重试/清理等整套机制

后续触发条件：
- 公网部署或多用户共享
- 下载耗时经常超过 15~20 秒
- 已出现明显请求超时或需要后台继续执行的需求

### 17.2 多任务并发下载（T049）

当前结论：**完成评估，但暂不默认开放。**

原因：
- 当前收益主要集中在 V2 多任务/多用户场景，不是 MVP 主收益
- 第三方平台风控、临时目录隔离、日志诊断复杂度都会随着并发显著上升
- 并发应建立在任务队列之上，而不是直接在 Web 请求层无限放大

后续推荐策略：
- 先做任务队列，再做并发
- 并发采用有限上限，优先全局 2~3 并发
- 同平台建议先限制同时执行数为 1

## 18. 当前文档范围内的完成判断

截至当前实现收敛：

- MVP 主链路已完成
- P2 中剩余的 T048 / T049 已完成评估并给出明确决策边界
- 当前 `implement.md` 范围内的实施与收敛内容可视为已完成
