"""Prepare immutable media and sidecars outside the SQLite writer transaction."""

import asyncio
import hashlib
import json
import os
import shutil
from collections.abc import Callable
from contextlib import ExitStack
from dataclasses import asdict, dataclass, field
from pathlib import Path

from app.db.models import MediaAsset, Work, parse_utc
from app.importers.models import SourceError, SourceFile
from app.importers.parsers import numeric_id
from app.importers.sniff import INDEX_MAX_BYTES, read_text
from app.importers.sources import SourceReader
from app.security.redaction import redact_mapping
from app.storage.atomic import (
    AtomicWriteResult,
    inspect_staged_file,
    publish_staged_file,
    run_file_io,
    staged_file,
)
from app.storage.exporter import (
    is_valid_full_payload,
    write_import_source_once,
    write_raw_initial_once,
    write_raw_latest_once,
    write_raw_tombstone_once,
)
from app.storage.layout import LibraryLayout, asset_filename, media_extension
from app.storage.media_probe import extract_video_cover, generate_cover_thumbnail, probe_media

_SOURCE_FIELDS = tuple(SourceFile.__dataclass_fields__)


@dataclass
class PreparedWork:
    storage_rel_dir: str
    assets: dict[tuple[str, int], dict] = field(default_factory=dict)
    warnings: set[str] = field(default_factory=set)
    historical: set[tuple[str, int]] = field(default_factory=set)
    has_raw_initial: bool = False
    raw_latest_sha: str | None = None
    has_import_source: bool = False
    bytes_copied: int = 0


def _open_info(file: dict) -> SourceFile:
    return SourceFile(**{key: file[key] for key in _SOURCE_FIELDS if key in file})


def _copy(
    reader: SourceReader,
    file: SourceFile,
    part: Path,
    mime: str,
    extension: str,
    canceled: Callable[[], bool],
    progress: Callable[[int], None],
) -> AtomicWriteResult:
    digest = hashlib.sha256()
    size = 0
    with part.open("wb") as target, reader.open(file) as source:
        if media_extension(mime, source.read(64)) != extension:
            raise SourceError("UNSUPPORTED_MEDIA_FORMAT", "Media format changed since preview")
        source.seek(0)
        while chunk := source.read(1024 * 1024):
            if canceled():
                raise SourceError("IMPORT_CANCELED", "Import batch was canceled")
            target.write(chunk)
            digest.update(chunk)
            size += len(chunk)
            if size > file.size:
                raise SourceError("SOURCE_FILE_CHANGED", "Source file changed since inspection")
            if size % (8 * 1024 * 1024) == 0:
                progress(size)
        target.flush()
        os.fsync(target.fileno())
    if not size or size != file.size:
        raise SourceError("SOURCE_FILE_CHANGED", "Source size differs from preview")
    return AtomicWriteResult(digest.hexdigest(), size)


def _publish(
    layout: LibraryLayout,
    part: Path,
    dest: Path,
    expected: AtomicWriteResult,
) -> bool:
    if publish_staged_file(layout, part, dest, replace=False):
        return True
    if inspect_staged_file(dest) != expected:
        raise SourceError(
            "ARCHIVE_FILE_CONFLICT", "An existing archive file has different contents"
        )
    return False


async def _asset_fields(
    layout: LibraryLayout,
    path: Path,
    mime: str,
    result: AtomicWriteResult,
) -> dict:
    if media_extension(mime, await run_file_io(_header, path)) != path.suffix:
        raise SourceError(
            "UNSUPPORTED_MEDIA_FORMAT", "Existing archive file has an invalid signature"
        )
    fields = {
        "rel_path": path.relative_to(layout.root).as_posix(),
        "mime_type": mime,
        **asdict(result),
    }
    try:
        fields.update(asdict(await probe_media(path)))
    except (ValueError, OSError, TimeoutError):
        # Keep the byte-for-byte archive and label the probe failure for the user.
        fields["probe_json"] = None
    return fields


def _header(path: Path) -> bytes:
    with open(
        path, "rb", opener=lambda name, flags: os.open(name, flags | os.O_NOFOLLOW)
    ) as source:
        return source.read(64)


def _payloads(
    reader: SourceReader,
    files: list[dict],
    refs: dict,
    aweme_id: str,
    work_type: str,
) -> dict:
    files_by_path = {file["rel_path"]: file for file in files}
    parsed = {}
    last_path, document = None, None
    for variant, (path, location) in sorted(refs.items(), key=lambda item: item[1][0]):
        try:
            if path != last_path:
                document = json.loads(
                    read_text(reader, _open_info(files_by_path[path]), INDEX_MAX_BYTES)
                )
                last_path = path
            raw = document
            for part in location:
                raw = raw[part]
            if not isinstance(raw, dict):
                continue
            identity = numeric_id(raw.get("aweme_id")) if "aweme_id" in raw else aweme_id
            if identity != aweme_id:
                continue
            payload = redact_mapping({**raw, "aweme_id": aweme_id})
            if variant == "raw_tombstone" or is_valid_full_payload(
                payload,
                availability="active",
                work_type=work_type,
            ):
                # Reject nonstandard numeric JSON values and pathological nesting.
                json.dumps(payload, allow_nan=False)
                parsed[variant] = payload
        except (KeyError, ValueError, TypeError, IndexError, RecursionError):
            continue
    return parsed


def _validate_sources(
    reader: SourceReader, files: list[dict], canceled: Callable[[], bool]
) -> None:
    for file in files:
        if canceled():
            raise SourceError("IMPORT_CANCELED", "Import batch was canceled")
        with reader.open(_open_info(file)):
            pass


def _sidecars(
    directory: Path,
    work: Work | None,
    work_type: str,
    payloads: dict,
    source_payload: dict,
) -> tuple[bool, str | None, bool]:
    initial = payloads.get("raw_initial") or payloads.get("raw_full") or payloads.get("raw_latest")
    latest = payloads.get("raw_latest") or payloads.get("raw_full") or payloads.get("raw_initial")
    has_initial = initial is not None and (work is None or not work.has_raw_initial)
    if has_initial:
        write_raw_initial_once(directory, initial, availability="active", work_type=work_type)
    latest_sha = None
    if latest is not None and (work is None or not work.has_raw_latest):
        latest_sha = write_raw_latest_once(
            directory, latest, availability="active", work_type=work_type
        )
    if tombstone := payloads.get("raw_tombstone"):
        write_raw_tombstone_once(directory, tombstone)
    has_source = work is None or not work.has_import_source
    if has_source:
        try:
            write_import_source_once(directory, source_payload)
        except ValueError:
            # Long relative filenames can exceed the provenance file's independent cap.
            write_import_source_once(
                directory,
                {
                    **source_payload,
                    "files": [],
                    "source_files_omitted": len(source_payload["files"]),
                },
            )
    return has_initial, latest_sha, has_source


async def prepare_work(
    layout: LibraryLayout,
    reader: SourceReader,
    *,
    aweme_id: str,
    work_type: str,
    fields: dict,
    data: dict,
    files: list[dict],
    existing: Work | None,
    existing_assets: list[MediaAsset],
    source_payload: dict,
    check_space,
    canceled: Callable[[], bool],
    progress: Callable[[int], None],
    creator_target: dict | None = None,
) -> PreparedWork:
    if creator_target is not None:
        source_payload = {**source_payload, "creator_target": redact_mapping(creator_target)}
    published = parse_utc(fields["published_at"]) if fields.get("published_at") else None
    path = (
        existing.storage_rel_dir if existing else layout.compute_work_rel_dir(aweme_id, published)
    )
    directory = layout.work_dir(path, aweme_id=aweme_id)
    result = PreparedWork(path, historical={tuple(key) for key in data["historical"]})
    current = {(row.role, row.sort_order): row for row in existing_assets}
    prepared = result.assets
    ready = {
        key: (layout.work_file(layout.root / row.rel_path), row.mime_type, row.duration_ms)
        for key, row in current.items()
        if row.status == "ready"
        and row.rel_path
        and key in {("cover_origin", 0), ("video_primary", 0), ("image_slide", 1)}
    }

    def available(key: tuple[str, int]) -> bool:
        row = current.get(key)
        if row and row.status == "downloading":
            result.warnings.add("ASSET_DOWNLOADING")
        return row is None or row.status not in {"ready", "downloading"}

    if canceled():
        raise SourceError("IMPORT_CANCELED", "Import batch was canceled")
    to_copy = [
        file for file in files if file["role"] and available((file["role"], file["sort_order"]))
    ]
    total = sum(file["size"] for file in to_copy)
    await check_space(total)
    await run_file_io(_validate_sources, reader, files, canceled)
    payloads = await run_file_io(_payloads, reader, files, data["raw_refs"], aweme_id, work_type)
    loop = asyncio.get_running_loop()
    with ExitStack() as stack:
        pending = []
        copied = 0
        for file in to_copy:
            role, order, ext, mime = (
                file["role"],
                file["sort_order"],
                file["extension"],
                file["mime_type"],
            )
            dest = layout.work_file(directory / asset_filename(role, order, ext))
            _, part = stack.enter_context(staged_file(layout.tmp_dir, prefix="local_import"))
            base = copied

            def progress_from_thread(size: int, base: int = base) -> None:
                loop.call_soon_threadsafe(progress, base + size)

            saved = await run_file_io(
                _copy,
                reader,
                _open_info(file),
                part,
                mime,
                ext,
                canceled,
                progress_from_thread,
            )
            pending.append(((role, order), part, dest, mime, saved))
            copied += saved.file_size_bytes
        if canceled():
            raise SourceError("IMPORT_CANCELED", "Import batch was canceled")
        # All source reads have completed before exposing a file in the archive.
        for key, part, dest, mime, saved in pending:
            if await run_file_io(_publish, layout, part, dest, saved):
                result.bytes_copied += saved.file_size_bytes
            prepared[key] = await _asset_fields(layout, dest, mime, saved)
            if prepared[key]["probe_json"] is None:
                result.warnings.add("MEDIA_PROBE_FAILED")
            ready[key] = (dest, mime, prepared[key].get("duration_ms"))
    cover_key = ("cover_origin", 0)
    image_key = ("image_slide", 1)
    video_key = ("video_primary", 0)
    if (
        cover_key not in ready
        and available(cover_key)
        and (image_key in ready or video_key in ready)
    ):
        result.historical.add(cover_key)
        try:
            if image_key in ready:
                source, mime, _ = ready[image_key]
                dest = layout.work_file(
                    directory / asset_filename("cover_origin", 0, source.suffix)
                )
                with staged_file(layout.tmp_dir, prefix="import_cover") as (_, part):

                    def copy_cover() -> AtomicWriteResult:
                        with source.open("rb") as original, part.open("wb") as target:
                            shutil.copyfileobj(original, target, 1024 * 1024)
                            target.flush()
                            os.fsync(target.fileno())
                        return inspect_staged_file(part)

                    saved = await run_file_io(copy_cover)
                    await run_file_io(_publish, layout, part, dest, saved)
            else:
                source, _, duration = ready[video_key]
                mime = "image/jpeg"
                dest = layout.work_file(directory / "cover.jpeg")
                saved = await extract_video_cover(
                    source,
                    dest,
                    layout.tmp_dir,
                    seek_seconds=0.0 if duration is not None and duration < 1500 else 1.0,
                )
            prepared[cover_key] = await _asset_fields(layout, dest, mime, saved)
            ready[cover_key] = (dest, mime, None)
        except (OSError, ValueError, TimeoutError, SourceError):
            result.warnings.add("COVER_GENERATION_FAILED")
    thumb_key = ("cover_thumb", 0)
    if cover_key in ready and available(thumb_key) and thumb_key not in prepared:
        try:
            cover, _, _ = ready[cover_key]
            dest = layout.work_file(directory / "cover_thumb.webp")
            saved = await generate_cover_thumbnail(cover, dest, layout.tmp_dir, replace=False)
            prepared[thumb_key] = await _asset_fields(layout, dest, "image/webp", saved)
        except (OSError, ValueError, TimeoutError, SourceError):
            result.warnings.add("THUMBNAIL_GENERATION_FAILED")
    result.has_raw_initial, result.raw_latest_sha, result.has_import_source = await run_file_io(
        _sidecars,
        directory,
        existing,
        work_type,
        payloads,
        source_payload,
    )
    return result
