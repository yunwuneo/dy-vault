# AGENTS.md

本项目是一个面向个人备份与归档的抖音视频收藏库工具（规划中：自动定时抓取本人点赞与收藏作品、完整保存媒体与元数据，MVP 提供 Web UI，远期扩展 iOS / macOS / Windows / Android 客户端）。

本文件整理并固化项目协作规则与文档规范，来源：
- 子代理开发协作规范：`https://raw.githubusercontent.com/yunwuneo/skills/refs/heads/main/dev/sub-agents/SKILLS.md`（已按本项目实际情况去除与本仓库无关的技术栈表述）
- README 撰写规范：`https://raw.githubusercontent.com/yunwuneo/skills/refs/heads/main/dev/readme/SKILLS.md`

> 注：完整架构设计、数据模型、API 契约与分期路线见 [ARCHITECTURE.md](./ARCHITECTURE.md)、[docs/DATA_MODEL.md](./docs/DATA_MODEL.md)、[docs/API.md](./docs/API.md) 与 [ROADMAP.md](./ROADMAP.md)。

---

## 1. 角色分工与模型路由表

| 角色 | 适用任务范围 | 指定 Provider / Model / 参数 | 降级策略 |
|---|---|---|---|
| **指挥官（Coordinator）** | 需求对齐、任务拆解、进度统筹、汇总验收、最终决策 | 主会话模型 | — |
| **代码审查 / 架构评审子代理** | 架构方案评审、关键技术选型把关、阶段代码 Review、安全性与边界检查 | **Google Antigravity** / `gemini-4-neon` (`thought_level: "extra"`) | 当 Gemini 4 Neon 不可用时，降级至 **Codex** / `gpt-6.2-sol` (`thought_level: "high"`，运行时映射为 `reasoningEffort: "high"`) |
| **UI/UX 设计子代理** | 全部 UI/UX 视觉设计、布局规范、交互动效、组件设计与界面走查 | **Google Antigravity** / `claude-opus-5-5` (`thought_level: "high"`) | 当 Claude Opus 5.5 不可用时，降级至 **Google Antigravity** / `gemini-4-neon` (`thought_level: "xhigh"`) |
| **测试与排错子代理** | 单元/集成测试编写与执行、构建排错、运行时 Bug 定位与修复验证 | **Codex** / `gpt-6.2-sol` (`reasoningEffort: "high"`) | 若目标环境无 `gpt-6.2-sol`，须先向用户确认替代模型后再派发，不得静默切换 |
| **简单检索与总结子代理** | 文档/依赖/API 资料检索、目录巡检、信息整理与摘要 | **Google Antigravity** / `gemini-4-hydrogen` (`thought_level: "high"`) | — |
| **实现子代理（Implementation）** | 脚手架搭建、后端服务、抓取适配层、Web 前端及后续跨端客户端编码 | **Codex** / `gpt-6.2-sol` (`reasoningEffort: "xhigh"`) | — |

### 1.1 运行时参数映射与能力探测

指挥官在**每个新会话首次派发子代理前**，必须先调用 `orchestrator_capabilities` 核实当前可用 Provider 实例与参数枚举：

- **Google Antigravity**（`driverKind: "antigravity"`，通常 `providerInstanceId: "antigravity"`）：
  - `gemini-4-neon`：`thought_level` 实际支持枚举为 `low | medium | high | xhigh`；规则表中的 `thought_level: "extra"` 映射到最高档 **`thought_level: "xhigh"`**。
  - `claude-opus-5-5`：`thought_level: "high"`。
  - `gemini-4-hydrogen`：`thought_level: "high"`。
- **Codex**（`driverKind: "codex"`，以 `orchestrator_capabilities` 中启用的实例为准）：
  - `gpt-6.2-sol`：参数键名为 **`reasoningEffort`**（枚举 `low | medium | high | xhigh | max | ultra`）。规则表第 2 行降级策略中的 `thought_level: "high"` 在调用 Codex 时映射为 **`reasoningEffort: "high"`**。

### 1.2 降级与模型不可用处理原则

1. 仅在明确定义降级策略的角色上，允许按表执行对应降级，并在向用户汇报进度时注明已触发降级及原因。
2. **严禁静默切换**：
   - 测试与排错子代理在目标环境缺少 `gpt-6.2-sol` 时，必须暂停派发并向用户确认替代模型。
   - 其余未配置降级策略的角色（简单检索与总结、实现子代理）若指定 Provider/模型不可用，同样不得擅自替换，须立即向用户说明并等待确认。

---

## 2. 指挥官（Coordinator）职责与调度规则

1. **只做统筹与把关，不越俎代庖**：
   - 需求澄清、架构决策、任务拆解、子代理调度、结果验收由指挥官主导。
   - 具体的代码实现、UI/UX 设计、大范围调研、测试排错必须派发给对应子代理执行。
   - **例外**：代码审查后的极小规模返工（如几行显而易见的笔误、格式或小边界修复）以及快速单文件确认，指挥官可直接完成，避免无谓的派发往返。
2. **自包含任务书（Task Brief）**：
   - 通过 `delegate_task` 派发的子代理不继承父会话上下文，指挥官必须在 `task` 中完整交代：任务目标、涉及文件路径、架构/风格约束、明确验收标准及要求返回的信息结构。
3. **并行与工作区隔离**：
   - 互不冲突的只读调研、设计、审查任务可并行派发（`isolation: "shared"`）。
   - 多路并行编码若可能触及重叠文件，使用 `isolation: "worktree"` 隔离；单路顺序实现使用 `isolation: "shared"`。
   - 等待异步子代理完成时禁止轮询，遵循系统唤醒通知。
4. **独立复查**：
   - 每一轮新的代码审查或复查必须发起新的 `delegate_task`（附带改动摘要与关注点），不复用旧的审查会话继续追问。

---

## 3. 标准开发工作流（SOP）

1. **需求对齐与前置调研**
   - 指挥官与用户明确需求、范围与验收标准。
   - 需查阅依赖文档、代码结构或 API 资料时，派发 **简单检索与总结子代理**。
2. **方案与设计先行**
   - 涉及核心架构、模块与存储边界、抓取适配层协议、数据 Schema 或鉴权/安全变更时，先派发 **代码审查 / 架构评审子代理** 评审技术方案。
   - 涉及 Web UI 及后续多端界面、交互动效、样式规范或组件设计时，先派发 **UI/UX 设计子代理** 输出设计方案。
3. **编码实现**
   - 指挥官拆分任务后派发 **实现子代理** 进行后端、抓取适配、前端及客户端编码（具体技术栈见 `ARCHITECTURE.md`）。
4. **测试与排错**
   - 派发 **测试与排错子代理** 编写/运行单元与集成测试、定位构建或运行时问题并验证修复。
5. **审查与走查**
   - 关键里程碑或较大改动完成后，派发 **代码审查 / 架构评审子代理** 进行代码 Review、安全性与边界检查。
   - UI 改动完成后，由 **UI/UX 设计子代理** 进行界面走查。
6. **汇总验收**
   - 指挥官汇总各方结论，确认构建与测试通过后向用户交付结果。

---

## 4. 子代理执行规范

所有被派发的子代理必须遵守以下约束：

- **禁止二次派发**：子代理独立完成自身职责，除非任务书明确授权，否则不得自行再启动子代理。
- **遵循项目架构边界**：详见 `ARCHITECTURE.md`。
- **结构化回报**：完成任务后须清晰报告：
  1. 结论 / 改动文件清单；
  2. 关键实现或分析依据；
  3. 已运行的验证命令与结果（或明确说明未运行的验证及原因）；
  4. 风险、边界问题或需指挥官决策的事项。

---

## 5. `README.md` 撰写与维护规范

撰写、重写或润色 `README.md`（以及补充产品截图）时，必须严格遵守以下原则与流程：

### 5.1 核心原则

1. **100% 基于代码事实**：所有版本号、支持范围、平台能力、接口与发布产物文件名必须与源码及 CI 工作流一致；明确列出已知限制与未实现项，不夸大宣传。
2. **保留合规与免责声明**：不得删除、弱化或隐藏已有的法律免责声明、商标声明或 `> [!WARNING]` 提示；若存在文件顶部必须声明（如个人备份与合规使用声明），Hero 文案、徽章、导航和截图必须全部置于其后。
3. **重视觉层级、避免大段文字墙**：以一句话定位开篇，克制使用徽章（最多 3–5 枚），配明暗自适应 Hero 截图、紧凑特性表和结构化截图画廊；冗长的源码构建、开发与测试步骤折叠进 `<details>`。
4. **零敏感信息泄露**：正文与截图中严禁出现真实 Cookie、Token、账号 UID / `sec_uid`、私密收藏数据、内网域名、代理凭据或本机个人路径。

### 5.2 五步执行流程

1. **只读盘点代码与资产**：核对版本配置文件与 `.github/workflows/` 中的版本号、公开下载链接、产物命名与签名状态；梳理真实可见页面、功能与边界；检查现有截图是否过期、存在报错或版本不符。
2. **信息架构与截图清单规划**（整体控制在约 5–6 屏）：
   - 标题 + 顶部必要声明（如有，须原样保留在第 1 行）
   - Hero 区块（`<div align="center">`）：一句话价值主张 + 精炼技术栈副标题、3–5 枚 `style=flat-square` 徽章、单行锚点导航、基于 `<picture>`（`prefers-color-scheme: dark` / `light`）且数据与布局一致的明暗自适应 Hero 截图
   - 核心亮点：2×2 或 3×2 紧凑 HTML 表格（每格一个加粗标题 + 一句精炼说明）
   - 界面预览：
     - 桌面 / Web 端：2×2 HTML `<table>`（`width="50%" valign="top" align="center"`），统一主题，图片 + 加粗标题 + 单行 `<sub>` 说明
     - 移动端（后续客户端上线后）：1×3 HTML `<table>`（`width="33.3%" align="center" valign="top"`），固定 `width="250"` 防止竖图刷屏
   - 下载与快速开始：紧凑表格仅链接公开发布页，必要时附 `> [!NOTE]` 说明首次配置或未签名构建提示
   - 能力 / 兼容性矩阵：精炼 GFM 表格（支持的作品类型/归档字段与限制、跨平台对比等）
   - 开发与构建：将源码构建步骤、环境依赖、冒烟测试手册分别折叠进独立的 `<details>`
   - 页脚免责声明与许可证：原样保留法律/商标声明
3. **采集干净、真实的截图（`docs/screenshots/`）**：
   - 不修改生产源码；通过存储/状态关闭引导弹窗，确保无错误/警告横幅、无更新红点、状态指示正常、版本号准确。
   - 使用逼真且脱敏的示例数据（如 `*.example.com`、遮罩凭据 `••••••••`、示例作品与虚拟作者）。
   - 桌面/Web 端按默认窗口比例（如 `1260×820`、`1.5×` 缩放）采集；暗/亮 Hero 图保持数据与展开状态一致。
   - 移动端使用统一主题，预授权限并开启干净状态栏演示模式（`10:00`、满电/满信号、无杂乱通知，结束后恢复），竖屏 PNG 缩放至约 `540px` 宽（单张约 100–250 KB）。
   - 采集后清理所有临时服务、浏览器进程与临时脚本，仅保留 `docs/screenshots/*.png`。
4. **按 GitHub GFM 规范排版**：
   - `<details>` 内在 `</summary>` 后、代码块前后以及 `</details>` 前必须保留空行。
   - 原始 HTML 块（`<div>`、`<table>`）内部不留空行，所有标签严格闭合。
   - Shields.io 徽章中的字面连字符转义为 `--`（如 `Docker--Compose`、`FastAPI`）。
   - 截图使用 `./docs/screenshots/<name>.png`，同级文档使用 `./ARCHITECTURE.md` 等相对路径。
   - 校验页内锚点符合 GitHub slug 规则（移除 `/`、`&` 等标点，空格转为 `-`）。
5. **独立验收清单**：
   - [ ] 顶部与底部法律/免责声明完整且位于规定位置。
   - [ ] 已逐张目视检查截图：清晰、版本准确、无报错横幅、无隐私或凭据泄露。
   - [ ] 所有 `./docs/screenshots/*.png` 与相对文档链接均有效，无孤立图片文件。
   - [ ] HTML 标签闭合、GFM 表格列数一致、`<details>` 空行完整、页内锚点有效。
   - [ ] 零内网地址、零凭据/个人数据、零未经核实或夸大的功能描述。
   - [ ] `git status` 仅包含预期文档与 `docs/screenshots/*.png`，无遗留临时脚本或无关源码改动。

---

## 6. 本项目专属约束与技术栈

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
