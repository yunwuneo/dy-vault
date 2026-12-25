> [!WARNING]
> **个人本地备份与合规声明**：`ReDou` 仅面向用户个人归档与备份**本人通过合法登录态可访问的**抖音点赞、收藏与手动提交作品。请尊重平台服务条款与原作者版权，切勿将归档媒体用于未授权再分发或商业用途。遇到登录态过期、滑块或平台安全验证时，系统将**立即熔断暂停并等待人工处理**，不提供任何自动化验证码破解或风控绕过功能。

<div align="center">
<h1>ReDou</h1>
<p><strong>防失效的个人抖音视频与图文收藏归档库</strong></p>
<p>Python 3.12 · FastAPI · SQLite (WAL / FTS5) · React 19 · TypeScript · SwiftUI (iOS / macOS 26) · Docker Compose</p>
<p>
  <img src="https://img.shields.io/badge/version-v0.1.0-3b5bdb?style=flat-square" alt="Version v0.1.0" />
  <img src="https://img.shields.io/badge/backend-Python%203.12--FastAPI-0d9488?style=flat-square" alt="Python 3.12 FastAPI" />
  <img src="https://img.shields.io/badge/clients-Web%20--%20iOS%2026%20--%20macOS%2026-2563eb?style=flat-square" alt="Web, iOS 26, macOS 26" />
  <img src="https://img.shields.io/badge/deploy-Docker--Compose-4f46e5?style=flat-square" alt="Docker Compose" />
  <img src="https://img.shields.io/badge/license-Apache--2.0-687082?style=flat-square" alt="Apache-2.0 License" />
</p>
<p>
  <a href="#核心特性">核心特性</a> ·
  <a href="#界面预览">界面预览</a> ·
  <a href="#快速开始">快速开始</a> ·
  <a href="#能力与边界">能力与边界</a> ·
  <a href="#开发与构建">开发与构建</a> ·
  <a href="#开源致谢">开源致谢</a> ·
  <a href="#免责声明与许可证">免责声明与许可证</a>
</p>
<picture>
  <source media="(prefers-color-scheme: dark)" srcset="./docs/screenshots/hero-dark.png" />
  <source media="(prefers-color-scheme: light)" srcset="./docs/screenshots/hero-light.png" />
  <img src="./docs/screenshots/hero-dark.png" alt="ReDou Web 作品库主界面（支持明暗自适应）" width="100%" />
</picture>
</div>

## 核心特性

<table>
  <tr>
    <td width="33.3%" valign="top">
      <strong>防失效不可变归档</strong><br />
      按 <code>aweme_id</code> 严格去重，完整保留无水印原视频、图文多图 + BGM、实况片段与 <code>raw_initial.json</code> / <code>raw_latest.json</code>；上游删除或私密化时仅写入状态与 <code>raw_tombstone.json</code>，绝不删改本地媒体。
    </td>
    <td width="33.3%" valign="top">
      <strong>多账号、博主订阅与免打扰</strong><br />
      支持多账号独立凭据与同步策略、自定义收藏夹两级对账、关注博主增量订阅与单链口令入库；内置保守限速抖动、最多 3 段夜间免打扰时段，触发验证立即熔断暂停。
    </td>
    <td width="33.3%" valign="top">
      <strong>沉浸刷库与原生 Apple 客户端</strong><br />
      Web 与原生 iOS / macOS 26 客户端均提供 OLED 深色沉浸式上下滑「首页」刷库（支持随机 / 最新切换），Apple 端采用 Liquid Glass 界面、Keychain 隔离与多服务器切换。
    </td>
  </tr>
  <tr>
    <td width="33.3%" valign="top">
      <strong>本地历史归档智能导入</strong><br />
      内置上传与只读目录扫描工作台，自动识别 ReDou、抖音原始 JSON、<code>yt-dlp</code>、通用 JSON、NFO/XML、文本侧车与纯媒体，支持按目录匹配博主、合并补全与断点取消。
    </td>
    <td width="33.3%" valign="top">
      <strong>外置存储挂载与在线迁移</strong><br />
      支持将归档目录挂载至大容量外置盘，提供存储健康探针、可写性校验与带进度/失败明细的在线无损迁移流程，切换前校验卷标识与可用空间预留。
    </td>
    <td width="33.3%" valign="top">
      <strong>中文检索、告警推送与安全鉴权</strong><br />
      基于 SQLite WAL + <code>FTS5 trigram</code> 检索（自动兼容 1–2 字回退），提供 Webhook、Bark、Telegram、飞书、企业微信 5 类告警通道、<code>local</code> / <code>password</code> 双模式鉴权与全链路日志脱敏。
    </td>
  </tr>
</table>

## 界面预览

### Web 端管理台

<table>
  <tr>
    <td width="50%" valign="top" align="center">
      <img src="./docs/screenshots/dashboard.png" alt="ReDou 归档总览仪表盘" width="100%" /><br />
      <strong>归档总览与 14 天趋势</strong><br />
      <sub>汇总完成率、下载重试、存储水位、编码分布、来源构成与账号健康状态</sub>
    </td>
    <td width="50%" valign="top" align="center">
      <img src="./docs/screenshots/work-detail.png" alt="ReDou 作品详情与失效留存保护" width="100%" /><br />
      <strong>作品详情与防失效留存检视</strong><br />
      <sub>HTTP Range 播放、HEVC 兼容提示、失效留存卡片、作者关联与原始 JSON 快照</sub>
    </td>
  </tr>
  <tr>
    <td width="50%" valign="top" align="center">
      <img src="./docs/screenshots/collections.png" alt="ReDou 自定义收藏夹四宫格视图" width="100%" /><br />
      <strong>自定义收藏夹四宫格归类</strong><br />
      <sub>保留多对多归属关系、归档覆盖率进度条、失效留存角标与同步时间戳</sub>
    </td>
    <td width="50%" valign="top" align="center">
      <img src="./docs/screenshots/jobs-console.png" alt="ReDou 同步与下载任务控制台" width="100%" /><br />
      <strong>同步控制台与下载队列</strong><br />
      <sub>手动触发增量 / 深扫、游标进度管理、SSE 实时下载队列与历史任务明细</sub>
    </td>
  </tr>
</table>

### iOS 原生客户端（Liquid Glass）

<table>
  <tr>
    <td width="33.3%" align="center" valign="top">
      <img src="./docs/screenshots/ios-feed.png" alt="ReDou iOS 首页沉浸式刷库" width="250" /><br />
      <strong>首页沉浸式刷库</strong><br />
      <sub>OLED 竖屏连播、全部 / 喜欢 / 收藏与随机 / 最新排序</sub>
    </td>
    <td width="33.3%" align="center" valign="top">
      <img src="./docs/screenshots/ios-creators.png" alt="ReDou iOS 博主订阅列表" width="250" /><br />
      <strong>博主订阅与状态追踪</strong><br />
      <sub>在线订阅与本地归档进度、已留存作品数一览</sub>
    </td>
    <td width="33.3%" align="center" valign="top">
      <img src="./docs/screenshots/ios-profile.png" alt="ReDou iOS 我的档案库" width="250" /><br />
      <strong>我的档案库</strong><br />
      <sub>多维分栏筛选、三列封面网格与快捷同步入口</sub>
    </td>
  </tr>
</table>

## 快速开始

| 端侧 | 运行方式 | 当前状态 |
|---|---|---|
| **服务端 + Web UI** | Docker Compose 单容器部署（推荐） | ✅ 开箱即用（`v0.1.0`） |
| **Apple 原生端（iOS / macOS）** | `apple/project.yml` + XcodeGen 源码构建（需 iOS / macOS 26.0+） | ✅ 已支持源码构建与本地 TestFlight 脚本 |

使用 Docker Compose 一键部署服务端与 Web UI（默认仅绑定本机回环 `127.0.0.1:8080`）：

```bash
git clone https://github.com/yunwuneo/ReDou.git && cd ReDou
cp .env.example .env
docker compose up -d --build
```

启动后访问 `http://127.0.0.1:8080`，进入「设置」创建账号并导入你本人的抖音 Cookie（支持原始 Header、Cookie-Editor JSON、Playwright `storageState.json` 与 Netscape `cookies.txt`）。

> [!NOTE]
> - **向后兼容说明**：为避免影响现有部署与持久化数据，后端环境变量前缀（`DY_VAULT_*`）、Docker Compose 服务名（`dy-vault`）、数据库文件名（`dy_vault.db`）、API Key 前缀（`dyv_`）及 Apple 工程标识（`DyVault` / `DyVaultCore`）继续保持原有名称不变。
> - **卷与文件系统要求**：`/data` 存放 SQLite WAL 数据库与 `0600` 权限主密钥 `secret.key`，**必须位于本地 POSIX 文件系统或 Docker 命名卷，严禁挂载在 NFS / SMB 网络共享上**；`/library` 可挂至大容量存储，但 `.tmp/` 与 `works/` 须位于同一挂载点以保证原子落盘。
> - **非本机暴露安全**：默认 `DY_VAULT_AUTH_MODE=local` 仅限本机 `127.0.0.1` 使用。经局域网、Tailscale 或反向代理暴露时，请务必在 `.env` 中切换 `DY_VAULT_AUTH_MODE=password`，配置 `DY_VAULT_ADMIN_PASSWORD_HASH`（或 `DY_VAULT_ADMIN_PASSWORD`）与 `DY_VAULT_TRUSTED_PROXIES`。
> - **非 root 运行权限**：可通过 `PUID` / `PGID` / `UMASK` 环境变量调整容器运行身份（默认 `1000:1000`），启动脚本不会递归修改 `/library/works` 已有归属。

## 能力与边界

| 能力维度 | `v0.1.0`（当前） | 说明与已知限制 |
|---|---|---|
| 采集与订阅 | ✅ 点赞、默认收藏、自定义收藏夹、博主订阅与关注列表导入、手动单链 / 分享口令 | 默认适配器锁定 `Johnserf-Seed/f2`（`v0.0.1.8-pw3` 提交 `f6be8c0f`）；上游接口变动可能需随版本适配 |
| 媒体与元数据 | ✅ 无水印原视频（含 HEVC）、图文多图 + BGM、实况图动态片段、封面、头像、`raw_*.json`、`meta.json` | 原始文件零转码落盘；不支持原生硬解 HEVC 的浏览器会显示编码提示并提供原文件下载 |
| 上游失效保护 | ✅ `deleted_upstream` / `private_upstream` / `story_25_filtered` / `missing_from_source` | 深扫前含空结果与游标环路保护；绝不删除本地已落盘媒体，不覆写 `raw_initial.json` 或有效 `raw_latest.json` |
| 多账号与调度 | ✅ 多账号独立凭据/策略、自动重试失败下载、最多 3 段夜间免打扰时段、随机抖动限速 | 登录态过期或触发验证时立即熔断暂停，需人工更新 Cookie 后恢复；暂不包含 noVNC 扫码辅助容器 |
| 本地导入与存储 | ✅ 文件上传 / 只读目录扫描、多格式元数据解析、智能博主归类、外置存储挂载与在线无损迁移 | 本地离线作品采用 `local_<hex16>` 隔离标识，禁止流入任何抖音上游接口；`/import` 默认只读挂载 |
| 告警与安全鉴权 | ✅ 应用内事件聚合 + Webhook / Bark / Telegram / 飞书 / 企业微信；`local` / `password`、API Key、CSRF 三元组校验、SSRF 防护、日志脱敏 | `password` 模式下默认关闭 `/api/docs`；全仓严禁通过 URL Query 传递会话或 API Key |
| Apple 原生客户端 | ✅ Multiplatform（iOS / macOS 26.0+），共享无依赖 `DyVaultCore`、多服务器切换、沉浸刷库、博主、导入与存储管理 | 需 Xcode 27 + XcodeGen 从源码构建；当前不提供公开 App Store 下载 |
| 远期演进 | ⏳ 规划中 | noVNC 辅助登录、个人标签/备注/评论快照、增量变更同步 API、HEVC→H.264 按需代理转码、SHA-256 巡检与 Windows / Android 客户端（详见 [ROADMAP.md](./ROADMAP.md)） |

## 开发与构建

<details>
<summary>目录结构与架构文档索引</summary>

- 架构设计与存储规范：[ARCHITECTURE.md](./ARCHITECTURE.md)
- SQLite 数据模型与 FTS5 约定：[docs/DATA_MODEL.md](./docs/DATA_MODEL.md)
- `/api/v1` REST / Range / SSE 契约：[docs/API.md](./docs/API.md)
- Web UI 视觉与交互规范：[docs/UI_DESIGN.md](./docs/UI_DESIGN.md)
- Apple 原生端技术架构：[docs/APPLE_ARCHITECTURE.md](./docs/APPLE_ARCHITECTURE.md)
- Apple 原生端 Liquid Glass 设计规范：[docs/APPLE_UI_DESIGN.md](./docs/APPLE_UI_DESIGN.md)
- 版本演进路线图：[ROADMAP.md](./ROADMAP.md)

</details>

<details>
<summary>后端与 Web 前端本地检查与测试</summary>

需要 Node.js 22（`npm`）与 Python 3.12（`uv` + 含 `libwebp` 编码器的 `ffmpeg` / `ffprobe`）：

```bash
# 前端类型检查、Lint 与生产构建
cd frontend
npm ci
npm run typecheck && npm run lint && npm run build

# 后端静态检查与离线单元 / 集成测试（共 1028 项测试，建议在 Linux / 容器内完整运行）
cd ../backend
uv sync --locked --no-install-project
uv run --no-sync ruff check --no-cache
uv run --no-sync pytest -p no:cacheprovider

# 容器入口脚本与 Compose 配置校验
cd ..
sh -n docker/entrypoint.sh && docker compose config --quiet
```

</details>

<details>
<summary>Apple 原生端（iOS / macOS 26+）构建与测试</summary>

需要 macOS、Xcode（含 iOS / macOS 26+ SDK）与 XcodeGen：

```bash
# 运行共享核心包 DyVaultCore 全部 79 项单元测试
swift test --package-path apple/Packages/DyVaultCore

# 配置个人签名后生成 Xcode 工程并打开
cp apple/Config/Local.xcconfig.example apple/Config/Local.xcconfig
cd apple && xcodegen generate && open DyVault.xcodeproj

# 可选：TestFlight 发布脚本语法检查与本地归档流程
cp apple/Config/TestFlight.local.env.example apple/Config/TestFlight.local.env
sh -n apple/scripts/release-testflight.sh
./apple/scripts/release-testflight.sh --dry-run --test
```

</details>

<details>
<summary>可选：使用个人 Cookie 执行本地 1 页采集冒烟</summary>

默认测试与 CI 全程离线运行，不访问真实抖音接口。如需使用你本人的 Cookie 验证线上单页结构，可在容器内执行只读冒烟（仅输出脱敏计数与类型分布，不打印凭据）：

```bash
docker compose run --rm -e DY_VAULT_SMOKE_COOKIE='<your-douyin-cookie-header>' \
  dy-vault /app/.venv/bin/python -m app.collectors.smoke
```

</details>

## 开源致谢

- **抖音采集**使用 F2 的请求模型、接口定义和签名工具，依赖锁定到指定提交。[F2](https://github.com/Johnserf-Seed/f2/tree/f6be8c0ffba9a127075bbeafe4838716650b6325)
- **媒体处理**使用 FFmpeg 工具集探测媒体信息并生成视频封面。[FFmpeg](https://ffmpeg.org/)
- **后端与存储**使用 FastAPI 提供 API，使用 SQLAlchemy 和 Alembic 管理 SQLite 数据库及迁移。检索使用 SQLite 的 FTS5 扩展。[FastAPI](https://fastapi.tiangolo.com/) · [SQLAlchemy](https://www.sqlalchemy.org/) · [Alembic](https://alembic.sqlalchemy.org/) · [SQLite](https://www.sqlite.org/)
- **Web 界面**使用 React、React Router、Tailwind CSS 和 Lucide，构建使用 Vite。[React](https://react.dev/) · [React Router](https://reactrouter.com/) · [Tailwind CSS](https://tailwindcss.com/) · [Lucide](https://lucide.dev/) · [Vite](https://vite.dev/)

## 免责声明与许可证

- 本项目为独立开源个人备份工具，与字节跳动、抖音（Douyin / TikTok）无任何隶属、赞助或官方合作关系；相关商标归各自权利人所有。
- 请仅将本项目用于归档你本人合法有权访问的内容，严格遵守适用法律法规、平台规则与内容创作者知识产权；因不当使用产生的任何风险与后果由使用者自行承担。
- 本项目基于 **[Apache License 2.0](./LICENSE)** 开源发布。
