"""Filesystem operations for moving an archive and removing verified source files."""

import ctypes
import errno
import hashlib
import json
import os
import re
import stat
from collections.abc import Callable, Iterator
from contextlib import contextmanager, suppress
from dataclasses import dataclass
from pathlib import Path
from threading import Event
from uuid import uuid4

from app.storage.atomic import fsync_directory_best_effort
from app.storage.layout import LibraryLayout
from app.storage.paths import StoragePathError, open_storage_directory, physical_identity

CHUNK_SIZE = 1024 * 1024
MANIFEST_NAME = re.compile(r"mig_[1-9][0-9]{0,18}\.jsonl", re.ASCII)
_SHA256 = re.compile(r"[0-9a-f]{64}", re.ASCII)
_DIR_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
_FILE_FLAGS = os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW | os.O_CLOEXEC
_UNSAFE = {errno.ELOOP, errno.ENOTDIR, errno.EXDEV}
SPACE_ERRORS = frozenset({errno.ENOSPC, errno.EDQUOT})
_RENAME_UNSUPPORTED = {errno.EINVAL, errno.EOPNOTSUPP, errno.ENOSYS}
# Linux renameat2 preserves no-clobber publication on filesystems without hard links.
_renameat2 = getattr(ctypes.CDLL(None, use_errno=True), "renameat2", None)
if _renameat2 is not None:
    _renameat2.argtypes = [
        ctypes.c_int,
        ctypes.c_char_p,
        ctypes.c_int,
        ctypes.c_char_p,
        ctypes.c_uint,
    ]
    _renameat2.restype = ctypes.c_int
_RENAME_NOREPLACE = 1


class MigrationCanceled(Exception):
    pass


@dataclass(frozen=True)
class ArchiveFile:
    rel: str
    size: int
    sha256: str | None = None


def check_canceled(cancel: Event) -> None:
    if cancel.is_set():
        raise MigrationCanceled


def relative_parts(rel: str) -> list[str]:
    parts = rel.split("/")
    if (
        len(os.fsencode(rel)) > 4095
        or "\\" in rel
        or any(part in {"", ".", ".."} or len(os.fsencode(part)) > 255 for part in parts)
        or any(
            ord(char) < 32 or 127 <= ord(char) <= 159 or 0xD800 <= ord(char) <= 0xDFFF
            for char in rel
        )
        or parts[0].startswith(".")
    ):
        raise ValueError("Invalid archive path")
    return parts


@contextmanager
def _directory(root: int, parts: list[str], *, create: bool = False) -> Iterator[int]:
    fd = os.dup(root)
    device = os.fstat(fd).st_dev
    try:
        for part in parts:
            if create:
                try:
                    os.mkdir(part, dir_fd=fd)
                except FileExistsError:
                    pass
                else:
                    fsync_directory_best_effort(fd)
            child = os.open(part, _DIR_FLAGS, dir_fd=fd)
            os.close(fd)
            fd = child
            if os.fstat(fd).st_dev != device:
                raise OSError(errno.EXDEV, "Archive directory spans devices")
        yield fd
    finally:
        os.close(fd)


def prepare_target(path: Path) -> tuple[int, int]:
    with open_storage_directory(Path("/")) as root:
        fd = os.dup(root)
        try:
            for part in path.parts[1:]:
                with suppress(FileExistsError):
                    os.mkdir(part, dir_fd=fd)
                child = os.open(part, _DIR_FLAGS, dir_fd=fd)
                os.close(fd)
                fd = child
            for parts in ([".tmp", "imports"], ["works"]):
                with _directory(fd, parts, create=True) as child:
                    if not os.access(".", os.W_OK | os.X_OK, dir_fd=child, effective_ids=True):
                        raise PermissionError(
                            errno.EACCES, "Target archive directory is not writable"
                        )
            return physical_identity(os.fstat(fd))
        finally:
            os.close(fd)


@contextmanager
def regular_file(parent: int, name: str) -> Iterator:
    fd = os.open(name, _FILE_FLAGS, dir_fd=parent)
    with os.fdopen(fd, "rb") as file:
        info = os.fstat(file.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_dev != os.fstat(parent).st_dev:
            raise OSError(errno.EXDEV, "Expected a regular file on the archive filesystem")
        yield file, info


def _stat_file(root: int, rel: str) -> os.stat_result:
    parts = relative_parts(rel)
    with _directory(root, parts[:-1]) as parent:
        info = os.stat(parts[-1], dir_fd=parent, follow_symlinks=False)
        if not stat.S_ISREG(info.st_mode) or info.st_dev != os.fstat(parent).st_dev:
            raise OSError(errno.EXDEV, "Unsafe archive entry")
        return info


def bytes_to_copy(target: int, entries: list[ArchiveFile], cancel: Event) -> int:
    required = 0
    for entry in entries:
        check_canceled(cancel)
        try:
            existing = _stat_file(target, entry.rel)
        except OSError as exc:
            if exc.errno != errno.ENOENT and exc.errno not in _UNSAFE:
                raise
            required += entry.size
        else:
            if existing.st_size != entry.size:
                required += entry.size
    return required


def target_available_bytes(root: Path, identity: tuple[int, int]) -> int:
    with open_storage_directory(root) as fd:
        if physical_identity(os.fstat(fd)) != identity:
            raise StoragePathError("STORAGE_VOLUME_DETACHED", "Target archive changed")
        space = os.fstatvfs(fd)
        return space.f_bavail * space.f_frsize


def sample_matches(root: Path, samples: list[list[str]]) -> int:
    with open_storage_directory(root) as fd:

        def present(rel: str) -> bool:
            try:
                _stat_file(fd, rel)
            except (OSError, ValueError):
                return False
            return True

        return sum(bool(paths) and all(map(present, paths)) for paths in samples)


def _archive_directories(
    root: int, cancel: Event, unsafe: Callable[[str | None], None]
) -> Iterator[str]:
    try:
        with _directory(root, ["works"]) as works, os.scandir(works) as buckets:
            for bucket in buckets:
                check_canceled(cancel)
                if not re.fullmatch(r"[0-9]{4}-(0[1-9]|1[0-2])|unknown", bucket.name):
                    continue
                try:
                    with _directory(works, [bucket.name]) as month, os.scandir(month) as entries:
                        for entry in entries:
                            check_canceled(cancel)
                            rel = f"works/{bucket.name}/{entry.name}"
                            try:
                                # Validate the stable month and both remote and offline work IDs.
                                validate_work_directory(rel, entry.name)
                            except ValueError:
                                continue
                            if entry.is_dir(follow_symlinks=False):
                                yield rel
                            else:
                                unsafe(rel)
                except OSError as exc:
                    if exc.errno not in _UNSAFE:
                        raise
                    unsafe(f"works/{bucket.name}")
    except FileNotFoundError:
        return
    except OSError as exc:
        if exc.errno not in _UNSAFE:
            raise
        unsafe("works")


def validate_work_directory(rel: str, aweme_id: str) -> None:
    parts = relative_parts(rel)
    if (
        len(parts) != 3
        or LibraryLayout.compute_work_rel_dir(aweme_id, None).split("/")[-1] != parts[2]
    ):
        raise ValueError("Invalid work directory")
    if parts[0] != "works" or not re.fullmatch(r"[0-9]{4}-(0[1-9]|1[0-2])|unknown", parts[1]):
        raise ValueError("Invalid work directory")


def _walk_files(
    parent: int,
    rel: str,
    cancel: Event,
    unsafe: Callable[[str | None], None],
) -> Iterator[ArchiveFile]:
    with os.scandir(parent) as entries:
        for entry in entries:
            check_canceled(cancel)
            child = f"{rel}/{entry.name}"
            try:
                relative_parts(child)
            except ValueError:
                unsafe(None)
                continue
            info = entry.stat(follow_symlinks=False)
            if info.st_dev != os.fstat(parent).st_dev:
                unsafe(child)
            elif stat.S_ISREG(info.st_mode):
                yield ArchiveFile(child, info.st_size)
            elif stat.S_ISDIR(info.st_mode):
                with _directory(parent, [entry.name]) as directory:
                    yield from _walk_files(directory, child, cancel, unsafe)
            else:
                unsafe(child)


def scan_source(
    root: int,
    works: dict[str, dict[str, str | None]],
    covers: list[str],
    cancel: Event,
    fail: Callable[[str, str | None, str], None],
) -> tuple[dict[str, list[ArchiveFile]], int]:
    def unsafe(rel: str | None) -> None:
        fail("UNSAFE_SOURCE_ENTRY", rel, "Archive entry is not a safe regular file or directory")

    disk_dirs = set(_archive_directories(root, cancel, unsafe))
    groups = {}
    for directory in sorted(works.keys() | disk_dirs):
        check_canceled(cancel)
        expected = works.get(directory, {})
        found = {}
        try:
            with _directory(root, relative_parts(directory)) as fd:
                found = {file.rel: file for file in _walk_files(fd, directory, cancel, unsafe)}
        except FileNotFoundError:
            pass
        except OSError as exc:
            if exc.errno not in _UNSAFE:
                raise
            unsafe(directory)
        for rel in expected.keys() - found.keys():
            fail("SOURCE_FILE_MISSING", rel, "Expected archive file is missing")
        if found or expected or directory in disk_dirs:
            groups[directory] = [
                ArchiveFile(rel, file.size, expected.get(rel))
                for rel, file in sorted(found.items())
            ]
    extras = []
    for rel in covers:
        check_canceled(cancel)
        try:
            info = _stat_file(root, rel)
        except FileNotFoundError:
            fail("SOURCE_FILE_MISSING", rel, "Expected collection cover is missing")
        except (ValueError, OSError) as exc:
            if isinstance(exc, OSError) and exc.errno not in _UNSAFE:
                raise
            unsafe(None if isinstance(exc, ValueError) else rel)
        else:
            extras.append(ArchiveFile(rel, info.st_size))
    if extras:
        groups[""] = extras
    return groups, len(disk_dirs - works.keys())


def _hash_file(source, cancel: Event, target=None) -> str:
    digest = hashlib.sha256()
    while True:
        check_canceled(cancel)
        chunk = source.read(CHUNK_SIZE)
        if not chunk:
            return digest.hexdigest()
        digest.update(chunk)
        if target is not None:
            target.write(chunk)


def _unchanged(before: os.stat_result, after: os.stat_result) -> bool:
    return (
        before.st_dev,
        before.st_ino,
        before.st_size,
        before.st_mtime_ns,
        before.st_ctime_ns,
    ) == (
        after.st_dev,
        after.st_ino,
        after.st_size,
        after.st_mtime_ns,
        after.st_ctime_ns,
    )


def _check_source(source, before: os.stat_result, entry: ArchiveFile, digest: str) -> None:
    if entry.size != before.st_size or not _unchanged(before, os.fstat(source.fileno())):
        raise StoragePathError("SOURCE_FILE_CHANGED", "Source file changed while it was read")
    if entry.sha256 is not None and digest != entry.sha256:
        raise StoragePathError(
            "SOURCE_CHECKSUM_MISMATCH", "Archived checksum differs from the source file"
        )


def _existing_target(parent: int, name: str, cancel: Event) -> tuple[int, str | None] | None:
    try:
        with regular_file(parent, name) as (file, info):
            digest = _hash_file(file, cancel)
            if _unchanged(info, os.fstat(file.fileno())):
                return info.st_size, digest
            return info.st_size, None
    except FileNotFoundError:
        return None
    except OSError as exc:
        if exc.errno not in _UNSAFE:
            raise
        return -1, None


def _try_rename_staged(staging: int, part: str, dst: int, name: str) -> bool:
    if _renameat2 is None:
        return False
    if _renameat2(staging, os.fsencode(part), dst, os.fsencode(name), _RENAME_NOREPLACE) == 0:
        return True
    code = ctypes.get_errno()
    if code in _RENAME_UNSUPPORTED:
        return False
    raise OSError(code, os.strerror(code))


def _verify_copy(parent: int, name: str, entry: ArchiveFile, digest: str, cancel: Event) -> None:
    with regular_file(parent, name) as (file, info):
        if info.st_size != entry.size or _hash_file(file, cancel) != digest:
            raise StoragePathError("READBACK_CHECKSUM_MISMATCH", "Target readback checksum differs")


def _copy_exclusively(
    source, info, dst: int, name: str, entry: ArchiveFile, digest: str,
    verify_readback: bool, cancel: Event,
) -> None:
    source.seek(0)
    fd = os.open(
        name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600,
        dir_fd=dst,
    )
    try:
        with os.fdopen(fd, "wb") as file:
            actual = _hash_file(source, cancel, file)
            _check_source(source, info, entry, actual)
            if actual != digest:
                raise StoragePathError("SOURCE_FILE_CHANGED", "Source file changed while it was read")
            file.flush()
            os.fsync(file.fileno())
            if verify_readback and hasattr(os, "posix_fadvise"):
                with suppress(OSError):
                    os.posix_fadvise(file.fileno(), 0, 0, os.POSIX_FADV_DONTNEED)
        if verify_readback:
            _verify_copy(dst, name, entry, digest, cancel)
        check_canceled(cancel)
        fsync_directory_best_effort(dst)
    except BaseException:
        with suppress(OSError):
            os.unlink(name, dir_fd=dst)
        raise


def copy_file(
    source: int,
    target: int,
    staging: int,
    entry: ArchiveFile,
    *,
    migration_id: int,
    hardlink: bool,
    verify_readback: bool,
    cancel: Event,
) -> tuple[str, bool]:
    parts = relative_parts(entry.rel)
    name = parts[-1]
    try:
        with _directory(source, parts[:-1]) as src, regular_file(src, name) as (file, info):
            try:
                with _directory(target, parts[:-1], create=True) as dst:
                    return _copy_file(
                        file,
                        info,
                        dst,
                        staging,
                        name,
                        entry,
                        migration_id,
                        hardlink,
                        verify_readback,
                        cancel,
                    )
            except OSError as exc:
                if exc.errno in _UNSAFE:
                    raise StoragePathError(
                        "TARGET_FILE_CONFLICT", "Unsafe target archive entry"
                    ) from None
                raise
    except FileNotFoundError:
        raise StoragePathError("SOURCE_FILE_MISSING", "Expected archive file is missing") from None
    except OSError as exc:
        if exc.errno in _UNSAFE:
            raise StoragePathError("UNSAFE_SOURCE_ENTRY", "Unsafe source archive entry") from None
        raise


def _copy_file(
    source,
    info,
    dst: int,
    staging: int,
    name: str,
    entry: ArchiveFile,
    migration_id: int,
    hardlink: bool,
    verify_readback: bool,
    cancel: Event,
) -> tuple[str, bool]:
    existing = _existing_target(dst, name, cancel)
    if existing is not None:
        digest = _hash_file(source, cancel)
        _check_source(source, info, entry, digest)
        if existing != (entry.size, digest):
            raise StoragePathError("TARGET_FILE_CONFLICT", "Target file has different content")
        return digest, False
    part = f"mig_{migration_id}_{uuid4().hex}.part"
    fd = os.open(
        part,
        os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC,
        0o600,
        dir_fd=staging,
    )
    try:
        with os.fdopen(fd, "wb") as temp:
            digest = _hash_file(source, cancel, temp)
            _check_source(source, info, entry, digest)
            temp.flush()
            os.fsync(temp.fileno())
            if verify_readback and hasattr(os, "posix_fadvise"):
                with suppress(OSError):
                    os.posix_fadvise(temp.fileno(), 0, 0, os.POSIX_FADV_DONTNEED)
        if verify_readback:
            _verify_copy(staging, part, entry, digest, cancel)
        check_canceled(cancel)
        try:
            if hardlink:
                os.link(part, name, src_dir_fd=staging, dst_dir_fd=dst, follow_symlinks=False)
            elif not _try_rename_staged(staging, part, dst, name):
                # Reuse the staged file's space on filesystems without no-replace publication.
                os.unlink(part, dir_fd=staging)
                _copy_exclusively(source, info, dst, name, entry, digest, verify_readback, cancel)
                return digest, True
        except FileExistsError:
            raise StoragePathError(
                "TARGET_FILE_CONFLICT", "A target file appeared during copying"
            ) from None
        fsync_directory_best_effort(dst)
        return digest, True
    finally:
        with suppress(FileNotFoundError):
            os.unlink(part, dir_fd=staging)


@contextmanager
def open_manifest(path: Path, *, create: bool = False) -> Iterator:
    if create:
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with open_storage_directory(path.parent) as parent:
        if create:
            fd = os.open(
                path.name, os.O_RDWR | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC,
                0o600, dir_fd=parent,
            )
            with os.fdopen(fd, "w+b") as file:
                yield file
        else:
            with regular_file(parent, path.name) as (file, _):
                yield file


def remove_manifest(path: Path) -> None:
    with suppress(FileNotFoundError), open_storage_directory(path.parent) as parent:
        os.unlink(path.name, dir_fd=parent)


def append_manifest(file, entry: ArchiveFile, digest: str) -> None:
    file.write(
        json.dumps({"rel": entry.rel, "size": entry.size, "sha256": digest}).encode() + b"\n"
    )


def seal_manifest(file) -> str:
    file.flush()
    os.fsync(file.fileno())
    file.seek(0)
    return hashlib.file_digest(file, "sha256").hexdigest()


def _manifest_entries(file, cancel: Event) -> Iterator[ArchiveFile]:
    while line := file.readline(32 * 1024):
        check_canceled(cancel)
        if not line.endswith(b"\n"):
            raise ValueError("Invalid manifest line")
        item = json.loads(line)
        if not isinstance(item, dict) or set(item) != {"rel", "size", "sha256"}:
            raise ValueError("Invalid manifest entry")
        rel, size, digest = item["rel"], item["size"], item["sha256"]
        if not isinstance(rel, str) or type(size) is not int or size < 0:
            raise ValueError("Invalid manifest entry")
        parts = relative_parts(rel)
        if parts[0] == "works":
            if len(parts) < 4:
                raise ValueError("Invalid manifest entry")
            validate_work_directory("/".join(parts[:3]), parts[2])
        if not isinstance(digest, str) or not _SHA256.fullmatch(digest):
            raise ValueError("Invalid manifest digest")
        yield ArchiveFile(rel, size, digest)


def verified_manifest(path: Path, digest: str, cancel: Event) -> list[ArchiveFile]:
    try:
        with open_manifest(path) as file:
            if _hash_file(file, cancel) != digest:
                raise ValueError("Manifest checksum differs")
            file.seek(0)
            return list(_manifest_entries(file, cancel))
    except (ValueError, OSError, RecursionError):
        raise StoragePathError(
            "STORAGE_MANIFEST_INVALID", "Migration manifest is missing or invalid"
        ) from None


def cleanup_file(source: int, target: int, entry: ArchiveFile, cancel: Event) -> str:
    parts = relative_parts(entry.rel)
    try:
        if _stat_file(source, entry.rel).st_size != entry.size:
            return "skipped"
    except FileNotFoundError:
        return "absent"
    except OSError as exc:
        if exc.errno not in _UNSAFE:
            raise
        return "skipped"
    try:
        with (
            _directory(target, parts[:-1]) as parent,
            regular_file(parent, parts[-1]) as (file, info),
        ):
            if info.st_size != entry.size or _hash_file(file, cancel) != entry.sha256:
                return "skipped"
    except (FileNotFoundError, NotADirectoryError):
        return "skipped"
    with ExitSource(source, parts, entry, cancel) as outcome:
        if outcome != "deleted":
            return outcome
    for depth in range(len(parts) - 1, 0, -1):
        try:
            with _directory(source, parts[: depth - 1]) as parent:
                os.rmdir(parts[depth - 1], dir_fd=parent)
                fsync_directory_best_effort(parent)
        except FileNotFoundError:
            continue
        except OSError as exc:
            if exc.errno not in {errno.ENOTEMPTY, errno.EEXIST}:
                raise
            break
    return "deleted"


@contextmanager
def ExitSource(source: int, parts: list[str], entry: ArchiveFile, cancel: Event) -> Iterator[str]:
    try:
        with (
            _directory(source, parts[:-1]) as parent,
            regular_file(parent, parts[-1]) as (file, info),
        ):
            if info.st_size != entry.size or _hash_file(file, cancel) != entry.sha256:
                outcome = "skipped"
            else:
                after = os.stat(parts[-1], dir_fd=parent, follow_symlinks=False)
                check_canceled(cancel)
                if not _unchanged(info, after):
                    outcome = "skipped"
                else:
                    os.unlink(parts[-1], dir_fd=parent)
                    fsync_directory_best_effort(parent)
                    outcome = "deleted"
    except FileNotFoundError:
        outcome = "absent"
    except OSError as exc:
        if exc.errno not in _UNSAFE:
            raise
        outcome = "skipped"
    yield outcome


@contextmanager
def staging_directory(root: int) -> Iterator[int]:
    with _directory(root, [".tmp"]) as fd:
        yield fd


def create_archive_directory(root: int, rel: str) -> None:
    with _directory(root, relative_parts(rel), create=True):
        pass


def remove_migration_parts(root: Path, migration_id: int) -> None:
    with suppress(OSError), open_storage_directory(root) as fd, staging_directory(fd) as staging:
        prefix = f"mig_{migration_id}_"
        with os.scandir(staging) as entries:
            for entry in entries:
                if (
                    entry.name.startswith(prefix)
                    and entry.name.endswith(".part")
                    and entry.is_file(follow_symlinks=False)
                ):
                    with suppress(OSError):
                        os.unlink(entry.name, dir_fd=staging)
