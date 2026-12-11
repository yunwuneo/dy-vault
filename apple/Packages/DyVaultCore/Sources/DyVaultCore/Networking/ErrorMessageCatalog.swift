import Foundation

public enum ErrorMessageCatalog {
    // Keep the user-facing API messages aligned with the web client.
    private static let messages: [String: String] = [
        "ACCOUNT_ARCHIVED": "账号已归档 · 只读。请在账号设置中恢复账号后重试。",
        "ACCOUNT_ERROR": "账号状态异常，请探测登录态或重新导入 Cookie。",
        "ACCOUNT_HAS_DATA": "账号仍有关联记录，无法彻底删除。",
        "ACCOUNT_PAUSED": "账号已手动暂停，请先验证并恢复。",
        "ACCOUNT_SESSION_EXPIRED": "抖音登录态已过期，请更新 Cookie 后重试。",
        "ACCOUNT_UNCONFIGURED": "请先导入抖音账号 Cookie。",
        "ACCOUNT_VERIFICATION_REQUIRED": "同步已暂停。请在抖音官方页面完成人工验证，再回到账号设置恢复。",
        "ALREADY_ARCHIVED": "同一作品已归档。",
        "ANOMALOUS_EMPTY_DEEP_SYNC": "检测到异常空列表，本次跳过该维度的失效对账。",
        "ARCHIVE_FILE_CONFLICT": "已有归档文件的内容与来源文件不同。",
        "ASSET_DOWNLOADING": "已有资产正在下载。",
        "ASSET_NOT_READY": "媒体尚未归档完成。",
        "AUTH_RATE_LIMITED": "登录尝试过于频繁，请稍后再试。",
        "BATCH_INDEX_LIMIT": "批量元数据索引超过识别上限。",
        "CHANNEL_CONFIG_CORRUPT": "无法读取已保存的推送配置。请编辑通道，重新填写必填地址和密钥等信息，再保存以覆盖修复。",
        "CONFLICTING_AWEME_IDS": "来源包含多个互相冲突的作品 ID。",
        "CONFLICT_ACCOUNT_DUPLICATE": "该账号已存在，请刷新账号设置或核对 sec_uid。",
        "CONFLICT_JOB_RUNNING": "已有列表同步排队或运行，请等待该任务结束。",
        "COVER_GENERATION_FAILED": "无法生成封面。",
        "CROSS_DEVICE_SKIPPED": "已跳过位于其他文件系统的来源。",
        "CURSOR_LOOP_DETECTED": "分页游标重复或达到安全上限，任务已终止并跳过对账。",
        "DIRECTORY_IMPORT_DISABLED": "服务器导入目录未启用，请检查只读挂载或改用上传。",
        "DIRECTORY_UNAVAILABLE": "无法读取该目录，请检查挂载、权限和相对路径。",
        "DISK_SPACE_LOW": "磁盘可用空间低于预留阈值，请检查存储设置。",
        "DUPLICATE_AWEME_ID_IN_BATCH": "批次内有多个候选使用同一个作品 ID。",
        "DUPLICATE_IN_BATCH": "批次内已有相同作品。",
        "DUPLICATE_LIVE_VIDEO": "检测到重复的实况片段。",
        "DUPLICATE_RELATIVE_PATH": "已有文件使用相同的相对路径。",
        "FORBIDDEN": "当前连接没有权限执行此操作。",
        "HARDLINK_SKIPPED": "已跳过有多个硬链接的文件。",
        "IMPORT_BATCH_STATE": "批次状态已变化，请刷新后重试。",
        "IMPORT_CANCELED": "批次已取消。",
        "IMPORT_COMMIT_BUSY": "已有导入正在执行，请等待其结束。",
        "IMPORT_COMMIT_FAILED": "导入未能完成，请查看批次明细。",
        "IMPORT_EMPTY_UPLOAD": "请先上传至少一个文件。",
        "IMPORT_EXPIRED": "批次已过期，请重新选择来源。",
        "IMPORT_FAILED": "批次未能完成，请查看导入记录。",
        "IMPORT_INTERRUPTED": "服务重启中断了该批次。",
        "IMPORT_ITEMS_FAILED": "有候选作品导入失败，请查看结果明细。",
        "IMPORT_ITEM_FAILED": "此候选作品未能完成导入。",
        "IMPORT_ITEM_NOT_SELECTABLE": "请先处理此候选项的异常。",
        "IMPORT_MATCH_CHANGED": "作品的匹配情况已变化，请重新预检。",
        "IMPORT_NO_SELECTION": "请至少勾选一个候选作品。",
        "IMPORT_SCAN_BUSY": "已有扫描正在进行，请等待其结束。",
        "IMPORT_SCAN_FAILED": "扫描失败，请检查来源后重试。",
        "IMPORT_UPLOAD_BUSY": "同时暂存的上传批次已达上限。",
        "IMPORT_UPLOAD_LIMIT": "文件数、文件体积或暂存空间已达到上传上限。",
        "INVALID_IMPORT_OVERRIDE": "修正值无效，请检查作品 ID、时间和话题格式。",
        "INVALID_MULTIPART": "上传请求无效，请检查文件名和目录路径后重试。",
        "INVALID_SIDECAR": "无法读取配对的元数据文件。",
        "INVALID_SOURCE_PATH": "请输入导入根目录下的相对路径。",
        "INVALID_URL": "未识别到有效的抖音作品链接。请粘贴完整分享口令或作品链接。",
        "LOCAL_ID_CONTENT_MISMATCH": "本地生成的 ID 与已有作品的媒体内容不一致。",
        "MATCHED_BY_CONTENT_SHA256": "按媒体内容匹配到已有作品。",
        "MAX_DEPTH": "扫描目录层级已达到上限。",
        "MAX_ENTRIES": "扫描条目数已达到上限。",
        "MAX_FILES": "扫描文件数已达到上限。",
        "MEDIA_PROBE_FAILED": "无法读取媒体技术参数。",
        "MISSING_ARCHIVE_DATA": "已有作品含可补全的资产或字段。",
        "MULTIPLE_AUDIO_BGM": "识别到多个候选背景音乐文件。",
        "MULTIPLE_AUTHOR_AVATAR": "识别到多个候选作者头像。",
        "MULTIPLE_COVER_ORIGIN": "识别到多个候选原始封面。",
        "MULTIPLE_COVER_THUMB": "识别到多个候选列表缩略图。",
        "MULTIPLE_PRIMARY_VIDEOS": "识别到多个候选主视频。",
        "MULTIPLE_VIDEO_PRIMARY": "识别到多个候选主视频。",
        "NFO_XML_LIMIT": "NFO 文件超过解析深度或节点数限制。",
        "NON_DOUYIN_EXTRACTOR": "此 yt-dlp 元数据来自其他平台。",
        "NOTIFICATION_CHANNEL_LIMIT_REACHED": "推送通道数量已达上限，请删除一个通道后再添加。",
        "NOTIFICATION_CONFIG_ERROR": "推送通道配置无效，请检查地址、密钥和其他必填项。",
        "NOTIFICATION_CONNECT_ERROR": "无法连接推送服务，请检查服务地址与网络连接。",
        "NOTIFICATION_HTTP_ERROR": "推送服务返回 HTTP 错误，请检查服务地址和通道配置。",
        "NOTIFICATION_PROVIDER_ERROR": "推送服务拒绝了消息，请检查通道凭据和目标权限。",
        "NOTIFICATION_REDIRECT_BLOCKED": "推送服务返回了重定向，请填写最终的 HTTPS 地址。",
        "NOTIFICATION_SSRF_BLOCKED": "推送地址被服务端的出站安全策略拦截，请检查通道的公网 HTTPS 地址。",
        "NOTIFICATION_TEST_RATE_LIMITED": "测试过于频繁，请等待至少 5 秒后再试。",
        "NOTIFICATION_TIMEOUT": "推送请求超时，请稍后重试。",
        "NOTIFICATION_TLS_ERROR": "无法建立安全连接，请检查推送服务的 HTTPS 证书。",
        "NOT_FOUND": "服务器找不到所请求的记录。",
        "NO_MEDIA_FILES": "仅识别到元数据。",
        "NO_PRIMARY_MEDIA": "未找到可用的主媒体。",
        "RANGE_NOT_SATISFIABLE": "无法读取所请求的媒体范围。",
        "SCAN_TIMEOUT": "扫描已达到时间上限。",
        "SIDECAR_TOO_LARGE": "元数据文件超过大小限制。",
        "SOURCE_FILE_CHANGED": "来源文件在预检后发生变化，请重新识别。",
        "SPECIAL_FILE_SKIPPED": "已跳过非常规文件。",
        "SSE_UNAVAILABLE": "实时连接暂不可用，正在定期刷新。",
        "SSRF_BLOCKED": "链接或跳转目标超出了服务端允许的抖音公网域名范围。",
        "STARTUP_RECOVERY": "上次服务退出时任务尚未完成，重启后已标记为失败。",
        "THUMBNAIL_GENERATION_FAILED": "无法生成列表缩略图。",
        "UNAUTHORIZED": "请重新连接服务器并验证身份。",
        "UNPAIRED_LIVE_VIDEO": "实况片段无法配对到图片。",
        "UNREADABLE_SOURCE_SKIPPED": "已跳过无读取权限的目录或文件。容器以非 root 用户运行，请检查宿主机文件权限以及容器的 PUID/PGID 设置。",
        "UNSAFE_NFO_XML": "NFO 文件包含不支持的实体或 DTD 声明。",
        "UNSUPPORTED_MEDIA_FORMAT": "文件的媒体格式不受支持。",
        "UNSUPPORTED_OPERATION": "本地作品无法从抖音刷新。",
        "UNSUPPORTED_TEXT_ENCODING": "元数据文件的文本编码不受支持。",
        "UPSTREAM_RATE_LIMITED": "抖音接口当前限制请求频率，请稍后重试。",
        "USER_CANCELED": "任务已按请求取消。",
        "VALIDATION_ERROR": "请求内容无效，请检查填写的字段。",
        "WORK_TYPE_MISMATCH": "识别出的作品类型与已有归档不同。",
    ]

    public static func message(for code: String, fallback: String) -> String {
        messages[code] ?? Redactor.redact(fallback)
    }
}

extension DyVaultError: LocalizedError {
    public var errorDescription: String? {
        switch self {
        case .api(_, "FORBIDDEN", "Request must come from the same origin", _, _):
            "服务器拒绝同源校验。请检查反向代理的 Host、转发协议和 DY_VAULT_TRUSTED_PROXIES 配置。"
        case .api(_, let code, let message, _, _):
            ErrorMessageCatalog.message(for: code, fallback: message)
        case .invalidServerURL: "服务器地址无效。"
        case .insecurePublicHTTPBlocked: "公网服务器地址需要使用 HTTPS，或在服务器设置中明确允许明文 HTTP。"
        case .invalidAPIKeyFormat: "API Key 格式无效。"
        case .missingSavedCredential: "此服务器的登录凭据缺失或已过期，请重新连接。"
        case .missingSessionCookie: "服务器没有下发有效的会话 Cookie。"
        case .secureCookieOverInsecureHTTP: "服务器下发了仅限 HTTPS 的 Secure Cookie。请改用 HTTPS 或检查服务端 Cookie 安全配置。"
        case .unexpectedRedirect: "服务器返回了非预期的重定向。"
        case .invalidMediaPath: "服务器返回了无效的媒体路径。"
        case .transport(.appTransportSecurityRequiresSecureConnection, _): "系统阻止了此明文 HTTP 连接。请使用服务器的 HTTPS 地址。"
        case .transport(_, let text), .decoding(let text), .clientValidation(let text): Redactor.redact(text)
        case .cancelled: "操作已取消。"
        }
    }
}
