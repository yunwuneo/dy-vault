import Foundation
@testable import DyVaultCore

func encodedObject<T: Encodable>(_ value: T) throws -> [String: JSONValue] {
    try APICoding.decoder().decode([String: JSONValue].self, from: APICoding.encoder().encode(value))
}

func roundTrip<T: Codable>(_ type: T.Type, _ value: T) throws -> T {
    try APICoding.decoder().decode(type, from: APICoding.encoder().encode(value))
}

func creatorJSON(kind: String = "online", state: String = "active", upstream: String = "unknown") -> String {
    """
    {"id":9007199254740993,"account_id":2,"account_label":"Personal","platform":"douyin","kind":"\(kind)",
     "sec_uid":"fixture_creator","uid":"42","unique_id":"fixture","nickname":"Example","origin":"manual_url",
     "state":"\(state)","upstream_status":"\(upstream)","sync_enabled":true,"is_private":false,
     "cover_thumb_urls":["/api/v1/media/11"],"total_works":4,"archived_works":3,"remote_works":3,"local_works":1,
     "unavailable_works":1,"backfill_completed":false,"created_at":"\(testTime)","updated_at":"\(testTime)"}
    """
}

let creatorProfileFields = """
"sec_uid":"fixture_creator","uid":"42","unique_id":"fixture","nickname":"Example","signature":"Example profile",
"avatar_preview_url":"https://example.douyinpic.com/avatar","aweme_count":4,"follower_count":99,
"is_private":false,"is_banned":false
"""

func progressJSONForStorage(id: RecordID = 3, bytes: Int64 = 100, skipped: Int64 = 0,
                            total: Int64 = 1000, cancel: Bool = false) -> String {
    """
    {"id":\(id),"current_stage":"copying","cancel_requested":\(cancel),"files_total":10,"files_copied":1,
     "files_skipped":0,"files_failed":0,"bytes_total":\(total),"bytes_copied":\(bytes),"bytes_skipped":\(skipped),
     "bytes_verified":5,"works_processed":1,"works_copied":1,"works_skipped":0,"works_failed":0}
    """
}

func migrationJSON(status: String = "running", stage: String? = "copying", cleanup: String = "not_requested",
                   bytes: Int64 = 200, total: Int64 = 1000, cancel: Bool = false, details: Bool = false,
                   startedAt: String = testTime, switchedAt: String? = nil, updatedAt: String = testTime,
                   cleanupStartedAt: String? = nil) -> String {
    func optional(_ value: String?) -> String { value.map { "\"\($0)\"" } ?? "null" }
    return """
    {"id":3,"mode":"migrate","status":"\(status)","source_policy":"keep_source","conflict_policy":"abort",
     "verify_readback":true,"allow_missing_source_files":false,"current_stage":\(optional(stage)),
     "cancel_requested":\(cancel),"works_total":10,"works_processed":2,"works_copied":2,"works_skipped":0,
     "works_failed":0,"orphan_works_count":0,"files_total":10,"files_copied":2,"files_skipped":0,"files_failed":0,
     "bytes_total":\(total),"bytes_copied":\(bytes),"bytes_skipped":0,"bytes_verified":100,"failures_truncated":false,
     "started_at":"\(startedAt)","created_at":"\(testTime)","updated_at":"\(updatedAt)",
     "switched_at":\(optional(switchedAt)),"cleanup_started_at":\(optional(cleanupStartedAt)),
     "cleanup_status":"\(cleanup)","cleanup_files_deleted":0,"cleanup_files_skipped":0,"cleanup_files_failed":0,
     "cleanup_bytes_freed":0,"can_cleanup_source":false\(details ? """
     ,"source_path":"/library","target_path":"/mnt/snapshot","failures":[{"code":"COPY_FAILED","rel":"video.mp4","message":"Copy failed"}],
      "cleanup_failures":[],"manifest_rel_name":"migration.json","manifest_sha256":"fixture"
     """ : "")}
    """
}

func storageStatusJSON(health: String = "online", active: String = "null") -> String {
    """
    {"source":"database","health":"\(health)","checked_at":"\(testTime)","configured":true,
     "configured_path":"/mnt/snapshot","default_path":"/library",
     "library":{"root":"/mnt/snapshot","available":true,"writable":true},"data":{},"library_disk":{"free_bytes":1000},
     "works_count":2,"media_files_count":3,"media_total_bytes":4,"service_uid":1000,"service_gid":1000,
     "blockers":{"active_sync_jobs":1,"active_download_tasks":0,"active_import_batches":0,"staged_upload_batches":[5]},
     "active_migration":\(active)}
    """
}

func statsJSON(extra: String = "") -> String {
    """
    {"pending_retry_downloads":0,"total_works":10,"archived_works":8,"pending_or_failed_works":2,
     "unavailable_works":1,"by_work_type":{"video":10},"by_archive_status":{"archived":8},
     "total_collections":1,"total_size_bytes":1000,"data_free_bytes":2000,"library_free_bytes":3000,
     "unacknowledged_events":0\(extra)}
    """
}

func importBatchJSON(extra: String = "") -> String {
    """
    {"id":5,"mode":"upload","status":"preview_ready","recursive":true,"uploaded_files":1,"uploaded_bytes":100,
     "scanned_entries":1,"scanned_files":1,"ignored_files":0,"preview_truncated":false,"items_total":1,"items_new":1,
     "items_merge":0,"items_duplicate":0,"items_conflict":0,"items_error":0,"items_selected":1,"items_processed":0,
     "items_imported":0,"items_merged":0,"items_skipped":0,"items_failed":0,"bytes_total":100,"bytes_copied":0,
     "warnings":[],"created_at":"\(testTime)","updated_at":"\(testTime)"\(extra)}
    """
}

let importDiffFields = """
"missing_assets":[],"existing_assets":[],"missing_fields":[],"will_write_raw_initial":false,
"will_write_raw_latest":false,"will_write_import_source":true
"""

func importItemJSON(extra: String = "", diffExtra: String = "") -> String {
    """
    {"id":4,"batch_id":5,"group_key":"works/item","is_local_id":true,"detected_format":"pure_media",
     "confidence":0.5,"work_type":"video","match_status":"new","selected":true,"commit_status":"pending",
     "display_title":"Example","author_nickname":"Example","total_source_bytes":100,"parsed_metadata":{},
     "metadata_only":false,"files":[],"diff":{\(importDiffFields)\(diffExtra)},"warnings":[],
     "created_at":"\(testTime)","updated_at":"\(testTime)"\(extra)}
    """
}

let creatorJobJSON = """
{"id":3,"account_id":2,"account_label":"Personal","scope":"single_creator","target_ref":"3",
 "target_creator_nickname":"Example","mode":"incremental","trigger":"manual","status":"queued",
 "pages_fetched":0,"works_seen":0,"works_created":0,"works_updated":0,"works_disappeared":0,
 "assets_downloaded":0,"assets_failed":0,"created_at":"\(testTime)"}
"""
