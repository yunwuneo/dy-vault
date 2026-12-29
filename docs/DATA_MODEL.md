# DATA_MODEL.md — 数据模型与 SQLite 存储设计

> **数据库引擎**：SQLite 3（最低版本 **`>= 3.34.0`** 且启用 `ENABLE_FTS5`，满足 `trigram` 与 `case_sensitive 0` 要求；`WAL` 模式 + `FTS5`）  
> **迁移工具**：Alembic（ORM 使用 SQLAlchemy 2.0 async + `aiosqlite`；`env.py` 启用 `render_as_batch=True`，凡涉及重建表的 batch 迁移须显式关闭并在末尾恢复 `foreign_keys`，紧接执行 `PRAGMA foreign_key_check`）  
> **PRAGMA 与写串行约定**：仅在应用启动初始化阶段执行一次 `PRAGMA journal_mode=WAL`；每条新连接 hook 设置 `foreign_keys=ON`、`busy_timeout=5000`、`synchronous=NORMAL`、`temp_store=MEMORY`；全部写事务经进程内 `asyncio.Lock` + `BEGIN IMMEDIATE` 串行执行（规避延迟事务 `DEFERRED` 升级写锁时跳过 `busy_timeout` 抛 `SQLITE_BUSY`）；优雅退出时执行 `PRAGMA optimize` 与 `PRAGMA wal_checkpoint(TRUNCATE)`  
> **配套文档**：[ARCHITECTURE.md](../ARCHITECTURE.md) · [API.md](./API.md) · [ROADMAP.md](../ROADMAP.md)

---

## 1. 实体关系总览

```mermaid
erDiagram
    accounts ||--o{ work_relations : "has"
    accounts ||--o{ work_interactions : "interacts"
    accounts ||--o{ collections : "owns"
    accounts ||--o{ sync_cursors : "tracks"
    accounts ||--o{ sync_jobs : "runs"
    accounts ||--o{ system_events : "emits"

    works ||--o{ work_relations : "linked_by"
    works ||--o{ work_interactions : "tracks_interaction"
    works ||--o{ collection_items : "grouped_in"
    works ||--o{ media_assets : "contains"
    works ||--o{ work_snapshots : "records"
    works ||--o{ download_tasks : "queued_for"

    collections ||--o{ collection_items : "includes"
    media_assets ||--o{ download_tasks : "fetched_by"
    sync_jobs ||--o{ download_tasks : "spawns"
```

### 核心建模原则
1. **单作品唯一去重**：`works` 以 `(platform, aweme_id)` 唯一标识。同一作品同时被点赞、默认收藏并加入多个自定义收藏夹时，仅存储 **1 份**文件与核心记录。
2. **实体与来源关系分离**：
   - 点赞、默认收藏与手动提交单链记录在 `work_relations`。
   - 自定义收藏夹及其作品归属单独记录在 `collections` + `collection_items`（避免把可空 `collection_id` 混入联合唯一键触发 SQLite `NULL != NULL` 重复行问题）。
3. **多账号字段前置**：MVP 虽以单账号界面起步，但 `work_relations`、`collections`、`sync_cursors`、`sync_jobs`、`system_events` 均包含 `account_id` 外键，v0.2 扩展多账号无需破坏性迁表。
4. **防丢失与防级联误删语义**：禁止因上游同步未命中而 `DELETE` `works` 或 `media_assets`；删除/消失仅推进 `state` 与 `availability`。所有核心归档外键一律采用 **`ON DELETE RESTRICT`**（禁止 `ON DELETE CASCADE`，防止误操作 SQL 或 SQLite `batch_alter_table` 静默级联清空数据并绕过 `AFTER DELETE` 触发器 / `change_log`）；仅可空审计关联使用 `ON DELETE SET NULL`。
5. **时间格式统一**：全部时间戳列以 **UTC ISO-8601 字符串**（`YYYY-MM-DDTHH:MM:SS.ffffffZ`）存储，确保 SQLite 字典序与时间序完全一致；上游原始发布秒级时间戳另存 `published_at_unix` 供核对。

---

## 2. 核心表结构定义

### 2.1 `accounts` — 抖音来源账号（MVP 单行，预留多账号）
| 字段 | 类型 / 约束 | 说明 |
|---|---|---|
| `id` | `INTEGER PRIMARY KEY AUTOINCREMENT` | 内部账号 ID |
| `platform` | `TEXT NOT NULL DEFAULT 'douyin'` | 平台标识 |
| `label` | `TEXT NOT NULL` | 用户自定义展示名（如 `主账号`） |
| `sec_uid` | `TEXT` | 探测获得的抖音 `sec_uid`（与 `platform` 建部分唯一索引 `WHERE sec_uid IS NOT NULL`） |
| `uid` | `TEXT` | 探测获得的账号 UID（可选） |
| `nickname` | `TEXT` | 账号昵称快照 |
| `adapter_name` | `TEXT NOT NULL DEFAULT 'f2'` | 绑定的采集适配器名 |
| `credentials_enc` | `TEXT` | `AES-256-GCM` 加密后的 JSON 载荷（含 Cookie 键值、可选 `user_agent`、导入格式；12 字节随机 nonce、base64url、固定 AAD `dy-vault:account:{id}:credentials:v1`），格式 `v1:<b64url_nonce>:<b64url_ct_tag>` |
| `credentials_meta_json` | `TEXT NOT NULL DEFAULT '{}'` | 脱敏摘要 JSON：`{ "present_keys": [...], "missing_recommended_keys": [...], "cookie_count": 18, "fingerprint_sha256_8": "ab12cd34" }` |
| `credentials_updated_at` | `TEXT` | 最近更新凭据时间 |
| `auth_status` | `TEXT NOT NULL DEFAULT 'unconfigured'` | `active` / `unconfigured` / `session_expired` / `verification_required` / `paused_manual` / `error` |
| `auth_status_reason` | `TEXT` | 脱敏后的状态原因摘要 |
| `last_health_check_at` | `TEXT` | 最近会话探测时间 |
| `cooldown_until` | `TEXT` | 限流退避截止时间（此时间前跳过自动调度） |
| `sync_enabled` | `INTEGER NOT NULL DEFAULT 1` | `0/1` 是否允许定时同步 |
| `sync_scopes_json` | `TEXT NOT NULL DEFAULT '["like","bookmark","collections"]'` | 启用的同步维度数组 |
| `poll_interval_minutes` | `INTEGER NOT NULL DEFAULT 120` | 增量轮询基准间隔（分钟） |
| `deep_sync_interval_days` | `INTEGER NOT NULL DEFAULT 7` | 低频深扫对账间隔（天） |
| `quiet_hours_enabled` | `INTEGER NOT NULL DEFAULT 0 CHECK (quiet_hours_enabled IN (0, 1))` | `0/1` 是否启用闲时休眠（休眠窗口内跳过定时同步与定时下载重试） |
| `quiet_hours_json` | `TEXT NOT NULL DEFAULT '[]'` | 闲时休眠时段紧凑 JSON 数组，最多 3 个时段：`[{"start":"HH:MM","end":"HH:MM"},...]`；启用时至少需配置 1 个时段，且合并后不可覆盖全天 24 小时 |
| `quiet_hours_tz_offset_minutes` | `INTEGER NOT NULL DEFAULT 480 CHECK (quiet_hours_tz_offset_minutes BETWEEN -720 AND 840)` | 休眠时段判定所用固定时区偏移（`local - UTC` 分钟数，默认 `480` 即 `UTC+8`） |
| `created_at` | `TEXT NOT NULL` | 创建时间 |
| `updated_at` | `TEXT NOT NULL` | 更新时间 |

### 2.2 `works` — 归档作品主表（不可变资产索引）
| 字段 | 类型 / 约束 | 说明 |
|---|---|---|
| `id` | `INTEGER PRIMARY KEY AUTOINCREMENT` | 内部作品 ID |
| `platform` | `TEXT NOT NULL DEFAULT 'douyin'` | 平台标识 |
| `aweme_id` | `TEXT NOT NULL` | 抖音作品 ID（应用层强制 `^[0-9]{1,32}$`） |
| `work_type` | `TEXT NOT NULL DEFAULT 'unknown'` | `video` / `image_album` / `live_album` / `unknown` |
| `availability` | `TEXT NOT NULL DEFAULT 'active'` | `active` / `missing_from_source` / `deleted_upstream` / `private_upstream` / `story_25_filtered` / `restricted_upstream` / `unknown` |
| `archive_status` | `TEXT NOT NULL DEFAULT 'pending'` | `pending` / `downloading` / `archived` / `partial` / `metadata_only` / `failed` |
| `is_stub` | `INTEGER NOT NULL DEFAULT 0` | `1` 表示从未获取到完整有效正文（首次见到即失效/受限） |
| `desc_text` | `TEXT NOT NULL DEFAULT ''` | 作品文案/标题 |
| `hashtags_json` | `TEXT NOT NULL DEFAULT '[]'` | 话题名称 JSON 数组（同时冗余空格拼接列 `hashtags_text` 供 FTS5 索引） |
| `hashtags_text` | `TEXT NOT NULL DEFAULT ''` | 规范化空格分隔话题文本 |
| `author_sec_uid` | `TEXT` | 作者 `sec_uid` |
| `author_uid` | `TEXT` | 作者 UID |
| `author_unique_id` | `TEXT` | 作者抖音号快照 |
| `author_nickname` | `TEXT NOT NULL DEFAULT ''` | 作者昵称快照 |
| `author_signature` | `TEXT` | 作者简介快照 |
| `music_id` | `TEXT` | 关联音乐/BGM ID |
| `music_title` | `TEXT` | 音乐标题 |
| `music_author` | `TEXT` | 音乐作者 |
| `ip_label` | `TEXT` | IP 属地（若上游载荷包含） |
| `duration_ms` | `INTEGER` | 主视频或实况/音频时长（毫秒） |
| `image_count` | `INTEGER NOT NULL DEFAULT 0` | 图文图片数量（含实况图） |
| `live_photo_count` | `INTEGER NOT NULL DEFAULT 0` | 实况图动态视频数量 |
| `primary_width` | `INTEGER` | 主视频/首图宽度 |
| `primary_height` | `INTEGER` | 主视频/首图高度 |
| `primary_codec` | `TEXT` | 主视频编码（`h264` / `hevc` / `bytevc2` / 其他） |
| `is_h265` | `INTEGER NOT NULL DEFAULT 0` | `1` 表示主视频为 HEVC/H.265（供前端兼容提示与筛选） |
| `primary_bitrate` | `INTEGER` | 主视频码率（bps） |
| `primary_fps` | `REAL` | 主视频帧率 |
| `total_size_bytes` | `INTEGER NOT NULL DEFAULT 0` | 该作品已落盘媒体总字节数（固定口径：`SUM(media_assets.file_size_bytes)`，`WHERE status = 'ready'`，不含 JSON 边车文件） |
| `digg_count` | `INTEGER` | 最近一次有效抓取时的点赞数快照 |
| `comment_count` | `INTEGER` | 评论数快照 |
| `collect_count` | `INTEGER` | 收藏数快照 |
| `share_count` | `INTEGER` | 分享数快照 |
| `published_at` | `TEXT` | 作品发布时间（UTC ISO-8601） |
| `published_at_unix` | `INTEGER` | 作品发布原始 Unix 秒时间戳 |
| `share_url` | `TEXT` | 上游分享链接（如 `https://www.douyin.com/video/...`） |
| `storage_rel_dir` | `TEXT NOT NULL` | 相对 `/library` 的稳定目录路径（如 `works/2026-11/7432109876543210987`） |
| `has_raw_initial` | `INTEGER NOT NULL DEFAULT 0` | `raw_initial.json` 是否已落盘 |
| `has_raw_latest` | `INTEGER NOT NULL DEFAULT 0` | `raw_latest.json` 是否已落盘 |
| `raw_latest_sha256` | `TEXT` | `raw_latest.json` SHA-256（用于检测元数据实质变化） |
| `first_seen_at` | `TEXT NOT NULL` | 首次发现时间 |
| `last_seen_at` | `TEXT NOT NULL` | 最近一次在任意来源中看到的时间 |
| `archived_at` | `TEXT` | 首次达到 `archived` 状态时间 |
| `disappeared_at` | `TEXT` | 首次转为非 `active` 可用状态的时间 |
| `upstream_reason` | `TEXT` | 上游失效原因码（如 `story_25_filter`、`is_delete`） |
| `created_at` | `TEXT NOT NULL` | 入库时间 |
| `updated_at` | `TEXT NOT NULL` | 更新时间 |

- **唯一索引**：`UNIQUE(platform, aweme_id)`
- **常用查询索引**：
  - `idx_works_published_at ON works(published_at DESC, id DESC)`
  - `idx_works_first_seen_at ON works(first_seen_at DESC, id DESC)`
  - `idx_works_availability ON works(availability, first_seen_at DESC)`
  - `idx_works_archive_status ON works(archive_status, updated_at DESC)`
  - `idx_works_work_type ON works(work_type, first_seen_at DESC)`
  - `idx_works_author_sec_uid ON works(author_sec_uid)`
  - `idx_works_disappeared_at ON works(disappeared_at DESC, id DESC)`
  - `idx_works_total_size_bytes ON works(total_size_bytes DESC, id DESC)`

### 2.3 `works_fts` — SQLite FTS5 全文检索虚拟表
- 使用外部内容表（External Content）与 `trigram` 分词器，零外部插件支持中英文子串匹配：
```sql
CREATE VIRTUAL TABLE works_fts USING fts5(
    desc_text,
    author_nickname,
    author_unique_id,
    hashtags_text,
    music_title,
    content='works',
    content_rowid='id',
    tokenize='trigram case_sensitive 0'
);
```
- 通过 `AFTER INSERT` / `AFTER UPDATE OF desc_text, author_nickname, author_unique_id, hashtags_text, music_title` / `AFTER DELETE` 触发器自动与 `works` 保持同步；外置内容表的 `AFTER UPDATE` 与 `AFTER DELETE` 必须严格使用 `old.*` 原始列值执行 `'delete'` 指令后再插入 `new.*`（禁止单边 `COALESCE`，以免可空列 `author_unique_id` / `music_title` 导致 FTS 索引损坏）。
- **检索路由与短词回退约定**：
  1. 先对输入 `q` 去除首尾空白；若全为 ASCII 数字且长度 `>= 6`，优先匹配 `works.aweme_id = :q`（或前缀）。
  2. 否则按空白拆分为独立词元（tokens），词元间以 `AND` 组合：
     - 长度 `>= 3` 个 Unicode 字符的词元：用双引号包裹并将内部 `"` 转义为 `""` 后拼入 FTS5 `MATCH`（避免 `-`、`*`、`:`、`OR`、`(` 等触发 FTS 语法错误）。
     - 长度 `< 3` 个 Unicode 字符的词元（如 `"猫"`、`"旅行"`）：自动回退到参数化 `LIKE '%' || :escaped_q || '%' ESCAPE '\'`（在应用层对 `%`、`_`、`\` 转义）。

### 2.4 `work_relations` — 非收藏夹来源关系（点赞 / 默认收藏 / 手动单链）
| 字段 | 类型 / 约束 | 说明 |
|---|---|---|
| `id` | `INTEGER PRIMARY KEY AUTOINCREMENT` | 主键 |
| `account_id` | `INTEGER NOT NULL REFERENCES accounts(id) ON DELETE RESTRICT` | 所属账号 |
| `work_id` | `INTEGER NOT NULL REFERENCES works(id) ON DELETE RESTRICT` | 关联作品 |
| `source_type` | `TEXT NOT NULL` | `like` / `bookmark` / `manual_url` |
| `state` | `TEXT NOT NULL DEFAULT 'present'` | `present` / `removed_from_source` |
| `sort_position` | `INTEGER` | 源列表保序键：头部扫描（`incremental` / `deep`）写入 `-sync_job.id * 1_000_000 + offset_in_scope`（`offset_in_scope` 从 `0` 递增）；`backfill_cursor` 历史续传从该维度当前 `COALESCE(MAX(sort_position), -1) + 1` 顺延递增，跨多页与重新点赞置顶均不碰撞 |
| `first_seen_at` | `TEXT NOT NULL` | 首次在此来源发现的时间 |
| `last_seen_at` | `TEXT NOT NULL` | 最近在此来源确认存在的时间 |
| `last_seen_job_id` | `INTEGER REFERENCES sync_jobs(id) ON DELETE SET NULL` | 最近命中的深扫/增量任务 ID（深扫差集统一使用 `last_seen_job_id IS NULL OR last_seen_job_id != :job_id`） |
| `removed_at` | `TEXT` | 深扫确认移出/消失的时间 |
| `source_input_url` | `TEXT` | 当 `source_type='manual_url'` 时保留已剥离无关追踪 query 参数后的规范链接（仅留规范路径或必需 `modal_id`） |

- **唯一索引**：`UNIQUE(account_id, work_id, source_type)`
- **查询索引**：`idx_work_relations_feed ON work_relations(account_id, source_type, state, first_seen_at DESC, work_id DESC)`、`idx_work_relations_order ON work_relations(account_id, source_type, state, sort_position ASC, work_id DESC)`

### 2.5 `collections` — 自定义收藏夹元数据
| 字段 | 类型 / 约束 | 说明 |
|---|---|---|
| `id` | `INTEGER PRIMARY KEY AUTOINCREMENT` | 内部收藏夹 ID |
| `account_id` | `INTEGER NOT NULL REFERENCES accounts(id) ON DELETE RESTRICT` | 所属账号 |
| `remote_id` | `TEXT NOT NULL` | 抖音收藏夹 `collects_id`（不直接用作磁盘路径名） |
| `name` | `TEXT NOT NULL` | 收藏夹名称 |
| `description` | `TEXT` | 收藏夹描述（如有） |
| `reported_item_count` | `INTEGER` | 上游宣称作品数（`total_number`） |
| `state` | `TEXT NOT NULL DEFAULT 'present'` | `present` / `removed_from_source`（若收藏夹被上游删除仍保留本地归类快照，且保持其下 `collection_items.state` 不变） |
| `cover_rel_path` | `TEXT` | 可选封面相对路径（MVP 默认直接取夹内最新作品的 `cover_thumb.webp`） |
| `raw_meta_json` | `TEXT` | 上游收藏夹原始 JSON 对象 |
| `first_seen_at` | `TEXT NOT NULL` | 首次发现时间 |
| `last_seen_at` | `TEXT NOT NULL` | 最近确认存在时间 |
| `last_seen_job_id` | `INTEGER REFERENCES sync_jobs(id) ON DELETE SET NULL` | 最近命中的收藏夹目录同步任务 ID（供深扫差集对账：`last_seen_job_id IS NULL OR last_seen_job_id != :job_id`） |
| `removed_at` | `TEXT` | 深扫确认消失时间 |
| `updated_at` | `TEXT NOT NULL` | 更新时间 |

- **唯一索引**：`UNIQUE(account_id, remote_id)`

### 2.6 `collection_items` — 收藏夹与作品多对多归属
| 字段 | 类型 / 约束 | 说明 |
|---|---|---|
| `id` | `INTEGER PRIMARY KEY AUTOINCREMENT` | 主键 |
| `collection_id` | `INTEGER NOT NULL REFERENCES collections(id) ON DELETE RESTRICT` | 所属收藏夹 |
| `work_id` | `INTEGER NOT NULL REFERENCES works(id) ON DELETE RESTRICT` | 关联作品 |
| `state` | `TEXT NOT NULL DEFAULT 'present'` | `present` / `removed_from_source` |
| `sort_position` | `INTEGER` | 夹内保序键（计算公式同 `work_relations.sort_position`） |
| `first_seen_at` | `TEXT NOT NULL` | 首次归入时间 |
| `last_seen_at` | `TEXT NOT NULL` | 最近确认存在时间 |
| `last_seen_job_id` | `INTEGER REFERENCES sync_jobs(id) ON DELETE SET NULL` | 最近命中任务 ID（深扫差集使用 `last_seen_job_id IS NULL OR last_seen_job_id != :job_id`） |
| `removed_at` | `TEXT` | 深扫确认移出时间 |

- **唯一索引**：`UNIQUE(collection_id, work_id)`
- **查询索引**：`idx_collection_items_list ON collection_items(collection_id, state, sort_position ASC, first_seen_at DESC)`

### 2.7 `media_assets` — 作品多媒体资产清单
| 字段 | 类型 / 约束 | 说明 |
|---|---|---|
| `id` | `INTEGER PRIMARY KEY AUTOINCREMENT` | 资产 ID（供 `/api/v1/media/{asset_id}` 使用） |
| `work_id` | `INTEGER NOT NULL REFERENCES works(id) ON DELETE RESTRICT` | 所属作品 |
| `role` | `TEXT NOT NULL` | `video_primary` / `image_slide` / `live_photo_video` / `audio_bgm` / `cover_origin` / `cover_thumb` / `author_avatar` |
| `sort_order` | `INTEGER NOT NULL DEFAULT 0` | 排序号（图文 `image_slide` 从 `1` 开始；**`live_photo_video.sort_order` 必须与对应 `image_slide.sort_order` 严格一致**，静态与实况混排时不得独立重排；单文件资产固定 `0`） |
| `status` | `TEXT NOT NULL DEFAULT 'pending'` | `pending` / `downloading` / `ready` / `failed` / `unavailable`（当关联 `download_task` 转为 `url_expired` 时同步置为 `failed` 并写入 `last_error`） |
| `rel_path` | `TEXT` | 相对 `/library` 路径（`ready` 时必填） |
| `mime_type` | `TEXT` | 规范化 MIME 类型（如 `video/mp4`、`image/webp`） |
| `file_size_bytes` | `INTEGER` | 实际落盘字节数 |
| `sha256` | `TEXT` | 实际落盘文件 SHA-256 |
| `width` | `INTEGER` | 宽（px） |
| `height` | `INTEGER` | 高（px） |
| `duration_ms` | `INTEGER` | 时长（ms） |
| `video_codec` | `TEXT` | 视频编码（`h264` / `hevc` / `bytevc2` 等） |
| `audio_codec` | `TEXT` | 音频编码（`aac` / `mp3` 等） |
| `bitrate` | `INTEGER` | 码率（bps） |
| `fps` | `REAL` | 帧率 |
| `gear_name` | `TEXT` | 抖音档位名称快照（如 `normal_1080_0`） |
| `is_h265` | `INTEGER NOT NULL DEFAULT 0` | `0/1` |
| `candidate_urls_json` | `TEXT NOT NULL DEFAULT '[]'` | 最近抓取到的短时效备选 `url_list`；资产达到 `ready` 后统一清空为 `'[]'`；API 列表/详情默认不透出给前端 |
| `required_headers_json` | `TEXT NOT NULL DEFAULT '{}'` | 下载所需非 Cookie 请求头（如 `Referer`、`User-Agent`；**严禁存入 Cookie**） |
| `probe_json` | `TEXT` | `ffprobe` 关键流摘要 JSON |
| `last_error` | `TEXT` | 最近一次失败原因（脱敏） |
| `created_at` | `TEXT NOT NULL` | 创建时间 |
| `updated_at` | `TEXT NOT NULL` | 更新时间 |

- **唯一索引**：`UNIQUE(work_id, role, sort_order)`
- **查询索引**：`idx_media_assets_status ON media_assets(status, work_id)`

### 2.8 `work_snapshots` — 作品状态与关键元数据变更历史
| 字段 | 类型 / 约束 | 说明 |
|---|---|---|
| `id` | `INTEGER PRIMARY KEY AUTOINCREMENT` | 主键 |
| `work_id` | `INTEGER NOT NULL REFERENCES works(id) ON DELETE RESTRICT` | 关联作品 |
| `reason` | `TEXT NOT NULL` | `initial` / `metadata_changed` / `availability_changed` / `tombstone` |
| `availability` | `TEXT NOT NULL` | 当时可用状态 |
| `desc_text` | `TEXT` | 当时文案 |
| `author_nickname` | `TEXT` | 当时作者昵称 |
| `stats_json` | `TEXT NOT NULL DEFAULT '{}'` | `{ "digg": ..., "comment": ..., "collect": ..., "share": ... }` |
| `raw_sha256` | `TEXT` | 对应原始 JSON SHA-256 |
| `captured_at` | `TEXT NOT NULL` | 捕获时间 |

> 仅在首次入库、文案/作者昵称发生变更、或可用性发生跃迁时追加记录（纯点赞数波动仅更新 `works.*_count` 与 `raw_latest.json`），避免定时巡检导致数据库无谓膨胀。

### 2.9 调度、任务与系统辅助表

- **`sync_cursors`**：记录每个账号各维度的分页回填断点与对账时间。
  - 字段：`id`, `account_id`（`ON DELETE RESTRICT`）, `scope_key`（`'like'`、`'bookmark'`、`'collections'`、`'collection:<remote_id>'`）, `backfill_cursor`, `backfill_completed` (`0/1`), `last_incremental_at`, `last_deep_sync_at`, `updated_at`。
  - 唯一索引：`UNIQUE(account_id, scope_key)`。
- **`sync_jobs`**：每次同步或重试任务执行记录。
  - 字段：`id`, `account_id`（`ON DELETE RESTRICT`）, `scope`（`all` / `like` / `bookmark` / `collections` / `single_collection` / `manual_url` / `retry_downloads`）, `target_ref`（固定存 `str(collections.id)` 或纯数字 `aweme_id`，其余可空）, `mode`（`incremental` / `deep` / `single`）, `trigger`（`scheduled` / `manual` / `startup_recovery`）, `status`（`queued` / `running` / `paused_auth` / `paused_verification` / `succeeded` / `partial_succeeded` / `failed` / `canceled`）, `pages_fetched`, `works_seen`, `works_created`, `works_updated`, `works_disappeared`, `assets_downloaded`, `assets_failed`, `current_stage`, `error_code`（内部码含 `STARTUP_RECOVERY`、`USER_CANCELED`、`CURSOR_LOOP_DETECTED`、`ANOMALOUS_EMPTY_DEEP_SYNC`、`DISK_SPACE_LOW` 等）, `error_message`（脱敏）, `started_at`, `finished_at`, `created_at`。
  - 索引：`idx_sync_jobs_account_created ON sync_jobs(account_id, created_at DESC)`、`idx_sync_jobs_status ON sync_jobs(status)`，以及列表同步串行部分唯一索引：`UNIQUE(account_id) WHERE status IN ('queued', 'running') AND scope IN ('all', 'like', 'bookmark', 'collections', 'single_collection')`。
- **`download_tasks`**：媒体资产下载队列与重试追踪。
  - 字段：`id`, `job_id`（可空，`ON DELETE SET NULL`）, `work_id`（`ON DELETE RESTRICT`）, `asset_id`（`ON DELETE RESTRICT`）, `status`（`queued` / `running` / `succeeded` / `failed` / `url_expired` / `canceled`）, `attempt_count`, `max_attempts`（默认 `3`）, `bytes_downloaded`（**运行态实时字节进度仅存内存并叠加到 `GET /api/v1/downloads`，仅在终态写库以避免 SQLite 写入抖动**）, `bytes_total`, `next_retry_at`, `last_error`（脱敏）, `created_at`, `started_at`, `finished_at`, `updated_at`。
  - 索引：`idx_download_tasks_queue ON download_tasks(status, next_retry_at, id)`，并对活跃任务建立部分唯一索引 `UNIQUE(asset_id) WHERE status IN ('queued', 'running')` 防止同一资产重复排队下载。
- **`system_events`**：面向 Web UI 通知中心与排障日志的结构化事件流。
  - 字段：`id`, `account_id`（可空，`ON DELETE SET NULL`）, `job_id`（可空，`ON DELETE SET NULL`）, `work_id`（可空，`ON DELETE SET NULL`）, `level`（`info` / `warning` / `error`）, `category`（`auth` / `verification` / `sync` / `download` / `availability` / `system`）, `code`, `message`（脱敏）, `detail_json`（脱敏 JSON）, `acknowledged_at`, `created_at`。
- **`app_settings`**：全局运行时配置键值表（覆盖默认值，不含密钥/Cookie）。
  - 字段：`key PRIMARY KEY`, `value_json NOT NULL`, `updated_at NOT NULL`。
  - 典型键：`request_delay_min_sec`（`2.5`）、`request_delay_max_sec`（`5.5`）、`download_concurrency`（`2`）、`incremental_stop_threshold`（`20`）、`backfill_max_pages_per_run`（`30`，**仅用于 `incremental` 模式**）、`deep_max_pages_safety_limit`（`2000`）、`max_video_size_mb`（`2048`）、`max_other_asset_size_mb`（`100`）、`min_free_disk_mb`（`1024`）、`download_video_audio_track`（`false`，图文 BGM 始终强制下载）、`download_author_avatar`（`true`）、`interaction_upstream_sync_enabled`（`false`，默认关闭向抖音写回点赞/收藏以降低风控风险）、`jitter_minutes`（`15`）。
  - 内部键 `_storage_config` 的 `value_json` 记录 `schema_version: 1`、`library_dir`（容器内绝对路径）、`vault_id`（与媒体库标记匹配的 UUID v4）和 `configured_at`（UTC 时间）。切换到自定义路径时和迁移终态在同一事务提交。恢复默认路径时删除该键，从部署配置读取 `DY_VAULT_LIBRARY_DIR`。此内部键通过存储接口管理。
- **`auth_sessions`**（`password` 模式 Web 持久化会话表）：
  - 字段：`id INTEGER PRIMARY KEY AUTOINCREMENT`, `token_hash_sha256 TEXT NOT NULL UNIQUE`, `password_fingerprint TEXT NOT NULL`（当前管理员口令哈希的 SHA-256 前 16 字符，改密后旧会话立即失效）, `created_at TEXT NOT NULL`, `expires_at TEXT NOT NULL`（默认 `created_at + 14 天`）, `last_seen_at TEXT NOT NULL`, `revoked_at TEXT`（登出即写入）。支持惰性及定时清理过期行。
- **`api_keys`**（为 `password` 模式及远期客户端准备）：
  - 字段：`id`, `name`, `key_prefix`（如 `dyv_8f3a`）, `key_hash_sha256`（`UNIQUE`）, `last_used_at`, `revoked_at`, `created_at`。
- **`change_log`**（为 v0.3 多端增量同步游标预留）：
  - 字段：`seq INTEGER PRIMARY KEY AUTOINCREMENT`, `entity_type`（`work` / `work_relation` / `collection` / `collection_item`）, `entity_id INTEGER NOT NULL`, `op`（`upsert` / `state_changed` / `deleted`，其中 `deleted` 预留给 v0.2 回收站清理）, `changed_at TEXT NOT NULL`。
  - 索引：`idx_change_log_entity ON change_log(entity_type, entity_id)`。当任意 `media_assets` 状态跃迁为 `ready` / `failed` / `unavailable` 时，在同一串行写事务内追加 `change_log('work', work_id, 'upsert')`。依托 `BEGIN IMMEDIATE` + 进程写锁，`seq` 与提交顺序严格一致。

### 2.10 `storage_migrations` — 媒体库迁移、切换与源目录清理记录

由 Alembic `0005` 创建。记录独立于账号和作品，无外键。路径为容器内位置，归档的文件路径仍基于媒体库相对路径解析。

| 字段 | 类型与默认值 | 说明 |
|---|---|---|
| `id` | `INTEGER PRIMARY KEY AUTOINCREMENT` | 迁移编号 |
| `mode` | `TEXT NOT NULL` | `migrate` / `switch_only` |
| `status` | `TEXT NOT NULL` | `running` / `switching` / `succeeded` / `failed` / `canceled` / `interrupted` |
| `source_path`、`target_path` | `TEXT NOT NULL` | 分别为原媒体库与目标目录，两字段均非空且互不相同 |
| `source_policy`、`conflict_policy` | `TEXT NOT NULL`，默认分别为 `keep_source`、`abort` | 可选 `delete_source`、`skip` |
| `verify_readback`、`allow_missing_source_files` | `INTEGER NOT NULL`，默认分别为 `1`、`0` | 复制后读回校验和允许源文件缺失标记，值为 `0` 或 `1` |
| `same_filesystem` | `INTEGER`，可空 | 源与目标是否同文件系统，值为 `0`、`1` 或 `NULL` |
| `target_vault_id`、`current_stage` | `TEXT`，可空 | 目标卷标识和当前阶段 |
| `works_total`、`works_processed`、`works_copied`、`works_skipped`、`works_failed`、`orphan_works_count` | `INTEGER NOT NULL DEFAULT 0` | 作品计数及孤立作品目录数 |
| `files_total`、`files_copied`、`files_skipped`、`files_failed` | `INTEGER NOT NULL DEFAULT 0` | 文件计数 |
| `bytes_total`、`bytes_copied`、`bytes_skipped`、`bytes_verified` | `INTEGER NOT NULL DEFAULT 0` | 字节计数 |
| `cleanup_files_deleted`、`cleanup_files_skipped`、`cleanup_files_failed`、`cleanup_bytes_freed` | `INTEGER NOT NULL DEFAULT 0` | 已删除、已跳过、失败文件及释放字节计数 |
| `failures_json`、`cleanup_failures_json` | `TEXT NOT NULL DEFAULT '[]'` | 失败明细 JSON 数组，每条有 `code`、`rel`、`message` |
| `failures_truncated` | `INTEGER NOT NULL DEFAULT 0` | 迁移明细是否截断，值为 `0` 或 `1` |
| `manifest_rel_name`、`manifest_sha256` | `TEXT`，可空 | 清理校验清单的相对文件名和 SHA-256。文件位于数据卷 `storage_migrations/` 目录，文件名受 `LIKE 'mig_%.jsonl'` 约束 |
| `cleanup_status` | `TEXT NOT NULL DEFAULT 'not_requested'` | `not_requested` / `pending` / `running` / `succeeded` / `partial` / `failed` / `interrupted` |
| `error_code`、`error_message`、`cleanup_error_message` | `TEXT`，可空 | 迁移与清理错误信息 |
| `started_at`、`created_at`、`updated_at` | `TEXT NOT NULL` | 开始、创建和更新时间 |
| `switched_at`、`finished_at`、`cleanup_started_at`、`cleanup_finished_at` | `TEXT`，可空 | 切换、结束和清理时间 |

所有计数均须非负。仅 `status='succeeded'` 时 `switched_at` 必填，此时迁移记录才允许设置清理状态。`switch_only` 固定使用 `keep_source` 与 `not_requested`。

| 索引 | 定义 |
|---|---|
| `uq_storage_migrations_active` | `UNIQUE ((1)) WHERE status IN ('running', 'switching')` |
| `uq_storage_migrations_active_cleanup` | `UNIQUE ((1)) WHERE cleanup_status = 'running'` |
| `idx_storage_migrations_created` | `(id DESC)` |
| `idx_storage_migrations_status` | `(status, id DESC)` |

### 2.11 `work_interactions` — 作品点赞 / 收藏状态与双向同步元数据

由 Alembic `0007` 创建，并从既有 `work_relations`（`source_type IN ('like', 'bookmark')`）自动回填。与用于记录上游采集来源和深扫列表成员的 `work_relations` 解耦，单独承载每个账号（或本地离线作品的全局视角）在 ReDou 与抖音之间的权威点赞/收藏状态：

| 字段 | 类型 / 约束 | 说明 |
|---|---|---|
| `id` | `INTEGER PRIMARY KEY AUTOINCREMENT` | 主键 |
| `account_id` | `INTEGER REFERENCES accounts(id) ON DELETE RESTRICT` | 所属账号；本地离线作品（`local_*`）或无可用抖音账号时为 `NULL` |
| `work_id` | `INTEGER NOT NULL REFERENCES works(id) ON DELETE RESTRICT` | 关联作品 |
| `liked` | `INTEGER NOT NULL DEFAULT 0 CHECK (liked IN (0, 1))` | 当前是否已点赞 |
| `bookmarked` | `INTEGER NOT NULL DEFAULT 0 CHECK (bookmarked IN (0, 1))` | 当前是否已收藏 |
| `liked_updated_at` | `TEXT` | 点赞状态最近变更时间（UTC ISO-8601） |
| `bookmarked_updated_at` | `TEXT` | 收藏状态最近变更时间（UTC ISO-8601） |
| `liked_sync_status` | `TEXT NOT NULL DEFAULT 'local_only'` | `synced` / `local_only` / `pending_sync` / `sync_failed` / `upstream_unavailable` |
| `bookmarked_sync_status` | `TEXT NOT NULL DEFAULT 'local_only'` | 同上 |
| `liked_synced_at` | `TEXT` | 最近一次与抖音成功同步点赞状态的时间 |
| `bookmarked_synced_at` | `TEXT` | 最近一次与抖音成功同步收藏状态的时间 |
| `last_sync_error` | `TEXT` | 最近一次同步失败的脱敏错误码或摘要 |
| `created_at` | `TEXT NOT NULL` | 创建时间 |
| `updated_at` | `TEXT NOT NULL` | 更新时间 |

- **部分唯一索引**（兼容 SQLite `NULL != NULL`）：
  - `uq_work_interactions_account_work ON work_interactions(account_id, work_id) WHERE account_id IS NOT NULL`
  - `uq_work_interactions_global_work ON work_interactions(work_id) WHERE account_id IS NULL`
- **查询索引**：
  - `idx_work_interactions_work ON work_interactions(work_id)`
  - `idx_work_interactions_account_liked ON work_interactions(account_id, liked, work_id)`
  - `idx_work_interactions_account_bookmarked ON work_interactions(account_id, bookmarked, work_id)`
- **双向同步与本地权威语义**：
  - 从抖音向 ReDou 拉取真实点赞/收藏状态始终随正常采集生效（解析列表来源、`user_digged` 与 `collect_stat`），但不会覆写用户在写回关闭状态下于本地显式切换的 `local_only` 记录。
  - 向抖音写回点赞/收藏受全局设置 `interaction_upstream_sync_enabled` 控制（**默认 `false`**，避免写接口大概率触发平台风控）：关闭时 ReDou 内点击仅本地落盘并标记 `local_only`；开启后，当作品仍在抖音可访问（`works.availability == 'active'`）时实行双向同步，上游深扫确认某活跃作品已取消点赞/收藏时同步将对应状态置 `0`（`synced`）。
  - 当原作品上游失效（`works.availability != 'active'`）或属于本地离线作品（`local_*`）时，以 ReDou 本地 `work_interactions` 状态为准：上游未命中或失效**绝不覆盖**已保存的本地点赞/收藏状态，同步状态标记为 `upstream_unavailable` 或 `local_only`，用户仍可在本地自由切换。
  - 迁移 `0007` 回填规则：活跃且 `state='present'` 的 `like`/`bookmark` 关系回填为 `1`（`synced`）；非 `active` 作品（即使 `removed_from_source`）保留 `1`（`upstream_unavailable`）；活跃且已 `removed_from_source` 的关系回填为 `0`（`synced`）。

---

## 3. 关键状态迁移规则

### 3.1 `works.archive_status` 计算规则
- 必需资产口径：
  - `video`：`video_primary` + `cover_origin`。
  - `image_album` 与 `live_album`：全部 `image_slide` + 全部 `live_photo_video` + `audio_bgm`（若上游提供有效 URL）+ `cover_origin`。
  - **可选资产**（失败不阻塞 `works.archive_status` 晋升为 `archived`，但在 `media_assets.status` 中如实暴露并支持重试）：`cover_thumb`、`author_avatar`，以及 `video` 作品在 `download_video_audio_track = true` 时附加抓取的 `audio_bgm`。
- 状态求值顺序：
  1. 无必需资产（如 `is_stub = 1` 的首次即失效作品）→ `metadata_only`。
  2. 必需资产全部为 `unavailable` → `metadata_only`。
  3. 必需资产全部为 `ready` → `archived`。
  4. 存在 `downloading` 或（存在 `pending` 且已有资产进入非 `pending` 态）→ `downloading`；必需资产全为 `pending` → `pending`。
  5. 无 `pending` / `downloading`，且至少 1 项 `ready`、其余为 `failed` / `unavailable` → `partial`。
  6. 无 `ready` / `pending` / `downloading`，且至少 1 项 `failed` → `failed`。

### 3.2 有效载荷门禁、`works.availability` 保护与恢复规则
- **有效载荷完整性门禁（`is_valid_full_payload`）**：同时满足 `availability == 'active'`、`work_type != 'unknown'`、存在核心媒体字段（`video.play_addr` / `video.bit_rate` 或非空 `images`）以及非空作者标识（`author.sec_uid` 或 `author.uid`）。
  - 未通过门禁的载荷**绝不得**覆写 `raw_latest.json`；可选元数据列更新统一采用非破坏性合并（不得以 `NULL` 或空字符串抹掉已有非空值）。
- **`is_stub = 1` 首次落盘与 `1 -> 0` 恢复路径**：
  - 首次见到即失效/受限时，仅写入 `raw_tombstone.json` 与 `meta.json`（`has_raw_initial = 0`、`has_raw_latest = 0`、`is_stub = 1`、`archive_status = 'metadata_only'`）。
  - 若后续抓取通过 `is_valid_full_payload` 门禁恢复公开（`is_stub: 1 -> 0`）：**保持原 `storage_rel_dir`（如 `works/unknown/<aweme_id>`）不搬迁**、保留既有 `raw_tombstone.json`、首次写入 `raw_initial.json` 与 `raw_latest.json`（`has_raw_initial = has_raw_latest = 1`）、清空 `disappeared_at` 与 `upstream_reason`、upsert `media_assets` 并转入 `pending` 排队下载、记录 `availability_changed` 快照与 `change_log`。
- **上游失效与重现规则**：
  - 再次抓取到通过 `is_valid_full_payload` 门禁的作品时：对应关系恢复 `state = 'present'` 并清空 `removed_at = NULL`；若此前 `works.availability != 'active'`，恢复为 `active`、清空 `disappeared_at = NULL`（历史失效时间留存于 `work_snapshots`）、追加 `availability_changed` 快照与 `change_log`。
  - 上游明确返回删除、私密、Story25 过滤或其他受限码 → 分别更新为 `deleted_upstream` / `private_upstream` / `story_25_filtered` / `restricted_upstream`，记录 `upstream_reason` 与首次 `disappeared_at`，将残余响应原子写入 `raw_tombstone.json`，**禁止覆盖 `raw_initial.json`、`raw_latest.json` 及已落盘媒体**。
  - 完整无中断深扫（且未触发 `ANOMALOUS_EMPTY_DEEP_SYNC`）结束后，使用 `(last_seen_job_id IS NULL OR last_seen_job_id != :job_id)` 对账关系。`scope = 'all'` 须等全部启用维度完成后再统一结算 `works.availability`：仅当作品**`EXISTS` 至少 1 条非 `manual_url` 来源关系**（防止仅手动入库作品因空集真值被误标），且不再存在任何 `work_relations(source_type != 'manual_url', state = 'present')` 或关联活跃父夹的 `collection_items(state = 'present' AND collections.state = 'present')`，且当前 `availability == 'active'` 时 → 更新为 `missing_from_source` 并记录 `disappeared_at`。
  - 增量早停、用户取消或中途异常结束的同步任务**禁止**触发 `removed_from_source` 与 `missing_from_source` 标记。

---

## 4. 磁盘离线快照 `meta.json` 约定

媒体与 `raw_*.json` 先原子落盘再提交 DB 事务；`meta.json`（`schema_version: 1`）在 DB 提交后顺次原子重写（允许极端崩溃下短暂滞后，可通过后续重写或重扫追平），包含：
- 顶层标识：`schema_version`、`platform`、`aweme_id`、`work_type`、`availability`、`archive_status`、`is_stub`、`upstream_reason`、`share_url`
- 内容元数据：`desc_text`、`hashtags`、`published_at`、`published_at_unix`、`author`（`sec_uid`/`uid`/`unique_id`/`nickname`/`signature`）、`music`、`ip_label`、`statistics`
- 来源关系：`relations`（每条含账号快照 `{platform, sec_uid, label}`、`source_type` 或收藏夹 `{remote_id, name, collection_state}`、`state`、`sort_position`、`source_input_url`、`first_seen_at`、`last_seen_at`、`removed_at`）
- 互动状态：`interactions`（每条含账号快照 `account` 或 `null`、`liked`、`bookmarked`、`liked_sync_status`、`bookmarked_sync_status`、`liked_updated_at`、`bookmarked_updated_at`、`liked_synced_at`、`bookmarked_synced_at`、`updated_at`）
- 资产清单：`assets`（相对当前作品目录的文件名、`role`、`sort_order`、`status`、`mime_type`、`sha256`、`file_size_bytes`、`width`、`height`、`duration_ms`、`video_codec`、`audio_codec`、`bitrate`、`fps`、`gear_name`、`is_h265`）
- 时间戳：`timestamps`（`first_seen_at`、`last_seen_at`、`archived_at`、`disappeared_at`、`exported_at`）

> 未来 v0.3 的 `rebuild-index` 维护命令只需遍历 `/library/works/*/*/`，读取 `meta.json` + `raw_latest.json`（或 `raw_initial.json` / `raw_tombstone.json`），即可重建 `works`、`media_assets`、`works_fts` 以及 `work_relations` / `collections` / `collection_items`（同名变更收藏夹以 `remote_id` 合并并取最新 `exported_at` 对应的名称快照）。
