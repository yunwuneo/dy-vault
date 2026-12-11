from __future__ import annotations

import os
import stat
import time
import unicodedata
from collections.abc import Callable, Iterator
from contextlib import ExitStack, contextmanager, suppress
from itertools import islice
from pathlib import Path, PureWindowsPath
from typing import BinaryIO

from app.importers.models import ScanResult, SourceError, SourceFile
from app.storage.layout import LibraryLayout, validate_import_blob_name

_DIR_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
_FILE_FLAGS = os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW | os.O_CLOEXEC
_IGNORED = {".ds_store", "thumbs.db", "desktop.ini", "@eadir", "#recycle", ".git"}
_BROWSE_MAX_ENTRIES = 10_000
_BROWSE_MAX_CHILDREN = 1_000
_BROWSE_MAX_DIRECTORIES = 200
_BROWSE_TIMEOUT_SECONDS = 2.0


def validate_relative_path(value: str, *, allow_root: bool = False) -> str:
    if allow_root and value == "":
        return value
    if (
        not value
        or len(value) > 1024
        or "\\" in value
        or PureWindowsPath(value).drive
        or any(unicodedata.category(char) in {"Cc", "Cs"} for char in value)
    ):
        raise ValueError("Invalid relative source path")
    parts = value.split("/")
    if len(parts) > 16 or any(
        part in {"", ".", ".."} or len(part.encode()) > 255 or PureWindowsPath(part).drive
        for part in parts
    ):
        raise ValueError("Invalid relative source path")
    return value


def ignored_name(name: str) -> bool:
    return name.lower() in _IGNORED or name.startswith("._")


@contextmanager
def _directory(parent: int, parts: tuple[str, ...], device: int | None) -> Iterator[int]:
    fd = os.dup(parent)
    try:
        for part in parts:
            child = os.open(part, _DIR_FLAGS, dir_fd=fd)
            os.close(fd)
            fd = child
            if device is not None and os.fstat(fd).st_dev != device:
                raise SourceError("CROSS_DEVICE_SKIPPED", "Source crosses the import filesystem")
        yield fd
    finally:
        os.close(fd)


@contextmanager
def _absolute_directory(path: Path) -> Iterator[int]:
    start = os.open("/", _DIR_FLAGS)
    try:
        with _directory(start, path.parts[1:], None) as fd:
            yield fd
    finally:
        os.close(start)


def _file_identity(info: os.stat_result) -> tuple[int, int, int, int, int]:
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns


def _check_regular(info: os.stat_result, device: int) -> None:
    if not stat.S_ISREG(info.st_mode):
        raise SourceError("SPECIAL_FILE_SKIPPED", "Source is not a regular file")
    if info.st_dev != device:
        raise SourceError("CROSS_DEVICE_SKIPPED", "Source crosses the import filesystem")
    if info.st_nlink != 1:
        raise SourceError("HARDLINK_SKIPPED", "Source file has multiple hard links")


class SourceReader:
    def __init__(self, root: Path):
        self.root = root

    def location(self, file: SourceFile) -> str:
        return validate_relative_path(file.rel_path)

    @contextmanager
    def open(self, file: SourceFile) -> Iterator[BinaryIO]:
        parts = self.location(file).split("/")
        with ExitStack() as stack:
            try:
                root = stack.enter_context(_absolute_directory(self.root))
                device = os.fstat(root).st_dev
                directory = stack.enter_context(_directory(root, tuple(parts[:-1]), device))
                fd = os.open(parts[-1], _FILE_FLAGS, dir_fd=directory)
                try:
                    stream = os.fdopen(fd, "rb")
                except BaseException:
                    with suppress(OSError):
                        os.close(fd)
                    raise
                stack.enter_context(stream)
                self._check_identity(stream, file, device)
            except (SourceError, OSError, ValueError):
                raise SourceError(
                    "SOURCE_FILE_CHANGED", "Source file changed since inspection"
                ) from None
            yield stream
            try:
                self._check_identity(stream, file, device)
            except (SourceError, OSError, ValueError):
                raise SourceError(
                    "SOURCE_FILE_CHANGED", "Source file changed during reading"
                ) from None

    @staticmethod
    def _check_identity(stream: BinaryIO, file: SourceFile, device: int) -> None:
        current = os.fstat(stream.fileno())
        _check_regular(current, device)
        if _file_identity(current)[:4] != file.identity or (
            file.ctime_ns is not None and current.st_ctime_ns != file.ctime_ns
        ):
            raise ValueError("Source identity changed")


class DirectorySourceReader(SourceReader):
    @property
    def enabled(self) -> bool:
        try:
            with _absolute_directory(self.root):
                return True
        except OSError:
            return False

    @contextmanager
    def _open_subpath(self, subpath: str) -> Iterator[tuple[int, int]]:
        parts = tuple(filter(None, validate_relative_path(subpath, allow_root=True).split("/")))
        with ExitStack() as stack:
            try:
                root = stack.enter_context(_absolute_directory(self.root))
                device = os.fstat(root).st_dev
                fd = stack.enter_context(_directory(root, parts, device))
            except (OSError, SourceError):
                raise SourceError(
                    "DIRECTORY_UNAVAILABLE", "Cannot open the requested import directory"
                ) from None
            yield fd, device

    def validate_directory(self, subpath: str) -> None:
        with self._open_subpath(subpath):
            pass

    def browse(self, subpath: str) -> tuple[list[dict], int]:
        deadline = time.monotonic() + _BROWSE_TIMEOUT_SECONDS
        with self._open_subpath(subpath) as (fd, device), os.scandir(fd) as entries:
            result = []
            direct_file_count = 0
            for entry in islice(entries, _BROWSE_MAX_ENTRIES):
                if time.monotonic() >= deadline:
                    break
                if entry.name.startswith(".") or ignored_name(entry.name):
                    continue
                try:
                    if not entry.is_dir(follow_symlinks=False):
                        info = entry.stat(follow_symlinks=False)
                        if info.st_dev == device and stat.S_ISREG(info.st_mode) and info.st_nlink == 1:
                            direct_file_count += 1
                        continue
                    if len(result) >= _BROWSE_MAX_DIRECTORIES:
                        continue
                    child_path = validate_relative_path(
                        "/".join(filter(None, (subpath, entry.name)))
                    )
                    with (
                        _directory(fd, (entry.name,), device) as child,
                        os.scandir(child) as children,
                    ):
                        files = dirs = 0
                        for item in islice(children, _BROWSE_MAX_CHILDREN):
                            if time.monotonic() >= deadline:
                                break
                            if item.name.startswith(".") or ignored_name(item.name):
                                continue
                            info = item.stat(follow_symlinks=False)
                            if info.st_dev == device:
                                files += stat.S_ISREG(info.st_mode) and info.st_nlink == 1
                                dirs += stat.S_ISDIR(info.st_mode)
                except (OSError, ValueError, SourceError):
                    continue
                result.append(
                    {
                        "name": entry.name,
                        "subpath": child_path,
                        "direct_file_count": files,
                        "direct_subdir_count": dirs,
                    }
                )
            return sorted(result, key=lambda item: (item["name"].casefold(), item["name"])), direct_file_count

    def scan(
        self,
        subpath: str,
        *,
        recursive: bool,
        max_depth: int,
        max_entries: int,
        max_files: int,
        deadline: float,
        canceled: Callable[[], bool],
    ) -> ScanResult:
        result = ScanResult()

        def walk(fd: int, device: int, prefix: str, depth: int) -> bool:
            with os.scandir(fd) as entries:
                for entry in entries:
                    if canceled():
                        return False
                    if time.monotonic() >= deadline:
                        result.truncation_reason = "SCAN_TIMEOUT"
                        return False
                    if result.entries >= max_entries:
                        result.truncation_reason = "MAX_ENTRIES"
                        return False
                    result.entries += 1
                    if ignored_name(entry.name):
                        result.ignored += 1
                        continue
                    try:
                        rel_path = validate_relative_path(
                            "/".join(filter(None, (prefix, entry.name)))
                        )
                        info = entry.stat(follow_symlinks=False)
                        if stat.S_ISDIR(info.st_mode):
                            if recursive and depth < max_depth and len(rel_path.split("/")) < 16:
                                with _directory(fd, (entry.name,), device) as child:
                                    if not walk(child, device, rel_path, depth + 1):
                                        return False
                            elif recursive:
                                result.truncation_reason = "MAX_DEPTH"
                            continue
                        if result.scanned_files >= max_files:
                            result.truncation_reason = "MAX_FILES"
                            return False
                        result.scanned_files += 1
                        _check_regular(info, device)
                        desc = os.open(entry.name, _FILE_FLAGS, dir_fd=fd)
                        try:
                            opened = os.fstat(desc)
                            _check_regular(opened, device)
                            if _file_identity(opened) != _file_identity(info):
                                raise SourceError(
                                    "SOURCE_FILE_CHANGED", "Source changed during scan"
                                )
                            result.files.append(SourceFile(rel_path, *_file_identity(opened)))
                        finally:
                            os.close(desc)
                    except SourceError as exc:
                        result.warnings.add(exc.code)
                        result.ignored += 1
                    except (OSError, ValueError):
                        result.ignored += 1
                        result.warnings.add("UNREADABLE_SOURCE_SKIPPED")
            return True

        with self._open_subpath(subpath) as (fd, device):
            walk(fd, device, subpath, 1)
        return result


class StagingSourceReader(SourceReader):
    def __init__(self, layout: LibraryLayout, batch_id: int):
        super().__init__(layout.import_batch_dir(batch_id))
        self.layout, self.batch_id = layout, batch_id

    def location(self, file: SourceFile) -> str:
        return validate_import_blob_name(file.blob_name or "")

    def collect(self, records) -> ScanResult:
        result = ScanResult()
        with _absolute_directory(self.root) as root:
            device = os.fstat(root).st_dev
            for record in records:
                result.entries += 1
                result.scanned_files += 1
                try:
                    fd = os.open(
                        validate_import_blob_name(record.blob_name), _FILE_FLAGS, dir_fd=root
                    )
                    try:
                        info = os.fstat(fd)
                        _check_regular(info, device)
                        if info.st_size != record.file_size_bytes:
                            raise ValueError("Staging file size changed")
                        result.files.append(
                            SourceFile(
                                record.rel_path,
                                *_file_identity(info),
                                blob_name=record.blob_name,
                            )
                        )
                    finally:
                        os.close(fd)
                except (SourceError, OSError, ValueError):
                    result.ignored += 1
                    result.warnings.add("SOURCE_FILE_CHANGED")
        return result

    @contextmanager
    def open_staging(self, *, create: bool = False) -> Iterator[int]:
        name = str(self.batch_id)
        with _absolute_directory(self.layout.import_tmp_dir) as root:
            if create:
                with suppress(FileExistsError):
                    os.mkdir(name, mode=0o700, dir_fd=root)
            with _directory(root, (name,), os.fstat(root).st_dev) as fd:
                yield fd


def cleanup_staging(layout: LibraryLayout, kept: dict[int, set[str]], *, sweep: bool) -> None:
    with _absolute_directory(layout.import_tmp_dir) as root, os.scandir(root) as entries:
        device = os.fstat(root).st_dev
        for entry in entries:
            if not entry.name.isascii() or not entry.name.isdecimal() or len(entry.name) > 19:
                continue
            batch_id = int(entry.name)
            if str(batch_id) != entry.name or not 1 <= batch_id < 2**63:
                continue
            try:
                info = entry.stat(follow_symlinks=False)
                if stat.S_ISLNK(info.st_mode):
                    os.unlink(entry.name, dir_fd=root)
                elif stat.S_ISDIR(info.st_mode) and info.st_dev == device:
                    blobs = kept.get(batch_id)
                    if blobs is None:
                        _remove_staging_tree(root, entry.name, device)
                    elif sweep:
                        with (
                            _directory(root, (entry.name,), device) as fd,
                            os.scandir(fd) as staged,
                        ):
                            for blob in staged:
                                if blob.name not in blobs and not blob.is_dir(
                                    follow_symlinks=False
                                ):
                                    os.unlink(blob.name, dir_fd=fd)
            except FileNotFoundError:
                continue


def _remove_staging_tree(parent: int, name: str, device: int) -> None:
    # Staging directories contain flat server-named blobs. Do not traverse unknown
    # subdirectories, which could include a mounted filesystem.
    with _directory(parent, (name,), device) as fd, os.scandir(fd) as blobs:
        for blob in blobs:
            if not blob.is_dir(follow_symlinks=False):
                os.unlink(blob.name, dir_fd=fd)
    with suppress(OSError):
        os.rmdir(name, dir_fd=parent)


def remove_staging_batch(layout: LibraryLayout, batch_id: int) -> None:
    with _absolute_directory(layout.import_tmp_dir) as root:
        name = str(batch_id)
        with suppress(FileNotFoundError):
            info = os.stat(name, dir_fd=root, follow_symlinks=False)
            if stat.S_ISLNK(info.st_mode):
                os.unlink(name, dir_fd=root)
            elif stat.S_ISDIR(info.st_mode) and info.st_dev == os.fstat(root).st_dev:
                _remove_staging_tree(root, name, info.st_dev)
