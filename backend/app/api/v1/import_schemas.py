from typing import Annotated, Any, Literal

from pydantic import BaseModel, Field, model_validator

from app.api.v1.schemas import AssetRole, CreatorState, InputModel, RecordId, WorkType

type ImportMode = Literal["upload", "directory"]
type ImportStatus = Literal[
    "uploading",
    "scanning",
    "preview_ready",
    "queued",
    "running",
    "succeeded",
    "partial_succeeded",
    "failed",
    "canceled",
    "expired",
]
type ImportFormat = Literal[
    "dy_vault",
    "douyin_raw",
    "ytdlp_info",
    "flat_json",
    "nfo_xml",
    "sidecar_txt",
    "pure_media",
    "unknown",
]
type ImportMatch = Literal["new", "merge_missing", "duplicate_skip", "conflict", "error"]
type ImportMatchFilter = ImportMatch | Literal["importable", "issue"]
type ImportCommitStatus = Literal[
    "pending", "running", "imported", "merged", "skipped", "failed", "canceled"
]

type ImportSubpath = Annotated[str, Field(max_length=1024)]
type ImportSearch = Annotated[str, Field(max_length=256)]
type ImportTargetMode = Literal["library", "creator"]
type ImportCreatorStrategy = Literal["auto_dir", "single_creator"]
type ImportCreatorAction = Literal["match_existing", "create_local", "unassigned"]
type ImportCreatorSource = Literal[
    "sidecar_sec_uid", "sidecar_nickname", "dir_sec_uid", "dir_name", "unassigned"
]
type ImportCreatorName = Annotated[str, Field(min_length=1, max_length=256)]
type ImportCreatorGroupKey = Annotated[str, Field(min_length=1, max_length=8192)]


class ImportConfigView(BaseModel):
    directory_scan_enabled: bool
    scan_root_display: Literal["/import"] | None
    max_upload_file_mb: int
    max_upload_batch_mb: int
    max_upload_files: int
    max_upload_chunk_files: int
    scan_max_files: int
    preview_ttl_hours: int
    supported_extensions: list[str]


class ImportDirectoryEntry(BaseModel):
    name: str
    subpath: str
    direct_file_count: int
    direct_subdir_count: int


class ImportDirectoriesView(BaseModel):
    subpath: str
    parent_subpath: str | None
    entries: list[ImportDirectoryEntry]
    direct_file_count: int


class ImportCreatorOptions(InputModel):
    target_mode: ImportTargetMode = "library"
    target_account_id: RecordId | None = None
    creator_strategy: ImportCreatorStrategy | None = None
    default_creator_id: RecordId | None = None
    default_creator_name: ImportCreatorName | None = None
    strip_upload_root: bool | None = None


class ImportUploadInput(ImportCreatorOptions):
    note: Annotated[str, Field(max_length=1024)] | None = None


class ImportScanInput(ImportUploadInput):
    subpath: ImportSubpath = ""
    recursive: bool = True


class ImportUploadFilesView(BaseModel):
    batch_id: int
    accepted_count: int
    uploaded_files: int
    uploaded_bytes: int


class ImportCommittedCreatorView(BaseModel):
    id: int
    nickname: str
    is_local: bool
    kind: Literal["online", "local"]
    state: CreatorState
    works_attached: int


class ImportBatchView(BaseModel):
    id: int
    mode: ImportMode
    status: ImportStatus
    source_subpath: str | None
    recursive: bool
    note: str | None
    uploaded_files: int
    uploaded_bytes: int
    scanned_entries: int
    scanned_files: int
    ignored_files: int
    preview_truncated: bool
    truncation_reason: str | None
    items_total: int
    items_new: int
    items_merge: int
    items_duplicate: int
    items_conflict: int
    items_error: int
    items_selected: int
    items_processed: int
    items_imported: int
    items_merged: int
    items_skipped: int
    items_failed: int
    bytes_total: int
    bytes_copied: int
    current_stage: str | None
    current_label: str | None
    error_code: str | None
    error_message: str | None
    warnings: list[str]
    expires_at: str | None
    started_at: str | None
    finished_at: str | None
    created_at: str
    updated_at: str
    target_mode: ImportTargetMode = "library"
    target_account_id: int | None = None
    target_account_label: str | None = None
    creator_strategy: ImportCreatorStrategy | None = None
    default_creator_id: int | None = None
    default_creator_name: str | None = None
    strip_upload_root: bool | None = None
    items_unassigned_creator: int = 0
    creator_groups_count: int = 0
    committed_creators: list[ImportCommittedCreatorView] = Field(default_factory=list)


class ImportCreatorGroupView(BaseModel):
    creator_group_key: str
    creator_action: ImportCreatorAction
    target_creator_id: int | None = None
    target_creator_name: str | None = None
    target_creator_nickname: str | None = None
    target_creator_state: CreatorState | None = None
    target_creator_is_local: bool | None = None
    items_total: int
    items_new: int
    items_merge: int
    items_duplicate: int
    items_conflict: int
    items_error: int
    items_selected: int
    items_selected_importable: int
    items_attachable_duplicate: int
    detected_sec_uids: list[str] = Field(default_factory=list)


class ImportAssetKey(BaseModel):
    role: AssetRole
    sort_order: int


class ImportFileView(BaseModel):
    rel_path: str
    role: AssetRole | None
    sort_order: int
    extension: str | None
    mime_type: str | None
    file_size_bytes: int


class ImportDiffView(BaseModel):
    existing_work_id: int | None = None
    existing_aweme_id: str | None = None
    missing_assets: list[ImportAssetKey] = Field(default_factory=list)
    existing_assets: list[ImportAssetKey] = Field(default_factory=list)
    missing_fields: list[str] = Field(default_factory=list)
    will_write_raw_initial: bool = False
    will_write_raw_latest: bool = False
    will_write_import_source: bool = False
    will_attach_creator: bool = False


class ImportItemView(BaseModel):
    id: int
    batch_id: int
    group_key: str
    detected_aweme_id: str | None
    effective_aweme_id: str | None
    id_source: str | None
    is_local_id: bool
    detected_format: ImportFormat
    confidence: float
    work_type: WorkType
    match_status: ImportMatch
    match_reason: str | None
    matched_work_id: int | None
    selected: bool
    commit_status: ImportCommitStatus
    committed_work_id: int | None
    display_title: str
    author_nickname: str
    published_at: str | None
    total_source_bytes: int
    primary_sha256: str | None
    parsed_metadata: dict[str, Any]
    metadata_only: bool
    overrides: dict[str, Any] | None
    files: list[ImportFileView]
    diff: ImportDiffView
    warnings: list[str]
    error_code: str | None
    error_message: str | None
    created_at: str
    updated_at: str
    detected_creator_source: ImportCreatorSource | None = None
    detected_creator_sec_uid: str | None = None
    detected_creator_name: str | None = None
    creator_group_key: str | None = None
    creator_action: ImportCreatorAction | None = None
    target_creator_id: int | None = None
    target_creator_name: str | None = None
    target_creator_nickname: str | None = None
    has_creator_override: bool = False


class ImportItemOverrides(InputModel):
    aweme_id: Annotated[str, Field(min_length=1, max_length=32)] | None = None
    title: Annotated[str, Field(max_length=4096)] | None = None
    display_title: Annotated[str, Field(max_length=4096)] | None = None
    desc_text: Annotated[str, Field(max_length=4096)] | None = None
    author_nickname: Annotated[str, Field(max_length=256)] | None = None
    published_at: Annotated[str, Field(max_length=64)] | None = None
    share_url: Annotated[str, Field(max_length=2048)] | None = None
    hashtags: (
        Annotated[list[Annotated[str, Field(max_length=128)]], Field(max_length=128)] | None
    ) = None
    work_type: WorkType | None = None


class ImportCreatorOverride(InputModel):
    creator_id: RecordId | None = None
    create_name: ImportCreatorName | None = None
    unassigned: Literal[True] | None = None
    reset: Literal[True] | None = None

    @model_validator(mode="after")
    def validate_choice(self):
        if len(self.model_dump(exclude_none=True)) != 1:
            raise ValueError("Choose exactly one creator action")
        return self


class ImportCreatorConfigPatch(InputModel):
    creator_strategy: ImportCreatorStrategy | None = None
    default_creator_id: RecordId | None = None
    default_creator_name: ImportCreatorName | None = None
    strip_upload_root: bool | None = None
    clear_item_overrides: bool = False


class ImportCreatorRemap(InputModel):
    source_group_key: ImportCreatorGroupKey | None = None
    item_ids: Annotated[list[RecordId], Field(min_length=1, max_length=500)] | None = None
    target_creator_id: RecordId | None = None
    create_name: ImportCreatorName | None = None
    unassigned: Literal[True] | None = None
    reset: Literal[True] | None = None
    auto_select: bool = False

    @model_validator(mode="after")
    def validate_choices(self):
        if (self.source_group_key is None) == (self.item_ids is None):
            raise ValueError("Choose one selector for the source items")
        ImportCreatorOverride(
            creator_id=self.target_creator_id,
            create_name=self.create_name,
            unassigned=self.unassigned,
            reset=self.reset,
        )
        return self


class ImportItemPatch(InputModel):
    selected: bool | None = None
    overrides: ImportItemOverrides | None = None
    reset_overrides: bool = False
    creator_override: ImportCreatorOverride | None = None


class ImportBulkSelect(InputModel):
    action: Literal["select_all", "deselect_all", "select_new", "select_importable"]
    match_status: ImportMatchFilter | None = None
    detected_format: ImportFormat | None = None
    q: ImportSearch | None = None
    item_ids: Annotated[list[RecordId], Field(max_length=500)] | None = None
    creator_group_key: ImportCreatorGroupKey | None = None


class ImportBulkSelectView(BaseModel):
    items_selected: int
    batch: ImportBatchView


class ImportCommitInput(InputModel):
    attach_relation_on_duplicate: bool = False
    attach_creator_on_duplicate: bool | None = None
