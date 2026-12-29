from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path, PureWindowsPath

_AWEME_ID = re.compile(r"[0-9]{1,32}")
_LOCAL_ID = re.compile(r"local_[0-9a-f]{16}")
_IMPORT_BLOB = re.compile(r"[0-9]{6}_[0-9a-f]{12}\.blob")
_BUCKET = re.compile(r"(?:[0-9]{4}-(?:0[1-9]|1[0-2]))|unknown")
_EXTENSIONS = {
    "video/mp4": ".mp4",
    "video/quicktime": ".mov",
    "audio/mp4": ".m4a",
    "audio/x-m4a": ".m4a",
    "audio/m4a": ".m4a",
    "audio/mpeg": ".mp3",
    "audio/mp3": ".mp3",
    "image/jpeg": ".jpeg",
    "image/png": ".png",
    "image/webp": ".webp",
}
_CANONICAL_MIME = {
    ".mp4": "video/mp4",
    ".mov": "video/quicktime",
    ".m4a": "audio/mp4",
    ".mp3": "audio/mpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".webp": "image/webp",
}
_MP4_BRANDS = {b"isom", b"iso2", b"iso5", b"iso6", b"mp41", b"mp42", b"dash"}
_MP4_EXTRA_BRANDS = {
    b"iso4",
    b"avc1",
    b"hvc1",
    b"hev1",
    b"cmfc",
    b"M4V ",
    b"MSNV",
}
_M4A_BRANDS = _MP4_BRANDS | {b"M4A ", b"M4B ", b"iso4", b"avc1", b"cmfc"}
_MP4_VIDEO_BRANDS = _MP4_BRANDS | _MP4_EXTRA_BRANDS
_GENERIC_BINARY_MIMES = {"", "application/octet-stream", "binary/octet-stream"}
_IMAGES = {".jpeg", ".png", ".webp"}
_ASSET_FILENAMES = {
    "video_primary": ("video", {".mp4", ".mov"}),
    "audio_bgm": ("audio", {".m4a", ".mp3"}),
    "cover_origin": ("cover", _IMAGES),
    "cover_thumb": ("cover_thumb", {".webp"}),
    "author_avatar": ("avatar", _IMAGES),
}


def _is_mp3_header(header: bytes) -> bool:
    return header.startswith(b"ID3") or (
        len(header) >= 4
        and header[0] == 0xFF
        and header[1] & 0xE6 == 0xE2
        and header[2] >> 4 not in (0, 15)
        and (header[2] >> 2) & 3 != 3
    )


def _ftyp_brand(header: bytes) -> bytes | None:
    if len(header) >= 16 and header[4:8] == b"ftyp" and int.from_bytes(header[:4], "big") >= 16:
        return header[8:12]
    return None


def validate_aweme_id(aweme_id: str) -> str:
    if not isinstance(aweme_id, str) or _AWEME_ID.fullmatch(aweme_id) is None:
        raise ValueError("Invalid aweme_id")
    return aweme_id


def is_local_work_id(value: str) -> bool:
    return isinstance(value, str) and _LOCAL_ID.fullmatch(value) is not None


def validate_archive_work_id(value: str) -> str:
    return value if is_local_work_id(value) else validate_aweme_id(value)


def validate_import_blob_name(value: str) -> str:
    if not _IMPORT_BLOB.fullmatch(value):
        raise ValueError("Invalid import blob name")
    return value


def media_extension(content_type: str, header: bytes) -> str:
    mime = content_type.partition(";")[0].strip().lower()
    extension = _EXTENSIONS.get(mime)
    if extension == ".jpeg" and header.startswith(b"\xff\xd8\xff"):
        return extension
    if extension == ".png" and header.startswith(b"\x89PNG\r\n\x1a\n"):
        return extension
    if extension == ".webp" and header[:4] == b"RIFF" and header[8:12] == b"WEBP":
        return extension
    if extension == ".mp3" and _is_mp3_header(header):
        return extension
    major_brand = _ftyp_brand(header)
    if extension in {".mp4", ".mov", ".m4a"} and major_brand is not None:
        if extension == ".mov" and major_brand == b"qt  ":
            return extension
        if extension == ".m4a" and major_brand in _M4A_BRANDS:
            return extension
        if extension == ".mp4" and major_brand in _MP4_VIDEO_BRANDS:
            return extension
    raise ValueError("Unsupported media MIME type or file signature")


def canonical_mime_type(extension: str, mime_type: str | None = None) -> str | None:
    ext = extension.lower()
    if ext in {".m4a", ".mp3"}:
        return _CANONICAL_MIME[ext]
    mime = (mime_type or "").partition(";")[0].strip().lower()
    if mime and _EXTENSIONS.get(mime) == ext:
        return mime
    return _CANONICAL_MIME.get(ext, mime or None)


def resolve_download_media(role: str, content_type: str, header: bytes) -> tuple[str, str]:
    mime = content_type.partition(";")[0].strip().lower()
    if role == "audio_bgm":
        major_brand = _ftyp_brand(header)
        if major_brand is not None and major_brand in (_MP4_VIDEO_BRANDS | _M4A_BRANDS):
            if mime in _GENERIC_BINARY_MIMES | {"audio/mp4", "audio/x-m4a", "audio/m4a", "video/mp4"}:
                return ".m4a", "audio/mp4"
        if _is_mp3_header(header) and mime in _GENERIC_BINARY_MIMES | {"audio/mpeg", "audio/mp3"}:
            return ".mp3", "audio/mpeg"
        raise ValueError("Unsupported audio MIME type or file signature")
    extension = media_extension(mime, header)
    resolved_mime = canonical_mime_type(extension, mime) or mime
    return extension, resolved_mime


def asset_filename(role: str, sort_order: int, extension: str) -> str:
    if role == "image_slide" and sort_order >= 1 and extension in _IMAGES:
        return f"images/{sort_order:03d}{extension}"
    if role == "live_photo_video" and sort_order >= 1 and extension == ".mp4":
        return f"images/{sort_order:03d}_live.mp4"
    spec = _ASSET_FILENAMES.get(role)
    if spec and sort_order == 0 and extension in spec[1]:
        return spec[0] + extension
    raise ValueError("Invalid role, sort order or media extension")


@dataclass(frozen=True, init=False)
class LibraryLayout:
    root: Path

    def __init__(self, library_root: Path) -> None:
        object.__setattr__(self, "root", library_root.resolve())

    @property
    def vault_marker_path(self) -> Path:
        return self._unalias(".dy-vault-library.json")

    @property
    def tmp_dir(self) -> Path:
        return self._unalias(".tmp")

    @property
    def import_tmp_dir(self) -> Path:
        return self._unalias(Path(".tmp/imports"))

    def import_batch_dir(self, batch_id: int) -> Path:
        if type(batch_id) is not int or not 1 <= batch_id < 2**63:
            raise ValueError("Invalid import batch ID")
        return self._unalias(Path(".tmp/imports") / str(batch_id))

    @property
    def works_root(self) -> Path:
        return self._unalias("works")

    @staticmethod
    def compute_work_rel_dir(aweme_id: str, published_at: datetime | None) -> str:
        if published_at is None:
            bucket = "unknown"
        else:
            utc = (
                published_at.replace(tzinfo=UTC)
                if published_at.tzinfo is None
                else published_at.astimezone(UTC)
            )
            bucket = f"{utc.year:04d}-{utc.month:02d}"
        return f"works/{bucket}/{validate_archive_work_id(aweme_id)}"

    def resolve_safe_path(self, rel_path: str | Path) -> Path:
        raw = str(rel_path)
        relative = Path(raw)
        if (
            relative.is_absolute()
            or PureWindowsPath(raw).drive
            or "\\" in raw
            or "\x00" in raw
            or ".." in relative.parts
        ):
            raise ValueError("Invalid library path")
        try:
            path = (self.root / relative).resolve()
        except RuntimeError as exc:
            raise ValueError("Invalid library path") from exc
        if not path.is_relative_to(self.root):
            raise ValueError("Library path escapes the archive root")
        return path

    def _unalias(self, rel_path: str | Path) -> Path:
        resolved = self.resolve_safe_path(rel_path)
        if resolved != self.root / rel_path:
            raise ValueError("Archive paths must not alias another path")
        return resolved

    def work_dir(self, storage_rel_dir: str | Path, *, aweme_id: str) -> Path:
        relative = Path(storage_rel_dir)
        parts = relative.parts
        if (
            len(parts) != 3
            or parts[0] != "works"
            or not _BUCKET.fullmatch(parts[1])
            or parts[2] != validate_archive_work_id(aweme_id)
        ):
            raise ValueError("Invalid work directory")
        return self._unalias(relative)

    def work_file(self, path: Path) -> Path:
        absolute = path.absolute()
        root_prefix = self.root
        if not absolute.is_relative_to(root_prefix):
            if ".." in absolute.parts:
                raise ValueError("Invalid library path")
            # Stop at the first alias of the root, before resolving anything inside it.
            try:
                root_prefix = next(
                    prefix for prefix in reversed(absolute.parents) if prefix.resolve() == self.root
                )
            except (StopIteration, OSError, RuntimeError) as exc:
                raise ValueError("Expected a file inside a work directory") from exc
        relative = absolute.relative_to(root_prefix)
        if len(relative.parts) < 4:
            raise ValueError("Expected a file inside a work directory")
        work_dir = Path(*relative.parts[:3])
        self.work_dir(work_dir, aweme_id=work_dir.name)
        return self._unalias(relative)

    @classmethod
    def from_work_dir(cls, work_dir: Path) -> LibraryLayout:
        absolute = work_dir.absolute()
        if len(absolute.parts) < 4:
            raise ValueError("Invalid work directory")
        layout = cls(absolute.parents[2])
        layout.work_dir(Path(*absolute.parts[-3:]), aweme_id=absolute.name)
        return layout
