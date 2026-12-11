# APPLE_UI_DESIGN.md — dy-vault iOS 26 & macOS 26 原生 UI/UX 设计规范

> **状态**：设计基线（供实现子代理直接照图编码落地与 UI 走查验收）  
> **目标平台**：iOS 26.0+（iPhone / iPad）· macOS 26.0+（SwiftUI Multiplatform App）  
> **设计语言**：Apple 原生 **Liquid Glass**（遵循 iOS 26 / macOS 26 HIG）× `dy-vault`「静谧档案室（Quiet Archival Vault）」品牌语义  
> **功能基线**：1:1 复刻现有 Web 端全部 7 大导航模块（含作品详情共 8 组视图规范），并新增原生 **「上下滑沉浸式刷库」** 模式与 **多服务器管理**  
> **源码依据**：[tokens.css](../frontend/src/styles/tokens.css) · [base.css](../frontend/src/styles/base.css) · [AppShell.tsx](../frontend/src/components/Layout/AppShell.tsx) · [GlobalBanners.tsx](../frontend/src/components/Layout/GlobalBanners.tsx) · [types.ts](../frontend/src/api/types.ts) · [labels.ts](../frontend/src/utils/labels.ts) · [auth.py](../backend/app/security/auth.py) · [API.md](./API.md)  
> **配套文档**：[ARCHITECTURE.md](../ARCHITECTURE.md) · [DATA_MODEL.md](./DATA_MODEL.md) · [UI_DESIGN.md](./UI_DESIGN.md) · [AGENTS.md](../AGENTS.md)

---

## 目录

1. [Apple Liquid Glass 设计原则与 dy-vault 品牌融合](#1-apple-liquid-glass-设计原则与-dy-vault-品牌融合)
2. [多端信息架构与导航系统（iPhone / iPad / macOS）](#2-多端信息架构与导航系统iphone--ipad--macos)
3. [服务器连接引导与三模式登录体验](#3-服务器连接引导与三模式登录体验)
4. [全部 7 大 Web 复刻模块的原生界面与交互规范](#4-全部-7-大-web-复刻模块的原生界面与交互规范)
5. [原生「上下滑沉浸式刷库」模式（核心差异化体验）](#5-原生上下滑沉浸式刷库模式核心差异化体验)
6. [空状态、加载骨架屏、反馈体系、无障碍与隐私安全](#6-空状态加载骨架屏反馈体系无障碍与隐私安全)
7. [附录：工程组件建议、枚举映射速查与验收清单](#7-附录工程组件建议枚举映射速查与验收清单)

---

## 1. Apple Liquid Glass 设计原则与 dy-vault 品牌融合

### 1.1 品牌气质与核心底线

`dy-vault` 的核心心智是 **「防失效个人本地档案库」**，不是社交娱乐信息流：

1. **界面退后，内容在前**：抖音封面与视频画面色彩饱和度极高。导航与悬浮控制退入折射环境的 Liquid Glass，内容工作区保持克制的中性底色与 hairline 细线，明暗双主题同等打磨。
2. **信任感优于焦虑感**：「上游已失效但本地已完整留存（`availability != active` 且 `archive_status ∈ {archived, partial}`）」是产品最高价值时刻，统一采用 **暖琥珀金护盾色（`preserved`）** 表达“已被妥善抢救”，**严禁**使用代表报错或数据丢失的警示红。
3. **高信息密度而不凌乱**：所有计数、时长、字节、下载速率、百分比、时间戳强制 `.monospacedDigit()`；技术标识（`aweme_id`、SHA-256、路径、错误码、JSON、版本号）使用 `.monospaced()`；健康作品封面保持干净。
4. **合规与功能诚实底线**：
   - **禁止**引入抖音标志性的高饱和青红霓虹（`#25F4EE` / `#FE2C55`）作为 UI 强调色、渐变或阴影装饰。
   - **禁止**提供删除已归档作品磁盘文件的入口（服务端刻意不提供批量删盘接口，贯彻不可变归档底线）。
   - **禁止**在未实现能力上摆放假按钮或欺骗性交互（例如沉浸式刷库中的点赞/评论/收藏计数为只读归档快照，点击仅显示抓取时间提示，不得伪装成已点赞红心切换）。
   - **禁止**首次进入空库时弹出全屏遮罩式教学引导（首次未配置服务器时进入简洁连接向导；连接后直接呈现干净主界面）。

### 1.2 Liquid Glass 双层材质纪律（绝不 Glass-on-Glass）

> **与 Web 端 CSS 实现的关键差异**：现有 Web 端 `base.css` 中 `.panel` 也应用了轻度 `backdrop-filter`，但在 iOS 26 / macOS 26 原生 Liquid Glass 实时折射与镜面高光渲染管线下，**必须将材质严格划分为两层**。把玻璃留给浮于内容之上的导航与控制层，才能避免光学浑浊、文字可读性下降和滚动掉帧。

| 层级 | 职责定位 | 视觉材质 | 允许 / 禁止组件清单 |
|---|---|---|---|
| **Layer 1：内容层（Content Layer）** | 承载作品封面、图表、列表、表单、日志与 JSON 等持久信息 | **不透明或系统标准语义实底**（`vaultCanvas`、`vaultCard`、`vaultSurface`、`vaultSurfaceSubtle`）+ `0.5pt`（`1 / displayScale`）hairline 描边 | **严禁使用 `.glassEffect()`**：`WorkCard` 作品卡片、封面角标药丸、`CollectionCard` 收藏夹卡片、仪表盘 6 张统计卡片、资产清单卡片、下载队列行、历史任务表格行、事件列表行、账号折叠卡片、导入候选行、`RawJson` 代码区、常规表单分组底板 |
| **Layer 2：液态玻璃控制层（Liquid Glass Chrome Layer）** | 浮于内容上方、负责导航、筛选、触发与媒体瞬态操控 | **原生 Liquid Glass**（`Glass.regular` / `Glass.clear`）+ 共享采样容器 `GlassEffectContainer` | **使用原生玻璃**：iPhone 底部悬浮 `TabBar` 与 `.tabViewBottomAccessory`、iPad/macOS `NavigationSplitView` 侧边栏、原生窗口 `Toolbar` 与搜索框、作品库悬浮筛选胶囊条、新归档到达刷新胶囊、本地导入底部悬浮确认栏、详情恒暗舞台与沉浸式刷库的叠层播放控制/返回胶囊/右侧动作列/BGM 音频条、悬浮 `Toast`、Popover / Sheet 控制条 |

**叠加与染色红线**：
- 绝不在 `.glassEffect()` 容器内部再嵌套另一层 `.glassEffect()` 子背景（相邻按钮须并列置于同一个 `GlassEffectContainer` 内，通过共享容器融合而非父子叠套）。
- 绝不在大面积背景或整个表单卡片上使用 `.tint(...)`。玻璃染色仅保留给 4 类高优先级信号：
  1. 主强调动作（`+ 单链归档`、`开始导入`）→ `VaultColors.accent`（Apple 蓝）
  2. `已失效` 筛选激活态 / 实况 `LIVE` 激活态 → `VaultColors.preservedDot`（暖琥珀金）
  3. 破坏性或失败提示动作（仅小胶囊，如 Toast 失败态）→ `VaultColors.dangerSolid`（朱红）
  4. 告警提示 Toast → `VaultColors.warnDot`（告警琥珀）

### 1.3 SwiftUI iOS 26 / macOS 26 核心 API 规范

实现层应封装轻量设计系统辅助修饰符（如 `VaultGlassModifier`），统一处理 `accessibilityReduceTransparency` 与平台差异，并直接使用以下 iOS 26 / macOS 26 原生 API：

| API | 适用场景 | 规范约束 |
|---|---|---|
| `.glassEffect(_:in:)` | 悬浮筛选胶囊、新归档提示胶囊、导入底部确认栏、Toast、媒体叠层按钮 | 默认形态使用 `.capsule`（单行控件）、`.circle`（图标按钮）或 `.rect(cornerRadius: 20, style: .continuous)`（多行悬浮确认栏）。 |
| `Glass.regular` | 明/暗常规内容画布之上的悬浮控制（筛选条、确认栏、Toast、同步状态胶囊） | 自动依据背后内容亮度切换明暗折射与前景色。 |
| `Glass.clear` | 恒暗媒体舞台与全屏沉浸式刷库上方的返回、序号、静音、右侧动作列、BGM 条、相册左右箭头 | **必须**在下方铺设顶部/底部柔和暗渐变 scrim（或保证背板受控暗化），避免纯白视频帧导致图标失对比。 |
| `.interactive()` | 所有可点击/可长按的自定义玻璃控件（如 `Glass.regular.interactive()`、`Glass.clear.interactive()`） | 仅附加到交互元素（iOS 提供触控微弹与指尖高光响应）；纯展示胶囊（如不可点的状态指示）**禁止**加 `.interactive()`。 |
| `.tint(_:)` | 主 CTA、激活态 `已失效` 胶囊、激活态 `LIVE` 按钮、语义 Toast | 仅作用于焦点元素；普通选中态优先依赖系统高亮或轻量 `accent.opacity(0.18)` tint，不堆砌五彩玻璃。 |
| `GlassEffectContainer(spacing:)` | 作品库筛选胶囊组、顶部工具栏同步胶囊组、沉浸式顶部控制与右侧动作列、相册右上 `LIVE`+缩放组 | 同组相邻元素 `spacing` 取 `8pt–12pt`，配合 `.glassEffectID(_:in:)`（配 `@Namespace`）驱动条件控件（如 `LIVE` 按钮、失效原因行）显隐时的液态形变（morphing）。 |
| `.buttonStyle(.glass)` / `.buttonStyle(.glassProminent)` | 标准次级/主级悬浮玻璃按钮（`刷库`、`+ 单链归档`、`开始导入`、`重试` 悬浮按钮） | 优先使用系统 ButtonStyle 而非手写 `.glassEffect()` 按钮，以获得原生 disabled/pressed/focus 状态。 |
| `.tabBarMinimizeBehavior(.onScrollDown)` | iPhone 根级 `TabView` | 向下浏览作品库、概览、任务列表时自动将底部悬浮 TabBar 最小化收缩，最大化竖屏媒体视野；上滑或轻点即可恢复。 |
| `.tabViewBottomAccessory { ... }` | iPhone 有活跃下载/列表同步（或已锁定单账号视角且无活跃任务）时的底栏精简伴随条 | 仅显示 1 行（脉冲点 + `下载中 · 3 个任务 · 14.2 MB/s` + 细进度线，点击直达任务台）；空闲时返回 `EmptyView()` / 不挂载，避免常驻占地。 |
| `.backgroundExtensionEffect()` | 详情恒暗媒体舞台、沉浸式刷库视频画布、`NavigationSplitView` 顶部封面延伸区 | 让媒体或深炭黑舞台柔和延展到悬浮玻璃 Sidebar 与 safe area 背后，消除硬切缝。 |
| `NavigationSplitView` | iPadOS 横/竖屏与 macOS 主窗口根容器 | 使用系统自动管理的悬浮液态玻璃侧边栏；macOS 配合 `.navigationSplitViewColumnWidth(min: 216, ideal: 240, max: 288)`。 |
| `.inspector(isPresented:)` | 作品详情 & iPad/macOS 沉浸式刷库的右侧可折叠检视栏 | 配合 `.inspectorColumnWidth(min: 340, ideal: 400, max: 480)`；iPhone 端由显式 `.sheet`（detents `[.fraction(0.42), .large]`）承接以精确控制媒体缩让。 |
| `.scrollEdgeEffectStyle(.soft, for:)` | 列表与网格滚动穿过顶部悬浮筛选胶囊或底部导入确认栏时 | 对 `.top` / `.bottom` 启用 `.soft` 渐隐边缘，确保背后文字不会尖锐穿透玻璃。 |

**核心参考写法（透明降级 + 容器分组）**：

```swift
struct AdaptiveGlassModifier<S: Shape>: ViewModifier {
    @Environment(\.accessibilityReduceTransparency) private var reduceTransparency
    let variant: Variant // .regular, .clear
    let shape: S
    let tint: Color?
    let interactive: Bool
    let fallbackFill: Color

    func body(content: Content) -> some View {
        if reduceTransparency {
            content
                .background(fallbackFill, in: shape)
                .overlay(shape.strokeBorder(VaultColors.borderDefault, lineWidth: 1))
        } else {
            let base: Glass = (variant == .regular ? .regular : .clear)
            let tinted = tint.map { base.tint($0) } ?? base
            let resolved = interactive ? tinted.interactive() : tinted
            content.glassEffect(resolved, in: shape)
        }
    }
}

// 媒体叠层按钮编组示例
GlassEffectContainer(spacing: 12) {
    VStack(spacing: 12) {
        if let liveAsset {
            LiveToggleButton(asset: liveAsset, isPlaying: $isLivePlaying)
                .glassEffectID("live", in: chromeNamespace)
        }
        if let bgmAsset {
            BgmToggleButton(asset: bgmAsset, isPlaying: $isBgmPlaying)
                .glassEffectID("bgm", in: chromeNamespace)
        }
        InspectorButton(action: openInspector)
            .glassEffectID("inspector", in: chromeNamespace)
    }
}
```

### 1.4 视觉 Design Tokens（精准继承 `tokens.css`）

#### 1.4.1 主题模式
- 支持 **`system`（默认，跟随系统）**、**`light`（浅色）**、**`dark`（深色）**，持久化于 `@AppStorage("dy_vault_theme")`。
- 映射为根视图 `.preferredColorScheme(theme.colorScheme)`（`system` 传 `nil`）。
- **恒暗例外**：作品详情媒体舞台（`vaultMediaStage`）与全屏沉浸式刷库（`#000000`）在浅色模式下**强制保持 `.environment(\.colorScheme, .dark)`**。

#### 1.4.2 色彩 Token 全表（Hex / RGBA 对齐 `frontend/src/styles/tokens.css`）

| 语义 Token（`VaultColors.*`） | Light（浅色） | Dark（深色） | 用途与说明 |
|---|---|---|---|
| **背景层级（内容层，非玻璃）** | | | |
| `canvas` | `#EEF2F7` | `#080B10` | 仪表盘、作品库、任务台、设置页主画布底色 |
| `card` | `#FFFFFF` | `#171B24` | 作品卡片、收藏夹卡片、仪表盘卡片（由 Web 半透改为原生纯实底防叠玻璃） |
| `cardHover` | `#FFFFFF`（+ `borderStrong`） | `#1E232F` | macOS / iPadOS 指针悬停卡片态 |
| `surface` | `#FFFFFF` | `#121418` | 详情检视栏底色、表单主输入区、Sheet 主底 |
| `surfaceSubtle` | `#F0F2F5` | `#191C22` | 资产卡片、次级芯片、表头、只读块、JSON 面板、骨架屏底 |
| `surfaceHover` | `#E7EBF0` | `#22262F` | 列表行/次级按钮悬停态 |
| `surfaceElevated` | `#FFFFFF` | `#1B1F27` | 非玻璃回退弹窗、Popover |
| `mediaStage` | `#0E1013` | `#07080A` | 作品详情播放舞台（**恒暗**） |
| `immersiveCanvas` | `#000000` | `#000000` | 上下滑沉浸式刷库画布（**OLED 真黑恒暗**） |
| `mediaPlaceholder` | `#EAEDF1` | `#1A1D24` | 封面未加载/缺省占位底 |
| **边框层级（Hairline `0.5pt–1pt`）** | | | |
| `borderSubtle` | `rgba(15, 23, 42, 0.08)` | `rgba(255, 255, 255, 0.07)` | 卡片默认描边、内部分割线 |
| `borderDefault` | `rgba(15, 23, 42, 0.14)` | `rgba(255, 255, 255, 0.13)` | 输入框描边、降级实底边框、虚线空态框 |
| `borderStrong` | `rgba(15, 23, 42, 0.24)` | `rgba(255, 255, 255, 0.24)` | 卡片悬停描边、图表虚线网格 |
| **文字层级（满足 WCAG AA）** | | | |
| `textPrimary` | `#1D1D1F` | `#F5F5F7` | 标题、正文、核心数值 |
| `textSecondary` | `#515662` | `#A8B0BE` | 次要说明、作者名、图例、表单标签 |
| `textTertiary` | `#5F6777` | `#8891A3` | 占位符、版本号、时间戳、辅助脚注 |
| `textInverse` | `#FFFFFF` | `#0E1014` | 强反转底色前景文字 |
| **主强调色（Apple 蓝）** | | | |
| `accent` | `#0071E3` | `#0A6FE0` | 主按钮填充、玻璃主 CTA tint、选中缩略图框、进度与激活导航 |
| `accentHover` | `#005EC2` | `#085EC0` | macOS 主按钮悬停 |
| `accentForeground` | `#FFFFFF` | `#FFFFFF` | `accent` 实底前景文字 |
| `accentText` | `#005BB8` | `#66B2FF` | 文本按钮、链接、话题标签、JSON 键名 |
| `accentSoft` | `rgba(0, 113, 227, 0.10)` | `rgba(56, 155, 255, 0.15)` | 激活筛选 Chip 底、品牌盾牌徽标底、空态图标底 |
| `accentBorder` | `rgba(0, 113, 227, 0.24)` | `rgba(56, 155, 255, 0.32)` | 激活筛选 Chip / 账号视角提示条边框 |
| **语义：健康 / 已归档（`ok` 青绿）** | | | |
| `okDot` / `okText` | `#16856E` / `#14675A` | `#2DD4BF` / `#78DCC7` | `active` / `archived` / `ready` / `succeeded` / `imported` / `merged` / `new` |
| `okBg` / `okBorder` | `rgba(13,148,136,0.10)` / `0.26` | `rgba(45,212,191,0.13)` / `0.30` | 加密安全提示条、归档完成卡、推送成功 |
| **语义：已失效保护（`preserved` 暖琥珀金护盾）** | | | |
| `preservedDot` / `preservedText` | `#D97706` / `#925406` | `#F59E0B` / `#F2CD82` | `unavailable` 且媒体已留存（`archived` / `partial`）、`LIVE` 激活点 |
| `preservedBg` / `preservedBorder` | `rgba(217,119,6,0.12)` / `0.34` | `rgba(245,158,11,0.16)` / `0.36` | 详情失效保护横幅、`已失效` 分段选中态 |
| **语义：进行中（`progress` 蓝）** | | | |
| `progressDot` / `progressText` | `#0071E3` / `#1756AA` | `#60A5FA` / `#93C5FD` | `downloading` / `running` / `scanning` / `uploading` / `merge_missing` |
| `progressBg` / `progressBorder` | `rgba(37,99,235,0.10)` / `0.26` | `rgba(96,165,250,0.14)` / `0.30` | 进度条底轨、`N 项处理中` 胶囊 |
| **语义：告警 / 登录过期（`warn` 琥珀）** | | | |
| `warnDot` / `warnText` | `#D97706` / `#8A4B08` | `#F59E0B` / `#F7D497` | `session_expired` / `paused_auth` / `partial` / `partial_succeeded` / `url_expired` / `warning` / `preview_ready` |
| `warnBg` / `warnBorder` | `rgba(222,146,26,0.13)` / `0.38` | `rgba(217,119,6,0.18)` / `0.42` | 过期横幅、磁盘不足、非回环警示、API Key 只读横幅 |
| **语义：失败 / 风控熔断（`danger` 朱红）** | | | |
| `dangerDot` / `dangerSolid` | `#D92D20` / `#D92D20` | `#F97066` / `#CF3438` | `verification_required` / `paused_verification` / `failed` / `error` / `conflict`、未读红点 |
| `dangerText` | `#B42318` | `#FFB4AC` | 失败文案、破坏性操作强调文字 |
| `dangerBg` / `dangerBorder` | `rgba(226,78,70,0.10)` / `0.32` | `rgba(217,45,32,0.18)` / `0.42` | 错误横幅、熔断横幅、`重试失败` 胶囊 |
| **语义：中性静态（`neutral`）** | | | |
| `neutralDot` / `neutralText` | `#687082` / `#4A5260` | `#7E8696` / `#A6AEB0` | `pending` / `queued` / `paused_manual` / `unconfigured` / `canceled` / `stub` / `duplicate_skip` |
| `neutralBg` / `neutralBorder` | `rgba(87,105,129,0.10)` / `rgba(15,23,42,0.14)` | `rgba(164,180,207,0.12)` / `rgba(255,255,255,0.12)` | 中性胶囊、归档账号标识、状态网格底 |
| **语义：编码技术角标（`codec` 冷紫灰）** | | | |
| `codecText` | `#5B4694` | `#C4B5FD` | HEVC / VVC / other 技术标签、JSON 数字高亮 |
| `codecBg` / `codecBorder` | `rgba(109,89,173,0.10)` / `0.26` | `rgba(167,139,250,0.14)` / `0.30` | 检视栏编码胶囊 |
| **恒暗媒体封面浮层（明暗主题一致）** | | | |
| `overlayPillBg` / `Border` / `Text` | `rgba(12,14,18,0.72)` / `rgba(255,255,255,0.14)` / `#F8FAFC` | 同左 | 封面时长、图集张数、状态药丸 |
| `overlayPreservedBg` / `Border` / `Text` / `Icon` | `rgba(30,21,6,0.82)` / `rgba(251,191,36,0.48)` / `#FDE68A` / `#FBBF24` | 同左 | 封面与沉浸式「已留存」保护药丸、实况缩略图圆点 |
| `overlayCodecBorder` / `Text` | `rgba(196,181,253,0.42)` / `#DDD6FE` | 同左 | 封面 HEVC/VVC 角标、降级解码卡图标与参数行 |
| `overlayScrimTop` | `rgba(10,12,16,0.48) → clear` | 同左 | 封面顶部 `46pt` 遮罩（沉浸式顶部用 `rgba(0,0,0,0.58) → clear`，高 `110pt`） |
| `overlayScrimBottom` | `clear → rgba(10,12,16,0.82)` | 同左 | 封面底部 `46pt` 遮罩（沉浸式底部用 `clear → rgba(0,0,0,0.78)`，高 `220pt`） |
| **图表 8 色（Swift Charts）** | | | |
| `chartVideo` / `chartImage` | `#0071E3` / `#8B68D4` | `#66B2FF` / `#B393F0` | 视频 / 图文 |
| `chartLive` / `chartAudio` | `#137F72` / `#D28032` | `#50C6AE` / `#E6A664` | 实况 / 音频 |
| `chartCover` / `chartOther` | `#C65D91` / `#7B879E` | `#E88AB8` / `#8D9AB1` | 封面 / 未知与其他 |
| `chartDiscovered` / `chartTrack` | `#7DA7D6` / `rgba(87,105,129,0.16)` | `#517CAB` / `rgba(164,180,207,0.12)` | 趋势柱（新发现） / 环形与条形底轨 |
| **透明降级实底（`reduceTransparency == true`）** | | | |
| `glassCanvasSolid` | `#F4F7FB` | `#171C26` | 侧边栏 / 顶栏降级实底 |
| `glassSurfaceSolid` | `#F9FBFD` | `#1A202A` | 悬浮确认栏 / 常规玻璃条降级实底 |
| `glassElevatedSolid` | `#FCFDFF` | `#222835` | Toast / 弹窗 / Popover 降级实底 |
| `glassPillSolid` | `#EEF3F8` | `#2A3140` | 悬浮筛选胶囊降级实底（激活 `#FFFFFF` / `#303D53`） |
| `decodeCardSolid` | `#181B23` | `#181B23` | 恒暗舞台解码失败卡降级实底 |

**多账号身份 6 色调色板**（按 `account.id % 6` 取模确定性映射；已归档账号统一使用 `neutralBg` / `neutralText` + `1pt` 虚线 `neutralBorder`）：

| 索引 | Light（`bg` / `fg`） | Dark（`bg` / `fg`） |
|---|---|---|
| `0` | `#E0E6F6` / `#34456D` | `#303B57` / `#C7D4F6` |
| `1` | `#DCEAE5` / `#2B5149` | `#283E3B` / `#AFD9CE` |
| `2` | `#F0E4E6` / `#72444C` | `#472F38` / `#EAC5CC` |
| `3` | `#EEE7DA` / `#624D26` | `#423928` / `#E6D4AB` |
| `4` | `#E8E3F0` / `#58456E` | `#393146` / `#D9C8EA` |
| `5` | `#E1E8ED` / `#3B5262` | `#2C3B47` / `#BFD6E3` |

**原始 JSON 语法高亮 Token**：`key → accentText`、`string → okText`、`number → codecText`、`boolean → preservedText`、`null → textTertiary`。

**环境微光（Ambient Glow）克制约定**：仅在首次连接引导页 / 登录页画布底层叠加 3 团低饱和径向微光（蓝/紫/青绿，不透明度 `0.13–0.24`）；`accessibilityReduceTransparency == true` 时完全隐藏，常规高密度列表与仪表盘直接使用干净 `canvas` 纯底。

#### 1.4.3 字体排印与数值规范（支持 Dynamic Type）

| 角色 | SwiftUI 字体语义 | macOS / iOS 参考字号 | 字重 / 修饰符 |
|---|---|---|---|
| 仪表盘主标题 | `.title.weight(.semibold)` | 24–28pt | `.fontDesign(.default)`（SF Pro Display） |
| KPI / 环形图主数字 | `.system(.title, design: .default, weight: .semibold)` | 24–28pt | `.monospacedDigit()`，tight tracking |
| 页面标题 | `.title2.weight(.semibold)` | 20–22pt | iPhone 默认 `.inline`（概览可用 `.large` 随滚收缩） |
| 卡片 / 分区标题 | `.headline` | 15–17pt | `.semibold` |
| 作品卡片标题 | `.subheadline.weight(.semibold)` | 13–14pt | `lineSpacing(2)`，`lineLimit(2, reservesSpace: true)` |
| 正文 / 表单 / 完整文案 | `.body`（macOS 可 `.callout`） | 13–15pt | 完整文案支持 `.textSelection(.enabled)` |
| 次级说明 / 作者元信息 | `.caption` | 11–12pt | 日期与计数附 `.monospacedDigit()` |
| 封面药丸 / 状态胶囊 | `.caption2.weight(.semibold)` | 10–11pt | `.monospacedDigit()` |
| 技术标识 / JSON / Cookie | `.caption.monospaced()` | 11–12pt | `aweme_id`、SHA-256、路径、错误码、版本号 |

#### 1.4.4 圆角（同心原则）、间距与层级规范

- **连续曲率**：全部矩形圆角使用 `.rect(cornerRadius: r, style: .continuous)`。
- **同心圆角公式**：嵌套容器满足 `r_inner = max(6, r_outer - padding)`（例如卡片外圆角 `16pt`、`padding: 10pt` → 内部资产小卡 `8pt` 或 `10pt`）。
- **圆角阶梯**：`xs = 6pt`（小账号方标）、`sm = 8pt`（封面角标、缩略图）、`md = 11pt`（输入框、资产卡、内嵌 Notice）、`lg = 16pt`（作品卡片、收藏夹卡片、KPI 瓷砖）、`xl = 20pt`（仪表盘面板、导入底部确认栏、全局横幅）、`2xl = 24pt`（登录向导卡）、`capsule`（悬浮筛选条、分段控件、导航项、主操作按钮、底角时长药丸）。
- **间距阶梯**（4pt 基准）：紧凑 `4–6pt`、组件内 `8–10pt`、卡片内边距 `14–18pt`（仪表盘宽屏 `20pt`）、区块间距 `14–16pt`、页面外边距 iPhone `12–16pt` / iPad `20pt` / macOS `24pt`（内容最大宽 `1920pt`，仪表盘最大宽 `1420pt` 居中）。
- **呈现层级（从低到高）**：`0` 内容画布与网格 → `1` 卡片封面底边进度条与药丸 → `2` 滚动粘性 `accountScopeStrip` / `GlobalBanners` → `3` Liquid Glass 筛选条与导入底部确认栏 → `4` 悬浮 `TabBar` / `Sidebar` / `Toolbar` → `5` `.popover` / `Menu` → `6` `.inspector` / `.sheet` → `7` 沉浸式刷库 `fullScreenCover` → `8` 二次确认 `.alert` / `.confirmationDialog` → `9` 顶层悬浮 `Toast`（始终可见，不被 Sheet 遮挡）。

---

## 2. 多端信息架构与导航系统（iPhone / iPad / macOS）

### 2.1 全局状态与路由模型

```swift
enum VaultDestination: Hashable, Identifiable {
    case dashboard          // 概览
    case library            // 作品库（availability == nil / .all / .active）
    case unavailable        // 已失效专区（快捷预设 availability = .unavailable）
    case collections        // 自定义收藏夹
    case collection(RecordID) // 单个收藏夹详情（复用 LibraryView）
    case creators, creator(RecordID) // 博主列表与详情
    case imports            // 本地离线导入
    case jobs               // 同步任务与系统事件中心
    case settings           // 账号与设置
}
```

- **多服务器作用域（`activeServerID: UUID`）**：切换服务器后立即断开旧 SSE、清空 `DownloadProgressStore` 内存速率态、清空当前详情与沉浸流栈、重置 `selectedAccountID = nil`；若正在执行本地文件上传（`isImportUploading == true`），必须弹出确认弹窗：`上传尚未结束。切换服务器会中断上传，确定继续吗？`。
- **多账号作用域（`selectedAccountID: Int?`）**：
  - `showAccountContext` 条件（与 `VaultProvider.tsx` 一致）：`allAccounts.count > 1 || !archivedAccounts.isEmpty || selectedAccountID != nil`。
  - 视角继承：在「概览」「作品库」「已失效专区」「收藏夹列表」「同步任务」之间切换时保留 `selectedAccountID`；进入「设置」「本地导入」「单个收藏夹详情」时临时脱离账号过滤（显示全部或该夹所属账号），返回后恢复原视角。
  - 上传离页守卫：`isImportUploading == true` 时拦截切 Tab、切 Sidebar、切换账号与退登，确认文案：`上传尚未结束。离开本地导入会中断上传，确定离开吗？`。
- **导航角标与状态点规则**（1:1 复刻 `AppShell.tsx`）：
  - **概览**：当 `(!selectedAccount.isArchived && isAccountAlert(selectedAccount?.authStatus ?? worstStatus)) || stats.unacknowledgedEvents > 0 || stats.pendingRetryDownloads > 0 || stats.byArchiveStatus["failed", default: 0] > 0` 时显示 **暖琥珀提示点**。
  - **作品库**：右侧等宽计数 `stats.totalWorks`（Sidebar）。
  - **已失效**：仅 `stats.unavailableWorks > 0` 时显示计数；图标常驻暖琥珀色。
  - **收藏夹**：右侧等宽计数 `stats.totalCollections`。
  - **本地导入**：存在 `uploading` / `scanning` / `queued` / `running` 批次显示 **脉冲蓝点**；否则存在 `preview_ready` 显示 **暖琥珀点**。
  - **同步任务**：`selectedAccountID == nil && runningSyncAccounts > 1` 显示并行账号数 → 否则有 `currentJob` 显示 **脉冲蓝点** → 否则 `unacknowledgedEvents > 0` 显示未读数（超 99 显示 `99+`）。
  - **设置**：`worstAccountStatus(nonArchivedAccounts) != .active` 时显示对应语义状态点。

### 2.2 全局持续警示横幅（`GlobalBannersView`）

横幅在页面滚动内容顶部显示，宽屏最大宽度为 `1160pt`。每条使用带语义底色和 hairline 描边的 `.vaultCard()`。

1. **媒体库不可访问或只读**。随写入暂停状态出现，不可关闭，提供「排查存储」。
2. **非归档异常账号**。按需人工验证、异常、登录过期排序，不可关闭，提供账号设置或 Cookie 更新入口。
3. **免密模式非本机访问**。本次会话内可收起。
4. **迁移或清理进行中**。存储设置页之外显示，复制阶段标题附百分比，底边显示 `2.5pt` 进度。停止时用琥珀色，提供「查看进度」，可按本次操作收起。
5. **迁移或清理未完成**。提供「查看详情」及「知道了」，已读回执按服务器持久化。
6. **磁盘余量低于预留阈值**。本次会话内可关闭。媒体库离线或因可访问性暂停写入时，仅检查数据卷阈值，库余量用「—」表示。

默认显示优先级最高的一条，点「另有 N 条」展开。开启减少动态效果时直接切换展开状态。

### 2.3 iPhone 导航架构（`horizontalSizeClass == .compact`）

采用 iOS 26 原生底部悬浮 **Liquid Glass `TabView`** + `.tabBarMinimizeBehavior(.onScrollDown)`，严格收敛为 **5 枚核心 Tab** 保证触控宽度与单手拇指可达性：

| Tab 顺序 | 标题 | SF Symbol | 角标规则 | 根视图与子层级 |
|---|---|---|---|---|
| 1 | **概览** | `square.grid.2x2` | `overviewWarning` 时显示提示点 | `DashboardView`（KPI 瓷砖跨 Tab 切入对应筛选） |
| 2 | **作品库** | `play.square.stack` | 无（保持视觉安静） | `LibraryView`（来源分段内置「已失效」与「导入」；支持 push 详情与全屏沉浸式刷库） |
| 3 | **收藏夹** | `folder` | 无 | `CollectionsView` → push `LibraryView(collectionId:)` |
| 4 | **博主** | `person.crop.rectangle.stack` | 无 | `CreatorsView` → `CreatorDetailView`（博主资料与归档作品） |
| 5 | **更多** | `ellipsis.circle` | 未读事件数（上限 `99+`），或在有活跃导入、同步任务、设置状态提示时显示提示点 | 首组提供**同步任务**、**已失效专区**、**本地导入**、**系统事件中心**。下方提供各设置分区和服务器管理。 |

**高频入口精准落位与单手可达性**：
- **已失效专区**：双入口 —— ① 作品库顶部悬浮来源分段直接点按 `已失效`；② `更多` Tab 首组顶置行（带琥珀盾牌与 `unavailable_works` 计数）。
- **本地导入**：双入口 —— ① `更多` Tab 首组顶置行（带 `activeImportStatus` 状态点）；② 任意页面打开 `+ 单链归档` Sheet 底部的 `批量导入本地文件 →`。
- **账号切换**：各主 Tab 导航栏 **左侧** 放置圆形/紧凑胶囊触发器（`showAccountContext` 时显示 `AccountBadge` 或 `person.2` + 异常微点），点击弹出 `.presentationDetents([.medium, .large])` 账号切换 Sheet（账号 `≥ 6` 自动带搜索框；底部附 `切换服务器`、`新增账号`）。当 `selectedAccountID != nil` 时，内容顶部粘性显示 `34pt` 高 `AccountScopeStrip`：`视角：<AccountBadge> · 切换 · × 全部`。
- **全局搜索**：
  - 在「作品库」「收藏夹详情」直接绑定原生 `.searchable(text:prompt:)`（`搜索文案、作者、话题或编号…`，下拉列表或点底栏附近/导航栏搜索按钮即可聚焦，280ms 防抖）。
  - 在「概览」「更多」导航栏提供放大镜图标按钮，点按呼出搜索 Sheet / 切换至作品库并聚焦搜索框，保留 `selectedAccountID`。
- **同步任务**从「更多」进入，分为队列与同步、历史任务和系统事件。导航栏铃铛与「更多」里的「系统事件中心」均可直达系统事件并默认筛选未读。
- **单链归档 `+`**：全部 5 个主 Tab 导航栏最右侧固定圆形 `.buttonStyle(.glassProminent).tint(VaultColors.accent)` `+` 按钮（`44×44pt` 热区）；支持任意页面一键唤起 `IngestSheet`。
- **活跃伴随条（`.tabViewBottomAccessory`）**在有同步、下载、存储操作或实时连接可重连时出现于底栏上方。点击即可进入「同步任务」的下载队列、查看存储迁移，或重连实时连接。
- **单手刷库可达性**：作品库页头（导航栏副行/筛选条同行）放置显眼的 **`刷库`** 胶囊按钮；长列表向下滑动时 TabBar 收缩为小药丸，用户在任意卡片上亦可通过 **长按 `contextMenu` → 「从此处沉浸式刷库」** 直接起播。

```text
┌─────────────────────────────────────┐
│ [◉ 主账号▾]   作品库    [▷刷库][🔔3][+]│ ← 原生玻璃 NavigationBar
├─────────────────────────────────────┤
│ ╭─🔍 搜索文案、作者、话题或编号…───╮ │ ← 随滚收起的搜索框
│ ╭[全部][点赞][收藏][手动][导入][🛡失效]╮│ ← GlassEffectContainer 横滑
│ ╭[状态▾][最近发现▾]         [⚙ 筛选 2]╮│ ← 筛选胶囊（.scrollEdgeEffect）
├─────────────────────────────────────┤
│ ┌───────────────┐ ┌───────────────┐ │
│ │[🛡已留存]     │ │         [HEVC]│ │ ← 纯语义实底卡片（无玻璃！）
│ │               │ │               │ │   3:4 封面 + 恒暗药丸
│ │         [00:42]│ │         [🖼 6]│ │
│ │───────────────│ │───────────────│ │
│ │雨停后的旧街，路│ │周末手冲咖啡笔记│ │   2 行固定高标题
│ │灯一盏盏亮起来… │ │· 六张照片记录  │ │
│ │● 留灯片场 12-07│ │● 鹿角札记 12-02│ │   20pt 头像 + 短日期
│ └───────────────┘ └───────────────┘ │
│ ╭─────────────────────────────────╮ │
│ │ ● 下载中 · 2 个任务 · 11.4 MB/s │ │ ← .tabViewBottomAccessory（活跃时）
│ ╰─────────────────────────────────╯ │
│ ╭─────────────────────────────────╮ │
│ │ [⊞概览][▤作品库][📁收藏][♙博主][⋯更多]│ ← Floating Liquid Glass TabBar
│ ╰─────────────────────────────────╯ │   (.tabBarMinimizeBehavior)
└─────────────────────────────────────┘
```

### 2.4 iPad & macOS 导航架构（`horizontalSizeClass == .regular`）

采用原生 **`NavigationSplitView`**（iPad 横屏 & macOS 常驻悬浮液态玻璃侧边栏，macOS 支持 `⌃⌘S` 与 `[` 折叠；iPad 竖屏自动收起为侧滑玻璃浮层）。

```text
┌───────────────────┬─────────────────────────────────────────────────────────┐
│ ● ● ●             │ [🔍 搜索文案、作者、话题或编号…  ⌘K]  ╭● 38分钟前│↻▾╮[🔔3][+ 单链归档]│
│ ┌───────────────┐ ├─────────────────────────────────────────────────────────┤
│ │ 🛡 dy-vault   │ │ ⚠ 磁盘可用空间低于预留阈值 · 媒体库卷 812 MB   [存储设置][×]│
│ │ v0.1.0 · 主NAS▾│ ├─────────────────────────────────────────────────────────┤
│ └───────────────┘ │ 作品库  412 条 · 18.4 GB    [● 2 项处理中▾]   [▷ 沉浸式刷库] │
│ ┌───────────────┐ │ ╭[全部][点赞][收藏][手动][导入][🛡已失效]╮ [状态▾][排序▾][筛选]│
│ │[主] 全部账号 ▾│ ├─────────────────────────────────────────────────────────┤
│ │   2 正常·0 异常│ │ ┌─────────┐ ┌─────────┐ ┌─────────┐ ┌─────────┐        │
│ └───────────────┘ │ │ 3:4 封面 │ │ 3:4 封面 │ │ 3:4 封面 │ │ 3:4 封面 │        │
│ ◉ 概览         •  │ │ 标题两行 │ │ 标题两行 │ │ 标题两行 │ │ 标题两行 │        │
│   作品库      412 │ │ 作者 日期│ │ 作者 日期│ │ 作者 日期│ │ 作者 日期│        │
│   已失效       12 │ └─────────┘ └─────────┘ └─────────┘ └─────────┘        │
│   收藏夹        8 │ ┌─────────┐ ┌─────────┐ ┌─────────┐ ┌─────────┐        │
│   博主          6 │ │         │ │         │ │         │ │         │        │
│   本地导入        │ │ ...     │ │ ...     │ │ ...     │ │ ...     │        │
│   同步任务      • │ └─────────┘ └─────────┘ └─────────┘ └─────────┘        │
│   设置            │                                                         │
│ ───────────────── │  （打开作品详情或刷库点“检视”时，右侧原生 .inspector 滑出， │
│ 自定义收藏夹       │    宽度 min:340 / ideal:400 / max:480pt）                │
│ 📁 周末咖啡与手作 │                                                         │
│ 📁 城市影像与建筑 │                                                         │
│ 🗂 胶片参考（移除）│                                                         │
│ 查看全部 →        │                                                         │
│ ───────────────── │                                                         │
│ [● SSE 已连接]    │                                                         │
│ [🖥|☀|🌙]   [⎋]  │                                                         │
└───────────────────┴─────────────────────────────────────────────────────────┘
```

**Sidebar 自上而下结构**：
1. **品牌与服务器切换卡**：`shield.checkered` 盾牌标志（`accentSoft` 底 + `accentText` 图标）+ `dy-vault` + 当前服务器备注名与在线点（`vX.Y.Z` 副文），点击弹出 **多服务器管理 Sheet**。
2. **账号视角切换器**（仅 `showAccountContext == true` 显示）：当前选中账号 `AccountBadge`（或 `person.2` `全部账号`）+ 副文（单账号显示状态/已归档；全部显示 `X 正常 · Y 异常`），点击弹出 `.popover`（宽 `272pt`，最大高 `min(65%, 500pt)`）：
   - 当 `allAccounts.count >= 6` 显示顶部搜索框（匹配 `label` 与 `nickname`）。
   - `全部账号` → 非归档账号列表（异常账号右侧带快捷 `处理` 链接）→ 可折叠 `已归档账号 (N)`（搜索、选中归档账号或无非归档账号时默认展开）。
   - 底栏固定：`+ 新增账号` | `管理全部账号`。
3. **主导航 `List`（8 项）**依次为概览、作品库、已失效、收藏夹、博主、本地导入、同步任务和设置。博主行显示博主数量。
4. **`自定义收藏夹` `Section`**（非空时展示）：最多 5 条；`removed_from_source` 图标用 `archivebox`，正常用 `folder`；全部账号多账号视角行尾显示 `16pt` 微型 `AccountBadge`；总数 `> 5` 末尾附 `查看全部 →`。
5. **底部固定栏（`safeAreaInset(edge: .bottom)`）**：
   - 单账号模式（`!showAccountContext`）显示该账号名、状态点、状态文案及冷却倒计时，点击直达账号设置（若已有唯一账号，右侧附 `+` 新增账号图标按钮）。
   - SSE 连接微状态行（正常绿点 `实时同步已连接` / 重连琥珀点 `连接重连中…` / 轮询回退 `轮询同步中`，断线可点击手动重连）。
   - 工具行：外观 3 段图标 `Picker`（`desktopcomputer` 跟随系统 / `sun.max` 浅色 / `moon` 深色）+ `password` 模式右侧按钮（口令会话：`rectangle.portrait.and.arrow.right` 退出登录；API Key：断开连接）。

**Toolbar（顶部液态玻璃工具栏）**：
- `.searchable(placement: .toolbar)` 全局搜索框（`idealWidth: 320–420pt`，占位符 `搜索文案、作者、话题或编号…`，280ms 防抖；非库页回车跳转至作品库并保留 `account_id`；`Esc` 清空并失焦）。
- `ToolbarItemGroup(placement: .primaryAction)`：
  - SSE 中断重连警示胶囊（仅 `reconnecting` / `fallback` 显示，琥珀色 `wifi.exclamationmark` + `重连`）。
  - **同步状态复合胶囊**（`GlassEffectContainer`）：左侧跳转 `任务` 页（文案优先级：① `N 个账号同步中` → ② `下载中 · N 个任务` → ③ `同步任务已入队` → ④ `同步中 · 第 N 页` / `同步中` → ⑤ `stats.lastSyncAt` 相对时间 → ⑥ `尚未同步`）；右侧 `arrow.trianglehead.2.clockwise` 快速同步按钮/菜单（单正常账号直接触发增量同步，多账号展开 `Menu` 按账号触发或 `同步全部正常账号 (N)`）。
  - 告警铃铛按钮（`bell`，未读红点 `99+`，直达任务页事件区并勾上 `仅看未读`）。
  - 主 CTA 按钮：`+ 单链归档`（`.buttonStyle(.glassProminent).tint(VaultColors.accent)`）。

### 2.5 macOS 菜单栏命令与全局键盘快捷键表

**macOS 菜单栏 `Commands` 分组**：
- **`dy-vault`（App 菜单）**：关于 dy-vault、偏好设置（`⌘,`）、切换服务器…（`⇧⌘S`）、退出登录 / 断开连接（`password` 模式）、退出（`⌘Q`）。
- **`文件`**：新建单链归档…（`⌘N`）、本地离线导入…（`⌘I`）、刷新当前视图（`⌘R`）、导出当前作品原文件…（`⌘E`，详情/刷库聚焦时启用）、关闭当前覆盖层（`Esc` / `⌘W`）。
- **`编辑`**：系统标准撤销/复制/粘贴 + 全局搜索作品（`⌘K`）、页内 JSON 搜索（`⌘F`，展开 JSON 检视器时）。
- **`显示`**菜单按侧栏顺序提供概览（`⌘1`）、作品库（`⌘2`）、已失效（`⌘3`）、收藏夹（`⌘4`）、博主（`⌘5`）、本地导入（`⌘6`）、同步任务（`⌘7`）和设置（`⌘8`）。菜单还提供沉浸式刷库（`⇧⌘P`）、侧边栏切换（`⌃⌘S`）和外观选择。
- **`同步`**：立即增量同步（`⇧⌘R`）、重试全部失败下载、重新连接实时事件流。
- **`播放`**（详情舞台与沉浸式刷库激活时启用）：播放 / 暂停（`Space`）、静音 / 取消静音（`M`）、全屏播放 / 图文缩放（`F`）、上一条作品（`↑`）、下一条作品（`↓`）、上一张图（`←`）、下一张图（`→`）、切换自动连播（`L`）。
- **`窗口`**：系统最小化/缩放 + 新建窗口（共享登录与 SSE 总线，独立浏览筛选）。
- **`帮助`**：查看服务器连接信息、项目文档（GitHub 相对说明）。

**键盘快捷键总表（macOS & iPadOS 外接键盘）**（当焦点位于文本输入控件中时，单键无修饰符快捷键自动抑制，避免干扰输入）：

| 快捷键 | 生效范围 | 行为说明 |
|---|---|---|
| `⌘K` | 全局 | 聚焦顶部全局搜索框（已打开模态弹窗时忽略） |
| `/` | 全局（非输入态） | 聚焦顶部全局搜索框（继承 Web 端习惯） |
| `⌘N` / `N` | 全局（`N` 限非输入态） | 打开「单链归档」Sheet |
| `⌘I` / `I` | 全局（`I` 限非输入态） | 跳转「本地离线导入」 |
| `⌘R` | 全局 | 手动重新拉取当前视图数据并刷新统计 |
| `⌘1` – `⌘8` | macOS 全局 | 按侧栏顺序切换 8 个主导航视图 |
| `C` | macOS 非输入态 | 打开「博主」 |
| `A` | macOS 博主页非输入态 | 当前视角有未归档账号时打开「添加博主」 |
| `⇧⌘S` | 全局 | 打开「多服务器管理」Sheet |
| `⌃⌘S` / `[` | 全局（`[` 限非输入态） | 折叠 / 展开左侧玻璃 Sidebar |
| `⇧⌘P` | 作品库 / 收藏夹 / 详情 | 进入（或退出）全屏「沉浸式刷库」 |
| `⌥⌘I` | 作品详情 / 沉浸式刷库 | 折叠 / 展开右侧 `.inspector` 检视栏 |
| `⌘,` | macOS 全局 | 跳转「账号与设置」 |
| `⌘Enter` | 单链归档 / 表单弹窗 | 提交当前表单（如开始单链归档、保存修正） |
| `Space` | 详情舞台 / 沉浸式刷库 | 播放 / 暂停主视频；图文与实况作品控制 BGM 播放 / 暂停 |
| `M` | 详情舞台 / 沉浸式刷库 | 静音 / 取消静音（视频或图文 BGM，并同步实况互斥） |
| `F` | 详情舞台 / 沉浸式刷库 | 视频切换全屏播放；图文切换 `1×` / `2×` 缩放 |
| `↑` / `↓` | 详情 / 沉浸式刷库 | 切换上一条 / 下一条作品 |
| `←` / `→` | 详情 / 沉浸式刷库 | 图文/实况切换上一张 / 下一张；详情页视频切换上一条 / 下一条（`⇧←`/`⇧→` 始终切作品） |
| `L` | 沉浸式刷库 | 切换「播完自动连播」与「单条循环」 |
| `⌘+` / `⌘-` / `⌘0` | 图文舞台 | 放大 / 缩小 / 还原至适应窗口 |
| `Esc` | 分层回退 | 优先级：清空并失焦搜索框 → 还原图文缩放 → 退出清屏/全屏 → 关闭顶层 Sheet/详情/沉浸式刷库 |

---

## 3. 服务器连接引导与三模式登录体验

### 3.1 首次启动引导流程（两步渐进式）

无已保存服务器时进入居中的连接引导画布（带 §1.4.2 约定的轻度环境微光；右上角独立玻璃主题切换菜单；卡片宽 `min(440pt, 视口宽 - 32pt)`，圆角 `24pt`，实底 `surfaceElevated` + 细腻投影；底部等宽显示 App 版本号）。

```text
┌────────────────────────────────────────────┐
│                [🛡]                        │
│              dy-vault                      │
│          个人抖音归档库                     │
│                                            │
│  服务器地址                                 │
│  ┌────────────────────────────────────┐    │
│  │ https://vault.example.com          │    │
│  └────────────────────────────────────┘    │
│  备注名称（可选）                           │
│  ┌────────────────────────────────────┐    │
│  │ 家中 NAS                           │    │
│  └────────────────────────────────────┘    │
│  [ ✓ 服务在线 · v0.1.0 · 口令保护模式 ]      │ ← /system/health 自动探测芯片
│                                            │
│  ╭──────────────────┬───────────────────╮  │
│  │  管理员密码登录   │   API Key 连接    │  │ ← 仅 password 模式出现
│  ╰──────────────────┴───────────────────╯  │
│  ...（按探测模式动态展开对应表单）...         │
│                                            │
│  ┌────────────────────────────────────┐    │
│  │            连接并登录               │    │ ← .buttonStyle(.glassProminent)
│  └────────────────────────────────────┘    │
└────────────────────────────────────────────┘
```

**步骤 1：地址输入与自动探测**
- 自动规范化用户输入：去除首尾空白、去除尾部 `/`、若误填 `/api/v1` 后缀自动剥离并提示；缺协议时内联提示补全 `https://` 或 `http://`。
- 若使用非回环明文 `http://`（非 `localhost` / `127.0.0.1` / `::1`），显示轻量提示：`当前为明文 HTTP 连接，建议仅在受信任局域网或 VPN 中使用。`（不阻断连接）。
- 点击「检测服务器」（或在编辑完地址失焦且 URL 合法时）并发请求 `GET /api/v1/system/health`（超时 `8s`，支持取消）与 `GET /api/v1/auth/me`：
  - 成功展示青绿状态芯片：`服务在线 · v<version> · 免登录模式` 或 `口令保护模式`。
  - 地址变更时重置探测结果与已输入凭据错误态。

**步骤 2：三模式鉴权呈现**

| 模式 | 判定条件 | 表单内容 | 凭据存储与请求约束 |
|---|---|---|---|
| **① `local` 免密模式** | `health.auth_mode == "local"` | 无需密码框，显示说明：`当前服务器已启用本机免登录模式。` 若 `auth/me` 返回 `non_loopback_warning == true`，嵌入暖琥珀横幅：`免登录模式检测到非本机访问。通过局域网或反向代理访问时，请启用管理员口令。` 主按钮：`进入档案库`。 | 仅保存服务器元信息（UUID、名称、规范化 Base URL），无凭据写入 Keychain。 |
| **② `password` — 管理员密码登录（默认 · 完整功能）** | `health.auth_mode == "password"`，默认选中左段 | `SecureField`「管理员口令」（附眼形显隐切换，最大 `4096` 字符，提交发出请求后**立即清空**内存字符串变量）+ 副文：`支持全部管理能力，包括告警推送通道与 API Key 管理。` 底部折叠披露 `忘记口令？`：`请在部署配置中更新 DY_VAULT_ADMIN_PASSWORD_HASH，然后重建容器。` 主按钮：`登录`（请求中 `正在登录…`）。 | 调 `POST /api/v1/auth/login`（须携带与服务器 `(scheme, host, effective_port)` 一致的 `Origin` 头以满足后端同源校验）；将下发的 `HttpOnly` 会话 Cookie 按服务器 UUID 加密持久化至 Keychain（禁用共享 `HTTPCookieStorage.shared` 串库）。 |
| **③ `password` — API Key 连接（轻量连接）** | `health.auth_mode == "password"`，切换至右段 | `SecureField`「API Key」（占位符 `dyv_…`，显隐切换 + `粘贴` 按钮）+ **权限差异提示卡**（中性/轻琥珀底色）：<br>• ✅ 支持浏览/刷库、单链归档、同步任务、下载重试、事件已读、离线导入、账号与 Cookie 管理、全局参数设置。<br>• 🔒 **告警推送通道**与 **API Key 管理**为只读（需管理员密码会话）。<br>主按钮：`验证并连接`（携 `Authorization: Bearer dyv_<token>` 调用 `GET /api/v1/system/stats` 校验有效性）。 | 存入 Keychain（按服务器 UUID 隔离）。**严禁**将 Cookie 或 API Key 写入 URL Query Parameter（含 SSE 与媒体流 `AVURLAsset`）。 |

### 3.2 连接与登录错误态矩阵

| 失败场景 | 提示等级 | 主文案 | 折叠详情 / 恢复动作 |
|---|---|---|---|
| 无法解析域名 / 拒绝连接 / 超时 | `danger` | `无法连接到该服务器，请检查地址、端口与网络连通性。` | 展示脱敏底层错误原因 + `重试检测` |
| TLS / 证书不受信任 | `danger` | `HTTPS 安全连接建立失败，请检查服务器证书配置。` | 提示局域网可检查受信任根证书或改用 VPN / 有效证书 |
| HTTP 404 或响应体缺少 `status`/`auth_mode` | `danger` | `该地址不是有效的 dy-vault 服务。` | 提示核对反向代理路径（需指向根路径，而非子 API 路径） |
| HTTP 401（口令登录） | `danger` | `管理员口令错误，请重试。` | 自动清空口令并重新聚焦输入框 |
| HTTP 401（API Key） | `danger` | `API Key 无效或已被吊销，请核对后重试。` | 保留输入框方便替换 |
| HTTP 429（`AUTH_RATE_LIMITED`） | `warn` | `登录失败次数过多，请稍后再试。` | — |
| HTTP 403（同源校验未通过） | `danger` | `同源校验未通过，请核对访问地址与反向代理配置。` | 折叠披露：`经反向代理访问时，请核对转发协议与 DY_VAULT_TRUSTED_PROXIES。` |
| 运行中会话过期（401） | `warn` Sheet | 弹出非破坏性 **「会话已过期，请重新验证」Sheet**，保留当前页面栈 | 直接输入口令（或切换 API Key / 切换其他服务器），恢复后自动重连 SSE 并刷新当前视图 |

### 3.3 多服务器管理 Sheet（`ServerManagerSheet`）

- **唤起入口**：iPad/macOS Sidebar 顶部品牌切换卡、`⇧⌘S`、iPhone 账号切换 Sheet 底部 `切换服务器`、设置页「外观与服务器」分区。
- **列表内容**（按最近使用排序）：每行展示自定义名称（缺省显示 Host + 非默认端口）、Base URL 副文、认证模式胶囊（`免密` / `密码会话` / `API Key`）、服务端版本 `vX.Y.Z`、当前活跃蓝勾、上次在线状态点。
- **支持操作**：
  - 点击行：切换活跃服务器（触发 §2.1 上传守卫与状态重置）。
  - 顶部 `+ 添加服务器`：复用两步连接引导表单（Sheet 内 push）。
  - 编辑（iOS 左滑 `编辑` / macOS 右键或行尾 `…`）：修改备注名、更新地址、**切换认证模式**（如从 `API Key` 升级为 `管理员密码登录`）或重新探测版本。
  - 删除（破坏性红色，二次确认 Dialog）：`移除「<名称>」将清除本机保存的登录凭据与封面缓存，不会影响服务器上的任何归档数据。` 若删掉的是最后一台服务器，关闭 Sheet 并回到首次启动引导页。

---

## 4. Web 模块的原生界面与交互规范

### 4.1 ① 概览仪表盘（`DashboardView`）

- **数据源**：`GET /api/v1/system/dashboard?account_id=<id?>&days=<14|30>&tz_offset_minutes=<offset>`（支持下拉刷新 `.refreshable` 与 SSE 联动防抖失效刷新）。
- **栅格布局**（全部卡片使用不透明 `vaultCard` + `cornerRadius: 20` + `0.5pt` `borderSubtle`，**无玻璃底**）：
  - 宽屏（容器宽 `≥ 960pt`）：12 列比例网格 — 第 1 行 `归档总览 (7) + 归档状态 (5)`；第 2 行 `归档趋势 (7) + 存储空间 (5)`；第 3 行 `来源分布 (5) + 账号健康与近期同步 (7)`。
  - 中屏（`680–959pt`）：双栏等宽 `6 : 6`。
  - 窄屏 / iPhone（`< 680pt`）：单列 `LazyVStack(spacing: 12)`，按重要性顺序：`归档总览 → 归档状态与需关注 → 归档趋势 → 存储空间 → 账号健康与近期同步 → 来源分布`。

| 卡片模块 | 视觉构成与 Swift Charts 规范 | 交互与空态细节 |
|---|---|---|
| **1. 归档总览 Hero** | • 顶栏：`归档总览` + 动作组（`立即同步` 快速 `SyncMenu`；`downloads.manual_attention > 0` 时显示朱红软底胶囊 `重试失败 (N)`；`+ 单链归档` 次级胶囊）。<br>• 主体（`width < 360pt` 环形图自动居中堆叠）：左侧 **`120×120pt` Swift Charts 环形图**（`SectorMark(angle: .value("数量", count), innerRadius: .ratio(0.78), angularInset: segments.count > 1 ? 2 : 0)`，`cornerRadius: 3`），4 段顺序与着色：`okDot`（已归档）、`progressDot`（下载中+排队）、`warnDot`（部分完成）、`dangerDot`（失败）；底轨 `chartTrack`。中心叠加 `XX%`（`eligible = max(0, total_works - metadata_only_works)`，为 0 显示 `—`）+ `完成率`。<br>• 右侧 **2×2 KPI 快捷瓷砖**（等宽大字 + 标签，macOS 悬停染对应 `toneBg`）：① `已归档`（`okText`）② `下载 / 排队`（`progressText`）③ `失败 / 需关注`（`dangerText`）④ `失效已留存`（`preservedText` 暖琥珀金）。<br>• 底部 **活跃进度条**（仅活跃下载或运行中列表同步显示）：`vaultSurfaceSubtle` 圆角 `14pt` 条，脉冲蓝点 + 摘要 + `已下 / 总字节 · 速率` + `4pt` 线性进度条。 | • 点击 4 项 KPI 携带 `selectedAccountID` 分别跳转：作品库 `archive_status=archived`、任务台队列 `active`、任务台队列 `issues`、已失效专区。<br>• 多账号全部视角点击 `重试失败 (N)` 弹选账号 `Menu`（非活跃或已有 `retry_downloads` 任务者禁用）。<br>• **空库 Hero**（无账号且 `total_works == 0`）：`archivebox` 图标 + `档案库还是空的` + `添加抖音账号来同步点赞和收藏，或从本地文件开始归档。` + 主 CTA `添加账号` / 次 CTA `本地导入`。 |
| **2. 归档状态与需关注** | • 上半区：2×3 紧凑计数网格（`archived`、`downloading`、`pending`、`partial`、`metadata_only`、`failed`），每格含 `6pt` 状态点 + 标签 + 右对齐 `.monospacedDigit()` 计数。<br>• 分割线下 `需要关注`：右上 `downloads.attention_total > 0` 时显示 `查看全部 (N) ›`；最多展示 3 行，每行含单行截断标题（空回退 `作品 <aweme_id>`）、`<资产角色> · <状态>`（`账号暂停` / `已耗尽` / `过期` / `失败`；超窄屏隐藏资产角色前缀）、行尾操作按钮。 | • 点击任意 6 态瓷砖跳作品库对应 `archive_status`。<br>• 需关注行尾：若所属账号未归档且 `auth_status != .active`，显示 `更新 Cookie`（`session_expired`）或 `恢复账号`；否则显示 `重试`（已归档/无活跃账号时禁用并附 tooltip 说明）。<br>• 列表为空但 `scheduled_retry > 0` → `N 个下载等待自动重试。`；`attention_total == 0` → 青绿勾号 `当前无失败或过期下载`。 |
| **3. 归档趋势（14 / 30 天）** | • 顶栏：`归档趋势` + 原生分段 `Picker`（`14 天` / `30 天`）。刷新中图表区 `opacity(0.65)` 不闪白。<br>• 图例：`● 已归档`（`chartVideo`） · `● 新发现`（`chartDiscovered`）。<br>• **Swift Charts 组合图**（高 `180pt`）：<br>  1. `BarMark`（`discovered`，宽度 `.ratio(0.48)`，顶部 `cornerRadius: 3`，色值 `chartDiscovered`）<br>  2. `AreaMark`（`archived`，`.interpolationMethod(.monotone)`，线性渐变 `chartVideo.opacity(0.25) → 0.02`）<br>  3. `LineMark`（`archived`，`.interpolationMethod(.monotone)`，`lineStyle: .init(lineWidth: 2.3, lineCap: .round)`，色值 `chartVideo`）<br>• Y 轴左侧紧凑数字（`formatCompact`），虚线网格；X 轴 4–5 个 `MM/dd` 标签。 | • `.chartXSelection(value: $selectedDate)`：iPhone 长按拖动选日（跨日触发 `.selection` 触觉反馈），macOS 指针悬停跟随；选中日绘制 `RuleMark` 竖线 + 空心描边蓝点 + 自适应左右翻转的浮动详情卡（日期、`已归档 N`、`新发现 M`）。<br>• 区间内全为 0 显示居中空态 `这段时间还没有发现或归档作品。`。 |
| **4. 存储空间** | • 顶栏：`存储空间` + 右对齐等宽总字节 `total_size_bytes`。<br>• 水平分段占用条（高 `13pt`，段间 `2pt`，胶囊圆角，每非零段 `minWidth: 4pt`）：`video` / `image_album` / `live_album` / `unknown` 四色。<br>• 2×2 图例（`unknown` 为 0 时隐藏）：色点 + 名称（`unknown` 显示 `其他`）+ 体积 + 选中/悬停时显现占比（1 位小数）。<br>• 编码摘要行：`编码 · H.264 N · HEVC N · 其他 N`（仅展示 `> 0` 的桶）。<br>• 底部 **媒体库卷水位条**（`library_total_bytes > 0` 时展示）：`4pt` 细条，正常 `progressDot`，当 `library_free_bytes < min_free_disk_mb * 1_048_576` 转 `warnDot` 琥珀并附文案 `媒体库卷可用 XX / 共 YY` + `调整阈值` 跳转链接。 | • iOS 点按 / macOS 悬停分段条或图例项高亮对应分类，其余段淡化至 `opacity(0.30)` 并显示百分比；再次点按取消高亮。 |
| **5. 来源分布 & 作品类型** | • `来源分布` 5 行：`点赞`、`默认收藏`、`收藏夹`、`手动入库`、`本地导入`。每行：标签 + `4pt` 相对最大值比例条（`chartVideo`）+ 计数（单账号视角下 `本地导入` 显示 `跨账号`）。<br>• 分割线下 `作品类型`：`8pt` 分段条 + 水平流式可点计数芯片（`视频 N`、`图文 N`、`实况 N`，`unknown > 0` 才显示 `其他 N`）。 | • `收藏夹` 跳收藏夹列表；`本地导入` 清除 `account_id` 跳全账号导入视图；其余来源与类型携带 `selectedAccountID` 跳作品库。 |
| **6. 账号健康 & 最近同步** | • `账号健康`：当前视角非归档账号按异常优先级排序，默认展示前 3 条，超出用 `DisclosureGroup("其余 N 个账号")` 折叠；每行含 `AccountBadge`、状态点+文案、非 `active` 快捷按钮（`更新 Cookie` / `处理`）。<br>• `最近同步`：最多 5 条任务，每行状态点 + 范围名（全部账号多账号视角附 `· <账号名>`）+ `formatJobSummary` 单/双行摘要 + 相对时间 + `chevron.right`。 | • 点击任务行携带视角直达任务台历史区并展开高亮对应 `job_id`。<br>• 无在用账号 / 无同步记录显示清晰单行 muted 空文案。 |

---

### 4.2 ② 作品库 & 已失效专区（`LibraryView`）

- **数据源**：`GET /api/v1/works`（原生列表采用 **`cursor` 游标分页**，`page_size` 默认 iPhone `24` / iPad & macOS `36`，严禁同时传 `page` 与 `cursor`；切换筛选、排序或 `account_id` 时丢弃旧 `next_cursor` 从头拉取）。
- **页头区**：
  - 标题：`作品库`（已失效专区预设进入可标 `已失效专区`，收藏夹内标收藏夹名）+ 统计副文（`N 条 · XX GB`，macOS `.help()` tooltip 显示 `/library 剩余 XX · /data 剩余 YY`）。
  - 快捷异常胶囊（非收藏夹内）：`activeCount > 0`（`pending + downloading + partial`）显示 `N 项处理中`（点击弹 Popover 按细分状态过滤）；`failedCount > 0` 显示 `N 项失败` 红胶囊一键过滤。
  - **显眼「沉浸式刷库」入口胶囊**：图标 `play.rectangle.on.rectangle.fill` + 文案 `刷库`（宽屏 `沉浸式刷库`），采用 `.buttonStyle(.glass).tint(VaultColors.accent)`；当当前结果集 `total > 0` 时启用，点击携带当前全部筛选条件、排序及首个可见作品直接进入 §5 沉浸式刷库。
- **悬浮 Liquid Glass 筛选条**（`GlassEffectContainer(spacing: 8)`，置于顶部安全区插槽 `.safeAreaInset(edge: .top)` 并配合 `.scrollEdgeEffectStyle(.soft, for: .top)`）：
  1. **主行**：
     - 账号视角选择器（非收藏夹内且 `showAccountContext` 时显示）。
     - 来源分段胶囊（iPhone 支持水平无滚动条滑动，左右柔和边缘）：`全部` | `点赞` | `收藏` | `手动` | `导入` | `🛡 已失效`。
       - **选中 `已失效`**：切换 `availability = .unavailable`（默认排序自动变为 `disappeared_desc`），该胶囊应用暖琥珀金 `.tint(VaultColors.preservedDot.opacity(0.24))` 与 `preservedText`。
       - **单账号 + `导入` 联动**：在单账号视角点按 `导入` 时，自动切换 `selectedAccountID = nil`（若原排序为 `source_order` 则清除），并弹出中性 Toast `已切换至全部账号视角，显示本地导入作品。`；若经外部链接/状态同时持有 `account_id` 与 `source=local_import`，显示 §6.1 专属互斥空态而非发无效查询。
     - 右侧控制组：`归档状态` `Menu`（全部 / 已归档 / 下载中 / 排队中 / 部分完成 / 仅元数据 / 失败）、`排序` `Menu`（6 种排序）、`筛选` 玻璃胶囊按钮（`slider.horizontal.3`，带次级已选计数数字，计数为 `work_type`、`codec`、`author_sec_uid`、`published_from`、`published_to`、`include_removed_relations == false` 之和）。
  2. **6 种排序与 `source_order` 禁用规则**：
     - `first_seen_desc`（最近发现 — 普通库默认）
     - `published_desc`（最新发布）
     - `published_asc`（最早发布）
     - `disappeared_desc`（最近失效 — 已失效专区默认）
     - `size_desc`（体积最大）
     - `source_order`（源列表顺序 — 收藏夹内且未叠加 `source` 时默认；**仅在** `!needsOrderAccount && source != .local_import && (collectionId != nil) != (source != nil)` 时可选，否则禁用并展示原因：`本地导入无源列表顺序` / `请先选择单个账号` / `需选单一来源或收藏夹`）。
  3. **失效原因细分二级玻璃条**（仅进入已失效状态时以动画滑出）：`全部失效` | `列表消失` | `上游已删` | `已设私密` | `日常过期` | `访问受限` | `状态未知`。
  4. **已激活筛选 Chips 条**（存在任意激活词/状态/次级筛选时显示）：蓝色 `accentSoft` 胶囊逐项列出（`搜索 · xxx`、`作者 · <昵称>`、`发布起日 yyyy-MM-dd`、`仅源列表仍存在` 等），点 `×` 单项移除，末尾文本按钮 `重置`。
- **高级筛选 Sheet（iPhone） / Popover（iPad & macOS，宽 `380pt`）**：
  - `作品类型` Picker（全部 / 视频 / 图文 / 实况 / 未知）与 `视频编码` Picker（全部 / H.264 / HEVC (H.265) / 其他视频编码）。
  - **作者远程搜索选择器**：iPhone 内 push / macOS 展开列表，实时 220ms 防抖请求 `GET /api/v1/authors?q=&account_id=`，顶部固定 `全部作者`，行内显示昵称、`@unique_id`、`<N> 已归档`、选中蓝勾；`sec_uid == nil` 行禁用并提示 `该作者暂无可用于筛选的 sec_uid`。
  - `发布起日` / `发布止日` 可清除 `DatePicker`（互斥 `in: ...dateTo` / `in: dateFrom...`，倒挂时内联琥珀警告 `发布止日必须在起日之后。`）。
  - `Toggle("包含源站已移除关系")`（默认 `true`；脚注 `关闭后仅显示当前仍在抖音列表中的作品。`）。
  - 底部 `重置` 与 `完成` 按钮。
- **新归档到达提示胶囊**：收到 SSE `work.archived` 时，若用户在顶部 `offsetY <= 300pt`（或处于单账号/收藏夹视角）直接防抖刷新；若已下滑浏览，在筛选条下方悬停弹出单个玻璃胶囊 **`有 N 条新归档作品 · 点击刷新`**，点击滚回顶部并刷新。
- **响应式封面网格断点**（使用 `LazyVGrid`，底卡**严禁**加 `.glassEffect()`）：

| 设备 / 窗口内容宽度 | 列数 | 列/行间距 | 水平页边距 |
|---|---|---|---|
| iPhone（`< 600pt`） | **2 列** | `10pt` | `12pt` |
| iPad 竖屏 / 分屏（`600–899pt`） | **3 列** | `14pt` | `16pt` |
| iPad 横屏（`900–1199pt`） | **4 列** | `14pt` | `20pt` |
| macOS 常规（`1000–1399pt`） | **3–4 列** | `16pt` | `24pt` |
| macOS 宽屏（`1400–1799pt`） | **5 列** | `16pt` | `24pt` |
| macOS 超宽屏（`≥ 1800pt`） | **6 列** | `16pt` | `24pt` |

- **作品卡片（`WorkCard`）内部规格**：
  - 外框：`vaultCard` 纯实底 + `0.5pt` `borderSubtle`（macOS hover 切 `borderStrong` + 轻微阴影 `radius: 6, y: 2`）+ 连续圆角 `14pt`（iPhone）/ `16pt`（iPad/macOS）。
  - **封面区**（固定 `aspectRatio(3/4)`，优先 `cover_thumb_url`，失败回退 `cover_origin_url`，再失败显示 `mediaPlaceholder` 占位图 + `封面等待下载` 或 `暂无封面快照`）：
    - 宽屏作品（`primary_width / primary_height > 1.25`）：底层同图缩放 `1.12×` + `blur(radius: 18)` + `brightness(-0.35)`，前景 `.scaledToFit()`。
    - 顶部/底部渐变 scrim（高 `44pt`，仅在对应区域有角标时渲染）。
    - **封面药丸（恒暗半透明实底，非 `.glassEffect()`，单卡严格控制 `≤ 2` 枚）**：
      - 左上角（二选一）：`preserved` → 暖琥珀金 `shield.checkered 已留存`；`stub`（`is_stub || metadata_only`）→ 虚线描边 `archivebox 仅元数据`。
      - 右上角（优先状态）：`pending` 排队 / `downloading` 下载中（脉冲蓝点）/ `partial` 部分 / `failed` 失败；当**无**异常状态且左上角空闲时，若视频为 `HEVC` 或 `VVC`，可按紧凑冷紫灰 `overlayCodecText` 显示编码药丸（`HEVC` / `VVC`）。
      - 右下角（当左上与右上同时被占用时隐藏）：胶囊显示 `formatDuration(duration_ms)`（视频）、`photo.on.rectangle N`（图文）或 `livephoto N`（实况）。
    - 底边进度条：`archive_status ∈ {downloading, pending}` 且 `DownloadProgressStore` 有记录时，封面最底边紧贴 `3.5pt` 进度条（未知总字节时用柔和扫光动效）。
  - **标题与元信息区**（`padding: 10pt`，垂直间距 `6pt`）：
    - 标题：2 行固定高度（`lineLimit(2, reservesSpace: true)`），缺省回退 `is_stub ? "上游已失效（无正文快照）" : "无文案作品"`。
    - 元信息行：`20pt` 圆形头像（缺头像取昵称首字 + `accentSoft` 底）+ 昵称单行截断 + 右对齐短日期（`MM-dd`，跨年 `yyyy-MM-dd`）。
  - **右键 / 长按 `contextMenu`**：`查看作品详情`、`从此处沉浸式刷库`、`复制作品 ID`、`在抖音打开原作品`（仅通过 `trustedShareUrl` 校验）、`重试下载`（仅 `failed/partial/pending` 且 `!is_local_id`）。

---

### 4.3 ③ 作品详情 & 恒暗媒体舞台（`WorkDetailView`）

- **数据源**：先用列表 `WorkSummary` 瞬间渲染封面、标题与作者骨架，同时拉取 `GET /api/v1/works/{work_id}`；监听 SSE `work.archived`、`download.updated`、`account.status_changed`（当归属账号或存在 `scheduled`/`paused_account` 重试资产时防抖刷新）。
- **自适应容器**：
  - **macOS / iPadOS 宽屏（`width >= 900pt`）**：主舞台铺满内容区（`.environment(\.colorScheme, .dark)`，底色 `vaultMediaStage`，加 `.backgroundExtensionEffect()`），右侧挂载原生 **`.inspector(isPresented: $showInspector)`**（宽 `min: 340, ideal: 400, max: 480`，默认展开，`⌥⌘I` 切换）。
  - **iPhone / iPad 窄分屏**：隐藏底部 TabBar 的全屏详情页；上半区（约 `54%` 高度，横屏视频或用户收起抽屉时可全屏展开）承载恒暗媒体舞台，下半区为 `.sheet` / 上滑抽屉（`.presentationDetents([.fraction(0.46), .large])`，支持下拉展开舞台并附悬浮 `详情` 玻璃胶囊重新呼出）。
- **媒体鉴权加载**：`AVURLAsset` 与 `AsyncImage` 封装自定义认证 loader（Session Cookie 或 `Authorization: Bearer dyv_<token>` 经 HTTP Header 注入，支持 `Range` 含 `bytes=0-1` 探测与强 `ETag` 缓存），**严禁**将凭据写入 URL Query。

#### 4.3.1 恒暗媒体舞台 4 种内容态

1. **视频播放器（`video_primary.status == .ready`）**：
   - 使用 `AVPlayer` 搭配轻量自定义 Liquid Glass 叠层控制（`Glass.clear.interactive()`，置于底部 `100pt` 暗 scrim 上，播放 3s 无操作自动淡出，单击切换显隐；双击中心播放/暂停）。
   - 控制条构成：播放/暂停、可拖动时间轴（含缓冲段轨 + 拖拽悬浮时间气泡）、`当前 / 总时长`（`.monospacedDigit()`）、倍速 `Menu`（`0.5×`、`0.75×`、`1.0×`、`1.25×`、`1.5×`、`2.0×`）、静音开关（macOS 悬停展开竖直/水平音量滑块）、画中画（PiP）、全屏按钮（`F`）、导出/分享原文件按钮（`/api/v1/media/{id}/download` 流式落盘临时文件后调系统 `ShareLink` / macOS `NSSavePanel`）。
2. **VVC / H.266 及不可播编码降级卡**：
   - 触发条件：预检识别 `bytevc2` / `vvc` / `h266` / `vvc1` / `vvi1` 且设备 `VTIsHardwareDecodeSupported` 返回 `false`（或 `AVAsset.loadTracks` 判定 `isPlayable == false`），或运行时 `AVPlayerItem.status == .failed` / `presentationSize.width == 0`。
   - 视觉：全幅模糊暗化封面背板（`blur: 24, brightness: -0.45`）+ 居中恒暗圆角卡片（`maxWidth: 420pt`，`reduceTransparency` 时用 `#181B23` 实底）：冷紫灰 `film` 图标 + 标题 **`当前设备无法直接解码此视频编码`** + 说明（VVC 提示：`这是 ByteVC2（VVC / H.266）视频。请导出原文件，使用支持 VVC 的 IINA、VLC、mpv 或 Infuse 播放。`；其余提示：`原始文件已保存在本地，可导出后使用 VLC 或 IINA 等播放器播放。`）+ 冷紫灰等宽技术行（`codec · W×H · fps · bitrate · gear_name · size`）+ 主按钮 **`导出 / 分享原文件`**（macOS 另提供 `在外部应用中打开`）+ 次按钮 **`仍尝试系统播放`**（仅预检拦截时出现）。
3. **图文与实况相册（`image_album` / `live_album`）**：
   - 幻灯片区：`image_slide` 按 `sort_order` 升序；iOS 用横向分页手势，macOS 两侧叠加 `Glass.clear.interactive()` 左右圆形翻页按钮（首/末张禁用）。
   - 缩放与平移：iOS 支持双指 `MagnifyGesture`（`1.0×`–`4.0×`）与双击切换 `1.0×` / `2.0×`，放大态可单指拖移；macOS 支持捏合手势、滚轮（`⌃`/按住缩放或未放大时向上放大）、`⌘+`/`⌘-`/`⌘0`、`F` 与拖拽平移。切换幻灯片或启动实况时自动重置缩放为 `1.0×`。
   - 右上悬浮 `GlassEffectContainer(spacing: 8)`：
     - **实况 `LIVE` 按钮**（当前张存在同 `sort_order` 的 `live_photo_video` 时出现）：`livephoto` + `实况 LIVE`。激活态切换暖琥珀金 `.tint(VaultColors.preservedDot)` 并循环播放视频；解码失败显示 `实况无法播放` 并并列展开 `导出实况原文件` 胶囊；资产未就绪禁用并显示 `实况 · <状态>`。
     - **缩放切换按钮**：`plus.magnifyingglass` / `minus.magnifyingglass`。
   - **底部缩略图条**（高 `58pt`，底色 `mediaStage`，`0.5pt` 顶分割线）：`44×44pt` 圆角 `8pt` 横向滚动，当前张 `2pt` `accent` 边框并自动滚入视野；含实况片段的缩略图右下角绘制 `7pt` 暖琥珀圆点（`overlayPreservedIcon`）。
   - **BGM 独立悬浮玻璃音频条**（存在 `ready` 的 `audio_bgm` 时置于缩略图条上方浮起 `10pt` 或紧贴底部，胶囊 `Glass.clear.interactive()`，循环播放）：播放/暂停按钮 + `music.note` + `<歌曲名> — <作者>` 截断 + 可拖放进度滑块 + `mm:ss / mm:ss` + 静音按钮（`M`）+ 导出 BGM 按钮。
   - **BGM × 实况 `LIVE` 静音联动规则**：
     - 实况播放器的 `isMuted` 始终遵循：`livePlayer.isMuted = isBgmPlaying || isGlobalMuted`。
     - 当用户在实况播放中开启 BGM 时，实况**立即自动静音**避免双轨混响；当 BGM 暂停且未全局静音时，实况平滑恢复原声。
4. **存根 / 排队 / 下载中 / 失败降级舞台**：模糊封面背板 + 居中说明卡，展示状态标题（`仅元数据存根` / 资产状态 / 归档状态）、`last_error` 文本、`pending`/`downloading` 实时字节与速率条；若 `has_raw_tombstone == true` 显示 `查看失效存根 JSON`（点击自动切至检视栏 `文件与详情` 并展开 `tombstone`）；若 `primary.status == .failed && !is_local_id` 显示重试账号选择器与 `重试下载`。

#### 4.3.2 右侧 / 底部检视栏（`WorkInspectorView`）

- **顶栏**：左侧 `↑` 上一条 / `↓` 下一条按钮 + `current / total` 位置指示（`.monospacedDigit()`）；右侧 `沉浸式刷库` 跳转按钮、`safari` 在抖音打开原作品（仅 `trustedShareUrl` 通过时显示）、关闭/折叠按钮。
- **双 Tab 分段 `Picker(.segmented)`**：`概览` | `文件与详情`（任意资产 `status == .failed` 时右侧叠加 `6pt` 朱红圆点）。切换后重置滚动至顶部。
- **Tab 1 — `概览`（按从上到下顺序）**：
  1. **失效保护横幅**（`preserved`：`shield.checkered` 暖琥珀金框 — `<具体失效原因> · 已留存` / `本地媒体与快照不受影响，可离线查看。` + 失效时间）或 **`仅元数据存根` 虚线中性横幅**。
  2. **资产异常提醒横幅**（区分 `N 个必需资产失败`、`M 个可选资产失败`〔`cover_thumb`、`author_avatar` 及视频的 `audio_bgm`〕、`K 个待下载` + 非本地作品的账号选择器与 `重试归档`）。
  3. **作者信息卡**：`42pt` 圆形头像 + 昵称 + `@unique_id · ip_label` + 签名（默认 `lineLimit(2)`，点击展开/收起）+ 右侧 `查看作者` 按钮（携带 `selectedAccountID` 跳作品库 `author_sec_uid`）。
  4. **完整文案**：保留原始换行，启用 `.textSelection(.enabled)`，空文案显示 `无文案作品`。
  5. **可点话题芯片**：流式横排 `#话题`，默认最多 6 个，超出显示 `+ 展开其余 N 个` / `收起`；点击去除前导 `#` 跳作品库搜索 `q`。
  6. **音乐摘要行**：`music.note` + 标题与作者（非空时展示）。
  7. **互动指标 4 格条**（`vaultSurfaceSubtle` 圆角 `14pt`，4 列等宽）：`点赞`、`评论`、`收藏`、`分享`，紧凑中文数（`1.2万` / `1.1亿`）+ `.monospacedDigit()`，macOS hover / iOS 点击弹出精确千分位数字与 `最近有效抓取 · <完整时间>`。
  8. **所属来源与收藏夹**：多账号或含归档账号时前缀 `AccountBadge`；已移出关系标 `· 已移出`，已移除收藏夹或成员标 `· 只读快照`；默认最多 6 项可展开；`本地导入` 与收藏夹项可点跳转。若 `has_import_source == true`，下方附 `查看导入原始元数据 →`。若 `share_url` 非受信任抖音域名，仅作不可点纯文本展示。
  9. **归档时间键值表**：`发布`、`归档`、（可选）`失效`（完整本地时间）。
  10. **可折叠 `归档记录与变更历史`**（副标 `N 条快照`）：`首次发现` / `最近确认` + 左侧竖线时间线（`initial` 首次归档 / `metadata_changed` 元数据变更 / `availability_changed` 可用状态变更 / `tombstone` 失效存根）；`metadata_changed` 支持内联展开查看该快照的作者昵称与正文，并提供切换开关对比相邻快照的新增/删改文本高亮（绿底新增 / 删除线淡红旧文）。
- **Tab 2 — `文件与详情`**：
  1. **技术事实表**：`作品 ID`（一键复制 + `is_local_id` 时注 `（本地生成）`）、`类型`、`画质`（`W×H · fps · 编码全称`）、`时长`、`总大小`。
  2. **资产清单**（按 `video_primary → image_slide → live_photo_video → audio_bgm → cover_origin → cover_thumb → author_avatar` 及 `sort_order` 排序；有失败且非本地时标题栏右侧附重试账号选择器）：每张采用 `vaultSurfaceSubtle` 非玻璃卡片（圆角 `11pt`，`padding: 10pt`），包含角色名（`sort_order > 0` 附 `#001`）、文件体积、`DownloadRetryMeta` 实时重试胶囊（含每秒倒计时与 `第 x/y 次`）、下载中实时进度条、就绪态 `arrow.down.circle` 导出原文件按钮、失败态 `立即重试` 按钮，以及折叠 `校验与参数`（状态、是否可选资产、MIME/分辨率/音视频编码/码率/帧率/gear_name、`rel_path` 一键复制、`SHA-256` 首尾 8 位缩写+完整复制、`error_code`、`last_error`）。
  3. **折叠 `高级标识与存储路径`**：归档状态、可用状态、上游原因、存根、主码率、`storage_rel_dir` 一键复制。
  4. **折叠 `原始快照 JSON` 检视器**（懒加载 `GET /api/v1/works/{work_id}/raw?variant=` 并按变体内存缓存）：
     - 4 变体分段 `Picker`：`最新 (latest)` | `首次 (initial)` | `失效存根 (tombstone)` | `导入原文 (import_source)`（仅 `has_import_source` 为真时显示，不可用变体禁用并提示 `此快照暂无文件`）。
     - **工具栏**：关键词搜索框（实时高亮匹配键/值，自动展开匹配路径祖先，显示 `m / n` 命中计数与 `↑/↓` 跳查）、`树形 / 原文` 切换、`展开全部 / 收起至 2 层`、`复制 JSON`、`导出 JSON`（文件名 `<aweme_id>_raw_<variant>.json`）。
     - **渲染与性能保护**：等宽字体带右对齐行号与 §1.4.2 5 色语法高亮；默认展开 `depth < 2`；数组长度 `> 20` 自动按 `0–19` 分段折叠；嵌套 `depth >= 100` 内联序列化；UTF-8 体积 `> 512 KiB` 自动退化为纯原文只读滚动视图并提示 `文件超过 512 KiB，使用原文预览。`。

---

### 4.4 ④ 自定义收藏夹（`CollectionsView`）

- **数据源**：`GET /api/v1/collections?account_id=<id?>`。
- **页头**：`收藏夹` + 副文 `<N> 个〔· <M> 只读〕` + `SyncMenu`（同步全部收藏夹 / 按账号选增量或深度对账）。
- **悬浮玻璃工具条**（`GlassEffectContainer`）：
  - 账号视角选择器（`showAccountContext` 时）。
  - `按账号分组` Toggle（仅多账号且处于全部账号视角时出现，持久化于 `@AppStorage("dy_vault_collections_group")`）。
  - 状态 3 段 `Picker`：`全部` | `源站存在` | `已移除快照`。
  - 名称本地即时筛选搜索框（`筛选收藏夹名称`，不区分大小写）。
- **响应式 1:1 拼贴卡片网格**（iPhone 2 列 / iPad 3–4 列 / macOS 3–5 列，非玻璃 `vaultCard`，分组模式按 `account_id` 呈现 `AccountBadge` 区块标题）：
  - **四宫格智能拼贴封面**（`aspectRatio(1)`，缝隙 `2pt`，最多取 `cover_thumb_urls.prefix(4)`）：
    - `0` 张：`mediaPlaceholder` + `folder` 图标。
    - `1` 张：全幅 `.scaledToFill()`。
    - `2` 张：左右 50% / 50% 均分。
    - `3` 张：左 1 占满整高（50%×100%）+ 右 2 上下均分（50%×50%）。
    - `4` 张：`2×2` 均分四宫格。
    - `state == .removed_from_source`：封面施加 `.saturation(0.6).brightness(-0.10)` 视觉柔化。
  - 封面药丸（恒暗半透明，非玻璃）：左上 `archivebox 只读快照`（已移除源夹）、右上暖琥珀金盾牌 `<unavailable_works>`（`> 0` 时）。
  - 底部信息区：收藏夹名（单行截断）、全部账号未分组时的 `AccountBadge`、归档覆盖文本 `<archived_works> / <reported_item_count ?? "—"> 已归档` + `3pt` 覆盖率条（`ratio == 1 && !removed` 用 `okDot` 青绿，否则 `progressDot` 蓝）、相对时间（`源夹移除于 …` 或 `同步于 …` 或 `尚未同步`）。
- **夹内视图**（push `LibraryView(collectionId:)`）：导航栏返回 `收藏夹`、标题旁标注条数/账号徽章/`账号已归档 · 只读`/`源夹已移除 · 只读`、顶部简介与覆盖摘要卡（补充异步汇总 `<retained> 失效已留存`）、右上单夹 `SyncMenu`（`同步此夹`：支持 `增量同步` 与 `深度对账`，已移除源夹或归档账号禁用并提示原因）、**默认排序 `source_order`**，顶部同样提供 **`刷库`** 按钮直刷夹内作品。

---

### 4.5 ⑤ 单链归档 Sheet（`IngestSheet`）

- **接口**：`POST /api/v1/works/ingest`（Body `{ account_id, input_text }`）。
- **尺寸与防误关**：iPhone 使用 `.sheet`（`.presentationDetents([.medium, .large])`）；iPad/macOS 使用居中小 Sheet（宽 `480–520pt`）。提交展开链接期间开启 `.interactiveDismissDisabled(true)`。
- **输入态布局**：
  1. **账号状态前置提示**：无活跃账号时显示暖琥珀横幅（提示待配置/已归档/具体 `accountLabels` + `前往账号设置`）并附离线引导 `已有本地视频或 JSON 文件？前往本地导入`；若目标账号正在列表同步，显示中性提示 `列表同步正在运行。单链归档会排入同一账号的任务队列。`；若原视角账号不可用并自动切换至另一活跃账号（`pickActiveAccount`），显示中性说明已切换至 `「<账号名>」`。
  2. **剪贴板抖音链接自动识别横幅**（尊重 iOS 隐私权限）：
     - 打开 Sheet 时在 iOS 调用 `UIPasteboard.general.detectPatterns(for: [.probableWebURL])`（静默无系统弹窗）；命中 URL 模式时，在输入框上方以弹簧动画展示紧凑青绿/蓝色玻璃建议条：`剪贴板中检测到链接`，右侧放原生 `PasteButton(payloadType: String.self)`「一键填入」（不触发多次授权弹窗）；macOS 提供显式「粘贴剪贴板」按钮（读取截断至 `16,384` 字符）。
     - 文本变更匹配 `https?://(?:[\w.-]+\.)?(?:douyin|iesdouyin)\.com(?=[:/\s]|$)` 时，输入框下方出现青绿确认行：`link 已检测到候选链接，提交后由服务端验证。`。
  3. **目标账号 Picker**（`showAccountContext && activeAccount != nil`）。
  4. **多行分享口令输入 `TextEditor`**（高 `108–128pt`，等宽或正文禁用智能引号/拼写检查，上限 `16,384` 字符，占位符：`可直接粘贴整段分享口令，例如包含 https://v.douyin.com/… 的文本`）。
  5. **内联 `ErrorNotice`**（`DISK_SPACE_LOW` 附 `查看存储设置`；`ACCOUNT_*` 附 `处理账号状态` 直达对应账号设置或 Cookie 导入 Sheet）。
  6. **底栏**：左侧 `批量导入本地文件 →`（有活跃账号时）；右侧 `⌘Enter` 提示（macOS）+ 主按钮 **`开始归档`**（`.buttonStyle(.glassProminent)`，提交中 `正在安全展开链接…`）。
- **4 步 SSE 实时追踪态**（提交返回 `IngestView` 后原位切换）：
  - **幂等即时完成**（`already_archived` / `relation_added`）：青绿结果卡（`checkmark.circle.fill` + `作品已在本地完整归档` 或 `已补充「手动入库」来源记录` + 等宽 `aweme_id`），底栏 `继续归档` + 主按钮 `查看作品详情`。
  - **队列追踪**（`queued`，订阅 SSE `job.updated`、`work.archived`、`download.progress`）：
    - 顶行：等宽 `作品 <aweme_id>` + 当前状态胶囊。
    - **4 步水平进度条**：`① 已入队` → `② 抓取元数据` → `③ 下载媒体` → `④ 归档完成`（步骤判定与 `IngestModal.tsx` 保持一致：`complete → 3`，`downloading / assets_downloaded > 0 → 2`，`running → 1`，否则 `0`；已完成步显示蓝/绿勾圆，当前步脉冲高光）。
    - 活跃下载实时字节、速率与线性进度条。
    - 失败/暂停恢复卡：映射 `error_code` 中文说明 + 折叠 `详情`（等宽错误码含复制按钮 + 原文）+ **直达恢复按钮**（`paused_auth` → `更新 Cookie`；`paused_verification` / `ACCOUNT_VERIFICATION_REQUIRED` / `ACCOUNT_PAUSED` / `ACCOUNT_ARCHIVED` → `处理账号状态`；`DISK_SPACE_LOW` → `查看存储设置`）。
    - `succeeded` 但 `metadata_only` 提示：`任务完成，已保存元数据存根。`。
    - 底栏：`后台继续`（终态改为 `关闭`）+ `前往任务台`（定位 `job_id`）+ 终态/完成 `查看作品详情`。

---

### 4.6 ⑥ 本地离线导入（`ImportView`）

- **接口**：`/api/v1/imports/*`（先加载 `GET /config` 获取配额、`/import` 挂载状态与 `supported_extensions`；无需抖音账号）。
- **页头与 3 步引导条**：
  - 页头：`本地导入` + 副标题 `上传文件或扫描挂载目录导入作品` + 右侧 `/library 剩余 XX GB`。
  - 顶置水平 3 步指示条：**`① 选择来源`** → **`② 预检审阅`** → **`③ 导入与结果`**（状态映射：`queued/running/有结果 → 2`，`preview_ready/有候选/预检截断 → 1`，其余 `0`）。
- **步骤 1 — 选择来源**（无激活批次时显示 2 段 `Picker`：`上传文件 / 文件夹` | `扫描服务器目录`〔附 `/import` 绿点已就绪 / 琥珀点未挂载〕）：
  - **上传文件 / 文件夹**：
    - **iOS 选取动作**：3 枚清晰按钮 —— `选择文件`（`.fileImporter` 多选）、`选择文件夹`（`.fileImporter(allowedContentTypes: [.folder])` 递归保留 `relative_paths`）、`从相册选取`（`PhotosPicker` 选取视频/图片/实况，安全流式导出至 App 临时目录后上传，完毕即清理）。
    - **macOS 选取动作**：大面积虚线拖放区（`minHeight: 168pt`，`.dropDestination(for: URL.self)` 支持拖放混合文件与多级文件夹，拖入悬停边框切换 `accent` 实线 + `accentSoft` 底色）+ `选择文件` + `选择文件夹`。
    - **客户端预检规则**（与 `uploadFiles.ts` 一致）：自动过滤并统计系统杂项（`.DS_Store`、`Thumbs.db`、`desktop.ini`、`@EADIR`、`#recycle`、`.git`、`._*`）与重复相对路径；校验路径长度 `≤ 1024`、层级 `≤ 16`、单段 UTF-8 字节 `≤ 255`、禁控制字符/盘符、`supported_extensions`（未命中标 `将忽略`）、单文件 `≤ max_upload_file_mb`、批次总文件数与总字节上限。超限/异常路径展示琥珀警告条及快捷 `移除超限项`、`移除异常路径`、`清空`。
    - 配额摘要：`单文件 ≤ XX · 单批 ≤ N 个 / YY`；选定文件列表（等宽相对路径、体积、扩展名/警告胶囊、单行移除 `×`）；可选 `批次备注`（`≤ 1024` 字符）；主按钮 `上传并智能识别 (N)`。
    - 分片上传态：按 `max_upload_chunk_files` 与 ~256 MiB 目标分片流式 POST（使用 `URLSessionUploadTask` 从临时流文件发包避免内存暴涨，附带 `relative_paths` 与 `last_modified_ms`；非 Bearer 模式下附同源 `Origin` 头）。展示总百分比、线性进度条、已传字节/总字节、已接收文件数、速率与 `取消上传`（取消后自动调用 `POST /batches/{id}/cancel` 清理暂存）。
  - **扫描服务器 `/import` 目录**：
    - 未挂载态（`!directory_scan_enabled`）：空态卡 + `重新检测` + 主按钮 `改用上传文件` + 折叠 `Docker 只读挂载配置指引`（含代码块与一键复制 `- ./import:/import:ro`）。
    - 已挂载态：可编辑相对子路径（前缀等宽 `/import/`，占位符 `留空扫描导入根目录`）+ 可点面包屑条 + `浏览输入路径` + 子目录列表（显示文件夹名、`N 文件 · M 子目录`，点行选中路径、点右端 `进入 ›` 下钻）+ `递归扫描子目录` Toggle（默认开）+ `批次备注` + `开始扫描并识别`。
  - **过渡中间态**：`uploading` 遗留暂存批次显示 `StagedUpload` 卡（`识别已接收的文件` / `取消上传` 二次确认）；`scanning` 显示 `ImportScanning` 卡（不定长进度条、SSE `import.progress` 实时 `current_stage` / `scanned_entries` / `scanned_files` / `ignored_files` / `current_label` + `取消扫描`，每 5s 兜底轮询）。
- **步骤 2 — 预检审阅（`preview_ready`）**：
  - 批次摘要卡：批次号 + `待确认` 琥珀胶囊、来源与备注、统计行（扫描项 / 识别文件 / 忽略 / 候选 / `暂存至 <时间>`）、目录模式 `重新扫描`、`丢弃批次`（二次确认）、截断提示披露（`preview_truncated`）、错误与告警折叠区。
  - 审阅控制区：
    - 6 态匹配横向分段：`全部`、`可导入`（新建+合并）、`新建`、`合并补全`、`重复跳过`、`异常`（冲突+异常），均带实时计数。
    - 搜索框（280ms 防抖，匹配标题/作者/路径/作品 ID）、`识别格式` Picker（全部 + 8 种 `importFormatLabels`）、`仅看已修正` Toggle。
    - 批量选择行：三态「本页全选 (`x/y`)」+ `全选可导入` + `取消全选`（调 `POST /batches/{id}/items/bulk-select`）。
  - 候选作品列表（非玻璃实底行，每页可选 `25 / 50 / 100` 条）：勾选框（`conflict` / `error` 禁用）、作品类型图标、标题（无标题或纯 19 位数字回退 `无标题作品`）、副行（作者 · 短日期 · 格式 · 文件数 · 源字节 · `本地编号` / `仅元数据` / `已修正`）、匹配状态胶囊（`新建` `ok` / `合并补全` `progress` / `重复跳过` `neutral` / `冲突` `danger` / `异常` `danger`）、未保存黄字标记与 `chevron.right`。
  - **元数据覆写与匹配对比 Sheet**（点击候选行弹出 `.sheet`；macOS 宽屏亦可使用右侧 `.sheet` 或 `.inspector`，宽 `480–560pt`）：
    - `修正元数据` 表单：`作品 ID`（1–32 位纯数字，提示本地编号 `local_*`，留空恢复识别值）、`标题 / 描述`（`≤ 4096`）、`作者昵称`（`≤ 256`）、`发布时间`（可选开关 + 精确到秒 `DatePicker`）、`话题标签`（逗号/空格分隔，`≤ 128` 个且单个 `≤ 128` 字符）+ `保存修正` + `恢复识别值`（调 `PATCH /batches/{id}/items/{item_id}`）。存在未保存草稿时点击底部「开始导入」或「重新扫描」须弹二次确认。
    - `匹配对比`（`matched_work_id != nil`）：可点打开已有作品、`已有保留` vs `本次补全`（缺失资产、缺失字段及 `首次原始快照`/`最新原始快照`/`导入原始元数据` 写入预览）。
    - `配对文件` 列表（`> 4` 个默认折叠）、`识别信息` 折叠披露（ID 来源、置信度、主媒体 SHA-256、匹配原因）、告警/错误明细。
  - **底部悬浮 Liquid Glass 确认栏**（`.safeAreaInset(edge: .bottom)` + `.glassEffect(.regular, in: .rect(cornerRadius: 20, style: .continuous))`）：
    - 左侧摘要：`已选 N 个 · 新建 A · 合并 B〔· 重复 C〕· 总体积` + 安心脚注 `仅补全缺失内容，不覆盖已有归档`。
    - 当已选含重复项时显示 Toggle：`为重复作品补记本地导入来源`。
    - 右侧主按钮 `.buttonStyle(.glassProminent)`：**`开始导入 (N)`**。
- **步骤 3 — SSE 导入进度与历史批次**：
  - 执行/结果卡：实时耗时计时器 + 确定性进度条（`items_processed / items_selected`）+ `bytes_copied / bytes_total`（SSE `import.progress` 驱动）+ 4 列等宽计数器（`新建成功`、`合并补全`、`重复/跳过`、`失败`〔`> 0` 用 `dangerText`〕）。活跃态底栏：`后台继续` | `取消导入`（二次确认）；终态底栏：`前往作品库查看本地导入 →` | `继续导入新批次` | `删除批次记录`（二次确认，说明不删已入库作品与媒体）。
  - 结果明细列表：`仅看失败` Toggle、逐项状态胶囊、已提交作品直达链接、错误详情（活跃态每 4s 刷新）。
  - 底部 `DisclosureGroup("最近导入批次")`（上传/扫描/预检/活跃导入时默认折叠，其余展开；每页 12 条，展示批次号、模式、`/import/...` 子路径、备注、状态胶囊、计数摘要与时间，点击可回看历史批次明细）。

---

### 4.7 ⑦ 同步与任务控制台 + 系统事件中心（`JobsConsoleView`）

- **布局适配**：
  - **iPhone**：导航栏下方悬浮 3 段玻璃 `Picker` —— **`队列与同步`** | **`历史任务`** | **`系统事件`**（未读 `> 0` 附数字或红点），避免单屏超长滚动。
  - **iPad / macOS**：顶行双栏（`手动触发同步` 宽 ~42% + `下载队列` 宽 ~58%），下方全宽依次排布 `历史同步任务` 与 `系统事件与告警`。通过顶栏铃铛跳转时自动滚动至事件区（iPhone 切至 `系统事件` 段）并开启 `仅看未读`。
- **模块 A — 手动触发同步**：
  - 多账号且全部视角顶栏右侧提供 `同步全部正常账号` 主小按钮（依次为空闲正常账号提交 `scope: all, mode: incremental` 并汇总 Toast）。
  - 目标账号 Picker（单账号视角锁定只读）、同步范围 Picker（常规、收藏夹和博主三组。可选全部博主或单个博主）、同步模式 2 段 `Picker`（`增量同步` vs `深度对账`；深扫提示暖琥珀文案 `完整遍历，请求较多。取消时跳过对账，保留本地媒体。`）。
  - 提交按钮：`执行增量同步` / `确认并执行深度对账` / `列表同步进行中`（遇 `409 CONFLICT_JOB_RUNNING` 弹告警 Toast）。账号非 `active` 时附设置快捷链接。
  - 折叠 `同步进度游标`（按 `scope_key` 展示 `已完成`/`回填中`、增量/深扫短时间及等宽 `backfill_cursor`）。
- **模块 B — 下载队列**：
  - 头部 `重试全部失败`（单账号视角为 `重试本账号失败`；多账号全部视角点击弹账号选择 `Menu`）。
  - **5 态分段 `Picker`**：`活跃中`（`queued`/`running`） | `失败与过期`（`failed`/`url_expired`） | `已完成`（`succeeded`） | `已取消`（`canceled`） | `全部`。
  - 队列行：资产角色 + 序号（`#001`）、作品标题链接、多账号归属链接（点击切换视角）、**`DownloadRetryMeta` 实时胶囊**（6 态：`running` 脉冲蓝 / `scheduled` 琥珀含每秒倒计时 `mm:ss` / `paused_account` 虚线 `等待账号恢复` / `exhausted` 朱红 `已耗尽重试` / `url_expired` 琥珀 `链接已过期` / `failed` 朱红 `失败`，附 `第 x/y 次`）。
  - `running` 行内嵌实时字节进度条 + `<已下> / <总计> · XX%` + 右对齐实时速率（`MB/s`，由 SSE `download.progress` 节流刷新）。
  - 失败/过期行：折叠 `错误详情`（`error_code` + `last_error`）+ `立即重试` 按钮（`url_expired` 提示 `媒体链接已过期，重试时会刷新作品详情。`）。
- **模块 C — 历史同步任务**：
  - 头部筛选：`状态` `Menu`（8 态 `jobLabels`）、`范围` `Menu`（含全部博主与单个博主）、手动刷新按钮。
  - **macOS / iPadOS 宽屏**：原生 `Table` 列 —— `任务`（范围名可点开详情、`#id · 模式 · 触发源`、单夹/单链快捷跳转）| `账号`（全部账号多账号视角）| `状态`（带点胶囊 + 活跃阶段 + 失败 `查看原因`）| `作品`（右对齐 `seen / +created / updated`，副行 `N 页` 与暖琥珀 `· M 新失效`）| `下载`（右对齐 `downloaded`，副行朱红 `K 失败`）| `时间 / 耗时`（运行中每秒更新计时）| `操作`（活跃态 `取消`，`canceling` 或账号已归档禁用）。
  - **iPhone**：紧凑结构化卡片（顶行范围+状态胶囊，中行 3 格摘要 `发现/新增` · `下载/失败` · `耗时`，底行 `#id · 模式 · 触发源` 与 `取消` 按钮）。
  - 点击任务打开 `JobDetails` 内联展开区（或 iPhone Sheet）：状态、范围与模式、摘要文本、折叠 `调试详情`（`current_stage`、`error_code`、`target_ref`、`error_message`）。
  - **深度对账取消二次确认**：当 `job.mode == .deep` 时，点击 `取消` 必须弹出确认 Dialog —— 标题 `取消深度对账 #<id>`，正文 `任务将在当前操作完成后协作停止，并跳过本次失效对账。`，按钮 `继续运行` / 破坏性 `确认取消任务`。非深扫任务直接提交取消并 Toast 反馈协作停止状态。
- **模块 D — 系统事件与告警中心**：
  - 头部筛选：`级别` `Menu`（信息 / 警告 / 错误）、`分类` `Menu`（登录态 / 安全验证 / 同步 / 下载 / 失效变更 / 系统 / 本地导入）、`仅看未读` Toggle、`全部已读` / `本账号全部已读`。
  - 事件行：未读项左侧带 `3pt` 语义竖条与极淡底色强调；状态点 + 脱敏中文描述；元信息行（分类 · 账号归属 · 相对时间 · 可点 `任务 #<id>` · 可点 `查看作品`）；折叠 `调试详情`（`code`、`message`、缩进等宽 `detail` JSON）；行尾 `标为已读`（iPhone 同步支持 `.swipeActions` 右侧轻滑标为已读）或 muted `已读`。SSE `event.created` 实时插入顶部第 1 位（符合当前筛选条件时）。

---

### 4.8 ⑧ 账号与设置（`SettingsView`）

- **结构适配**：
  - **iPhone**（内嵌于 `更多` Tab 或独立 push）：`.listStyle(.insetGrouped)` 原生分组，顶部为 `已失效专区`、`本地导入`、`系统事件中心` 快捷入口，其后按组提供 `账号管理`、`告警推送`、`存储与迁移`、`同步与下载`、`访问安全`、`外观与播放`、`服务器管理`（复杂列表如单个账号编辑、全局高级参数、通道列表 push 至次级视图保持清爽）。
  - **iPad / macOS**：页头 `账号与设置` + 顶部悬浮玻璃锚点/分区 `Picker`：**`账号管理`** | **`告警推送`** | **`存储与迁移`** | **`同步与下载`** | **`访问安全`**（`local` 模式仍可见简要只读卡片）| **`外观与服务器`**（macOS `⌘,` 直达）。

#### 1. 账号管理（`AccountsSection`）
- 顶栏 `+ 新增账号` → `CreateAccountSheet`（首次默认预填 `主账号`，`≤ 128` 字符；按钮：`取消`、`仅创建`、`创建并导入 Cookie`）。
- 非归档账号卡片（默认展开优先级：deep-link 指定的 `focusId` > 唯一账号 > 最高优先级告警账号；deep-link 跳转时滚动居中并以 `accent` 描边高亮闪烁 `2.2s`）：
  - **折叠头**：展开箭头、`AccountBadge` + 展示名 + 状态点与文案、折叠态摘要（`N 个作品 · 最近探测相对时间`）、按钮 `导入 Cookie` / `更新 Cookie`、已有凭据且非 `active`/`unconfigured` 时主按钮 `验证并恢复`（冷却期间禁用）、`…` `Menu`（`重新探测`〔含 **10 秒最小节流**与 `cooldown_until` 倒计时〕、`暂停`〔仅 `active`〕、`浏览作品`、`去任务台`、`停用归档`、`彻底删除`）。
  - **展开体**：3 项摘要（`抖音昵称`、`最近探测`、`凭据状态`：`完整 (5/5)` 或琥珀 `缺 N 项推荐键` + 更新相对时间）；条件警告条（请求冷却倒计时、`verification_required` 人工验证指引、匹配 `invalidtag|decrypt` 的 AES 解密失败提示）。
  - **折叠 `凭据诊断与同步游标`**（账号告警且缺失推荐键时默认展开）：`sec_uid` 复制、凭据指纹 `fingerprint_sha256_8`、Cookie 数量、状态原因、**5 项推荐 Cookie 键核对芯片**（`sessionid`、`sessionid_ss`、`ttwid`、`uifid`、`msToken`，逐项标青绿 `已具备` 或琥珀 `缺失`）、各维度 `sync_cursors` 游标摘要。
  - **内嵌 `单账号定时同步策略` 表单**：未保存黄字 + `恢复推荐值`（120 分钟 / 7 天）、账号展示名（`≤ 128`）、折叠 `手动指定 sec_uid`（`≤ 2048`）、`启用定时同步` Toggle、3 项同步维度开关（`点赞`、`默认收藏`、`全部收藏夹`，全空弹琥珀告警）、`增量轮询周期（分钟）`（`15–43200`，`< 30` 分钟弹风控提醒 `建议间隔至少 60 分钟`）、`深度对账周期（天）`（`1–365`）、`还原更改` / `保存同步策略`（遇 `409 CONFLICT_ACCOUNT_DUPLICATE` 提供跳转已有账号）。
- 折叠 **`已归档账号 (N)`**（无在用账号或聚焦归档账号时默认展开）：展示归档日期、作品数、收藏夹数、`浏览历史作品`、`恢复账号`（`unarchive`）、`彻底删除`（`!can_delete` 禁用并解释不可变归档保留关联记录）。
- **二次确认 Dialog**：
  - `停用并归档账号`：粗体警示清除加密 Cookie、自动重试计划并关闭定时同步，已落盘媒体与历史快照保留。
  - `彻底删除账号`：若 `!can_delete` 或服务端返回 `ACCOUNT_HAS_DATA`，列出全部阻塞引用计数（作品关联、收藏夹、同步游标、同步任务、下载任务、告警推送通道），未归档时提供一键 `改为归档此账号`。
- **5 格式 Cookie 导入 Sheet（`CookieImportSheet`）**：
  - 顶部目标账号徽章 + 青绿安全条（`lock.fill` `Cookie 在服务端以 AES-256-GCM 加密保存。提交后清空输入，保存的 Cookie 永不回显。`）。
  - 格式 `Picker`：`自动识别 (auto)`、`Cookie Header (header)`、`Cookie-Editor JSON (cookie_editor_json)`、`Playwright storageState JSON (storage_state_json)`、`Netscape cookies.txt (netscape_txt)`。
  - 文件导入区：macOS 支持拖放 `.txt` / `.json`，iOS/macOS 均提供 `.fileImporter` 按钮（大小上限 **512 KiB**）。
  - 等宽多行粘贴区（关闭自动纠错、首字母大写、智能引号与拼写检查，附 `清空` 按钮；实时按完整 JSON 请求体校验 `≤ 512 KiB`；提交发出请求或关闭 Sheet 时**立即清空**内存字符串；标记 `.privacySensitive()`）。
  - 折叠 `可选字段`：`User-Agent`（`≤ 1024`）、`sec_uid`（`≤ 2048`）。
  - `Toggle("保存后立即探测登录态（推荐）")`（默认开；关闭提示将保留在「已暂停」）。
  - 结构化错误区：准确呈现解析格式名与行号、`413` 超限、`409` 重复账号跳转、可折叠错误码（严禁展示或记录任何原始 Cookie 片段）。

#### 2. 外部告警推送通道（`NotificationsSection`）
- **API Key 模式只读态**（严格对齐 `backend/app/security/auth.py` `require_notification_manage_access`）：
  - 当 `authMode == .password && authMethod == .apiKey` 时，顶部固定暖琥珀提示横幅：`当前使用 API Key 轻量连接，外部告警推送通道为只读。` + 按钮 **`切换密码登录`**。
  - 保留已配置通道的只读列表展示（`GET /api/v1/notification-channels` 允许 Bearer），禁用/隐藏 `添加通道`、启停 Toggle、`测试推送`、`编辑`、`删除`。
- 通道卡片（`已启用 X/Y`）：类型图标 + 名称 + 类型名、启停 Toggle、规则摘要（级别 · 类别 · 账号范围 · 冷却秒数 · 未配置目标警告）、最近状态（成功点/失败胶囊 + 相对时间）、`测试推送`（处理 5s 限流 `NOTIFICATION_TEST_RATE_LIMITED`）、`编辑`、`删除`（二次确认）、折叠 `查看最近推送错误`（含 `连续失败 N 次`）。
- **5 种通道配置 Sheet（`NotificationChannelSheet`）**（所有敏感字段默认掩码 + 眼形显隐，编辑态已保存项展示 `已保存 ••••••••` 胶囊、留空保持不变；触发 `CHANNEL_CONFIG_CORRUPT` 自动进入修复模式强制重填必填项；切换通道类型或关闭 Sheet 立即清空敏感草稿）：
  - `Webhook`（`network`）：`Webhook URL`\*、`签名密钥`（可勾选清除）、`Authorization 请求头`（可勾选清除）。
  - `Bark`（`bell.badge`）：`设备密钥`\*、`服务地址`（占位 `https://api.day.app`）；进阶：`分组`（`dy-vault`）、`提示音`、`图标 URL`、`通知优先级`（`active` 普通 / `timeSensitive` 时效性 / `passive` 被动 / `critical` 重要）。
  - `Telegram`（`paperplane`）：`Bot Token`\*、`聊天 ID`\*；进阶：`API 服务地址`（占位 `https://api.telegram.org`）、`话题 ID`（正 `Int64` 整数，编辑态可勾选清除）、`静默推送`（保持/默认/开启/关闭）。
  - `飞书`（`bubble.left.and.text.bubble.right`）：`Webhook URL`\*、`签名密钥`（可勾选清除）。
  - `企业微信`（`ellipsis.bubble`）：`Webhook URL`\*。
  - **通用触发条件**：事件级别多选（默认 `warning`/`error`，至少 1 项）、事件类别多选（默认 `auth`/`verification`/`sync`/`download`，附 `全部类别` / `指定类别` 快捷按钮，至少 1 项）、监听账号范围（`全部账号与全局事件` / `指定账号`）、冷却时间（`0–86400` 秒，快捷胶囊 `0s` / `60s` / `300s` / `1800s`）。新建或存在未保存修改时禁用 `测试推送` 并提示 `请先保存后再测试`。

#### 3. 全局同步与下载策略（`DownloadSettingsSection`）
- 顶栏：未保存黄字 + `恢复推荐值`（一键写入下表全部推荐值到草稿，仍需点 `保存全局设置` 提交）。
- **常用设置**：
  - `最大下载并发`（`1–4` 分段，推荐 **`2`**）
  - `单视频体积上限（MB）`（`≥ 1`，推荐 **`2048`**）
  - `最低预留磁盘空间（MB）`（`≥ 64`，推荐 **`1024`**，副文展示 `/library` 与 `/data` 当前可用空间）
  - 3 枚 Toggle：`下载失败自动重试`（开）、`保存作者头像快照`（开）、`额外保存独立音轨`（关）
- **折叠 `高级采集与风控参数 (14 项)`**（存在校验错误时自动展开并阻止折叠；标题副文标注 `· 已改 N 项` 或 `· 存在无效项`）：
  - **采集节拍与分页预算**：最小请求延迟（`1–300` 秒，小数，推荐 `2.5`）、最大请求延迟（`1–300` 秒，推荐 `5.5`）、定时巡检抖动（`0–1440` 分钟，推荐 `15`）、增量早停阈值（`≥ 1` 条，推荐 `20`）、单轮增量回填预算（`1–500` 页，推荐 `30`）、深扫安全页数上限（`1–2000` 页，推荐 `2000`）。
  - **多账号同步与全局限速**：最大并行同步账号数（`1–4` 分段，推荐 `1`；选 `≥ 2` 内联警告 `并行同步会增加请求密度，建议保留账号错峰和全局延迟。`）、账号启动错峰（`0–3600` 秒，推荐 `30`）、全局最小请求延迟（`0–300` 秒，推荐 `2`）、全局最大请求延迟（`0–300` 秒，推荐 `4`）。
  - **其他资产**：其他单资产体积上限（`≥ 1` MB，推荐 `100`）。
  - **下载退避**：最大尝试次数（`1–10`，推荐 `3`）、初始退避（`10–86400` 秒，推荐 `60`）、最大退避（`10–604800` 秒，推荐 `3600`）+ **实时指数退避示例预览**（按 `min(maxDelay, baseDelay * 2^i)` 计算，如 `退避示例 · 1 分钟 → 2 分钟（实际时间含抖动）`；尝试次数为 `1` 显示 `仅尝试一次，无自动重试。`）。
- 强制校验 3 组 `max >= min`；底栏 `还原更改` / `保存全局设置`。

#### 4. 访问安全与 API Key 管理（`SecuritySettingsSection`）
- **`password` + 管理员密码会话**：`退出登录` 按钮 + `创建 API Key` 主按钮 + 密钥列表（名称、等宽 `key_prefix••••`、最近使用/`尚未使用`、有效/已吊销点、`吊销` 按钮与不可撤销二次确认 Dialog）。
  - **一次性明文安全弹窗**：创建成功后将 Sheet 切换为锁定态（`.interactiveDismissDisabled(true)`，隐藏关闭 `×`），展示暖琥珀横幅 **`此明文密钥仅展示一次。请复制并妥善保存。`** + 等宽只读明文（`.privacySensitive()`）+ `复制密钥`（写入安全剪贴板，见 §6.4）+ 必选复选框 **`我已安全保存该密钥`** + 主按钮 `完成并关闭`（勾选前禁用，关闭立即清零内存字符串）。
- **`password` + API Key 连接**：暖琥珀只读横幅（`API Key 模式仅可查看密钥元信息，创建与吊销需管理员密码会话。`）+ `切换密码登录` + `断开此 API Key 连接`；密钥列表只读，禁用/隐藏创建与吊销。
- **`local` 模式**：静态说明 `访问模式：本机免登录` + 折叠披露开启口令保护的环境变量指引（`DY_VAULT_AUTH_MODE=password`、`DY_VAULT_ADMIN_PASSWORD_HASH` / `DY_VAULT_ADMIN_PASSWORD`）。

#### 5. 外观主题、播放偏好与多服务器（原生专属分区）
- **外观主题**：3 段 `Picker`（`跟随系统` / `浅色` / `深色`）。
- **播放与刷库偏好**：进入刷库默认静音（默认关，macOS 可独立记住上次静音状态）、视频播完自动连播下一条（默认关 — 单条循环）、竖屏视频显示方式（`完整适应 Fit`〔默认，不裁字幕〕/ `智能满屏 Fill`〔仅宽高比 `0.48–0.65` 生效〕）。
- **本地缓存**：显示封面缩略图磁盘缓存占用 + `清理本地缓存`（明确标注 `仅清理本机临时缓存，不影响服务器归档`）。
- **服务器管理**：当前服务器摘要卡 + `管理或切换服务器…` 入口。
- **关于**：App 版本号、当前服务端版本号、合规定位脚注（`个人本地归档备份工具，严禁用于未授权抓取或绕过平台验证`）。

---

#### 6. 存储与迁移（`StorageSettingsSection`）

- 媒体库与本地 `/data` 并排显示，窄屏和辅助功能字号下纵排。容量条按归档媒体、其他占用和剩余空间分段，标注预留阈值，并由 VoiceOver 聚合朗读。离线时媒体库显示容量不可用。
- 更换路径可从候选挂载点选取或输入容器内路径。路径检查展示目录、权限、空间、已有归档、文件系统与范围，条件变更后标注结果已失效。迁移、仅切换和恢复默认均进入确认界面，活跃任务和暂存导入在确认前可查看并处理。
- 迁移中显示阶段、耗时、复制进度、速率和预计剩余时间。切换提交阶段禁用取消。结果可查看去重失败路径和分页明细。旧目录清理有独立确认、停止入口与释放容量提示，迁移记录按需载入。
- API Key 连接显示权限提示、「切换密码登录」与基础存储摘要。概览的异常和活动胶囊分别跳转存储概览与进度。「同步与下载」在最低预留阈值下方提供存储管理入口。
- 概览同步及下载重试、任务台触发及重试和单链归档都服从写入暂停状态。单链归档使用路由预填链接时跳过剪贴板建议。任务仍可由其详情取消。

### 4.9 博主订阅与智能目录导入

- 「博主」支持按账号浏览订阅、从关注或链接添加、绑定本地博主，并在详情进入作品库、任务台与导入。外部头像预览使用独立无凭据缓存，归档头像使用认证图片组件。
- 博主详情可打开已填账号与目标博主的任务表单。任务台以「深度全量」表示完整遍历并提示较高请求量。历史任务与概览展示博主昵称，支持跳转博主详情。
- 目录导入可指定博主，或在预检中审阅智能分组、修改归属并预览提交结果。预检和结果卡沿用内容层实底材质，长路径及大量候选信息随屏宽和字号换行。

## 5. 原生「上下滑沉浸式刷库」模式（核心差异化体验）

### 5.1 定位、入口与转场

将个人本地离线归档库转化为流畅、零广告、零算法的沉浸式回顾体验：
- **入口**：作品库 / 已失效专区 / 自定义收藏夹页头显眼的 **`刷库`** 胶囊；作品卡片 `contextMenu`「从此处沉浸式刷库」；作品详情检视栏顶栏快捷按钮；macOS `⇧⌘P`。
- **上下文无缝继承**：完整承接来源列表的 `WorkFilters`、`sort`、`collection_id`、已加载项数组与 `next_cursor`，从指定 `initialWorkID` 起播。
- **退出锚点回写**：关闭时将最后停驻的 `activeWorkID` 回传给底层 `LibraryView` 并滚动对齐（若用户翻到了新加载的游标页，同步合并回列表数据源避免回跳断层）。
- **转场动效**：iPhone/iPad 支持从卡片到画布的 zoom 过渡（`.navigationTransition(.zoom)`）或 `fullScreenCover` 弹性展开；macOS 为窗口内全幅覆盖层（安全避让或随光标淡出交通灯按钮）；`accessibilityReduceMotion == true` 时统一降级为 `200ms` 交叉淡入淡出。

### 5.2 分页滚动、窗口预加载与首帧过渡

- **全屏画布**：底色恒为 `#000000`（`.ignoresSafeArea()` + `.backgroundExtensionEffect()` + `.environment(\.colorScheme, .dark)`），隐藏底部 TabBar；iPhone 状态栏前景恒为浅色（清屏纯享态可隐藏 Home Indicator `.persistentSystemOverlays(.hidden)`）。
- **纵滑翻页物理机制**：
  - **iPhone / iPad**：`ScrollView(.vertical)` + `LazyVStack(spacing: 0)` + `.containerRelativeFrame([.horizontal, .vertical])` + `.scrollTargetLayout()` + `.scrollTargetBehavior(.paging)` + `.scrollPosition(id: $activeWorkID)`，实现 120Hz ProMotion 精确整页吸附，跨页吸附时触发 `.impact(flexibility: .soft, intensity: 0.45)` 轻触觉。
  - **macOS**：支持 `↑` / `↓` 键平滑翻页；触控板双指纵滑按手势 phase（`.began` / `.changed` / `.ended`）累计位移超过视口高度 `18%` 或足够速度即切 1 页并锁定本次惯性尾段（防轻扫连跳多页）；传统滚轮启用 `320ms` 节流；鼠标悬停窗口右侧边缘/角落时淡出微型上下翻页玻璃按钮，空闲 `2.5s` 自动隐去。
- **滑动窗口预加载与释放**：
  - 列表游标续翻：当 `currentIndex >= items.count - 5` 且 `next_cursor != nil` 时静默预取下一页 `GET /api/v1/works?cursor=...`。
  - 详情与播放器池：仅对 `[current - 1, current + 2]` 预拉 `GET /api/v1/works/{id}` 详情与预热封面图；仅维护 **至多 3 个** `AVPlayer` 实例（`prev` / `current` / `next`）；切页瞬间暂停旧页并调用 `current.play()`（离开超过 3 条释放 `AVPlayerItem` 回收解码器内存；3 条内记住播放进度，更远复位 `0s`）。
  - **零黑闪首帧**：媒体底层先秒显已缓存封面（`cover_origin_url ?? cover_thumb_url`），待视频 `isReadyForDisplay == true` 以 `150ms` `easeOut` 淡出封面。横屏视频（`aspectRatio > 1.1`）恒采模糊暗化背板 + `.scaledToFit()`。

### 5.3 Liquid Glass 悬浮操作层布局

所有悬浮玻璃按钮统一使用 **`Glass.clear.interactive()`**，同区置于 **`GlassEffectContainer`** 中；画布顶部叠加 `110pt` 渐变 scrim（`rgba(0,0,0,0.58) → clear`），底部叠加 `220pt` 渐变 scrim（`clear → rgba(0,0,0,0.78)`）。

- **清屏纯享模式**：单击画面空白处平滑淡出顶部行、右侧动作列与底部文案区（`220ms`），仅保留底边 `2pt` 极细进度微光与右下角极淡还原提示（macOS 同时隐藏鼠标光标），再次单击或按 `Esc` 立即恢复。双击画面：切换播放 / 暂停（中心闪现一枚 `56pt` 轻透玻璃播放/暂停图标后 `400ms` 淡出）。

```text
  iPhone 竖屏沉浸式刷库                              macOS / iPadOS 宽屏沉浸式刷库
┌───────────────────────────────────┐   ┌────────────────────────────────────────────────────────┐
│ ╭─╮    ╭─────────────────╮  ╭─┬─╮ │   │ ╭─╮           ╭───────────────────╮          ╭─┬─╮ ╭─╮ │
│ │⌄│    │ 已失效 · 3 / 18 │  │🔊│↻│ │   │ │✕│           │ 周末咖啡 · 5 / 24 │          │🔊│↻│ │ⓘ│ │
│ ╰─╯    ╰─────────────────╯  ╰─┴─╯ │   │ ╰─╯           ╰───────────────────╯          ╰─┴─╯ ╰─╯ │
│                                   │   │                                                        │
│                                   │   │                   ┌───────────────┐                ╭─╮ │
│                                   │   │                   │               │                │⌃│ │
│                                   │   │   模糊微暗延伸或   │   9:16 媒体   │                ├─┤ │
│           全屏恒暗媒体            │   │     纯黑舞台      │   主画面舞台   │                │⌄│ │
│         （视频 / 图文 / LIVE）     │   │                   │               │                ╰─╯ │
│                                   │   │                   │               │                    │
│                              ╭──╮ │   │                   │               │                ╭─╮ │
│                              │头│ │   │                   │               │                │头│ │
│                              ╰──╯ │   │                   │               │                ╰─╯ │
│                              ╭──╮ │   │                   │               │                ╭─╮ │
│                              │♡ │ │   │                   │               │                │♡│ │
│                              1.2万│   │                   │               │               1.2万│
│                              ╭──╮ │   │                   │               │                ╭─╮ │
│                              │◎ │ │   │                   │               │                │💬│ │
│                              LIVE │   │                   │               │                342 │
│                              ╭──╮ │   │                   │               │                ╭─╮ │
│                              │♫ │ │   │                   │               │                │☆│ │
│                              ╰──╯ │   │                   │               │               4.8千│
│                              ╭──╮ │   │                   │               │                ╭─╮ │
│                              │ⓘ │ │   │ ╭🛡 已留存·上游已删╮│               │                │♫│ │
│                              ╰──╯ │   │ @留灯片场 · 12-07  │               │                ╰─╯ │
│ ╭🛡 已留存 · 上游已删╮        ╭──╮ │   │ 雨停后的旧街，路灯 │               │                ╭─╮ │
│ @留灯片场 · 12-07            │↑ │ │   │ 一盏盏亮起来… 展开 │               │                │↑│ │
│ 雨停后的旧街，路灯一盏盏亮起来     ╰──╯ │ #胶片 #城市夜景    └───────────────┘                ╰─╯ │
│ 把相机放低一点，看车灯经过… 展开     │   │ ━━━━━━━━━━━━━━━○────────────────────────────────────── │
│ #胶片  #城市夜景                   │   │                                         00:18 / 00:42  │
│ ━━━━━━━━━━─────────────────────── │   └────────────────────────────────────────────────────────┘
└───────────────────────────────────┘     （点击 ⓘ 后右侧平滑滑出原生 .inspector 双 Tab 检视栏）
```

**三区域精确组件定义**：

1. **顶部悬浮行**（距顶部安全区 `8pt`，左右边距 `16pt`）：
   - **左**：返回圆形按钮（iPhone `chevron.down`，macOS `xmark`，`40–44pt`，`Glass.clear.interactive()`）。
   - **中**：范围与序号胶囊（`<筛选源名> · <index + 1> / <total>`，`.monospacedDigit()`，单行截断；点击弹出紧凑 Popover 展示当前生效筛选摘要与「返回列表调整筛选」）。
   - **右**：`GlassEffectContainer(spacing: 4)` 组合 2 枚圆形切换按钮：
     - 静音切换：`speaker.wave.2.fill` / `speaker.slash.fill`（`M` 键，同步控制视频与图文 BGM）。
     - 自动连播切换：`repeat.circle`（单条循环，默认） / `play.circle.fill`（轻蓝 tint，视频播完自动平滑滚至下一条；图文作品不强制打断翻页，保持停驻）。
2. **右侧悬浮动作列**（单个 `GlassEffectContainer(spacing: 12)`，右距 `12–16pt`，底距安全区 `92pt`，按钮直径 `44pt`；下方数值标签 `11pt .semibold .monospacedDigit()` 白色配细腻暗影 `rgba(0,0,0,0.65), radius: 2` 确保浅色帧高可读）：
   - **作者头像**：`44×44pt` 圆形头像 + `1.5pt` `rgba(255,255,255,0.65)` 描边；点击弹快捷菜单「查看该作者全部作品（退出刷库）」「在检视栏查看作者资料」。
   - **只读互动快照组**（`heart.fill` 点赞、`bubble.right.fill` 评论、`star.fill` 收藏 — 均用克制半透纯白，**不**做伪交互红心染色）：展示 `formatCompact` 数字；点击弹出轻量玻璃气泡 `归档快照 · 抓取于 <相对/完整时间>（精确实数）`，附快捷打开详情按钮。iPhone 小屏（高 `< 700pt`）可将评论/收藏收折为单枚互动摘要胶囊避免与顶部碰撞。
   - **`LIVE` 实况按钮**（仅 `live_album` 当前张含 `live_photo_video` 时通过 `.glassEffectID("live", in:)` 形变出现）：点按切换**锁定循环播放**（激活态暖琥珀金 `.tint(VaultColors.preservedDot)` 柔和光环）。
   - **BGM 音频按钮**（仅存在 `ready` 的 `audio_bgm` 时出现）：播放中图标缓慢匀速旋转（`8s/圈`，`reduceMotion` 时静止并以高亮白环表示）；单击播放/暂停 BGM，长按弹出紧凑悬浮音频进度 Popover；严格执行 §4.3.1 与实况的静音互斥规则。
   - **检视详情（`info.circle`）**：iPhone 弹出 `.sheet`（detents `[.fraction(0.55), .large]`；半展开态顶部媒体容器平滑等比缩小至剩余高度上方，视频持续播放不中断）；iPad/macOS 滑出右侧原生 `.inspector(isPresented:)`，100% 复用 `WorkInspectorView`。
   - **分享 / 保存原文件（`square.and.arrow.up`）**：单击下载导出当前主视频（或图文当前张图片 / 导出全部图片子菜单）唤起系统分享面板 / macOS `NSSavePanel`；长按弹出次级菜单（`在抖音打开原作品`、`复制作品 ID`、`查看原始 JSON`）。
3. **底部柔和暗渐变文案区**（左距 `16pt`，右侧预留 `76pt` 避让动作列，macOS 宽屏限宽 `540pt`）：
   - 状态保护徽章（仅按需显示）：失效已留存展示暖琥珀金 **`shield.checkered 已留存 · <availabilityLabels>`**；存根展示虚线 **`archivebox 仅元数据存根`**。
   - 账号归属微标（多账号且全账号视角时展示 `16pt` `AccountBadge` + 账号名）。
   - 作者与日期：`@<author_nickname>`（`16pt .semibold`，白色）+ ` · <短日期>`（`13pt`，`rgba(255,255,255,0.72)`）。
   - 可展开文案：默认 `lineLimit(3)`，截断时末尾附加粗体 `展开`；点按平滑展开（最大高为视口 `38%`，内部可竖向滚动并阻断外层翻页冲突，底部 scrim 同步加深至 `rgba(0,0,0,0.84)`），尾端或再点文案 `收起`。
   - 话题芯片行：单行横滑 `#话题` 轻暗胶囊，点按带确认退回作品库并填充搜索词 `q`。
   - **底部细腻可拖放进度条**（仅视频就绪时显示，贴底距安全区 `12pt`，左右边距 `16pt`，不可见触控热区高 `28pt`）：
     - 静止态：`2.5pt` 高轨道（`rgba(255,255,255,0.28)`），缓冲段 `rgba(255,255,255,0.44)`，已播段 `#FFFFFF`，无滑块圆点。
     - 拖放 / macOS 悬停态：弹簧展开为 `6pt` 轨 + `14pt` 白色圆点，进度条上方居中浮现等宽 `Glass.clear` 时间气泡 **`01:14 / 03:28`**；iPhone 拖动期间将两侧操作列与文案淡化至 `opacity(0.15)` 专注找帧，松手触发轻触觉并 seek。缓冲中在轨道渲染细腻流动高光条，不遮挡画面中央。

### 5.4 四种作品形态在沉浸式 Feed 中的统一表现

| 作品形态 | 默认展示 | 核心手势 / 交互 | 边界与降级处理 |
|---|---|---|---|
| **视频（`video`）** | 封面秒显 → 首帧 `150ms` 淡入自动播放；遵循全局静音与连播开关 | 单击清屏、双击播停、底轨拖动 seek、`Space` / `M` / `F` / `L` | 缓冲失败显示轻量化暗玻璃重试胶囊（`加载失败 · 重试`），**绝不阻断上下滑** |
| **图文轮播（`image_album`）** | 内嵌水平分页手势，与外层纵滑方向正交锁轴 | 左右滑（macOS `←`/`→` + 悬停侧翼玻璃箭头）切图；双指捏合临时放大检视（放大锁定 `> 1.05×` 期间暂停纵滑，缩回解锁） | 底部进度条槽位替换为页码指示器：`≤ 12` 张等分细白条；`> 12` 张小圆点 + 右侧 `3 / 18` 胶囊；有 BGM 时按静音设置自动/点按循环播放 |
| **实况图集（`live_album`）** | 默认展示高清静态 `image_slide`，顶部序号旁微示 `livephoto` | ① **长按画面 `0.25s`**（触觉轻击）按住播实况，松手回静态帧；② **点按右侧 `LIVE` 按钮**锁定循环播放（切换张或翻页自动复位） | BGM 与实况严格静音互斥；单张实况解码失败保持静态图显示，点 `LIVE` 弹出提示并可导出实况原文件 |
| **VVC / 存根 / 下载中 / 失败** | 全屏模糊暗化封面背板 + 居中紧凑暗卡片（`maxWidth: min(340pt, 视口宽 - 88pt)`，居中偏左确保不碰右侧动作列） | VVC：`导出 / 分享原文件`；存根：`查看失效存根 JSON`（开检视栏）；下载中：实时字节/速率条；失败：`重试下载` | **绝不阻断上下滑**；自动连播开启时停驻在降级卡，避免连续跳过引发闪烁 |

---

## 6. 空状态、加载骨架屏、反馈体系、无障碍与隐私安全

### 6.1 空状态规范（基于原生 `ContentUnavailableView`）

所有空态保持温和、客观、可执行（虚线容器或干净画布居中，图标 `40–44pt` 使用 `accentSoft` / `preservedBg` 圆角底），覆盖全部场景：

| 场景 | 图标 | 标题 | 说明 | 操作按钮 |
|---|---|---|---|---|
| 首次启动无服务器 | `server.rack` | 直接进入 §3 连接引导页 | — | — |
| 档案库空且无账号 | `archivebox` | `档案库还是空的` | `添加抖音账号来同步点赞和收藏，或从本地文件开始归档。` | `添加账号`（主）、`本地导入` |
| 作品库空（有活跃账号） | `play.square.stack` | `档案库还是空的` | `同步或导入作品后在此查看` | `前往同步`（主）、`单链归档`、`本地导入` |
| 筛选 / 搜索无匹配 | `magnifyingglass` | `没有匹配的作品` | `调整筛选或关键词后再试` | `重置筛选` |
| 单账号 + `本地导入` 互斥 | `person.crop.circle.badge.questionmark` | `本地导入作品没有抖音账号归属` | — | `查看全部账号的本地导入`（主）、`查看「<账号>」的全部作品` |
| 已失效专区为空 | `checkmark.shield`（琥珀/青绿） | `目前还没有失效作品` | `当已归档作品在源站删除、设私密或消失时，会安全留存在这里。` | 无（正向安心态） |
| 收藏夹未同步 | `folder` | `尚未同步收藏夹` | `同步后在此查看收藏夹` | `SyncMenu`（非归档账号） |
| `/import` 未挂载 | `externaldrive.badge.xmark` | `服务器导入目录未挂载或未启用` | `将来源目录以只读方式挂载到容器后，再检测挂载状态。` | `改用上传文件`（主）、`重新检测` + 折叠 Compose 配置 |
| 队列 / 任务 / 事件空 | `tray` | `当前筛选下暂无<对象>` | — | 有筛选时提供 `清除筛选` |
| 原始 JSON 变体缺失 | `doc.text` | `当前作品没有<变体> JSON` | — | — |

### 6.2 加载骨架屏与渐进呈现

- **配色与动效**：占位块填充 `vaultSurfaceSubtle`，圆角与真实元素一致；默认克制呼吸脉冲（`opacity 0.50 ↔ 1.0`，`1.4s easeInOut`，无限往返），不使用刺眼斜向强反光；`accessibilityReduceMotion == true` 固定静态 `opacity: 0.72`。
- **各模块骨架**：
  - **仪表盘**：保留宽/窄栅格结构的 2–4 张大圆角卡片骨架，标注 `.accessibilityLabel("正在加载概览")`。
  - **作品库**：按当前断点列数渲染 12 张骨架卡（`3:4` 封面块 + 1 条 90% 宽标题线 + 1 条 55% 宽短线）。
  - **收藏夹**：渲染 8 张 `1:1` 骨架卡 + 2 行文字线。
  - **作品详情**：立刻使用入参 `WorkSummary` 渲染封面与文案，仅对缺失的作者细节、资产清单渲染紧凑行骨架。
  - **下拉刷新 & 游标续翻**：已有数据时绝不用骨架清空屏幕；下拉用系统刷新指示器，网格底部追加单行 `ProgressView` + `正在加载更多…`（末页静默显示 `共 N 条作品`）。

### 6.3 四级反馈体系与 Haptics 矩阵

| 层级 | 组件 | 位置与时长 | 适用场景 |
|---|---|---|---|
| **L1 瞬态提示** | **Liquid Glass Toast**（`.glassEffect(.regular.tint(toneTint), in: .capsule)`） | iPhone：顶部安全区下方 `8pt`（避让灵动岛，不遮底栏）；iPad/macOS：右下角距边 `16pt`。停留 **`4.8s`** 自动淡出，新 Toast 顶替旧项，支持向边缘轻滑关闭 | 操作成功（`同步任务 #12 已入队`、`Cookie 已保存`、`已标记 N 条事件`）、视角自动切换、SSE `event.created` 的未读 `warning`/`error` 事件（多账号全部视角带 `<账号名> · ` 前缀） |
| **L2 持续警示** | **`GlobalBannersView`** | 滚动工作区最顶部，折叠堆叠（详见 §2.2） | 账号过期、验证熔断、账号异常、免密非回环警告、磁盘低于阈值 |
| **L3 局部内联** | **`ErrorNotice` / `Notice`** | 紧贴所属卡片或表单提交区 | API 错误（按 `labels.ts` 完整 `error_code` 表映射中文；折叠 `详情` 含等宽错误码一键复制 + 原文；可选 `重试` 与恢复直达按钮）、API Key 只读横幅、校验提醒 |
| **L4 阻断确认** | **`.alert` / `.confirmationDialog`** | 系统原生居中 Alert（macOS）/ ActionSheet 或 Alert（iOS） | 必须二次确认的全部动作：① 取消深度对账 ② 丢弃导入批次 ③ 取消活跃上传/离开上传页 ④ 取消执行中导入 ⑤ 删除导入批次记录 ⑥ 导入/重扫前存在未保存元数据草稿 ⑦ 停用并归档账号 ⑧ 彻底删除账号 ⑨ 删除告警通道 ⑩ 吊销 API Key ⑪ 删除服务器配置 |

**iOS 触觉反馈（`.sensoryFeedback`）**：
- 任务入队 / 保存成功 / 复制成功 → `.success`
- 登录失败 / 风控熔断 / 校验拦截 → `.error`
- 深度对账取消弹出 / 磁盘或过期告警 → `.warning`
- 趋势图跨日选点 / 分段切换 / 批量勾选 → `.selection`
- 沉浸式刷库翻页吸附 / 长按触发 `LIVE` / 进度条松手 seek → `.impact(flexibility: .soft)`

### 6.4 无障碍（Accessibility）与安全隐私规范

- **色彩对比度**：全量文字与图标严格遵循 WCAG AA（普通正文 `≥ 4.5:1`，大字 `≥ 18pt` 与 UI 边界 `≥ 3:1`）；恒暗媒体浮层必须依赖 `overlayScrim` 或高不透明暗药丸保障任意亮白画面下的对比度。
- **`accessibilityReduceTransparency`**：由 `AdaptiveGlassModifier` 统一接管，将全部 Liquid Glass 替换为 §1.4.2 实底 Token（`glassCanvasSolid` / `glassSurfaceSolid` / `glassElevatedSolid` / `glassPillSolid` / `decodeCardSolid`）+ `1pt` `borderDefault` 描边，并关闭登录页环境微光。
- **`accessibilityReduceMotion`**：关闭状态点呼吸脉冲、骨架屏动画、进度条扫光、BGM 碟片旋转、玻璃形变（改交叉淡化）、zoom 页面转场（改 fade）与平滑滚回动画（改瞬时定位）。
- **`accessibilityDifferentiateWithoutColor`**：所有语义状态除色点外必须配文或不同 SF Symbol 形状（如 `ok` 勾号、`warn` 三角叹号、`danger` 八角叉/盾牌叹号、`preserved` 盾牌勾号、`progress` 旋转/箭头）。
- **`colorSchemeContrast == .increased`**：将 `borderSubtle` 提升至 `borderStrong`，增强胶囊与卡片边界区分度。
- **Dynamic Type（`.xSmall` … `.accessibility5`）**：KPI 瓷砖、检视栏键值行、仪表盘 Hero 环形图与右侧指标、筛选条操作组在无障碍大字号下使用 `ViewThatFits` 或 `@Environment(\.dynamicTypeSize.isAccessibilitySize)` 自动从横排切为纵向堆叠，禁止硬编码固定文本高度导致裁切。
- **VoiceOver 语义**：
  - 封面角标合并到卡片整体 `accessibilityLabel`，例：`“雨停后的旧街…”，视频，时长 42 秒，作者留灯片场，发布于 12 月 7 日，原作品已失效但本地已留存`。
  - Swift Charts 环形图与趋势图提供逐点 `.accessibilityLabel` / `.accessibilityValue`（及 Audio Graphs 兼容）。
  - 沉浸式刷库提供 `.accessibilityAction` 自定义动作：`上一条作品`、`下一条作品`、`播放或暂停`、`静音或取消静音`、`展开作品详情`、`切换清屏模式`。
- **最小触控热区**：iOS 所有可交互按钮、芯片、复选框热区 `≥ 44×44pt`（视觉小图标通过 `.contentShape(Rectangle())` 补足）；macOS 工具栏与紧凑控件 `≥ 28×28pt`，全键盘 `Tab` 焦点环可见。
- **客户端安全与隐私红线**：
  - **Keychain 隔离**：按服务器 UUID 存储会话 Cookie 与 API Key，访问属性 `kSecAttrAccessibleAfterFirstUnlockThisDeviceOnly`（不进入 iCloud 非预期同步或明文 `UserDefaults` / `AppStorage`）。
  - **零泄漏**：Cookie 原文、管理员口令、API Key、推送通道密钥严禁写入日志、崩溃上报、缓存文件或 URL Query；提交请求或关闭 Sheet 立即清空内存草稿字符串。
  - **敏感视图遮罩**：管理员口令、Cookie 导入区、推送凭据表单、一次性 API Key 弹窗均附加 `.privacySensitive()`，App 切入后台任务切换器时自动模糊。
  - **敏感剪贴板**：复制新签发 API Key 时，iOS 使用 `UIPasteboard.general.setItems([[UTType.utf8PlainText.identifier: key]], options: [.localOnly: true, .expirationDate: Date().addingTimeInterval(60)])`（禁用通用剪贴板接力并 60 秒过期）；macOS 附加 `org.nspasteboard.TransientType` 与 `org.nspasteboard.ConcealedType`。
  - **受信任外链白名单**：复用 `safety.ts` 规则，仅允许打开 `https`、无自定义端口与凭据且域名属于 `douyin.com` / `iesdouyin.com`（及其子域）的 `share_url`。
  - **远端 ID 与本地 ID 双轨边界**：客户端展示并支持 `local_[0-9a-f]{16}` 作品的离线浏览、详情与 JSON 查看，但对其**隐藏/禁用**「重试下载」「重试归档」等触发抖音上游请求的操作（严格对齐 `AGENTS.md` §6）。

---

## 7. 附录：工程组件建议、枚举映射速查与验收清单

### 7.1 推荐 SwiftUI 视图与模块目录边界

```text
apple/DyVault/
├── DesignSystem/
│   ├── VaultColors.swift            # 明暗动态色、6 账号色、图表 8 色、JSON 5 色、恒暗 overlay
│   ├── VaultTypography.swift        # 排印样式与 monospacedDigit / compact 格式化
│   ├── VaultGlass.swift             # AdaptiveGlassModifier、reduceTransparency 降级封装
│   ├── VaultSymbols.swift           # SF Symbols 集中常量映射
│   └── Components/
│       ├── StatusPill.swift         # 6 语义 Tone 胶囊 + DifferentiateWithoutColor 图标
│       ├── AccountBadgeView.swift   # xs/sm/md/lg 账号标识（含归档虚线态）
│       ├── DownloadRetryMetaView.swift # 6 态重试胶囊 + 每秒倒计时
│       ├── ErrorNoticeView.swift    # error_code 中文映射 + 折叠详情 + 复制错误码
│       ├── GlobalBannersView.swift  # 账号告警 / 非回环 / 低磁盘折叠横幅
│       ├── ToastOverlayView.swift   # L1 悬浮玻璃 Toast
│       └── SkeletonViews.swift      # 仪表盘 / 作品 / 收藏夹 / 行骨架
├── App/
│   ├── DyVaultApp.swift             # Scene、macOS Commands 快捷键菜单
│   ├── RootShellView.swift          # SizeClass 分流（iPhone TabView / iPad & macOS SplitView）
│   └── Onboarding/
│       ├── ServerOnboardingView.swift
│       └── ServerManagerSheet.swift
└── Features/
    ├── Dashboard/                   # 6 张统计卡 + Swift Charts 环形/趋势图
    ├── Library/                     # LibraryView、WorkFilterBar、AdvancedFilterSheet、WorkCard
    ├── Detail/                      # WorkDetailView、MediaStageView、VVCFallbackCard、BgmBar、WorkInspectorView、RawJsonViewer
    ├── ImmersiveFeed/               # ImmersiveFeedView、FeedPlayerPool、FeedOverlayChrome、FeedScrubber
    ├── Collections/                 # CollectionsView、CollectionCollageCard
    ├── Ingest/                      # IngestSheet、ClipboardLinkBanner、IngestProgressView
    ├── Imports/                     # ImportView、UploadSourceView、DirectoryBrowserView、ImportPreviewView、CandidateOverrideSheet、ImportExecutionView
    ├── Jobs/                        # JobsConsoleView、TriggerSyncCard、DownloadQueuePanel、JobsHistoryPanel、EventsFeedPanel
    └── Settings/                    # SettingsView、AccountsSection、CookieImportSheet、NotificationsSection、NotificationChannelSheet、DownloadSettingsSection、SecuritySettingsSection、OneTimeApiKeySheet
```

### 7.2 API Key 与管理员密码会话权限速查（基于 `backend/app/security/auth.py`）

| 能力 | `local` 免密 | `password` 密码会话 | `password` API Key (`Bearer`) |
|---|---|---|---|
| 概览 / 作品库 / 刷库 / 详情 / 原始 JSON / 收藏夹 | ✅ 完整 | ✅ 完整 | ✅ 完整 |
| 媒体内联流 & 原文件下载 & SSE 实时流 | ✅ 完整 | ✅ 完整 | ✅ 完整 |
| 单链归档 / 手动同步与取消 / 下载重试 / 事件已读 | ✅ 完整 | ✅ 完整 | ✅ 完整 |
| 本地离线导入（上传、目录扫描、预检、提交、管理批次） | ✅ 完整 | ✅ 完整 | ✅ 完整 |
| 抖音账号增删改、Cookie 导入、探测、暂停/恢复、归档 | ✅ 完整 | ✅ 完整 | ✅ 完整 |
| 全局同步与下载策略读取与修改 | ✅ 完整 | ✅ 完整 | ✅ 完整 |
| 外接存储、迁移与清理 | ✅ 完整 | ✅ 完整 | 🔒 基础统计摘要 |
| 外部告警推送通道 — 列表查看（`GET`） | ✅ 可用 | ✅ 可用 | ✅ 只读可见 |
| 外部告警推送通道 — 新增/编辑/启停/删除/测试 | ✅ 可用 | ✅ 可用 | 🔒 **禁用（403）+ 只读横幅** |
| API Key — 列表查看（`GET`） | ⛔ 隐藏（403） | ✅ 可用 | ✅ 只读可见 |
| API Key — 创建 / 吊销（`POST`/`DELETE`） | ⛔ 隐藏（403） | ✅ 可用 | 🔒 **禁用（403）+ 只读横幅** |

### 7.3 核心枚举 → 中文文案、语义色与 SF Symbol 速查

| 类别 | 枚举值 | 中文文案 | Tone | SF Symbol |
|---|---|---|---|---|
| **账号状态** | `active` / `unconfigured` / `paused_manual` / `session_expired` / `verification_required` / `error` | 正常 / 待配置 / 已暂停 / 登录过期 / 需人工验证 / 异常 | `ok` / `neutral` / `neutral` / `warn` / `danger` / `danger` | `checkmark.circle.fill` / `circle.dashed` / `pause.circle.fill` / `key.fill` / `exclamationmark.shield.fill` / `octagon.fill` |
| **失效保护** | `missing_from_source` / `deleted_upstream` / `private_upstream` / `story_25_filtered` / `restricted_upstream` / `unknown` | 列表消失 / 上游已删 / 已设私密 / 日常过期 / 访问受限 / 状态未知 | `preserved`（已留存） | `shield.checkered` |
| **归档状态** | `archived` / `downloading` / `pending` / `partial` / `metadata_only` / `failed` | 已归档 / 下载中 / 排队中 / 部分完成 / 仅元数据 / 失败 | `ok` / `progress` / `neutral` / `warn` / `neutral` / `danger` | `checkmark.circle` / `arrow.down.circle` / `clock` / `circle.lefthalf.filled` / `archivebox` / `exclamationmark.circle` |
| **作品类型** | `video` / `image_album` / `live_album` / `unknown` | 视频 / 图文 / 实况 / 未知 | 图表色 | `film` / `photo.on.rectangle` / `livephoto` / `doc` |
| **任务状态** | `queued` / `running` / `paused_auth` / `paused_verification` / `succeeded` / `partial_succeeded` / `failed` / `canceled` | 排队中 / 运行中 / 鉴权暂停 / 验证熔断 / 已完成 / 部分成功 / 失败 / 已取消 | `neutral` / `progress` / `warn` / `danger` / `ok` / `warn` / `danger` / `neutral` | `clock` / `arrow.trianglehead.2.clockwise` / `key.fill` / `exclamationmark.shield.fill` / `checkmark.circle.fill` / `exclamationmark.triangle.fill` / `xmark.circle.fill` / `slash.circle` |
| **导入匹配** | `new` / `merge_missing` / `duplicate_skip` / `conflict` / `error` | 新建 / 合并补全 / 重复跳过 / 冲突 / 异常 | `ok` / `progress` / `neutral` / `danger` / `danger` | `plus.circle` / `arrow.triangle.merge` / `doc.on.doc` / `exclamationmark.triangle` / `xmark.octagon` |
| **事件级别** | `info` / `warning` / `error` | 信息 / 警告 / 错误 | `progress` / `warn` / `danger` | `info.circle.fill` / `exclamationmark.triangle.fill` / `xmark.octagon.fill` |

### 7.4 实现后 UI/UX 走查验收清单

- [ ] **材质纪律**：零 Glass-on-Glass 嵌套；`WorkCard`、`CollectionCard`、仪表盘卡片、列表行、JSON 区域均为纯语义实底；所有悬浮玻璃邻组均包在 `GlassEffectContainer` 中；`accessibilityReduceTransparency` 下完整切换至实底 Token 且对比度达标。
- [ ] **品牌一致性**：无抖音青红霓虹装饰；「已失效·已留存」全站统一暖琥珀金护盾色；无删除已归档媒体入口；明暗双主题与跟随系统切换流畅；详情舞台与沉浸式刷库恒暗。
- [ ] **三端导航**：iPhone 5 Tab 悬浮底栏随下滑收缩（`.tabBarMinimizeBehavior(.onScrollDown)`），`已失效`/`本地导入`/`账号切换`/`搜索`/`未读告警`/`+` 全部单手可达；iPad/macOS `NavigationSplitView` 侧栏、Toolbar、`.inspector` 与全部键盘快捷键工作正常。
- [ ] **鉴权与多服务器**：`local` 免密、`password` 密码会话、`password` API Key 三模式畅通；API Key 模式下外部告警推送通道与 API Key 管理清晰呈现只读横幅与禁用态；切换/删除服务器清理内存态与 Keychain，无凭据泄漏进 URL Query 或日志。
- [ ] **功能 1:1 完备**：概览 6 卡 + Swift Charts 交互、作品库 6 排序（含 `source_order` 禁用矩阵）+ 失效原因细分 + 远程作者搜索、详情恒暗舞台（VVC 降级 / 图文缩放 / LIVE×BGM 静音联动 / 4 变体可搜索 JSON）、收藏夹智能拼贴与单夹同步、单链归档剪贴板检测 + 4 步 SSE 追踪、本地导入 3 步流程（上传 + 相册/拖放 + `/import` 浏览 + 元数据覆写）、任务台 5 态队列 + 深扫取消二次确认 + 事件中心、账号 5 推荐键诊断 + 5 格式 Cookie 导入 + 5 类告警通道 + 全局参数退避预览 + 一次性 API Key 锁定弹窗全部齐备。
- [ ] **沉浸式刷库**：120Hz 纵滑整页吸附、macOS 滚轮防连跳与 `↑`/`↓` 切换、首帧封面淡出无黑闪、3 实例播放器池回收、视频进度条拖放放大与时间气泡、图文水平正交轮播、实况长按与 `LIVE` 锁定、VVC/存根降级不阻断翻页、退出精准回写列表锚点、互动数字诚实展示为只读快照。
- [ ] **无障碍与异常态**：Dynamic Type 超大字号无裁切、`reduceMotion` 动效关闭、`differentiateWithoutColor` 非纯色区分、VoiceOver 语义与沉浸式自定义动作完整、iOS 最小 `44×44pt` 热区。
