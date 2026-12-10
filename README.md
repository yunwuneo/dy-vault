> [!WARNING]
> **个人本地备份与合规声明**：`dy-vault` 仅面向用户个人归档与备份**本人通过合法登录态可访问的**抖音点赞、收藏与手动提交作品。请尊重平台服务条款与原作者版权，切勿将归档媒体用于未授权再分发或商业用途。遇到登录态过期、滑块或平台安全验证时，系统将**立即熔断暂停并等待人工处理**，不提供任何自动化验证码破解或风控绕过功能。

<div align="center">
<h1>dy-vault</h1>
<p><strong>防失效的个人抖音视频与图文收藏归档库</strong></p>
<p>Python 3.12 · FastAPI · SQLite (WAL / FTS5) · React · TypeScript · Tailwind CSS · Docker Compose</p>
<p>
  <img src="https://img.shields.io/badge/version-v0.1.0-3b5bdb?style=flat-square" alt="Version v0.1.0" />
  <img src="https://img.shields.io/badge/runtime-Python%203.12--FastAPI-0d9488?style=flat-square" alt="Python 3.12 FastAPI" />
  <img src="https://img.shields.io/badge/deploy-Docker--Compose-2563eb?style=flat-square" alt="Docker Compose" />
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
  <img src="./docs/screenshots/hero-dark.png" alt="dy-vault 作品库主界面（支持明暗自适应）" width="100%" />
</picture>
</div>

## 核心特性

<table>
  <tr>
    <td width="33.3%" valign="top">
      <strong>防失效不可变归档</strong><br />
      按 <code>aweme_id</code> 唯一去重；上游删除、私密化或深扫未命中时仅标记状态与 <code>raw_tombstone.json</code>，绝不删除本地已落盘媒体或覆盖原始快照。
    </td>
    <td width="33.3%" valign="top">
      <strong>全量媒体与原始 JSON</strong><br />
      保存最高可用无水印原视频、图文多图 + BGM、实况图动态片段、封面缩略图、作者头像，以及永不覆盖的 <code>raw_initial.json</code> 与最新 <code>raw_latest.json</code>。
    </td>
    <td width="33.3%" valign="top">
      <strong>两级收藏夹与单链入库</strong><br />
      支持定时增量同步与低频深扫对账「点赞、默认收藏、自定义收藏夹及归属关系」，并支持粘贴抖音分享口令立即单链归档。
    </td>
  </tr>
  <tr>
    <td width="33.3%" valign="top">
      <strong>低风控调度与即时熔断</strong><br />
      单账号串行、随机请求抖动、低并发按页流水线下载与增量早停；触发登录过期或安全验证立即暂停任务并推送告警等待人工介入。
    </td>
    <td width="33.3%" valign="top">
      <strong>中文检索与离线可读目录</strong><br />
      内置 SQLite WAL + <code>FTS5 trigram</code> 检索（自动兼容 1–2 字中文回退），磁盘目录人类可读且附离线 <code>meta.json</code>，支持 <code>.part</code> 同卷原子落盘与 SHA-256 校验。
    </td>
    <td width="33.3%" valign="top">
      <strong>Server-First 面向多端演进</strong><br />
      单容器自托管，统一提供版本化 <code>/api/v1</code> REST、HTTP <code>Range</code> 流式播放、SSE 实时进度与独立访问鉴权，为远期 iOS / macOS / Windows / Android 客户端铺路。
    </td>
  </tr>
</table>

## 界面预览

<table>
  <tr>
    <td width="50%" valign="top" align="center">
      <img src="./docs/screenshots/work-detail.png" alt="作品详情与防失效保护检视" width="100%" /><br />
      <strong>作品详情、播放器与原始 JSON 检视</strong><br />
      <sub>支持 Range 播放、HEVC 兼容降级下载、图文实况轮播、失效保护卡片与原始 JSON 树</sub>
    </td>
    <td width="50%" valign="top" align="center">
      <img src="./docs/screenshots/collections.png" alt="自定义收藏夹四宫格视图" width="100%" /><br />
      <strong>自定义收藏夹四宫格归类</strong><br />
      <sub>保留多对多收藏夹归属、本地归档覆盖率、失效保护计数与源夹移除只读快照</sub>
    </td>
  </tr>
  <tr>
    <td width="50%" valign="top" align="center">
      <img src="./docs/screenshots/jobs-console.png" alt="同步与下载任务控制台" width="100%" /><br />
      <strong>同步控制台、实时下载与事件告警</strong><br />
      <sub>支持增量 / 深扫手动触发、SSE 实时进度条、失败一键重试与结构化告警确认</sub>
    </td>
    <td width="50%" valign="top" align="center">
      <img src="./docs/screenshots/settings.png" alt="账号健康检测与限速设置" width="100%" /><br />
      <strong>账号健康状态与保守限速配置</strong><br />
      <sub>AES-256-GCM 静态加密多格式 Cookie 导入、推荐键完整度检测与低风控周期参数</sub>
    </td>
  </tr>
</table>

## 快速开始

使用 Docker Compose 单容器部署（默认仅监听本机回环 `127.0.0.1:8080`）：

```bash
git clone <your-repo-url> dy-vault && cd dy-vault
cp .env.example .env
docker compose up -d --build
```

启动后在浏览器访问 `http://127.0.0.1:8080`，进入「账号与设置」创建默认账号并导入你本人的抖音 Cookie（支持原始 Header、Cookie-Editor JSON、Playwright `storageState.json` 与 Netscape `cookies.txt`）。

> [!NOTE]
> - **卷与文件系统要求**：`/data` 存放 SQLite WAL 数据库与 `0600` 权限主密钥 `secret.key`，**必须位于本地 POSIX 文件系统或 Docker 命名卷，严禁挂载在 NFS / SMB 网络共享上**；`/library` 可位于大容量 NAS 存储，但 `.tmp/` 与 `works/` 须处于同一挂载点以保证原子落盘。
> - **局域网 / 公网 / Tailscale 暴露安全**：默认 `DY_VAULT_AUTH_MODE=local` 仅适用于本机 `127.0.0.1` 访问。如需经局域网、Tailscale 或反向代理暴露，请务必在 `.env` 中切换 `DY_VAULT_AUTH_MODE=password` 并配置 `DY_VAULT_ADMIN_PASSWORD_HASH`（或 `DY_VAULT_ADMIN_PASSWORD`）与 `DY_VAULT_TRUSTED_PROXIES`。
> - **权限配置**：支持通过 `PUID` / `PGID` / `UMASK` 环境变量非 root 运行（默认 `1000:1000`），且启动脚本不会递归修改 `/library/works` 归属。

## 能力与边界

| 能力维度 | `v0.1.0`（当前） | 说明与已知限制 |
|---|---|---|
| 采集来源 | ✅ 点赞、默认收藏、自定义收藏夹、手动单链 / 分享口令 | 默认适配器锁定 `Johnserf-Seed/f2` (`v0.0.1.8-pw3`)；上游接口与签名变化可能需随版本更新 |
| 媒体与元数据 | ✅ 无水印视频（含 HEVC）、图文多图 + BGM、实况图、封面、头像、`raw_*.json`、`meta.json` | 原始文件零转码保存；不支持原生硬解 HEVC 的浏览器将显示编码提示与一键原文件下载 |
| 上游失效保护 | ✅ `deleted_upstream` / `private_upstream` / `story_25_filtered` / `missing_from_source` | 深扫前含空结果与游标环路保护；首次即失效或 Story25 受限作品仅记录状态与残余载荷 |
| 登录与风控恢复 | ✅ Web UI 多格式导入 Cookie、健康探测、过期 / 验证自动熔断暂停 | 需人工更新 Cookie 后点击「验证并恢复」；可选 noVNC 扫码容器规划于 `v0.2` |
| 安全与鉴权 | ✅ `local` / `password` 双模式、持久化会话、CSRF 三元组校验、API Key、SSRF 防护、日志脱敏 | `password` 模式下默认关闭 `/api/docs`；全仓禁通过 URL Query 传递凭据 |
| 远期演进 | ⏳ 规划中 | `v0.2`：noVNC 辅助登录、多账号、Webhook/Bark/Telegram 通知、标签备注、评论快照；`v0.3`：增量游标同步、HEVC→H.264 按需转码、完整性巡检；`v1.0+`：iOS / macOS / Windows / Android 客户端（详见 [ROADMAP.md](./ROADMAP.md)） |

## 开发与构建

<details>
<summary>目录结构与架构文档索引</summary>

- 架构与存储规范：[ARCHITECTURE.md](./ARCHITECTURE.md)
- SQLite 数据模型与 FTS5 约定：[docs/DATA_MODEL.md](./docs/DATA_MODEL.md)
- `/api/v1` REST / Range / SSE 契约：[docs/API.md](./docs/API.md)
- Web UI 视觉与交互设计规范：[docs/UI_DESIGN.md](./docs/UI_DESIGN.md)
- 版本演进路线图：[ROADMAP.md](./ROADMAP.md)

</details>

<details>
<summary>本地前端与后端检查 / 测试命令</summary>

需要 Node.js 22（`npm`）与 Python 3.12（`uv` + `ffmpeg` / `ffprobe`）：

```bash
# 前端类型检查、Lint 与生产构建
cd frontend
npm ci
npm run typecheck && npm run lint && npm run build

# 后端静态检查与全部 478 项离线单元 / 集成测试（Python 3.12 + uv 环境）
cd ../backend
uv sync --locked --no-install-project
uv run --no-sync ruff check --no-cache
uv run --no-sync pytest -p no:cacheprovider

# 容器入口脚本与 Compose 校验
cd ..
sh -n docker/entrypoint.sh && docker compose config --quiet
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
