# ROADMAP.md — dy-vault 演进路线图与 MVP 实施计划

> **配套文档**：[ARCHITECTURE.md](./ARCHITECTURE.md) · [DATA_MODEL.md](./docs/DATA_MODEL.md) · [API.md](./docs/API.md) · [AGENTS.md](./AGENTS.md)  
> 下列阶段遵循 [AGENTS.md](./AGENTS.md) §3 开发工作流：设计先行 → 编码实现 → 测试与排错 → 独立代码 Review / UI 走查 → 汇总验收。

---

## 版本全景

| 版本 | 主题 | 核心价值 | 状态 |
|---|---|---|---|
| **v0.1（MVP）** | 单账号全量防失效归档 + Web 管理台 | Docker 自托管，定时/手动归档点赞、默认收藏、自定义收藏夹、图文/实况、单链与完整原始 JSON，上游失效打标永不删除 | **已完成（`v0.1.0`）** |
| **v0.2** | 运维体验与内容丰富度 | noVNC 扫码/人工验证辅助容器、外部告警推送、多账号、个人标签/备注、可选热门评论与字幕、关注/合集 | 计划中 |
| **v0.3** | 远程访问与长期规模化 | 增量变更同步 API（`change_log`）、HEVC → H.264 按需兼容转码、SHA-256 完整性巡检、索引重建、`DtkSidecarAdapter` | 计划中 |
| **v1.0+** | 跨端个人视频收藏库 App | iOS / macOS / Windows / Android 客户端、离线缓存、上下滑沉浸浏览、系统分享一键入库 | 远期规划 |

---

## v0.1（MVP）详细迭代拆分（M0 – M5）

### M0：仓库脚手架与运行基座（已完成）
- **交付物**：
  - `.gitignore`（严格排除 `.env`、`/data`、`/library`、`*.db*`、`secret.key`、`*.key`、Cookie 导出文件、临时媒体）、`.env.example`。
  - `backend/` 工程初始化（Python 3.12、`uv`、`pyproject.toml` + `uv.lock`，锁定 `Johnserf-Seed/f2` commit `f6be8c0ffba9a127075bbeafe4838716650b6325`）、FastAPI 启动骨架、`GET /api/v1/system/health`。
  - `frontend/` 工程初始化（React + TypeScript + Vite + Tailwind CSS + ESLint/TypeScript 检查配置）。
  - `docker/Dockerfile`（多阶段构建，含 `ffmpeg`）、`docker/entrypoint.sh`（支持 `PUID`/`PGID`/`UMASK` 非 root 降权，禁 `chown -R /library/works`）与 `docker-compose.yml`（默认绑定 `127.0.0.1:8080:8080`，挂载 `/data` 与 `/library` 并标注 `/data` 禁 NFS/SMB）。
  - 安全基础模块：`config.py`（严格枚举与 `password` fail-closed）、`crypto.py`（AES-256-GCM + AAD + `0600` 原子密钥生成）、`redaction.py`（日志脱敏）、`auth.py`（`local` / `password` + `auth_sessions` + API Key + 反代 `Trusted Proxies` 与 CSRF 三元组校验）、`url_guard.py`（自定义 `AsyncNetworkBackend` 防 DNS Rebinding + 映射 IPv6 解包 + 阻断 `100.64.0.0/10`）、`url_resolver.py`（短链逐跳解析）。
- **出口验收标准**：
  - `uv` 环境可干净解析并导入 `f2`（核实 Python 3.12 容器内依赖安装、传递依赖体积及非 root 家目录读写行为）。
  - 容器启动/自检断言 `libsqlite3 >= 3.34.0` 且启用 `ENABLE_FTS5`，并打印确认镜像内 `ffmpeg` 版本与解码器支持情况。
  - `docker compose build` 成功，容器以非 root 运行后 `/api/v1/system/health` 返回 `200`。
  - 加解密（含 `InvalidTag` 处理）、脱敏过滤器、`password` 模式 fail-closed、CSRF 三元组校验与 SSRF 校验（域名白名单、IPv4-mapped IPv6、`100.64.0.0/10`、端口/`userinfo` 拦截、重定向跳数限制）单元测试全部通过。

### M1：数据层、FTS5 与不可变文件系统存储（已完成）
- **交付物**：
  - SQLAlchemy 2.0 async 模型与首个 Alembic 迁移（覆盖 `DATA_MODEL.md` 全部表、索引、`works_fts` 虚拟表及触发器）。
  - `storage/` 模块：`layout.py`（`aweme_id` 正则守卫与 `resolve()` 越界校验）、`atomic.py`（`/library/.tmp/` 原子 `.part` + SHA-256 + `os.replace`）、`media_probe.py`（`ffprobe` 技术参数提取与 `ffmpeg` 480px WebP 缩略图生成）、`exporter.py`（`meta.json` v1 写入）。
  - `repositories/` 基础 CRUD、FTS5 `trigram` + `< 3` 字符转义 `LIKE` 回退检索、启动时孤儿 `.part` 与异常 `running` 任务恢复。
  - `change_log` 递增写入钩子。
- **出口验收标准**：
  - 集成测试验证重复入库同一 `aweme_id` 跨点赞/收藏/多收藏夹严格去重、`raw_initial.json` 永不覆写、`tombstone` 不覆写有效 `raw_latest.json`。
  - 中文单字、双字、三字及以上关键词及 `aweme_id` 精确检索测试通过。
  - 路径穿越用例（如 `../`、非数字 ID）全部被拒绝。

### M2：可插拔采集层与 `F2DouyinAdapter`（已完成）
- **交付物**：
  - `collectors/base.py`、`collectors/errors.py`、`collectors/registry.py`。
  - `collectors/cookie_parser.py`（自动识别原始 Header、Cookie-Editor JSON、`storageState.json`、Netscape `cookies.txt` 并输出关键字段清单）。
  - `collectors/classifier.py`（严格区分 `SessionExpiredError`、`VerificationRequiredError`、`RateLimitedError`、`ContentUnavailableError`）。
  - `collectors/f2_adapter/` 实现：仅复用 `f2` 单页请求与签名原语（禁调用其内置短链展开与吞异常翻页生成器），覆盖低风险强鉴权会话探测、点赞分页、默认收藏分页（POST）、自定义收藏夹列表及夹内作品两级分页、单作品详情、视频/图文/实况图/BGM/封面/头像 `MediaCandidate` 标准化与 `url_list` 透传、随机抖动 `Pacer`。
- **出口验收标准**：
  - 基于脱敏上游 JSON fixture 的单元与契约测试全通过（视频 H.264/HEVC、图文多图 + BGM、实况图 `images_video`、删帖/私密、`story_25_filter`、`2483` 登录过期、`verify_ticket`/风控码、HTTP 429）。
  - 提供可选受控的本地手动冒烟命令（**仅使用用户自备 Cookie，严禁写入仓库或 CI**），由用户实测点赞/默认收藏/收藏夹/单链各 1 页返回结构是否与线上一致。

### M3：同步协调器、流式下载器与 `/api/v1` 完整接口（已完成）
- **交付物**：
  - `downloader.py`：并发受限（默认 2）异步流式下载、`url_list` 顺序回退、`Referer` 头注入、`url_expired` 识别与单次详情刷新、MIME 安全扩展名映射、落盘后 `ffprobe` 与缩略图生成、SSE 节流进度上报。
  - `sync_coordinator.py` & `scheduler.py`：单账号串行锁、按页流水线下载、增量早停（连续 `N` 条已归档且 `present`）、历史 `backfill_cursor` 分页预算续传、完整深扫差集对账（安全标记 `removed_from_source` 与 `missing_from_source`）、登录过期/验证触发即时熔断暂停、异常退出恢复。
  - `ingest_service.py`（单链立即归档）、`account_service.py`、`event_bus.py`、`notifier.py`（MVP 为 `system_events` + SSE）。
  - 补全 `API.md` 第 2 节全部 `/api/v1` 路由，含 HTTP `Range` / `HEAD` / `ETag` 媒体分发与原文件附件下载。
- **出口验收标准**：
  - 使用 Mock `CollectorAdapter` 与本地 HTTP 媒体桩完成端到端集成测试：覆盖首次回填中断续传、增量早停不误删、完整深扫精准标记失效且保留文件、`VerificationRequiredError` 立即熔断不再发下一页请求、`url_expired` 刷新重试、HTTP `Range` `206` 响应、单链 SSRF 拦截。
  - 独立代码审查子代理完成后端与安全边界 Review 并闭环修复高/中危问题。

### M4：Web UI 设计与实现（已完成）
- **设计先行**：编码前先派发 **UI/UX 设计子代理**（`claude-opus-5-5`）输出 `docs/UI_DESIGN.md`（信息架构、明暗双主题视觉 Token、卡片比例、播放器交互、失效标识、账号健康 Banner、移动端响应式断点）。
- **核心页面**：
  1. **总览 / 作品库（首页）**：顶部全局状态与告警 Banner（Cookie 过期/触发验证时醒目置顶 + 快速跳转续期）、搜索框与筛选栏（全部 / 点赞 / 默认收藏 / 手动入库 / 已失效专区 / 类型 / 编码 / 作者 / 排序）、响应式封面网格（展示时长、图文页数、实况徽标、HEVC 徽标、失效角标）。
  2. **作品详情 / 播放器抽屉或详情页**：内嵌视频播放器（Range 拖动；HEVC 不支持硬解时明确提示 + 一键下载原文件）、图文/实况轮播切换（支持播放实况片段与 BGM）、作者/文案/话题/互动快照、所属来源与收藏夹标签、技术元数据表（分辨率/编码/码率/SHA-256/磁盘路径）、**原始 JSON 检视器**（支持切换 `latest` / `initial` / `tombstone` 并复制/下载）、失败资产单独重试。
  3. **自定义收藏夹视图**：四宫格封面卡片、本地归档数 vs. 上游宣称数、已失效数统计、已上游移除夹的只读归档标识、点击进入对应筛选库。
  4. **单链归档弹窗 / 入口**：粘贴链接或完整分享口令，即时展示入队与下载进度。
  5. **同步与任务控制台**：手动触发（增量/深扫/重试失败）、实时进度（SSE）、当前下载队列、历史任务列表与结构化告警事件中心（含已读确认）。
  6. **账号与设置页**：Cookie 多格式粘贴/文件导入、关键键完整度检查表、会话探测 / 暂停 / 恢复按钮、轮询与深扫周期、限速抖动、并发数、早停阈值；`password` 模式下的 API Key 管理与登录页。
- **出口验收标准**：
  - 前端 TypeScript 类型检查与 `vite build` 零错误，FastAPI 单容器静态托管刷新子路由正常（SPA fallback 不吞 `/api/*`）。
  - UI/UX 设计子代理走查明暗主题、空状态/加载状态/失效提示/HEVC 降级提示与响应布局并修复问题。

### M5：端到端验收、文档收敛与 `v0.1.0` 发布准备（已完成）
- **交付物**：
  - 使用脱敏示例库在容器内完成完整联调与冒烟测试；待你提供个人 Cookie 后完成真实线上小规模同步验收（可设小页数预算验证）。
  - 严格按 [AGENTS.md](./AGENTS.md) §5 编写 `README.md`（顶部个人备份与合规免责声明、明暗自适应 Hero `<picture>` 截图、核心特性、2×2 界面预览、Docker Compose 快速开始、能力/限制矩阵、折叠开发构建步骤），截图全部基于脱敏虚拟数据存放在 `docs/screenshots/`。
  - 更新 [AGENTS.md](./AGENTS.md) 第 6 节最终构建/测试命令（待验证后固化），清理临时文件。
- **出口验收标准**：
  - 后端单测/集成测试、前端构建、Docker 镜像构建与容器冒烟全部通过。
  - `README.md` 通过 §5.2 全部 6 项验收清单，仓库零真实凭据/个人数据残留。

---

## v0.2：运维体验与内容增强
- **可选 `auth-browser` Profile（Playwright + noVNC）**：独立 Docker Compose optional profile，平时不启动零占用；需要首次登录、续期 Cookie 或人工完成滑块验证时按需拉起，在浏览器中完成操作后一键同步会话凭据；必要时扩展为应急 `PlaywrightAdapter` 降级通道。
- **外部通知渠道**：基于已有 `Notifier` 接口接入 Webhook、Bark、Telegram Bot、飞书/企业微信，支持按事件级别推送（Cookie 过期、触发风控验证、新发现已失效作品、大批量失败）。
- **多账号完整 UI**：账号切换器、跨账号聚合/隔离视图、独立定时策略与熔断状态互不影响。
- **个人整理能力**：自定义本地标签、私密备注、星标、带回收站与二次确认的手动清理功能。
- **扩展采集维度**（可选开关，默认保守限频）：热门评论 Top-N 快照、字幕/弹幕（若可用）、合集（Mix/Series）信息与关联归档、关注作者增量追踪。

## v0.3：远程访问与长期规模化
- **多端增量同步接口**：开放 `GET /api/v1/sync/changes?since_seq=...` 与批量元数据拉取端点，配套客户端令牌权限粒度控制与审计。
- **HEVC / H.266 按需兼容转码**：针对不支持硬解的终端按需使用 `ffmpeg` 生成并缓存 H.264 代理流（可选硬件加速 VAAPI/NVENC/QSV），始终保留原始归档文件不变。
- **数据完整性与运维工具**：定时 SHA-256 静默损坏巡检（`scrub`）、基于 `/library` 离线 `meta.json` + `raw_*.json` 的索引重建命令（`rebuild-index`）、SQLite `VACUUM INTO` 自动轮转备份、磁盘水位告警与存储统计。
- **高配备选适配器**：`DtkSidecarAdapter`（对接独立部署的 `Evil0ctal/Douyin_TikTok_Download_API` v5 容器）。
- **可选部署文档**：Tailscale / Reverse Proxy（Caddy / Nginx）HTTPS 接入指南。

## v1.0+：全平台个人视频收藏库客户端
- **覆盖平台**：iOS、macOS、Windows、Android（后端零改造，直接消费 `/api/v1` OpenAPI 契约 + HTTP `Range` 流 + `change_log` 增量同步）。
- **待届时二选一的客户端技术路线**：
  - **统一跨端路线（推荐效率）**：Flutter（iOS/Android/macOS/Windows 单仓，原生级硬件视频播放器封装 + Drift SQLite 离线缓存），或
  - **分端原生路线（极致平台体验）**：SwiftUI（iOS/macOS 原生 AVPlayer）+ Android Kotlin/Compose（ExoPlayer）+ Desktop（Tauri 复用 React Web UI）。
- **核心客户端体验**：沉浸式上下滑刷个人收藏库（还原刷抖音手感，但完全本地私有无广告）、按收藏夹/标签一键离线下载到设备、系统分享菜单（Share Sheet / 快捷指令）直接把抖音链接推送到自托管服务立即归档、断网浏览已缓存作品。

---

## 关键风险与缓解措施

| 风险 | 影响 | 缓解策略 |
|---|---|---|
| `f2` 上游分支变动或抖音 Web 签名算法调整 | 同步失败或返回 403/空响应 | 锁定已知 Commit SHA + 所有 `f2` 调用收口在单一目录；接口支持快速切换 `PlaywrightAdapter`（v0.2）或 `DtkSidecarAdapter`（v0.3） |
| 抓取频率过高触发验证或 Cookie 提前失效 | 任务中断，需频繁人工介入 | 默认保守限速（2.5–5.5s 抖动）、单账号串行、增量早停、下载并发上限 2–4、触发验证立即熔断暂停而非盲目重试 |
| CDN 签名视频链接在队列等待期间过期 | 批量下载出现大面积 403 | 采用按页流水线下载（随抓随下）；重试时遇到 `403`/`410` 标记 `url_expired` 并限频刷新 `fetch_work_detail` |
| 部分 2K/4K 视频采用 H.265/HEVC 或 H.266 | 部分桌面浏览器 `<video>` 无法直接解码 | MVP 落盘原画质并显式记录/展示 `codec` + 一键下载原文件；v0.3 增加按需 H.264 代理流 |
| 历史日常（Story25）或已删作品无法获取完整正文 | 首次同步出现缺失条目 | 诚实标记 `story_25_filtered` / `deleted_upstream` / `private_upstream` 并保留残余载荷，不中断整批任务、不覆写任何历史有效备份 |
| SQLite 单文件并发写入锁竞争 | 下载高频更新进度导致 `database is locked` | 单进程部署 + WAL + `busy_timeout=5000` + 网络/磁盘 IO 置于事务外 + 下载实时字节进度优先走内存 SSE 节流推送而非每 chunk 写库 |
