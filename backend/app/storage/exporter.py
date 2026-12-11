from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from app.security.redaction import redact_mapping
from app.storage.atomic import AtomicWriteResult, write_bytes
from app.storage.layout import LibraryLayout

_META_FIELDS = frozenset(
    {
        "schema_version",
        "platform",
        "aweme_id",
        "work_type",
        "availability",
        "archive_status",
        "is_stub",
        "upstream_reason",
        "share_url",
        "desc_text",
        "hashtags",
        "published_at",
        "published_at_unix",
        "author",
        "music",
        "ip_label",
        "statistics",
        "relations",
        "assets",
        "timestamps",
    }
)
_AUTHOR_FIELDS = {"sec_uid", "uid", "unique_id", "nickname", "signature"}
_ACCOUNT_FIELDS = {"platform", "sec_uid", "label"}
_COLLECTION_FIELDS = {"remote_id", "name", "collection_state"}
_CREATOR_FIELDS = {"sec_uid", "nickname", "creator_state", "has_remote_source", "has_local_source"}
_RELATION_FIELDS = {
    "account",
    "state",
    "sort_position",
    "source_input_url",
    "first_seen_at",
    "last_seen_at",
    "removed_at",
}
_ASSET_FIELDS = {
    "filename",
    "role",
    "sort_order",
    "status",
    "mime_type",
    "sha256",
    "file_size_bytes",
    "width",
    "height",
    "duration_ms",
    "video_codec",
    "audio_codec",
    "bitrate",
    "fps",
    "gear_name",
    "is_h265",
}
_TIMESTAMP_FIELDS = {
    "first_seen_at",
    "last_seen_at",
    "archived_at",
    "disappeared_at",
    "exported_at",
}


def is_valid_full_payload(
    payload: Mapping[str, Any],
    *,
    availability: str | None = None,
    work_type: str | None = None,
) -> bool:
    availability = payload.get("availability") if availability is None else availability
    work_type = payload.get("work_type") if work_type is None else work_type
    video = payload.get("video")
    author = payload.get("author")
    return (
        availability == "active"
        and isinstance(work_type, str)
        and bool(work_type.strip())
        and work_type != "unknown"
        and (
            bool(isinstance(video, Mapping) and (video.get("play_addr") or video.get("bit_rate")))
            or isinstance(payload.get("images"), list)
            and bool(payload["images"])
        )
        and isinstance(author, Mapping)
        and any(
            (isinstance(value, str) and bool(value.strip())) or (type(value) is int and value > 0)
            for value in (author.get("sec_uid"), author.get("uid"))
        )
    )


def _json_bytes(payload: Mapping[str, Any]) -> bytes:
    return (json.dumps(payload, ensure_ascii=False, allow_nan=False, indent=2) + "\n").encode()


def write_raw_initial_once(
    work_dir: Path,
    payload: Mapping[str, Any],
    *,
    availability: str | None = None,
    work_type: str | None = None,
) -> tuple[bool, str]:
    layout = LibraryLayout.from_work_dir(work_dir)
    path = layout.work_file(work_dir.absolute() / "raw_initial.json")
    if path.is_file():
        with path.open("rb") as file:
            return False, hashlib.file_digest(file, "sha256").hexdigest()
    if not is_valid_full_payload(payload, availability=availability, work_type=work_type):
        raise ValueError("Cannot publish raw_initial.json without a full active payload")
    created, result = write_bytes(
        path,
        layout.tmp_dir,
        _json_bytes(payload),
        prefix="raw_initial",
        replace=False,
    )
    if not created:
        with path.open("rb") as file:
            return False, hashlib.file_digest(file, "sha256").hexdigest()
    return True, result.sha256


def _write_json(
    work_dir: Path, name: str, payload: Mapping[str, Any], *, replace: bool = True,
    max_bytes: int | None = None,
) -> str:
    layout = LibraryLayout.from_work_dir(work_dir)
    path = layout.work_file(work_dir.absolute() / f"{name}.json")
    if not replace and path.is_file():
        with path.open("rb") as file:
            return hashlib.file_digest(file, "sha256").hexdigest()
    data = _json_bytes(payload)
    if max_bytes is not None and len(data) > max_bytes:
        raise ValueError("Import source JSON exceeds its size limit")
    created, result = write_bytes(path, layout.tmp_dir, data, prefix=name, replace=replace)
    if not created:
        with path.open("rb") as file:
            return hashlib.file_digest(file, "sha256").hexdigest()
    return result.sha256


def write_raw_latest(
    work_dir: Path,
    payload: Mapping[str, Any],
    *,
    availability: str | None = None,
    work_type: str | None = None,
) -> str:
    if not is_valid_full_payload(payload, availability=availability, work_type=work_type):
        raise ValueError("Cannot publish raw_latest.json without a full active payload")
    return _write_json(work_dir, "raw_latest", payload)


def write_raw_tombstone(work_dir: Path, payload: Mapping[str, Any]) -> str:
    return _write_json(work_dir, "raw_tombstone", payload)


def write_raw_latest_once(
    work_dir: Path, payload: Mapping[str, Any], *,
    availability: str | None = None, work_type: str | None = None,
) -> str:
    if not is_valid_full_payload(payload, availability=availability, work_type=work_type):
        raise ValueError("Cannot publish raw_latest.json without a full active payload")
    return _write_json(work_dir, "raw_latest", payload, replace=False)


def write_raw_tombstone_once(work_dir: Path, payload: Mapping[str, Any]) -> str:
    return _write_json(work_dir, "raw_tombstone", payload, replace=False)


_ABSOLUTE_PATH = re.compile(
    r"""(?<![^\s"'(=,;])(?:[A-Za-z]:[\\/]|[\\/]{1,2})(?=[^\s/\\])[^\s<>"']+"""
)


def _without_absolute_paths(value: Any) -> Any:
    if isinstance(value, Mapping):
        return {_without_absolute_paths(key): _without_absolute_paths(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_without_absolute_paths(item) for item in value]
    if isinstance(value, str):
        return _ABSOLUTE_PATH.sub("[REDACTED]", value)
    return value


def write_import_source_once(work_dir: Path, payload: Mapping[str, Any]) -> str:
    return _write_json(
        work_dir, "import_source", _without_absolute_paths(redact_mapping(payload)),
        replace=False, max_bytes=2 * 1024 * 1024,
    )


def _require_fields(value: Any, fields: set[str] | frozenset[str]) -> None:
    if not isinstance(value, Mapping) or not fields.issubset(value):
        raise ValueError("Incomplete meta.json v1")


def _validate_meta(work_dir: Path, payload: Mapping[str, Any]) -> LibraryLayout:
    layout = LibraryLayout.from_work_dir(work_dir)
    _require_fields(payload, _META_FIELDS)
    version = payload["schema_version"]
    if type(version) is not int or version != 1 or payload["aweme_id"] != work_dir.name:
        raise ValueError("Unsupported meta.json version or work identifier")
    _require_fields(payload["author"], _AUTHOR_FIELDS)
    _require_fields(payload["music"], {"id", "title", "author"})
    _require_fields(payload["statistics"], {"digg", "comment", "collect", "share"})
    _require_fields(payload["timestamps"], _TIMESTAMP_FIELDS)
    for name in ("hashtags", "relations", "assets"):
        if not isinstance(payload[name], list):
            raise ValueError("Expected a list in meta.json")
    if any(not isinstance(tag, str) for tag in payload["hashtags"]):
        raise ValueError("Expected hashtag names in meta.json")
    for relation in payload["relations"]:
        _require_fields(relation, _RELATION_FIELDS)
        if (relation["account"] is None) != (relation.get("source_type") == "local_import"):
            raise ValueError("Invalid account scope in meta.json")
        if relation["account"] is not None:
            _require_fields(relation["account"], _ACCOUNT_FIELDS)
        if "collection" in relation:
            _require_fields(relation["collection"], _COLLECTION_FIELDS)
        elif "creator" in relation:
            _require_fields(relation["creator"], _CREATOR_FIELDS)
        elif "source_type" not in relation:
            raise ValueError("Missing relation source in meta.json")
    for asset in payload["assets"]:
        _require_fields(asset, _ASSET_FIELDS)
        filename = asset["filename"]
        if filename is None:
            if asset["status"] == "ready":
                raise ValueError("Ready asset is missing its filename in meta.json")
        else:
            if not isinstance(filename, str):
                raise ValueError("Invalid filename in meta.json")
            relative = Path(filename)
            if relative.is_absolute() or not relative.parts:
                raise ValueError("Invalid filename in meta.json")
            layout.work_file(work_dir.absolute() / relative)
    return layout


def export_work_meta_json(work_dir: Path, meta_payload: Mapping[str, Any]) -> AtomicWriteResult:
    layout = _validate_meta(work_dir, meta_payload)
    _, result = write_bytes(
        work_dir.absolute() / "meta.json",
        layout.tmp_dir,
        _json_bytes(meta_payload),
        prefix="meta",
    )
    return result


def read_work_meta_json(work_dir: Path) -> dict[str, Any]:
    layout = LibraryLayout.from_work_dir(work_dir)
    with layout.work_file(work_dir.absolute() / "meta.json").open(encoding="utf-8") as file:
        payload = json.load(file)
    _validate_meta(work_dir, payload)
    return payload
