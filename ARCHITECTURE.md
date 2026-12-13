# ARCHITECTURE.md — dy-vault 架构设计

> **状态**：`v0.1.0` MVP 已完成交付（M0–M5 全量通过）  
> **项目名**：`dy-vault`  
> **开源协议**：`Apache-2.0`（见 [LICENSE](./LICENSE)）  
> **配套文档**：[DATA_MODEL.md](./docs/DATA_MODEL.md) · [API.md](./docs/API.md) · [ROADMAP.md](./ROADMAP.md) · [AGENTS.md](./AGENTS.md)

---

## 1. 设计目标与非目标

### 核心目标
1. **防失效优先（Immutable Archive）**：以保留用户本人点赞、默认收藏、自定义收藏夹与手动提交的抖音作品为首要目标。上游删除、私密化或从列表消失时，**仅更新状态与时间戳，绝不删除或清空已归档文件与有效元数据**。
2. **元数据与媒体完整度**：原样保留首次与最新完整上游作品 JSON（`raw_initial.json` / `raw_latest.json`），覆盖普通视频（最高可用无水印原文件）、图文多图 + BGM、实况图（Live Photo 动态短视频片段）、封面图与作者头像快照，并通过 `ffprobe` 记录分辨率、码率与编码（含 `H.264` / `HEVC` / `bytevc2`）。
3. **文件系统优先 + 可重建索引**：归档目录人类可读、单个作品自包含、支持 `.part` 原子写入与 SHA-256 校验；SQLite 索引层即使损坏，也可基于磁盘目录与 `meta.json` / `raw_latest.json` 重建核心数据。
4. **采集层可插拔与低风控运行**：将抖音采集隔离在统一 `CollectorAdapter` 协议后，屏蔽游标与接口差异；默认保守限速、随机抖动、增量早停；**遇到登录过期或平台验证提示时立即熔断暂停并等待人工处理，绝不实现自动验证码破解或风控绕过**。
5. **Server-First，面向多端扩展**：从 v0.1 起将 Web UI 视为 `/api/v1` 的首个客户端，提供 OpenAPI 3.1 契约、HTTP `Range` 流式媒体分发、SSE 实时任务进度与独立访问鉴权，为远期 iOS / macOS / Windows / Android 客户端铺路。
6. **单容器易自托管**：默认以单份 Docker Compose（Linux / NAS）运行，轻量免常驻浏览器，纯 Python + 静态前端构建产物。

### MVP（v0.1）明确非目标
- 不在 MVP 内置 Playwright / Chromium 浏览器容器（noVNC 扫码登录与应急降级适配器归入 v0.2）。
- 不实现自动验证码识别、滑块破解或绕过平台访问控制。
- 不支持热门评论快照、弹幕/字幕抓取、关注作者全量追踪、合集批量订阅（归入 v0.2）。
- 不在 Web 端做在线 HEVC → H.264 实时/离线转码（归入 v0.3；MVP 明确展示编码标签，浏览器无法播放时提示并提供原文件下载）。
- 不做多账号前端切换交互与外部通知通道推送（表结构预留 `account_id`、代码预留 `Notifier` 接口，功能归入 v0.2）。
- 不做多用户共享权限系统（定位为个人自托管档案库）。

---

## 2. 技术栈选型与运行时约束

| 层级 | 选型 | 关键理由与固定约束 |
|---|---|---|
| **后端运行时** | **Python 3.12**（Docker 固定 `python:3.12-slim`） | 避开宿主机 Python 3.14 潜在二进制 wheel（`curl_cffi`、`gmssl`）兼容问题 |
| **后端包管理** | `uv`（`pyproject.toml` + `uv.lock`） | 锁定传递依赖与 Git Commit SHA，镜像构建可复现 |
| **Web 框架** | **FastAPI** + `uvicorn`（**单进程 `--workers 1`**） | 自动生成 OpenAPI 3.1；单进程匹配内嵌调度器、内存 SSE 总线与 SQLite 单写者模型 |
| **数据库** | **SQLite 3**（WAL + `FTS5` + `foreign_keys=ON`）+ `SQLAlchemy 2.0` (`aiosqlite`) + `Alembic` | 零外部数据库服务、单文件易备份，足以承载十万级个人归档记录 |
| **采集适配器（默认）** | **`F2DouyinAdapter`**，锁定 `Johnserf-Seed/f2` 分支 `v0.0.1.8-pw3` Commit `f6be8c0ffba9a127075bbeafe4838716650b6325` | `Apache-2.0`、纯 Python 异步库（PyPI `0.0.1.7` 已滞后故不直接用）；外部自研响应/风控分类补丁（参考 `dtk` Apache-2.0 与 `jiji262` MIT 规则） |
| **媒体下载与探测** | `httpx`（异步流式）+ `ffmpeg` / `ffprobe` | 带 `Referer`、多镜像 `url_list` 顺序回退、限速、原子 `.part` 落盘、探测编码与生成 WebP 缩略图 |
| **加密与安全** | `cryptography`（`AES-256-GCM`） | 静态加密抖音 Cookie/会话载荷（12 字节随机 nonce + base64url + AAD 绑定）；密钥优先取 `DY_VAULT_SECRET_KEY`，否则以 `0600` 自动生成 `/data/secret.key` |
| **前端** | **React + TypeScript + Vite + Tailwind CSS**（Node 22 + `npm`） | 响应式媒体库体验；Docker 多阶段构建为静态资源，由 FastAPI 同源托管 |
| **部署** | **Docker Compose**（容器内监听 `0.0.0.0:8080`，宿主机默认绑定 `127.0.0.1:8080:8080`） | 挂载 `/data`（**须为本地 POSIX 文件系统或命名卷，禁 NFS/SMB**）与 `/library`（媒体档案库）；支持可选 `PUID`/`PGID`/`UMASK` 非 root 降权运行 |

---

## 3. 总体架构与模块边界

```mermaid
flowchart TB
    subgraph Clients["客户端层"]
        Web["Web UI (React SPA)"]
        FutureApp["远期客户端 (iOS/macOS/Windows/Android)"]
    end

    subgraph Server["dy-vault 单进程后端 (FastAPI, uvicorn --workers 1)"]
        API["API 路由层 (/api/v1/*)"]
        Auth["访问鉴权中间件 (local / password + API Key)"]
        SSE["事件总线 & SSE 推送 (/api/v1/events/stream)"]
        MediaSvc["媒体分发服务 (HTTP Range / ETag / 缩略图)"]

        subgraph Core["应用服务层"]
            SyncCoord["SyncCoordinator (串行账号锁 / 增量与深扫)"]
            Scheduler["Scheduler (定时巡检 + 抖动)"]
            IngestSvc["IngestService (单链校验 / 归档入库)"]
            Downloader["MediaDownloader (并发受限流式落盘 + ffprobe)"]
            AccountSvc["AccountService (Cookie 解析 / 加密 / 健康探测)"]
            Notifier["Notifier 抽象接口 (MVP: DB 事件 + SSE)"]
        end

        subgraph CollectorLayer["可插拔采集层"]
            Port["CollectorAdapter Protocol"]
            F2["F2DouyinAdapter (f2 pinned SHA + Classifier)"]
            PW["PlaywrightAdapter (Planned v0.2)"]
            DTK["DtkSidecarAdapter (Planned v0.3)"]
        end

        Repo["仓储层 (SQLAlchemy Async + FTS5 检索)"]
    end

    subgraph Storage["持久化存储"]
        DB["/data/dy_vault.db (SQLite WAL)"]
        Key["/data/secret.key (0600)"]
        Lib["/library/works/YYYY-MM/aweme_id/"]
    end

    Web --> Auth
    FutureApp -.-> Auth
    Auth --> API
    Auth --> SSE
    Auth --> MediaSvc
    API --> Core
    API --> Repo
    Scheduler --> SyncCoord
    SyncCoord --> Port
    IngestSvc --> Port
    SyncCoord --> Downloader
    IngestSvc --> Downloader
    AccountSvc --> Port
    Port --> F2
    Port -.-> PW
    Port -.-> DTK
    Core --> Repo
    Core --> Notifier
    Notifier --> SSE
    Repo --> DB
    AccountSvc --> Key
    Downloader --> Lib
    MediaSvc --> Lib
```

### 依赖方向铁律
- `api/` 仅负责入参校验（Pydantic）、鉴权依赖注入、调用 `services/` 或只读 `repositories/` 与映射统一错误响应；**不得**直接调用 `f2` 或操作磁盘文件。
- `services/` 负责业务编排、状态机迁移与事务边界；**仅依赖** `collectors/base.py` 暴露的抽象协议与数据契约，严禁 `import f2`。
- `collectors/f2_adapter/` 是全仓唯一允许引用 `f2` 的目录，内部完成请求参数转换、响应风控码分类、短链展开与 `CollectedWork` 标准化，屏蔽第三方库内部模型与异常泄漏。
- `storage/` 统一封装归档目录定位、路径安全校验、原子文件写入、`meta.json` 读写与 `ffprobe`/缩略图调用。
- `db/` 负责引擎初始化、PRAGMA 注入、ORM 模型与 Alembic 迁移；写操作经短事务提交，避免在持有 SQLite 写锁期间执行网络请求或磁盘大文件 IO。

---

## 4. 规划仓库目录结构

```text
/home/neo/repos/dy
├── AGENTS.md
├── ARCHITECTURE.md
├── ROADMAP.md
├── README.md                       # 待 MVP 可运行后按 AGENTS.md §5 编写
├── .gitignore
├── .env.example
├── docker-compose.yml
├── docker/
│   ├── Dockerfile                  # 多阶段：node:22-slim 构建前端 + python:3.12-slim 运行后端（含 ffmpeg）
│   └── entrypoint.sh               # 可选 PUID/PGID/UMASK 非 root 降权入口（严禁 chown -R /library/works）
├── docs/
│   ├── DATA_MODEL.md
│   ├── API.md
│   ├── UI_DESIGN.md                # M4 前端实现前由 UI/UX 设计子代理产出
│   └── screenshots/                # 供 README 使用的脱敏截图
├── backend/
│   ├── pyproject.toml
│   ├── uv.lock
│   ├── alembic.ini
│   ├── alembic/
│   │   └── versions/
│   ├── app/
│   │   ├── main.py                 # FastAPI lifespan（迁移校验、孤儿 .part 清理、调度器启停、SPA 托管）
│   │   ├── config.py               # Pydantic Settings 环境变量配置
│   │   ├── security/
│   │   │   ├── crypto.py           # AES-256-GCM 密钥加载与凭据加解密
│   │   │   ├── auth.py             # local / password 会话与 API Key 哈希校验
│   │   │   ├── redaction.py        # 日志与异常凭据脱敏过滤器
│   │   │   └── url_guard.py        # 出站域名白名单 + 逐跳重定向 + 非私网 IP 校验（防 SSRF）
│   │   ├── db/
│   │   │   ├── session.py          # AsyncEngine + SQLite PRAGMA hook + 写串行保护
│   │   │   ├── models.py           # SQLAlchemy ORM 映射
│   │   │   └── fts.py              # FTS5 查询构造与 <3 字符 LIKE 回退
│   │   ├── collectors/
│   │   │   ├── base.py             # CollectorAdapter Protocol / PageResult / CollectedWork / MediaCandidate
│   │   │   ├── errors.py           # 分级采集异常体系
│   │   │   ├── classifier.py       # 响应 JSON / HTTP 状态码业务与风控判别器
│   │   │   ├── cookie_parser.py    # 原始 Header / JSON / storageState / Netscape cookies.txt 解析
│   │   │   ├── registry.py         # 适配器工厂与注册表
│   │   │   └── f2_adapter/         # f2 适配实现（全仓唯一 import f2 的边界）
│   │   ├── storage/
│   │   │   ├── layout.py           # 归档路径规则与路径穿越守卫
│   │   │   ├── atomic.py           # 同卷 .part 写入、fsync 与 os.replace
│   │   │   ├── media_probe.py      # ffprobe 探测与 ffmpeg 缩略图生成
│   │   │   └── exporter.py         # 单作品 meta.json 生成与索引重建读取器
│   │   ├── services/
│   │   │   ├── account_service.py
│   │   │   ├── sync_coordinator.py
│   │   │   ├── ingest_service.py
│   │   │   ├── url_resolver.py     # 分享文案抽取 + 经 url_guard 逐跳解析纯数字 aweme_id（禁走 f2 短链展开）
│   │   │   ├── downloader.py
│   │   │   ├── quiet_hours.py      # 账号闲时休眠时段校验、跨午夜区间合并与休眠态评估（纯标准库）
│   │   │   ├── scheduler.py
│   │   │   ├── event_bus.py
│   │   │   ├── notifier.py         # Notifier Protocol + MVP InAppEventNotifier
│   │   │   └── media_streaming.py  # HTTP Range / ETag / MIME 校验
│   │   ├── repositories/
│   │   └── api/
│   │       ├── deps.py
│   │       ├── errors.py           # 统一 JSON 错误信封
│   │       └── v1/
│   │           ├── router.py
│   │           ├── system.py       # /system/health、/system/stats
│   │           ├── auth.py
│   │           ├── accounts.py
│   │           ├── works.py        # /works/* 与 /authors
│   │           ├── collections.py
│   │           ├── media.py
│   │           ├── jobs.py         # /jobs/* 与 /downloads/*
│   │           ├── events.py
│   │           └── settings.py
│   └── tests/
│       ├── unit/
│       ├── integration/
│       └── fixtures/               # 脱敏上游抖音 JSON 样本（视频/图文/实况/风控/失效）
└── frontend/
    ├── package.json
    ├── package-lock.json
    ├── vite.config.ts
    ├── tsconfig.json
    └── src/
```

---

## 5. 归档目录与不可变存储规范

### 5.1 卷职责划分与权限兼容
- **`/data`（可变运行态，必须位于本地 POSIX 文件系统或 Docker 命名卷）**：
  - **严禁将 `/data` 挂载在 NFS / SMB 网络共享上**：SQLite WAL 模式的 `-shm` 共享内存锁与 `secret.key` `0600` 权限在网络文件系统上易失效或引发损库。
  - `dy_vault.db`（及 WAL 伴生文件 `-wal`、`-shm`）
  - `secret.key`（仅在未设置 `DY_VAULT_SECRET_KEY` 时生成，通过 `os.open(..., O_WRONLY | O_CREAT | O_EXCL, 0o600)` 原子创建）
  - `logs/`（按体积轮转的结构化脱敏日志）
  - `backups/`（后续预留 SQLite 在线备份目录）
- **`/library`（不可变档案库，人类可读；可位于 NAS 大容量存储）**：
  - `.tmp/`：**所有下载 `.part` 与临时生成文件必须写入此目录**（与 `works/` 保持同挂载点，确保 `os.replace()` 为原子重命名且不触发跨卷拷贝）。
  - `works/<YYYY-MM>/<aweme_id>/`：按作品发布时间 `create_time`（UTC 月份 `YYYY-MM`）分桶，避免单目录文件数膨胀；若首次见到即已失效且缺少 `create_time`，归入 `works/unknown/<aweme_id>/`。
  - 相对目录一旦落盘并写入 `works.storage_rel_dir`，**永不因作者改名、标题修改、后续时间修正或 stub 作品恢复公开而搬迁**，保证外部引用与断点续传稳定。
- **非 root 容器权限（`PUID` / `PGID` / `UMASK`）**：
  - `docker/entrypoint.sh` 支持环境变量 `PUID`（默认 `1000`）、`PGID`（默认 `1000`）与 `UMASK`（默认 `0022`）。
  - 当容器以 `root` 启动时，仅调整运行 UID/GID 以及 `/data`（顶层目录与状态文件）和 `/library`、`/library/.tmp` 顶层目录归属，**严禁**每次启动对 `/library/works` 执行递归 `chown -R`；随后通过 `setpriv` / `gosu` 降权 `exec uvicorn`。
  - 若容器已通过 Docker `user:` 以非 root 身份启动，则跳过降权步骤，并在 `/data` 或 `/library` 不可写时输出清晰诊断信息后退出。

### 5.2 单作品目录布局
```text
/library/works/2026-11/7432109876543210987/
├── raw_initial.json        # 首次通过有效载荷门禁捕获到的上游作品 JSON（只写一次，永不覆写）
├── raw_latest.json         # 最新通过有效载荷门禁的上游作品 JSON（原子覆盖；未过门禁或 tombstone 绝不覆写）
├── raw_tombstone.json      # 可选：首次即失效或后续检测到删除/私密/受限时留存的上游返回载荷（多次失效可原子覆写为最新）
├── meta.json               # 标准化离线元数据快照（schema_version: 1，DB 提交后原子重写）
├── video.mp4               # 普通视频最高可用无水印原文件（图文作品无此文件）
├── images/                 # 图文/实况作品原图与实况片段（按序三位零填充）
│   ├── 001.webp
│   ├── 001_live.mp4        # 仅实况图存在
│   └── 002.webp
├── audio.m4a               # 图文 BGM（或可选保留的原声音轨）
├── cover.jpeg              # 原始静态封面
├── cover_thumb.webp        # 列表网格缩略图（默认宽 480px，保持纵横比）
└── avatar.jpeg             # 采集时刻的作者头像快照（单作品自包含）
```

### 5.3 安全与一致性约束
- `aweme_id` 严格匹配 `^[0-9]{1,32}$`；非法 ID 直接拒绝入库与建目录。
- 所有归档读写路径在 `Path.resolve()` 后必须校验位于 `LIBRARY_ROOT.resolve()` 下。
- 媒体扩展名根据 `Content-Type` 结合文件魔数双重校验，并从固定白名单映射（如 `.mp4`、`.mov`、`.m4a`、`.mp3`、`.jpeg`、`.png`、`.webp`），不直接信任上游 URL 后缀；白名单**永久排除** `image/svg+xml`、`text/html` 等可执行内联类型。
- 临时文件统一命名为 `/library/.tmp/{asset_id}_{task_id}_{uuid}.part`，确保即便崩溃发生在 `os.replace()` 成功之后、DB 提交之前，重跑时也能幂等覆盖尚未标记为 `ready` 的目标文件。
- 严格禁止对 `media_assets.status == 'ready'` 的资产发起重复下载或覆写已落盘文件。
- 每个成功下载的文件均在流式写入期间同步计算 `SHA-256` 与字节大小；写入完成后校验 `bytes_downloaded > 0`（若响应含无压缩 `Content-Length` 须严格相等），执行 `flush` → `fsync` → `os.replace()` 迁入最终路径，**先落盘媒体与 `raw_*.json`，再提交 DB 事务**；`meta.json` 在 DB 提交后顺次原子重写。
- 缩略图 `cover_thumb.webp` 在 `cover_origin` 转为 `ready` 后由本地异步派生（`asyncio.create_subprocess_exec`，禁止 `shell=True`，使用 `--` 分隔路径参数，超时 `30s`，写入 `/library/.tmp/{asset_id}_{task_id}_{uuid}.part` 时显式指定 `-f webp`，完成后 `os.replace()`）。
- 服务启动时在 `lifespan` 中清理 `/library/.tmp/` 下无活跃任务引用的残留 `.part` 文件，并将上次异常退出遗留在 `running` 状态的 `sync_jobs` 标为 `failed`（`error_code = 'STARTUP_RECOVERY'`）、将遗留在 `running` 状态的 `download_tasks` 重置为 `queued`（**不增加 `attempt_count`**）。

---

## 6. `CollectorAdapter` 协议与异常/熔断状态机

### 6.1 核心接口契约（`backend/app/collectors/base.py`）
```python
@dataclass(frozen=True)
class AccountCredentials:
    cookie_header: str             # 标准化拼接后的 Cookie Header（严禁写入日志或落库明文）
    cookies: dict[str, str]        # 键值映射
    user_agent: str | None = None
    sec_uid: str | None = None     # 自动探测回填或用户手工兜底提供的抖音 sec_uid
    uid: str | None = None

@dataclass(frozen=True)
class SessionHealth:
    valid: bool
    sec_uid: str | None = None
    uid: str | None = None
    nickname: str | None = None
    reason: str | None = None      # 脱敏后的诊断摘要

@dataclass(frozen=True)
class PageResult(Generic[T]):
    items: list[T]
    next_cursor: str | None        # 不透明游标，屏蔽 max_cursor / 16 位时间游标 / 偏移量差异
    has_more: bool
    raw_page_meta: dict[str, Any]  # 脱敏后的分页状态信息（不含凭据）

class CollectorAdapter(Protocol):
    name: str  # e.g. "f2"

    async def check_session(self, credentials: AccountCredentials) -> SessionHealth: ...
    async def fetch_likes_page(
        self, credentials: AccountCredentials, cursor: str | None = None, count: int = 18
    ) -> PageResult[CollectedWork]: ...
    async def fetch_bookmarks_page(
        self, credentials: AccountCredentials, cursor: str | None = None, count: int = 18
    ) -> PageResult[CollectedWork]: ...
    async def fetch_collections_page(
        self, credentials: AccountCredentials, cursor: str | None = None, count: int = 20
    ) -> PageResult[CollectedCollection]: ...
    async def fetch_collection_items_page(
        self,
        credentials: AccountCredentials,
        collection_remote_id: str,
        cursor: str | None = None,
        count: int = 18,
    ) -> PageResult[CollectedWork]: ...
    async def fetch_work_detail(
        self, credentials: AccountCredentials, aweme_id: str
    ) -> CollectedWork: ...
```

> **短链解析收口**：`CollectorAdapter` 刻意**不暴露** HTTP 短链展开方法；所有分享口令与短链重定向统一由 `services/url_resolver.py` 经 `security/url_guard.py` 解析出通过 `^[0-9]{1,32}$` 校验的纯数字 `aweme_id` 后，再调用 `fetch_work_detail(credentials, aweme_id)`，从架构上杜绝适配器内部重定向绕过 SSRF 防护。

**关键标准化要求**：
- `CollectedWork` 必须同时携带：
  - `aweme_id`、`work_type`、`availability`、`is_stub`（是否仅为残余/失效记录）
  - `raw_payload: dict[str, Any]`（上游原始字典，零字段丢弃）
  - 规范化字段（文案、话题、发布时间、作者快照、音乐摘要、统计快照、编码提示 `codec_hint` / `is_h265`）
  - `media_candidates: list[MediaCandidate]`（每个资产角色携带**有序备选 `url_list`**、排序号、候选码率/分辨率与下载所需 `required_headers`，默认至少包含 `Referer: https://www.douyin.com/` 与一致的 `User-Agent`）。
- 适配器每次向上游发请求前统一经过注入的 `Pacer`（随机区间延迟，如默认 `2.5s–5.5s` 抖动），不得并发轰炸列表接口。

### 6.2 `F2DouyinAdapter` 补丁要点
- 固定引用 `Johnserf-Seed/f2` commit `f6be8c0ffba9a127075bbeafe4838716650b6325`（`v0.0.1.8-pw3`）。
- **仅复用单页请求与签名原语**：禁止直接包装 `f2` 会自动连续翻页或内部吞异常/吞空响应的高层异步生成器；在反序列化为过滤模型前，必须先拦截原始 HTTP 状态码与响应文本送入 `classifier.py`。
- **严禁调用 `f2` 内置 HTTP 短链展开**（`AvIdFetcher` 的联网跳转路径）；短链展开一律由 `services/url_resolver.py` 完成。
- 端点映射：点赞对应 `aweme/favorite/`（依赖 `credentials.sec_uid`，自动探测失败时可使用用户手工提供的 `sec_uid` / 个人主页链接兜底）、默认收藏对应 `aweme/listcollection/`（POST）、自定义收藏夹两级枚举对应 `collects/list/` + `collects/video/list/`、单作品对应 `aweme/detail/`。
- **`check_session` 探测语义**：必须调用**强制要求登录态、低成本**的自查端点（已登录用户自身信息接口，必要时辅以 `count=1` 的收藏接口确认），禁止使用未登录也能 `200 OK` 的公开详情接口避免假阳性；探测同样经过 `Pacer` 与 `classifier.py`。成功时回填 `accounts.{sec_uid, uid, nickname}`（若命中 `UNIQUE(platform, sec_uid)` 返回 `409 CONFLICT_ACCOUNT_DUPLICATE`）。
- **编码与画质择优**：优先保留 `f2` 的 `select_best_bit_rate`（避免 2K/4K H.265 因码率偏低被误判丢弃），同时直接从 `raw_payload["video"]["bit_rate"]` 提取实际选定流的 `gear_name`、`bit_rate`、`FPS`、`is_h265` / `codec_type` 写入 `MediaCandidate`；落盘后再以 `ffprobe` 结果覆盖为权威技术参数。
- **响应分类器（`classifier.py`）**：禁止吞掉空 body 或统一抛通用异常，严格映射为以下 4 类异常（参考 `dtk` Apache-2.0 与 `jiji262` MIT 规则）；此外，对 `deep` 模式出现 `HTTP 200` + `status_code: 0` + 空列表 `[]` + `has_more: false` 的软风控退化，由第 7 节空结果保护拦截：

| 异常类型 | 典型触发条件 | 调度器动作 | 是否自动重试 |
|---|---|---|---|
| `SessionExpiredError` | 业务 `status_code == 2483` 或明确未登录响应；`f2` `APIUnauthorizedError` | 立即终止当前任务为 `paused_auth`；账号 `auth_status` 置为 `session_expired`（不改写用户 `sync_enabled` 偏好）；调度器据此门控暂停自动同步；写入 `auth` 告警事件 | 否（待人工更新 Cookie 并点击恢复） |
| `VerificationRequiredError` | 响应含 `verify_ticket`、`verify_center_decision_conf`、`captcha`、`verify_page` 或业务风控码 `{8, 2154, 2156, 10000, 10001}`；连续 Argus 403 拒绝 | **立即熔断**当前任务为 `paused_verification`；账号 `auth_status` 置为 `verification_required`（不改写 `sync_enabled`）；调度器停止派发定时同步；写入 `verification` 高优事件提示人工处理 | **严禁自动重试或绕过** |
| `RateLimitedError` | HTTP `429`、瞬时边缘 `403` / 空响应重试耗尽 | 指数退避（带抖动）；若超过单任务阈值则保存断点游标并将任务收口为 `partial_succeeded` / `failed`，设置账号 `cooldown_until` | 有限退避后重试（默认单页最多 2 次） |
| `ContentUnavailableError` | `is_delete == true`、`private_status != 0`、`filter_reason == "story_25_filter"` 或受限状态 | 仅更新该单条作品的 `availability` 与 `raw_tombstone.json`，绝不覆写已归档媒体/有效 JSON | 否（不中断整个同步任务） |

### 6.3 账号认证与熔断状态机
> `accounts.sync_enabled` 仅代表用户的定时同步偏好开关，`accounts.auth_status` 代表运行时认证/熔断状态；调度器**仅**向满足 `sync_enabled = 1 AND auth_status = 'active' AND (cooldown_until IS NULL OR cooldown_until <= now)` 且当前未处于账号闲时休眠时段（`quiet_hours.py` 评估）的账号派发定时任务。闲时休眠门控严格收口在 `services/scheduler.py`：在休眠窗口内跳过定时增量/深扫（不刷新抖动状态）及定时下载自动重试（保留 `next_retry_at` 延后至出窗口后执行），不影响任何手动触发操作或运行中任务。

```mermaid
stateDiagram-v2
    [*] --> unconfigured
    unconfigured --> active: 导入 Cookie 且 verify_now=true 探测通过
    unconfigured --> paused_manual: 导入 Cookie 且 verify_now=false
    active --> session_expired: 捕获 SessionExpiredError
    active --> verification_required: 捕获 VerificationRequiredError
    active --> paused_manual: 用户手动暂停或 verify_now=false 更新凭据
    active --> error: 连续未知/网络故障达阈值或凭据解密 InvalidTag
    session_expired --> verification_required: 探测/更新时捕获 VerificationRequiredError
    verification_required --> session_expired: 探测/更新时捕获 SessionExpiredError
    session_expired --> paused_manual: 更新 Cookie 且 verify_now=false
    verification_required --> paused_manual: 更新 Cookie 且 verify_now=false
    session_expired --> active: 更新 Cookie 且验证通过
    verification_required --> active: 人工完成验证并更新 Cookie 或 resume 验证通过
    paused_manual --> active: 用户调用 resume 且验证通过
    paused_manual --> session_expired: check_session 捕获 SessionExpiredError
    paused_manual --> verification_required: check_session 捕获 VerificationRequiredError
    error --> active: 重试探测或更新 Cookie 成功
```

> 在 `paused_manual` 状态下执行手动 `check-session`：成功时保持 `paused_manual`（不越权恢复自动同步，需显式调用 `resume`）；失败时如实迁移至 `session_expired` / `verification_required` / `error`。

---

## 7. 同步策略与下载流水线

1. **单账号串行队列与锁边界**：
   - **列表同步任务**（`all`、`like`、`bookmark`、`collections`、`single_collection`）：同一 `account_id` 同一时刻最多允许 **1 个**处于 `queued` / `running` 状态（由进程内 `asyncio.Lock` 与 SQLite 部分唯一索引共同保障），重复触发返回 `409 CONFLICT_JOB_RUNNING`。
   - **点状任务**（`manual_url`、`retry_downloads`）：允许在列表同步运行期间提交，返回 `202 Accepted`（`status = 'queued'`），并由同一账号串行 worker 依次消费，既不阻塞用户随时保存单链，也不产生同账号并发抓取冲击风控。
2. **首次历史回填 vs. 日常增量保护**：
   - 每个同步维度（`like`、`bookmark`、`collections` 目录本身，以及每个 `collection:<remote_id>`）在 `sync_cursors` 表独立记录 `backfill_cursor`、`backfill_completed`、`last_incremental_at`、`last_deep_sync_at`。
   - **常规增量同步（`incremental`，默认每 2 小时 + ±15 分钟随机抖动）**：
     - 每次均先从列表头部（`cursor = None`）拉取，共享单维度单轮页数预算 `backfill_max_pages_per_run`（默认 `30` 页）。
     - 仅当**连续命中 `N` 条**（默认 `N = 20`，可配置）既已本地完成归档（`archive_status IN ('archived', 'metadata_only')`）**又**在该维度处于 `present` 关系的作品时触发头部早停（避免置顶或重新点赞/收藏导致误停）。增量早停**绝不**将未扫描到的旧作品标记为消失。
     - 若 `backfill_completed = 0`：① 当 `backfill_cursor IS NULL`（首次抓取）且本轮耗尽预算仍 `has_more = true`，将末尾 `next_cursor` 存为 `backfill_cursor`；② 当 `backfill_cursor IS NOT NULL`，头部早停后立即使用本轮**剩余页数预算**从 `backfill_cursor` 向历史尾部续传，直至预算耗尽更新游标，或到达 `has_more = false` 置 `backfill_completed = 1, backfill_cursor = NULL`。
     - 若单轮任何分页遇到 `next_cursor` 重复（命中本维度 `seen_cursors` 集合），立即终止当前任务为 `failed`（`error_code = 'CURSOR_LOOP_DETECTED'`）。
   - **低频深扫对账（`deep`，默认每 7 天或手动触发）**：
     - **不受** `backfill_max_pages_per_run` 截断，仅受高阈值防死循环安全上限 `deep_max_pages_safety_limit = 2000` 及 `next_cursor not in seen_cursors` 约束；触发上限或游标循环时标记 `failed`（`CURSOR_LOOP_DETECTED`）且**禁止对账**。取消中/中断的任务同样禁止对账。
     - **空结果软风控保护**：若某维度深扫开始前本地 `present` 数量 `>= 10`，而本次 `deep` 全程返回 `0` 条且 `has_more = false`（抖音常见 `HTTP 200` + `status_code: 0` 空列表退化），跳过该维度对账并写入警告事件 `ANOMALOUS_EMPTY_DEEP_SYNC`。
     - 单个维度正常抵达 `has_more = false` 后，同步置 `backfill_completed = 1, backfill_cursor = NULL`，并使用 `(last_seen_job_id IS NULL OR last_seen_job_id != :job_id)` 将未命中的旧 `present` 关系（或 `collections` 目录行）标记为 `removed_from_source`。
     - 当父收藏夹 `collections.state` 变为 `removed_from_source` 时：**保持**其下 `collection_items.state` 原状以留存只读归类快照，后续同步不再对其拉取 `fetch_collection_items_page`。
     - **`works.availability -> missing_from_source` 统一结算**：`scope = 'all'` 时，须等待本次任务全部启用维度均无中断且未触发空结果保护完成后再统一计算（防止作品刚从点赞移入收藏夹而后者中途熔断引发误标）。仅当作品**至少存在 1 条非 `manual_url` 来源关系**（`EXISTS`，避免误伤仅手动入库作品）且不再有任何活跃的 `work_relations(source_type != 'manual_url', state='present')` 或关联活跃父夹的 `collection_items(state='present' AND collections.state='present')` 时，才将 `active` 更新为 `missing_from_source` 并记录 `disappeared_at`（**本地文件与元数据完整保留**）。
3. **按页流水线下载与健壮性保护（应对 CDN 短时效链接）**：
   - 抖音签名媒体 URL 有效期较短，每采集完一页并落库元数据和 `raw_*.json` 后，立即将该页非 `ready` 资产的 `download_tasks` 送入同轮受限下载器（默认并发 **`2`**）。
   - 下载器超时拆分：`connect_timeout = 15s`、`read_timeout = 60s`（避免大体积 4K 视频被总超时误杀）；单资产体积上限可配置（默认视频 `2048 MB`、图片/音频/封面/头像 `100 MB`，同时校验 `Content-Length` 与实际已读字节数）；每次下载前预检 `/library` 与 `/data` 剩余空间（默认 `min_free_disk_mb = 1024`，不足则终止任务并记 `error_code = 'DISK_SPACE_LOW'`）。
   - 请求按 `url_list` 顺序尝试镜像源，注入非 Cookie 请求头（`Referer: https://www.douyin.com/` 与一致 `User-Agent`），**严禁向 CDN 发送抖音 `Cookie`**；仅当 `url_list` 全部镜像均返回 `403` / `410` 且耗尽后，才将本次 `download_task` 判为 `url_expired`（同步将 `media_assets.status` 置为 `failed` 并记录 `last_error`）。
   - **链接过期自动刷新（Singleflight + 熔断联动）**：按页流水线下载与独立 `retry_downloads` 均支持过期刷新，但须通过**按 `aweme_id` 维度的 singleflight 锁**去重（避免 30 张图集同时过期触发 30 次详情请求），每任务每个 `aweme_id` 最多刷新 `1` 次，刷新请求经账号 `Pacer` 节拍控制，并设连续刷新失败阈值（默认 `5` 次）熔断本轮后续刷新。刷新成功后一次性更新该作品全部非 `ready` 资产的 `candidate_urls_json`；若刷新遇到 `ContentUnavailableError` 则诚实更新 `availability`；若遇到 `SessionExpiredError` / `VerificationRequiredError`，立即复用 §6.2 熔断逻辑暂停当前任务与账号。
4. **单作品链接立即归档（`manual_url`）**：
   - 支持直接粘贴整段抖音分享口令文案，先由 `services/url_resolver.py` 正则抽取候选 URL，经 `url_guard.py` 校验域名白名单与逐跳重定向后提取纯数字 `aweme_id`。
   - 复用同一套归档与去重管道，写入 `work_relations(source_type='manual_url')`。

---

## 8. 安全与合规设计

1. **合规底线**：仅归档用户本人通过合法登录态可访问的作品，定位为个人本地备份工具；遇到登录过期/滑块/二次验证即暂停并提醒人工介入。
2. **凭据加密、密钥管理与脱敏**：
   - Cookie 原始字符串与标准化映射打包后使用 `AES-256-GCM` 加密落库（每次写入生成随机 12 字节 nonce、base64url 编码、固定 AAD 绑定 `dy-vault:account:{account_id}:credentials:v1`，存储格式 `v1:<b64url_nonce>:<b64url_ciphertext_and_tag>`）；支持原始 `Cookie` Header、Cookie-Editor JSON、Playwright `storageState.json` 与 Netscape `cookies.txt`。
   - 主密钥优先级：`DY_VAULT_SECRET_KEY`（须为 32 字节密钥的 44 字符 base64url 或 64 字符 hex 编码，格式非法直接 fail-closed 拒绝启动）> `/data/secret.key`（缺失时以 `0600` 原子创建；若已存在且 `mode & 0o077 != 0` 则输出安全警告）。主密钥**仅**加密 `accounts.credentials_enc`，丢失不会影响 `/library` 文件与作品索引；解密遇 `InvalidTag` 时不得导致页面 `500`，须将对应账号标记为 `error` 并提示重新导入 Cookie。运维时建议随 `dy_vault.db` 妥善备份 `secret.key`。
   - 保存后 API 永不回传 Cookie 明文，仅返回脱敏指纹、更新时间、关键字段存在性清单（`sessionid`、`sessionid_ss`、`ttwid`、`uifid`、`msToken` 等布尔状态）及上次探测结果。
   - 进程全局日志与错误持久化层启用正则脱敏过滤器，屏蔽 Cookie、会话字段、`Authorization` 以及 `X-API-Key`（纵深防御；服务端鉴权仅接受 `Authorization: Bearer`）。
3. **档案库访问鉴权（与抖音凭据完全隔离）**：
   - `DY_VAULT_AUTH_MODE` 为严格枚举 `Literal["local", "password"]`（拼写非法直接 fail-closed 退出）。
   - `local` 模式（仅适合默认 `127.0.0.1:8080:8080` 本机访问）：禁用 `/api/v1/auth/api-keys`（返回 `403 FORBIDDEN`，防止误以为建 Key 即已开启鉴权）。因 Docker 桥接网络下 `request.client.host` 常为网桥网关 IP（如 `172.17.0.1`），非回环风险提示采用综合信号判定（`Host` 非 `localhost`/`127.0.0.1`/`[::1]`、或出现指向非回环的 `X-Forwarded-For`/`Forwarded`/`X-Forwarded-Host`、或 `request.client.host` 为公网 IP）。
   - `password` 模式（经局域网、Tailscale 或反向代理暴露时必须启用）：管理员口令优先读取 `DY_VAULT_ADMIN_PASSWORD_HASH`（Argon2id/scrypt PHC 字符串；提示 `docker-compose.yml` 中字面 `$` 需转义为 `$$`），可选 `DY_VAULT_ADMIN_PASSWORD`（启动时派生哈希）；**两者均未提供或为空时 fail-closed 直接拒绝启动**。Web 会话持久化在 `auth_sessions` 表（默认绝对 TTL `14` 天，绑定当前口令哈希摘要，改密或登出即服务端失效），下发 `HttpOnly; SameSite=Lax` Cookie（`DY_VAULT_COOKIE_SECURE=auto|true|false`，默认 `auto` 结合实际协议或受信任反代的 `X-Forwarded-Proto == "https"` 决定）。
   - **反向代理与 CSRF / CORS**：配置 `DY_VAULT_TRUSTED_PROXIES`（默认空，不信任 `X-Forwarded-*`）；对 Cookie 鉴权的全部写请求（含 `POST /api/v1/auth/login` 与 `/logout`）严格校验解析后的 `(scheme, host, effective_port)` 三元组同源，`Origin` 与 `Referer` 均缺失时 fail-closed 返回 `403 FORBIDDEN`；仅凭 `Authorization: Bearer` 鉴权的请求跳过 CSRF；默认**不开启**跨域 CORS。
   - **严禁把 Token 放进 URL Query String**（含 SSE 与媒体流接口）；`password` 模式下仅允许 Web Cookie 会话创建/吊销 `api_keys`；`/api/openapi.json`、`/api/docs`、`/api/redoc` 由 `DY_VAULT_ENABLE_DOCS` 控制（`password` 模式下默认关闭，开启时须同等鉴权）。
4. **SSRF 防护（`url_guard.py`）**：
   - 使用自定义 `httpcore.AsyncNetworkBackend` 拦截 `connect_tcp`：解析 DNS 并校验**全部**返回 IP 后，直接向已校验 IP 建立 TCP 连接（保留 TLS `sni_hostname` 与原始 `Host` 头），根除 DNS Rebinding（TOCTOU）窗口；受保护 `httpx` 客户端显式设置 `trust_env=False`。
   - IP 校验先解包 `ipv4_mapped`、`sixtofour` 与 `teredo` 映射地址，以 `ip.is_global` 为正向放行基线，并显式拒绝 loopback / private / link-local / multicast / reserved / unspecified 以及 **`100.64.0.0/10`**（CGNAT / Tailscale 网段）。
   - URL 预处理：规范化主机名末尾点与 IDNA 编码，拒绝内嵌 `userinfo`（`user:pass@host`）与非 `443` 端口；允许的 `http://` 链接在拨号前统一升级为 `https://`（TLS 失败则中止或回退下一个 CDN 镜像，不走明文 HTTP）。
   - 针对单链短链展开（`services/url_resolver.py`）：独立短超时（`connect=5s, read=10s`）、`follow_redirects=False`、最多手动跟随 5 跳、流式 `GET` 收到 3xx 或终跳响应头后立即关闭连接不读正文；每跳主机名严格命中 `douyin.com` / `*.douyin.com` / `iesdouyin.com` / `*.iesdouyin.com`；提取匹配 `^[0-9]{1,32}$` 的 `aweme_id`（覆盖 `/video/`、`/note/`、`/slides/`、`share/video/`、`share/note/`、`modal_id=`）。
   - 针对媒体 CDN 下载：同样 `follow_redirects=False`（最多 5 跳）并复用上述 `https` 端口 `443` + 自定义 `AsyncNetworkBackend` 非内网 IP 校验（允许合法公网字面 IP CDN 镜像）。
5. **Web UI 静态托管与 XSS 防护**：
   - 作品文案、作者昵称、原始 JSON 在 React 中全部按纯文本渲染，禁止 `dangerouslySetInnerHTML`。
   - 媒体与原文件下载响应附带 `X-Content-Type-Options: nosniff`；原文件下载接口附 `Content-Disposition: attachment` 与安全 ASCII 回退文件名。

---

## 9. 媒体播放与跨端演进预留

- **HTTP Range 分片流**：`/api/v1/media/{asset_id}` 支持 `Range: bytes=start-end`（返回 `206 Partial Content`、`Content-Range`、`Accept-Ranges: bytes`）、`HEAD`、`ETag` 与 `If-None-Match`，同时兼容 Web `<video>`、iOS `AVPlayer` 与 Android `ExoPlayer`。
- **HEVC / H.265 兼容处理（MVP）**：作品摘要返回 `primary_codec`、`is_h265`、`primary_width`、`primary_height`、`primary_fps`、`primary_bitrate`，单资产对象 `media_assets[]` 返回对应 `video_codec`、`is_h265`、`width`、`height`、`fps`、`bitrate`；Web 播放器在加载前/触发 `MEDIA_ERR_SRC_NOT_SUPPORTED` 时展示清晰编码说明并提供一键下载原文件按钮（不破坏性覆盖原画质）。
- **多端增量同步预留**：所有核心实体写操作同步写入单调递增 `change_log(seq, entity_type, entity_id, op, changed_at)`，为 v0.3 的 `/api/v1/sync/changes?since_seq=...` 与移动端离线缓存打下无时钟漂移的数据基础。
- **OpenAPI 契约驱动**：`/api/v1` 使用显式 Pydantic 响应模型与稳定枚举值，方便未来用 `openapi-typescript` / Swift / Kotlin / Dart 生成强类型客户端 SDK。
