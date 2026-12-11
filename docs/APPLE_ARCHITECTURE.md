# APPLE_ARCHITECTURE.md — dy-vault 原生 iOS & macOS（Liquid Glass）客户端技术架构

> **状态**：架构设计定稿（待按分期实施）  
> **对齐后端版本**：`dy-vault v0.1.0`（`/api/v1`，零后端改动）  
> **最低系统版本**：`iOS 26.0+`（iPhone & iPad）/ `macOS 26.0+`（Apple Silicon & Intel 视 Xcode 27 SDK 支持为准）  
> **参考工具链基线**：Xcode `27.2` · iOS `27.2` / macOS `27.2` SDK · XcodeGen `2.46.0` · Swift 6 严格并发模式  
> **开源协议**：`Apache-2.0`（见 [LICENSE](../LICENSE)）  
> **配套文档**：[ARCHITECTURE.md](../ARCHITECTURE.md) · [DATA_MODEL.md](./DATA_MODEL.md) · [API.md](./API.md) · [UI_DESIGN.md](./UI_DESIGN.md) · [ROADMAP.md](../ROADMAP.md) · [AGENTS.md](../AGENTS.md)

---

## 0. 设计目标、功能映射与安全底线

### 0.1 核心设计目标

1. **后端零改动，100% 贴合源码契约**：所有能力严格建立在当前 `backend/app/api/v1/` 已公开的 **11 个路由模块 / 63 个端点**之上，不新增接口、不放宽 CSRF/Cookie 安全策略、不引入 URL query token。
2. **单一 Multiplatform 工程 + 纯净共享核心**：根目录新增 `apple/`，由 `apple/project.yml`（XcodeGen）生成 `DyVault.xcodeproj`；所有模型、鉴权、网络、SSE、媒体策略、缓存与状态编排收敛至无 UIKit/AppKit 强耦合的本地 Swift Package `apple/Packages/DyVaultCore`。
3. **100% 原生 Liquid Glass，零旧版兼容包袱**：直接面向 `iOS 26.0+` / `macOS 26.0+`，采用原生 `NavigationSplitView`、`TabView`（iPhone 紧凑宽度配合 `.tabBarMinimizeBehavior(.onScrollDown)` 与 `.search` 角色）、`.glassEffect(...)` 与 `GlassEffectContainer`、Swift Charts 及原生 `AVFoundation` / `ImageIO`；`DyVaultCore` 与 App 目标默认**零第三方依赖**。
4. **多服务器管理与三模式鉴权等价性**：支持配置并切换多台自托管 `dy-vault` 实例，支持 `local` 免密直连、`password` 管理员密码登录（Session Cookie，与 Web 端 100% 等价管理权）及 `password` API Key（`Authorization: Bearer dyv_...`，对仅限 Session 的管理端点显式降级为只读提示）。
5. **不可变归档与合规安全底线**（遵守 [AGENTS.md](../AGENTS.md) §6）：
   - 客户端**绝不提供删除已归档作品的入口或逻辑**（后端亦无 `DELETE /api/v1/works/{work_id}`）。注：保留与 Web 一致的「删除无任何关联记录的抖音账号（`can_delete == true`）」与「删除本地导入暂存批次（仅删 staging/batch 记录，不影响已入库作品）」，并在确认弹窗中明确说明语义边界。
   - 会话 Cookie 与 API Key **必须仅存于 Keychain**（设备本地、不同步）；严禁写入 `UserDefaults`、普通 JSON 文件、`HTTPCookieStorage.shared`（防明文 `.binarycookies` 落盘）、日志、崩溃上下文或 Git。
   - **默认不持久化明文管理员密码**：登录换取可撤销的 `dy_vault_session`（服务端默认 TTL 14 天）后立即清空内存表单；过期时结合系统密码自动填充重新登录。
   - 遇到抖音账号 `session_expired` / `verification_required` 时仅展示熔断状态并引导人工处理，绝不内嵌任何验证码破解或风控绕过逻辑。

### 0.2 与 Web 端模块映射及原生扩展

对照 `frontend/src/components/Layout/AppShell.tsx` 导航定义：

| # | 模块 | Web 路由 | Apple 客户端核心形态 | 关键 API / 说明 |
|---|---|---|---|---|
| 1 | **概览（Dashboard）** | `/dashboard` | KPI 卡片、Swift Charts 7–90 天趋势图、5 维分布图、存储空间、待人工关注下载 + 快捷重试、近期任务 | `GET /system/dashboard`（Web 默认 `days=14`，后端默认 `30`） |
| 2 | **作品库（Library）** | `/`、`/works/:id` | 全局搜索（≤12 词，280 ms 防抖）、多维筛选、作者索引/筛选、自适应瀑布/网格、作品详情（媒体舞台 + 元数据 + 关联关系 + 收藏夹 + 快照 + 4 种 Raw JSON + 重试下载）、单链归档弹窗 | `GET /works`、`GET /works/{id}`、`GET /works/{id}/raw`、`POST /works/{id}/retry`、`POST /works/ingest`、`GET /authors` |
| 3 | **已失效（Unavailable）** | `/?availability=unavailable` | 独立导航项，复用作品库与沉浸式刷库引擎，预置 `availability=unavailable`，突出保留归档播放与 `raw_tombstone.json` | 复用 `GET /works?availability=unavailable` |
| 4 | **收藏夹（Collections）** | `/collections`、`/collections/:id` | 4 图拼贴卡片、已归档/已失效计数、`removed_from_source` 徽标、iPad/macOS 侧栏置顶前 5 项；详情页复用作品库并启用 `source_order` 排序 | `GET /collections`、`GET /collections/{id}`、`GET /works?collection_id=...` |
| 5 | **本地导入（Imports）** | `/import` | 文件/文件夹上传（iOS `fileImporter` / `PhotosPicker`；macOS `NSOpenPanel` / 拖拽递归）+ 服务器 `/import` 目录扫描 + 批次管理 + 候选修正 `overrides` + 批量勾选 + 提交/取消/删暂存批次；上传中离页/切服二次确认 | `/imports/*`（14 端点；注：所有写端点在 **`local` 与 `session`** 模式均需 `Origin`） |
| 6 | **同步任务（Jobs）** | `/jobs` | 任务列表与触发/取消、下载队列（多选 `status`、实时 SSE 进度条、失败重试）、系统事件与未读告警（单条/批量已读） | `/jobs/*`、`/downloads/*`、`/events` |
| 7 | **设置（Settings）** | `/settings` | 抖音账号 CRUD/Cookie 导入（≤512 KiB）/探测/暂停/恢复/归档、20 项 `RuntimeSettings` 表单、5 类告警推送通道（≤64 KiB，`bearer` 只读降级）、API Key 管理（`session` 可读写、`bearer` 只读、`local` 隐藏）、**原生新增：多服务器管理与本地缓存清理** | `/accounts/*`、`/settings`、`/storage/*`、`/notification-channels/*`、`/auth/api-keys*` |
| 8 | **博主（Creators）** | `/creators`、`/creators/:id` | 按账号订阅、添加或绑定本地博主、合并、同步，详情联动作品筛选、任务与导入 | `/creators/*`、`/works?creator_id=...` |
| +1 | **沉浸式刷库（ImmersiveFeed）** | 原生新增 | 从作品库 / 已失效 / 收藏夹 / 作者页任意作品无缝进入全屏垂直分页刷库，复用当前筛选快照与游标续加载，3 槽位 `AVPlayer` 池 | 复用 `GET /works`（`cursor` 模式）+ `GET /works/{id}` 滑窗预取 |

### 0.3 高风险后端边界速览（源码核对结论）

实现与审查阶段必须逐条验证以下 9 处已从后端源码核实的高风险边界：

| 风险点 | 源码位置 | 若按常规直觉实现将触发的故障 | 本架构处理方案 |
|---|---|---|---|
| `local` 模式导入写接口仍强制 CSRF | `backend/app/api/v1/imports.py:30-32` | 仅在 `password+session` 注入 `Origin` 会导致 `local` 模式导入返回 `403 FORBIDDEN` | `local` 与 `session` 的全部不安全方法（`POST`/`PATCH`/`PUT`/`DELETE`）统一注入同源 `Origin` |
| `/auth/login` 与 `/auth/logout` 无条件校验 CSRF | `backend/app/security/auth.py:308-309` | 甚至在 `auth_mode == "local"` 时访问也会先校验 `Origin`/`Referer` | 对上述两路径无条件注入唯一严格同源 `Origin`（剥离子路径 `root_path`） |
| `GET /api/v1/auth/me` 不返回 `via` 字段 | `backend/app/api/v1/auth.py:35-38` | 客户端无法仅靠 `/auth/me` 区分当前是 `session` 还是 `bearer` | 由 `ServerProfile.authMethod` 联合 `AuthView` 计算 `ServerCapabilities`，并结合 `403` 防御性提示 |
| 后端 Cookie 校验优先于 Bearer | `backend/app/security/auth.py:313-341` | 若 Bearer 模式意外残留旧 Cookie，后端按 `session` 鉴权并因缺少 `Origin` 拒绝写请求 | 按 `serverId` 独立 `ephemeral` 会话，Bearer/Local 模式严禁读写或发送 `Cookie` 头 |
| `Secure` Cookie 落到明文 `http://` | `backend/app/api/v1/auth.py:131-139` | `login` 返回 `200`，但后续请求因 Cookie 标 `Secure` 被跳过，陷入 401 循环 | 登录响应立即检查 `cookie.isSecure && origin.scheme == .http`，中止登录并给出服务端配置诊断 |
| `source_order` 账号计数**含已归档账号** | `backend/app/repositories/work_query.py:167-170` | 仅剩 1 个活跃账号 + 1 个已归档账号时省略 `account_id` 触发 `422` | 判断 `allAccounts.count > 1`（包含 `isArchived == true`）时强制附带 `account_id` 或禁用 `source_order` |
| 单文件上传 `[` 前缀触发 JSON 向量解析 | `backend/app/importers/upload_stream.py:174-181` | 上传单个名为 `[合集] demo.mp4` 的文件时被误当 JSON 解析并报 `422 INVALID_MULTIPART` | 与 Web `uploadFiles.ts:51` 一致：`files.count == 1` 且去前导空白后以 `[` 开头时序列化为 `["..."]` |
| `WorkSummary` 不含 `media_assets` | `backend/app/api/v1/schemas.py:334-376` | 刷库列表拿到后无法直接构造视频 `stream_url` | 刷库引擎先用封面零黑屏首绘，再做 `[current-2, current+3]` 优先级 `GET /works/{id}` 滑窗预取 |
| Swift `AsyncBytes.lines` 吞空行 | Foundation `AsyncLineSequence` | 直接迭代 `bytes.lines` 会丢失 `\n\n` 帧分隔符，导致 SSE 事件粘包/挂死 | 基于 `URLSession.AsyncBytes` 原始字节流手写 RFC/WHATWG SSE 增量帧解析器 |

---

## 1. 仓库目录结构与 `xcodegen` 配置规划

### 1.1 `apple/` 目录结构

```text
apple/
├── project.yml                                # XcodeGen 单一工程定义（生成 DyVault.xcodeproj）
├── Config/
│   ├── Base.xcconfig                          # 共享编译选项（SWIFT_VERSION=6.0、警告策略等）
│   ├── Debug.xcconfig                         # 调试配置，可选引入 Local.xcconfig
│   ├── Release.xcconfig                       # 发布配置，可选引入 Local.xcconfig
│   └── Local.xcconfig.example                 # 模板：DEVELOPMENT_TEAM / PRODUCT_BUNDLE_IDENTIFIER 覆盖（真实 Local.xcconfig 不入库）
├── App/
│   ├── DyVaultApp.swift                       # @main 入口、WindowGroup、Settings scene（macOS）、生命周期挂钩
│   ├── Info/
│   │   ├── Info-iOS.plist                     # 仅放置 GENERATE_INFOPLIST_FILE 外需结构化声明的键（ATS / 方向 / 权限文案）
│   │   └── Info-macOS.plist                   # macOS ATS / 类别 / 文档声明
│   ├── Entitlements/
│   │   ├── DyVault-iOS.entitlements           # keychain-access-groups
│   │   └── DyVault-macOS.entitlements         # App Sandbox、network.client、user-selected.read-write、downloads.read-write、keychain-access-groups
│   ├── Assets.xcassets/                       # Liquid Glass 分层 AppIcon、AccentColor（Brand）、语义色板
│   ├── Platform/
│   │   ├── PlatformImage.swift                # CGImage -> SwiftUI Image / UIImage / NSImage 轻量桥接
│   │   ├── MediaExporter.swift                # iOS ShareLink/UIActivityViewController/PHPhotoLibrary；macOS NSSavePanel/NSWorkspace
│   │   └── AudioSessionController.swift       # iOS AVAudioSession .ambient/.playback 切换（macOS 为空实现）
│   ├── Navigation/
│   │   ├── RootView.swift                     # 服务器引导/登录门禁 -> AppShellView
│   │   ├── AppShellView.swift                 # iPad/macOS NavigationSplitView；iPhone TabView（Liquid Glass）
│   │   ├── AppRoute.swift                     # Hashable 路由与 AccountScope 透传
│   │   └── GlobalBannersView.swift            # non_loopback_warning、SSE 断连/降级、账号熔断告警条
│   └── Features/
│       ├── Servers/                           # 服务器列表、新增/编辑（URL 安全提示）、密码登录、API Key 配置
│       ├── Dashboard/                         # 概览页与 Swift Charts 组件
│       ├── Library/                           # 作品库/已失效页、筛选面板、作者索引、单链归档 Sheet
│       ├── WorkDetail/                        # 作品详情、视频/降级卡、图集+实况舞台、元数据检视器、Raw JSON 查看器
│       ├── Feed/                              # 原生「上下滑沉浸式刷库」视图、手势与键盘快捷键
│       ├── Collections/                       # 收藏夹列表与详情
│       ├── Imports/                           # 上传分片、目录浏览、批次列表、候选项编辑与提交确认
│       ├── Jobs/                              # 同步任务、下载队列（局部订阅进度 Store）、系统事件
│       ├── Settings/                          # 账号管理、Cookie 导入抽屉、运行时参数、告警推送通道、API Key、缓存清理
│       └── Shared/                            # AuthenticatedAsyncImage、状态胶囊、错误提示、空态占位
└── Packages/
    └── DyVaultCore/
        ├── Package.swift                      # 本地 Swift Package（Swift 6，iOS 26 / macOS 26，零外部依赖）
        ├── Sources/DyVaultCore/
        │   ├── Models/                        # 全部 /api/v1 DTO、枚举、PatchField、JSONValue、APIErrorEnvelope
        │   ├── Storage/                       # ServerProfileStore、SecretStore、KeychainSecretStore、PreferencesStore
        │   ├── Auth/                          # CanonicalOrigin、ServerURLValidator、SessionCookieJar、AuthCoordinator、ServerCapabilities
        │   ├── Networking/                    # APIClient、Endpoint、MultipartFileBuilder、URLSessionFactory、RedirectGuard、Redactor
        │   ├── SSE/                           # SSEParser、SSEEvent、SSEClient、InvalidationBus
        │   ├── Media/                         # MediaURLResolver、MediaAssetFactory、CodecPreflight、LiveAlbumPairing、AlbumAudioCoordinator、AuthenticatedImageCache、MediaDownloadService
        │   └── State/                         # VaultSession、AppContainer、DownloadProgressStore、ImportProgressStore、ImmersiveFeedEngine、各模块 ViewModel/Store
        └── Tests/DyVaultCoreTests/
            ├── Support/                       # MockURLProtocol、InMemorySecretStore、TestClock、FakePlayerSlot、Fixtures
            ├── Auth/                          # Origin 规范化、三模式注入、CSRF、Secure Cookie、401 去重、Redirect 隔离
            ├── Networking/                    # Redactor、APIErrorEnvelope、PatchField、Int64、MultipartFileBuilder、WorksQuery 校验
            ├── SSE/                           # SSEParser 字节/UTF-8 边界、10 事件解码、退避/503/resync、节流与终态清除
            ├── Media/                         # MediaURLResolver、CodecPreflight、LiveAlbumPairing、AudioCoordinator、ImageCache ETag/LRU
            └── State/                         # ImmersiveFeedEngine 滑窗、游标去重、3 槽位复用、跨服隔离
```

> **后续实现 PR 需同步更新根目录 `.gitignore`**（本设计任务不修改其他文件）：建议追加 `apple/DyVault.xcodeproj/`、`apple/Config/Local.xcconfig`、`apple/.build/`、`apple/Packages/DyVaultCore/.build/`、`apple/Packages/DyVaultCore/.swiftpm/`，以 `apple/project.yml` 作为工程单一事实来源，避免团队 ID 与个人 xcuserdata 泄漏入库。

### 1.2 `apple/project.yml` 声明式配置

```yaml
name: DyVault
options:
  minimumXcodeGenVersion: "2.42.0"
  bundleIdPrefix: com.dyvault
  createIntermediateGroups: true
  defaultConfig: Debug
  deploymentTarget:
    iOS: "26.0"
    macOS: "26.0"
  groupSortPosition: top
  usesTabs: false
  indentWidth: 4
  tabWidth: 4

configFiles:
  Debug: Config/Debug.xcconfig
  Release: Config/Release.xcconfig

packages:
  DyVaultCore:
    path: Packages/DyVaultCore

settings:
  base:
    MARKETING_VERSION: "0.1.0"
    CURRENT_PROJECT_VERSION: "1"
    SWIFT_VERSION: "6.0"
    SWIFT_STRICT_CONCURRENCY: complete
    ENABLE_USER_SCRIPT_SANDBOXING: YES
    ENABLE_MODULE_VERIFIER: YES
    STRING_CATALOG_GENERATE_SYMBOLS: YES
    DEVELOPMENT_LANGUAGE: zh-Hans
    LOCALIZATION_PREFERS_STRING_CATALOGS: YES

targets:
  DyVault:
    type: application
    platform: [iOS, macOS]
    deploymentTarget:
      iOS: "26.0"
      macOS: "26.0"
    sources:
      - path: App
        excludes:
          - "Info/**"
          - "Entitlements/**"
    dependencies:
      - package: DyVaultCore
        product: DyVaultCore
    settings:
      base:
        PRODUCT_NAME: dy-vault
        PRODUCT_MODULE_NAME: DyVault
        PRODUCT_BUNDLE_IDENTIFIER: com.dyvault.app
        GENERATE_INFOPLIST_FILE: YES
        ASSETCATALOG_COMPILER_APPICON_NAME: AppIcon
        ASSETCATALOG_COMPILER_GLOBAL_ACCENT_COLOR_NAME: AccentColor
        INFOPLIST_KEY_CFBundleDisplayName: dy-vault
        INFOPLIST_KEY_ITSAppUsesNonExemptEncryption: NO
        SWIFT_EMIT_LOC_STRINGS: YES
        CODE_SIGN_STYLE: Automatic
      configs:
        Debug:
          SWIFT_ACTIVE_COMPILATION_CONDITIONS: "$(inherited) DEBUG"
    platformSettings:
      iOS:
        base:
          TARGETED_DEVICE_FAMILY: "1,2"
          INFOPLIST_FILE: App/Info/Info-iOS.plist
          CODE_SIGN_ENTITLEMENTS: App/Entitlements/DyVault-iOS.entitlements
          SUPPORTS_MACCATALYST: NO
          SUPPORTS_XR_DESIGNED_FOR_IPHONE_IPAD: NO
          INFOPLIST_KEY_UIApplicationSupportsIndirectInputEvents: YES
          INFOPLIST_KEY_UILaunchScreen_Generation: YES
      macOS:
        base:
          INFOPLIST_FILE: App/Info/Info-macOS.plist
          CODE_SIGN_ENTITLEMENTS: App/Entitlements/DyVault-macOS.entitlements
          INFOPLIST_KEY_LSApplicationCategoryType: public.app-category.utilities
          COMBINE_HIDPI_IMAGES: YES

schemes:
  DyVault:
    build:
      targets:
        DyVault: all
    run:
      config: Debug
    test:
      config: Debug
      targets:
        - DyVaultCore/DyVaultCoreTests
    profile:
      config: Release
    archive:
      config: Release

  DyVaultCore:
    build:
      targets:
        DyVaultCore: all
    test:
      config: Debug
      targets:
        - DyVaultCore/DyVaultCoreTests
```

> **说明**：`apple/Config/Debug.xcconfig` 与 `Release.xcconfig` 末尾使用 `#include? "Local.xcconfig"`；开发者若需真机签名或调整 macOS Data Protection Keychain 归属，仅在未入库的 `Local.xcconfig` 中覆盖 `DEVELOPMENT_TEAM` 与 `PRODUCT_BUNDLE_IDENTIFIER`（Bundle ID 建议默认 `com.dyvault.app`，私有分发时改为 `com.<your-org>.dy-vault` 并同步 Keychain group `$(AppIdentifierPrefix)$(PRODUCT_BUNDLE_IDENTIFIER)`）。  
> 如 XcodeGen `2.46.0` 在 `DyVault` scheme 引用本地 package test target 时存在版本差异，可将 `DyVaultCoreTests` 单独通过 `swift test --package-path apple/Packages/DyVaultCore` 运行，并在 `project.yml` 的 `DyVault` scheme 省略 package test 引用。

### 1.3 `apple/Packages/DyVaultCore/Package.swift`

```swift
// swift-tools-version: 6.1
import PackageDescription

let package = Package(
    name: "DyVaultCore",
    defaultLocalization: "zh-Hans",
    platforms: [
        .iOS(.v26),
        .macOS(.v26),
    ],
    products: [
        .library(
            name: "DyVaultCore",
            targets: ["DyVaultCore"]
        ),
    ],
    targets: [
        .target(
            name: "DyVaultCore",
            path: "Sources/DyVaultCore"
        ),
        .testTarget(
            name: "DyVaultCoreTests",
            dependencies: ["DyVaultCore"],
            path: "Tests/DyVaultCoreTests",
            resources: [
                .process("Support/Fixtures"),
            ]
        ),
    ],
    swiftLanguageModes: [.v6]
)
```

> 注：实际初始化阶段若 Xcode 27.2 提示更新 tools version，可按本机 `swift --version` 保持 `6.1` 或升级至 `6.2`；保持 `.v6` 严格语言模式与零外部依赖不变。

### 1.4 Targets、Entitlements 与权限声明

| Target | 类型 | 平台 | 职责 |
|---|---|---|---|
| `DyVault` | Multiplatform Application | `iOS 26.0+`, `macOS 26.0+` | Liquid Glass 界面层、系统文件/相册/分享桥接、`AVAudioSession`、App 生命周期 |
| `DyVaultCore` | Local Swift Package Library | `iOS 26.0+`, `macOS 26.0+` | 业务模型、Keychain 存储、三模式鉴权、网络与 Multipart、SSE、媒体策略与缓存、状态机 |
| `DyVaultCoreTests` | Swift Package Test Target | macOS host / iOS Simulator | 基于 `URLProtocol` Mock 与内存替身的全量契约与状态机单测 |

**`apple/App/Entitlements/DyVault-iOS.entitlements`**：
```xml
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>keychain-access-groups</key>
    <array>
        <string>$(AppIdentifierPrefix)$(PRODUCT_BUNDLE_IDENTIFIER)</string>
    </array>
</dict>
</plist>
```

**`apple/App/Entitlements/DyVault-macOS.entitlements`**：
```xml
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>com.apple.security.app-sandbox</key>
    <true/>
    <key>com.apple.security.network.client</key>
    <true/>
    <key>com.apple.security.files.user-selected.read-write</key>
    <true/>
    <key>com.apple.security.files.downloads.read-write</key>
    <true/>
    <key>keychain-access-groups</key>
    <array>
        <string>$(AppIdentifierPrefix)$(PRODUCT_BUNDLE_IDENTIFIER)</string>
    </array>
</dict>
</plist>
```

- **最小权限说明**：
  - 明确**不申请** `com.apple.security.network.server`（纯客户端，不监听本地端口）。
  - `com.apple.security.files.user-selected.read-write` 覆盖两类用户显式授权场景：`NSOpenPanel`/`.fileImporter`/拖拽选择本地待导入文件与文件夹（递归访问须在作用域内配对调用 `startAccessingSecurityScopedResource()` / `stopAccessingSecurityScopedResource()`），以及 `NSSavePanel`/`.fileExporter` 导出原文件。
  - `com.apple.security.files.downloads.read-write` 用于 macOS 原文件「快速保存到下载文件夹」；若后续上架 App Store 希望进一步收紧沙箱权限，可移除该键并统一走 `NSSavePanel`。
  - `keychain-access-groups` 在 macOS 上为启用 `kSecUseDataProtectionKeychain: true` 的前提条件（见 §3.1）。

**关键 `Info.plist` 权限文案**：
- `Info-iOS.plist`：
  - `NSLocalNetworkUsageDescription`（**必填**，缺失会导致 iOS 静默拒绝连接 `192.168.x.x` / `*.local`）：“用于连接您局域网内自托管的 dy-vault 服务器以同步与浏览个人归档媒体。”
  - `NSPhotoLibraryAddUsageDescription`（仅添加权限，不申请全库读取）：“用于将您选择的已归档图片或视频原文件保存到系统相册。”
  - `UISupportedInterfaceOrientations`（iPhone）：`Portrait`、`LandscapeLeft`、`LandscapeRight`（便于横屏播放视频）；iPad（`~ipad`）支持全部 4 个方向。

### 1.5 ATS（App Transport Security）与自托管 HTTP 策略

`dy-vault` 默认部署在 `127.0.0.1:8080`，常见自托管接入形态包括：① 本机回环；② 局域网 RFC 1918 / ULA / `.local`；③ Tailscale CGNAT（`100.64.0.0/10`）或内网私有 DNS（`*.home.arpa`、`*.lan`、`*.ts.net`）；④ 公网反代 HTTPS。

1. **仓库默认 ATS 基线（`Info-iOS.plist` 与 `Info-macOS.plist`）**：
   ```xml
   <key>NSAppTransportSecurity</key>
   <dict>
       <key>NSAllowsLocalNetworking</key>
       <true/>
   </dict>
   ```
   - 默认放行 `localhost`、`127.0.0.1`、`::1`、`*.local` 与局域网本地路由 IP 字面量（含 `URLSession` 与现代 `AVFoundation` 本地流），同时强制公网域名走 TLS 1.2+。
   - **重要提示（Apple ATS 规则）**：切勿同时设置 `NSAllowsArbitraryLoads = true` 与 `NSAllowsArbitraryLoadsForMedia = true`，否则系统会忽略 `NSAllowsArbitraryLoads`。
2. **Tailscale `100.64.0.0/10` 与私有分流 DNS 的 HTTP 限制**：
   - VPN `utun` 路由（如 `http://100.64.x.y:8080`）或非 `.local` 自定义域名（如 `http://vault.home.arpa:8080`、`http://nas.tailnet.ts.net:8080`）可能不被系统判定为 Local Networking 而被 ATS 拦截（`NSURLErrorAppTransportSecurityRequiresSecureConnection = -1022`）。
   - **首选方案**：建议用户为 Tailscale / 内网域名启用 HTTPS（例如 `tailscale cert` 或反向代理 + 自建 CA 信任证书）。客户端捕获 `-1022` 时展示针对性诊断，明确区分「系统 ATS 拦截明文非局域网 HTTP」与「网络不可达」。
   - **可选自签分发开关**：可在 `apple/Config/Local.xcconfig` 文档化说明如何针对个人自托管侧载构建开启 `NSAllowsArbitraryLoads = true`（不作为仓库默认值提交）；即使开启，仍受下方应用层门禁保护。
3. **应用层 `ServerURLValidator` 传输安全门禁**：
   - 始终允许合法的 `https://`。
   - 对 `http://` 分类：
     - `.loopback`（`localhost`、`127.0.0.1`、`::1`）：直接允许，无风险徽标。
     - `.privateOrLocal`（`10.0.0.0/8`、`172.16.0.0/12`、`192.168.0.0/16`、`100.64.0.0/10`、`fc00::/7`、`fe80::/10`、`*.local`、`*.home.arpa`、`*.lan`、`*.internal` 或单标签主机名）：直接允许，在服务器状态条显示低干扰「明文 HTTP」标识。
     - `.publicNetwork`（其余公网域名或全球单播 IP）：**默认拒绝保存**，必须用户显式勾选 `allowInsecurePublicHTTP = true` 并确认风险提示（管理员密码、Session Cookie、API Key 与导入的抖音 Cookie 将以明文经公网传输）。
   - 若服务端 `GET /api/v1/auth/me` 返回 `non_loopback_warning == true`（表示服务端处于 `local` 免密模式且检测到非回环暴露），客户端在 `GlobalBannersView` 中持续展示与 Web 等价的高亮警告横幅。

---

## 2. `DyVaultCore` 模块分层与 Swift 6 并发模型

### 2.1 模块依赖拓扑

```mermaid
flowchart TD
    App["DyVault App Target (SwiftUI / Liquid Glass / Platform Bridges)"]
    State["State (@MainActor @Observable Stores & ImmersiveFeedEngine)"]
    Net["Networking (APIClient / MultipartFileBuilder / RedirectGuard / Redactor)"]
    SSE["SSE (SSEClient / SSEParser / InvalidationBus)"]
    Media["Media (MediaAssetFactory / CodecPreflight / AudioCoordinator / ImageCache / Downloader)"]
    Auth["Auth (AuthCoordinator / SessionCookieJar / CanonicalOrigin / Capabilities)"]
    Storage["Storage (ServerProfileStore / KeychainSecretStore)"]
    Models["Models (DTOs / Enums / PatchField / JSONValue / APIErrorEnvelope)"]

    App --> State
    App --> Media
    App --> Models
    State --> Net
    State --> SSE
    State --> Media
    State --> Auth
    State --> Storage
    Net --> Auth
    Net --> Models
    SSE --> Auth
    SSE --> Net
    SSE --> Models
    Media --> Auth
    Media --> Net
    Media --> Models
    Auth --> Storage
    Auth --> Models
    Storage --> Models
```

> 依赖规则：**严格单向无环**。`Models` 不依赖任何内部子模块；`Networking` / `SSE` / `Media` 仅通过协议依赖 `AuthCredentialProvider` 与 `UnauthorizedHandler`，避免与 `State` 形成循环引用。

### 2.2 子模块职责与零 UIKit/AppKit 耦合约束

`DyVaultCore` **禁止** `import UIKit`、`import AppKit`、`import SwiftUI` 或 `import Photos`。仅允许导入跨平台 Apple 系统框架：`Foundation`、`CryptoKit`、`Security`、`UniformTypeIdentifiers`、`ImageIO`、`CoreGraphics`、`AVFoundation`、`CoreMedia`、`VideoToolbox`、`Network`、`Observation`、`OSLog`。

| 目录 | 关键类型 | 核心职责 |
|---|---|---|
| `Models/` | `AuthView`、`AccountView`、`WorkSummary`、`WorkDetail`、`WorksQuery`、`CollectionView`、`JobView`、`DownloadView`、`EventView`、`RuntimeSettings`、`Import*`、`NotificationChannel*`、`PatchField<T>`、`JSONValue`、`APIErrorEnvelope`、`RecordID`（`typealias RecordID = Int64`） | 100% `Sendable` 值类型 DTO、强类型枚举、前后端校验前置函数 |
| `Storage/` | `ServerProfile`、`ServerProfileStore`、`SecretStore`（protocol）、`KeychainSecretStore`、`AppPaths` | `servers.json` 原子读写与文件权限保护；Keychain 凭据 CRUD |
| `Auth/` | `CanonicalOrigin`、`ServerURLValidator`、`AuthMethod`、`ServerCapabilities`、`StoredSessionCookie`、`SessionCookieJar`、`AuthCoordinator`、`AuthState` | URL/Origin 规范化、per-server Cookie 隔离、CSRF 注入决策、并发 401 去重、能力位推导 |
| `Networking/` | `APIClient`、`Endpoint<Response>`、`URLSessionBundle`、`RedirectGuardDelegate`、`MultipartFileBuilder`、`APICoding`、`Redactor`、`VaultLogger` | JSON 编解码（微秒 ISO-8601）、流式落盘 Multipart、凭据脱敏日志、同源重定向门禁 |
| `SSE/` | `SSEParser`、`SSEFrame`、`SSEEvent`、`SSEConnectionState`、`SSEClient`、`ProgressBatcher`、`InvalidationTopic`、`InvalidationBus` | 原始字节流 SSE 解析、心跳 watchdog、指数退避、503 降级轮询、10 类事件解码与节流 |
| `Media/` | `MediaURLResolver`、`MediaAssetFactory`、`CodecPreflight`、`LiveAlbumPairing`、`AlbumSlideItem`、`AlbumAudioCoordinator`、`AuthenticatedImageCache`、`MediaDownloadService`、`ContentDispositionParser` | 媒体路径白名单、`AVURLAsset` 鉴权选项、编码兼容检测、实况配对与静音互斥、双层认证图片缓存、原文件流式下载 |
| `State/` | `AppContainer`、`VaultSession`、`DownloadProgressStore`、`ImportProgressStore`、`ImmersiveFeedEngine`、`DashboardStore`、`LibraryStore`、`WorkDetailStore`、`CollectionsStore`、`ImportStore`、`JobsStore`、`SettingsStore` | 以 `VaultSession` 为单服务器作用域根容器，隔离各页面 `@Observable` 状态与取消生命周期 |

> **图片类型边界**：`AuthenticatedImageCache` 返回 `DecodedImage: @unchecked Sendable`（内部封装不可变 `CGImage`、`pixelWidth`、`pixelHeight`、可选 `animatedFrames: [AnimatedFrame]`；CoreGraphics 中 `CGImage` 实例创建后完全不可变，封装为 `Sendable` 后由 App 层 `PlatformImage.swift` 零拷贝转为 `Image(decorative: cgImage, scale: scale, orientation: .up)`）。

### 2.3 Swift 6 严格并发模型边界

| 层级 | 隔离域 | `Sendable` 要求 | 并发约束与防竞态手段 |
|---|---|---|---|
| DTO / Query / Error / `SSEEvent` | `nonisolated` 值类型（`struct` / `enum`） | 显式满足 `Sendable`（及需要时的 `Equatable` / `Hashable`） | 跨 actor 零锁传递；禁止包含 `Any`、`[String: Any]` 或可变引用对象 |
| `ServerProfileStore`、`KeychainSecretStore` | `actor` | 遵循 `Sendable` 协议 | 串行化磁盘读写与 Keychain 操作，避免并发登录/登出交错覆写 |
| `SessionCookieJar`、`AuthCoordinator` | `actor`（按 `serverId` 绑定于 `VaultSession`） | 暴露 `async` 接口 | 维护单调递增 `authEpoch: UInt64`；401 处理携发起请求时捕获的 `requestEpoch`，过期世代的响应直接丢弃，防并发请求触发重复登出或误杀刚登录的新会话 |
| `APIClient`、`MultipartFileBuilder`、`MediaDownloadService` | `final class: Sendable`（或 `actor`） | 仅持有不可变配置与 `URLSessionBundle` | 依赖 `Swift Concurrency` 结构化取消；请求 `Task` 取消时自动中止底层 `URLSessionTask` |
| `SSEClient` | `actor` | 通过 `AsyncStream` 输出连接状态与事件批次 | 同一 `VaultSession` 任意时刻仅允许 1 条活跃 SSE `Task`；受 `NWPathMonitor` 队列桥接驱动 |
| `AuthenticatedImageCache` | `actor` | 内部持有受 actor 保护的 `inFlight` 字典、磁盘索引与 `NSCache`（仅在 actor 内或线程安全路径访问）；图像解码在 `Task.detached(priority: .userInitiated)` 或 nonisolated 异步辅助函数中执行，**绝不阻塞 actor 串行执行器与主线程** | 引用计数取消：单 Cell 离开视口仅取消自身 waiter continuation，所有 waiter 取消后才 cancel 底层下载任务 |
| `ProgressBatcher` | `actor` | 缓冲 `[Int64: DownloadProgressEvent]` / `[Int64: ImportProgressEvent]` | 每 `200 ms` 尾沿批量投递一次到 `@MainActor` 专用 Store；收到终态事件时同步摘除缓冲并立刻 flush |
| `VaultSession` / 页面 Stores / `AlbumAudioCoordinator` / `ImmersiveFeedEngine` | `@MainActor @Observable` | 通过 `@MainActor` 隔离保证线程安全 | 切换服务器时整体销毁旧 `VaultSession`（调用 `await oldSession.teardown()` 取消全部任务并 `invalidateAndCancel()` 其 `URLSessionBundle`），并创建新 UUID `sessionInstanceID` 的 `VaultSession`，从根源杜绝旧服务器晚到响应污染新服务器 UI |
| `RedirectGuardDelegate` | `final class: NSObject, URLSessionTaskDelegate, Sendable` | 仅持有不可变 `CanonicalOrigin` 与 `RedirectPolicy` | `nonisolated` 回调中纯内存比对协议/规范化主机/有效端口，无锁且无 actor 跳跃 |

---

## 3. 多服务器管理与三模式鉴权详细设计

### 3.1 `ServerProfile` 与 Keychain 凭据存储分离

**非敏感元数据（持久化于 `Application Support/<bundleId>/servers.json`）**：
```swift
public enum AuthMethod: String, Codable, Sendable, CaseIterable {
    case local          // 服务端 DY_VAULT_AUTH_MODE=local 免密直连
    case sessionCookie  // 服务端 password 模式：POST /auth/login 获取 dy_vault_session
    case apiKey         // 服务端 password 模式：Authorization: Bearer dyv_...
}

public struct ServerProfile: Identifiable, Codable, Equatable, Sendable {
    public let id: UUID
    public var name: String                       // 用户自定义展示名，如 "家里 NAS"
    public var baseURL: URL                       // 已规范化，无尾斜杠；可含反代子路径，如 https://nas.example.com/dy-vault
    public var authMethod: AuthMethod
    public var allowInsecurePublicHTTP: Bool      // 默认 false；仅当 baseURL 为公网 http:// 且用户确认后为 true
    public var lastKnownServerVersion: String?    // 来自 GET /api/v1/system/health
    public var lastKnownAuthMode: AuthMode?       // "local" | "password"
    public var apiKeyPrefixHint: String?          // 仅存前 8 字符（如 "dyv_Ab12"），与服务端 key_prefix 对齐，非完整密钥
    public var sessionExpiresAtHint: Date?        // 仅用于 UI 展示近似过期时间，鉴权真值以服务端为准
    public var createdAt: Date
    public var updatedAt: Date
    public var lastConnectedAt: Date?
}

public struct ServerRegistrySnapshot: Codable, Equatable, Sendable {
    public var schemaVersion: Int = 1
    public var activeServerID: UUID?
    public var profiles: [ServerProfile]
}
```

- **文件保护**：`servers.json` 通过同目录 `.tmp` + 原子替换写入；iOS 设置 `URLFileProtection.completeUntilFirstUserAuthentication`；macOS 创建/替换后强制 `chmod 0600`（父目录 `0700`），防止多用户 Mac 本机越权读取内网拓扑信息。
- **`UserDefaults` 红线**：仅允许存放纯 UI 偏好（外观主题、侧栏折叠、默认 Dashboard `days`、刷库默认静音开关），**严禁存放 `dy_vault_session`、API Key、密码、抖音 Cookie 或 `servers.json` 之外的认证元数据**。

**Keychain 敏感凭据契约（`SecretStore` / `KeychainSecretStore`）**：

| 凭据类型 | Keychain `kSecAttrService` | Keychain `kSecAttrAccount` | 值编码格式 |
|---|---|---|---|
| Session Cookie | `<bundleId>.credentials`（如 `com.dyvault.app.credentials`） | `server.<uuid-lowercase>.session` | UTF-8 JSON 编码的 `StoredSessionCookie` |
| API Key | `<bundleId>.credentials` | `server.<uuid-lowercase>.api-key` | UTF-8 原始 `dyv_...` 字节串 |

```swift
public struct StoredSessionCookie: Codable, Equatable, Sendable {
    public let name: String               // 固定校验 == "dy_vault_session"
    public let value: String              // 不透明 urlsafe(32) token
    public let origin: CanonicalOrigin    // 强绑定 scheme + normalizedHost + effectivePort（补齐 RFC 6265 无端口隔离短板）
    public let domain: String
    public let path: String               // 默认 "/" 或反代子路径
    public let expiresAt: Date?
    public let isSecure: Bool
    public let isHTTPOnly: Bool
    public let sameSite: String?          // "Lax"
    public let storedAt: Date
}
```

- **强制安全属性**：
  - `kSecClass`: `kSecClassGenericPassword`
  - `kSecAttrAccessible`: `kSecAttrAccessibleWhenUnlockedThisDeviceOnly`（客户端无锁屏后台同步守护进程，选用解锁后可用且不随 iCloud Keychain / 未加密备份迁移到其他设备，避免多设备互相撤销旧 Session）
  - `kSecAttrSynchronizable`: `kCFBooleanFalse`
  - `kSecUseDataProtectionKeychain`: `kCFBooleanTrue`（**macOS 26.0+ 必填**，使其使用与 iOS 一致的现代 Data Protection Keychain，遵循 `kSecAttrAccessible` 且消除旧版 login keychain 在重新签名后的反复密码弹窗；需配合 §1.4 的 `keychain-access-groups` entitlement。在无签名的 `swift test` 环境中，通过依赖注入切换为 `InMemorySecretStore`）
  - 写入使用「先 `SecItemUpdate`，命中 `errSecItemNotFound` 再 `SecItemAdd`」的幂等语义；删除将 `errSecItemNotFound` 视为成功。
- **不持久化明文管理员密码的决策依据**：`dy-vault` 密码模式使用 Argon2id/scrypt 校验并签发可独立撤销、默认 14 天有效的 `dy_vault_session`。放弃在 Keychain 缓存明文密码可显著缩小单机暴露面，且避免密码修改后客户端在后台反复撞触发服务端 `LoginLimiter`（每 IP 每 60 秒 5 次，`429 AUTH_RATE_LIMITED`）。

### 3.2 三模式鉴权矩阵与能力位推导

核对 `backend/app/security/auth.py:302-374`、`backend/app/api/v1/auth.py`、`backend/app/api/v1/imports.py:30-32` 与 `backend/app/api/v1/notifications.py:117-161`：

| 服务器 `auth_mode` | 客户端 `AuthMethod` | 服务端 `AuthContext.via` | `Cookie: dy_vault_session` | `Authorization: Bearer` | `Origin` 注入策略 | 推送通道写/测 | API Key 列表 | API Key 签发/撤销 | 退出登录 |
|---|---|---|---|---|---|---|---|---|---|
| `local` | `.local` | `"local"` | **禁止发送** | **禁止发送** | **所有写请求（`POST`/`PATCH`/`PUT`/`DELETE`）及 `/auth/login`、`/auth/logout` 均注入** | 允许 | 隐藏（服务端 `403`） | 隐藏（服务端 `403`） | 无 |
| `password` | `.sessionCookie` | `"session"` | **仅严格同源发送** | **禁止发送** | **所有写请求（`POST`/`PATCH`/`PUT`/`DELETE`）及 `/auth/login`、`/auth/logout` 均注入** | 允许 | 允许 | 允许 | 允许 |
| `password` | `.apiKey` | `"bearer"` | **禁止发送** | **仅严格同源发送** | 常规接口不注入；仅当切换到密码登录调用 `/auth/login` 时注入 | **禁止（服务端 `403`，UI 只读降级）** | 允许（只读查看） | **禁止（服务端 `403`，UI 只读降级）** | 无（显示「移除/更换 API Key」） |

> **关键源码约束**：`GET /api/v1/auth/me` 返回的 `AuthView` 仅包含 `auth_mode`、`authenticated`、`non_loopback_warning?`，**不包含 `via`**。因此 `ServerCapabilities` 按下式纯函数推导：

```swift
public struct ServerCapabilities: Equatable, Sendable {
    public let canManageStorage: Bool
    public let canManageNotificationChannels: Bool
    public let canViewApiKeys: Bool
    public let canManageApiKeys: Bool
    public let canLogoutSession: Bool
    public let isBearerReadOnlyAdmin: Bool

    public static func resolve(
        authMode: AuthMode,
        method: AuthMethod,
        authenticated: Bool
    ) -> ServerCapabilities {
        guard authenticated else {
            return .init(
                canManageStorage: false,
                canManageNotificationChannels: false,
                canViewApiKeys: false,
                canManageApiKeys: false,
                canLogoutSession: false,
                isBearerReadOnlyAdmin: false
            )
        }
        switch (authMode, method) {
        case (.local, _):
            return .init(
                canManageStorage: true,
                canManageNotificationChannels: true,
                canViewApiKeys: false,
                canManageApiKeys: false,
                canLogoutSession: false,
                isBearerReadOnlyAdmin: false
            )
        case (.password, .sessionCookie):
            return .init(
                canManageStorage: true,
                canManageNotificationChannels: true,
                canViewApiKeys: true,
                canManageApiKeys: true,
                canLogoutSession: true,
                isBearerReadOnlyAdmin: false
            )
        case (.password, .apiKey):
            return .init(
                canManageStorage: false,
                canManageNotificationChannels: false,
                canViewApiKeys: true,
                canManageApiKeys: false,
                canLogoutSession: false,
                isBearerReadOnlyAdmin: true
            )
        }
    }
}
```

- **模式漂移检测**：连接探测先调用公开端点 `GET /api/v1/system/health`（获取 `version` 与 `auth_mode`）再调用 `GET /api/v1/auth/me`：
  - 若配置为 `.local` 但服务端返回 `auth_mode == .password`：自动将界面引导至登录/选择鉴权方式页（提示「服务器已启用密码保护，请选择管理员密码登录或 API Key」）。
  - 若配置为 `.sessionCookie` / `.apiKey` 但服务端返回 `auth_mode == .local`：展示提示允许一键切换为免密模式（并先清理旧凭据），且不发送冗余凭据。
- **Bearer 降级 UX 要求**：在设置页「告警推送通道」与「API Key 管理」区域顶部展示 Liquid Glass 信息横幅（`info.circle`）：“当前通过 API Key 连接，仅支持只读查看。如需新增/编辑/删除/测试推送通道或签发/撤销 API Key，请切换为管理员密码登录（Session 模式）。”并提供「切换为密码登录」快捷按钮；同时禁用或隐藏对应写操作按钮。若因竞态仍收到 `403 FORBIDDEN`，透传友好降级文案，**绝不触发 401 登出**。

### 3.3 按 `serverId` 隔离 `HTTPCookieStorage` 与会话持久化

**为什么禁止使用 `HTTPCookieStorage.shared` / `sharedCookieStorage(forGroupContainerIdentifier:)`**：
1. Apple 持久化 Cookie 容器会以未加密二进制形式落盘 `Library/Cookies/*.binarycookies`，违背凭据仅入 Keychain 的安全红线。
2. RFC 6265 Cookie 匹配维度为 `(domain, path, secure)`，**不包含端口**；用户若同时连接 `http://192.168.1.10:8080`（生产库）与 `http://192.168.1.10:8081`（测试库），共享容器会导致 `dy_vault_session` 互相覆盖与越权串话。

**隔离与持久化架构**：
1. 每个 `VaultSession` 在初始化时为该 `serverId` 构造专属 `URLSessionBundle`，包含三条**均派生自 `URLSessionConfiguration.ephemeral`** 的 `URLSession`（`api`、`sse`、`mediaTransfer`）：
   - `config.urlCache = nil`（防止 `/auth/api-keys`、`/notification-channels`、`/works/{id}/raw` 等含敏感信息的响应写入 `Cache.db`）。
   - `config.requestCachePolicy = .reloadIgnoringLocalAndRemoteCacheData`。
   - `.sessionCookie` 模式：每个 `serverId` 持有该 ephemeral 配置分配的**独立纯内存 `HTTPCookieStorage`**（在 `api`、`sse`、`mediaTransfer` 三者之间仅对**同一 `serverId`** 共享该内存实例），同时设 `config.httpShouldSetCookies = false` 与 `config.httpCookieAcceptPolicy = .never`，由 `SessionCookieJar` actor 统一接管入站 `Set-Cookie` 与出站 `Cookie` 头装配，杜绝系统隐式跨端口附带。
   - `.local` 与 `.apiKey` 模式：`config.httpCookieStorage = nil`、`config.httpShouldSetCookies = false`、`config.httpCookieAcceptPolicy = .never`，且 `APIClient` 显式校验出站请求不含 `Cookie` 头（消除后端 `auth.py:313-341` Cookie 优先于 Bearer 的串模隐患）。
2. **启动恢复（Hydrate）**：
   - `SessionCookieJar.loadIfNeeded()` 从 `SecretStore` 读取 `server.<serverId>.session`。
   - 核验 `stored.name == "dy_vault_session"`、`stored.origin == profileOrigin`、`!(stored.isSecure && profileOrigin.scheme == .http)`，以及 `stored.expiresAt.map { $0 > clock.now } ?? true`。
   - 合法则写入该 `serverId` 专属内存 `HTTPCookieStorage`（`setCookie(_:)`），不合法则立即清除 Keychain 残留并进入 `.unauthenticated`。
3. **出站 Cookie 装配**：
   - `SessionCookieJar.cookieHeader(for requestURL: URL)` 先通过 `CanonicalOrigin(url: requestURL)` 断言与 `profileOrigin` **全等**（scheme、host、effectivePort 三者完全一致），且满足 `path` 前缀边界与 `isSecure` 要求，再从专属内存 `HTTPCookieStorage.cookies(for: requestURL)` 筛选 `name == "dy_vault_session"` 并通过 `HTTPCookie.requestHeaderFields(with: [cookie])` 输出，经 `request.setValue(..., forHTTPHeaderField: "Cookie")` 唯一写入。
4. **登录 / 轮换 / 登出响应捕获**：
   - 对 `POST /api/v1/auth/login`、`POST /api/v1/auth/logout` 及任意含 `Set-Cookie` 的同源响应，调用 `HTTPCookie.cookies(withResponseHeaderFields: headerFields, for: responseURL)` 过滤 `name == "dy_vault_session"`（注意：原生进程内 `HTTPCookie` 可完整读取 `HttpOnly` Cookie）。
   - **空值 / 过期 Cookie**（如 `logout` 返回 `delete_cookie`）：同时移除专属内存 `HTTPCookieStorage` 与 Keychain 中的记录。
   - **明文 HTTP 收到 `Secure` Cookie 检测**：`POST /api/v1/auth/login` 返回 `200` 时，若未解析到 `dy_vault_session`，抛出 `AuthError.missingSessionCookie`；若解析到且 `cookie.isSecure == true` 但 `profileOrigin.scheme == .http`，**立即拒绝持久化**并抛出 `AuthError.secureCookieOverInsecureHTTP`，UI 提示：“登录已验证，但服务器下发了仅限 HTTPS 的 `Secure` Cookie，明文 HTTP 无法维持会话。请改用 HTTPS 地址，或检查服务端 `DY_VAULT_COOKIE_SECURE` 与 `DY_VAULT_TRUSTED_PROXIES` 配置。”
   - **Cookie 轮换**：再次登录时若携带旧 Cookie，后端会先撤销旧 `session_id`（`backend/app/api/v1/auth.py:127-128`）并签发新 Cookie；`SessionCookieJar` 原子替换内存容器与 Keychain，并递增 `authEpoch`。

### 3.4 严格同源 `Origin` 构造与 CSRF 注入

精确复刻 `backend/app/security/auth.py:175-201`（`_parse_origin`）与 `226-265`（`get_effective_origin`、`verify_csrf_same_origin`）规则：

```swift
public struct CanonicalOrigin: Codable, Hashable, Sendable {
    public enum Scheme: String, Codable, Sendable {
        case http
        case https
        public var defaultPort: Int { self == .http ? 80 : 443 }
    }

    public let scheme: Scheme
    public let host: String          // 域名为小写 IDNA ASCII A-label（去末尾 '.'）；IPv4 为点分十进制；IPv6 为无方括号 RFC 5952 压缩小写文本（无 % zone）
    public let effectivePort: Int    // 1...65535

    /// 序列化为严格 RFC 6454 Origin 头（无 path/query/fragment/尾斜杠，省略 80/443 默认端口）
    public var headerValue: String {
        let hostPart = host.contains(":") ? "[\(host)]" : host
        if effectivePort == scheme.defaultPort {
            return "\(scheme.rawValue)://\(hostPart)"
        }
        return "\(scheme.rawValue)://\(hostPart):\(effectivePort)"
    }
}
```

**规范化与拒绝清单**（`ServerURLValidator.normalize(_ raw: String)`）：
1. 去除首尾空白后，若为空或包含任何空白字符、不可打印控制字符、反斜杠 `\`，直接拒绝。
2. `scheme` 转小写后仅允许 `http` / `https`。
3. 拒绝包含 `user`、`password`、`query`、`fragment`，以及权威部末尾裸冒号（如 `http://example.com:`）或 `port == 0` / `port > 65535`。
4. IPv6 字面量：拒绝含 `%`（zone/scope ID，后端 line 192 明确拒绝）；通过 POSIX `inet_pton(AF_INET6, ...)` + `inet_ntop(AF_INET6, ...)` 归一化为 RFC 5952 压缩形式，与 Python `str(ipaddress.IPv6Address(host))` 完全等价。
5. 域名主机：使用 `URLComponents.encodedHost` 执行 IDNA 编码，转 ASCII 小写，剥离末尾单个 `.`（对齐 `normalize_hostname()`），校验总长 `≤ 253` 且每段匹配 `^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$`。
6. 反代子路径处理：若用户输入 `https://example.com/dy-vault/`，`baseURL` 规范化为 `https://example.com/dy-vault`（API 拼装为 `https://example.com/dy-vault/api/v1/...`），而 **`Origin` 头严格取 `CanonicalOrigin.headerValue` = `https://example.com`**（绝不附带 `/dy-vault`，否则后端 `auth.py:188` 判定 `parsed.path` 非空并返回 `403 FORBIDDEN`）。
7. **唯一请求头注入**：统一使用 `request.setValue(origin.headerValue, forHTTPHeaderField: "Origin")`（禁止 `addValue`，因后端 line 253 要求 `len(origins) == 1`）。同理 Bearer 头使用 `request.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization")`（后端 line 334 要求 `len(authorization) == 1`），且保存 API Key 前校验正则 `^dyv_[A-Za-z0-9_-]+$`。
8. **注入判定规则**：
   ```swift
   let normalizedPath = endpointPath.trimmingCharacters(in: CharacterSet(charactersIn: "/"))
   let isCSRFPath = normalizedPath == "api/v1/auth/login" || normalizedPath == "api/v1/auth/logout"
   let isUnsafeMethod = ["POST", "PATCH", "PUT", "DELETE"].contains(method.rawValue)
   let shouldAttachOrigin = isCSRFPath || (isUnsafeMethod && authMethod != .apiKey)
   ```
9. **反代 Misconfiguration 诊断**：当请求已附带同源 `Origin` 且仍收到 `403 FORBIDDEN` 且 `message == "Request must come from the same origin"` 时，UI 在错误详情中附加排查提示（检查反向代理是否正确转发 `Host` / `X-Forwarded-Proto` / `X-Forwarded-Host` 并将代理网段加入服务端 `DY_VAULT_TRUSTED_PROXIES`）。

### 3.5 重定向防线、并发 `401` 去重与生命周期清理

- **重定向凭据隔离（`RedirectGuardDelegate`）**：
  - `dy-vault` 的 `/api/v1/*`（含 `/media/*` 与 `/events/stream`）自身不签发 3xx 重定向。
  - `api` 与 `sse` 与 `mediaTransfer` 均默认采用 `.denyRedirect`（在 `urlSession(_:task:willPerformHTTPRedirection:newRequest:completionHandler:)` 中回调 `completionHandler(nil)` 并将其映射为 `APIError.unexpectedRedirect(statusCode:locationHost:)`，彻底杜绝反向代理/SSO 跳转或 `http -> https` 跳转时把 `Cookie` / `Authorization` / `Origin` 泄漏到第三方域或不同端口）。
- **并发 `401` 去重与 `429` 登录限流**：
  - 仅当 `status == 401` 且请求路径**不是** `/api/v1/auth/login` 与 `/api/v1/auth/me` 时，调用 `await authCoordinator.handleUnauthorized(requestEpoch: epoch, source: source)`。
  - `AuthCoordinator` 内若 `requestEpoch != self.authEpoch` 或当前已处于 `.unauthenticated` / `.credentialInvalid`，直接忽略（避免页面 5 个并发请求同时返回 401 弹出 5 次登录弹窗）。
  - 首次命中时 `authEpoch &+= 1`：`.sessionCookie` 模式清空内存 Cookie 与 Keychain 会话并置为 `.unauthenticated(reason: .sessionExpired)`；`.apiKey` 模式**保留服务器配置与 Key 前缀提示**，标记 `.unauthenticated(reason: .apiKeyRejected)`，引导更换或重新粘贴 API Key；同时立即停止 `SSEClient`。
  - `POST /api/v1/auth/login` 返回 `429 AUTH_RATE_LIMITED` 时解析 `Retry-After` 响应头（后端默认 `60` 秒），驱动登录按钮倒计时禁用。
- **生命周期清理矩阵**：

| 触发操作 | 远端注销 | 专属 `HTTPCookieStorage` | Keychain `session` | Keychain `api-key` | `SSEClient` & `lastEventID` | 图片/导出磁盘缓存 |
|---|---|---|---|---|---|---|
| 用户点击退出登录（Session 模式） | 尽力调用 `POST /auth/logout`（失败仍允许强制本地清除） | 清空 | 删除 | — | 停止并清零 | 清空内存缓存；提供「同时清除此服务器离线缩略图缓存」策略（默认登出即清该 `serverId` 磁盘缓存以防共享设备残留隐私缩略图） |
| 切换鉴权模式（如 `session` → `apiKey`） | 若旧模式为 `session`，尽力 `POST /auth/logout` | 清空 | 删除 | 保留新写入值 | 停止并重建 | 保留（同服务器同源） |
| 修改服务器 `baseURL` | 若旧源为 `session`，提示并尽力注销 | 清空并重建 Session | 删除 | 若 `CanonicalOrigin` 变更，强制清空要求重新输入（防钓鱼改址窃取 Key） | 停止并重建 | `CanonicalOrigin` 变更时清理该 `serverId` 磁盘缓存 |
| 切换当前活跃服务器 | 不注销（保持多服快捷切换） | 销毁旧 `VaultSession` 内存实例（`invalidateAndCancel()`） | 保留 | 保留 | 停止旧流；新流从空 `lastEventID` 建连 | 各自按 `serverId` 子目录隔离保留 |
| 删除服务器配置 | 不强制依赖网络（可选在线时尝试注销） | 销毁 | 删除 | 删除 | 停止 | 彻底删除 `Caches/dy-vault-images/<serverId>/` |

- **瞬态敏感输入态**：抖音 Cookie 导入原文（`CredentialsInput.raw`）、告警推送通道配置密钥（`signing_secret`、`authorization`、`device_key`、`bot_token`、`webhook_url`）、管理员登录密码以及创建 API Key 后**仅返回一次**的 `IssuedKey.key`，只保存在局部视图 `@State` 中；提交成功、取消、Sheet 关闭或切服时立即置空 `""`，禁止写入 `@SceneStorage`、持久化存储或剪贴板自动历史（iOS 复制 `IssuedKey.key` 时使用 `UIPasteboard.general.setItems([["public.utf8-plain-text": key]], options: [.localOnly: true, .expirationDate: Date().addingTimeInterval(120)])`，限制 120 秒过期且不经 Universal Clipboard 同步）。

### 3.6 凭据脱敏日志策略

1. 全部运行日志统一经 `VaultLogger` 封装 `os.Logger(subsystem: bundleID, category: ...)`，动态字符串默认遵循 OSLog `.private` 隐私级别，**严禁**打印 HTTP 请求/响应体（特别是 `/auth/login`、`/auth/api-keys`、`/accounts/{id}/credentials`、`/notification-channels`）以及完整 HTTP Header 字典。
2. 对任何需要落入诊断面板、错误摘要或 Debug 日志的文本（如错误描述、URL 路径、NSError `localizedDescription`），必须先经 `Redactor.redact(_ text: String) -> String` 脱敏，规则与 `backend/app/security/redaction.py` 保持一致：
   - 替换所有 `Bearer <token>` 为 `Bearer [REDACTED]`。
   - 替换所有 API Key 模式 `dyv_[A-Za-z0-9_-]+` 为 `[REDACTED]`。
   - 屏蔽敏感 Header 键值：`cookie`、`set-cookie`、`authorization`、`x-api-key`、`x-dy-vault-signature`。
   - 屏蔽敏感字段赋值与 JSON 键值（含大小写不敏感）：`dy_vault_session`、`sessionid`、`sessionid_ss`、`sid_tt`、`sid_guard`、`uid_tt`、`uid_tt_ss`、`sid_ucp_v1`、`ssid_ucp_v1`、`ttwid`、`uifid`、`mstoken`、`odin_tt`、`passport_csrf_token`、`passport_auth_status`、`passport_auth_status_ss`、`s_v_web_id`、`csrf_session_id`、`token`、`access_token`、`refresh_token`、`api_key`、`apikey`、`password`、`admin_password`、`admin_password_hash`、`secret_key`、`credentials_enc`、`signing_secret`、`bot_token`、`device_key`、`bark_key`、`webhook_key`、`webhook_url`、`config_enc`。
   - 屏蔽 URL query 参数（对参数名先 percent-decode 再匹配上述集合 ∪ `{key, secret, sign, x-signature, signature, x-bogus, a_bogus}`）。
   - 屏蔽通知通道 URL 内嵌令牌：Telegram `(/bot)[0-9]{5,20}(?::|%3a)[A-Za-z0-9_-]+`、飞书 `(/open-apis/bot/v2/hook/)[^/?#\s"']+`、Bark `(https?://api\.day\.app/)(?!push(?:/|\?|#|$))[^/?#\s"']+`。

---

## 4. 原生媒体流、图片缓存与编码兼容架构

### 4.1 后端媒体流契约核对

来自 `backend/app/api/v1/media.py` 与 `backend/app/services/media_streaming.py`：
- 路由：`GET /api/v1/media/{asset_id}`（inline）、`HEAD /api/v1/media/{asset_id}`、`GET /api/v1/media/{asset_id}/download`（`Content-Disposition: attachment; filename="<aweme_id>_<role>[_<sort_order:03d>]<ext>"`，其中 `sort_order == 0` 省略序号后缀）。
- 鉴权：全部受 `Protected` 保护（不接受 URL query 传 token）。
- 缓存头：`ETag: "<asset.sha256>"`、`Accept-Ranges: bytes`、`X-Content-Type-Options: nosniff`、`Cache-Control: private, max-age=86400`。
- 条件请求：`If-None-Match` 支持 `*`、逗号分隔列表及 `W/` 弱标签前缀，命中返回 `304`；`If-Range` 要求与带双引号的 `ETag` 精确相等（`if_range.strip() == etag`），匹配返回 `206 Partial Content`，否则回退完整 `200`。
- Range 语法：仅支持**单一**字节范围 `^bytes=([0-9]{0,20})-([0-9]{0,20})$`（忽略大小写）；多段 Range（如 `bytes=0-1, 4-5`）会返回 `416 RANGE_NOT_SATISFIABLE`（附 `Content-Range: bytes */<size>`）。
- 异常状态：`404 NOT_FOUND`（数据库记录或磁盘常规文件缺失）、`409 ASSET_NOT_READY`（`asset.status != "ready"`）。
- 分块流式读盘：每块 `64 KiB`，打开文件时带 `O_NOFOLLOW`。

### 4.2 `MediaURLResolver` 与 `AVURLAsset` 认证流播

1. **严格相对路径白名单（`MediaURLResolver`）**：
   - 所有从 DTO 获得的 `stream_url`、`download_url`、`cover_thumb_url`、`cover_origin_url`、`author_avatar_url` 必须匹配正则：
     `^/api/v1/media/[1-9][0-9]{0,18}(?:/download)?$`
   - 拒绝任何绝对 URL（含协议相对 `//evil.com/...`）、`..` 路径段、`?`、`#`、`\` 或控制字符，然后拼接至 `profile.baseURL`（保留反代子路径），再二次断言结果 URL 的 `CanonicalOrigin == profileOrigin`。**确保任何情况下都不会把鉴权头发送到第三方域**。
2. **`AVURLAsset` 构造（`MediaAssetFactory`）**：
   - 使用键 `"AVURLAssetHTTPHeaderFieldsKey"` 显式注入认证头：
     - `.local`：`options = [:]`（不附带任何鉴权头）。
     - `.apiKey`：`headers = ["Authorization": "Bearer \(token)"]`。
     - `.sessionCookie`：`headers = ["Cookie": "dy_vault_session=\(cookie.value)"]`（由 `SessionCookieJar` 校验同源与 `isSecure` 后产出；**不向 `HTTPCookieStorage.shared` 注入 Cookie**，避免 `mediaserverd` 跨端口/跨服误匹配）。
   - 同时记录构造时刻的 `authEpoch`；因为 `AVURLAsset` 初始化后 `options` 不可变，会话续期/重登录导致 `authEpoch` 变化时，必须重建 `AVURLAsset` 与 `AVPlayerItem`（并尽量恢复原 `currentTime()`）。
   - 显式设置 `AVURLAssetPreferPreciseDurationAndTimingKey: false`（MP4/QuickTime 快起播；单作品拖动时依赖 `moov` 索引即可保持平滑）。
3. **重定向、401 刷新与错误消歧流程**：
   - 正常路径不额外串联 `HEAD` 探测，减少首帧 RTT；由 `AVFoundation` 直接发起标准单段 `Range: bytes=0-1` 探测与顺序 `206` 拉流。
   - 一旦 `AVPlayerItem.status == .failed` 或加载 `.tracks` 抛错，或出现 `CoreMedia` 网络/鉴权错误码：
     1. 通过 `APIClient` 对同一路径发起一次轻量 `HEAD /api/v1/media/{asset_id}`（受 `RedirectGuardDelegate` 保护，**禁止自动重定向**，携带最新同源认证头）。
     2. 按 `HEAD` 结果精确分流：
        - `401 Unauthorized`：调用 `authCoordinator.handleUnauthorized(requestEpoch: assetEpoch, source: .media)`；重登录完成后由视图监听 `authEpoch` 自动重建播放器并保留当前播放进度。
        - `3xx`（被 `RedirectGuardDelegate` 拦截）：**绝不携带凭据跟随跨源跳转**；提示反向代理返回了非预期重定向（例如网关 SSO 登录页）。
        - `409 ASSET_NOT_READY`：切换至资产状态占位卡，等待 SSE `download.updated` / `work.archived` 自动刷新。
        - `404 NOT_FOUND`：展示「归档媒体文件缺失」提示（引导检查服务端卷挂载）。
        - `416 RANGE_NOT_SATISFIABLE`：重建 `AVPlayerItem` 从 `0` 起播；若仍失败则降级下载卡。
        - `200` / `206`（说明鉴权与网络正常）：归类为**解码/容器不兼容**，切换至不可内播降级卡并提供原文件下载。
   - **封装的 `AVAssetResourceLoaderDelegate` 备选方案**：`MediaAssetFactory` 返回统一协议产物；若在真实 iOS 26/27 或 macOS 26/27 `mediaserverd` 实测中发现特定网络环境（如定制代理、严格的自定义头剥离）导致 `AVURLAssetHTTPHeaderFieldsKey` 失效，可无缝切入内部 `AuthMediaResourceLoader`（改写 scheme 为 `dyvault-media://`，将单段 Range `AVAssetResourceLoadingDataRequest` 桥接到同一 `serverId` 的隔离 `URLSession`，严格复用 `RedirectGuardDelegate` 与 `401` 拦截）。默认优先直连 `AVURLAssetHTTPHeaderFieldsKey`，以获得最优硬件管线能效与零进程间双拷贝开销。

### 4.3 编码兼容检测（`bytevc2` / `vvc` / `h266`）与原文件流式导出

1. **编码标准化与静态预检（`CodecPreflight`）**——与 `frontend/src/utils/labels.ts:87-95` 对齐：
   - 对 `asset.videoCodec` 执行 `trimmingCharacters(in: .whitespacesAndNewlines).lowercased()`：
     - **VVC 集合**：`{"bytevc2", "vvc", "h266", "vvc1", "vvi1"}` → 调用 `AVURLAsset.isPlayableExtendedMIMEType` 校验 `vvc1.1.L93.CQA` / `vvc1` / `vvi1`；不可播时返回 `.unsupportedVVC`（默认阻止直接创建 `AVPlayerItem`，避免反复触发黑屏/有声无画及无谓 Range 流量）。
     - **HEVC 集合**：`{"hevc", "h265", "bytevc1", "hvc1", "hev1"}` 或 `asset.isH265 == true` → 校验 `hvc1.1.6.L93.B0` / `hev1.1.6.L93.B0`（iOS 26 / macOS 26 原生支持良好）；不可播时返回 `.unsupportedCodec(label)`。
     - **AV1 / VP9**：`av1` / `av01` → 校验 `av01.0.08M.08`（可附 `VTIsHardwareDecodeSupported(kCMVideoCodecType_AV1)` 诊断日志）；`vp9` / `vp09` → 校验 `vp09.00.10.08`。
     - **H.264**：`{"h264", "avc", "avc1"}` → `.playable`。
     - 其他/空值 → `.playableOptimistic`（交由运行时轨道校验兜底）。
2. **运行时静默黑屏兜底**：
   - `AVURLAsset` 加载时并发读取 `let (isPlayable, tracks) = try await asset.load(.isPlayable, .tracks)`。
   - 若 `!isPlayable`，或当 `(asset.width ?? 1) > 0` 时所有 `.video` 轨道均不可解码（`try await track.load(.isDecodable) == false`）或 `naturalSize == .zero`（排除纯音频），立即停止播放并转入 `.decodeFailed`。
3. **降级 UI 与覆盖开关**：
   - 背景铺陈模糊的 `cover_origin ?? cover_thumb`，居中液态玻璃卡片展示编码标签（如 `ByteVC2 (VVC / H.266)`）、分辨率、帧率、码率、`gear_name` 与文件大小。
   - 主操作：**下载原文件**（`GET /api/v1/media/{asset_id}/download`）。
   - 次操作：**仍尝试原生播放**（仅在预检拦截阶段提供，为当前视图会话豁免该 `asset.id`，避免未来支持 VVC 硬件解码的新芯片被误封）。
4. **原文件流式下载与系统分享 / 保存（`MediaDownloadService`）**：
   - 通过 `URLSessionBundle.mediaTransfer` 发起 `downloadTask(with:)`，字节直接流式写入临时磁盘文件（绝不 `data(for:)` 读入内存，兼容默认上限 2 GiB 及以上的原视频），通过 `AsyncThrowingStream<DownloadFileProgress, Error>` 向 UI 报告已下载字节/总字节并支持随时取消。
   - **文件名解析与清洗（`ContentDispositionParser`）**：解析 `Content-Disposition` 的 `filename*`（UTF-8）与 `filename="..."`；剥离所有 `/`、`\`、`..`、控制字符、NUL 及前导 `.`，截断 UTF-8 至 200 字节；缺失或非法时回退构造 `"\(work.awemeID)_\(asset.role.rawValue)\(asset.sortOrder > 0 ? String(format: "_%03d", asset.sortOrder) : "")\(ext)"`（对齐 `media_streaming.py:85-86`）。
   - 原子移入 `<tmp>/dy-vault-exports/<transferUUID>/<safeFilename>`；App 启动时清理超过 24 小时的孤儿导出目录。
   - **平台交付（`App/Platform/MediaExporter.swift`）**：
     - **iOS**：通过 `ShareLink` / `UIActivityViewController` 导出（支持「存储到文件」、隔空投送、用 VLC / Infuse / Outplayer 打开）；对原生相册兼容格式额外提供「保存到相册」（`PHPhotoLibrary.shared().performChanges`），若 `PHPhotosError` 因 VVC/容器不受支持失败，引导改用「存储到文件」或第三方播放器。
     - **macOS**：支持 `NSSavePanel` / `.fileExporter` 自选位置（`user-selected.read-write`）、一键保存至下载目录（`downloads.read-write`，重名自动追加 `(1)`）、`NSSharingServicePicker`、「在访达中显示」（`NSWorkspace.shared.activateFileViewerSelecting`）及「打开方式」（调用 IINA / VLC 等）。

### 4.4 实况图（`live_album`）配对与静音互斥状态机

**确定性配对规则（`LiveAlbumPairing.build(from:)`）**——精确对齐 `frontend/src/components/works/MediaStage.tsx:48-49, 156-160`：
1. `slides`：过滤 `role == .imageSlide`，按 `(sortOrder, id)` 升序排列。
2. `liveByOrder`：过滤 `role == .livePhotoVideo`，按 `sortOrder` 建字典；若极端脏数据出现重复 `sortOrder`，按 `(sortOrder, id)` 升序保留首个（最低 `id`）。
3. `bgm`：取首个满足 `role == .audioBgm && status == .ready` 且 `streamURL` 通过白名单校验的资产。
4. 产出 `AlbumPresentation(slides: [AlbumSlideItem(index, image, liveVideo)], bgm: AssetView?)`。注：若 `work.workType == .liveAlbum` 但某张图无对应 `liveVideo`，该页按普通静态图渲染，不显示 LIVE 按钮；若 `liveVideo.status != .ready`，显示禁用态胶囊 `实况 · <状态>`。

**`AlbumAudioCoordinator` 静音互斥状态机**：
- **核心不变量**：`!(bgmAudible && liveAudible)` 在任意时刻恒成立，其中 `bgmAudible = bgmIsPlaying && !bgmPlayer.isMuted`，`liveAudible = liveIsPlaying && !livePlayer.isMuted`。
- **默认优先级（与 Web `MediaStage.tsx:133` 一致）**：BGM 播放期间开启实况视频时，实况画面自动循环但 `livePlayer.isMuted = true`（`livePlayingWithBgm`）；仅当用户显式开启实况原声时，将 `bgmPlayer.isMuted = true`（保留 BGM 播放游标不跳断）并放开 `livePlayer` 声音（`livePlayingWithLiveAudio`），退出实况后自动恢复 BGM 原静音态。

```mermaid
stateDiagram-v2
    [*] --> idle
    idle --> bgmPlayingStatic: toggleBgm(play) / feedAutoBgm
    idle --> livePlayingSolo: activateLive (bgm paused)
    idle --> globalMuted: setGlobalMuted(true)

    bgmPlayingStatic --> idle: toggleBgm(pause)
    bgmPlayingStatic --> livePlayingWithBgm: activateLive (live forced muted)
    bgmPlayingStatic --> globalMuted: setGlobalMuted(true)

    livePlayingSolo --> idle: deactivateLive / slideChanged
    livePlayingSolo --> livePlayingWithBgm: toggleBgm(play) (live forced muted)
    livePlayingSolo --> globalMuted: setGlobalMuted(true)

    livePlayingWithBgm --> bgmPlayingStatic: deactivateLive / slideChanged
    livePlayingWithBgm --> livePlayingSolo: toggleBgm(pause) (live unmuted)
    livePlayingWithBgm --> livePlayingWithLiveAudio: unmuteLiveExplicitly (bgm muted)
    livePlayingWithBgm --> globalMuted: setGlobalMuted(true)

    livePlayingWithLiveAudio --> bgmPlayingStatic: deactivateLive / slideChanged (restore bgm mute)
    livePlayingWithLiveAudio --> livePlayingWithBgm: unmuteBgmExplicitly (live muted)
    livePlayingWithLiveAudio --> globalMuted: setGlobalMuted(true)

    globalMuted --> idle: setGlobalMuted(false) & none playing
    globalMuted --> bgmPlayingStatic: setGlobalMuted(false) & bgm active
    globalMuted --> livePlayingWithBgm: setGlobalMuted(false) & both active
    globalMuted --> livePlayingSolo: setGlobalMuted(false) & live only
```

- **切换与交互规则**：
  - 切换 `slideIndex`：立即停止并释放上一页的 `livePlayer` 项（归零缩放倍率），**保持 `bgmPlayer` 连续循环不中断**。
  - 离开作品详情 / 沉浸式刷库纵向切到下一条 / App 进入后台：暂停并释放 `livePlayer` 与 `bgmPlayer`。
  - 激活实况方式：点击 `实况 LIVE` 液态玻璃胶囊（切换循环播放），或长按图片（松手停止，iOS 触发 `.light` 触感反馈）；激活前均执行 `CodecPreflight`，不可播时显示「实况无法播放」并提供「下载实况原文件」。
  - **iOS `AVAudioSession` 策略**：当 `globalMuted == true` 或无任何有声轨道活跃时，使用 `.ambient`（不打断用户的 Apple Music / 播客）；一旦任一视频、BGM 或实况即将有声播放，切至 `.playback`（mode: `.moviePlayback`）并激活会话，使音频不受静音拨片阻断；监听 `AVAudioSession.interruptionNotification` 与 `routeChangeNotification`（拔出耳机自动暂停）。

### 4.5 原生认证图片缓存（`AuthenticatedImageCache`）

- **复合缓存键（杜绝跨服务器 ID 碰撞）**：
  - 磁盘键：`diskKey = SHA256("\(serverId.uuidString.lowercased())|\(canonicalMediaPath)")`（十六进制 64 位）。不同服务器的 SQLite 自增 `asset_id` 必然重叠，严禁仅以 `asset_id` 作为键。
  - 内存键：`memKey = "\(diskKey)|\(bucket.rawValue)"`，其中 `ImageSizeBucket` 离散化为 `.thumb(maxPixel: 360)`、`.card(maxPixel: 720)`、`.stage(maxPixel: 2048)`、`.original`（避免因视图浮点尺寸微小变化击穿内存缓存）。
- **双层存储设计**：
  - **内存层**：`NSCache<NSString, DecodedImage>`，`totalCostLimit` 设为 `120 MiB`（iOS）/ `256 MiB`（macOS），单图 cost = `pixelWidth * pixelHeight * 4`；iOS 监听 `UIApplication.didReceiveMemoryWarningNotification` 自动调用 `removeAllObjects()`。
  - **磁盘层**：`Library/Caches/dy-vault-images/<serverId>/<diskKey>.bin`（原始响应字节）+ `<diskKey>.meta`（JSON：`etag: String?`、`mimeType: String?`、`contentLength: Int64`、`cachedAt: Date`、`lastAccessedAt: Date`、`maxAge: TimeInterval`）。
    - 目录标记 `isExcludedFromBackup = true`；macOS 权限 `0700` / 文件 `0600`；iOS 文件保护 `completeUntilFirstUserAuthentication`。
    - 写入采用 `.tmp` + 原子替换，默认配额 `512 MiB`（iOS）/ `1 GiB`（macOS）；写入后若总字节超 `110%` 水位，在后台低优先级任务中按 `lastAccessedAt` 升序 LRU 裁剪至 `80%`。
- **`ETag` 条件验证与缓存语义**：
  1. 命中内存层且未强制刷新 → 立即返回。
  2. 命中磁盘层且 `clock.now.timeIntervalSince(meta.cachedAt) < meta.maxAge`（默认读取服务端 `Cache-Control: private, max-age=86400`；后端资产以 SHA-256 不可变落盘）→ 更新 `lastAccessedAt`（内存节流批量落盘）、后台下采样解码、回填内存层返回。
  3. 命中磁盘层但已过期（或显式 `reload`）→ 发起同源 `GET /api/v1/media/{asset_id}` 并附 `If-None-Match: <meta.etag>`（禁止重定向）：
     - `304 Not Modified`：刷新 `cachedAt` / `lastAccessedAt`，解码现有 `.bin` 返回。
     - `200 OK`：校验 `Content-Length` / 实际大小不超过图片解码上限（默认 `50 MiB`），原子覆写 `.bin` 与 `.meta`，清空该 `diskKey` 的所有内存 bucket 后解码返回。
     - `401 Unauthorized`：交由 `AuthCoordinator.handleUnauthorized`，**不回退展示过期私有图片**。
     - 离线/瞬态网络超时：若磁盘仍有 `.bin` 且会话仍处于已认证状态，可返回 stale 图片并在结果元数据标记 `isStale = true`。
- **并发去重（In-Flight Coalescing）**：按 `diskKey` 合并并发下载任务，维护 `waiters: [UUID: CheckedContinuation<Data, Error>]`；单个 SwiftUI 卡片滚出屏幕仅移除其 `UUID` 并以 `CancellationError` 恢复该 continuation，仅当 `waiters.isEmpty` 时取消底层 `URLSessionDataTask`。
- **格式兼容与解压炸弹防护**：
  - 使用 `ImageIO`（`CGImageSourceCreateWithData`），`iOS 26.0+` / `macOS 26.0+` 原生解码 **WebP**（含静帧与多帧检测）、**JPEG**、**JFIF**（魔数 `FF D8 FF`，与后端 `image/jpeg` 一致）、**PNG**。
  - 解码前先读取 `CGImageSourceCopyPropertiesAtIndex(source, 0, nil)` 检查 `pixelWidth * pixelHeight`：若超过 `100_000_000` 像素（100 MP）则拒绝全分辨率解码并强制限制最大边长；缩略图与网格卡片一律调用 `CGImageSourceCreateThumbnailAtIndex`（`kCGImageSourceCreateThumbnailFromImageAlways: true`、`kCGImageSourceCreateThumbnailWithTransform: true`、`kCGImageSourceShouldCacheImmediately: true`、`kCGImageSourceThumbnailMaxPixelSize: bucket.maxPixel`），避免把原图全像素解压进内存。

---

## 5. SSE 实时连接管理器

### 5.1 专用会话配置与原始字节流解析器（`SSEParser`）

后端端点 `GET /api/v1/events/stream`（`backend/app/api/v1/events.py:96-130`、`backend/app/services/event_bus.py`）：
- 响应 `Content-Type: text/event-stream`，首帧立即发送注释 `: connected\n\n`，之后每 `sse_heartbeat_seconds`（默认 `20` 秒）空闲时发送 `: ping\n\n`。
- 服务端默认环形历史容量 `capacity = 500`（仅存非瞬态事件）、单订阅队列 `queue_size = 128`（慢消费者队列满时优先丢弃 `download.progress` / `import.progress`，仍满则断开连接）、最大并发连接 `sse_max_connections = 20`（可通过 `DY_VAULT_SSE_MAX_CONNECTIONS` 调至 `1...500`；耗尽或服务关闭时返回 `503 SSE_UNAVAILABLE`）。
- 专用 `URLSessionBundle.sse` 配置：
  - 基于 `URLSessionConfiguration.ephemeral`，`urlCache = nil`，`requestCachePolicy = .reloadIgnoringLocalAndRemoteCacheData`。
  - `timeoutIntervalForRequest = 75` 秒（略大于应用层 `55` 秒 watchdog，保证由应用层先触发可控重连）。
  - `timeoutIntervalForResource = .greatestFiniteMagnitude`（长连接不设总时长上限）。
  - 请求头固定设置 `Accept: text/event-stream`、`Cache-Control: no-cache`；若内存持有非空 `lastEventID`，附加 `Last-Event-ID: <lastEventID>`；鉴权头/Cookie 按 §3.2 注入。

**`SSEParser` 实现约束（关键避坑）**：
- **禁止使用 `bytes.lines`**：Foundation 的 `AsyncLineSequence` 会跳过/折叠连续空行，破坏 SSE 依赖空行（`\n\n` / `\r\n\r\n` / `\r\r`）划分事件帧的协议语义。
- 采用 `struct SSEParser: Sendable` 消费原始字节块（从 `URLSession.AsyncBytes` 按内部缓冲区读取，单次 `yield` 触发 `touchWatchdog()`）：
  1. 首个字节流若以 UTF-8 BOM（`0xEF 0xBB 0xBF`）开头则剥离。
  2. 行切分在**字节层面**完成：识别 `\r\n`（兼容 `\r` 与 `\n` 跨 chunk 分割，维护 `pendingCR: Bool`）、单独 `\n`、单独 `\r`。
  3. 仅在完整行结束时调用 `String(decoding: lineBytes, as: UTF8.self)`，天然免疫多字节 UTF-8 中文/Emoji 被 TCP 分片截断的问题。
  4. 单帧累计字节上限 **`2 MiB`**（`2_097_152` 字节）：超出时中止当前连接并进入退避重连，防止异常代理导致内存无限增长。
  5. 行语义：
     - **空行**：若 `eventName` 与 `dataLines` 均非空，输出 `SSEFrame(id: currentID, event: eventName, data: dataLines.joined(separator: "\n"))`；随后清空 `eventName` 与 `dataLines`（`id` 仅在收到 `id:` 字段且不含 `\0` 时更新）。
     - **以 `:` 开头**（如 `: connected`、`: ping`）：发出 `.comment` 信号（已重置 watchdog），不修改当前帧缓冲。
     - **字段行**：按首个 `:` 拆分 `field` 与 `value`，若 `value` 首字节为单个 ASCII 空格 `0x20` 则移除 1 个空格；处理 `id`（忽略含 `\0` 的值）、`event`、`data`（追加至 `dataLines`），忽略其他扩展字段（如 `retry` 若需可钳位至 `1...60s`）。
  6. 上层对非空 `frame.id` 与 `lastEventID` 做去重；更新 `lastEventID` 仅针对通过解析的合法帧；畸形 JSON 或后端未来新增的未知 `event:` 名称仅记 `.debug` 日志并**继续消费后续帧**，不断连。

### 5.2 连接状态机、重连退避与系统生命周期

```mermaid
stateDiagram-v2
    [*] --> disconnected
    disconnected --> connecting: start()
    connecting --> connected: HTTP 200 & text/event-stream
    connecting --> fallbackPolling: HTTP 503 SSE_UNAVAILABLE
    connecting --> disconnected: HTTP 401 (notify AuthCoordinator)
    connecting --> reconnecting: network error / non-200 / watchdog 55s

    connected --> reconnecting: EOF / stream error / watchdog 55s
    connected --> disconnected: stop() / iOS background / macOS sleep

    reconnecting --> connecting: backoff elapsed / NWPath satisfied / manual reconnect
    reconnecting --> disconnected: stop() / HTTP 401 / iOS background

    fallbackPolling --> connecting: 15-30s jitter timer / manual reconnect
    fallbackPolling --> disconnected: stop() / iOS background
```

参数与行为严格对齐 `frontend/src/hooks/useEventStream.ts:96-209`：
- **心跳 Watchdog**：`55` 秒（对应后端默认 `20` 秒心跳的 `2.75×`）。请求发起及每次读到任意字节（含 `: connected` / `: ping`）时重置；超时即取消当前 `bytes(for:)` 任务并转入重连。
- **断连提示防闪烁延迟**：从 `.connected` 意外掉线后，先立即清空 `DownloadProgressStore` / `ImportProgressStore` 并标记 `isOffline = true`，延迟 **`5` 秒** 若仍未恢复且未处于 `.fallbackPolling`，才对外暴露 `.reconnecting` 横幅状态（避免 Wi-Fi 切 5G 瞬断引发标题栏抖动）。
- **指数退避**：`delay = min(30.0, pow(2.0, Double(min(failures, 5)))) * Double.random(in: 0.8...1.2)`（`1s → 2s → 4s → 8s → 16s → 30s`，±20% 抖动）；成功收到 `200 text/event-stream` 后清零 `failures = 0`，并在重连恢复或首次建连时发出防抖 `300 ms` 的 `.resync` 主题刷新。
- **`503 SSE_UNAVAILABLE` 降级轮询**：立即切换 `.fallbackPolling`（UI 可展示柔和胶囊并允许手动点击重连），下一次 SSE 探测间隔设为 `15...30` 秒随机值；期间前台每 **`15` 秒** 广播一次 `.resync` 触发活跃页面静默刷新。处于 `.reconnecting` 且前台可见时同样每 `15` 秒触发 `.resync`。
- **`resync.required` 处理**：当客户端携带的 `Last-Event-ID`（格式 `<boot_id>:<seq>`）遇到服务端重启（`boot_id` 变化）、序号越界/非法、或服务端环形缓冲淘汰（`seq <= _evicted`）时，服务端会在 `replay` 中发送 `event: resync.required`、`data: {}`。客户端收到后清空实时进度 Store，并以 `300 ms` 防抖广播 `.resync`，使当前已挂载页面重新拉取快照（未挂载页面仅置 `needsReload = true`，待切回时按需刷新，避免后台同时打爆请求）。
- **`NWPathMonitor` 加速**：监听网络路径由 `.unsatisfied` 转为 `.satisfied`（或切换接口如蜂窝 ↔ Wi-Fi）时，取消当前退避睡眠立即重连。
- **连接名额保护（`sse_max_connections = 20`）**：
  - **iOS**：`scenePhase` 离开 `.active` 进入 `.background` 后，等待 `5` 秒宽限（兼容短暂切出复制链接/通知下拉），随后主动取消 SSE 任务释放服务端槽位，**保留 `lastEventID`**；回到 `.active` 时立即续连，无缝回放期间错过的事件。
  - **macOS**：App 在前后台运行期间保持单一共享连接（多窗口共享同一个 `VaultSession.sseClient`，绝不每窗口开一条流）；收到 `NSWorkspace.willSleepNotification` 时主动断开，收到 `NSWorkspace.didWakeNotification` 时重连并附带 `.resync`。

### 5.3 SSE 事件类型契约表

已核对全仓 `event_bus.py`、`downloader.py`、`sync_coordinator.py`、`importers/service.py`、`account_service.py`、`notifier.py` 与 `useEventStream.ts`：

| # | 事件名 | 瞬态（不进 500 条回放） | Payload 关键字段（ID 均为 `Int64`） | 源码出处 | 客户端分发与主题失效策略 |
|---|---|---|---|---|---|
| 1 | `download.progress` | 是（后端 ≥0.5 s/任务节流） | `id`, `task_id`, `job_id`, `account_id?`, `work_id`, `asset_id`, `status` (`"running"`), `bytes_downloaded`, `bytes_total?` | `event_bus.py:102-115` | 写入 `ProgressBatcher`（200 ms 合并后更新 `DownloadProgressStore`），**不触发 API 刷新** |
| 2 | `download.updated` | 否 | `id`, `task_id`, `job_id?`, `account_id?`, `work_id`, `asset_id`, `status` (`DownloadStatus`), `bytes_downloaded`, `bytes_total?`, `last_error?`, `error_code?`, `attempt_count`, `max_attempts`, `next_retry_at?`, `retry_state`, `retry_scheduled` | `downloader.py:111-124` | **同步**从 `ProgressBatcher` 与 `DownloadProgressStore` 移除 `task_id`；防抖失效 `downloads`、`stats`、`work(work_id)` |
| 3 | `job.updated` | 否 | 完整 `JobView` 字段（`SyncJob` 全列 + `account_label` / `account_nickname` / `account_archived_at`） | `sync_coordinator.py:65-69` | 防抖失效 `jobs`、`job(id)`；若 `status` 非 `queued`/`running`（终态或熔断暂停），额外防抖失效 `stats`、`accounts`、`collections`、`library`、`downloads` |
| 4 | `import.updated` | 否 | 完整 `ImportBatchView` 字段（不含 `staging_rel_dir`） | `importers/service.py:102-113` | 若 `status` 非 `scanning`/`queued`/`running`，**同步**移除 `ImportProgressStore[id]`；防抖失效 `imports`、`importBatch(id)`；若 `status ∈ {succeeded, partial_succeeded, canceled}` 且 `items_imported + items_merged > 0`，额外失效 `library`、`stats` |
| 5 | `import.progress` | 是（后端 ≥0.5 s/批次节流） | 判别联合（均含 `id`, `batch_id`, `status`, `current_stage`）：① `status == "scanning"`：`scanned_entries`, `scanned_files`, `ignored_files?`, `current_label?`；② `status == "running"`：`current_label`, `items_processed`, `items_imported`, `items_merged`, `items_skipped`, `items_failed`, `bytes_copied` | `event_bus.py:121-127`、`importers/service.py:615-691, 880-893` | 写入 `ProgressBatcher`（200 ms 合并后更新 `ImportProgressStore`），**不触发 API 刷新** |
| 6 | `work.archived` | 否 | `id`, `work_id`, `aweme_id`, `archive_status`, `batch_id?`（**注意**：本地导入提交仅当 `batch.items_selected <= 20` 时逐条广播，大批量依赖 `import.updated`） | `downloader.py:641-644`、`importers/service.py:1074-1084` | 防抖失效 `stats`、`collections`、`work(work_id)`（并通知 `ImmersiveFeedEngine` 失效对应 `WorkDetail` LRU 项） |
| 7 | `account.status_changed` | 否 | `id`, `account_id`, `auth_status`, `auth_status_reason?`, `archived_at?`（**注意**：`cooldown_until` 变化也会触发此事件，但字段不在 payload 内） | `account_service.py:182-194` | **立即**失效 `accounts`（拉取最新含 `cooldown_until`），防抖失效 `downloads` |
| 8 | `account.deleted` | 否 | `id`, `account_id` | `account_service.py:259` | **立即**失效 `accounts`、`stats`、`collections`、`library`、`jobs`、`downloads`、`events`、`notifications`；若当前全局 `selectedAccountID == account_id`，重置为 `nil` |
| 9 | `event.created` | 否 | 完整 `EventView` 字段 | `notifier.py:11-28, 74` | 防抖失效 `events`；若 `level != .info`，防抖失效 `stats`；若 `category == .availability`，防抖失效 `library` 及（若有）`work(work_id)` |
| 10 | `resync.required` | 否（仅在重放失败时合成） | `{}` | `event_bus.py:64-65` | 立即清空 `DownloadProgressStore` 与 `ImportProgressStore`，防抖 `300 ms` 广播 `resync` |

> **客户端节流与细粒度渲染隔离**：
> - `DownloadProgressStore` 与 `ImportProgressStore` 为独立 `@MainActor @Observable` 对象，仅由正在渲染进度条的子视图（如单个下载行、单个正在归档的卡片、导入执行卡）读取 `store.progress(for: taskID)`，严禁挂入引发全树重绘的顶层环境快照值类型。
> - `ProgressBatcher`（actor）在多任务并发推送时以 **`200 ms` 尾沿合并**（最高 5 Hz）批量提交到主线程；同时为每个 `task_id` / `batch_id` 维护终态抑制逻辑：收到 `download.updated` 或非活跃 `import.updated` 时**在 actor 内同步删除暂存缓冲并派发主线程立即移除**，杜绝迟到的旧进度包让已完成任务倒退显示 99%。
> - `InvalidationBus` 将 `invalidateSoon(topic)` 按 `300 ms` 窗口合并去重；`invalidateNow(topic)` 跳过防抖直发。

---

## 6. 完整 `/api/v1` API 契约与 DTO 规范

### 6.1 通用编码规范与 64 位整数处理

1. **64 位整数字段（统一使用 `Int64`）**：
   - `public typealias RecordID = Int64`（合法区间 `1...Int64.max`，对应后端 `Field(ge=1, lt=2**63)`，即 `1..<2^63`）。
   - 覆盖全部主键与外键 `id` / `account_id` / `work_id` / `asset_id` / `collection_id` / `job_id` / `task_id` / `batch_id` / `item_id` / `key_id` / `channel_id` / `event_id` / `existing_work_id` / `matched_work_id` / `committed_work_id`。
   - Telegram 话题 ID `TelegramConfig.messageThreadID: Int64?`（`1...Int64.max`；Swift 6 在 64 位平台上 `JSONEncoder` 原生将 `Int64` 序列化为精确 JSON 整数，无需 JS 的 `BigInt` 字符串拼接 hack，但客户端需单元测试验证超出 IEEE-754 双精度安全范围的值 `9_007_199_254_740_993` 与 `Int64.max` 编解码无损）。
   - 其他 64 位计数/时间戳字段：`bytes_downloaded`、`bytes_total`、`file_size_bytes`、`total_size_bytes`、`uploaded_bytes`、`bytes_copied`、`library_*_bytes`、`data_*_bytes`、`published_at_unix`、`duration_ms`、`bitrate`、`sort_position`、`last_modified_ms`、`page`（仅 `WorksQuery.page` 为 `RecordId`，其余分页 `PageNumber` 为 `Int32`，范围 `1...2_147_483_647`；`PageSize` 统一为 `1...100`）。
2. **`JSONDecoder` / `JSONEncoder` 基线（`APICoding`）**：
   - 使用 `.convertFromSnakeCase` / `.convertToSnakeCase` 需谨慎处理含数字后缀的字段（如 `fingerprint_sha256_8`、`raw_sha256`、`story_25_filtered`、`is_h265`），**推荐在 DTO 中显式声明 `CodingKeys`**，100% 避免 `Foundation` snake_case 自动转换歧义。
   - 时间戳格式：后端统一生成带微秒的 UTC ISO-8601 字符串（`2026-12-10T14:00:00.123456Z`，`backend/app/db/models.py:56-59`）。自定义解码策略优先用 `Date.ISO8601FormatStyle(includingFractionalSeconds: true)`，失败后回退 `includingFractionalSeconds: false`；`published_from` / `published_to` 出站统一格式化为 UTC `Z` 结尾字符串。
   - **严禁发送 `extra` 字段与 `NaN`/`Infinity`**：所有请求体模型对应后端 `InputModel(extra="forbid", hide_input_in_errors=True)`；`RuntimeSettings` 与 `ChannelConfig` 额外开启 `strict=True`（整数不得编码为浮点数或字符串，布尔不得编码为 `0`/`1`）。
3. **三态 Patch 编码器（`PatchField<Value>`）**：
   - 后端 `PATCH` 端点依赖 Pydantic `model_dump(exclude_unset=True)`，必须区分「未修改（省略键）」与「显式清空（编码为 `null`）」（如 `AccountPatch.secUID`、`NotificationChannelPatch.accountID`、`ImportItemOverrides.*`）；同时像 `AccountPatch.label` 在后端定义为 `Label = None`（非 `| None`），未修改时必须**省略**，不可编码为 `null`。
   ```swift
   public enum PatchField<Value: Sendable>: Sendable {
       case omitted
       case null
       case value(Value)
   }
   extension PatchField: Equatable where Value: Equatable {}

   public extension KeyedEncodingContainer {
       mutating func encodePatch<V: Encodable & Sendable>(
           _ field: PatchField<V>,
           forKey key: Key
       ) throws {
           switch field {
           case .omitted: break
           case .null: try encodeNil(forKey: key)
           case .value(let wrapped): try encode(wrapped, forKey: key)
           }
       }
   }
   ```
4. **保精度 `JSONValue` 与 Raw JSON 直通**：
   - 用于 `EventView.detail`、`ImportItemView.parsed_metadata`、`ImportItemView.overrides`、`NotificationChannelView.config_meta`、`APIErrorEnvelope.error.details`：解码顺序为 `nil → Bool → Int64 → Double → String → Array → Object`（必须先于 `Double` 解码 `Int64`，且先于 `Int64` 解码 `Bool`）。
   - `GET /api/v1/works/{work_id}/raw` 直接以 UTF-8 `Data` 接收并做轻量格式化展示/复制，不经 `Dictionary` 二次反序列化，既避免超大抖音原始 JSON 重排键顺序，也避免大整数精度损失。

### 6.2 统一错误模型（`APIErrorEnvelope`）

对应 `backend/app/api/errors.py:16-85`：
```swift
public enum ValidationLocSegment: Codable, Equatable, Sendable {
    case key(String)
    case index(Int)

    public init(from decoder: Decoder) throws {
        let container = try decoder.singleValueContainer()
        if let intVal = try? container.decode(Int.self) { self = .index(intVal) }
        else { self = .key(try container.decode(String.self)) }
    }
    public func encode(to encoder: Encoder) throws {
        var container = encoder.singleValueContainer()
        switch self {
        case .key(let s): try container.encode(s)
        case .index(let i): try container.encode(i)
        }
    }
}

public struct ValidationIssue: Codable, Equatable, Sendable {
    public let loc: [ValidationLocSegment]
    public let type: String
}

public struct APIErrorDetail: Codable, Equatable, Sendable {
    public let code: String
    public let message: String
    public let details: [String: JSONValue]

    public var validationIssues: [ValidationIssue] { /* 从 details["issues"] 解码 */ }
}

public struct APIErrorEnvelope: Codable, Equatable, Sendable {
    public let error: APIErrorDetail
}

public enum DyVaultError: Error, Sendable {
    case api(status: Int, code: String, message: String, details: [String: JSONValue], retryAfter: TimeInterval?)
    case invalidServerURL(URLValidationReason)
    case insecurePublicHTTPBlocked
    case invalidAPIKeyFormat
    case missingSessionCookie
    case secureCookieOverInsecureHTTP
    case unexpectedRedirect(status: Int, targetHost: String?)
    case invalidMediaPath
    case transport(URLError.Code, redactedDescription: String)
    case decoding(redactedDescription: String)
    case clientValidation(String)
    case cancelled
}
```

> 本地化错误码词典 `ErrorMessageCatalog` 对齐 `frontend/src/utils/labels.ts:99-204`，覆盖全部通用错误、鉴权限流、导入错误码与 `NOTIFICATION_*` 推送错误码；后端 `details` 已脱敏，客户端展示前仍对未知 `transport` 错误经过 `Redactor.redact`。

### 6.3 `/api/v1` 端点清单

鉴权标记说明：`Public` = 无需凭据；`Auth` = `local` / `session` / `bearer`；`CSRF*` = 强制同源 `Origin`（含 `local` 模式）；`CSRF-S` = 仅 `session` 模式强制同源 `Origin`（客户端对 `local` 与 `session` 所有写请求统一附带）；`Pwd-Any` = `password` 模式下 `session` 与 `bearer` 均可（`local` 返回 `403`）；`Pwd-Session` = 仅 `password + session`（其余 `403`）；`Manage-Notify` = `local` 或 `password + session`（`password + bearer` 返回 `403`）。

#### A. System（`backend/app/api/v1/system.py`，3 个）

| Method | Path | 成功码 | 鉴权 / CSRF | 请求参数 / Body | 响应 DTO 与说明 |
|---|---|---|---|---|---|
| `GET` | `/api/v1/system/health` | `200` | `Public` | — | `Health(status, version, auth_mode)` |
| `GET` | `/api/v1/system/stats` | `200` | `Auth` | `account_id?: RecordID` | `Stats`（账号不存在返回 `404`） |
| `GET` | `/api/v1/system/dashboard` | `200` | `Auth` | `account_id?: RecordID`, `days: 7...90` (服务端默认 `30`，客户端默认 `14`), `tz_offset_minutes: -720...840` (默认 `0`，客户端传 `TimeZone.current.secondsFromGMT() / 60`) | `DashboardResponse`（`Cache-Control: no-store`） |

#### B. Auth & API Keys（`backend/app/api/v1/auth.py`，6 个）

| Method | Path | 成功码 | 鉴权 / CSRF | 请求参数 / Body | 响应 DTO 与说明 |
|---|---|---|---|---|---|
| `GET` | `/api/v1/auth/me` | `200` | `Public` | — | `AuthView(auth_mode, authenticated, non_loopback_warning?)`（`no-store`，无 `via`） |
| `POST` | `/api/v1/auth/login` | `200` | `Public` + `CSRF*` | `LoginInput(password: 1...4096)` | `AuthView` + `Set-Cookie: dy_vault_session`（限流 5 次/60 s 返回 `429` + `Retry-After: 60`；`local` 返回 `403`） |
| `POST` | `/api/v1/auth/logout` | `204` | `Public` + `CSRF*` | — | 空体 + 清除 `dy_vault_session`（`no-store`） |
| `GET` | `/api/v1/auth/api-keys` | `200` | `Pwd-Any` | — | `[ApiKeyView]`（按 `id` 降序） |
| `POST` | `/api/v1/auth/api-keys` | `201` | `Pwd-Session` + `CSRF-S` | `ApiKeyInput(name: 1...128, trim 非空)` | `IssuedKey`（含一次性明文 `key: "dyv_..."`，`no-store`） |
| `DELETE` | `/api/v1/auth/api-keys/{key_id}` | `204` | `Pwd-Session` + `CSRF-S` | `key_id: RecordID` | 空体（不存在 `404`） |

#### C. Accounts（`backend/app/api/v1/accounts.py`，11 个）

| Method | Path | 成功码 | 鉴权 / CSRF | 请求参数 / Body | 响应 DTO 与说明 |
|---|---|---|---|---|---|
| `GET` | `/api/v1/accounts` | `200` | `Auth` | `include_archived: Bool = false`（客户端全局建议传 `true` 以对齐 Web） | `[AccountView]`（按 `id` 升序） |
| `POST` | `/api/v1/accounts` | `201` | `Auth` + `CSRF-S` | `AccountCreate`（`label` 默认 `"Douyin"`、`adapter_name` 默认 `"f2"`、`sync_scopes` 去重 ≤3、`poll_interval_minutes: 15...43200` 默认 `120`、`deep_sync_interval_days: 1...365` 默认 `7`） | `AccountView` |
| `GET` | `/api/v1/accounts/{account_id}` | `200` | `Auth` | `account_id: RecordID` | `AccountView` |
| `PATCH` | `/api/v1/accounts/{account_id}` | `200` | `Auth` + `CSRF-S` | `AccountPatch`（三态 `sec_uid`；其余未变字段省略） | `AccountView` |
| `DELETE` | `/api/v1/accounts/{account_id}` | `204` | `Auth` + `CSRF-S` | `account_id: RecordID` | 仅 `can_delete == true` 可删除，否则 `409 ACCOUNT_HAS_DATA` |
| `POST` | `/api/v1/accounts/{account_id}/archive` | `200` | `Auth` + `CSRF-S` | `account_id: RecordID` | `AccountView` |
| `POST` | `/api/v1/accounts/{account_id}/unarchive` | `200` | `Auth` + `CSRF-S` | `account_id: RecordID` | `AccountView` |
| `PUT` | `/api/v1/accounts/{account_id}/credentials` | `200` | `Auth` + `CSRF-S` | `CredentialsInput(raw, format, user_agent?, sec_uid?, verify_now)`；**整包 JSON ≤ 512 KiB**，归档账号不可调用 | `AccountView`（超限 `413 VALIDATION_ERROR`） |
| `POST` | `/api/v1/accounts/{account_id}/check-session` | `200` | `Auth` + `CSRF-S` | `account_id: RecordID` | `AccountView` |
| `POST` | `/api/v1/accounts/{account_id}/pause` | `200` | `Auth` + `CSRF-S` | `account_id: RecordID` | `AccountView` |
| `POST` | `/api/v1/accounts/{account_id}/resume` | `200` | `Auth` + `CSRF-S` | `account_id: RecordID` | `AccountView`（内部执行带 `resume=True` 的探测） |

#### D. Works & Authors（`backend/app/api/v1/works.py`，6 个；**无 DELETE 端点**）

| Method | Path | 成功码 | 鉴权 / CSRF | 请求参数 / Body | 响应 DTO 与说明 |
|---|---|---|---|---|---|
| `GET` | `/api/v1/works` | `200` | `Auth` | `WorksQuery`（详见 §6.5） | `WorksPage(items, total, page?, page_size, next_cursor?)` |
| `POST` | `/api/v1/works/ingest` | **`202` / `200`** | `Auth` + `CSRF-S` | `IngestInput(account_id: RecordID, input_text: 1...16384)` | `IngestView(status, work_id, aweme_id, job_id?)`（已入队返 `202`；`already_archived` / `relation_added` 且 `job_id == null` 返 **`200`**） |
| `GET` | `/api/v1/works/{work_id}` | `200` | `Auth` | `work_id: RecordID` | `WorkDetail`（`snapshots` 最多返回最新 30 条） |
| `GET` | `/api/v1/works/{work_id}/raw` | `200` | `Auth` | `work_id: RecordID`, `variant: initial \| latest \| tombstone \| import_source`（默认 `latest`） | 脱敏原始 JSON 对象（客户端以 `Data` 直通；缺失返 `404`） |
| `POST` | `/api/v1/works/{work_id}/retry` | `202` | `Auth` + `CSRF-S` | `work_id: RecordID`, 可选 `RetryInput(account_id?)` | `JobView`（`local_*` 作品返 `422 UNSUPPORTED_OPERATION`；省略 `account_id` 且无关联活跃账号返 `409 ACCOUNT_UNCONFIGURED`） |
| `GET` | `/api/v1/authors` | `200` | `Auth` | `q?: ≤256`, `account_id?: RecordID`, `include_removed_relations: Bool = true`, `page: Int32 = 1`, `page_size: 1...100 = 24` | `Page<AuthorAggregate>`（仅聚合 `archive_status == "archived"` 作品） |

#### E. Collections（`backend/app/api/v1/collections.py`，2 个）

| Method | Path | 成功码 | 鉴权 / CSRF | 请求参数 / Body | 响应 DTO 与说明 |
|---|---|---|---|---|---|
| `GET` | `/api/v1/collections` | `200` | `Auth` | `account_id?: RecordID` | `[CollectionView]`（`cover_thumb_urls` 最多 4 项） |
| `GET` | `/api/v1/collections/{collection_id}` | `200` | `Auth` | `collection_id: RecordID` | `CollectionView` |

#### F. Media（`backend/app/api/v1/media.py`，3 个）

| Method | Path | 成功码 | 鉴权 / CSRF | 请求参数 / Headers | 响应说明 |
|---|---|---|---|---|---|
| `GET` | `/api/v1/media/{asset_id}` | `200` / `206` / `304` | `Auth` | `Range?`, `If-None-Match?`, `If-Range?` | 内联二进制流（`404` / `409` / `416`） |
| `HEAD` | `/api/v1/media/{asset_id}` | `200` / `206` / `304` | `Auth` | `Range?`, `If-None-Match?`, `If-Range?` | 仅响应头，不打开文件句柄 |
| `GET` | `/api/v1/media/{asset_id}/download` | `200` / `206` / `304` | `Auth` | `Range?`, `If-None-Match?`, `If-Range?` | 附 `Content-Disposition: attachment; filename="..."` |

#### G. Jobs & Downloads（`backend/app/api/v1/jobs.py`，6 个）

| Method | Path | 成功码 | 鉴权 / CSRF | 请求参数 / Body | 响应 DTO 与说明 |
|---|---|---|---|---|---|
| `GET` | `/api/v1/jobs` | `200` | `Auth` | `status?: JobStatus`, `scope?: JobScope`, `account_id?: RecordID`, `page = 1`, `page_size = 20` | `Page<JobView>` |
| `POST` | `/api/v1/jobs/trigger` | `202` | `Auth` + `CSRF-S` | `JobInput`（`scope` 不含 `manual_url`，互斥规则见 §6.5） | `JobView` |
| `GET` | `/api/v1/jobs/{job_id}` | `200` | `Auth` | `job_id: RecordID` | `JobView` |
| `POST` | `/api/v1/jobs/{job_id}/cancel` | `200` | `Auth` + `CSRF-S` | `job_id: RecordID` | `JobView` |
| `GET` | `/api/v1/downloads` | `200` | `Auth` | `status?: [DownloadStatus]`（**可重复键** `?status=failed&status=url_expired`）, `account_id?`, `job_id?`, `retry_pending?: Bool`, `page = 1`, `page_size = 20` | `Page<DownloadView>`（运行中任务自动混入 `event_bus.live_progress`） |
| `POST` | `/api/v1/downloads/retry-failed` | `202` | `Auth` + `CSRF-S` | 可选 `RetryInput(account_id?)`（省略时仅当**恰好 1 个未归档账号**时成功，否则 `422`） | `JobView` |

#### H. Events & SSE（`backend/app/api/v1/events.py`，4 个）

| Method | Path | 成功码 | 鉴权 / CSRF | 请求参数 / Body / Header | 响应 DTO 与说明 |
|---|---|---|---|---|---|
| `GET` | `/api/v1/events` | `200` | `Auth` | `level?`, `category?`, `unacknowledged_only: Bool = false`, `account_id?`, `page = 1`, `page_size = 50` | `Page<EventView>` |
| `POST` | `/api/v1/events/ack-all` | `200` | `Auth` + `CSRF-S` | 可选 `AckAllInput(account_id?, level?, category?)` | `Acknowledgment(acknowledged_count)` |
| `POST` | `/api/v1/events/{event_id}/ack` | `200` | `Auth` + `CSRF-S` | `event_id: RecordID` | `EventView` |
| `GET` | `/api/v1/events/stream` | `200` | `Auth` | Header `Last-Event-ID?` | `text/event-stream`（满载/停机返 `503 SSE_UNAVAILABLE`） |

#### I. Settings（`backend/app/api/v1/settings.py`，2 个）

| Method | Path | 成功码 | 鉴权 / CSRF | 请求参数 / Body | 响应 DTO 与说明 |
|---|---|---|---|---|---|
| `GET` | `/api/v1/settings` | `200` | `Auth` | — | `RuntimeSettings`（20 个字段） |
| `PATCH` | `/api/v1/settings` | `200` | `Auth` + `CSRF-S` | `RuntimeSettingsPatch`（仅编入变更键，`strict=True`，`allow_inf_nan=False`） | 合并后的 `RuntimeSettings` |

#### J. Offline Imports（`backend/app/api/v1/imports.py`，14 个；**全部写操作受 `require_import_csrf` 保护**）

| Method | Path | 成功码 | 鉴权 / CSRF | 请求参数 / Body | 响应 DTO 与说明 |
|---|---|---|---|---|---|
| `GET` | `/api/v1/imports/config` | `200` | `Auth` | — | `ImportConfigView` |
| `GET` | `/api/v1/imports/directories` | `200` | `Auth` | `subpath: ≤1024 = ""` | `ImportDirectoriesView`（未启用目录导入返 `404 DIRECTORY_IMPORT_DISABLED`） |
| `POST` | `/api/v1/imports/scans` | `202` | `Auth` + **`CSRF*`** | 可选 `ImportScanInput(subpath="", recursive=true, note?: ≤1024)` | `ImportBatchView` |
| `POST` | `/api/v1/imports/uploads` | `201` | `Auth` + **`CSRF*`** | 可选 `ImportUploadInput(note?: ≤1024)` | `ImportBatchView` |
| `POST` | `/api/v1/imports/uploads/{batch_id}/files` | `200` | `Auth` + **`CSRF*`** | `multipart/form-data`（`files`, `relative_paths?`, `last_modified_ms?`；≤100 文件/片，详见 §6.5） | `ImportUploadFilesView` |
| `POST` | `/api/v1/imports/uploads/{batch_id}/scan` | `202` | `Auth` + **`CSRF*`** | `batch_id: RecordID` | `ImportBatchView` |
| `GET` | `/api/v1/imports/batches` | `200` | `Auth` | `status?: ImportStatus`, `mode?: ImportMode`, `page = 1`, `page_size = 20` | `Page<ImportBatchView>` |
| `GET` | `/api/v1/imports/batches/{batch_id}` | `200` | `Auth` | `batch_id: RecordID` | `ImportBatchView` |
| `GET` | `/api/v1/imports/batches/{batch_id}/items` | `200` | `Auth` | `match_status?: ImportMatchFilter`, `commit_status?`, `detected_format?`, `selected?: Bool`, `edited_only?: Bool`, `q?: ≤256`, `page = 1`, `page_size = 25` | `Page<ImportItemView>` |
| `PATCH` | `/api/v1/imports/batches/{batch_id}/items/{item_id}` | `200` | `Auth` + **`CSRF*`** | `ImportItemPatch(selected?, overrides?, reset_overrides?)` | `ImportItemView` |
| `POST` | `/api/v1/imports/batches/{batch_id}/items/bulk-select` | `200` | `Auth` + **`CSRF*`** | `ImportBulkSelect(action, match_status?, detected_format?, q?, item_ids?: [RecordID] ≤500)` | `ImportBulkSelectView` |
| `POST` | `/api/v1/imports/batches/{batch_id}/commit` | `202` | `Auth` + **`CSRF*`** | 可选 `ImportCommitInput(attach_relation_on_duplicate = false)` | `ImportBatchView` |
| `POST` | `/api/v1/imports/batches/{batch_id}/cancel` | `200` | `Auth` + **`CSRF*`** | `batch_id: RecordID` | `ImportBatchView` |
| `DELETE` | `/api/v1/imports/batches/{batch_id}` | `204` | `Auth` + **`CSRF*`** | `batch_id: RecordID` | 仅删除暂存批次记录与 staging 文件，不触碰已归档作品 |

#### K. Notification Channels（`backend/app/api/v1/notifications.py`，6 个；中间件统一附 `Cache-Control: no-store`，`POST`/`PATCH` 除 `/test` 限 **64 KiB**）

| Method | Path | 成功码 | 鉴权 / CSRF | 请求参数 / Body | 响应 DTO 与说明 |
|---|---|---|---|---|---|
| `GET` | `/api/v1/notification-channels` | `200` | `Auth` | — | `[NotificationChannelView]`（按 `id` 升序） |
| `POST` | `/api/v1/notification-channels` | `201` | `Manage-Notify` + `CSRF-S` | `NotificationChannelCreate`（上限 50 通道，超限 `409 NOTIFICATION_CHANNEL_LIMIT_REACHED`） | `NotificationChannelView` |
| `GET` | `/api/v1/notification-channels/{channel_id}` | `200` | `Auth` | `channel_id: RecordID` | `NotificationChannelView` |
| `PATCH` | `/api/v1/notification-channels/{channel_id}` | `200` | `Manage-Notify` + `CSRF-S` | `NotificationChannelPatch`（含三态 `account_id` 与 `_CLEARABLE` 开关） | `NotificationChannelView` |
| `DELETE` | `/api/v1/notification-channels/{channel_id}` | `204` | `Manage-Notify` + `CSRF-S` | `channel_id: RecordID` | 空体 |
| `POST` | `/api/v1/notification-channels/{channel_id}/test` | `200` | `Manage-Notify` + `CSRF-S` | `channel_id: RecordID` | `NotificationTestResult(ok, error_code?, message, sent_at?)`（单通道限流 1 次/5 s 返 `429` + `Retry-After: 5`；SSRF 返 `403 SSRF_BLOCKED`） |

> 注：非 `/api/v1` 辅助文档端点 `/api/openapi.json`、`/api/docs`、`/api/redoc` 客户端不调用。

#### L. 博主订阅与智能创作者导入

- 原生 API 请求携带 `X-DyVault-Capabilities: creators`，启用博主相关统计、博主同步范围和扩展账号字段。任务与概览查询也可显式使用 `include_creator_scopes=true`。鉴权能力仍由 `ServerCapabilities` 根据服务器模式、客户端凭据类型和登录状态推导。
- 博主 API 支持关注列表或链接预览、订阅、更新、绑定、合并和同步。任务输入以 `creator_id` 指定单个博主，任务返回的 `target_ref` 用于跳转详情，`target_creator_nickname` 用于快照标题。
- 目录导入可按作品来源归入博主。现有博主目标和智能分组共用批次预检流程。智能分组通过 `creator-groups`、`creator-config` 与 `creator-groups/remap` 加载预估、映射和候选明细，提交前展示新建、归入、跳过及冲突预测。作品与本地博主的关系由服务器在提交时建立。
- 外部预览头像走独立 `ExternalPreviewImageCache`。其无凭据会话限制可接收的 URL 和响应并使用短时内存缓存。已归档头像继续通过同源认证图片缓存加载。

#### M. 外接存储与库迁移

- `VaultWorkspace` 在免密或密码会话下读取 `/storage`，聚合健康、活动迁移、读回状态和清理结果。密码服务器的 API Key 连接跳过 `/storage*`，客户端以 `/system/stats` 提供基础摘要。离线和只读暂停写入，迁移期间暂停新建同步、下载和导入。只读源可迁移并保留源文件，离线源可切换路径或恢复默认。
- 设置页在前台编辑目标或确认恢复默认时，每 4 秒读取阻塞状态。路径探测以输入文本、迁移模式和当前配置路径作为结果身份，迁移与仅切换提交服务端探测返回的路径。恢复默认由 `/storage/reset-to-default` 解析部署配置。
- 提交冲突返回的确认要求在本次确认窗中逐项累加。同步、下载与导入阻塞状态刷新后由用户检查和再次提交。旧目录清理提交迁移记录中的原始 `source_path`，清单校验和文件删除由服务端执行。
- `storage.migration.progress` 提供迁移计数，`storage.migration.updated` 和 `storage.location.updated` 触发详情、统计与媒体库失效刷新。SSE 断开时活动操作轮询快照。同步切换结果在输出成功提示前登记迁移 ID，用于对同一次 SSE 完成通知去重。
- 已读回执按服务器隔离并绑定迁移结果版本。隐藏旧库备份提示按服务器、迁移 ID 与创建时间持久化。历史记录仍可查看明细及可执行的清理入口。

### 6.4 核心枚举真值表

| Swift 枚举 | Raw Values |
|---|---|
| `AuthMode` | `local`, `password` |
| `AccountStatus` | `active`, `unconfigured`, `session_expired`, `verification_required`, `paused_manual`, `error` |
| `SyncScope` | `like`, `bookmark`, `collections` |
| `CookieFormat` | `auto`, `header`, `cookie_editor_json`, `storage_state_json`, `netscape_txt` |
| `WorkSource` | `like`, `bookmark`, `manual_url`, `local_import` |
| `WorkAccountSource` | `like`, `bookmark`, `collection`, `manual_url` |
| `SourceBucket` | `like`, `bookmark`, `collection`, `manual_url`, `local_import` |
| `WorkType` | `video`, `image_album`, `live_album`, `unknown` |
| `Availability` | `active`, `missing_from_source`, `deleted_upstream`, `private_upstream`, `story_25_filtered`, `restricted_upstream`, `unknown`（筛选器额外含 `all`, `unavailable`） |
| `ArchiveStatus` | `archived`, `pending`, `downloading`, `partial`, `metadata_only`, `failed` |
| `RelationState` | `present`, `removed_from_source` |
| `AssetRole` | `video_primary`, `image_slide`, `live_photo_video`, `audio_bgm`, `cover_origin`, `cover_thumb`, `author_avatar` |
| `AssetStatus` | `pending`, `downloading`, `ready`, `failed`, `unavailable` |
| `WorkSort` | `first_seen_desc`, `published_desc`, `published_asc`, `disappeared_desc`, `size_desc`, `source_order` |
| `WorksCodecFilter` / `CodecBucket` | 筛选：`all`, `h264`, `hevc`, `other`；Dashboard 分布额外含 `unknown` |
| `SnapshotReason` | `initial`, `metadata_changed`, `availability_changed`, `tombstone` |
| `RawVariant` | `initial`, `latest`, `tombstone`, `import_source` |
| `IngestStatus` | `already_archived`, `relation_added`, `queued` |
| `JobScope` / `JobTriggerScope` | `JobScope`：`all`, `like`, `bookmark`, `collections`, `single_collection`, `manual_url`, `retry_downloads`（触发时不含 `manual_url`） |
| `JobMode` / `JobTrigger` | `incremental`, `deep`, `single` / `scheduled`, `manual`, `startup_recovery` |
| `JobStatus` | `queued`, `running`, `paused_auth`, `paused_verification`, `succeeded`, `partial_succeeded`, `failed`, `canceled` |
| `DownloadStatus` | `queued`, `running`, `succeeded`, `failed`, `url_expired`, `canceled` |
| `RetryState` / `AttentionRetryState` | `none`, `scheduled`, `paused_account`, `exhausted`, `non_retryable` / 后三项 |
| `EventLevel` | `info`, `warning`, `error` |
| `EventCategory` | `auth`, `verification`, `sync`, `download`, `availability`, `system`, `import` |
| `ImportMode` | `upload`, `directory` |
| `ImportStatus` | `uploading`, `scanning`, `preview_ready`, `queued`, `running`, `succeeded`, `partial_succeeded`, `failed`, `canceled`, `expired` |
| `ImportFormat` | `dy_vault`, `douyin_raw`, `ytdlp_info`, `flat_json`, `nfo_xml`, `sidecar_txt`, `pure_media`, `unknown` |
| `ImportMatch` / `ImportMatchFilter` | `new`, `merge_missing`, `duplicate_skip`, `conflict`, `error`（筛选额外含 `importable`, `issue`） |
| `ImportCommitStatus` | `pending`, `running`, `imported`, `merged`, `skipped`, `failed`, `canceled` |
| `ImportBulkAction` | `select_all`, `deselect_all`, `select_new`, `select_importable` |
| `NotificationChannelType` | `webhook`, `bark`, `telegram`, `feishu`, `wecom` |
| `NotificationLastStatus` | `succeeded`, `failed` |
| `BarkLevel` | `active`, `timeSensitive`, `passive`, `critical` |

### 6.5 关键查询、表单与分片上传约束

1. **`WorksQuery` 客户端构造不变量（`WorksFilter.validatedQuery(pagination:)`）**：
   - **分页枚举互斥**：`public enum WorksPagination: Equatable, Sendable { case firstPage; case page(RecordID); case cursor(String) }`，在类型层彻底杜绝同时发送 `page` 与 `cursor`；且 `.page(p)` 校验 `(p - 1) <= (Int64.max - 1) / Int64(pageSize)`。
   - **`local_import` 与 `account_id` 互斥**：选择 `source == .localImport` 时 UI 自动清空查询中的 `account_id`（提示「本地导入作品不归属任何抖音账号」），若仍传入则 `validatedQuery` 拒绝构造。
   - **`source_order` 使用前提**（严格匹配 `backend/app/repositories/work_query.py:164-175`）：
     1. `source != .localImport`。
     2. `(collectionID == nil) != (source == .all)`（异或关系：必须**恰好**指定 `collectionID` 或单个远端 `source ∈ {like, bookmark, manual_url}` 之一；同时指定两者返 `422`）。
     3. 当 `collectionID == nil` 且服务端总账号数 `allAccountsIncludingArchived.count > 1` 时，**必须**指定 `account_id`（不可仅统计未归档账号）。
   - **搜索词限制**：`q` 总长 `≤ 256` 字符且按空白拆分 `≤ 12` 词（超出在发起请求前 inline 提示）。
   - **游标失效**：`cursor`（≤512 字符）内部绑定了 `sort` 字段，修改任意筛选条件或 `sort` 时必须丢弃 `nextCursor` 回到 `.firstPage`。
   - **作品 ID 校验边界**（`AGENTS.md` §6）：客户端仅在展示/编辑 `ImportItemOverrides.aweme_id` 时做远端正则 `^[0-9]{1,32}$` 提示；本地导入作品 `is_local_id == true`（`^local_[0-9a-f]{16}$`）禁用「重试下载」按钮。
2. **`JobInput` 互斥约束**：建模为 Swift 关联值枚举，编译期保证 `.singleCollection(collectionID, mode)` 必带 `collection_id` 且 `.retryDownloads` 强制 `mode = .single`（其余 scope 仅允许 `incremental` / `deep`）。
3. **`RuntimeSettings` 范围与跨字段约束**（`backend/app/services/runtime_settings.py:18-51`）：
   - `request_delay_min_sec` (`1...300`) ≤ `request_delay_max_sec` (`1...300`)；
   - `global_request_delay_min_sec` (`0...300`) ≤ `global_request_delay_max_sec` (`0...300`)；
   - `download_retry_base_delay_sec` (`10...86400`) ≤ `download_retry_max_delay_sec` (`10...604800`)；
   - 其余边界：`download_concurrency: 1...4`、`incremental_stop_threshold: ≥1`、`backfill_max_pages_per_run: 1...500`、`deep_max_pages_safety_limit: 1...2000`、`max_video_size_mb: 1...Int32.max`、`max_other_asset_size_mb: 1...Int32.max`、`min_free_disk_mb: 64...Int32.max`、`jitter_minutes: 0...1440`、`max_concurrent_sync_accounts: 1...4`、`account_sync_stagger_sec: 0...3600`、`download_max_attempts: 1...10`。
4. **告警推送通道 5 类 `config` 约束**（`backend/app/services/notification_service.py:111-212, 623-629`）：
   - `webhook`：`url`（必填 http/https，无 userinfo/尾冒号/反斜杠/port 0，≤2048）、`signing_secret?`（1...512，支持 `clear_signing_secret: Bool`）、`authorization?`（1...1024 可打印 ASCII 且首尾无空白，支持 `clear_authorization: Bool`）。
   - `bark`：`device_key`（必填 `^[A-Za-z0-9_-]{1,256}$`）、`server_url`（默认 `https://api.day.app`，base URL 无 `?`/`#`，≤1024）、`group`（默认 `"dy-vault"`，≤64）、`sound?`（≤64）、`icon?`（`^https://.+`，≤2048）、`level?`（`BarkLevel`）。
   - `telegram`：`bot_token`（必填 `^[0-9]{5,20}:[A-Za-z0-9_-]{20,128}$`）、`chat_id`（必填 `^(?:-?[0-9]{1,32}|@[A-Za-z0-9_]{5,64})$`）、`api_base_url`（默认 `https://api.telegram.org`，base URL ≤1024）、`message_thread_id?: Int64`（`1...Int64.max`）、`disable_notification: Bool`（默认 `false`）。
   - `feishu`：`webhook_url`（必填 ≤2048）、`signing_secret?`（1...256，支持 `clear_signing_secret: Bool`）。
   - `wecom`：`webhook_url`（必填 ≤2048）。
   - 编辑（`PATCH`）语义：`_CLEARABLE` 字段（`webhook.signing_secret`、`webhook.authorization`、`feishu.signing_secret`）留空或发 `null` 会保留原值，清除**必须**发 `clear_<field>: true` 且不得同时提交非空新值；注意 `config_meta` 仅对**字符串**键生成 `has_<key>: true`，不包含 `message_thread_id` 与 `disable_notification` 的存在状态，编辑表单须给出明确占位文案提示。
5. **本地导入分片流式上传（`MultipartFileBuilder`）**（`backend/app/importers/upload_stream.py`、`sources.py:18-46`、`sniff.py:10-45`）：
   - 分片切分：单次请求 `files.count <= min(100, config.max_upload_chunk_files)` 且目标累计字节 `≤ 256 MiB`（单文件本身超 256 MiB 且 `≤ config.max_upload_file_mb` 时独占 1 片；同时核对总 part 数 `≤ 300`，单 part 头与文本字段值各 `≤ 8 KiB`）。
   - 自动忽略项（任意路径段命中，小写比较）：`.ds_store`、`thumbs.db`、`desktop.ini`、`@eadir`、`#recycle`、`.git` 及 `._*` 前缀文件。
   - 相对路径预校验（统一 `/` 分隔，去前导 `/`）：非空、Unicode 标量长度 `≤ 1024`、无 `\`、无 Windows 盘符（`^[A-Za-z]:`）、无 Unicode `Cc`（控制）/ `Cs`（代理）字符、目录层级 `≤ 16` 段、无空段、`.` 或 `..`、单段 UTF-8 字节长 `≤ 255`、批次内无重复路径。
   - **支持扩展名动态驱动**：读取 `GET /imports/config` 的 `supported_extensions`（当前后端支持 `.mp4`, `.mov`, `.jpeg`, `.jpg`, `.jfif`, `.png`, `.webp`, `.m4a`, `.mp3`, `.json`, `.nfo`, `.txt`；**明确不支持 `.heic`/`.heif`**，iOS `PhotosPicker` 选取到 HEIC/HEIF 时应提示用户不受支持或提供可选 JPEG 兼容导出提示，绝不静默丢弃）。
   - **Form 字段对齐与 `[` 前缀转义**：
     - 对片内每个文件依次写入 `files`（`filename` 仅放清洗后的 basename，避免触发 Windows 路径/斜杠拒绝）、`relative_paths`（当 `chunk.count == 1` 且 `relPath.trimmingCharacters(in: .whitespacesAndNewlines).hasPrefix("[")` 时，写入 JSON 单元素数组字符串如 `["[合集]/01.mp4"]`，规避 `upload_stream.py:176` 误判）、`last_modified_ms`（非负 `Int64` 毫秒字符串，`< 2^63`）。
   - **流式落盘上传**：`MultipartFileBuilder` 使用 ASCII 随机 boundary（长度 ≤ 70）以 `1 MiB` 缓冲将 multipart body 顺序写入 `<tmp>/dy-vault-uploads/<uuid>.multipart`，随后调用 `URLSessionBundle.mediaTransfer.uploadTask(with: request, fromFile: bodyFileURL)` 并在完成/取消/失败的 `defer` 中删除临时 body 文件，保证上传数 GB 归档时客户端内存占用恒定在几 MB 级别。

---

## 7. 原生「上下滑沉浸式刷库」数据与播放器窗口引擎

### 7.1 总体架构与数据源复用

```mermaid
flowchart LR
    Source["Library / Unavailable / Collection / Author View"] -->|FeedSeed snapshot| DS["FeedDataSource (Cursor-only + Dedupe)"]
    DS -->|GET /api/v1/works?cursor=...| API["APIClient"]
    DS -->|items + activeIndex| Engine["ImmersiveFeedEngine (@MainActor @Observable)"]
    Engine -->|Stage 1: priority window -2..+3| DetailCache["WorkDetail LRU Cache (cap 24)"]
    DetailCache -->|GET /api/v1/works/{id}| API
    Engine -->|Stage 2: window -1..+1| Pool["3-Slot AVPlayer Pool (prev / current / next)"]
    Engine -->|current album BGM| BGM["Dedicated bgmPlayer (max 1)"]
    Engine -->|album image & cover prefetch| ImgCache["AuthenticatedImageCache"]
    Pool -->|CodecPreflight + Auth headers| Factory["MediaAssetFactory"]
```

- **无缝接力种子（`FeedSeed`）**：
  ```swift
  public struct FeedSeed: Sendable {
      public let filter: WorksFilter          // 完整复用当前 q / accountID / source / collectionID / includeRemovedRelations / availability / archiveStatus / workType / codec / authorSecUID / publishedFrom / publishedTo / sort / pageSize
      public let initialItems: [WorkSummary]  // 列表页已加载的有序条目（后端即使 page=N 请求亦会返回末页 next_cursor）
      public let anchorWorkID: RecordID       // 用户点击进入的作品 ID
      public let nextCursor: String?          // 与 initialItems 尾项匹配的 keyset 游标
      public let totalCount: Int
      public let allAccountsCount: Int        // 含已归档账号，用于校验 source_order
  }
  ```
  - 作品库、已失效、收藏夹详情统一默认采用**游标分页（`.firstPage` → `.cursor(nextCursor)`）**，既天然规避 `page`/`cursor` 互斥与新归档入库引起的偏移重复，也让任意位置进入刷库时可直接向前后无缝滑动。
  - 若用户在 macOS 启用了传统页码跳转并从第 `N` 页进入，`FeedDataSource` 仍以该页的 `initialItems` 向下通过 `nextCursor` 续加载，不混传 `page` 与 `cursor`。
- **前向续加载与去重**：
  - 当 `items.count - 1 - currentIndex <= 5`、`nextCursor != nil` 且 `!isLoadingMore` 时，触发单飞 `loadNextPage()`。
  - 维护 `seenIDs: Set<RecordID>` 过滤极端并发变动导致的重复 ID；`totalCount` 同步更新自最新 `WorksPage.total`。
  - 退出刷库返回原列表时，可将新拉取并去重后的尾部条目与 `nextCursor` 回传列表 Store，并可选将列表滚动对齐至用户最后浏览的 `currentWorkID`。

### 7.2 两阶段滑动窗口（解决 `WorkSummary` 无 `media_assets` 约束）

因为 `GET /api/v1/works` 返回的 `WorkSummary` 不含 `media_assets`（`video_primary` / `image_slide` / `live_photo_video` / `audio_bgm` 的 `stream_url`），引擎采用零黑屏两阶段滑窗：

1. **首帧即绘（0 ms 网络等待）**：每个分页卡片立即可用 `WorkSummary.coverOriginURL ?? coverThumbURL` 从 `AuthenticatedImageCache` 呈现封面，并叠加作者、文案、话题、来源/失效徽标与操作栏。
2. **快速甩动防抖（`100 ms`）**：分页索引 `rawIndex` 变化时立即暂停上一条音频；等待 `100 ms` 位置稳定后提交为 `settledIndex` 并驱动网络预取与播放器槽位轮转，避免连续快滑 10 条产生风暴式 `GET /works/{id}` 请求与 `AVURLAsset` 探针。
3. **阶段 1 — `WorkDetail` 优先级预取窗口 `[settledIndex - 2, settledIndex + 3]`**：
   - 拉取优先级顺序：`0 → +1 → -1 → +2 → +3 → -2`。
   - 并发上限 `2`（通过轻量任务队列控制，不抢占当前视频起播带宽）。
   - 离开 `[settledIndex - 2, settledIndex + 3]` 的在途 detail `Task` 立即 `cancel()`。
   - 已获取的 `WorkDetail` 存入容量 `24` 条的内存 LRU 缓存；收到 SSE `work(id)` / `resync` / `authEpoch` 变更时失效对应项（当前正在观看的作品失效后静默刷新详情，若原不可播资产已变为 `ready` 则自动装配播放器）。

### 7.3 固定 3 槽位 `AVPlayer` 池与混排控制

- **槽位上限不变量**：任意时刻池内最多持有 **3 个可复用 `AVPlayer` 实例**（标识为 `slotA`、`slotB`、`slotC`，逻辑映射到 `.prev` / `.current` / `.next`）以及 **1 个专用于当前图集/实况作品的 `bgmPlayer`**。
- **零重建轮转算法（以向下滑 `k → k + 1` 为例）**：
  1. 若 `k - 1` 绑定了槽位（旧 `.prev`）：调用 `slot.reset()`——`pause()`、移除 `status` / `presentationSize` / `AVPlayerItemDidPlayToEndTime` 观察者、取消 `asset.load(...)` `Task`、`replaceCurrentItem(with: nil)`、清空 `boundWorkID` 与 `boundAssetID`。
  2. 旧 `.current`（作品 `k`）**原地降级**为 `.prev`：`pause()`、`isMuted = true`、`currentItem?.preferredForwardBufferDuration = 1.0`（保留少量已缓冲帧以便用户立刻回滑秒开；可选 seek 回 `.zero` 或保留进度）。
  3. 旧 `.next`（作品 `k + 1`）**原地晋升**为 `.current`（若 `boundAssetID` 匹配且 `boundAuthEpoch == currentAuthEpoch`，零重建直接接管！）：将 `currentItem?.preferredForwardBufferDuration = 0`（交由系统自适应流畅缓冲），同步 `isMuted = globalMuted`，若用户未手动暂停则立即 `play()`。
  4. 回收后的空闲槽位分配给新 `.next`（作品 `k + 2`）：若其 `WorkDetail` 已就绪且为可内播视频，创建 `AVURLAsset`（带当前 `authEpoch` 认证头）与 `AVPlayerItem`，设置 `preferredForwardBufferDuration = 4.0`、`isMuted = true`、`pause()` 静默预热首段 Range 缓冲。
  - 向上滑 `k → k - 1` 为完全对称操作；发生跨度 `|newIndex - oldIndex| > 2` 的跳跃时，先全部 `reset()` 再按 `current → next → prev` 顺序装配。
- **循环播放**：普通视频采用 `NotificationCenter` 监听 `AVPlayerItemDidPlayToEndTime`（按 `object: item` 精确过滤），回调中 `await player.seek(to: .zero, toleranceBefore: .zero, toleranceAfter: .zero)` 后按 `isUserPaused` 续播；不使用 `AVQueuePlayer` + `AVPlayerLooper`，避免内部复制 `AVPlayerItem` 增加缓冲占用与槽位回收复杂度。

**混排作品类型控制策略**：

| 作品形态 | `.prev` / `.next` 预加载行为 | `.current` 激活行为 | 占用视频槽位？ |
|---|---|---|---|
| 可内播 `video`（`video_primary.status == .ready` 且通过 `CodecPreflight`） | 绑定空闲 `AVPlayer`，`preferredForwardBufferDuration = 4.0`，暂停静音预热 | 解除静音（遵循 `globalMuted`），自动循环播放；单击暂停/播放，底部细进度条支持拖拽 | 是（1 槽） |
| 不可内播 `video`（如 `bytevc2` / `vvc` / `h266` 或运行时 `decodeFailed`） | 仅预取 `cover_origin` 图像，**严禁创建 `AVPlayerItem`** | 展示模糊封面 + 编码信息 Liquid Glass 降级卡 + 原文件下载/分享 +「仍尝试原生播放」 | 否（回收 `.idle`） |
| `image_album`（图文） | 仅预取第 0 张 `image_slide`（`.stage` bucket） | 横向分页浏览全部 `image_slide`；有 ready `audio_bgm` 时由 `bgmPlayer` 自动循环播放（遵循 `globalMuted`） | 否（仅用 `bgmPlayer`） |
| `live_album`（实况图文） | 仅预取第 0 张 `image_slide`（`.stage` bucket）；延后拉取 `live_photo_video` 避免争抢带宽 | 横向分页浏览；按 §4.4 `AlbumAudioCoordinator` 控制当前页 `live_photo_video`（可复借 `.current` 对应的 1 个 `AVPlayer` 槽位，**总数仍 ≤ 3**）与 `bgmPlayer` 严格互斥；切 slide 立即释放旧实况项 | 仅激活实况时复借 `current` 槽 |
| `metadata_only` / `is_stub` / `pending` / `downloading` / `failed` | 仅预取封面 | 展示封面 + 归档/失效状态卡（下载中局部订阅 `DownloadProgressStore`；有 tombstone 可打开 `raw_tombstone.json`；非 `local_*` 失败作品可点重试） | 否 |

- **手势与跨端交互**：
  - iOS：纵向 `ScrollView(.vertical)` + `LazyVStack(spacing: 0)` + `.containerRelativeFrame([.horizontal, .vertical])` + `.scrollTargetLayout()` + `.scrollTargetBehavior(.paging)` + `.scrollPosition(id:)`；图集页内嵌套横向分页容器，当双指捏合缩放 `zoomScale > 1.0` 时通过 `.scrollDisabled(true)` 暂时锁定外层纵/横翻页，还原至 `1.0` 后恢复。
  - macOS：支持触控板分页与键盘全操控——`↓` / `J` 下一条、`↑` / `K` 上一条、`←` / `→` 图集翻页、`Space` 播放/暂停、`M` 全局静音、`L` 切换实况、`I` 侧栏检视器抽屉、`Esc` 退出刷库。
  - 全屏 Liquid Glass 浮层：右侧纵向玻璃胶囊操作条（静音、实况标记、进入完整详情/元数据、下载原文件、查看 Raw JSON / 重试，**无任何删除按钮**），支持清屏模式隐藏非必要浮层。
- **异常与内存回收**：
  - iOS `didReceiveMemoryWarningNotification`：立即 `reset()` `.prev` 与 `.next` 槽位，将 `WorkDetail` LRU 收敛至 `[current - 1, current + 1]`，清空 `AuthenticatedImageCache` 内存层。
  - `scenePhase == .background`：暂停 `.current` 播放器与 `bgmPlayer`，记录 `wasPlayingBeforeBackground`；返回 `.active` 时仅当此前正在播放且非用户手动暂停才恢复。
  - 视图消失 / macOS 关闭窗口 / 切服：`await engine.teardown()` 同步取消所有预取任务、防抖任务、`reset()` 全部 3 个 `AVPlayer` 与 `bgmPlayer`，并释放 iOS `.playback` 音频会话激活状态（`.notifyOthersOnDeactivation`），彻底杜绝幽灵音频。
  - `authEpoch` 变化（重登录后）：清零 3 个槽位与 `bgmPlayer` 的绑定、失效带旧态错误记录，并以新凭据重新装配当前可见项（尽量 seek 回 `lastPlaybackTime`）。

---

## 8. 测试与构建验收架构

### 8.1 可测性依赖注入接缝

`DyVaultCore` 不直接写死全局单例，全部副作用通过构造参数注入默认值：
- `URLSessionConfiguration`：生产为 `.ephemeral`；单测注入 `protocolClasses = [MockURLProtocol.self]`（使用按 `requestID` / `X-Mock-Suite` 路由的线程安全 handler 映射表，支持 Swift Testing 并行测试互不串扰）。
- `SecretStore`：生产为 `KeychainSecretStore`；单测与无签名环境为 `actor InMemorySecretStore`。
- `ClockProvider`：`now: Date` + `sleep(for: Duration)` 抽象，支持确定性验证 SSE `55s` watchdog、`5s` 断连延迟、指数退避区间、图片缓存 `max-age` 过期与 `200 ms` 进度合并，无需真实 `sleep`。
- `PlayerSlotManaging`：将 `AVPlayer` 封装在薄适配器 `AVPlayerSlot` 后，单测注入 `FakePlayerSlot` 断言槽位总数 `≤ 3`、晋升/降级复用次数、缓冲时长与 `reset()` 调用。
- `FileManager` 根目录：`AppPaths(applicationSupport:caches:temporary:)` 在单测中指向隔离临时目录并于结束时清理。

### 8.2 `DyVaultCoreTests` 单元测试矩阵

| # | 测试套件 | 覆盖重点 | 核心断言 |
|---|---|---|---|
| 1 | `CanonicalOriginAndURLTests` | URL 规范化、IDNA、IPv6 RFC 5952、`root_path`、ATS/公网门禁 | 省略 `80`/`443`；保留非默认端口；剥离子路径 `/dy-vault` 不进入 `Origin`；拒绝 `%` zone ID、userinfo、尾冒号、端口 `0`、反斜杠；公网 `http://` 默认被拒且 `allowInsecurePublicHTTP = true` 时放行 |
| 2 | `TriModeAuthAndCSRFTests` | `local`、`sessionCookie`、`apiKey` 三模式请求头与能力位 | `local` 普通 `POST` 与 `/imports/*` 写操作均带唯一 `Origin` 且无 `Cookie`/`Authorization`；`/auth/login` 与 `/auth/logout` 无条件带唯一 `Origin`；`sessionCookie` 捕获 `Set-Cookie` 并跨请求持久化；`http://` 收到 `Secure` Cookie 抛 `.secureCookieOverInsecureHTTP` 且不落盘；`apiKey` 校验 `dyv_` 前缀、绝不附 `Cookie`、`canManageNotificationChannels == false`、`canManageApiKeys == false`、`canViewApiKeys == true` |
| 3 | `MultiServerIsolationTests` | 同主机不同端口（`:8080` vs `:8081`）与多服生命周期 | 两服各自 `SessionCookieJar` 互不串话；切 `session` → `apiKey` 先注销并删 `session` 键；修改 `baseURL` 变更 `CanonicalOrigin` 时清空 `api-key` 与磁盘缓存；删服清空两个 Keychain 键及缓存目录 |
| 4 | `RedirectAndUnauthorizedTests` | `RedirectGuardDelegate` 与 `authEpoch` 401 去重 | `302` 同源/跨源/跨端口均不跟随且不泄漏 `Cookie`/`Authorization`；5 个并发请求同世代返回 `401` 仅触发 1 次登出事件；旧世代晚到 `401` 不影响重登录后的新世代；`/auth/login` 与 `/auth/me` 的 `401` 不广播过期；`/auth/login` `429` 准确解析 `Retry-After` |
| 5 | `RedactorTests` | 凭据脱敏规则对齐 `backend/app/security/redaction.py` | 遮罩 `Bearer`、`dyv_*`、`dy_vault_session`、抖音 Cookie 关键字段、Header 行、JSON 键值、percent-encoded query 参数、Telegram `/bot...`、飞书 hook URL、Bark device key URL |
| 6 | `ContractAndCodingTests` | DTO、64 位整数、`PatchField`、`JSONValue`、错误信封 | `RecordID` 与 Telegram `message_thread_id = 9_007_199_254_740_993` / `Int64.max` 无损编解码；`PatchField` 区分省略/`null`/值；`RuntimeSettingsPatch` 仅发变更键且拒绝 `NaN`/`Infinity`；`NotificationChannelPatch` 校验 `_CLEARABLE` 互斥；`IngestView` 兼容 `200` 与 `202`；`APIErrorEnvelope` 解码混合 `String`/`Int` `loc`；微秒与整秒 ISO-8601 双模解析 |
| 7 | `QueryValidationTests` | `WorksQuery`、`JobInput`、账号与凭据边界 | 类型层互斥 `page` ⊥ `cursor`；`local_import` ⊥ `account_id`；`source_order` XOR 约束及**含已归档账号 `count > 1` 必传 `account_id`**；`q` 超 12 词拒绝；`JobInput` `single_collection` 与 `retry_downloads` 约束；`GET /downloads` 编码重复 `status` 参数；`CredentialsInput` 超 512 KiB 拦截 |
| 8 | `MultipartFileBuilderTests` | 离线导入分片、路径预检与流式 body 生成 | `>100` 文件与 `>256 MiB` 自动切片；过滤 `.DS_Store` / `._*` 等忽略项；拒绝 `..`、`\`、Windows 盘符、`>16` 层、`>255 B` 段名、控制字符与重复路径；**单文件 `[合集]/a.mp4` 的 `relative_paths` 编码为 `["[合集]/a.mp4"]`**；临时 multipart 文件可正确解析且清理无遗留 |
| 9 | `SSEParserAndClientTests` | 字节级分帧、10 事件解码、退避/503/resync 与节流 | 多字节中文跨 chunk 不断码；`\r\n\r\n` / `\n\n` / `\r\r` 精确切帧（不吞空行）；多行 `data:` 拼接；单空格裁切；BOM 剥离；超 2 MiB 单帧熔断；`: ping` 重置 watchdog；`Last-Event-ID` 续传与重复帧去重；10 类事件全覆盖（含 `import.progress` 双形态、`work.archived` 可选 `batch_id`）；`401` 停连；`503` 进 `.fallbackPolling`；退避落在 `[0.8, 1.2] × min(30, 2^n)`；`ProgressBatcher` 合并高频进度并在 `download.updated` 时同步移除 |
| 10 | `MediaStrategyTests` | URL 白名单、编码预检、实况配对与静音互斥 | 拒绝绝对 URL 与穿越路径；识别 `bytevc2`/`vvc`/`h266`/`vvc1`/`vvi1` 及手动豁免；`Content-Disposition` 清洗含 `../` 与回退命名；`live_album` 按 `sort_order` 配对（重复取最低 `id`）；穷举 `AlbumAudioCoordinator` 全状态转移断言 `!(bgmAudible && liveAudible)` 恒成立 |
| 11 | `AuthenticatedImageCacheTests` | 复合键隔离、`ETag` 验证、合并与 LRU | 同 `asset_id` 不同 `serverId` 互不命中；`max-age` 内零网络请求；过期带 `If-None-Match`，`304` 保文件续期、`200` 原子替换；`401` 不返回旧私有字节；并发请求仅发 1 次 HTTP，部分取消不中断其余 waiter；超水位 LRU 裁剪至 80% |
| 12 | `ImmersiveFeedEngineTests` | 游标续拉、滑窗预取、3 槽位轮转与回收 | `FeedSeed` 无 `page`/`cursor` 冲突；`remaining <= 5` 单飞拉取并去重；`[current-2, current+3]` 优先级预取与出窗取消；滑移 20 条全程活跃 `FakePlayerSlot ≤ 3` 且旧 `.next` 零重建晋升 `.current`；VVC 与 `metadata_only` 不占用 `AVPlayerItem`；内存警告清 `.prev`/`.next`；`teardown()` 释放全部槽位与 `bgmPlayer` |

### 8.3 构建与验证命令

以下命令供实现与测试子代理在仓库根目录执行（与后端 `uv`/`pytest` 及前端 `npm` 检查完全独立）：

1. **生成 Xcode 工程**：
   ```sh
   cd apple && xcodegen generate --spec project.yml
   ```
2. **运行核心包单元测试（Swift 6，无需真机签名）**：
   ```sh
   swift test --package-path apple/Packages/DyVaultCore
   ```
3. **验证 iOS Simulator 编译（iOS 26.0+ deployment target，免签名）**：
   ```sh
   xcodebuild build -project apple/DyVault.xcodeproj -scheme DyVault -destination "generic/platform=iOS Simulator" CODE_SIGNING_ALLOWED=NO
   ```
4. **验证 macOS 编译（macOS 26.0+ deployment target，免签名）**：
   ```sh
   xcodebuild build -project apple/DyVault.xcodeproj -scheme DyVault -destination "generic/platform=macOS" CODE_SIGNING_ALLOWED=NO
   ```
5. **可选：在可用 iOS Simulator 上运行测试（先列出本机已安装设备，勿硬编码不存在的机型）**：
   ```sh
   xcrun simctl list devices available
   xcodebuild test -project apple/DyVault.xcodeproj -scheme DyVaultCore -destination "platform=iOS Simulator,id=<SIMULATOR_UDID>"
   ```
6. **签名真机/本机冒烟清单（需配置个人 `apple/Config/Local.xcconfig`）**：
   - 验证 macOS Data Protection Keychain 读写与重编译后无 legacy keychain 重复弹窗。
   - 分别针对 `local`、`password + session`、`password + bearer` 三种运行模式联调真实 Docker `dy-vault` 实例：确认 `local` 导入成功、`password + session` 推送通道/API Key CRUD 正常、`password + bearer` 写入口正确降级只读、`http://` + `DY_VAULT_COOKIE_SECURE=true` 给出准确诊断。
   - 验证局域网 IP / `.local` 下 iOS 本地网络权限弹窗、`AVURLAsset` `Range` 拖动播放、`bytevc2` 原文件下载与系统分享、`live_album` 与 BGM 静音互斥、SSE 断网/重启恢复、以及沉浸式刷库连续滑动 50 条的内存稳定性（Instruments Allocations / Leaks）。

### 8.4 推荐实施分期（供任务拆解参考）

- **Phase A（工程骨架 + `DyVaultCore` 基础层）**：`apple/project.yml`、`Package.swift`、Entitlements/Info、`Models`、`Storage`、`Auth`、`Networking`、`Redactor` 及对应单测（套件 1–8）。
- **Phase B（SSE + 媒体核心 + 沉浸式引擎）**：`SSEParser`/`SSEClient`/`ProgressBatcher`/`InvalidationBus`、`MediaAssetFactory`/`CodecPreflight`/`LiveAlbumPairing`/`AlbumAudioCoordinator`/`AuthenticatedImageCache`/`MediaDownloadService`、`ImmersiveFeedEngine` 及单测（套件 9–12）。
- **Phase C（Liquid Glass App 壳 + 核心浏览模块）**：服务器管理与三模式登录门禁、多端 `AppShellView`、Dashboard、Library、Unavailable、Collections、WorkDetail、单链归档与 `ImmersiveFeed`。
- **Phase D（运维与管理模块 + 联调验收）**：Imports（上传分片 + 目录扫描 + 预检修正 + 提交）、Jobs/Downloads/Events、Settings（账号/Cookie/运行时参数/通知通道/API Key/缓存清理），完成 UI 走查、全量构建与安全审查。
