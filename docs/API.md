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
| `GET` | `/api/v1/accounts` | 列出账号列表（返回脱敏 `credentials_meta`、`auth_status`、调度与闲时休眠设置、`quiet_hours_active` / `quiet_hours_until` 实时评估态及各维度 `sync_cursors` 摘要） |
| `POST` | `/api/v1/accounts` | 初始化/创建账号记录（`label`、`adapter_name` 及可选调度与闲时休眠字段 `quiet_hours_enabled`、`quiet_hours`、`quiet_hours_tz_offset_minutes`） |
| `PATCH` | `/api/v1/accounts/{account_id}` | 更新展示名、可选手工兜底 `sec_uid`、`sync_enabled`、`sync_scopes`、`poll_interval_minutes`（`>= 15`）、`deep_sync_interval_days`（`>= 1`）以及闲时休眠配置 `quiet_hours_enabled`、`quiet_hours`、`quiet_hours_tz_offset_minutes`（已归档账号修改非 `label` 字段返回 `409 ACCOUNT_ARCHIVED`） |
| `PUT` | `/api/v1/accounts/{account_id}/credentials` | 导入/更新抖音凭据（请求体上限 **`512 KB`**）；支持 `format`: `"auto" \| "header" \| "cookie_editor_json" \| "storage_state_json" \| "netscape_txt"` 与可选 `user_agent`、手工兜底 `sec_uid`、`verify_now: true`。服务端加密入库；`verify_now=false` 置 `paused_manual`（"凭据已保存，待验证"）；`verify_now=true` 立即执行 `check_session` 并返回脱敏状态与缺失关键键提示（`sec_uid` 冲突返回 `409 CONFLICT_ACCOUNT_DUPLICATE`）。解析失败**仅**返回格式类别与行号，严禁将原始 Cookie 输入片段写入 `error.details` 或日志 |
| `POST` | `/api/v1/accounts/{account_id}/check-session` | 手动探测当前登录态是否有效（单账号最小调用间隔 `10s` 节流；`paused_manual` 下成功保持 `paused_manual`，失败迁移至对应异常态） |
| `POST` | `/api/v1/accounts/{account_id}/pause` | 手动暂停定时同步（置 `paused_manual`，不改写 `sync_enabled`） |
| `POST` | `/api/v1/accounts/{account_id}/resume` | 人工处理登录过期、验证或手动暂停后恢复调度（先执行 `check_session` 确认可用，通过后置 `active` 并清除 `cooldown_until`） |

**账号闲时休眠字段与门控规则**：
- 请求/响应配置字段：`quiet_hours_enabled: bool`（默认 `false`）、`quiet_hours: Array<{ start: "HH:MM", end: "HH:MM" }>`（默认 `[]`）、`quiet_hours_tz_offset_minutes: int`（默认 `480`，范围 `-720..840`，采用 `local - UTC` 固定分钟偏移，严禁传入 `bool`）。
- 只读响应计算字段：`quiet_hours_active: bool`（当前是否处于休眠时段内；已归档账号恒为 `false`）、`quiet_hours_until: string | null`（当前处于休眠时返回本次连续休眠结束的 UTC ISO-8601 时间，跨午夜连续时段自动无缝合并至次日终点；未休眠或已归档时为 `null`）。
- 校验规则（违规返回 `422 VALIDATION_ERROR`）：
  - `PATCH /api/v1/accounts/{account_id}` 拒绝向 `quiet_hours_enabled`、`quiet_hours`、`quiet_hours_tz_offset_minutes` 显式传入 `null`。
  - 最多 3 个时段；`start` 与 `end` 须为严格 ASCII 24 小时制 `HH:MM`（`00:00`–`23:59`），且 `start != end`（当 `start > end` 表示跨午夜，采用左闭右开 `[start, end)` 判定）。
  - 拒绝完全重复的 `(start, end)`；允许非满 24 小时的重叠或相邻时段并保持输入顺序；合并后覆盖全天 24 小时（`[0, 1440)`）则拒绝。
  - 创建或更新后的最终合并态中，若 `quiet_hours_enabled = true` 且 `quiet_hours` 为空，拒绝请求。
- 调度门控边界：休眠仅作用于后台自动调度器（`SyncScheduler`），在休眠窗口内跳过该账号的定时增量/深扫同步（且不刷新抖动状态）以及定时自动下载重试（保留既有 `next_retry_at`，离开休眠窗口后再执行）；**不拦截**任何手动触发同步、手动单链归档、手动下载重试、凭据检查/恢复以及运行中任务。

### 2.3 作品库查询、原始 JSON 与手动归档
| 方法 | 路径 | 说明 |
|---|---|---|
| `GET` | `/api/v1/works` | 分页查询作品库，支持多维筛选与排序（详见下方参数） |
| `GET` | `/api/v1/works/{work_id}` | 获取单作品完整标准化详情（支持可选查询参数 `account_id` 作用域计算顶层 `liked`/`bookmarked`；含作者/音乐/统计快照、全部 `relations`、所属 `collections`、全部 `interactions`、`media_assets` 清单与播放/缩略图 URL、近期 `snapshots`、编码兼容标志） |
| `PUT` | `/api/v1/works/{work_id}/interaction` | 切换作品点赞或收藏状态并按可用性自动与抖音双向同步（详见第 6 节） |
| `POST` | `/api/v1/works/{work_id}/interaction/sync` | 手动向抖音探测并同步该作品的点赞与收藏状态（详见第 6 节） |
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
- `sort`：`first_seen_desc`（默认，按 `works.first_seen_at DESC, works.id DESC`）/ `published_desc` / `published_asc` / `disappeared_desc` / `size_desc` / `source_order`（按关系表 `sort_position ASC`，仅在指定单个非 `all` `source` 或单个 `collection_id` 时允许，否则返回 `422 VALIDATION_ERROR`）/ `random`（可播优先分层 + 按作者循环偏移分层的确定性随机推荐序）
- `seed`：`int`（`1..9007199254740991`，仅在 `sort=random` 时允许，否则返回 `422 VALIDATION_ERROR`；省略时服务端自动生成随机种子并写入 `next_cursor`，翻页传入不匹配的 `seed` 与 `cursor` 返回 `422 VALIDATION_ERROR`）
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
| `GET` | `/api/v1/events/stream` | `text/event-stream` 长连接（附 `Cache-Control: no-cache, no-transform` 与 `X-Accel-Buffering: no`），定时发送心跳 `: ping\n\n`（默认 `20s`）。事件类型：`job.updated`、`download.updated`（**无损状态跃迁**：启动/`succeeded`/`failed`/`url_expired`/`canceled`，绕过节流立即推送并清理节流键）、`download.progress`（仅 `running` 中间字节进度，服务端每资产节流 ≤ ~2 次/秒，**不进入**重放缓冲）、`work.archived`、`work.interaction_updated`、`account.status_changed`、`event.created`、`resync.required`。事件 ID 采用 `<boot_id>:<seq>`，近期 `500` 条状态事件入环形缓冲；`Last-Event-ID` 的 `boot_id` 不匹配或已滑出窗口时发送 `resync.required` 引导前端回拉快照。限制全局并发连接数（默认 `20`，超限返回 `503`）与每订阅者有界队列（满队优先丢弃 `download.progress`，仍满则断开连接促其重连同步）；`lifespan` 停机时主动通知所有连接退出 |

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

## 5. 外接存储管理

以下路径以 `/api/v1/storage` 为前缀。所有响应均携带 `Cache-Control: no-store`。`password` 模式要求 Web 会话，Bearer API Key 返回 `403 FORBIDDEN`。所有 POST 请求均校验同源。JSON 请求体禁止未声明字段。

| 方法 | 相对路径 | 请求体 | 成功响应 |
|---|---|---|---|
| GET | 空路径 | 无 | `200 StorageStatusView` |
| POST | `/reload` | 无 | `200 StorageStatusView` |
| GET | `/mounts` | 无 | `200 StorageMountsResponse` |
| POST | `/probe` | `StorageProbeInput` | `200 StorageProbeView` |
| POST | `/migrations` | `StorageMigrationInput` | `202 StorageMigrationDetailView` |
| GET | `/migrations` | 无，查询参数 `page=1` 和 `page_size=50` | `200 StorageMigrationListResponse` |
| GET | `/migrations/{migration_id}` | 无 | `200 StorageMigrationDetailView` |
| POST | `/migrations/{migration_id}/cancel` | 无 | `200 StorageMigrationDetailView` |
| POST | `/migrations/{migration_id}/cleanup-source` | `StorageCleanupInput` | `202 StorageMigrationDetailView` |
| POST | `/switch` | `StorageSwitchInput` | `200 StorageSwitchResponse` |
| POST | `/reset-to-default` | `StorageResetInput` | `200 StorageSwitchResponse` |

`migration_id` 为正整数且小于 `2^63`。`page` 范围为 `1–2147483647`，`page_size` 范围为 `1–100`。失败响应使用统一的 `{ error: { code, message, details } }`。

### 5.1 请求字段

| Schema | 必填字段 | 可选字段和默认值 |
|---|---|---|
| `StorageProbeInput` | `path: string` | 无 |
| `StorageMigrationInput` | `target_path: string` | `source_policy: "keep_source" \| "delete_source" = "keep_source"`，`conflict_policy: "abort" \| "skip" = "abort"`，`verify_readback=true`，`allow_missing_source_files=false`，`confirm_non_empty=false`，`confirm_mismatch=false`，`discard_staged_uploads=false` |
| `StorageSwitchInput` | `target_path: string` | `confirm_non_empty=false`，`confirm_mismatch=false`，`discard_staged_uploads=false` |
| `StorageResetInput` | 无，发送 `{}` 使用默认值 | `confirm_non_empty=false`，`confirm_mismatch=false`，`discard_staged_uploads=false` |
| `StorageCleanupInput` | `confirm_source_path: string`，需与迁移详情的 `source_path` 完全一致 | 无 |

### 5.2 状态、挂载与探测

下列响应中的数值为整数。所有列出字段均会返回，可空字段使用 `null`。

```ts
type StorageSource = "env_default" | "database"
type StorageHealth = "online" | "read_only" | "offline"

interface StorageDiskView {
  total_bytes: number | null
  used_bytes: number | null
  free_bytes: number | null
}

interface StorageLibraryView {
  root: string | null
  available: boolean
  writable: boolean
}

interface StorageBlockersView {
  active_sync_jobs: number
  active_download_tasks: number
  active_import_batches: number
  staged_upload_batches: number[]
}

interface StorageStatusView {
  source: StorageSource
  health: StorageHealth
  health_code: string | null
  health_message: string | null
  checked_at: string
  configured: boolean
  configured_path: string
  default_path: string
  vault_id: string | null
  fs_type: string | null
  data_fs_type: string | null
  mount_point: string | null
  is_network_fs: boolean | null
  supports_hardlink: boolean | null
  library: StorageLibraryView
  data: StorageDiskView
  library_disk: StorageDiskView
  same_filesystem_as_data: boolean | null
  works_count: number
  media_files_count: number
  media_total_bytes: number
  service_uid: number
  service_gid: number
  blockers: StorageBlockersView
  active_migration: StorageMigrationDetailView | null
  latest_migration: StorageMigrationDetailView | null
}

interface StorageMountView extends StorageDiskView {
  path: string
  fs_type: string
  is_network_fs: boolean
  read_only: boolean
  is_current: boolean
  is_same_fs_as_current: boolean | null
  has_existing_library: boolean
  writable_hint: boolean
  warnings: string[]
}

interface StorageMountsResponse {
  mounts: StorageMountView[]
  allowed_roots: string[]
  checked_at: string
}

interface StorageProbeView {
  valid: boolean
  checked_at: string
  path: string | null
  exists: boolean
  creatable: boolean
  writable: boolean
  read_only_fs: boolean
  error_code: string | null
  error_message: string | null
  fs_type: string | null
  mount_point: string | null
  is_network_fs: boolean | null
  supports_hardlink: boolean | null
  max_file_bytes: number | null
  vault_id: string | null
  is_empty: boolean | null
  has_unrelated_entries: boolean | null
  total_bytes: number | null
  used_bytes: number | null
  free_bytes: number | null
  existing_works_count: number
  works_count_truncated: boolean
  db_ready_works_count: number
  sample_checked_works: number
  sample_matched_works: number
  estimated_required_bytes: number | null
  reserve_bytes: number | null
  sufficient_space_for_migrate: boolean | null
  requires_non_empty_confirmation: boolean
  requires_mismatch_confirmation: boolean
  service_uid: number
  service_gid: number
  warnings: string[]
}
```

- `media_files_count` 和 `media_total_bytes` 统计数据库中 `ready` 的媒体。容量字段来自目录所在文件系统。
- `sample_checked_works` 最多为 20。匹配要求作品的就绪媒体路径均存在于目标目录。迁移时另行校验文件内容。
- `requires_non_empty_confirmation` 表示发现归档布局之外的顶层条目。`requires_mismatch_confirmation` 表示目标没有 vault 标记，或其标记与当前 vault 不同。对于新建的无标记迁移目标，后端在切换成功时写入标记。仅切换和重置均要求确认无标记目标。
- `POST /probe` 只接收路径，返回路径和归档事实。迁移、切换和重置请求会重新检查目录。普通切换需要已存在的可写目录，迁移和重置可创建通过检测的目录。
- `GET /api/v1/system/stats` 返回 `storage_status`、`storage_migration_active`。仪表盘在 `storage` 中返回同名字段。迁移处于 `running` 或 `switching` 时，`storage_migration_active` 为 `true`。切换完成后的源目录清理期间，该字段为 `false`，归档可继续写入。

### 5.3 迁移与切换

```ts
interface StorageMigrationView {
  id: number
  mode: "migrate" | "switch_only"
  status: "running" | "switching" | "succeeded" | "failed" | "canceled" | "interrupted"
  source_policy: "keep_source" | "delete_source"
  conflict_policy: "abort" | "skip"
  verify_readback: boolean
  allow_missing_source_files: boolean
  same_filesystem: boolean | null
  target_vault_id: string | null
  current_stage: string | null
  cancel_requested: boolean
  works_total: number
  works_processed: number
  works_copied: number
  works_skipped: number
  works_failed: number
  orphan_works_count: number
  files_total: number
  files_copied: number
  files_skipped: number
  files_failed: number
  bytes_total: number
  bytes_copied: number
  bytes_skipped: number
  bytes_verified: number
  failures_truncated: boolean
  error_code: string | null
  error_message: string | null
  started_at: string
  switched_at: string | null
  finished_at: string | null
  created_at: string
  updated_at: string
  cleanup_status: "not_requested" | "pending" | "running" | "succeeded" | "partial" | "failed" | "interrupted"
  cleanup_files_deleted: number
  cleanup_files_skipped: number
  cleanup_files_failed: number
  cleanup_bytes_freed: number
  cleanup_error_message: string | null
  cleanup_started_at: string | null
  cleanup_finished_at: string | null
  can_cleanup_source: boolean
  cleanup_blocked_reason: string | null
}

interface StorageFailureView {
  code: string
  rel: string
  message: string
}

interface StorageMigrationDetailView extends StorageMigrationView {
  source_path: string
  target_path: string
  failures: StorageFailureView[]
  cleanup_failures: StorageFailureView[]
  manifest_rel_name: string | null
  manifest_sha256: string | null
}

interface StorageMigrationListResponse {
  items: StorageMigrationDetailView[]
  total: number
  page: number
  page_size: number
}

interface StorageSwitchResponse {
  storage: StorageStatusView
  migration: StorageMigrationDetailView | null
}
```

- 续迁向同一目标重新提交 `POST /migrations`。内容一致的文件计入 `files_skipped`。冲突以 `TARGET_FILE_CONFLICT` 阻断切换。`abort` 在首个冲突时停止，`skip` 继续处理其余文件。客户端可在详情中查看终态。
- 开始复制前，后端检查目标可用空间能否容纳待写入文件及最小磁盘预留。目标中已存在的同尺寸文件先从待写入量扣除，复制阶段仍校验其内容。空间或配额不足时，迁移以 `DISK_SPACE_LOW` 结束。
- 当前写入的 `current_stage` 值为 `preparing`、`scanning`、`copying`、`switching` 或 `null`。用 `cleanup_status` 跟踪清理。
- 取消拷贝会异步进入 `canceled`，已复制的目标文件保留供续迁。切换阶段取消返回 `409 STORAGE_MIGRATION_SWITCHING`。对运行中的源目录清理调用同一个取消端点时，清理停止后进入 `cleanup_status="interrupted"`，迁移仍为 `succeeded`。可以重新调用清理端点处理剩余副本。
- `cancel_requested` 默认为 `false`。后端接受取消请求后，仍在运行的拷贝或清理返回 `true`，并立即推送 `storage.migration.updated`。操作结束后该字段恢复为 `false`。
- `keep_source` 切换成功后可手动清理。`delete_source` 切换成功后启动清理。清理仅删除清单中与源、目标两份内容均匹配的文件。部分清理可重试，已成功的清理请求可幂等重放。
- `409 STORAGE_BUSY` 的 `error.details` 包含 `active_sync_jobs`、`active_download_tasks`、`active_import_batches`、`staged_batch_ids`。`409 STORAGE_IMPORT_STAGING_ACTIVE` 返回 `staged_batch_ids`。`409 STORAGE_CONFIRMATION_REQUIRED` 返回 `requires_non_empty_confirmation` 和 `requires_mismatch_confirmation`。
- 重置成功返回 `storage.source="env_default"`。默认库已经生效时 `migration` 可以为 `null`。离线时可切换到可写卷，或重置到可用的默认路径。

### 5.4 SSE

从 `GET /api/v1/events/stream` 获取下列事件。路径只出现在受保护的存储 HTTP 响应中。

- `storage.location.updated` 的 `data` 包含 `source`、`health`、`code`、`vault_id`、`checked_at`。其中 `code`、`vault_id` 可空。收到后可重新请求存储状态。
- `storage.migration.updated` 的 `data` 等于 `StorageMigrationView`。清理期间按文件更新计数，至多每秒发送一次进度快照，开始和终态另行发送。
- `storage.migration.progress` 的 `data` 包含 `id`、`current_stage`（固定为 `copying`）、`cancel_requested`、`files_total`、`files_copied`、`files_skipped`、`files_failed`、`bytes_total`、`bytes_copied`、`bytes_skipped`、`bytes_verified`、`works_processed`、`works_copied`、`works_skipped`、`works_failed`。进度消息节流发送。重连后可请求迁移详情读取当前计数。
- 存储系统事件以 `event.created` 推送。`data` 包含 `id`、`account_id`、`job_id`、`work_id`、`level`、`category`、`code`、`message`、`detail`、`acknowledged_at`、`created_at`、`account_label`、`account_nickname`、`account_archived_at`。`category` 固定为 `system`，账号、任务和作品关联字段为 `null`，新事件的 `acknowledged_at` 为 `null`。存储状态变化的 `detail` 使用 `storage_status`，迁移终态使用 `migration_id` 和 `status`，清理终态使用 `migration_id` 和 `cleanup_status`，启动中断恢复记录使用 `migration_id`。`STORAGE_RECOVERED` 的 `detail` 为 `null`。

---

## 6. 作品点赞 / 收藏互动与双向同步

### 6.1 `WorkSummary` / `WorkDetail` 新增互动元数据字段

`GET /api/v1/works` 与 `GET /api/v1/works/{work_id}` 返回的作品对象新增以下字段（当传入 `account_id` 时，顶层布尔与同步状态按该账号作用域计算；缺省时聚合全部账号与全局本地记录）：

```ts
type InteractionSyncStatus =
  | "synced"
  | "local_only"
  | "pending_sync"
  | "sync_failed"
  | "upstream_unavailable"

interface WorkInteractionView {
  account_id: number | null
  account_label: string | null
  account_nickname: string | null
  account_archived_at: string | null
  liked: boolean
  bookmarked: boolean
  liked_updated_at: string | null
  bookmarked_updated_at: string | null
  liked_sync_status: InteractionSyncStatus
  bookmarked_sync_status: InteractionSyncStatus
  liked_synced_at: string | null
  bookmarked_synced_at: string | null
  last_sync_error: string | null
  updated_at: string | null
}
```

- 作品顶层字段：`digg_count: number | null`、`collect_count: number | null`、`liked: boolean`、`bookmarked: boolean`、`liked_sync_status: InteractionSyncStatus | null`、`bookmarked_sync_status: InteractionSyncStatus | null`、`interactions: WorkInteractionView[]`。
- `GET /api/v1/works?source=like|bookmark`：自动合并 `work_relations` 与 `work_interactions`——本地或双向点赞/收藏的博主作品会出现在对应列表中；当某活跃作品已明确在 `work_interactions` 取消点赞/收藏（`0`）时，不再命中对应 `source` 筛选；失效作品则始终以 ReDou 本地保存状态为准。

### 6.2 `PUT /api/v1/works/{work_id}/interaction`

请求体（`liked` 与 `bookmarked` 至少传一个）：

```json
{
  "account_id": 1,
  "liked": true,
  "bookmarked": null
}
```

- **目标账号解析**：
  - 本地离线作品（`aweme_id` 匹配 `local_*`）：固定 `account_id = null`，仅更新本地数据库并重写 `meta.json`，返回 `sync_outcome = "local_only"`，**绝不触发任何抖音上游请求**。
  - 若显式传入已归档账号 ID：拒绝并返回 `409 ACCOUNT_ARCHIVED`。
  - 若省略 `account_id`：优先选取与该作品存在关联（关系 / 博主 / 收藏夹 / 互动记录）的 `active` 账号，其次回退到任一 `active` 账号、关联未归档账号或唯一未归档账号；无可用账号时以全局本地记录（`account_id = null`）保存。
- **全局开关（默认关闭）**：受 `GET/PATCH /api/v1/settings` 中的 `interaction_upstream_sync_enabled`（默认 `false`）控制。开关关闭时，`PUT /api/v1/works/{work_id}/interaction` 仅本地落盘（`sync_outcome = "local_only"`），**不发送任何抖音上游请求**，避免写接口触发风控；且正常列表/博主同步仍会持续拉取账号在抖音已有的点赞/收藏状态（不会覆写已显式设置的 `local_only` 记录）。
- **执行与双向同步策略**（当 `interaction_upstream_sync_enabled = true` 时）：
  1. 先在短写事务内持久化本地 `work_interactions`（状态置 `pending_sync` 或 `local_only`），保证本地状态即时落盘不丢失。
  2. 若为抖音作品且解析到可用 `active` 账号（未处于限流冷却期）：先调用上游 `fetch_work_detail` 探测原作品是否仍存在。
     - **原作品仍存在（`active`）**：非破坏性刷新元数据，若上游 `user_digged`/`collect_stat` 与目标状态不同则调用抖音点赞/收藏接口写回，更新 `digg_count`/`collect_count` 与已有关系状态，标记 `synced` 并返回 `sync_outcome = "synced"`、`video_available = true`。
     - **原作品已失效/删除/私密/受限**：更新 `works.availability` 并原子写入 `raw_tombstone.json`（不覆写 `raw_initial.json`/`raw_latest.json` 及已归档媒体），**保留本地状态为准**，标记 `upstream_unavailable` 并返回 `sync_outcome = "upstream_unavailable"`、`video_available = false`。
     - **遇到登录过期、平台验证或限流**：立即按安全底线熔断账号（`session_expired` / `verification_required`）或设置退避冷却（`cooldown_until`），同时保留本地状态并返回 `200 OK` + `sync_outcome = "sync_failed"` 及脱敏 `sync_error_code`。

响应体 `WorkInteractionResult`：

```json
{
  "work_id": 42,
  "aweme_id": "7432109876543210987",
  "availability": "active",
  "account_id": 1,
  "liked": true,
  "bookmarked": false,
  "liked_sync_status": "synced",
  "bookmarked_sync_status": "local_only",
  "digg_count": 1201,
  "collect_count": 88,
  "sync_outcome": "synced",
  "video_available": true,
  "sync_error_code": null,
  "message": "已点赞并同步至抖音",
  "interaction": { "...": "WorkInteractionView" },
  "interactions": [{ "...": "WorkInteractionView" }]
}
```

### 6.3 `POST /api/v1/works/{work_id}/interaction/sync`

请求体：

```json
{
  "account_id": 1,
  "direction": "auto"
}
```

- `direction` 支持 `"auto"`（默认：检测视频是否存在；仅当 `interaction_upstream_sync_enabled = true` 且本地存在 `sync_failed`/`pending_sync` 变更时推送到抖音，否则仅以抖音当前 `user_digged`/`collect_stat` 拉取对齐）、`"pull"`（仅在视频仍存在时拉取上游状态）、`"push"`（将本地状态推送到抖音；若 `interaction_upstream_sync_enabled = false` 返回 `409 INTERACTION_UPSTREAM_SYNC_DISABLED`）。
- 若上游探测发现视频已失效，同样保留 ReDou 本地已存状态不变，标记 `upstream_unavailable` 并返回 `WorkInteractionResult`。

### 6.4 SSE `work.interaction_updated` 事件

点赞/收藏变更或手动同步完成后通过 `/api/v1/events/stream` 推送：

```json
{
  "id": 42,
  "work_id": 42,
  "aweme_id": "7432109876543210987",
  "account_id": 1,
  "liked": true,
  "bookmarked": false,
  "liked_sync_status": "synced",
  "bookmarked_sync_status": "local_only",
  "availability": "active",
  "digg_count": 1201,
  "collect_count": 88
}
```
