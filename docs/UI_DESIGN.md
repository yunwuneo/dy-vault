# UI_DESIGN.md — dy-vault v0.1 MVP Web UI 视觉与交互设计规范

> **状态**：v0.1 MVP 设计基线（供 M4 React + TypeScript + Tailwind CSS v4 编码落地与 UI 走查验收）  
> **技术基座**：React 19 · TypeScript 5.9 · Vite 8 · Tailwind CSS v4（`@tailwindcss/vite`）  
> **基准视口**：桌面默认 `1260×820`（`1.5×` DPR，对齐 `README.md` 明暗双 Hero 截图标准），完整覆盖宽屏、平板与移动端  
> **配套文档**：[ARCHITECTURE.md](../ARCHITECTURE.md) · [API.md](./API.md) · [DATA_MODEL.md](./DATA_MODEL.md) · [ROADMAP.md](../ROADMAP.md) · [AGENTS.md](../AGENTS.md)

---

## 目录

1. [设计定位与视觉语言（Design Tokens）](#1-设计定位与视觉语言design-tokens)
2. [整体导航架构与响应式断点](#2-整体导航架构与响应式断点)
3. [六大核心视图与交互规范](#3-六大核心视图与交互规范)
4. [前端工程与组件分层建议](#4-前端工程与组件分层建议)
5. [README 截图采集与视觉走查基线](#5-readme-截图采集与视觉走查基线)
6. [附录：枚举文案映射表与全局快捷键](#6-附录枚举文案映射表与全局快捷键)

---

## 1. 设计定位与视觉语言（Design Tokens）

### 1.1 气质定位：「静谧档案室（Quiet Archival Vault）」

参考 **Immich / Apple Photos** 的无干扰媒体画廊节奏与 **Linear / Raycast** 的精细桌面工具质感，突出 `dy-vault` 的核心心智——**「防失效个人本地档案库」**：

- **界面退后，内容在前**：抖音作品封面本身色彩饱和度极高；UI 外壳采用克制的中性灰阶与 `1px` 细线（hairline）边界，明暗双主题同等打磨，不抢夺媒体主体视线。
- **信任感优于焦虑感**：「上游已失效但本地已完整留存」是本产品最核心的价值时刻，采用**暖琥珀金护盾色**（`已失效·已留存`）表达“已被妥善抢救”，**严禁**使用代表系统报错或数据丢失的警示红。
- **高信息密度而不凌乱**：关键状态、编码、时长、磁盘占用与同步进展用紧凑胶囊、等宽数字（`tabular-nums`）与明确角标预算呈现；常规健康作品封面尽量保持干净。
- **严守 v0.1 MVP 与合规边界**：
  - 所有页面操作、文案、状态 100% 绑定 [API.md](./API.md) v0.1 端点。
  - **禁止出现**任何 v0.2/v0.3 占位按钮或禁用假入口（如 noVNC 扫码登录、标签/备注编辑、在线 H.264 转码开关、外部通知通道、多账号切换下拉、删除已归档作品/磁盘文件按钮）。
  - **禁止**引入抖音标志性的高饱和青红霓虹（`#25F4EE` / `#FE2C55`）作为界面 chrome、渐变或阴影装饰。
  - **禁止**首次打开弹出大面积遮罩式新手引导弹窗（避免干扰离线浏览，同时确保截图首屏干净）。

### 1.2 主题切换策略（Light / Dark / System）

- 支持三种模式：`system`（默认，跟随 `prefers-color-scheme`）、`light`、`dark`。
- 偏好值仅保存至 `localStorage["dy_vault_theme"]`（非敏感 UI 状态）。
- 在 `index.html` 加载主 bundle 前执行极短内联脚本（或独立同步初始化模块），按 `dy_vault_theme` 与系统媒体查询为 `<html>` 写入 `data-theme="light" | "dark"` 与 `style.colorScheme`，消除首屏明暗闪烁（FOUC）。
- **媒体播放舞台例外**：作品详情 Lightbox 左侧媒体区（`--bg-media-stage`）在亮色与暗色主题下**均保持深炭黑底色**（与 Apple Photos / Immich 一致），消除 9:16 / 16:9 画面黑边割裂感并保证色彩判断准确。

### 1.3 色彩体系（CSS Variables + Tailwind v4 `@theme inline`）

所有正文字色与三级辅助字色均按 WCAG AA（普通文本 `≥ 4.5:1`，大字/图标 `≥ 3:1`）校验（亮色 `--text-tertiary: #687082` 在 `#FFFFFF` 上 `4.97:1`、在 `#F6F7F8` 上 `4.63:1`；暗色 `--text-tertiary: #7E8696` 在 `#121418` 上 `5.04:1`）。

推荐直接落盘至 `frontend/src/styles/tokens.css`，并在 `frontend/src/index.css` 中 `@import "./styles/tokens.css";`：

```css
/* frontend/src/styles/tokens.css */

:root,
:root[data-theme="light"] {
  color-scheme: light;

  /* ── 背景层级 ── */
  --bg-canvas: #f6f7f8;           /* 侧边栏与全局外底 */
  --bg-surface: #ffffff;          /* 主工作区、表单卡片、详情检视栏 */
  --bg-surface-subtle: #f0f2f5;   /* 分段轨道、次级芯片、表头、只读块 */
  --bg-surface-hover: #e7ebf0;    /* 控件悬停态 */
  --bg-surface-elevated: #ffffff; /* 弹窗、下拉菜单、悬浮条 */
  --bg-topbar: rgba(255, 255, 255, 0.84);
  --bg-backdrop: rgba(15, 18, 24, 0.48);
  --bg-backdrop-heavy: rgba(10, 12, 16, 0.78);
  --bg-media-stage: #0e1013;      /* 详情播放舞台（恒暗） */
  --bg-media-placeholder: #eaedf1;

  /* ── 边框层级 ── */
  --border-subtle: rgba(15, 23, 42, 0.08);
  --border-default: rgba(15, 23, 42, 0.14);
  --border-strong: rgba(15, 23, 42, 0.24);
  --border-inset: transparent;

  /* ── 文字层级 ── */
  --text-primary: #111318;
  --text-secondary: #4a5260;
  --text-tertiary: #687082;
  --text-inverse: #ffffff;

  /* ── 主强调色（克制档案靛蓝） ── */
  --accent: #3b5bdb;
  --accent-hover: #314cc2;
  --accent-fg: #ffffff;
  --accent-text: #2f4ac4;
  --accent-soft: rgba(59, 91, 219, 0.09);
  --accent-border: rgba(59, 91, 219, 0.26);

  /* ── 语义：健康 / 已归档（active / archived / ready / succeeded） ── */
  --ok-dot: #0d9488;
  --ok-text: #0f766e;
  --ok-bg: rgba(13, 148, 136, 0.1);
  --ok-border: rgba(13, 148, 136, 0.26);

  /* ── 语义：已失效保护（unavailable 且媒体已留存 — 暖琥珀金护盾） ── */
  --preserved-dot: #d97706;
  --preserved-text: #925406;
  --preserved-bg: rgba(217, 119, 6, 0.12);
  --preserved-border: rgba(217, 119, 6, 0.34);

  /* ── 语义：进行中（downloading / running） ── */
  --progress-dot: #2563eb;
  --progress-text: #1d4ed8;
  --progress-bg: rgba(37, 99, 235, 0.1);
  --progress-border: rgba(37, 99, 235, 0.26);

  /* ── 语义：告警 / 登录过期（session_expired / paused_auth / partial / url_expired / warning） ── */
  --warn-dot: #d97706;
  --warn-text: #8a4b08;
  --warn-bg: #fef7e6;
  --warn-border: rgba(217, 119, 6, 0.38);

  /* ── 语义：失败 / 风控熔断（verification_required / paused_verification / failed / error） ── */
  --danger-dot: #d92d20;
  --danger-solid: #d92d20;
  --danger-solid-hover: #b42318;
  --danger-text: #b42318;
  --danger-bg: #fef3f2;
  --danger-border: rgba(217, 45, 32, 0.32);

  /* ── 语义：中性静态（pending / queued / paused_manual / unconfigured / canceled / stub） ── */
  --neutral-dot: #687082;
  --neutral-text: #4a5260;
  --neutral-bg: #eff1f4;
  --neutral-border: rgba(15, 23, 42, 0.14);

  /* ── 语义：编码技术标签（HEVC / VVC / other） ── */
  --codec-text: #5b4694;
  --codec-bg: rgba(109, 89, 173, 0.1);
  --codec-border: rgba(109, 89, 173, 0.26);

  /* ── 媒体封面浮层（恒暗半透明，保证明暗封面高可读） ── */
  --overlay-pill-bg: rgba(12, 14, 18, 0.7);
  --overlay-pill-border: rgba(255, 255, 255, 0.14);
  --overlay-pill-text: #f8fafc;
  --overlay-preserved-bg: rgba(30, 21, 6, 0.82);
  --overlay-preserved-border: rgba(251, 191, 36, 0.48);
  --overlay-preserved-text: #fde68a;
  --overlay-preserved-icon: #fbbf24;
  --overlay-codec-border: rgba(196, 181, 253, 0.42);
  --overlay-codec-text: #ddd6fe;
  --overlay-scrim-top: linear-gradient(180deg, rgba(10, 12, 16, 0.46) 0%, transparent 100%);
  --overlay-scrim-bottom: linear-gradient(180deg, transparent 0%, rgba(10, 12, 16, 0.8) 100%);

  /* ── 阴影 ── */
  --shadow-xs: 0 1px 2px rgba(15, 23, 42, 0.05);
  --shadow-sm: 0 2px 8px rgba(15, 23, 42, 0.06), 0 1px 2px rgba(15, 23, 42, 0.04);
  --shadow-md: 0 8px 24px rgba(15, 23, 42, 0.1), 0 2px 6px rgba(15, 23, 42, 0.05);
  --shadow-lg: 0 24px 64px rgba(10, 14, 22, 0.22), 0 4px 16px rgba(10, 14, 22, 0.1);

  /* ── 聚焦环 ── */
  --focus-ring: 0 0 0 2px var(--bg-surface), 0 0 0 4px var(--accent);

  /* ── 圆角 ── */
  --radius-xs: 4px;
  --radius-sm: 6px;
  --radius-md: 8px;
  --radius-lg: 12px;
  --radius-xl: 16px;
  --radius-full: 9999px;

  /* ── 布局尺寸 ── */
  --sidebar-width: 220px;
  --sidebar-collapsed-width: 64px;
  --topbar-height: 56px;
  --inspector-width: 400px;

  /* ── 层级（Z-Index） ── */
  --z-base: 0;
  --z-sticky: 10;
  --z-banner: 20;
  --z-mobile-backdrop: 30;
  --z-mobile-nav: 35;
  --z-popover: 40;
  --z-detail-backdrop: 50;
  --z-detail-modal: 55;
  --z-dialog-backdrop: 60;
  --z-dialog: 65;
  --z-toast: 70;

  /* ── 动效 ── */
  --ease-standard: cubic-bezier(0.2, 0, 0, 1);
  --duration-fast: 120ms;
  --duration-base: 180ms;
  --duration-slow: 240ms;
}

:root[data-theme="dark"] {
  color-scheme: dark;

  --bg-canvas: #0c0d10;
  --bg-surface: #121418;
  --bg-surface-subtle: #191c22;
  --bg-surface-hover: #22262f;
  --bg-surface-elevated: #1b1f27;
  --bg-topbar: rgba(18, 20, 24, 0.82);
  --bg-backdrop: rgba(0, 0, 0, 0.62);
  --bg-backdrop-heavy: rgba(4, 5, 7, 0.86);
  --bg-media-stage: #07080a;
  --bg-media-placeholder: #1a1d24;

  --border-subtle: rgba(255, 255, 255, 0.07);
  --border-default: rgba(255, 255, 255, 0.13);
  --border-strong: rgba(255, 255, 255, 0.24);
  --border-inset: rgba(255, 255, 255, 0.04);

  --text-primary: #f2f4f7;
  --text-secondary: #a6aebd;
  --text-tertiary: #7e8696;
  --text-inverse: #0e1014;

  --accent: #6b8aff;
  --accent-hover: #829dff;
  --accent-fg: #0b1020;
  --accent-text: #95acff;
  --accent-soft: rgba(107, 138, 255, 0.14);
  --accent-border: rgba(107, 138, 255, 0.34);

  --ok-dot: #2dd4bf;
  --ok-text: #5eead4;
  --ok-bg: rgba(45, 212, 191, 0.13);
  --ok-border: rgba(45, 212, 191, 0.3);

  --preserved-dot: #f59e0b;
  --preserved-text: #fcd34d;
  --preserved-bg: rgba(245, 158, 11, 0.16);
  --preserved-border: rgba(245, 158, 11, 0.36);

  --progress-dot: #60a5fa;
  --progress-text: #93c5fd;
  --progress-bg: rgba(96, 165, 250, 0.14);
  --progress-border: rgba(96, 165, 250, 0.3);

  --warn-dot: #f59e0b;
  --warn-text: #fde68a;
  --warn-bg: rgba(217, 119, 6, 0.18);
  --warn-border: rgba(245, 158, 11, 0.42);

  --danger-dot: #f97066;
  --danger-solid: #e5484d;
  --danger-solid-hover: #f05a5e;
  --danger-text: #fda29b;
  --danger-bg: rgba(217, 45, 32, 0.18);
  --danger-border: rgba(249, 112, 102, 0.42);

  --neutral-dot: #7e8696;
  --neutral-text: #a6aebd;
  --neutral-bg: #1d2129;
  --neutral-border: rgba(255, 255, 255, 0.12);

  --codec-text: #c4b5fd;
  --codec-bg: rgba(167, 139, 250, 0.14);
  --codec-border: rgba(167, 139, 250, 0.3);

  --shadow-xs: 0 1px 2px rgba(0, 0, 0, 0.32);
  --shadow-sm: 0 2px 10px rgba(0, 0, 0, 0.38), inset 0 1px 0 var(--border-inset);
  --shadow-md: 0 10px 28px rgba(0, 0, 0, 0.5), inset 0 1px 0 var(--border-inset);
  --shadow-lg: 0 28px 72px rgba(0, 0, 0, 0.68), inset 0 1px 0 var(--border-inset);
}

@theme inline {
  --color-canvas: var(--bg-canvas);
  --color-surface: var(--bg-surface);
  --color-surface-subtle: var(--bg-surface-subtle);
  --color-surface-hover: var(--bg-surface-hover);
  --color-surface-elevated: var(--bg-surface-elevated);
  --color-media-stage: var(--bg-media-stage);
  --color-media-placeholder: var(--bg-media-placeholder);

  --color-border-subtle: var(--border-subtle);
  --color-border-default: var(--border-default);
  --color-border-strong: var(--border-strong);

  --color-ink: var(--text-primary);
  --color-ink-secondary: var(--text-secondary);
  --color-ink-tertiary: var(--text-tertiary);
  --color-ink-inverse: var(--text-inverse);

  --color-accent: var(--accent);
  --color-accent-hover: var(--accent-hover);
  --color-accent-fg: var(--accent-fg);
  --color-accent-text: var(--accent-text);
  --color-accent-soft: var(--accent-soft);
  --color-accent-border: var(--accent-border);

  --color-ok: var(--ok-text);
  --color-ok-dot: var(--ok-dot);
  --color-ok-bg: var(--ok-bg);
  --color-ok-border: var(--ok-border);

  --color-preserved: var(--preserved-text);
  --color-preserved-dot: var(--preserved-dot);
  --color-preserved-bg: var(--preserved-bg);
  --color-preserved-border: var(--preserved-border);

  --color-progress: var(--progress-text);
  --color-progress-dot: var(--progress-dot);
  --color-progress-bg: var(--progress-bg);
  --color-progress-border: var(--progress-border);

  --color-warn: var(--warn-text);
  --color-warn-dot: var(--warn-dot);
  --color-warn-bg: var(--warn-bg);
  --color-warn-border: var(--warn-border);

  --color-danger: var(--danger-text);
  --color-danger-solid: var(--danger-solid);
  --color-danger-bg: var(--danger-bg);
  --color-danger-border: var(--danger-border);

  --color-neutral-fg: var(--neutral-text);
  --color-neutral-bg: var(--neutral-bg);
  --color-neutral-border: var(--neutral-border);

  --color-codec: var(--codec-text);
  --color-codec-bg: var(--codec-bg);
  --color-codec-border: var(--codec-border);

  --font-sans: -apple-system, BlinkMacSystemFont, "SF Pro Text", "PingFang SC",
    "Hiragino Sans GB", "Noto Sans CJK SC", "Microsoft YaHei", ui-sans-serif,
    system-ui, sans-serif;
  --font-mono: ui-monospace, "SF Mono", "JetBrains Mono", "Cascadia Code",
    Menlo, Monaco, Consolas, monospace;
}

@media (prefers-reduced-motion: reduce) {
  *,
  *::before,
  *::after {
    animation-duration: 0.01ms !important;
    animation-iteration-count: 1 !important;
    transition-duration: 0.01ms !important;
    scroll-behavior: auto !important;
  }
}
```

> **零外部字体依赖**：完全使用系统原生中英文字体与等宽字体栈，确保离线 LAN / NAS 自托管容器内零外部 CDN 请求、零字体加载阻塞。

### 1.4 语义色情感区分速查

| 语义场景 | 视觉色系 | 图标隐喻 | 关键差异说明 |
|---|---|---|---|
| `active` / `archived` / `ready` / `succeeded` | 档案青绿（`ok`） | `CheckCircle2` / 实心圆点 | 健康与安全落盘 |
| `unavailable` 且 `archived` / `partial`（**已失效·已留存**） | 暖琥珀金（`preserved`） | `ShieldCheck` | 强调「源站没了，但你的副本完好」；封面角标用深棕磨砂底 + 金字 |
| `unavailable` 且 `is_stub=1` / `metadata_only`（**仅元数据存根**） | 中性石板灰（`neutral` + **虚线框**） | `Archive` | 诚实告知首次发现即失效，仅保留 `raw_tombstone.json`，无媒体文件 |
| `downloading` / `running` | 沉稳蓝（`progress`） | 脉冲圆点 / `ArrowDownToLine` | 活跃传输或分页抓取中 |
| `pending` / `queued` / `paused_manual` / `unconfigured` / `canceled` | 中性灰（`neutral`） | `Clock` / `PauseCircle` | 静止或人工预期暂停态 |
| `session_expired` / `paused_auth` / `partial` / `partial_succeeded` / `url_expired` / `warning` / 非回环 `local` 提示 | 琥珀告警（`warn`） | `KeyRound` / `AlertTriangle` | 需人工关注或续期，非风控硬熔断 |
| `verification_required` / `paused_verification` / `failed` / `error` | 克制朱红（`danger`） | `ShieldAlert` / `XCircle` | 最高优先级熔断或明确失败；Banner 左侧加 `3px` 实色边条 |
| `HEVC` / `VVC` / 其他非 H.264 编码 | 冷紫灰（`codec`） | 无图标，纯大写等宽字 | 仅作技术标识，与业务/告警色完全解耦；`H.264` 不在网格封面显示以减噪 |

### 1.5 排版层级与数字格式化约定

| 角色 | 字号 / 行高 | 字重 | 字距与字体特性 | 典型用途 |
|---|---|---|---|---|
| **登录页标题** | `20px / 28px` | `600` | `-0.02em` | `/login` 品牌主标 |
| **页面标题** | `18px / 26px` | `600` | `-0.015em` | 作品库 / 收藏夹 / 同步与任务 / 账号与设置 |
| **区块标题** | `14px / 20px` | `600` | `-0.01em` | 设置卡片标题、任务台面板标题、弹窗标题 |
| **卡片文案** | `13px / 18px` | `500` | `line-clamp-2` | 作品网格标题（固定 2 行高 `36px` 保持齐行） |
| **正文 / 详情文案** | `13.5px / 21px` | `400` | `whitespace-pre-wrap break-words` | 详情页完整文案、空状态说明、表单帮助文 |
| **辅助元信息** | `12px / 16px` | `400` | 作者名、时间、计数 | 卡片底行、表单备注、表头（`500`） |
| **徽标 / 角标** | `11px / 14px` | `500` | 封面 `HEVC` 可用 `10px font-mono tracking-[0.04em]` | 状态 Pill、封面浮层徽标 |
| **技术标识 / JSON** | `12px / 18px` | `400` | `font-mono tabular-nums` | `aweme_id`、`SHA-256`、磁盘路径、JSON 树、错误码 |

**统一格式化规则（收口至 `utils/format.ts`）**：
- **等宽对齐**：所有数字（统计胶囊、时长、页码、计数、文件大小、下载速率、码率、帧率、时间戳、任务表统计列）强制加 `tabular-nums`，防止 SSE 实时跳动导致行宽抖动。
- **时长（`duration_ms`）**：`< 1h` 格式化为 `MM:SS`（如 `02:14`）；`≥ 1h` 格式化为 `H:MM:SS`；`null` 或 `≤ 0` 隐藏。
- **字节数与磁盘容量**：统一采用二进制 `1024` 换算（`B` / `KB` / `MB` / `GB` / `TB`；`B`/`KB` 保留 0 位小数，`MB`/`GB` 保留 1 位小数，`TB` 保留 2 位小数）；鼠标 `title` 提示精确字节（如 `88,709,529 bytes`）。
- **速率**：`formatBytes(bytesPerSec) + "/s"`。
- **互动数（`digg/comment/collect/share_count`）**：卡片与紧凑格子中 `< 10,000` 显示千分位整数，`≥ 10,000` 显示 `1.2万`，`≥ 100,000,000` 显示 `1.2亿`；`title` 显示精确千分位整数；`null` 显示 `—`。
- **时间**：界面展示浏览器本地时区；近 24 小时同步/事件时间可用相对时间（`刚刚` / `12 分钟前` / `3 小时前`），作品发布时间展示 `YYYY-MM-DD`（同一年卡片底行可简写 `MM-DD`）；所有时间元素的 `title` 统一附完整本地时间 + 原始 UTC ISO-8601 字符串。
- **哈希与长 ID**：`SHA-256` 默认截断展示前 8 位 + `…` + 后 8 位（`ab12cd34…ef567890`），右侧配一键复制完整 64 字符按钮；`aweme_id` 完整展示不截断（通常 19 位纯数字）。

### 1.6 间距、图标与动效纪律

- **间距基准**：`4px` 栅格；主工作区内边距桌面 `px-6 py-5`（`24px / 20px`）、平板 `px-5 py-4`、移动端 `px-3.5 py-3.5`；卡片网格间距 `16px`（移动端 2 列 `10px`）；设置页卡片间距 `20px`。
- **图标体系**：推荐使用 `lucide-react`（ISC 协议，strokeWidth 默认 `1.65`），尺寸严格收口为 `12px`（封面微角标）、`14px`（按钮/胶囊/表内）、`16px`（侧边栏导航/工具栏）、`18px`（顶栏操作）、`20px–28px`（空状态/播放器控制）。
- **动效纪律**：
  - 交互过渡统一 `var(--duration-fast)`（120ms，悬停色/焦点）与 `var(--duration-base)`（180ms，弹窗淡入微缩 `scale(0.985) → 1`、侧边栏折叠、封面悬停 `scale(1.025)`），禁用弹性回弹（spring bounce）。
  - 下载进度条优先使用 `transform: scaleX(ratio)`（`transform-origin: left`），避免高频 SSE 更新触发布局重排。
  - 仅在 `running` / `downloading` 状态圆点上使用克制的低频呼吸脉冲（`2s ease-in-out infinite`）。
  - 完整尊重 `@media (prefers-reduced-motion: reduce)`（已在 `tokens.css` 统一降级）。

---

## 2. 整体导航架构与响应式断点

### 2.1 响应式断点与网格列数矩阵

| 断点区间 | 视口命名 | 导航壳形态 | 作品库主网格（推荐 CSS 自动适配列） | 收藏夹网格 |
|---|---|---|---|---|
| `< 640px` | 手机竖屏 | 抽屉侧边栏 + 底部 4 项 Tab 栏 | 固定 `2` 列（`gap: 10px`） | `2` 列（`gap: 10px`） |
| `640px – 767px` | 手机横屏 / 小屏 | 抽屉侧边栏 + 底部 4 项 Tab 栏 | `3` 列（`gap: 12px`） | `2` 列（`gap: 12px`） |
| `768px – 1199px` | 平板 | 默认折叠 `64px` 图标轨（点击浮层展开 `220px`） | `repeat(auto-fill, minmax(196px, 1fr))`（约 3–4 列） | `3` 列 |
| **`1200px – 1479px`** | **标准桌面（含 `1260×820`）** | 默认展开 `220px` 侧边栏（可手动收起至 `64px`） | `repeat(auto-fill, minmax(208px, 1fr))`（`gap: 16px`：**展开时精确 4 列 `236px`，收起时精确 5 列 `216px`**） | `repeat(auto-fill, minmax(228px, 1fr))`（精确 4 列） |
| `1480px – 1799px` | 宽屏桌面 | 默认展开 `220px` 侧边栏 | 5 列 | 4–5 列 |
| `≥ 1800px` | 超宽屏 | 默认展开 `220px` 侧边栏（主内容可选 `max-w-[1920px]`） | 6 列及以上 | 5–6 列 |

### 2.2 `1260×820` 桌面首屏空间预算与布局草图

`1260×820` 下展开 `220px` 侧边栏后，主内容区宽 `1040px`（左右内边距各 `24px`，净宽 `992px`）：
- 顶栏 `56px` + 标题与紧凑统计胶囊行 `48px` + 来源 Tab 与二级筛选工具条 `42px` + 垂直间距 `32px` = **`178px`**。
- 首屏留给媒体网格的净高度达 **`642px`**（占视口 **78.3%**）。
- 单张 3:4 作品卡片宽 `236px`（封面 `236×315px` + 间距 `8px` + 两行文案 `36px` + 作者行 `18px` = **`377px`**）：首屏完整呈现**第 1 行 4 张高清封面** + **第 2 行约 70% 画面**，兼顾信息密度与第一眼视觉呼吸感，非常适合作为 `README.md` 明暗双 Hero 截图。

```text
+----------------------+---------------------------------------------------------------------------+
| 220px Sidebar        | 1040px Main Column                                                        |
| --bg-canvas          | --bg-surface                                                              |
|                      | +-----------------------------------------------------------------------+ |
| [◆] dy-vault  v0.1.0 | | [🔍 搜索文案、作者、话题、BGM 或 aweme_id…      /]  [● 18m前 ↻] [+单链归档] | | 56px TopBar
|                      | +-----------------------------------------------------------------------+ |
| ▸ 作品库        412  | [可选：全局置顶告警 / 熔断 Banner — 正常本机态不占高度]                          |
|   🛡 已失效专区   19  |                                                                           |
|   ◫ 收藏夹        8  | 作品库               (● 已归档 406/412)  (🛡 已失效护盾 19)  (▤ 18.4 GB)   | 48px Title+Stats
|   ↻ 同步与任务    2  |                                                                           |
|   ⚙ 账号与设置    ●  | [全部|点赞|默认收藏|手动入库 | 🛡已失效]   [类型▾][编码▾][状态▾][作者▾][排序▾][⚙] | 42px FilterBar
|                      |                                                                           |
| ── 自定义收藏夹 ───   | +-------------+   +-------------+   +-------------+   +-------------+     |
|   摄影构图灵感    64  | |             |   |🛡已失效·留存  |   |         HEVC|   |  [blurred]  |     |
|   做饭快手菜      41  | |   3:4 封面   |   |   3:4 封面   |   |   3:4 封面   |   | [16:9 原图] |     | 315px
|   技术工具分享    38  | |             |   |             |   |             |   |  [blurred]  |     |
|   旅行目的地 [箱] 12  | |        01:28|   |        00:47|   |       ◫ 9  |   |        04:12|     |
|   查看全部 →          | +-------------+   +-------------+   +-------------+   +-------------+     |
|                      | 两行截断文案内容…   两行截断文案内容…   两行截断文案内容…   两行截断文案内容…     | 36px
| ──────────────────── | ○ 作者A    11-18  ○ 作者B    11-15  ○ 作者C    11-12  ○ 作者D    11-09    | 18px
| ● 主账号       正常  |                                                                           |
| [◐ ☀ ☾]   [◧]  [⎋]  | +-------------+   +-------------+   +-------------+   +-------------+     | Row 2 (~70%可见)
+----------------------+---------------------------------------------------------------------------+
```

**移动端（`< 768px`）布局草图**：

```text
+-----------------------------------+
| [☰] [🔍 搜索作品 / aweme_id…] [+] | 52px TopBar
+-----------------------------------+
| [可选：紧凑熔断 Banner + 续期按钮]  |
| 作品库 · 406 已归档 · 🛡19 · 18.4G | 横向紧凑摘要
| [全部][点赞][默认收藏][手动][🛡失效] | 横向无滚动条滑动 Tab
| [筛选 (2) ▾]          [最近发现 ▾] | 二级筛选收进底部 Sheet
| +--------------+ +--------------+ |
| |   3:4 封面    | |🛡已留存  HEVC| | 2 列网格 (gap 10px)
| |         01:28| |         00:47| |
| +--------------+ +--------------+ |
| 文案两行截断…     文案两行截断…     |
| ○ 作者A   11-18  ○ 作者B   11-15  |
+-----------------------------------+
| [作品库] [收藏夹] [任务•] [设置]    | 56px + safe-area BottomNav
+-----------------------------------+
```

### 2.3 侧边栏与顶栏元素细则

- **侧边栏（`Sidebar.tsx`）**：
  - 顶部品牌区：极简几何盾形播放框 SVG 标识（`24×24`）+ `dy-vault` 字标 + 只读版本号微标（取自 `GET /api/v1/system/health` 的 `version`，加载前留空占位不写死假版本号）。
  - 主导航 5 项（当前项使用 `--bg-surface-elevated` 背景 + `--border-subtle` 细框 + `--shadow-xs` + `--text-primary` 字重 `500`）：
    1. `作品库` → `/`（右侧显示 `stats.total`）
    2. `已失效专区` → `/?availability=unavailable`（仅当 `stats.unavailable > 0` 时右侧显示琥珀金胶囊计数；与 `/` 筛选态双向高亮同步）
    3. `收藏夹` → `/collections`（右侧显示收藏夹数）
    4. `同步与任务` → `/jobs`（有任务 `running`/`queued` 时显示蓝色脉冲点；否则有未读事件时显示计数胶囊）
    5. `账号与设置` → `/settings`（右侧 `6px` 语义圆点映射 `account.auth_status`）
  - 次级快捷区「自定义收藏夹」（仅 `220px` 展开态显示）：展示 `GET /api/v1/collections` 前 5 个收藏夹；`state === 'removed_from_source'` 的条目名称降低饱和度并附 `12px` `Archive` 图标；超过 5 个时底部显示 `查看全部 →`。
  - 底部固定区：
    - **单账号健康入口条**（整行可点，跳转 `/settings#account`）：状态圆点 + 账号 `label`（未创建时显示`未配置账号`）+ 短状态词（`正常` / `已过期` / `需验证` / `已暂停` / `异常` / `待配置`）；若处于 `cooldown_until > now`，副行显示`冷却至 HH:mm`。
    - **工具图标行**：三态主题切换（`跟随系统 / 浅色 / 深色`）、侧边栏折叠按钮（`[`，持久化至 `localStorage["dy_vault_sidebar_collapsed"]`）、登出按钮（`POST /api/v1/auth/logout`，**仅 `auth_mode === "password"` 渲染**）。
- **顶栏（`TopBar.tsx`，`position: sticky; top: 0; backdrop-filter: blur(12px)`）**：
  - 搜索框（桌面 `w-full max-w-[440px] h-9`）：左 `Search` 图标，占位符 `搜索文案、作者、话题、BGM 或 aweme_id…`，空态右端显示轻量 `<kbd>/</kbd>`，有值时显示 `×` 清空按钮。在 `/` 与 `/collections/:id` 输入防抖 `280ms` 原地检索；在其余页面按 `Enter` 跳转 `/?q=<encoded>`。
  - 右侧操作组：
    - **SSE 异常提示芯片**：正常连接时**不额外占位**（保持顶栏克制）；断线重连超过 `5s` 显示琥珀提示`实时连接重连中…`；触发 `503` 或退避中显示`已降级定时刷新`（悬停展示手动重连按钮）。
    - **同步状态与快捷触发组**（`h-9` 组合胶囊）：
      - 左侧文本链接（跳转 `/jobs`）：空闲时显示`上次同步 18 分钟前`（无历史时`尚未同步`）；有任务执行时切换蓝色脉冲点 + `同步中 · 第 4 页` 或 `下载中 · 3 个任务`。
      - 右侧独立图标按钮（`↻`，`title="立即执行增量同步"`）：触发 `POST /api/v1/jobs/trigger`（`{ account_id, scope: "all", mode: "incremental", collection_id: null }`）；账号非 `active`、未配置或已有列表同步任务运行时禁用并在 `title` 中解释原因。
    - **主按钮 `+ 单链归档`**（`h-9 px-3.5 bg-accent hover:bg-accent-hover text-accent-fg rounded-[var(--radius-md)] text-[13px] font-medium`）：点击或按 `N` 打开单链快速归档弹窗。

### 2.4 全局置顶 Banner 优先级栈（`GlobalBanners.tsx`）

Banner 置于顶栏正下方、页面滚动区上方；**绝不使用全屏阻断弹窗**，确保即便登录态过期或触发风控，用户仍可随时浏览、播放与下载本地已归档作品。同屏按严重级别自上而下最多同时展示 **2** 条（低优折叠计数提示）：

| 优先级 | 触发条件 | 色系与形态 | 文案规范（合规、无恐慌） | 可关闭性 | 操作按钮 |
|---|---|---|---|---|---|
| **P0** | 媒体库 `health` 为 `offline` 或 `read_only` | 掉盘用 `danger`，只读用 `warn`，均带左侧竖条和 `ShieldAlert` | **「媒体库不可访问」**或**「媒体库为只读」**，展示配置路径与已暂停的写入操作。只读时已有媒体可正常播放。 | 不可关闭（存储恢复后消失） | `排查存储`（`/settings#storage`） |
| **P1** | `account.auth_status === "verification_required"` | `danger` 浅底 + 左侧 `3px` `--danger-solid` 竖条 + `ShieldAlert` | **「抖音触发安全验证，自动同步已熔断暂停」** — 附脱敏 `auth_status_reason`；补充说明「已归档的本地作品仍可正常离线浏览。请在官方页面完成人工验证后，重新导入 Cookie 或点击恢复。」 | **不可关闭**（状态解除自动消失） | `前往续期 / 恢复`（`/settings#account`）、`查看事件`（`/jobs?category=verification`） |
| **P2** | `account.auth_status === "session_expired"` | `warn` 浅底 + 左侧 `3px` `--warn-dot` 竖条 + `KeyRound` | **「抖音登录态已过期，定时同步已暂停」** — 「已归档内容不受影响。请重新导入个人 Cookie 并验证后恢复。」 | **不可关闭** | `更新 Cookie`（`/settings?action=import-cookie`）、`重新探测`（调用 `check-session`，带 10s 节流） |
| **P3** | `account.auth_status === "error"` | `danger` 浅底 + `AlertOctagon` | **「账号状态异常」** — 展示脱敏 `auth_status_reason`（若涉及凭据解密失败提示重新导入 Cookie 或核查主密钥 `/data/secret.key` / `DY_VAULT_SECRET_KEY`）。 | **不可关闭** | `前往账号设置`（`/settings#account`） |
| **P4** | `auth/me` 返回 `auth_mode === "local"` **且**非回环无鉴权风险标志为 `true` | `warn` 柔和提示条 + `ShieldOff` | **「当前处于无鉴权 local 模式且检测到非本机访问」** — 「如经局域网、Tailscale 或反向代理暴露，请立即设置 `DY_VAULT_AUTH_MODE=password` 与管理员口令。」 | 仅允许**当前标签页临时收起**（`sessionStorage`，重启浏览器重新提醒） | 无虚假“一键开启”按钮（该项须改环境变量重启） |
| **P5** | 无账号或 `account.auth_status === "unconfigured"`（仅 `/` 与 `/collections` 显示） | `accent-soft` 轻底 + `Info` | **「尚未配置抖音账号凭据」** — 「导入 Cookie 即可开始自动备份点赞、默认收藏与自定义收藏夹，或提交单链入库。」 | 不可关闭（完成导入即消失） | `配置账号`（`/settings?action=import-cookie`） |
| **P5′** | 迁移、切换或旧目录清理进行中（设置页在存储分区展示详情） | `progress` ＋ `ArrowRightLeft`，复制阶段显示实时百分比，正在停止时用 `warn` | **「正在迁移媒体库」**或**「正在切换媒体库路径」**，提示新的同步、下载与导入已暂停，源存储可读时已有视频可播放。旧目录清理显示**「正在清理媒体库旧目录 · 不影响同步与下载」**。 | 当前标签页可收起该阶段的提示 | `查看进度`（`/settings#storage`） |
| **P5″** | 最新迁移失败、中断、取消，或清理失败、中断、部分失败，且结果未读 | `warn` ＋ `TriangleAlert` | **「媒体库迁移未完成」**，正文为「媒体库仍在使用原路径，视频可正常播放。」清理未完成时为「已切换到新路径，部分旧文件未删除。」 | `知道了`按迁移 ID、更新时间和状态记为已读，结果卡、横幅、导航圆点与标题胶囊同步更新 | `查看详情`（`/settings#storage`） |
| **P6** | `library_free_bytes` 或 `data_free_bytes` 低于 `settings.min_free_disk_mb * 1024 * 1024` | `warn` 紧凑细条 + `HardDrive` | **「磁盘剩余空间低于预留阈值」** — 展示当前媒体库路径与 `/data` 的可用空间，提示新下载任务可能因 `DISK_SPACE_LOW` 中止。 | 可在当前会话收起 | `存储设置`（`/settings#storage`） |

写入暂停期间统一禁用发起同步、重试下载、提交单链归档、上传及执行导入的入口，并显示暂停原因。非写入操作继续可用，媒体能否播放取决于当前目录的读取状态。切换完成后，仅清理旧目录时继续允许写入。

> 正常本机回环（`127.0.0.1:8080`）且账号 `active`、磁盘充足时，**Banner 区域高度为 `0px`**。

### 2.5 路由清单

| 路径 | 视图 | 访问门控 | Query / 深度链接约定 |
|---|---|---|---|
| `/` | 作品库首页 | 已鉴权或 `local` | `q`、`source`、`availability`、`archive_status`、`work_type`、`codec`、`author_sec_uid`、`published_from`、`published_to`、`include_removed_relations`（仅 `false` 时写入 URL 保持干净）、`sort`、`page`、`page_size`、`work`（打开对应 `work_id` 详情 Lightbox） |
| `/works/:workId` | 作品详情直达路由 | 已鉴权或 `local` | 从外部链接、新标签页或 `/jobs` 深链打开时渲染全高双栏播放器，左上提供 `← 返回作品库` |
| `/collections` | 自定义收藏夹列表 | 已鉴权或 `local` | 可选 `state=present\|removed_from_source`、`q`（前端过滤） |
| `/collections/:collectionId` | 单个自定义收藏夹作品列表 | 已鉴权或 `local` | 复用 `/` 全部筛选/排序/分页与 `work` Query 参数（额外支持默认启用 `sort=source_order`） |
| `/jobs` | 同步与下载控制台 | 已鉴权或 `local` | `download_status`、`job_status`、`job_scope`、`level`、`category`、`unacknowledged_only`、`job_id`（高亮并展开详情） |
| `/settings` | 账号凭据与全局设置 | 已鉴权或 `local` | Hash `#account` / `#notifications` / `#storage` / `#download-settings` / `#security`（仅 `password`）。旧链接 `#sync` 定位到账号分区。`?action=import-cookie` 自动展开 Cookie 导入抽屉。 |
| `/login` | 管理员登录页 | 仅 `password` 未登录态 | `?redirect=<relative_path>`（严格校验单 `/` 开头且非 `//`）；`local` 模式或已登录自动重定向至 `/` |
| `*` | 轻量 404 页面 | 同上 | 提示路径不存在并提供「返回作品库」按钮（后端 SPA fallback 不拦截 `/api/*`） |

---

## 3. 六大核心视图与交互规范

### 3.1 作品库首页（`/`）与收藏夹内视图（`/collections/:collectionId`）

#### 数据来源 API
- `GET /api/v1/system/stats`：顶部紧凑统计胶囊与悬停明细。
- `GET /api/v1/works`：主媒体网格分页数据（参数严格遵循 [API.md](./API.md) §2.3）。
- `GET /api/v1/authors?q=...`：作者筛选下拉异步检索（按归档数倒序）。
- 处于 `/collections/:collectionId` 时额外请求 `GET /api/v1/collections/{collectionId}`，并在 `GET /api/v1/works` 固定注入 `collection_id={collectionId}`。

#### 顶部紧凑统计胶囊（`StatsStrip.tsx`）
与页面标题 `作品库` 同行右对齐（移动端折至标题下方横向排列），**禁用高大仪表盘 KPI 卡片**，保持高度 `30px` 的极简胶囊：
1. **已归档胶囊**：`ok-dot` + `已归档` + `{archived} / {total}`（`tabular-nums`）；Tooltip 展示 `pending` / `downloading` / `partial` / `metadata_only` / `failed` 与视频/图文/实况分布。
2. **已失效护盾胶囊**（可点击按钮）：`ShieldCheck`（`--preserved-dot`）+ `已失效护盾` + `{unavailable}`；当 `unavailable > 0` 且当前激活「已失效专区」时高亮 `--preserved-bg` + `--preserved-border`；点击切换 `availability=unavailable`。
3. **档案占用胶囊**：`HardDrive` + `{formatBytes(total_size_bytes)}`；Tooltip 展示当前媒体库路径与 `/data` 的可用空间（`library_free_bytes`、`data_free_bytes`）。
4. **条件失败胶囊**（仅 `failed > 0` 时出现）：`danger` 浅底链接胶囊 `{failed} 项失败`，点击跳转 `/?archive_status=failed`。

#### 筛选工具条（`WorkFilterBar.tsx`）
- **左侧：主来源分段 Tab**（`bg-surface-subtle p-0.5 rounded-[var(--radius-md)] h-8`）：
  - `全部`（`source=all`, `availability=all`）
  - `点赞`（`source=like`）
  - `默认收藏`（`source=bookmark`）
  - `手动入库`（`source=manual_url`）
  - 竖向 `1px` 分隔线 + **`已失效专区`**（`ShieldCheck` 图标 + `availability=unavailable`；激活态使用暖琥珀金文字与 `--bg-surface-elevated` 凸起底，并允许用户在下方上下文细选条中进一步点选具体枚举：`全部失效` / `列表消失` / `上游已删` / `已设私密` / `日常过期` / `访问受限` / `状态未知`，且仍可叠加 `source` 筛选）。
- **右侧：紧凑二级筛选器**（统一样式 `h-8 px-2.5 text-[12px] rounded-[var(--radius-md)] border border-border-default bg-surface`，任一非默认值时切换 `border-accent-border bg-accent-soft text-accent-text`）：
  - `类型`（`work_type`）：全部 / 视频 / 图文 / 实况 / 未知。
  - `编码`（`codec`）：全部 / `H.264` / `HEVC (H.265)` / `其他视频编码`（`other`，副标说明「不含图文，如 VVC / bytevc2」）。
  - `状态`（`archive_status`）：全部 / 已归档 / 下载中 / 排队中 / 部分完成 / 仅元数据 / 失败。
  - `作者`（`author_sec_uid`）：带搜索框的异步 Combobox（`GET /api/v1/authors?q=...`，防抖 `220ms`），每行显示作者昵称、可选 `@抖音号` 与右侧归档数。
  - `排序`（`sort`）：
    - `最近发现`（`first_seen_desc`，默认）
    - `最新发布`（`published_desc`）
    - `最早发布`（`published_asc`）
    - `最近失效`（`disappeared_desc`，从侧边栏或 Tab 首次切入「已失效专区」且用户未手动改过排序时，可自动切为 `disappeared_desc`）
    - `体积最大`（`size_desc`）
    - `源列表顺序`（`source_order`）：**当且仅当指定了单个非 `all` `source` 或处于 `/collections/:collectionId` 时可选**；否则禁用并附 Tooltip「请先选择单个来源或进入自定义收藏夹」（严格匹配 `API.md` `422 VALIDATION_ERROR` 约束）。当用户切回 `全部` 来源时，若当前为 `source_order`，自动重置为 `first_seen_desc`。
  - `更多筛选 / 显示` 图标按钮（`SlidersHorizontal`，避免 `1260px` 工具条换行拥挤；存在非默认值时右上角显示 `6px` 靛蓝圆点）：
    - **发布时间范围**（`published_from` / `published_to`，双日期选择器，提交转换为完整 UTC ISO-8601 起止时间）。
    - **包含源站已移除关系**（`include_removed_relations`，Switch 开关，**默认开启 `true`**）：说明文案「开启后，取消点赞或移出收藏夹的作品仍保持可见；关闭后仅看目前仍在源列表中的记录」。
- **移动端（`< 768px`）**：主来源 Tab 保持横向滚动单行；二级筛选合并进单个 `筛选 (N)` 按钮唤起底部 `Drawer`（Sheet），排序下拉保留在右侧直接可达。
- **已启用筛选 Chip 条**：**仅当**存在 `q` 或任一非默认二级筛选时出现，逐项展示可点 `×` 移除的胶囊（如 `编码: HEVC ×`、`仅看源站仍在列表 ×`），末尾提供 `重置全部` 按钮。默认态完全隐藏以保持首屏清爽。

#### 作品网格卡片（`WorkCard.tsx`）
采用**无厚重外框的画廊式排版**：仅 `3:4` 媒体封面容器带 `1px solid var(--border-subtle)` 细框与 `rounded-[var(--radius-lg)]`，下方直接排布干净的文字元信息。

- **封面容器（`aspect-[3/4] relative overflow-hidden rounded-[var(--radius-lg)] bg-media-placeholder`）**：
  - 优先加载 `cover_thumb`（`480px` WebP），未 `ready` 时回退 `cover_origin`；均不可用时（`is_stub=1`、`metadata_only` 或待下载）渲染静谧档案占位面（淡线框盾牌/胶片图标 + 单行短文`暂无封面快照`或`封面等待下载`）。图片强制 `loading="lazy" decoding="async"`。
  - **横屏封面适配策略**：保持整个网格统一 `3:4` 高度齐行；
    - 竖屏与近方形（`primary_width / primary_height ≤ 1.25` 或尺寸缺失）：`object-cover object-center`。
    - 明显横屏（`primary_width / primary_height > 1.25`，如 `16:9` 视频）：底层渲染同张缩略图的静态模糊暗化衬底（`scale-110 blur-xl opacity-45 brightness-75 pointer-events-none`），前景居中渲染 `object-contain` 完整原构图，杜绝横屏标题与画面主体被裁切。
- **四角浮层徽标预算（每角最多 1 枚，严禁拥挤重叠）**：
  - **左上角（防失效保护语义）**：
    - `availability !== 'active'` 且 `archive_status` 为 `archived` / `partial`：`--overlay-preserved-bg` 磨砂金盾胶囊 `[ShieldCheck] 已失效·已留存`（移动端 `< 640px` 精简为 `[ShieldCheck] 已留存`）。
    - `availability !== 'active'` 且（`is_stub === 1` 或 `archive_status === 'metadata_only'`）：`--overlay-pill-bg` 磨砂灰胶囊 `[Archive] 仅元数据`。
    - `availability === 'active'`：**留空**。
  - **右上角（异常 / 进行中 / 编码标识，按以下优先级仅显示 1 枚）**：
    1. `archive_status === 'failed'`：红点磨砂胶囊 `失败`。
    2. `archive_status === 'partial'`：琥珀点磨砂胶囊 `部分`。
    3. `archive_status === 'downloading'`：蓝脉冲点磨砂胶囊 `下载中`（封面最底边叠加 `2px` 蓝色实时进度线）。
    4. `archive_status === 'pending'`：灰点磨砂胶囊 `排队中`。
    5. `is_h265 === true`：紫灰边磨砂等宽胶囊 `HEVC`。
    6. `primary_codec` 非空且非 `'h264'` / `'hevc'`：等宽大写胶囊（如 `VVC`）。
    7. 其余（含正常 `H.264` 与纯图文）：**留空**。
  - **右下角（媒体形态与时长，置于底端微渐变 `--overlay-scrim-bottom` 之上）**：
    - `video`：`tabular-nums` 时长（如 `02:14`）。
    - `image_album`：`[Images] {image_count}`。
    - `live_album`：`[CircleDot] 实况 · {image_count}`（移动端简写 `LIVE · {image_count}`）。
  - **左下角**：常态留空；在单来源或收藏夹视图中若该条关系为 `removed_from_source`，仅在悬停（或辅助读屏文本）显示低调磨砂签 `已移出源列表`。
- **桌面悬停交互（`@media (hover: hover)`）**：
  - 封面图轻缓放大 `scale-[1.025]`（`180ms`）；底端渐显精炼微信息行：`{formatBytes(total_size_bytes)}` · `{YYYY-MM-DD}`，右上/左上角标保持稳固不跳动。
- **底部文字区（`mt-2 space-y-1`）**：
  - 第 1 行：`desc_text`（纯文本，`line-clamp-2 min-h-[36px] text-[13px] leading-[18px] font-medium text-ink`）；`desc_text` 为空时：`is_stub === 1` 显示弱化文案`上游已失效（无正文快照）`，其余显示`无文案作品`。
  - 第 2 行（`flex items-center justify-between gap-2 text-[12px] text-ink-tertiary`）：左侧 `16×16` 圆形作者头像快照（不可用时用基于昵称首字的低饱和单色首字圆）+ 单行截断 `author_nickname`；右侧展示简短发布日期（无 `published_at` 时退回 `first_seen_at`）。

#### 翻页栏（`Pagination.tsx`）
- 严格遵循 `API.md` §1.2 **`page` 与 `cursor` 互斥规则**：Web 网格默认使用 **`page` + `page_size`**（发请求时**严禁**同时附带 `cursor`）。
- 布局：左`共 {total} 条 · 第 {start}–{end} 条`；中 `上一页` / 省略页码按钮 / `下一页`；右紧凑 `每页 24 / 48 / 96` 下拉（上限 `≤ 100`，偏好存 `localStorage["dy_vault_page_size"]`）。
- 切换任意筛选词、来源或排序时自动重置 `page = 1`；翻页后平滑回到网格顶部。

#### 收藏夹详情头部扩展（`/collections/:collectionId`）
复用上述筛选条、网格与翻页栏，上方增加轻量收藏夹面首：
- 面包屑：`收藏夹 / {collection.name}`。
- 主行：收藏夹名称 +（当 `state === 'removed_from_source'` 时）中性虚线徽标 `[Archive] 只读快照 · 源夹已移除`。
- 描述（如有）+ 元信息胶囊行：`本地已归档 {archived}` · `上游宣称 {reported_item_count ?? '—'}` · `已失效护盾 {unavailable}` · `最近同步 {time}`。
- 右侧操作：`同步此夹` 下拉按钮（`增量同步` / `深度对账`，调用 `POST /api/v1/jobs/trigger`，`scope: "single_collection"`, `collection_id`）；若 `state === 'removed_from_source'` 则禁用并提示「源收藏夹已移除，保留本地只读快照，不再向上游拉取」。

#### 状态矩阵
- **加载骨架**：与当前列数匹配的 `12` 张静态低对比脉冲占位卡（`3:4` 圆角块 + 2 条模拟文字行），严禁整页白屏旋转菊花。
- **空状态**（按语境区分 4 种文案）：
  1. 尚未配置账号 / 库为空：`档案库还是空的` + 引导文案 + 主按钮`配置账号`或`触发首次同步` / `单链归档`。
  2. 「已失效专区」为空（正向反馈）：`ShieldCheck` 青绿图标 + `太好了，目前还没有失效作品` + `已归档作品在源站均保持可访问状态。`
  3. 搜索或筛选无结果：`没有匹配的作品` + 简短检索提示（`多关键词以空格分隔按 AND 匹配；输入 6 位及以上纯数字优先精确匹配 aweme_id`）+ `重置筛选` 按钮。
  4. 单个收藏夹为空：`该收藏夹暂无本地作品` + `立即同步此夹`（若 `present`）。
- **错误态**：网格区居中展示柔和错误卡（脱敏 `error.message` + 等宽 `error.code`）+ `重试` 按钮。
- **SSE 静默防跳动**：用户停留在 `/` 第 1 页且滚动距离 `≤ 300px` 时，收到 `work.archived` 防抖刷新列表；若已下滑浏览或在第 `2+` 页，则在网格顶部浮现柔和胶囊 `有 {n} 条新归档作品 · 点击刷新`，避免卡片在鼠标下方突然错位。

---

### 3.2 作品详情与沉浸播放器（`WorkDetailModal.tsx`）

#### 推荐交互形态：全幅双栏 Lightbox Modal（URL 同步 `?work={work_id}`）+ `/works/:workId` 直达路由
- **选型理由**：相比窄侧边抽屉（Drawer），抖音主体为 `9:16` 竖屏视频/高清图文，同时右侧需舒适呈现完整文案、失效时间线、技术参数与原始 JSON 树；双栏居中 Lightbox（桌面 `w-[min(1340px,calc(100vw-40px))] h-[min(860px,calc(100vh-40px))] rounded-[var(--radius-xl)]`）可让左侧舞台占据 `~900px` 宽、右侧检视面板固定 `400px`（`1024–1199px` 收窄至 `360px`），互不挤压且保留关闭后列表页精确滚动位置。
- **移动端（`< 900px`）**：切为全屏纵向 Sheet，上方深色媒体舞台（视频/轮播，最大高度 `56vh`），下方自然纵向滚动检视面板。
- **URL 同步与焦点管理**：点击卡片通过 query 写入 `?work={work_id}`；直接刷新 `?work={work_id}` 或访问 `/works/:workId` 均可直达。打开时锁定外层页面滚动并将焦点移入弹窗；关闭时恢复触发 `WorkCard` 焦点并暂停/释放 `<video>` 与 `<audio>` 播放。

```text
+-------------------------------------------------------+----------------------------------+
| Left Media Stage (flex-1, --bg-media-stage 恒暗)       | Right Inspector (400px, surface) |
|                                                       | [↑ 上一条] [↓ 下一条]   [↗] [×]  | 48px
|  [● 实况 LIVE]                          [⤢] [⬇ 原文件]  | 概览  |  技术参数  |  原始 JSON • | 40px
|                                                       | -------------------------------- |
|                   +---------------+                   | +------------------------------+ |
|          [<]      |               |      [>]          | | 🛡 上游作品已删除·本地已留存   | |
|                   |  <video> /    |                   | | 不可变保护说明 · 2026-11-20    | |
|                   |  图文当前帧    |                   | +------------------------------+ |
|                   |  (或 HEVC     |                   | (○) 作者昵称         [筛选作者]  |
|                   |   降级卡片)   |                   |     @unique_id · 属地上海        |
|                   +---------------+                   |                                  |
|                                                       | 完整作品文案（纯文本 selectable） |
|                                                       | #话题一  #话题二                  |
|  ┌─────────────────────────────────────────────────┐  |                                  |
|  │ ▶ 音乐标题 — 音乐作者     ━━●━━━━━  0:18 / 1:12 🔊│  | ♪ 音乐标题 — 音乐作者            |
|  └─────────────────────────────────────────────────┘  | [赞 1.2万][评 348][藏 2.1千][转] |
|          [缩略1][缩略2*][缩略3•][缩略4][缩略5]          | 来源：[点赞] [默认收藏·已移出]    |
|                                                       | 收藏夹：[摄影构图灵感]            |
|                                                       | 时间线：                          |
|                                                       |  ● availability_changed  11-20   |
|                                                       |  ○ initial 首次入库       11-02   |
+-------------------------------------------------------+----------------------------------+
```

#### 数据来源 API
- `GET /api/v1/works/{work_id}`：弹窗打开时拉取完整详情（打开瞬间先以列表缓存的缩略图与文案乐观占位，杜绝白闪）。
- `GET /api/v1/media/{asset_id}`：`<video>`、`<audio>`、`<img>` 内联流（同源自动携带 Cookie，完整支持 `Range` 拖动与 `ETag`）。
- `GET /api/v1/media/{asset_id}/download`：原文件附件下载。
- `GET /api/v1/works/{work_id}/raw?variant=latest|initial|tombstone`：仅在用户切换到「原始 JSON」Tab 时按需懒加载，并按 `(work_id, variant)` 缓存在组件内存中。
- `POST /api/v1/works/{work_id}/retry`：为该作品全部 `pending` / `failed` 资产重新入队重试。

#### 键盘快捷键（明确区分「切换作品」与「切换图集页」，避免冲突）
- `Esc`：若处于图片放大查看态，先退出放大；否则关闭详情弹窗。
- `Space`：焦点不在按钮/输入框/链接或原生媒体控件上时，播放/暂停当前视频（图文/实况作品则播放/暂停 BGM 音频）并阻止页面滚动。
- `←` / `→`：
  - `video` / `unknown`（且焦点不在 `<video>` 进度条上）：切换当前列表的**上一条 / 下一条作品**（焦点在 `<video>` 内时交给浏览器原生快退/快进）。
  - `image_album` / `live_album`：切换当前图集的**上一张 / 下一张幻灯片**。
- `↑` / `↓`（或 `Shift + ←` / `Shift + →`）：全作品类型通用，切换当前列表的**上一条 / 下一条作品**（当右侧检视面板正在滚动时，焦点位于输入/可滚文本区域内不劫持方向键；顶部步进按钮始终 hover 提示快捷键）。
- `M`：静音 / 取消静音当前活跃音视频。
- `F`：视频触发全屏；图文切换放大预览模式。

#### 左侧媒体舞台细则
1. **视频（`video`）**：
   - 使用原生 `<video controls playsInline preload="metadata" poster={coverUrl} src="/api/v1/media/{video_primary.id}" />`（**严禁**在 URL 拼接任何 Token）。
   - **HEVC / H.265 与不支持编码优雅降级**（三层判定，既不误杀支持硬解的 Safari/Edge/Chrome，也不漏掉 Chromium 有声黑屏）：
     1. *预检提示*：对 `is_h265 === true` 或 `video_codec` 非 `h264` 的视频，通过 `video.canPlayType('video/mp4; codecs="hvc1.1.6.L93.B0"')` / `hev1.1.6.L93.B0` 检测；若两者均返回 `""` 展示降级卡并提供次要按钮`仍尝试浏览器播放`。
     2. *错误事件*：监听 `onError`，捕获 `MediaError.MEDIA_ERR_SRC_NOT_SUPPORTED` 或 `MEDIA_ERR_DECODE` 立即切换至降级卡。
     3. *有声黑屏兜底*：`onLoadedMetadata` 触发后，若 `el.videoWidth === 0` 且资产元数据 `width > 0`（典型 HEVC + AAC 仅音频解码表现），在舞台顶部弹出清晰降级提示条或切换降级卡。
     - **降级卡内容**：暗化模糊封面衬底之上居中展示精致暗色卡片——`FileVideo` 图标、标题`当前浏览器无法直接解码此视频编码`、说明`dy-vault 已完整保留原始无水印文件，v0.1 不做在线转码。请下载后使用 VLC、IINA、PotPlayer 或系统播放器观看。`、等宽参数行（`{codec} · {w}×{h} · {fps} fps · {bitrate} · {size} · {gear_name}`）、主按钮`下载原文件`（`/api/v1/media/{video_primary.id}/download`）。
   - **非 `ready` 状态**：`pending`/`downloading` 展示封面 + 状态与 SSE 实时进度条；`failed` 展示脱敏 `last_error` + `重试下载`按钮；`unavailable` / `is_stub=1` 展示档案存根铭牌 + 快捷按钮`查看失效存根 JSON`。
2. **图文 / 实况图（`image_album` / `live_album`）**：
   - **严格按 `sort_order` 配对实况视频**：建立 `Map<sort_order, MediaAsset>` 映射 `live_photo_video` 与同序号 `image_slide`（严禁按数组下标配对，严格遵守 [DATA_MODEL.md](./DATA_MODEL.md) §2.7）。
   - **放大查看**：点击主图或工具栏放大图标进入 `1× ↔ 2×` 查看模式，支持鼠标拖拽平移与滚轮缩放。
   - **实况（Live）切换**：当前页存在 `ready` 态配对 `live_photo_video` 时，左上角显示磨砂胶囊开关 `[CircleDot] 实况 LIVE`；开启后平滑切为 `<video autoPlay playsInline loop muted={bgmPlaying} src="/api/v1/media/{live.id}" />`（若 `_live.mp4` 为不受支持的 HEVC，平滑回退静态图并提示可下载该实况原文件）。若配对实况处于 `pending`/`failed`，展示禁用说明芯片（`实况排队中` / `实况下载失败`）。
   - **缩略图条**：居中横向滚动条，单项 `44×56px` 圆角略图；当前项 `2px solid #fff` 描边；含实况视频的页在右下角叠 `5px` 亮白圆点；失败页显示暗色错误图标占位。
   - **BGM 音频控件（`BgmAudioBar.tsx`）**：仅当 `audio_bgm` 为 `ready` 时停靠于媒体舞台下方；含播放/暂停、`music_title — music_author`、可拖动 `<input type="range">` 进度条（底层 `<audio preload="metadata" loop>`）、等宽时间 `0:18 / 1:12`、静音按钮与单资产下载图标。**默认暂停**，避免突然出声。

#### 右侧检视面板（3 个 Tab）
顶部固定 `48px` 控制行：左 `↑` / `↓` 切作品按钮及列表位次（如 `4 / 24`）；右外链原作品图标（严格校验 `https://` 且域属 `douyin.com` / `iesdouyin.com` 才可点击，`target="_blank" rel="noopener noreferrer"`，`title="尝试在抖音打开原链接"`）与固定位置关闭按钮 `×`。

- **Tab 1：`概览`**
  1. **状态保护 / 失败提示卡**（条件渲染）：
     - `availability !== 'active'` 且媒体已留存：暖琥珀金 `ShieldCheck` 卡片，标题按枚举映射（见 §6.1），正文说明本地媒体与有效原始 JSON 永不被后续同步删除或覆写，底行展示 `disappeared_at` 与可选 `upstream_reason` 等宽标签。
     - `is_stub === 1` 或 `archive_status === 'metadata_only'`：中性虚线 `Archive` 卡片，说明首次发现即失效，仅存根。
     - 存在任意 `pending` / `failed` 资产时：紧凑提示条写明失败数量（区分必需资产与可选资产），提供 **`重试失败资产`** 按钮（`POST /api/v1/works/{work_id}/retry`，提示该操作会将本作品全部待处理/失败资产重新入队；`202` 后通过 SSE 同步进展）。
  2. **作者信息卡**：`40px` 头像快照、昵称（纯文本）、`@unique_id`（如有）、`ip_label`（如有）、`筛选该作者` 轻量按钮（应用 `author_sec_uid` 筛选并关闭弹窗）；`author_signature` 非空时以 2 行弱化折叠文展示。
  3. **完整文案与话题**：`desc_text` 原样纯文本可复制；`hashtags_json` 渲染为可点击淡灰胶囊，点击以该话题关键词检索作品库。
  4. **BGM 摘要条**（`music_title` 非空时）：`Music` 图标 + 标题 + 作者。
  5. **互动快照 4 格**：点赞 / 评论 / 收藏 / 分享，紧凑 1px 分隔四列格子，`null` 显示 `—`，底标`最近有效抓取快照 · {last_seen_at}`。
  6. **所属来源与自定义收藏夹**：
     - `relations` 胶囊：`点赞` / `默认收藏` / `手动入库`（悬停展示已去追踪参数的 `source_input_url`）；`state === 'removed_from_source'` 保留展示，改为虚线淡化胶囊 + `已移出` 标记（Tooltip 附 `removed_at`）。
     - `collections` 胶囊：点击跳转 `/collections/{collection_id}`；若归属项或父收藏夹为 `removed_from_source`，样式淡化并注明只读快照。
  7. **关键时间与变更时间线（`snapshots`）**：
     - 键值时间表：发布时间、首次发现、归档完成、最近确认、首次失效（如有）。
     - 纵向极简时间轴：展示 `work_snapshots`（`initial` / `metadata_changed` / `availability_changed` / `tombstone`）；`metadata_changed` 条目支持展开查看当时捕获的 `author_nickname` 与 `desc_text` 纯文本快照。
- **Tab 2：`技术参数`**（若任意资产为 `failed`，Tab 标签右侧显示 `5px` 告警点）
  - **作品级参数表**：`aweme_id`（含复制）、类型、归档状态、可用状态、是否存根、主分辨率、主视频编码（含 `HEVC` 标识）、帧率、码率（`Mbps`/`kbps`）、时长、已落盘媒体总大小（注：`不含 JSON 边车文件`）、磁盘相对目录 `storage_rel_dir`（等宽断行 + 复制）。
  - **资产清单（`media_assets[]`）**：按 `role` 顺序与 `sort_order ASC` 排列，每张资产小卡包含：
    - 角色中文名 + 序号（`sort_order > 0` 显示 `#001`）+ 可选标签（`cover_thumb`、`author_avatar` 以及普通视频的 `audio_bgm` 标`可选`）。
    - 状态徽标（`ready` / `downloading` / `pending` / `failed` / `unavailable`）。
    - 等宽参数行：`mime_type` · `w×h` · `video_codec / audio_codec` · `bitrate` · `fps` · `gear_name` · `file_size_bytes`。
    - `SHA-256` 截断显示 + 一键复制完整哈希（复制成功 `1.5s` 变为勾号）。
    - `rel_path`（等宽可复制）。
    - `status === 'ready'` 时右侧显示 **`下载原文件`** 图标按钮（`/api/v1/media/{asset_id}/download`）。
    - `status === 'failed'` 时底部展示脱敏 `last_error` 与 `触发本作品重试` 轻按钮（若为 `cover_thumb`，副注说明「本地重新派生，不请求上游」）。
- **Tab 3：`原始 JSON`**
  - 顶部工具条：
    - 变体分段切换：`最新 (latest)` / `首次 (initial)` / `失效存根 (tombstone)`。当 `has_raw_initial === false` 时禁用 `initial`；当 `has_raw_latest === false` 时禁用 `latest`（Tooltip 说明「stub 作品无完整载荷」）；请求 `tombstone` 等返回 `404 NOT_FOUND` 时展示温和空态`当前作品无失效存根 JSON`。
    - 动作行：`树形 / 原文` 视图切换、`展开全部 / 收起至 2 层`、`复制 JSON`、`下载 JSON`（前端用已加载响应生成 `Blob`，文件名 `<aweme_id>_raw_<variant>.json`）。
  - 底部微提示：`raw_initial.json 只写一次永不覆写；失效存根不会覆盖有效 raw_latest.json。`
  - **安全与大文档性能约束**：`JsonTreeView.tsx` 必须纯 React 节点递归渲染键名与基本类型（使用令牌色区分 key/string/number/boolean/null），**严禁 `dangerouslySetInnerHTML`**；默认展开深度 `2` 层，超过 `20` 项的数组分段折叠；序列化体积 `> 512 KB` 时默认回落为纯文本 `<pre><code>`，避免主线程卡顿。

---

### 3.3 自定义收藏夹视图（`/collections`）

#### 数据来源 API
- `GET /api/v1/collections`：获取收藏夹列表、状态、本地归档数、失效数、上游 `reported_item_count`、最近同步时间（`collection:<remote_id>`）与最多 4 张代表封面缩略图 URL。
- `POST /api/v1/jobs/trigger`（`{ account_id, scope: "collections", mode, collection_id: null }`）：页面右上角 `同步收藏夹` 操作。

#### 布局与筛选
- 页头：`自定义收藏夹` 标题 + 总数胶囊（若存在 `removed_from_source` 夹，附淡灰副标`含 {n} 个只读快照`）。
- 工具行：状态分段（`全部` / `源站存在` / `已移除快照`）+ 本地名称过滤框 + 右侧 `同步收藏夹` 菜单按钮（`增量同步` / `深度对账`；账号非 `active` 或列表任务运行中禁用）。
- 响应式卡片网格：`grid-template-columns: repeat(auto-fill, minmax(228px, 1fr))`，`gap: 16px`（`1260×820` 展开侧边栏下精确 **4 列**，与首页节奏一致）。

#### 四宫格卡片结构（`CollectionCard.tsx`）
- **封面拼贴区（`aspect-square rounded-[var(--radius-lg)] overflow-hidden border border-border-subtle bg-media-placeholder relative`）**：
  - **4 张缩略图**：`2×2` 等分网格，`gap: 2px`（缝隙色 `--bg-surface`）。
  - **2–3 张缩略图**：按序填入左上、右上、左下，空缺格填平滑 `--bg-surface-subtle`（不展示破图或杂乱图标）。
  - **1 张缩略图**：单图 `object-cover` 铺满，避免 3 格大片留白。
  - **0 张缩略图**：居中 `Folder` / `Film` 淡色图标。
  - **状态角标**：
    - `state === 'removed_from_source'`：拼贴轻度降饱和（`saturate-[0.7]`），左上角磨砂徽标 `[Archive] 只读快照`。
    - 夹内失效作品数 `> 0`：右上角暖琥珀金磨砂胶囊 `[ShieldCheck] {unavailable_count}`（Tooltip：`夹内 {n} 个作品已在源站失效，本地副本仍完整保留`）。
- **底部信息区（`mt-2.5 space-y-1.5`）**：
  - 名称：`text-[14px] font-medium text-ink truncate`（`title` 全称）。
  - 数量对比行（`text-[12px] tabular-nums flex items-center justify-between text-ink-secondary`）：
    - 左：`已归档 {archived_count}`
    - 右：`上游 {reported_item_count ?? '—'}`（若两者不等，`title` 温和解释可能原因：历史回填未完成、上游统计含不可见条目，或本地保留了源站已移除作品）。
  - `2px` 极细覆盖率条（仅 `reported_item_count > 0` 显示，比例 `Math.min(1, archived_count / reported_item_count)`；达到 `100%` 且 `present` 用 `--ok-dot`，其余用 `--neutral-dot`）。
  - 底行（`text-[11.5px] text-ink-tertiary tabular-nums`）：`present` 显示`同步于 {last_sync_at}`（缺省`尚未同步`）；`removed_from_source` 显示`源夹于 {removed_at} 移除`。
- **交互**：整卡点击跳转 `/collections/{collection.id}`。
- **空 / 加载 / 错误态**：匹配 `4` 列 `aspect-square` 骨架；空态区分「尚未同步收藏夹（附立即同步按钮）」与「当前筛选无结果」；错误态支持重试。

---

### 3.4 单链 / 分享口令快速归档弹窗（`QuickIngestModal.tsx`）

#### 唤起与形态
- 入口：顶栏主按钮 **`+ 单链归档`** 或非输入态全局单键 **`N`**。
- 形态：居中紧凑对话框（`w-[min(540px,calc(100vw-32px))]`，桌面距顶部约 `16vh`，`rounded-[var(--radius-xl)] bg-surface-elevated border border-border-default shadow-lg`）。

#### 交互与状态流（`POST /api/v1/works/ingest`）
1. **账号前置提示**：
   - 若账号为 `unconfigured` / `session_expired` / `verification_required` / `error`：表单顶部展示对应语义提示条、禁用提交按钮，并提供`前往账号设置`直达链接。
   - 若账号正常但当前有列表同步任务在运行：展示柔和信息提示（**不禁用提交**）：`当前有列表同步正在运行；单链任务将自动排入该账号串行队列，不会中断同步。`
2. **输入区**：
   - 自动聚焦 `<textarea rows={3}>`，占位符示例：`直接粘贴整段抖音分享口令或作品链接，例如 https://v.douyin.com/xxxxxxxx/`。
   - 辅助操作：右上方轻量`粘贴剪贴板`按钮（仅用户主动点击后调用 `navigator.clipboard.readText()`，权限拒绝时静默提示手动粘贴）。
   - 非权威前端预览识别：检测到文本内含 `douyin.com` / `iesdouyin.com` URL 片段时，下方显一行青绿微提示`已检测到候选抖音链接，提交后由服务端安全展开并校验 aweme_id`（**禁止**前端直接请求该 URL）。
   - 底部说明：`支持 /video/、/note/、/slides/、share/ 与 modal_id 链接；支持 ⌘/Ctrl + Enter 提交。`
3. **提交与响应态**（请求体 `{ account_id, input_text }`）：
   - **解析中**：按钮切换加载态`正在安全展开链接…`（单跳超时 `connect=5s, read=10s`，保持输入框只读但不关闭弹窗）。
   - **`200 OK` · `status === "already_archived"`**（幂等命中）：青绿反馈卡——标题`作品已在本地完整归档`、等宽 `aweme_id`、副文`已自动去重，未重复请求上游接口。`、按钮 **`查看作品详情`**（跳转 `/?work={work_id}` 并关闭）+ `继续归档`。
   - **`200 OK` · `status === "relation_added"`**（补建关系）：青绿反馈卡——标题`已补充「手动入库」来源记录`、等宽 `aweme_id`、副文`该作品本地文件已存在，无需重复下载。`、按钮 **`查看作品详情`** + `继续归档`。
   - **`202 Accepted`（新入队或复用现有 `pending`/`downloading` 任务）**：切换/展开内联实时进度追踪卡，关联全局 SSE（`job.updated`、`download.updated`、`download.progress`、`work.archived`）：
     - 4 步紧凑进度指示：`已入队` → `抓取元数据` → `下载媒体`（实时进度条 + 字节/速率）→ `归档完成`。
     - 随时可点 `后台继续`（关闭弹窗，由顶栏同步胶囊接管进度）或 `前往任务台`（`/jobs`）；完成后主按钮切换 **`查看作品详情`**。
     - 若任务中途转为 `paused_auth` / `paused_verification` / `failed` / `partial_succeeded`，在卡片内直接给出原因与跳转动作。
4. **安全错误映射（不清空输入框，方便修改）**：

| 错误码 | 提示文案 | 附加动作 |
|---|---|---|
| `INVALID_URL` | 未在输入内容中识别到有效的抖音作品链接，请粘贴完整分享口令或官方链接。 | 聚焦输入框 |
| `SSRF_BLOCKED` | 出于安全防护，该链接或其跳转目标不在允许的抖音公网域名范围内，已被服务端拦截。 | — |
| `ACCOUNT_UNCONFIGURED` | 尚未配置抖音账号凭据，请先导入 Cookie。 | `前往配置` |
| `ACCOUNT_SESSION_EXPIRED` | 当前账号登录态已过期，请更新 Cookie 后重试。 | `更新 Cookie` |
| `ACCOUNT_VERIFICATION_REQUIRED` | 账号已因安全验证熔断暂停，请人工完成验证并恢复后再提交。 | `前往处理` |
| `UPSTREAM_RATE_LIMITED` | 上游接口触发限流，请稍后再试。 | — |
| `DISK_SPACE_LOW` | 磁盘可用空间低于安全预留阈值，已拒绝入队。 | `查看存储设置` |
| 其他 | 纯文本展示服务端脱敏 `error.message` + 淡灰等宽 `error.code`。 | — |

5. **当次会话提交记录**：弹窗底部可选折叠展示当前标签页最近 3 条提交结果（仅存内存，刷新或登出即清空），便于连续粘贴多条口令。

---

### 3.5 同步与下载控制台（`/jobs`）

#### 页面网格布局
- **上半区（`lg:grid-cols-12 gap-4`；`< 1024px` 纵向堆叠）**：
  - 左 `5` 列（`1260px` 净宽下约 `406px`）：**手动触发同步卡片**（`TriggerSyncCard.tsx`）。
  - 右 `7` 列（约 `570px`）：**下载队列面板**（`DownloadQueuePanel.tsx`）。
- **中段全宽**：**历史同步任务表**（`JobsHistoryTable.tsx`）。
- **下段全宽**：**系统事件与告警流**（`EventsFeedPanel.tsx`）。

#### 面板 A：手动触发同步（`POST /api/v1/jobs/trigger`）
- **同步范围（`scope`）**：下拉选择
  - `全部已启用维度`（`all`）
  - `点赞作品`（`like`）
  - `默认收藏`（`bookmark`）
  - `自定义收藏夹`（`collections`）
  - `单个自定义收藏夹`（`single_collection`）
- **目标收藏夹（`collection_id`）**：仅 `scope === 'single_collection'` 时展开并设为必填（来自 `GET /api/v1/collections`；`removed_from_source` 夹标为禁用`源站已移除`）。其余 `scope` 提交时**严格传 `collection_id: null`**。
- **同步模式（`mode`，双选说明卡片，防止误触深扫）**：
  - `增量同步（推荐）`（`incremental`）：「从列表头部拉取新内容，连续命中已归档阈值后早停；首次回填未完成时自动续传。**不会**将未扫到的作品标为失效。」
  - `深度对账（低频）`（`deep`）：「不受单轮页数预算限制，全量遍历所选维度；完整抵达末尾后才标记已移出源列表的关系（**绝不删除本地文件**）。请求量较高，建议低频使用。」
- 选择 `deep` 后，点击主按钮前出现一行轻量化内联确认提示`确认执行深度对账？该模式请求页数较多，中途取消不会触发对账。`
- **提交护栏与并发冲突**：
  - 账号非 `active` 时禁用主按钮并提示原因。
  - 若当前已有列表同步任务（`all | like | bookmark | collections | single_collection`）处于 `queued` / `running`，主按钮显示`列表同步进行中`并禁用，附说明`同一账号串行执行，避免并发触发风控`。
  - 竞态命中 `409 CONFLICT_JOB_RUNNING` 时弹出信息 Toast 并立即刷新 `GET /api/v1/jobs`。
- **次级按钮**：`重试全部失败资产`（`POST /api/v1/downloads/retry-failed`，传 `{ account_id }`；以 `retry_downloads` + `mode: 'single'` 排队，**允许在列表同步期间提交**）。
- **底部折叠条：`各维度回填与对账游标`**（数据复用 `GET /api/v1/accounts` 的 `sync_cursors` 摘要）：展示 `like` / `bookmark` / `collections` 的 `backfill_completed`（`已完成` / `回填中`）、`last_incremental_at` 与 `last_deep_sync_at`。

#### 面板 B：下载队列（`GET /api/v1/downloads` + SSE）
- 顶部紧凑筛选 Tab：`活跃中`（`queued` + `running`，默认）/ `失败与过期`（`failed` + `url_expired`）/ `已完成`（`succeeded`）/ `已取消`（`canceled`）/ `全部`；右侧放 `重试全部失败` 小按钮。
- 默认 `page_size=20`，面板内设舒适最大高度（桌面 `max-h-[420px] overflow-y-auto`）+ 底部紧凑翻页器。
- **行结构**：
  - 顶行：资产角色标签（`主视频` / `图 #002` / `实况 #002` / `BGM` / `封面` / `缩略图` / `头像`）+ 所属作品链接（点击打开作品详情；若接口未内联 `aweme_id`/文案则回退显示 `作品 #{work_id}`）+ 右侧状态胶囊 + 重试次数（`第 {attempt_count}/{max_attempts} 次`，`tabular-nums`）。
  - `running` 行：薄进度条（`h-1.5 rounded-full bg-surface-subtle`，内部 `bg-progress-dot` 以 `scaleX` 平滑更新；`bytes_total` 缺失时显示微妙循环条纹）+ 底行 `34.2 MB / 84.6 MB · 40%` 与右侧前端计算的 EWMA 瞬时速率（`5.8 MB/s`，按 `≥ 500ms` 滑动窗口平滑）。
  - `failed` / `url_expired` 行：展示单行可展开脱敏 `last_error`（`url_expired` 提示`CDN 签名链接已过期，重试时将按作品去重刷新一次详情`）、可选 `next_retry_at`，以及右侧 `重试` 按钮（调用 `POST /api/v1/works/{work_id}/retry`，Tooltip 明确说明「重试该作品全部待处理/失败资产」）。
- **无损终态刷新策略**：
  - `download.progress` 仅更新内存中 `running` 行的字节与速率，绝不改写终态状态。
  - `download.updated` 绕过节流到达时，立即切换行状态并清理对应速率缓存；同时防抖 `400ms` 回拉 `stats`（若列表中不存在该新增任务则同步刷新当前 `downloads` 分页）。

#### 面板 C：历史同步任务表（`GET /api/v1/jobs`，默认 `page_size=20`）
- 顶部筛选：`状态` 下拉（8 个 `sync_jobs.status` 枚举）+ `范围` 下拉（7 个 `sync_jobs.scope` 枚举）+ 手动刷新图标按钮。
- 表格列（外层 `overflow-x-auto`，数值列全部 `text-right tabular-nums`）：
  - `任务`：`#{id}` 等宽 + `scope` 中文名 + 关联目标跳转（`single_collection` 跳 `/collections/{target_ref}`；`manual_url` 展示等宽 `aweme_id` 跳转检索/详情）。
  - `模式 / 触发`：`增量` / `深扫` / `单次` 微标 + 弱化副词 `定时` / `手动` / `启动恢复`。
  - `状态`：语义徽标；`running` 下方附一行截断 `current_stage`；若存在 `error_code`（含 `STARTUP_RECOVERY`、`USER_CANCELED`、`CURSOR_LOOP_DETECTED`、`ANOMALOUS_EMPTY_DEEP_SYNC`、`DISK_SPACE_LOW`）显示微标提示可展开。
  - `页数`：`pages_fetched`。
  - `发现 / 新增 / 更新`：`{seen} / +{created} / {updated}`。
  - `新失效`：`works_disappeared`（`> 0` 时 `--preserved-text` 加粗）。
  - `下载`：`{assets_downloaded}`（`assets_failed > 0` 时追加红色 `/ {assets_failed} 失败`）。
  - `时间 / 耗时`：开始时间 + 持续时长（`running` 态每秒本地递增显示）。
  - `操作`：仅 `queued` / `running` 显示 `取消` 按钮（`POST /api/v1/jobs/{job_id}/cancel`；`deep` 模式行内二次确认，说明「等待当前原子落盘后协作停止，且本次深扫不会执行失效对账」；终态幂等返回 `200`）；任意行可点击展开，按需请求 `GET /api/v1/jobs/{job_id}` 展示完整脱敏 `error_code` 与 `error_message`。

#### 面板 D：系统事件与告警流（`GET /api/v1/events`，默认 `page_size=50`）
- 工具栏：`级别`（全部 / `info` / `warning` / `error`）、`分类`（全部 / `auth` / `verification` / `sync` / `download` / `availability` / `system`）、`仅看未读` 开关（`unacknowledged_only`）、右侧 `全部已读` 按钮（`POST /api/v1/events/ack-all`，未读数为 `0` 时禁用）。
- 列表行：未读行左侧带 `3px` 级别色竖条并叠极淡背景洗色；展示分类徽标、等宽 `code`、纯文本 `message`、时间、关联跳转胶囊（`任务 #{job_id}` / `查看作品`）、可选展开 `detail_json`（纯文本等宽 `<pre>`），以及右侧 `标为已读`（`POST /api/v1/events/{event_id}/ack`）或淡灰`已读`。
- 收到 SSE `event.created` 时若符合当前筛选立即插至顶部，并更新侧边栏未读计数。

---

### 3.6 账号与设置页（`/settings`）与登录页（`/login`）

#### `/settings` 整体结构
单列最大宽度为 `1060px`，顶部为吸顶的 `settings-nav glass-pill` 锚点条，依次是「账号管理」、「告警推送」、「存储与迁移」、「同步与下载」，以及 `password` 模式下的「访问安全」。各表单卡片独立追踪修改并提交。

#### 区块 1：账号健康卡片（`#account`）
- **API**：`GET /api/v1/accounts`、`POST /api/v1/accounts`、`PATCH /api/v1/accounts/{id}`、`POST /api/v1/accounts/{id}/check-session`、`POST /api/v1/accounts/{id}/pause`、`POST /api/v1/accounts/{id}/resume`。
- **MVP 单账号空初始化**：若 `GET /api/v1/accounts` 返回空数组，展示简洁初始卡片——说明创建默认账号并导入 Cookie 即可启用，点击`开始导入 Cookie`时自动先调用 `POST /api/v1/accounts`（`label: "主账号"`, `adapter_name: "f2"`）再打开导入抽屉。
- **健康摘要区**：
  - 顶行：可编辑展示名 `label`（行内编辑或归入下方同步策略保存）+ 只读适配器徽标 `adapter: f2` + 醒目 `auth_status` 胶囊（覆盖全部 6 个枚举值）。
  - 身份网格（`grid-cols-2 sm:grid-cols-4 gap-3 text-[12px]`）：`昵称`、`sec_uid`（等宽截断 + 复制）、`凭据指纹`（`fingerprint_sha256_8` + `共 {cookie_count} 项`）、`最近探测`（`last_health_check_at` 与 `credentials_updated_at` Tooltip）。
  - 若 `cooldown_until > now`：琥珀微条提示`当前处于限流退避期，将在 {time} 后恢复自动调度`。
  - 若 `auth_status_reason` 非空：按状态语义底色展示脱敏诊断说明（遇到解密 `InvalidTag` 错误文案时补充运维提示「请重新导入 Cookie，或检查 `DY_VAULT_SECRET_KEY` / `/data/secret.key` 是否变动」）。
- **关键 Cookie 键完整度点阵（`CookieKeysMatrix.tsx`）**：
  - 基于 `credentials_meta.present_keys` 与 `credentials_meta.missing_recommended_keys` 渲染紧凑等宽芯片网格（如 `sessionid`、`sessionid_ss`、`ttwid`、`uifid`、`msToken`），**永不展示任何键的值**。
  - 已存在：`ok-dot` 绿点 + 正常细框 + 键名。
  - 缺失推荐键：`warn-dot` 琥珀点 + `--warn-bg` + `--warn-border` + 键名 + `缺失`。
  - 底部微注：若存在缺失推荐键，温和说明「缺失部分推荐字段可能导致探测失败或无法读取私密收藏」。
- **操作按钮行**：
  - `导入 / 更新 Cookie`（在 `unconfigured` / `session_expired` / `verification_required` / `error` 时升为主按钮样式，其余为次级强调按钮）。
  - `探测登录态`（调用 `check-session`；成功后前端启动 **`10s` 冷却倒计时** `探测登录态 (9s)`，对齐后端节流约束；若账号处于 `paused_manual` 且探测通过，明确弹出信息 Toast：「登录态有效；账号仍保持手动暂停，需点击「验证并恢复」才会重新参与定时同步。」）。
  - `暂停同步`（`active` 态显示，调用 `pause`；Tooltip 注明「仅置为 `paused_manual`，不改动定时同步开关偏好」）。
  - `验证并恢复`（`paused_manual` / `session_expired` / `verification_required` / `error` 且已导入凭据时显示，调用 `resume`；Tooltip 注明「先探测会话有效性，通过后置为 `active` 并清除冷却时间」）。
- **折叠子面板：`高级选项 · 手工兜底 sec_uid`**：
  - 文本输入框 + `保存 sec_uid` 按钮（`PATCH /api/v1/accounts/{id}`），帮助文：「点赞列表抓取需要 `sec_uid`；通常在会话探测时自动回填，仅当自动获取失败时手工填写。」命中 `409 CONFLICT_ACCOUNT_DUPLICATE` 时行内标红提示。

#### Cookie 导入抽屉（`CookieImportDrawer.tsx`）
- **形态**：右侧滑出抽屉（`w-[min(560px,100vw)]`，`PUT /api/v1/accounts/{id}/credentials`）。
- **隐私安全声明条**（`ok` 轻底 + `Lock` 图标）：`Cookie 将在服务端使用 AES-256-GCM 加密落库；保存后永不回显明文、永不写入浏览器本地存储，也不会出现在日志或错误详情中。请求体上限 512 KB。`
- **格式选择（`format`）**：`自动识别 (auto)`（默认）/ `Cookie Header (header)` / `Cookie-Editor JSON (cookie_editor_json)` / `Playwright storageState JSON (storage_state_json)` / `Netscape cookies.txt (netscape_txt)`。
- **拖拽上传 + 粘贴输入**：
  - 顶部虚线文件拖放区（支持 `.txt` / `.json` 拖拽或点击选择；客户端先以 UTF-8 字节数校验 **`≤ 524,288 bytes (512 KB)`**，超限立即阻断并提示）。
  - 多行等宽文本域（`rows={7} spellCheck={false} autoComplete="off" autoCorrect="off" autoCapitalize="off"`），提供`清空`按钮；`format === 'auto'` 时可在底部显示轻量纯前端格式猜测（如`疑似 JSON 数组` / `疑似 Netscape 表格` / `疑似 Header 字符串`）。
  - **严格内存清理**：提交成功、关闭抽屉或组件卸载时，立即将凭据 `state` 置空 `""`。
- **可选折叠项**：`User-Agent`（建议与导出 Cookie 的浏览器一致）与手工兜底 `sec_uid`。
- **`verify_now` 开关**（默认 **`true`**）：
  - 开启：`保存后立即联网探测登录态（推荐），通过即设为 active`。
  - 关闭：`仅加密保存并暂置为 paused_manual（待验证），稍后手动探测或恢复`。
- **解析与提交错误反馈**：仅纯文本展示服务端返回的脱敏消息、格式类别与行号（`error.details`），**严禁**回显用户粘贴的原始 Cookie 片段。
- **可折叠帮助**：`如何导出本机登录后的 Cookie`（仅简要说明个人浏览器导出 Cookie-Editor JSON / Netscape / Request Header 的通用方式，严禁包含任何绕过风控/验证引导）。

#### 区块 2：定时同步策略表单（`#sync`，`PATCH /api/v1/accounts/{id}`）
- `启用定时同步`（`sync_enabled` Switch）：若账号当前非 `active`，旁注「此开关仅记录偏好；当前账号处于 `{状态}`，需恢复 `active` 后定时任务才会生效」。
- `同步维度`（`sync_scopes` 复选组）：`点赞作品 (like)`、`默认收藏 (bookmark)`、`自定义收藏夹 (collections)`（全部取消时显示温和提示`未勾选任何维度时，全量同步将不会抓取新作品`）。
- 数值配置（双列网格，全部标注 **「低风控推荐值」**）：
  - `增量轮询周期`（`poll_interval_minutes`）：单位`分钟`，校验 `≥ 15`，推荐 **`120`**；当用户填写 `15–29` 时下方显示琥珀温和提示`轮询过于频繁可能提高风控验证概率，建议 ≥ 60 分钟`（不阻止保存）。
  - `深度对账周期`（`deep_sync_interval_days`）：单位`天`，校验 `≥ 1`，推荐 **`7`**；说明「完整扫描并标记已移出源列表的关系」。
- 底部操作行：`还原更改` + `保存同步策略`（无脏改时禁用）。

#### 存储与迁移（`#storage`）

- **状态与容量**：导航圆点标记进行中的操作、存储异常和未完成的迁移或清理。分区分别展示可移动媒体库和固定的 `/data` 卷，显示容器内路径、文件系统、容量和归档统计。媒体库容量条标注由 `min_free_disk_mb` 设置的预留阈值。掉盘或只读时提供重新检测和 Docker 挂载排查。
- **更换存储位置**：可选挂载点或输入容器内绝对路径，检测目录、读写权限、容量、已有归档和文件系统。更改路径或模式后需重新检测。迁移默认开启读回校验并保留源目录。只读源盘可抢救迁移并保留源文件。仅切换按后端抽样结果提示播放风险。活跃任务结束后才能提交，上传暂存批次可在确认后放弃。
- **进度与结果**：迁移通过 SSE 展示阶段、字节、作品和文件计数，切换阶段禁用取消。终态明确标出媒体库使用的路径，可预填目标重新检测并重试。失败明细支持分页和复制路径。迁移记录按每页 10 条延迟加载。
- **清理与恢复**：确认切换并校验新旧副本后才能清理旧文件。清理可安全停止，剩余副本可稍后再处理。收起结果或备份提示时，浏览器仅保存对应记录的显示偏好。外部存储可恢复部署环境配置的默认路径。

接口见 [API.md](./API.md#5-外接存储管理)。

#### 区块 3：全局下载与限速设置表单（`#download-settings`，`GET` / `PATCH /api/v1/settings`）
分组排布，键名与默认值对齐 [DATA_MODEL.md](./DATA_MODEL.md) §2.9：
1. **采集节拍与分页预算**
   - `最小请求延迟`（`request_delay_min_sec`，校验 `≥ 1.0`，推荐 `2.5` 秒）与 `最大请求延迟`（`request_delay_max_sec`，校验 `≥ 最小请求延迟`，推荐 `5.5` 秒）。
   - `定时巡检抖动`（`jitter_minutes`，`≥ 0`，推荐 `15` 分钟，说明实际触发在基准间隔 `±N` 分钟内随机偏移）。
   - `增量早停阈值`（`incremental_stop_threshold`，`≥ 1`，推荐 `20` 条连续已归档且 `present` 作品）。
   - `单轮回填页数预算`（`backfill_max_pages_per_run`，`≥ 1`，推荐 `30` 页；注：**仅作用于 `incremental` 模式**）。
   - `深扫安全页数上限`（`deep_max_pages_safety_limit`，`≥ 1`，推荐 `2000` 页；防游标死循环保护）。
2. **下载并发与磁盘保护**
   - `最大下载并发`（`download_concurrency`）：采用 `1` / `2（推荐）` / `3` / `4` 四段式选择器（严格限制 `1..4`）。
   - `单视频体积上限`（`max_video_size_mb`，推荐 `2048` MB）。
   - `其他单资产体积上限`（`max_other_asset_size_mb`，推荐 `100` MB，覆盖图片/音频/封面/头像）。
   - `最低预留磁盘空间`（`min_free_disk_mb`，推荐 `1024` MB）。表单同时展示当前媒体库路径与 `/data` 的可用空间。
3. **附加归档资产**
   - `download_author_avatar`（默认开）：`保存作者头像快照` — 单作品目录自包含，失败不阻塞归档晋升为 `archived`。
   - `download_video_audio_track`（默认关）：`为视频额外提取/保存独立音轨` — 说明：**图文与实况作品的 BGM 始终强制下载**，不受此开关影响。
- 底部操作行：左`填入低风控推荐值`（仅填充表单草稿，须点击保存生效）；右`还原更改` + `保存全局设置`。

#### 区块 4：访问安全与 API Key 管理（`#security`）
- **`local` 模式**：**不请求** `/api/v1/auth/api-keys`（避免触发预期 `403 FORBIDDEN`）；仅在页底展示极简只读说明卡`当前访问模式：local（免登录）`，告知如需远程暴露或签发 API Key，须配置环境变量 `DY_VAULT_AUTH_MODE=password` 与管理员口令并重启容器。
- **`password` 模式**：
  - 会话摘要条：标识 `password` 模式 + `HttpOnly; SameSite=Lax` 持久化会话说明（默认 14 天，改密即失效）+ **`退出登录`** 按钮。
  - **API Key 表**（`GET /api/v1/auth/api-keys`）：标题 + **`创建 API Key`** 按钮；列含 `名称 (name)`、`前缀 (key_prefix，如 dyv_8f3a••••)`、`创建时间`、`最近使用`（`null` 显示`尚未使用`）、`状态`（`有效` / `已吊销`）、`操作`（有效项显示 `吊销`）。
  - **创建 API Key 两阶段弹窗**（`POST /api/v1/auth/api-keys`）：
    - 阶段 1：输入必填 `name`（如 `NAS 备份脚本`），备注「调用时请置于 `Authorization: Bearer dyv_<token>` 请求头，严禁写入 URL 查询参数」。
    - 阶段 2（创建成功）：琥珀提醒条 **`此明文密钥仅展示这一次，关闭后无法再次找回，请立即复制保存。`** + 等宽完整密钥展示框 + 主按钮 **`复制密钥`** + 必勾选复选框 `我已安全保存该密钥` 后解锁 **`完成并关闭`**（未复制时禁用误点遮罩关闭）。关闭即彻底清空组件内存中的明文字符串。
  - **吊销确认弹窗**（`DELETE /api/v1/auth/api-keys/{key_id}`）：明确列出待吊销密钥的 `name` 与 `key_prefix`，提示不可撤销且使用该令牌的客户端将立即收到 `401`，按钮为 **`确认吊销`**（`danger-solid`）。

#### 登录页（`/login`，仅 `password` 模式）
- 极简居中卡片（`w-[min(380px,calc(100vw-32px))]`）置于 `--bg-canvas` 纯净底面上，右上角保留三态主题切换按钮。
- 卡片元素：`36×36` 品牌盾形几何标识、`dy-vault` 标题 + `个人抖音防失效档案库` 副标、单个管理员口令输入框（`type="password"` + 显示/隐藏眼标、`autoComplete="current-password"`、`autoFocus`）、全宽主按钮 **`登录`**、底部版本号微标（来自 `GET /api/v1/system/health`）与一行运维备注`忘记口令请更新环境变量 DY_VAULT_ADMIN_PASSWORD_HASH 并重启容器`。
- **错误提示**：
  - `401 UNAUTHORIZED`：`管理员口令错误，请重试。`（清空输入并重新聚焦）。
  - `429 AUTH_RATE_LIMITED`：琥珀提示`登录失败次数过多，请稍后再试。`
  - `403 FORBIDDEN`：`请求同源校验未通过，请确认访问地址与反代协议配置（DY_VAULT_TRUSTED_PROXIES）一致。`
- **启动探测门控**：应用挂载时先调用 `GET /api/v1/auth/me`；判定完成前仅渲染极简居中过渡态，避免未登录用户闪现空侧边栏或并发产生 `401` 噪声。

---

## 4. 前端工程与组件分层建议

### 4.1 轻量依赖建议（对齐现有 `frontend/package.json`）

当前 M0 脚手架已包含 `react@19`、`react-dom@19`、`tailwindcss@4.3.5`、`@tailwindcss/vite@4.3.5`、`vite@8.4.2`、`typescript@5.9.3`。建议**仅**增补两个轻量、协议清洁（MIT/ISC）的运行时依赖，不引入重型组件库以免干扰定制双主题视觉：
- `react-router`（或 `react-router-dom`）：声明式 SPA 路由与 `useSearchParams` 双向同步。
- `lucide-react`：统一线宽的极简矢量图标。

数据请求可直接使用 TypeScript 封装的 `fetch` + `AbortController` + 聚焦 hooks（保持依赖面最小；若实现时偏好缓存库，仅建议 `@tanstack/react-query`）。

### 4.2 推荐目录结构（`frontend/src/`）

```text
frontend/src/
├── main.tsx
├── App.tsx                             # 路由表、AuthGate 与 VaultProvider
├── index.css                           # @import "tailwindcss"; @import "./styles/tokens.css";
├── styles/
│   └── tokens.css                      # 明暗 CSS Variables、@theme inline 与 reduced-motion
├── types/
│   ├── api.ts                          # /api/v1 请求与响应强类型定义（含 page/cursor 互斥联合类型）
│   └── enums.ts                        # 全站枚举 -> 中文文案、语义 Tone 与图标映射单源真值
├── utils/
│   ├── format.ts                       # 时长/字节/速率/互动数/时间/SHA-256 截断格式化
│   └── security.ts                     # share_url 白名单域名校验、redirect 安全相对路径校验、字节长度校验
├── api/
│   ├── client.ts                       # 同源 fetch 包装、统一 ApiError 解析、全局 401 事件派发
│   ├── system.ts                       # /system/health、/system/stats
│   ├── auth.ts                         # /auth/me、login、logout、api-keys
│   ├── accounts.ts                     # /accounts/*
│   ├── works.ts                        # /works、/works/:id、/raw、/ingest、/retry、/authors
│   ├── collections.ts                  # /collections、/collections/:id
│   ├── jobs.ts                         # /jobs/*、/downloads/*
│   ├── events.ts                       # /events、/ack、/ack-all
│   └── settings.ts                     # /settings
├── state/
│   ├── VaultContext.tsx                # health/auth/primaryAccount/stats/quickIngestOpen/toasts
│   └── downloadProgressStore.ts        # 独立轻量 external store（useSyncExternalStore），隔离高频 SSE 进度刷新
├── hooks/
│   ├── useTheme.ts                     # system / light / dark 同步 <html data-theme>
│   ├── useEventStream.ts               # 单例 SSE 连接、退避重连、401/503 处理与 resync.required 分发
│   ├── useDebouncedValue.ts            # 搜索输入防抖（280ms）
│   ├── useMediaCodecSupport.ts         # HEVC canPlayType 探测辅助
│   └── useKeyboardShortcuts.ts         # 全局非输入态快捷键分发（/、N、[、Esc）
├── components/
│   ├── layout/                         # AppShell、Sidebar、TopBar、GlobalBanners、MobileNav
│   ├── ui/                             # Badge、Button、Modal、Drawer、Pagination、Skeleton、EmptyState、ToastContainer
│   ├── works/                          # StatsStrip、WorkFilterBar、AuthorCombobox、WorkGrid、WorkCard、
│   │                                   # WorkDetailModal、VideoPlayerStage、AlbumCarouselStage、BgmAudioBar、
│   │                                   # WorkOverviewTab、WorkTechTab、WorkRawJsonTab、JsonTreeView
│   ├── collections/                    # CollectionCard、CollectionCoverMosaic
│   ├── ingest/                         # QuickIngestModal
│   ├── jobs/                           # TriggerSyncCard、DownloadQueuePanel、JobsHistoryTable、EventsFeedPanel
│   └── settings/                       # AccountHealthCard、CookieKeysMatrix、CookieImportDrawer、
│                                       # SyncPolicyForm、GlobalSettingsForm、ApiKeysSection、CreateApiKeyModal
└── pages/
    ├── LibraryPage.tsx
    ├── WorkDirectPage.tsx              # /works/:workId 复用 WorkDetailModal 内容体
    ├── CollectionsPage.tsx
    ├── CollectionDetailPage.tsx
    ├── JobsPage.tsx
    ├── SettingsPage.tsx
    ├── LoginPage.tsx
    └── NotFoundPage.tsx
```

> **`page` 与 `cursor` 编译期互斥示例**（`types/api.ts`）：
> ```ts
> type PaginationParam =
>   | { page?: number; cursor?: never }
>   | { cursor: string; page?: never };
> ```

### 4.3 SSE 断线重连与 `resync.required` 联动策略（`useEventStream.ts`）

后端单进程限制全局 SSE 并发连接上限（默认 `20`，超限返回 `503`），因此**每个浏览器标签页严格只维护 1 条长连接**（挂在 `VaultProvider` 内，仅在 `auth_mode === "local" || authenticated === true` 时建立；登出或 `401` 立即关闭）。

- **连接与退避方案**：
  - 使用 `fetch('/api/v1/events/stream', { credentials: 'same-origin', headers: lastEventId ? { 'Last-Event-ID': lastEventId } : {}, signal })` 配合轻量流式行解析器（相比原生 `EventSource`，可直接区分 HTTP **`401`** 与 **`503`** 状态码，并在自定义指数退避重连时显式保留 `<boot_id>:<seq>` `Last-Event-ID` 请求头）。
  - 忽略 `: ping` 心跳注释；若超过 `55s`（约 2.75 倍 `20s` 心跳周期）未收到任何字节，视为僵尸连接主动 `abort()` 并触发重连。
  - 重连退避：指数退避 + ±20% 随机抖动（`1s → 2s → 4s → 8s → 16s → 上限 30s`），连接成功收到首个响应头后重置计数；HTTP `401` 不重试，立即派发登出/跳 `/login`；HTTP `503` 直接切入 `15s–30s` 退避并在页面可见（`!document.hidden`）时降级低频快照轮询（`15s`）。
  - 连接中断 `> 5s` 后顶栏才显示 `实时连接重连中…`，避免容器瞬间热重载闪烁告警。
- **7 类服务端事件分发规则**：

| SSE 事件 | 缓冲/节流语义 | 前端消费动作 |
|---|---|---|
| `job.updated` | 状态事件（入 500 条环形缓冲） | 更新活跃/历史同步任务与顶栏同步胶囊；若进入终态，防抖 `400ms` 刷新 `stats` 与 `accounts`（含 `sync_cursors`） |
| `download.updated` | **无损状态跃迁**（绕过节流） | 立即更新 `download_tasks` 状态并清理 `downloadProgressStore` 中该资产实时条目与速率窗口；防抖 `400ms` 刷新 `stats`，若当前正打开对应 `work_id` 详情则同步刷新 |
| `download.progress` | 仅 `running` 中间字节，≤ ~2 次/秒，不入缓冲 | 仅写入独立 `downloadProgressStore`（经 `useSyncExternalStore` 订阅到单行进度条/卡片底线/弹窗进度条），**禁止**触发 `AppShell` 或整个 `WorkGrid` 重渲染 |
| `work.archived` | 状态事件 | 防抖刷新 `stats`；命中 `QuickIngestModal` 正在追踪的 `work_id`/`aweme_id` 时切换完成态；命中当前打开的 `WorkDetailModal` 时刷新详情；位于 `/` 首屏顶部时轻刷新，否则展示「有 N 条新归档作品 · 点击刷新」胶囊 |
| `account.status_changed` | 状态事件 | 立即回拉 `GET /api/v1/accounts`，实时联动全局置顶熔断 Banner、侧边栏状态圆点与 `/settings` 健康卡片 |
| `event.created` | 状态事件 | 未读计数 `+1`；若 `/jobs` 已挂载且命中筛选则插入事件流顶部；仅对 `warning` / `error` 级别弹出克制 Toast（`info` 不打扰） |
| `resync.required` | `boot_id` 变更或游标滑出 `500` 条缓冲窗口 | 清空 `lastEventId`（或采纳新基线）与 `downloadProgressStore`，递增 `resyncSeq`；触发防抖 `300ms` 全量回拉：`auth/me`、`system/stats`、`accounts` 以及当前挂载路由的列表/详情快照 |

### 4.4 安全渲染与隐私铁律（M4 编码与 Review 必查）

1. **零 XSS 注入面**：严禁使用 `dangerouslySetInnerHTML`、`innerHTML` 或基于 HTML 字符串拼接的 JSON 高亮器；作品文案、话题、作者昵称/简介、音乐名、收藏夹名、原始 JSON、脱敏错误消息与 `detail_json` 一律作为 React 纯文本节点渲染。
2. **凭据零持久化**：抖音 Cookie 粘贴内容与读取的文件文本、管理员登录口令、新创建 API Key 的一次性明文，**仅限**存在于当前表单/弹窗组件 React `useState` 内存中，提交成功与组件卸载时立即清零 `""`；严禁存入 `localStorage`、`sessionStorage`、`IndexedDB`、URL、`console.*` 或 Toast。`localStorage` 仅存 `dy_vault_theme`、`dy_vault_sidebar_collapsed`、`dy_vault_page_size`。
3. **URL 零令牌**：所有 REST、SSE（`/api/v1/events/stream`）、媒体流（`/api/v1/media/{asset_id}`）与下载链接**严禁**携带 Token / Cookie Query 参数。
4. **保留同源 CSRF 请求头**：`fetch` 固定 `credentials: 'same-origin'`，**切勿**在 `index.html` 添加 `<meta name="referrer" content="no-referrer">` 或在写请求传 `referrerPolicy: 'no-referrer'`，以免触发后端 `Origin` / `Referer` 同时缺失的 `403 FORBIDDEN` fail-closed 拦截。
5. **外部链接白名单守卫**：渲染 `share_url` / `source_input_url` 为超链接前，必须经 `new URL()` 校验 `protocol === 'https:'` 且 `hostname` 等于或为 `douyin.com` / `iesdouyin.com` 子域，并固定附加 `target="_blank" rel="noopener noreferrer"`；不符合条件一律退化为不可点击纯文本。
6. **防开放重定向**：`/login?redirect=...` 仅接受以单个 `/` 开头、非 `//`、不含反斜杠 `\` 且不指向 `/login` 的站内相对路径，非法值统一回退 `/`。
7. **安全媒体标签**：仅使用 `<img>`、`<video>`、`<audio>` 与附件下载 `<a>` 消费 `/api/v1/media/*`，禁用 `<iframe>` / `<object>` 内嵌。

### 4.5 实现前需与 M3 OpenAPI 核对的字段约定

[API.md](./API.md) 当前以契约概要定义各端点语义；M4 编码启动前请直接对照 M3 生成的 Pydantic Schema / `/api/openapi.json` 锁定以下具体键名（本规范不臆造硬编码别名）：
- `GET /api/v1/auth/me`：非回环无鉴权提示的布尔字段名（如 `insecure_non_loopback` / `non_loopback_warning`）。
- `GET /api/v1/system/stats`：各项计数字段、按类型分布结构、已占磁盘字节与最近同步时间字段名。
- `GET /api/v1/works`：封面缩略图/原图引用的字段形式（直接 `cover_thumb_url` 还是 `cover_thumb_asset_id` 拼接 `/api/v1/media/{id}`）。
- `GET /api/v1/works/{work_id}`：是否额外暴露 `has_raw_tombstone`（若未暴露，`tombstone` Tab 按钮保持可点并优雅处理 `404 NOT_FOUND`）。
- `GET /api/v1/downloads`：运行中/历史行是否联表附带 `aweme_id`、`work_desc`、`asset_role`、`sort_order`（缺失时 UI 降级展示 `作品 #{work_id}` 与 `资产 #{asset_id}`）。
- `POST /api/v1/events/ack-all`：[API.md](./API.md) §2.7 标注为可选端点；若后端已提供则展示「全部已读」，若未提供则隐藏该按钮。
- `POST /api/v1/works/{work_id}/retry`：为**作品级**重试契约（重试该作品全部 `pending`/`failed` 资产），前端不构造未定义的单资产重试 URL，并在按钮文案与 Tooltip 中如实说明。

---

## 5. README 截图采集与视觉走查基线

为配合 [AGENTS.md](../AGENTS.md) §5 的 `README.md` 展示要求，M4 走查与 M5 截图采集遵循以下预设状态：

- **视口与缩放**：桌面固定 `1260×820`、`deviceScaleFactor: 1.5`，通过 `127.0.0.1:8080` 访问（无非回环告警条），账号处于 `active` 且无未解除熔断 Banner，版本号显示真实值（如 `v0.1.0`）。
- **明暗双 Hero 截图**（`docs/screenshots/hero-dark.png` & `docs/screenshots/hero-light.png`）：
  - 同一份脱敏示例数据、完全一致的展开侧边栏与第 1 页网格滚动位置（仅切换 `data-theme="dark"` / `"light"`）。
  - 首屏前 4–8 张脱敏示例作品建议涵盖：普通竖屏高清视频（无冗余角标）、**1–2 张 `已失效·已留存` 琥珀金盾牌作品**、**1 张 `HEVC` 编码视频**、**1 组 `图文` 或 `实况` 作品**、**1 张 16:9 横屏视频**（验证模糊暗化衬底 + `object-contain` 效果）。
- **2×2 界面预览推荐组合**（统一主题）：
  1. `detail-player.png`：作品详情 Lightbox（展示 `已失效·已留存` 保护说明卡片、作者/文案/互动快照或 `原始 JSON` 视图）。
  2. `collections.png`：自定义收藏夹四宫格页（含 1 个 `只读快照` 已移除夹与 1 个带琥珀金失效计数的夹）。
  3. `jobs-console.png`：同步与下载控制台（含活跃下载进度条、历史同步表与结构化事件流）。
  4. `settings-account.png`：账号与设置页（仅脱敏指纹 `ab12cd34`、绿色/琥珀色 Cookie 键完整度点阵与低风控限速参数，**严禁任何真实 Cookie / UID / 内网域名**）。
- **零隐私检查**：作者名、文案、封面、收藏夹名、分享示例域名均使用完全虚拟脱敏数据。

---

## 6. 附录：枚举文案映射表与全局快捷键

### 6.1 全站枚举 → 中文文案与语义 Tone 单源映射

**`accounts.auth_status`**：
| 枚举值 | 中文标签 | Tone |
|---|---|---|
| `active` | 正常 | `ok` |
| `unconfigured` | 待配置 | `neutral` |
| `paused_manual` | 已暂停 | `neutral` |
| `session_expired` | 登录过期 | `warn` |
| `verification_required` | 需人工验证 | `danger` |
| `error` | 异常 | `danger` |

**`works.availability`**：
| 枚举值 | 简洁标签 | 详情保护卡标题（媒体已留存时） | Tone |
|---|---|---|---|
| `active` | 可访问 | — | `ok` |
| `missing_from_source` | 列表消失 | 已从源列表消失 · 本地已留存 | `preserved`（存根态 `neutral`） |
| `deleted_upstream` | 上游已删 | 上游作品已删除 · 本地已留存 | `preserved`（存根态 `neutral`） |
| `private_upstream` | 已设私密 | 作者已设为私密 · 本地已留存 | `preserved`（存根态 `neutral`） |
| `story_25_filtered` | 日常过期 | 日常作品已过期受限 · 本地已留存 | `preserved`（存根态 `neutral`） |
| `restricted_upstream` | 访问受限 | 上游访问受限 · 本地已留存 | `preserved`（存根态 `neutral`） |
| `unknown` | 状态未知 | 上游状态未知 · 本地已留存 | `preserved`（存根态 `neutral`） |

**`works.archive_status`**：
`archived`（已归档 · `ok`） · `downloading`（下载中 · `progress`） · `pending`（排队中 · `neutral`） · `partial`（部分完成 · `warn`） · `metadata_only`（仅元数据 · `neutral`） · `failed`（失败 · `danger`）

**`works.work_type`**：
`video`（视频） · `image_album`（图文） · `live_album`（实况） · `unknown`（未知）

**`media_assets.role`**：
`video_primary`（主视频） · `image_slide`（图片） · `live_photo_video`（实况片段） · `audio_bgm`（背景音乐） · `cover_origin`（原始封面） · `cover_thumb`（列表缩略图） · `author_avatar`（作者头像）

**`media_assets.status`**：
`ready`（已就绪 · `ok`） · `downloading`（下载中 · `progress`） · `pending`（待下载 · `neutral`） · `failed`（失败 · `danger`） · `unavailable`（不可用 · `neutral`）

**`sync_jobs.status`**：
`queued`（排队中 · `neutral`） · `running`（运行中 · `progress`） · `paused_auth`（鉴权暂停 · `warn`） · `paused_verification`（验证熔断 · `danger`） · `succeeded`（已完成 · `ok`） · `partial_succeeded`（部分成功 · `warn`） · `failed`（失败 · `danger`） · `canceled`（已取消 · `neutral`）

**`sync_jobs.scope` / `mode` / `trigger`**：
- `scope`：`all`（全部维度） · `like`（点赞） · `bookmark`（默认收藏） · `collections`（全部收藏夹） · `single_collection`（单个收藏夹） · `manual_url`（单链归档） · `retry_downloads`（失败重试）
- `mode`：`incremental`（增量） · `deep`（深扫） · `single`（单次）
- `trigger`：`scheduled`（定时） · `manual`（手动） · `startup_recovery`（启动恢复）

**`sync_jobs.error_code`（重点内部码可读说明）**：
- `STARTUP_RECOVERY`：服务上次异常退出，重启时已将该未完成任务收口为失败。
- `USER_CANCELED`：已按用户请求协作取消（深扫任务未执行失效对账）。
- `CURSOR_LOOP_DETECTED`：检测到上游分页游标循环或触及深扫安全上限，已中止任务并跳过对账。
- `ANOMALOUS_EMPTY_DEEP_SYNC`：检测到异常空列表响应，已触发软风控保护并跳过该维度失效对账。
- `DISK_SPACE_LOW`：当前媒体库路径或 `/data` 剩余空间低于预留阈值，已中止下载。

**`download_tasks.status`**：
`queued`（排队中 · `neutral`） · `running`（下载中 · `progress`） · `succeeded`（已完成 · `ok`） · `url_expired`（链接已过期 · `warn`） · `failed`（失败 · `danger`） · `canceled`（已取消 · `neutral`）

**`system_events.level` / `category`**：
- `level`：`info`（信息 · `neutral`） · `warning`（警告 · `warn`） · `error`（错误 · `danger`）
- `category`：`auth`（登录态） · `verification`（安全验证） · `sync`（同步） · `download`（下载） · `availability`（失效变更） · `system`（系统）

### 6.2 全局键盘快捷键表

所有单键快捷键在焦点位于 `<input>`、`<textarea>`、`<select>` 或 `[contenteditable="true"]` 内时自动忽略，避免与输入冲突，且规避浏览器原生保留热键。

| 作用域 | 快捷键 | 行为 |
|---|---|---|
| 全局 | `/`（别名 `⌘K` / `Ctrl+K`） | 聚焦顶栏全局搜索框 |
| 全局 | `N` | 打开单链 / 分享口令快速归档弹窗 |
| 全局 | `[` | 展开 / 折叠桌面侧边栏 |
| 全局 | `Esc` | 依次关闭图片放大 → 顶层弹窗/抽屉 → 下拉菜单；搜索框聚焦时清空并失焦 |
| 单链弹窗 | `⌘Enter` / `Ctrl+Enter` | 提交分享口令 / 链接 |
| 作品详情 | `Space` | 播放 / 暂停视频，或图文/实况的 BGM 音频 |
| 作品详情 | `←` / `→` | 视频切上一条/下一条作品（焦点不在原生进度条时）；图文/实况切上一张/下一张幻灯片 |
| 作品详情 | `↑` / `↓`（或 `Shift + ←/→`） | 全作品类型通用：切上一条 / 下一条作品 |
| 作品详情 | `M` | 静音 / 取消静音 |
| 作品详情 | `F` | 视频全屏 / 图文 `1× ↔ 2×` 放大切换 |
