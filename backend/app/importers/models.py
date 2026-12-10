from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import PurePosixPath
from typing import Any


class SourceError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class SourceFile:
    rel_path: str
    device: int
    inode: int
    size: int
    mtime_ns: int
    ctime_ns: int | None = None
    blob_name: str | None = None

    @property
    def path(self) -> PurePosixPath:
        return PurePosixPath(self.rel_path)

    @property
    def identity(self) -> tuple[int, int, int, int]:
        return self.device, self.inode, self.size, self.mtime_ns


@dataclass
class ScanResult:
    files: list[SourceFile] = field(default_factory=list)
    entries: int = 0
    scanned_files: int = 0
    ignored: int = 0
    truncation_reason: str | None = None
    warnings: set[str] = field(default_factory=set)


@dataclass(frozen=True)
class MediaFile:
    source: SourceFile
    role: str
    order: int
    extension: str
    mime_type: str

    @property
    def key(self) -> tuple[str, int]:
        return self.role, self.order


@dataclass
class Metadata:
    detected_format: str = "unknown"
    confidence: float = 0.0
    aweme_id: str | None = None
    id_source: str | None = None
    work_type: str = "unknown"
    fields: dict[str, Any] = field(default_factory=dict)
    historical: set[tuple[str, int]] = field(default_factory=set)
    raw_refs: dict[str, tuple[SourceFile, tuple[str | int, ...]]] = field(default_factory=dict)
    warnings: set[str] = field(default_factory=set)

    def fill(self, other: Metadata) -> None:
        self.warnings.update(other.warnings)
        if other.confidence > self.confidence:
            self.detected_format, self.confidence = other.detected_format, other.confidence
        if self.aweme_id is None:
            self.aweme_id, self.id_source = other.aweme_id, other.id_source
        elif other.aweme_id is not None and self.aweme_id != other.aweme_id:
            self.warnings.add("CONFLICTING_AWEME_IDS")
        if self.work_type == "unknown":
            self.work_type = other.work_type
        for key, value in other.fields.items():
            if value not in (None, "", []):
                self.fields.setdefault(key, value)
        self.historical.update(other.historical)
        for key, value in other.raw_refs.items():
            self.raw_refs.setdefault(key, value)


@dataclass
class Group:
    key: str
    files: list[SourceFile]
    media: list[MediaFile]
    metadata: Metadata
    duplicate: bool = False
    error_code: str | None = None
