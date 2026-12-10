from pathlib import PurePosixPath

from app.importers.models import SourceError, SourceFile
from app.importers.sources import SourceReader
from app.storage.layout import media_extension

MIB = 1024 * 1024
SIDECAR_MAX_BYTES = 2 * MIB
INDEX_MAX_BYTES = 16 * MIB
_MIMES = {
    ".mp4": "video/mp4",
    ".mov": "video/quicktime",
    ".jpeg": "image/jpeg",
    ".jpg": "image/jpeg",
    ".jfif": "image/jpeg",
    ".png": "image/png",
    ".webp": "image/webp",
    ".m4a": "audio/mp4",
    ".mp3": "audio/mpeg",
}
SIDECAR_EXTENSIONS = frozenset({".json", ".nfo", ".txt"})
SUPPORTED_EXTENSIONS = tuple(_MIMES) + tuple(sorted(SIDECAR_EXTENSIONS))
UNSUPPORTED_EXTENSIONS = frozenset(
    {
        ".mkv",
        ".webm",
        ".gif",
        ".heic",
        ".heif",
        ".avif",
        ".flac",
        ".wav",
        ".avi",
        ".wmv",
        ".mpeg",
        ".mpg",
        ".m4v",
        ".bmp",
        ".tiff",
        ".ogg",
        ".opus",
        ".aac",
        ".3gp",
        ".ts",
        ".flv",
        ".m3u8",
        ".svg",
    }
)


def _infer_mime(suffix: str, header: bytes) -> str | None:
    if _MIMES[suffix].startswith("image/"):
        if header.startswith(b"\xff\xd8\xff"):
            return "image/jpeg"
        if header.startswith(b"\x89PNG\r\n\x1a\n"):
            return "image/png"
        if header.startswith(b"RIFF") and header[8:12] == b"WEBP":
            return "image/webp"
        return None

    audio_suffix = suffix in {".m4a", ".mp3"}
    if header[4:8] == b"ftyp":
        brand = header[8:12]
        if brand == b"qt  " and not audio_suffix:
            return "video/quicktime"
        if brand in {b"M4A ", b"M4B "} or audio_suffix:
            return "audio/mp4"
        return "video/mp4"
    return "audio/mpeg" if audio_suffix else None


def sniff_media(reader: SourceReader, file: SourceFile) -> tuple[str, str] | None:
    suffix = PurePosixPath(file.rel_path).suffix.lower()
    if suffix in UNSUPPORTED_EXTENSIONS:
        raise SourceError(
            "UNSUPPORTED_MEDIA_FORMAT", "Media container is outside the archive whitelist"
        )
    if suffix not in _MIMES:
        return None
    with reader.open(file) as source:
        header = source.read(64)
    inferred_mime = _infer_mime(suffix, header)
    if inferred_mime is not None:
        try:
            return media_extension(inferred_mime, header), inferred_mime
        except ValueError:
            pass
    raise SourceError(
        "UNSUPPORTED_MEDIA_FORMAT", "Media signature does not match its container"
    )


def read_text(reader: SourceReader, file: SourceFile, limit: int = SIDECAR_MAX_BYTES) -> str:
    if file.size > limit:
        raise SourceError("SIDECAR_TOO_LARGE", "Metadata file exceeds its size limit")
    with reader.open(file) as source:
        data = source.read(limit + 1)
    if len(data) > limit:
        raise SourceError("SIDECAR_TOO_LARGE", "Metadata file exceeds its size limit")
    for encoding in ("utf-8-sig", "utf-8", "gb18030"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    raise SourceError("UNSUPPORTED_TEXT_ENCODING", "Metadata text encoding is unsupported")
