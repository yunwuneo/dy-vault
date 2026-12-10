# API.md — HTTP REST / Media / SSE 接口契约（`/api/v1`）

> **协议风格**：版本化 REST + JSON（FastAPI 自动输出 OpenAPI 3.1：`/api/openapi.json`；`/api/openapi.json`、`/api/docs`、`/api/redoc` 由 `DY_VAULT_ENABLE_DOCS` 控制，`password` 模式下默认关闭，开启时须同等鉴权）  
> **设计原则**：Web UI 与远期 iOS / macOS / Windows / Android 客户端共用同一套契约；服务端**永不**返回抖音 Cookie 明文。  
> **配套文档**：[ARCHITECTURE.md](../ARCHITECTURE.md) · [DATA_MODEL.md](./DATA_MODEL.md) · [ROADMAP.md](../ROADMAP.md)

---

## 1. 通用约定

### 1.1 鉴权方式
- `DY_VAULT_AUTH_MODE=local`：免登录访问（仅限受信任本机回环部署；`/api/v1/system/health` 返回 `auth_mode: "local"`；`/api/v1/auth/api-keys*` 全部返回 `403 FORBIDDEN`）。
- `DY_VAULT_AUTH_MODE=password`（启动时若未配置非空 `DY_VAULT_ADMIN_PASSWORD_HASH` 或 `DY_VAULT_ADMIN_PASSWORD` 直接 fail-closed 退出）：除 `GET /api/v1/system/health`、`GET /api/v1/auth/me`（未登录时仅返回最小 `{ "auth_mode": "password", "authenticated": false }`，不暴露非回环部署提示）、`POST /api/v1/auth/login`、`POST /api/v1/auth/logout` 与前端静态页面外，所有 `/api/v1/*` 接口（以及启用时的 `/api/openapi.json`、`/api/docs`、`/api/redoc`）均要求：
  - Web UI：`HttpOnly; SameSite=Lax` 持久化会话 Cookie（对应 `auth_sessions` 表，默认 TTL 14 天；`Secure` 由 `DY_VAULT_COOKIE_SECURE=auto|true|false` 结合受信任反代 `DY_VAULT_TRUSTED_PROXIES` 下的 `X-Forwarded-Proto` 决定）。所有写请求（`POST`/`PATCH`/`PUT`/`DELETE`，含 `/auth/login` 与 `/auth/logout`）严格校验解析后的 `(scheme, host, effective_port)` 三元组同源，`Origin` 与 `Referer` 同时缺失时 fail-closed 返回 `403 FORBIDDEN`。
  - 原生客户端 / 脚本：`Authorization: Bearer dyv_<token>`（对应 `api_keys` 表 SHA-256 哈希）；仅凭 Bearer 鉴权时跳过 CSRF；创建/吊销 API Key **仅限** Web Cookie 会话调用。
  - 默认**不开启**跨域 CORS；**严禁**通过 URL Query Parameter 传递会话凭据或 API Key（含 SSE 与媒体流接口）。

### 1.2 统一分页与响应格式
- **作品列表分页（`page` 与 `cursor` 严格互斥）**：
  - `page: int | None = None`、`page_size: int = 24`（上限 `100`）、`cursor: str | None = None`。
  - 同时传入 `page` 与 `cursor` 返回 `422 VALIDATION_ERROR`；均缺省时默认 `page = 1`。
  - 使用 `cursor` 翻页时响应体 `page` 返回 `null`；`cursor` 为 base64url JSON `{"v": 1, "sort": "...", "val": ..., "id": ...}` 并绑定当前 `sort`（解码失败或 `sort` 不匹配返回 `422 VALIDATION_ERROR`）。
  - 可空排序列（`published_desc` / `published_asc` / `disappeared_desc`）统一采用 `NULLS LAST` 并支持 `val: null` 续翻。
```json
{
  "items": [],
  "total": 412,
  "page": 1,
  "page_size": 24,
  "next_cursor": "eyJ0cyI6IjIwMjYtMTItMDlUMDk6MDA6MDBaIiwiaWQiOjEwNX0"
}
```
- **统一错误信封**（非 2xx 响应）：
```json
{
  "error": {
    "code": "ACCOUNT_VERIFICATION_REQUIRED",
    "message": "抖音触发安全验证，已自动暂停同步。请人工完成验证并更新 Cookie 后恢复。",
    "details": {}
  }
}
```
- **常见 HTTP 错误码**：`UNAUTHORIZED`、`FORBIDDEN`、`AUTH_RATE_LIMITED`、`VALIDATION_ERROR`、`INVALID_URL`、`SSRF_BLOCKED`、`NOT_FOUND`、`CONFLICT_JOB_RUNNING`、`CONFLICT_ACCOUNT_DUPLICATE`、`ACCOUNT_UNCONFIGURED`、`ACCOUNT_SESSION_EXPIRED`、`ACCOUNT_VERIFICATION_REQUIRED`、`UPSTREAM_RATE_LIMITED`、`DISK_SPACE_LOW`、`ASSET_NOT_READY`、`RANGE_NOT_SATISFIABLE`、`INTERNAL_ERROR`。
- **任务内部错误码（`sync_jobs.error_code`）**：除上述上游/系统码外，还包括 `STARTUP_RECOVERY`、`USER_CANCELED`、`CURSOR_LOOP_DETECTED`、`ANOMALOUS_EMPTY_DEEP_SYNC`。

---

## 2. 端点总览（MVP v0.1）

### 2.1 系统与鉴权
| 方法 | 路径 | 说明 |
|---|---|---|
| `GET` | `/api/v1/system/health` | 轻量健康检查（Docker `HEALTHCHECK` 用）：返回 `status`、`version`、`auth_mode` |
| `GET` | `/api/v1/system/stats` | 档案库总览统计（需鉴权）：作品总数、已归档数、待处理/失败数、已失效/消失数、按类型分布、收藏夹数、已占用磁盘字节、`data_free_bytes` 与 `library_free_bytes`、最近同步时间、未确认告警数 |
| `GET` | `/api/v1/system/dashboard` | 只读仪表盘聚合（需鉴权），支持按账号筛选，包含档案摘要、下载重试、存储、作品分布、每日趋势和最近任务 |
| `POST` | `/api/v1/auth/login` | `password` 模式下校验口令并在 `auth_sessions` 建记录、下发 `HttpOnly` 会话 Cookie（失败超限返回 `429 AUTH_RATE_LIMITED`） |
| `POST` | `/api/v1/auth/logout` | 将当前 `auth_sessions` 行标记 `revoked_at` 并清除会话 Cookie |
| `GET` | `/api/v1/auth/me` | 免鉴权探测端点：未登录时仅返回 `{ "auth_mode": "password", "authenticated": false }`；已登录或 `local` 模式额外返回非回环无鉴权安全提示标志 |
| `GET` | `/api/v1/auth/api-keys` | 列出已签发 API Key 元信息（仅 `password` 模式可用，仅 `id`、`name`、`key_prefix`、`last_used_at`、`revoked_at`） |
| `POST` | `/api/v1/auth/api-keys` | 创建新 API Key（仅 `password` 模式且限 Web Cookie 会话；仅本次响应返回一次完整明文） |
| `DELETE` | `/api/v1/auth/api-keys/{key_id}` | 吊销指定 API Key（仅 `password` 模式且限 Web Cookie 会话） |

### 2.2 抖音账号与凭据管理
> MVP 界面聚焦默认单账号，但路径统一带 `{account_id}`，与 v0.2 多账号无缝兼容。

| 方法 | 路径 | 说明 |
|---|---|---|
| `GET` | `/api/v1/accounts` | 列出账号列表（仅返回脱敏 `credentials_meta`、`auth_status`、调度设置与各维度 `sync_cursors` 摘要） |
| `POST` | `/api/v1/accounts` | 初始化/创建账号记录（`label`、`adapter_name`，MVP 默认创建后即复用） |
| `PATCH` | `/api/v1/accounts/{account_id}` | 更新展示名、可选手工兜底 `sec_uid`、`sync_enabled`、`sync_scopes`、`poll_interval_minutes`（`>= 15`）、`deep_sync_interval_days`（`>= 1`） |
| `PUT` | `/api/v1/accounts/{account_id}/credentials` | 导入/更新抖音凭据（请求体上限 **`512 KB`**）；支持 `format`: `"auto" \| "header" \| "cookie_editor_json" \| "storage_state_json" \| "netscape_txt"` 与可选 `user_agent`、手工兜底 `sec_uid`、`verify_now: true`。服务端加密入库；`verify_now=false` 置 `paused_manual`（"凭据已保存，待验证"）；`verify_now=true` 立即执行 `check_session` 并返回脱敏状态与缺失关键键提示（`sec_uid` 冲突返回 `409 CONFLICT_ACCOUNT_DUPLICATE`）。解析失败**仅**返回格式类别与行号，严禁将原始 Cookie 输入片段写入 `error.details` 或日志 |
| `POST` | `/api/v1/accounts/{account_id}/check-session` | 手动探测当前登录态是否有效（单账号最小调用间隔 `10s` 节流；`paused_manual` 下成功保持 `paused_manual`，失败迁移至对应异常态） |
| `POST` | `/api/v1/accounts/{account_id}/pause` | 手动暂停定时同步（置 `paused_manual`，不改写 `sync_enabled`） |
| `POST` | `/api/v1/accounts/{account_id}/resume` | 人工处理登录过期、验证或手动暂停后恢复调度（先执行 `check_session` 确认可用，通过后置 `active` 并清除 `cooldown_until`） |

### 2.3 作品库查询、原始 JSON 与手动归档
| 方法 | 路径 | 说明 |
|---|---|---|
| `GET` | `/api/v1/works` | 分页查询作品库，支持多维筛选与排序（详见下方参数） |
| `GET` | `/api/v1/works/{work_id}` | 获取单作品完整标准化详情（含作者/音乐/统计快照、全部 `relations`、所属 `collections`、`media_assets` 清单与播放/缩略图 URL、近期 `snapshots`、编码兼容标志） |
| `GET` | `/api/v1/works/{work_id}/raw` | 读取原始上游 JSON；查询参数 `variant=latest \| initial \| tombstone`（默认 `latest`），返回原样 JSON 内容；文件不存在（例如 stub 作品请求 `latest` / `initial`）返回 `404 NOT_FOUND` |
| `POST` | `/api/v1/works/ingest` | 手动粘贴单条作品链接或抖音分享口令文本入队归档（Body：`{ "account_id": 1, "input_text": "..." }`）。先校验账号状态（`unconfigured`/`session_expired`/`verification_required` 直接返回对应 `ACCOUNT_*` 错误码），再同步展开短链（`connect=5s, read=10s`，经 `url_guard` 校验提取 `aweme_id`）。幂等语义：已 `archived` 则仅补建/恢复 `manual_url` 关系并返回 `200 OK`（`{ "status": "already_archived" \| "relation_added", "work_id": ..., "aweme_id": "...", "job_id": null }`，不打上游）；`pending`/`downloading` 补关系并返回 `202 Accepted` 指向现有任务；其余（未收录/`partial`/`failed`/`metadata_only`/`is_stub=1`）补关系并排入新 `manual_url` 任务返回 `202 Accepted` |
| `POST` | `/api/v1/works/{work_id}/retry` | 为该作品处于 `media_assets.status IN ('pending', 'failed')`（含最近下载任务为 `url_expired`）的资产重新入队重试（`cover_thumb` 角色走本地缩略图重生而非 HTTP 下载）；可选 Body `{ "account_id": 1 }`，缺省时优先选用与该作品存在 `present`（其次任意）关系且 `auth_status == 'active'` 的账号凭据，返回 `202 Accepted` |
| `GET` | `/api/v1/authors` | 轻量作者聚合列表（按归档作品数倒序，支持关键词过滤 `q`），供侧边栏/筛选器按作者浏览 |

**`GET /api/v1/works` 查询参数**：
- `q`：全文检索关键词（全 ASCII 数字且 `len >= 6` 优先匹配 `aweme_id`；否则按空白分词，`>= 3` 字符引号转义走 FTS5 `trigram`，`< 3` 字符回退转义 `LIKE`，词元间 `AND` 组合）
- `account_id`：按账号过滤
- `source`：`all` / `like` / `bookmark` / `manual_url`（与 `collection_id` 同时传入时取 `AND` 交集，查询采用 `EXISTS` 避免联表产生重复行与 `total` 虚高）
- `collection_id`：按指定自定义收藏夹过滤
- `include_removed_relations`：`bool`（默认 `true`，确保取消点赞或上游隐藏后仍默认可见，可切换仅看 `present`）
- `availability`：`all` / `active` / `unavailable`（所有非 `active` 聚合，构成「已失效专区」）/ 或具体枚举值
- `archive_status`：`all` / `archived` / `pending` / `downloading` / `partial` / `metadata_only` / `failed`
- `work_type`：`all` / `video` / `image_album` / `live_album` / `unknown`
- `codec`：`all` / `h264` / `hevc` / `other`（`other` 仅匹配 `primary_codec IS NOT NULL AND primary_codec NOT IN ('h264', 'hevc')`，排除无视频编码的图文作品；注：`ffprobe` 可能将 `bytevc2` 报为 `vvc`）
- `author_sec_uid`：按作者过滤
- `published_from` / `published_to`：发布时间范围（ISO-8601）
- `sort`：`first_seen_desc`（默认，按 `works.first_seen_at DESC, works.id DESC`）/ `published_desc` / `published_asc` / `disappeared_desc` / `size_desc` / `source_order`（按关系表 `sort_position ASC`，仅在指定单个非 `all` `source` 或单个 `collection_id` 时允许，否则返回 `422 VALIDATION_ERROR`）
- `page` / `page_size` / `cursor`（`page` 与 `cursor` 互斥）

> **安全护栏**：MVP 刻意**不提供**删除已归档作品磁盘文件的批量接口，贯彻「防误删不可变档案库」定位；如未来需要清理误存内容，将在后续版本设计带回收站与二次确认的显式流程。

### 2.4 自定义收藏夹
| 方法 | 路径 | 说明 |
|---|---|---|
| `GET` | `/api/v1/collections` | 列出自定义收藏夹（含名称、`remote_id`、`state`、本地归档作品数、失效作品数、上游 `reported_item_count`、最近同步时间取自 `sync_cursors` 的 `collection:<remote_id>` 行、最多 4 张代表封面缩略图 URL） |
| `GET` | `/api/v1/collections/{collection_id}` | 获取单个收藏夹详情（作品列表通过 `GET /api/v1/works?collection_id={id}` 查询） |

### 2.5 媒体流分发与原文件下载
| 方法 | 路径 | 说明 |
|---|---|---|
| `GET` / `HEAD` | `/api/v1/media/{asset_id}` | 内联流式访问媒体或缩略图；资产未 `ready` 返回 `409 ASSET_NOT_READY`；完整支持 HTTP `Range`（`206 Partial Content`、`Accept-Ranges: bytes`，兼容 iOS `AVPlayer` 初始 `bytes=0-1` 探测；越界 `Range` 返回 `416 RANGE_NOT_SATISFIABLE` 并带 `Content-Range: bytes */<size>`）、强 `ETag: "<sha256>"`、`If-None-Match`、`X-Content-Type-Options: nosniff`、`Cache-Control: private, max-age=86400` |
| `GET` | `/api/v1/media/{asset_id}/download` | 以 `Content-Disposition: attachment` 触发浏览器下载原文件（`sort_order > 0` 命名为 `<aweme_id>_<role>_<sort_order:03d>.<ext>`，否则 `<aweme_id>_<role>.<ext>`）；HEVC 无法硬解时供用户一键用本地播放器打开 |

### 2.6 同步任务与下载队列
| 方法 | 路径 | 说明 |
|---|---|---|
| `GET` | `/api/v1/jobs` | 分页查询 `sync_jobs` 历史与当前运行任务（默认 `page_size=20`，上限 `100`；支持 `status`、`scope` 过滤） |
| `GET` | `/api/v1/jobs/{job_id}` | 获取单次任务详情及关联统计与脱敏错误信息 |
| `POST` | `/api/v1/jobs/trigger` | 手动触发同步；Body：`{ "account_id": 1, "scope": "...", "mode": "...", "collection_id": null }`。校验矩阵：① `all \| like \| bookmark \| collections` 允许 `mode` 为 `incremental \| deep`（默认 `incremental`），`collection_id` 必为 `null`；② `single_collection` 允许 `incremental \| deep`（默认 `incremental`），要求 `collection_id` 存在且归属 `account_id`（否则 `404`/`422`）；③ `retry_downloads` 要求 `collection_id` 为 `null` 且 `mode` 缺省或为 `single`（传 `deep` 返回 `422`）。列表同步同账号已有 `queued`/`running` 时返回 `409 CONFLICT_JOB_RUNNING`；`retry_downloads` 返回 `202 Accepted` 排队串行消费 |
| `POST` | `/api/v1/jobs/{job_id}/cancel` | 请求取消排队中或运行中的任务（协作取消，等待当前原子落盘步骤结束；取消中的 `deep` 任务禁止执行对账）；命中已终态任务幂等返回 `200 OK` 与当前任务 |
| `GET` | `/api/v1/downloads` | 分页查询近期/活跃 `download_tasks`（默认 `page_size=20`，上限 `100`；支持 `status` 过滤；运行中任务叠加内存实时 `bytes_downloaded`） |
| `POST` | `/api/v1/downloads/retry-failed` | 将所有 `media_assets.status == 'failed'`（含最近下载任务为 `url_expired`）的资产入队重试（可选 Body `{ "account_id": 1 }`，单账号时可缺省、多账号时必填；触发 `retry_downloads` 任务并返回 `202 Accepted`） |

### 2.7 系统事件与实时进度流（SSE）
| 方法 | 路径 | 说明 |
|---|---|---|
| `GET` | `/api/v1/events` | 分页查询 `system_events`（默认 `page_size=50`，上限 `100`；支持 `level`、`category`、`unacknowledged_only` 过滤） |
| `POST` | `/api/v1/events/{event_id}/ack` | 确认/已读单条告警事件（也可提供 `POST /api/v1/events/ack-all`） |
| `GET` | `/api/v1/events/stream` | `text/event-stream` 长连接（附 `Cache-Control: no-cache, no-transform` 与 `X-Accel-Buffering: no`），定时发送心跳 `: ping\n\n`（默认 `20s`）。事件类型：`job.updated`、`download.updated`（**无损状态跃迁**：启动/`succeeded`/`failed`/`url_expired`/`canceled`，绕过节流立即推送并清理节流键）、`download.progress`（仅 `running` 中间字节进度，服务端每资产节流 ≤ ~2 次/秒，**不进入**重放缓冲）、`work.archived`、`account.status_changed`、`event.created`、`resync.required`。事件 ID 采用 `<boot_id>:<seq>`，近期 `500` 条状态事件入环形缓冲；`Last-Event-ID` 的 `boot_id` 不匹配或已滑出窗口时发送 `resync.required` 引导前端回拉快照。限制全局并发连接数（默认 `20`，超限返回 `503`）与每订阅者有界队列（满队优先丢弃 `download.progress`，仍满则断开连接促其重连同步）；`lifespan` 停机时主动通知所有连接退出 |

### 2.8 全局设置
| 方法 | 路径 | 说明 |
|---|---|---|
| `GET` | `/api/v1/settings` | 读取全局限速、并发、增量早停阈值、单轮回填页数预算、是否附带下载作者头像/视频独立音轨等设置 |
| `PATCH` | `/api/v1/settings` | 更新全局设置（严格范围校验，例如 `request_delay_min_sec >= 1.0`、`download_concurrency` 限制 `1..4` 防止误配引发风控） |

---

## 3. 远期跨端接口预留（Planned — 不在 MVP 实现）

| 目标版本 | 端点草案 | 用途 |
|---|---|---|
| `v0.2` | `POST /api/v1/auth-browser/sessions` | 按需拉起可选 `Playwright + noVNC` 会话容器，用于网页内扫码登录与人工验证 |
| `v0.2` | `GET/POST/DELETE /api/v1/tags`、`PATCH /api/v1/works/{work_id}/notes` | 个人标签与作品备注 |
| `v0.2` | `GET/POST/PATCH /api/v1/notifiers` | 外部通知渠道（Webhook / Bark / Telegram / 飞书）与测试发送 |
| `v0.3` | `GET /api/v1/sync/changes?since_seq={n}&limit=500` | 基于 `change_log.seq` 的无时钟漂移增量变更流，支撑 iOS/macOS/Windows/Android 本地 SQLite 缓存同步 |
| `v0.3` | `GET /api/v1/media/{asset_id}/stream/h264` | 按需转码并缓存的 H.264 兼容流 |
| `v0.3` | `POST /api/v1/maintenance/scrub`、`POST /api/v1/maintenance/rebuild-index` | SHA-256 盘面完整性巡检与脱库索引重建 |

## 4. `GET /api/v1/system/dashboard`

成功返回 `200 OK` 和 `Cache-Control: no-store`。`password` 模式接受会话 Cookie 或 Bearer Token，未认证返回 `401 UNAUTHORIZED`。数据库字段来自同一 SQLite 只读事务快照，文件系统容量在事务退出后探测。

| 查询参数 | 范围与默认值 |
|---|---|
| `account_id` | 可选，`1..9223372036854775807`。省略时统计全库，已软归档的账号仍可查询。账号不存在时返回 `404 NOT_FOUND`，消息为 `Account not found` |
| `days` | `7..90`，默认 `30`，包含本地当天 |
| `tz_offset_minutes` | `-720..840`，默认 `0`。使用 `local - UTC` 的固定分钟偏移，例如 UTC+8 传 `480`，UTC-5 传 `-300`。显式正号在 URL 中写为 `%2B` |

参数值接受可带 `+` 或 `-` 的 ASCII 十进制整数。布尔值、小数、超出范围的整数和未知参数均返回 `422 VALIDATION_ERROR`。响应顶层包含 UTC 时间 `generated_at`、当前 `account_id`（全库为 `null`）和下列分组。

### 4.1 档案摘要与分布

- `summary` 返回 `total_works`、`archived_works`、`pending_or_failed_works`、`metadata_only_works`、`unavailable_works`、`unavailable_retained_works`、`total_collections`、`last_sync_at`、`unacknowledged_events`。
- 全库直接统计作品。按账号查询时合并作品关系和收藏夹成员，按作品去重。`present` 与 `removed_from_source` 均纳入统计。收藏夹数包含该范围内所有收藏夹记录。`pending_or_failed_works` 等于 `pending`、`downloading`、`partial`、`failed` 之和。`unavailable_works` 统计所有非 `active` 作品，其中 `archived` 或 `partial` 的作品同时计入 `unavailable_retained_works`。
- `last_sync_at` 为最近一次 `succeeded` 或 `partial_succeeded` 的 `deep` 或 `incremental` 同步的结束时间，缺省为 `null`。`unacknowledged_events` 统计未确认的 `warning` 和 `error` 事件。按账号查询时，两项均按记录所属账号筛选。
- `distributions` 返回 `by_archive_status`、`by_work_type`、`by_source`、`by_availability`、`by_codec`。所有枚举键均返回，无记录时为 `0`。同一作品可计入多个来源，每个来源分别按作品去重。`by_source` 的键为 `like`、`bookmark`、`collection`、`manual_url`、`local_import`，其中 `collection` 按收藏夹成员统计，账号查询中的 `local_import` 恒为 `0`。
- `by_codec` 包含 `h264`、`hevc`、`other`、`unknown`。`other` 统计有编码值且属于其他编码的作品，`unknown` 仅统计无编码值的 `video`。

### 4.2 下载与待处理项

`downloads.queued` 与 `downloads.running` 按任务数统计。其余下载状态按资产统计，仅纳入远端且仍为 `active` 的作品中状态为 `pending` 或 `failed` 的资产。同一资产有排队或运行任务时跳过失败历史。全局先为每个资产选出一个 `failed` 或 `url_expired` 任务，优先选取有 `next_retry_at` 的任务，同优先级取最大任务 ID。账号筛选使用代表任务的所属账号。

| 字段 | 计数口径 |
|---|---|
| `scheduled_retry` | 有 `next_retry_at`，所属账号有效且未归档 |
| `paused_account_retry` | 有 `next_retry_at`，所属账号无效、缺失或已归档 |
| `pending_retry` | `scheduled_retry + paused_account_retry`，与 `/system/stats` 的 `pending_retry_downloads` 同口径 |
| `exhausted` | 无 `next_retry_at`，错误可重试且已用完尝试次数 |
| `non_retryable` | 其余无 `next_retry_at` 的代表任务 |
| `manual_attention` | `exhausted + non_retryable` |
| `attention_total` | `manual_attention + paused_account_retry`，包含超出列表上限的记录 |

`attention_items` 最多返回 10 条，依次列出 `exhausted`、`non_retryable`、`paused_account`。同类按 `finished_at`、`updated_at`、`created_at` 中首个非空时间倒序，再按任务 ID 倒序。每项包含 `id`、`job_id`、`work_id`、`aweme_id`、`work_desc`、`asset_id`、`asset_role`、`asset_sort_order`、`account_id`、`account_label`、`account_nickname`、`account_archived_at`、`status`、`retry_state`、`error_code`、`last_error`、`attempt_count`、`max_attempts`、`next_retry_at`、`finished_at`、`updated_at`。仅 `paused_account` 保留 `next_retry_at`，其余项为 `null`。`work_desc` 合并空白后最多 120 字符。

### 4.3 存储、趋势与近期同步任务

- `storage.total_size_bytes` 与 `storage.by_work_type` 汇总统计范围内 `works.total_size_bytes`，各作品类型均返回。`data_total_bytes`、`data_used_bytes`、`data_free_bytes` 和对应的 `library_*` 为目录所在文件系统的容量，与账号筛选无关。目录探测失败时该组容量均为 `null`，任一探测失败时 `same_filesystem` 为 `null`，否则按两目录的设备号判定。`/system/stats` 的可用容量字段仍为整数，探测失败时为 `0`。
- `trend` 返回 `days`、`tz_offset_minutes` 及 `points`。`points` 按本地日期升序，每天返回 `{ "date": "YYYY-MM-DD", "discovered": 0, "archived": 0 }`，空日期补零。窗口从首日本地零点起，到本地当天次日零点止，含起点。`discovered` 按 `first_seen_at` 计数。`archived` 仅计入当前为 `archived` 且 `archived_at` 在窗口内的作品。
- `recent_jobs` 按任务 ID 倒序返回最多 8 项。每项包含 `id`、`account_id`、`account_label`、`account_nickname`、`account_archived_at`、`scope`、`target_ref`、`mode`、`trigger`、`status`、`works_seen`、`works_created`、`works_updated`、`works_disappeared`、`assets_downloaded`、`assets_failed`、`current_stage`、`error_code`、`error_message`、`started_at`、`finished_at`、`created_at`。
- `recent_jobs[].error_message` 与 `attention_items[].last_error` 会遮蔽凭据及 HTTP(S) URL，合并连续空白，超出 240 字符时以 `…` 结尾。
