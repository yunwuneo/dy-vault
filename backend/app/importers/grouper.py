"""Group related files before assigning the archive asset roles."""

import json
import re
import time
from collections import defaultdict
from collections.abc import Callable
from pathlib import PurePosixPath

from app.importers.models import Group, MediaFile, Metadata, ScanResult, SourceError, SourceFile
from app.importers.parsers import (
    filename_fallback,
    filename_id,
    parse_index,
    parse_json_record,
    parse_sidecar,
    path_numeric_id,
)
from app.importers.sniff import (
    INDEX_MAX_BYTES,
    SIDECAR_EXTENSIONS,
    SIDECAR_MAX_BYTES,
    read_text,
    sniff_media,
)
from app.importers.sources import SourceReader, ignored_name
from app.storage.layout import is_local_work_id

_SUFFIXES = (
    "_no_watermark",
    "_origin_cover",
    "_cover_thumb",
    "_cover",
    "-cover",
    "_thumb",
    "_avatar",
    "_audio",
    "_music",
    "_video",
    "_desc",
    "_live",
    "_bgm",
    "_nwm",
    "_wm",
    ".info",
)
_NUMBERED = re.compile(r"[_\-\s]([0-9]{1,3})$")
_LIVE_PREFIX = re.compile(r"^live[_\-\s]?([0-9]{1,3})$")
_CANONICAL_MEDIA = {"video", "cover", "cover_thumb", "avatar", "audio"}


def _stem(file: SourceFile, mime: str = "") -> str:
    stem = file.path.stem
    for _ in range(3):
        lower = stem.casefold()
        suffix = next((entry for entry in _SUFFIXES if lower.endswith(entry)), None)
        if suffix is None:
            break
        stem = stem[: -len(suffix)]
    if mime.startswith("image/") or _live(file):
        stem = _NUMBERED.sub("", stem)
    return stem or file.path.stem


def _live(file: SourceFile) -> bool:
    stem = file.path.stem.lower()
    return file.path.suffix.lower() == ".mp4" and (
        stem.endswith("_live") or bool(_LIVE_PREFIX.fullmatch(stem))
    )


def _slide_number(file: SourceFile) -> int | None:
    stem = file.path.stem.lower().removesuffix("_live")
    if re.fullmatch(r"[0-9]{1,3}", stem):
        return int(stem)
    match = _LIVE_PREFIX.fullmatch(stem)
    if match:
        return int(match[1])
    match = _NUMBERED.search(stem)
    return int(match[1]) if match else None


def _assign_media(
    files: list[SourceFile],
    kinds: dict[str, tuple[str, str]],
    metadata: Metadata,
) -> tuple[list[MediaFile], str | None]:
    singles: dict[str, MediaFile] = {}
    slides = []
    live = []
    error = None
    for file in files:
        if file.rel_path not in kinds:
            continue
        extension, mime = kinds[file.rel_path]
        stem = file.path.stem.lower()
        parent = file.path.parent.name.lower()
        if _live(file) and mime.startswith("video/"):
            live.append((file, extension, mime))
            continue
        if mime.startswith("video/"):
            role = "video_primary"
        elif mime.startswith("audio/"):
            role = "audio_bgm"
        elif stem == "avatar" or stem.endswith("_avatar") or parent in {"avatar", "avatars"}:
            role = "author_avatar"
        elif stem in {"cover_thumb", "thumb"} or stem.endswith(("_thumb", "_cover_thumb")):
            role = "cover_thumb" if extension == ".webp" else "cover_origin"
        elif (
            stem in {"cover", "origin_cover"}
            or stem.endswith(("_origin_cover", "_cover", "-cover"))
            or parent in {"cover", "covers"}
        ):
            role = "cover_origin"
        else:
            slides.append((file, extension, mime))
            continue
        if role in singles:
            metadata.warnings.add("MULTIPLE_" + role.upper())
            if role == "video_primary":
                error = "MULTIPLE_PRIMARY_VIDEOS"
        else:
            singles[role] = MediaFile(file, role, 0, extension, mime)

    if (
        "video_primary" in singles
        and len(slides) == 1
        and not live
        and metadata.work_type
        not in {
            "image_album",
            "live_album",
        }
    ):
        file, extension, mime = slides.pop()
        singles.setdefault("cover_origin", MediaFile(file, "cover_origin", 0, extension, mime))
    slides.sort(
        key=lambda entry: (
            _slide_number(entry[0]) or 0,
            entry[0].rel_path.casefold(),
            entry[0].rel_path,
        )
    )
    images = [
        MediaFile(file, "image_slide", order, extension, mime)
        for order, (file, extension, mime) in enumerate(slides, 1)
    ]
    positions = {_slide_number(image.source): image.order for image in images}
    videos = []
    for file, extension, mime in live:
        number = _slide_number(file)
        order = positions.get(number) if number is not None else None
        if order is None:
            stem = file.path.stem.lower().removesuffix("_live")
            order = next(
                (img.order for img in images if img.source.path.stem.lower() == stem), None
            )
        if order is None and len(images) == len(live) == 1:
            order = 1
        if order is None:
            if "video_primary" not in singles and not images and len(live) == 1:
                singles["video_primary"] = MediaFile(file, "video_primary", 0, extension, mime)
            else:
                metadata.warnings.add("UNPAIRED_LIVE_VIDEO")
        elif extension != ".mp4":
            metadata.warnings.add("UNSUPPORTED_MEDIA_FORMAT")
        elif any(video.order == order for video in videos):
            metadata.warnings.add("DUPLICATE_LIVE_VIDEO")
        else:
            videos.append(MediaFile(file, "live_photo_video", order, extension, mime))
    return list(singles.values()) + images + videos, error


def _kind(metadata: Metadata, media: list[MediaFile]) -> None:
    roles = {asset.role for asset in media}
    if "image_slide" in roles:
        metadata.work_type = "live_album" if "live_photo_video" in roles else "image_album"
        metadata.fields["image_count"] = sum(asset.role == "image_slide" for asset in media)
        metadata.fields["live_photo_count"] = sum(
            asset.role == "live_photo_video" for asset in media
        )
    elif "video_primary" in roles:
        metadata.work_type = "video"


def group_files(
    reader: SourceReader,
    scan: ScanResult,
    *,
    source_subpath: str = "",
    deadline: float,
    canceled: Callable[[], bool],
) -> list[Group]:
    kinds: dict[str, tuple[str, str]] = {}
    metadata: dict[str, Metadata] = {}
    by_dir: dict[PurePosixPath, list[SourceFile]] = defaultdict(list)
    by_id: dict[str, dict[PurePosixPath, tuple[Metadata, SourceFile]]] = defaultdict(dict)
    index_records = 0
    files = sorted(scan.files, key=lambda item: (item.rel_path.casefold(), item.rel_path))

    def timed_out() -> bool:
        if canceled():
            raise SourceError("IMPORT_CANCELED", "Import scan was canceled")
        if time.monotonic() < deadline:
            return False
        scan.truncation_reason = "SCAN_TIMEOUT"
        return True

    # Build bounded indices before interpreting standalone sidecars or media groups.
    for file in files:
        if timed_out():
            break
        if ignored_name(file.path.name) or any(ignored_name(part) for part in file.path.parts[:-1]):
            scan.ignored += 1
            continue
        try:
            suffix = file.path.suffix.lower()
            if suffix == ".json":
                document = json.loads(read_text(reader, file, INDEX_MAX_BYTES))
                if (records := parse_index(document)) is not None:
                    for location, data, index_id in records:
                        if timed_out():
                            break
                        if index_records >= 50000:
                            scan.warnings.add("BATCH_INDEX_LIMIT")
                            break
                        index_records += 1
                        try:
                            item = parse_json_record(data, file, location, index_id=index_id)
                        except (ValueError, TypeError, OverflowError, RecursionError):
                            continue
                        if item.aweme_id:
                            by_id[item.aweme_id].setdefault(file.path.parent, (item, file))
                    continue
                if file.size > SIDECAR_MAX_BYTES:
                    raise SourceError("SIDECAR_TOO_LARGE", "Metadata file exceeds its size limit")
                metadata[file.rel_path] = parse_json_record(document, file)
            elif suffix in SIDECAR_EXTENSIONS:
                metadata[file.rel_path] = parse_sidecar(reader, file)
            elif (kind := sniff_media(reader, file)) is not None:
                kinds[file.rel_path] = kind
            else:
                scan.ignored += 1
                continue
        except SourceError as exc:
            scan.warnings.add(exc.code)
            scan.ignored += 1
            continue
        except (ValueError, TypeError, OverflowError, RecursionError):
            scan.warnings.add("INVALID_SIDECAR")
            scan.ignored += 1
            continue
        by_dir[file.path.parent].append(file)

    grouped: dict[str, list[SourceFile]] = defaultdict(list)
    assigned: set[str] = set()
    child_dirs: dict[PurePosixPath, set[PurePosixPath]] = defaultdict(set)
    # An exported album can contain an images/ folder without any root sidecars.
    for path in tuple(by_dir):
        if path.name == "images" and path.parent.parts:
            by_dir.setdefault(path.parent, [])
    for path in by_dir:
        for parent in path.parents:
            child_dirs[parent].add(parent / path.relative_to(parent).parts[0])
    scan_base = PurePosixPath(source_subpath)
    for directory, direct in sorted(
        by_dir.items(), key=lambda pair: (len(pair[0].parts), str(pair[0]))
    ):
        if any(file.rel_path in assigned for file in direct):
            continue
        vault_meta = any(
            file.path.name.lower() == "meta.json"
            and metadata.get(file.rel_path, Metadata()).detected_format == "dy_vault"
            for file in direct
        )
        if not directory.parts:
            if not vault_meta:
                continue
            # A library export may be mounted directly at the import root alongside loose files.
            direct = [
                file for file in direct
                if file.path.name.lower() == "meta.json"
                or file.path.stem in _CANONICAL_MEDIA
                or file.path.stem in {"raw_initial", "raw_latest", "raw_tombstone"}
            ]
        named_id = path_numeric_id(directory.name)
        images = by_dir.get(directory / "images", [])
        canonical = vault_meta or (named_id is not None or is_local_work_id(directory.name)) and (
            any(
                file.path.stem in _CANONICAL_MEDIA or file.path.stem.startswith("raw_")
                for file in direct
            )
            or any(file.path.stem == "001" for file in images)
        )
        direct_and_images = direct + images
        has_subdirs = child_dirs[directory] - {directory / "images"}
        ids = {
            value
            for file in direct_and_images
            if (
                value := metadata.get(file.rel_path, Metadata()).aweme_id
                or filename_id(file.path.stem)
            )
        }
        primary_count = sum(
            kinds.get(file.rel_path, ("", ""))[1].startswith("video/") and not _live(file)
            for file in direct_and_images
        )
        role_container = directory.name.lower() in {
            "covers",
            "cover",
            "videos",
            "video",
            "meta",
            "images",
            "audio",
            "avatars",
        }
        nested = (
            directory != scan_base
            and directory.is_relative_to(scan_base)
            or scan_base != PurePosixPath(".")
            and directory == scan_base
            and named_id is not None
        )
        if canonical or (
            nested
            and not has_subdirs
            and not role_container
            and len(ids) <= 1
            and (primary_count <= 1 or len(ids) == 1)
        ):
            grouped[str(directory)].extend(direct_and_images)
            assigned.update(file.rel_path for file in direct_and_images)

    for directory, direct in by_dir.items():
        by_stem: dict[str, set[str]] = defaultdict(set)
        for file in direct:
            identity = metadata.get(file.rel_path, Metadata()).aweme_id or filename_id(
                file.path.stem
            )
            stem = _stem(file, kinds.get(file.rel_path, ("", ""))[1]).casefold()
            if identity:
                by_stem[stem].add(identity)
        for file in direct:
            if file.rel_path in assigned:
                continue
            stem = _stem(file, kinds.get(file.rel_path, ("", ""))[1])
            candidates = by_stem[stem.casefold()]
            identity = metadata.get(file.rel_path, Metadata()).aweme_id or filename_id(
                file.path.stem
            )
            if identity is None and len(candidates) == 1:
                identity = next(iter(candidates))
            grouped[str(directory / (identity or stem.casefold()))].append(file)

    groups = []
    referenced_ids = set()
    for key, group in grouped.items():
        if timed_out() and groups:
            break
        meta = Metadata()
        sidecars = sorted(
            ((metadata[file.rel_path], file) for file in group if file.rel_path in metadata),
            key=lambda pair: (-pair[0].confidence, pair[1].rel_path),
        )
        for parsed, _ in sidecars:
            meta.fill(parsed)
        primary = next((file for file in group if file.rel_path in kinds), group[0])
        fallback = filename_fallback(
            primary.path, _stem(primary, kinds.get(primary.rel_path, ("", ""))[1])
        )
        seed = path_numeric_id(PurePosixPath(key).name) or fallback.aweme_id
        identity = meta.aweme_id or seed
        if identity and identity in by_id:
            referenced_ids.add(identity)
            buckets = by_id[identity]
            for parent in (primary.path.parent, *primary.path.parent.parents):
                attachment = buckets.get(parent)
                if attachment:
                    break
            else:
                attachment = min(buckets.items(), key=lambda pair: str(pair[0]))[1]
            parsed, index_file = attachment
            if parsed.confidence > meta.confidence:
                merged = Metadata()
                merged.fill(parsed)
                merged.fill(meta)
                meta = merged
            else:
                meta.fill(parsed)
            if index_file not in group:
                group.append(index_file)
        if not meta.aweme_id and seed:
            fallback.aweme_id, fallback.id_source = seed, "filename"
            fallback.confidence = 0.45
        elif meta.aweme_id:
            fallback.aweme_id = None
        meta.fill(fallback)
        media, error = _assign_media(group, kinds, meta)
        _kind(meta, media)
        if not media:
            if (
                not meta.aweme_id
                or not sidecars
                or not any(
                    parsed.detected_format
                    in {"dy_vault", "douyin_raw", "flat_json", "ytdlp_info", "nfo_xml"}
                    and parsed.aweme_id
                    for parsed, _ in sidecars
                )
            ):
                scan.ignored += len(group)
                continue
            meta.warnings.add("NO_MEDIA_FILES")
        groups.append(Group(key, group, media, meta, error_code=error))

    for identity, locations in by_id.items():
        if timed_out():
            break
        if identity in referenced_ids:
            continue
        parsed, file = min(
            locations.values(), key=lambda entry: (-entry[0].confidence, entry[1].rel_path)
        )
        parsed.warnings.add("NO_MEDIA_FILES")
        groups.append(Group(f"{file.rel_path}#{identity}", [file], [], parsed))

    duplicate_sets: dict[str, list[Group]] = defaultdict(list)
    for group in groups:
        if group.metadata.aweme_id:
            duplicate_sets[group.metadata.aweme_id].append(group)
    combined = set()
    for candidates in duplicate_sets.values():
        candidates.sort(
            key=lambda group: (
                bool(group.error_code),
                "CONFLICTING_AWEME_IDS" in group.metadata.warnings,
                -sum(asset.role in {"video_primary", "image_slide"} for asset in group.media),
                -len(group.media),
                -group.metadata.confidence,
                group.key,
            )
        )
        best, *others = candidates
        for other in others:
            roles = {asset.role for asset in best.media}
            if (
                roles.isdisjoint(asset.role for asset in other.media)
                and not best.error_code
                and not other.error_code
                and "CONFLICTING_AWEME_IDS" not in best.metadata.warnings
                and "CONFLICTING_AWEME_IDS" not in other.metadata.warnings
            ):
                best.media.extend(other.media)
                best.files = list(dict.fromkeys(best.files + other.files))
                # Prefer the highest-confidence source even when the other folder has the primary media.
                if other.metadata.confidence > best.metadata.confidence:
                    other.metadata.fill(best.metadata)
                    best.metadata = other.metadata
                else:
                    best.metadata.fill(other.metadata)
                if best.media:
                    best.metadata.warnings.discard("NO_MEDIA_FILES")
                _kind(best.metadata, best.media)
                combined.add(id(other))
            else:
                other.duplicate = True
                other.metadata.warnings.add("DUPLICATE_IN_BATCH")
    return sorted(
        (group for group in groups if id(group) not in combined),
        key=lambda group: (group.duplicate, group.key.casefold(), group.key),
    )
