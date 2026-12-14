# AGENTS.md

本项目（`dy-vault`）是一个面向个人备份与归档的抖音视频收藏库工具（规划中：自动定时抓取本人点赞与收藏作品、完整保存媒体与元数据，MVP 提供 Web UI，远期扩展 iOS / macOS / Windows / Android 客户端）。

> 注：完整架构设计、数据模型、API 契约与分期路线见 [ARCHITECTURE.md](./ARCHITECTURE.md)、[docs/DATA_MODEL.md](./docs/DATA_MODEL.md)、[docs/API.md](./docs/API.md) 与 [ROADMAP.md](./ROADMAP.md)。

---

## 1. 公开开发与协作规范（Online Skills，按需加载）

本项目遵循公开 `skills` 仓库的通用规范。**不要将规范全文抄录进本文件**，而是在触发对应场景时通过 HTTP 客户端直接拉取原文（Linux/macOS 使用 `curl -fsSL`，Windows PowerShell 必须使用 `curl.exe -fsSL`；**禁止用网页搜索摘要代替原文**）：

- **多代理协作与模型路由规范**：`https://raw.githubusercontent.com/yunwuneo/skills/refs/heads/main/dev/sub-agents/SKILLS.md`
  - *触发时机*：主会话在首次派发子代理或规划多代理协作前，拉取一次原文并按其角色路由与验收规范执行；若子代理运行在无网络沙箱中，由主会话在任务书中传递所需规则片段。
- **README 撰写与截图验收规范**：`https://raw.githubusercontent.com/yunwuneo/skills/refs/heads/main/dev/readme/SKILLS.md`
  - *触发时机*：仅在编写、重构或审查 `README.md` 及产品截图时拉取原文。

**优先级与容错**：本文件第 3 节保留的本项目专属技术栈、模块边界、构建命令与安全约定**优先级高于**通用 Skill；若因网络原因拉取失败，应明确向用户说明，禁止凭记忆臆造路由规则或规范细节。

---

## 2. 跨服务器运维文档查询（Server Docs API，可选能力）

仅当当前环境配置了 `SERVER_DOCS_API_URL` 与 `SERVER_DOCS_API_TOKEN`（来自系统环境变量或被 `.gitignore` 忽略的本地 `.env`）时，才在开发、部署、联调或排障需要核实服务器架构、端口占用、反代域名、FRP/Tailscale 拓扑或已有服务路径时按需查询运维文档中心，**禁止猜测未核实的服务器配置**。

- **缺省静默跳过（强制）**：
  - 若环境变量与本地 `.env` 中均未同时配置 `SERVER_DOCS_API_URL` 与 `SERVER_DOCS_API_TOKEN`，**直接忽略并静默跳过本能力**，仅基于仓库本地文件工作，不要向协作者或外部用户索要凭据。
  - 仅当用户明确要求针对私有服务器执行部署/运维/发布操作且缺少凭据时，才提示用户补充配置。
- **鉴权与安全红线（强制）**：
  - **严禁**使用文件读取工具（如 `read_file` / `cat`）查看 `.env` 内容并将其输出到上下文或命令行中；
  - 应通过单条命令在进程内部静默加载 `.env` 并传递 `Authorization: Bearer` 请求头（例如使用 `curl` / `curl.exe` 的 stdin 配置 `-K -` 或脚本内存变量），**严禁**将 Token 硬编码、写入受版本控制的文件、打印到日志或回复内容中。
  - **只读原则**：该 API 仅用于 `GET` 只读查询（不含任何密钥/凭据），仅获取架构与配置基线。
- **按需检索方式（避免全量拉取，对参数做 URL 编码）**：
  - Windows PowerShell 注意使用 `curl.exe`（不要用 PowerShell 的 `curl` 别名），且不要使用 bash 风格的行尾 `\` 续行。
  1. **定位文件列表**（可选 `prefix` 过滤，如 `servers/`、`docs/`）：
     `GET <SERVER_DOCS_API_URL>/files?prefix=servers/`
  2. **关键词检索**（查询端口、域名、服务名等，支持 `prefix` 与 `limit`）：
     `GET <SERVER_DOCS_API_URL>/search?q=<keyword>`
  3. **读取指定文档**（加 `raw=true` 直接获取 Markdown 原文）：
     `GET <SERVER_DOCS_API_URL>/file?path=docs/topology.md&raw=true`
- **常用入口索引**：
  - `README.md`：全量服务器资产总表与导航
  - `docs/topology.md`：跨主机网络与流量拓扑（Tailscale/Headscale、FRP、反代）
  - `docs/conventions.md`：目录规范、端口规划与安全约定
  - `servers/<host>/`：单机基线、服务端口清单（`services.md`）与入口路由（`ingress.md`）

---

## 3. 本项目专属约束与技术栈

- **合规与安全底线**：
  - 仅用于归档用户本人通过合法登录态可访问的抖音点赞、收藏与手动提交作品，定位为个人本地资料备份工具。
  - 严禁将真实 Cookie、会话凭据、密钥文件（`secret.key`）、数据库文件或下载的个人媒体提交至版本库（必须在 `.gitignore` 中排除）；静态凭据使用 `AES-256-GCM` 加密，日志、事件表与错误响应中必须对凭据脱敏。
  - 遇到登录态过期（`SessionExpiredError`）、滑块验证码或平台风控挑战（`VerificationRequiredError`）时，任务必须**立即熔断暂停并通知用户人工处理**，严禁编写自动化破解/绕过验证码逻辑。
  - 定时任务与下载器须默认启用保守限速（随机抖动延迟）、单账号串行、低下载并发（默认 `2`）、按页流水线下载与增量早停，降低账号风控风险。
  - 不可变归档底线：上游删除、私密化或深扫未命中时仅更新状态与 `raw_tombstone.json`，**绝不删除已落盘媒体，也不覆写 `raw_initial.json` 或有效 `raw_latest.json`**；增量早停与中断任务禁止标记作品/关系消失。
  - 许可证红线：禁止直接嵌入 `GPL-3.0`（如 `TikTokDownloader`）、非商用协议（如 `MediaCrawler`）或无 License 仓库的源码。
- **架构与模块边界**：
  - 项目名 **`dy-vault`**，协议 **`Apache-2.0`**（见 [LICENSE](./LICENSE)），核心文档索引：[ARCHITECTURE.md](./ARCHITECTURE.md)、[docs/DATA_MODEL.md](./docs/DATA_MODEL.md)、[docs/API.md](./docs/API.md)、[ROADMAP.md](./ROADMAP.md)。
  - `backend/app/collectors/f2_adapter/` 是全仓唯一允许 `import f2` 的目录（首次延迟导入 `f2` 后须再次调用 `install_log_redaction()` 覆盖其独立 handler）；服务层仅依赖 `CollectorAdapter` 协议。
  - 所有临时下载 `.part` 文件与上传暂存文件必须位于 `/library/.tmp/`（与 `/library/works/` 同卷），确保 `os.replace()` / `os.link()` 原子落盘；所有远端采集路径必须严格校验 `aweme_id` 正则（`^[0-9]{1,32}$`），本地离线导入归档目录读写允许双轨校验 `^(?:[0-9]{1,32}|local_[0-9a-f]{16})$` 并限制在归档根目录内（`local_*` 禁止流入任何抖音上游接口）。
- **已确认技术栈**：
  - 后端：**Python 3.12**（Docker 固定 `python:3.12-slim`，镜像实测 `3.12.16`；避免宿主机 Python 3.14 二进制 wheel 兼容问题）、`uv`、FastAPI + `uvicorn`（单进程 `app.main:create_app --factory --workers 1`）、SQLAlchemy 2.0 async（`aiosqlite`）、Alembic、`httpx`（`>=0.28,<0.29`）、`python-multipart`（流式解析本地上传）、`cryptography`、`argon2-cffi`、`ffmpeg` / `ffprobe`（镜像实测 `7.1.6`，含 `h264`/`hevc`/`vvc` 解码器）。
  - 采集默认实现：`F2DouyinAdapter`，锁定 `Johnserf-Seed/f2` 分支 `v0.0.1.8-pw3` Commit `f6be8c0ffba9a127075bbeafe4838716650b6325`（未拉入 Playwright）+ 自研响应/风控分类补丁。
  - 数据库：**SQLite 3**（镜像实测 `3.46.1`；`WAL`、`foreign_keys=ON`、`busy_timeout=5000`、`synchronous=NORMAL`、`FTS5 trigram case_sensitive 0` + `< 3` 字符转义 `LIKE` 回退）。
  - 前端：**React + TypeScript + Vite + Tailwind CSS**（Node.js 22 + `npm`），生产镜像由 FastAPI 同源静态托管。
  - 部署：**Docker Compose** 单容器多阶段镜像（默认 `docker.io/library` 官方基镜像，绑定 `127.0.0.1:8080:8080`，挂载 `/data` 与 `/library` 卷，`/data` 须为本地 POSIX 文件系统或命名卷，禁 NFS/SMB）。
- **构建 / 测试命令（M0 已验证）**：
  - 前端检查与构建：`cd frontend && npm run typecheck && npm run lint && npm run build`
  - 后端静态检查与单测（在 Python 3.12 + `uv` 环境中于 `backend/` 目录执行）：`uv sync --locked --no-install-project && uv run --no-sync ruff check --no-cache && uv run --no-sync pytest -p no:cacheprovider`
  - 脚本与 Compose 校验：`sh -n docker/entrypoint.sh && docker compose config --quiet`
  - 镜像构建：`docker compose build`（如需镜像加速源，仅通过 `--build-arg DOCKER_HUB_LIBRARY=...` 临时传入，严禁写入仓库文件）
