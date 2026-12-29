import asyncio
import errno
import hashlib
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import AsyncMock

import pytest

from app.storage import atomic, media_probe
from app.storage.atomic import (
    cleanup_orphan_part_files,
    write_atomic_bytes,
    write_bytes,
    write_stream,
)
from app.storage.layout import (
    LibraryLayout,
    asset_filename,
    canonical_mime_type,
    media_extension,
    resolve_download_media,
    validate_aweme_id,
)
from app.storage.media_probe import generate_cover_thumbnail, probe_media


@pytest.mark.parametrize("value", ["1", "01234", "9" * 32])
def test_valid_ids(value):
    assert validate_aweme_id(value) == value


@pytest.mark.parametrize("value", ["", "a123", "9" * 33, "１２", "123\n", "01/2", "../01", None])
def test_invalid_ids(value):
    with pytest.raises(ValueError):
        validate_aweme_id(value)


def test_layout_restricts_traversal_and_symlinks(tmp_path):
    layout = LibraryLayout(tmp_path / "library")
    assert layout.compute_work_rel_dir("12", None) == "works/unknown/12"
    time = datetime(2026, 1, 1, 0, 15, tzinfo=timezone(timedelta(hours=1)))
    assert layout.compute_work_rel_dir("12", time) == "works/2025-12/12"
    layout.root.mkdir()
    (layout.root / "escape").symlink_to(tmp_path, target_is_directory=True)
    for path in ("../x", "ok/../../x", "/x", "hello\x00world", "C:/x", "..\\x", "escape/x"):
        with pytest.raises(ValueError):
            layout.resolve_safe_path(path)
    layout.works_root.mkdir()
    (layout.works_root / "unknown").symlink_to(tmp_path, target_is_directory=True)
    with pytest.raises(ValueError):
        layout.work_dir("works/unknown/12", aweme_id="12")


def test_library_root_accepts_symlinked_ancestors_without_aliasing_children(tmp_path):
    real = tmp_path / "real_lib"
    real.mkdir()
    link = tmp_path / "link_lib"
    link.symlink_to(real, target_is_directory=True)
    library = link / "library"
    layout = LibraryLayout(real / "library")
    dest = library / "works/unknown/12/video.mp4"

    assert write_bytes(dest, library / ".tmp", b"media")[0]
    assert layout.work_file(dest) == layout.root / "works/unknown/12/video.mp4"
    assert dest.read_bytes() == b"media"

    (dest.parent / "alias.mp4").symlink_to(dest)
    with pytest.raises(ValueError, match="must not alias"):
        layout.work_file(dest.with_name("alias.mp4"))
    layout.tmp_dir.rmdir()
    (layout.root / ".tmp").symlink_to(real, target_is_directory=True)
    with pytest.raises(ValueError, match="escapes"):
        write_bytes(dest, library / ".tmp", b"replacement")
    assert dest.read_bytes() == b"media"


@pytest.mark.parametrize(
    ("mime", "header", "extension"),
    [
        ("video/mp4", b"\x00\x00\x00\x18ftypisom\x00\x00\x00\x00", ".mp4"),
        ("video/quicktime", b"\x00\x00\x00\x18ftypqt  \x00\x00\x00\x00", ".mov"),
        ("audio/mp4", b"\x00\x00\x00\x18ftypM4A \x00\x00\x00\x00", ".m4a"),
        ("audio/x-m4a", b"\x00\x00\x00\x18ftypM4A \x00\x00\x00\x00", ".m4a"),
        ("audio/mpeg", b"ID3\x04", ".mp3"),
        ("image/jpeg", b"\xff\xd8\xff", ".jpeg"),
        ("image/png", b"\x89PNG\r\n\x1a\n", ".png"),
        ("image/webp; charset=binary", b"RIFF\x00\x00\x00\x00WEBP", ".webp"),
    ],
)
def test_media_mime_and_magic(mime, header, extension):
    assert media_extension(mime, header) == extension


@pytest.mark.parametrize("brand", [b"iso2", b"iso4", b"iso5", b"iso6", b"dash", b"cmfc"])
def test_mp4_compatible_brands(brand):
    header = b"\x00\x00\x00\x18ftyp" + brand + b"\x00\x00\x00\x00"
    assert media_extension("video/mp4", header) == ".mp4"
    assert media_extension("audio/x-m4a", header) == ".m4a"
    assert media_extension("audio/m4a", header) == ".m4a"


@pytest.mark.parametrize(
    ("mime", "header", "expected"),
    [
        ("video/mp4", b"\x00\x00\x00\x18ftypisom\x00\x00\x00\x00", (".m4a", "audio/mp4")),
        ("audio/m4a", b"\x00\x00\x00\x18ftypM4A \x00\x00\x00\x00", (".m4a", "audio/mp4")),
        ("audio/x-m4a", b"\x00\x00\x00\x18ftypiso4\x00\x00\x00\x00", (".m4a", "audio/mp4")),
        ("application/octet-stream", b"\x00\x00\x00\x18ftypmp42\x00\x00\x00\x00", (".m4a", "audio/mp4")),
        ("audio/mp3", b"ID3\x04\x00\x00", (".mp3", "audio/mpeg")),
        ("application/octet-stream", b"\xff\xfb\x90\x64\x00\x00", (".mp3", "audio/mpeg")),
        ("", b"ID3\x03\x00\x00", (".mp3", "audio/mpeg")),
    ],
)
def test_resolve_download_media_normalizes_bgm_types(mime, header, expected):
    assert resolve_download_media("audio_bgm", mime, header) == expected


def test_resolve_download_media_rejects_invalid_bgm_and_canonicalizes_stream_mime():
    for mime, header in (
        ("text/html", b"<html>"),
        ("application/octet-stream", b"<html>"),
        ("image/png", b"\x89PNG\r\n\x1a\n"),
    ):
        with pytest.raises(ValueError):
            resolve_download_media("audio_bgm", mime, header)
    assert canonical_mime_type(".m4a", "audio/m4a") == "audio/mp4"
    assert canonical_mime_type(".m4a", "audio/x-m4a") == "audio/mp4"
    assert canonical_mime_type(".m4a", "application/octet-stream") == "audio/mp4"
    assert canonical_mime_type(".mp3", "audio/mp3") == "audio/mpeg"
    assert canonical_mime_type(".mp3", None) == "audio/mpeg"


def test_dangerous_or_mismatched_media_and_stable_filenames():
    for mime, magic in (
        ("image/svg+xml", b"<svg"),
        ("text/html", b"<html"),
        ("image/png", b"<html"),
        ("image/svg+xml", b"RIFF\x00\x00\x00\x00WEBP"),
    ):
        with pytest.raises(ValueError):
            media_extension(mime, magic)
    assert asset_filename("image_slide", 7, ".webp") == "images/007.webp"
    assert asset_filename("live_photo_video", 7, ".mp4") == "images/007_live.mp4"
    assert asset_filename("cover_thumb", 0, ".webp") == "cover_thumb.webp"
    with pytest.raises(ValueError):
        asset_filename("live_photo_video", 7, ".mov")


async def test_atomic_stream_size_digest_and_failure_cleanup(tmp_path):
    library = LibraryLayout(tmp_path / "library")
    dest = library.work_dir("works/unknown/100", aweme_id="100") / "video.mp4"
    await write_atomic_bytes(dest, library.tmp_dir, b"previous")

    async def stream(fail=False):
        parts = list(library.tmp_dir.iterdir())
        assert len(parts) == 1 and parts[0].name.startswith("3_5_")
        yield b"hello "
        assert dest.read_bytes() == b"previous"
        if fail:
            raise OSError("Interrupted stream")
        yield b"world"

    for fail, size, error in ((True, 11, OSError), (False, 20, ValueError)):
        with pytest.raises(error):
            await write_stream(
                dest, library.tmp_dir, stream(fail), asset_id=3, task_id=5, expected_size=size
            )
        assert dest.read_bytes() == b"previous"
        assert list(library.tmp_dir.iterdir()) == []
    result = await write_stream(
        dest, library.tmp_dir, stream(), asset_id=3, task_id=5, expected_size=11
    )
    assert result.sha256 == hashlib.sha256(b"hello world").hexdigest()
    assert result.file_size_bytes == 11
    assert dest.read_bytes() == b"hello world"
    assert list(library.tmp_dir.iterdir()) == []


def test_no_clobber_when_hard_links_are_unsupported(tmp_path, monkeypatch):
    layout = LibraryLayout(tmp_path / "library")
    dest = layout.work_dir("works/unknown/12", aweme_id="12") / "raw_initial.json"

    def unsupported_link(*args, follow_symlinks):
        assert follow_symlinks is False
        raise OSError(errno.EOPNOTSUPP, "Hard links are unsupported")

    monkeypatch.setattr(atomic.os, "link", unsupported_link)
    assert write_bytes(dest, layout.tmp_dir, b"initial", replace=False)[0] is True
    assert write_bytes(dest, layout.tmp_dir, b"replacement", replace=False)[0] is False
    assert dest.read_bytes() == b"initial"

    def fail_copy(source, target):
        target.write(source.read(1))
        raise OSError(errno.ENOSPC, "No space left")

    monkeypatch.setattr(atomic.shutil, "copyfileobj", fail_copy)
    failed_dest = dest.with_name("failed.json")
    with pytest.raises(OSError, match="No space left"):
        write_bytes(failed_dest, layout.tmp_dir, b"partial", replace=False)
    assert not failed_dest.exists()
    assert list(layout.tmp_dir.iterdir()) == []


def test_hard_link_permission_error_falls_back_without_clobbering(tmp_path, monkeypatch):
    layout = LibraryLayout(tmp_path / "library")
    dest = layout.work_dir("works/unknown/12", aweme_id="12") / "raw_initial.json"

    def denied_link(*args, **kwargs):
        raise PermissionError(errno.EACCES, "Permission denied")

    monkeypatch.setattr(atomic.os, "link", denied_link)
    assert write_bytes(dest, layout.tmp_dir, b"initial", replace=False)[0]
    assert not write_bytes(dest, layout.tmp_dir, b"replacement", replace=False)[0]
    assert dest.read_bytes() == b"initial"


def test_cleanup_only_unreferenced_regular_parts(tmp_path):
    tmp_dir = tmp_path / ".tmp"
    tmp_dir.mkdir()
    keep = tmp_dir / "ongoing.part"
    keep.touch()
    (tmp_dir / "orphan.part").touch()
    (tmp_dir / "folder.part").mkdir()
    (tmp_dir / "other.bin").touch()
    (tmp_dir / "symlink.part").symlink_to(keep)
    assert cleanup_orphan_part_files(tmp_dir, {keep.name}) == 1
    assert {entry.name for entry in tmp_dir.iterdir()} == {
        "ongoing.part",
        "folder.part",
        "other.bin",
        "symlink.part",
    }


async def _generate(*args):
    process = await asyncio.create_subprocess_exec(
        "ffmpeg",
        "-v",
        "error",
        *args,
        stderr=asyncio.subprocess.PIPE,
    )
    _, stderr = await process.communicate()
    assert process.returncode == 0, stderr.decode()


async def test_probe_and_thumbnail_reject_symlink_escape(tmp_path):
    layout = LibraryLayout(tmp_path / "library")
    work_dir = layout.work_dir("works/unknown/12", aweme_id="12")
    work_dir.mkdir(parents=True)
    outside = tmp_path / "outside.png"
    outside.touch()
    cover = work_dir / "cover.png"
    cover.symlink_to(outside)
    with pytest.raises(ValueError, match="escapes"):
        await probe_media(cover)
    with pytest.raises(ValueError, match="escapes"):
        await generate_cover_thumbnail(cover, work_dir / "cover_thumb.webp", layout.tmp_dir)
    assert list(layout.tmp_dir.iterdir()) == []


async def test_probe_uses_audio_duration_when_video_duration_is_unavailable(tmp_path, monkeypatch):
    data = {
        "streams": [
            {"codec_type": "video", "duration": "N/A"},
            {"codec_type": "audio", "duration": "2.5"},
        ]
    }
    monkeypatch.setattr(media_probe, "_run", AsyncMock(return_value=json.dumps(data).encode()))
    path = tmp_path / "library/works/unknown/12/video.mp4"
    assert (await probe_media(path)).duration_ms == 2500


@pytest.mark.parametrize(("width", "thumbnail_width"), [(640, 480), (120, 120)])
async def test_real_ffprobe_and_webp_thumbnail(tmp_path, monkeypatch, width, thumbnail_width):
    library = LibraryLayout(tmp_path / "library:archive")
    work_dir = library.work_dir("works/unknown/123", aweme_id="123")
    work_dir.mkdir(parents=True)
    video = work_dir / "video.mp4"
    cover = work_dir / "cover.png"
    thumbnail = work_dir / "cover_thumb.webp"
    await _generate(
        "-f",
        "lavfi",
        "-i",
        "color=c=blue:s=64x32:r=10",
        "-f",
        "lavfi",
        "-i",
        "sine=frequency=440",
        "-t",
        "0.2",
        "-c:v",
        "libx264",
        "-c:a",
        "aac",
        str(video),
    )
    info = await probe_media(video)
    assert (info.width, info.height, info.video_codec, info.audio_codec, info.fps) == (
        64,
        32,
        "h264",
        "aac",
        10,
    )
    assert info.duration_ms == 200 and info.bitrate > 0 and not info.is_h265
    await _generate(
        "-f",
        "lavfi",
        "-i",
        f"color=c=blue:s={width}x40",
        "-frames:v",
        "1",
        "-threads",
        "1",
        str(cover),
    )
    run = media_probe._run

    async def check_thumbnail_prefix(*command, timeout):
        if command[0] == "ffmpeg":
            part = Path(command[-1])
            assert part.name.startswith("3_5_") and part.suffix == ".part"
        return await run(*command, timeout=timeout)

    monkeypatch.setattr(media_probe, "_run", check_thumbnail_prefix)
    result = await generate_cover_thumbnail(cover, thumbnail, library.tmp_dir, asset_id=3, task_id=5)
    data = thumbnail.read_bytes()
    assert result.sha256 == hashlib.sha256(data).hexdigest()
    assert result.file_size_bytes == len(data)
    assert media_extension("image/webp", data) == ".webp"
    image_info = await probe_media(thumbnail)
    assert (image_info.width, image_info.height) == (thumbnail_width, 30 if width == 640 else 40)
    assert list(library.tmp_dir.iterdir()) == []
