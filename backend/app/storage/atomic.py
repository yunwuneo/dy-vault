from __future__ import annotations

import asyncio
import errno
import hashlib
import os
import re
import shutil
from collections.abc import AsyncIterable, Callable, Iterator
from contextlib import contextmanager, suppress
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO, TypeVar
from uuid import uuid4

from app.storage.layout import LibraryLayout

_PREFIX = re.compile(r"[A-Za-z0-9_-]{1,96}")
_LINK_UNSUPPORTED = frozenset({errno.EOPNOTSUPP, errno.ENOSYS, errno.EPERM, errno.EINVAL, errno.EACCES})
T = TypeVar("T")


@dataclass(frozen=True)
class AtomicWriteResult:
    sha256: str
    file_size_bytes: int


async def run_file_io(action: Callable[..., T], *args, **kwargs) -> T:
    """Let an in-flight filesystem operation finish before cancellation unwinds its owner."""
    task = asyncio.create_task(asyncio.to_thread(action, *args, **kwargs))
    try:
        return await asyncio.shield(task)
    except asyncio.CancelledError:
        with suppress(Exception):
            await task
        raise


@contextmanager
def staged_file(
    tmp_dir: Path,
    *,
    prefix: str,
    asset_id: int | None = None,
    task_id: int | None = None,
) -> Iterator[tuple[LibraryLayout, Path]]:
    if asset_id is not None or task_id is not None:
        if asset_id is None or task_id is None or min(asset_id, task_id) < 1:
            raise ValueError("Both asset_id and task_id are required")
        prefix = f"{asset_id}_{task_id}"
    if not _PREFIX.fullmatch(prefix):
        raise ValueError("Invalid temporary file prefix")
    layout = LibraryLayout(tmp_dir.parent)
    if layout.root / tmp_dir.name != layout.tmp_dir:
        raise ValueError("Temporary files require the library .tmp directory")
    layout.tmp_dir.mkdir(parents=True, exist_ok=True)
    part = layout.tmp_dir / f"{prefix}_{uuid4().hex}.part"
    # Reserve the pathname before handing it to ffmpeg or opening it for writing.
    descriptor = os.open(part, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o666)
    os.close(descriptor)
    try:
        yield layout, part
    finally:
        part.unlink(missing_ok=True)


def fsync_directory_best_effort(target: int | Path) -> None:
    fd = target if isinstance(target, int) else os.open(target, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    except OSError as exc:
        if exc.errno not in {errno.EINVAL, errno.EOPNOTSUPP, errno.ENOSYS}:
            raise
    finally:
        if not isinstance(target, int):
            os.close(fd)


def publish_staged_file(
    layout: LibraryLayout,
    part: Path,
    destination: Path,
    *,
    replace: bool = True,
) -> bool:
    if part.absolute().parent != layout.tmp_dir or part.suffix != ".part" or part.is_symlink():
        raise ValueError("Expected an archive temporary file")
    destination = layout.work_file(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)
    if replace:
        os.replace(part, destination)
    else:
        try:
            # Atomic no-clobber publication across processes on the same volume.
            os.link(part, destination, follow_symlinks=False)
        except FileExistsError:
            return False
        except OSError as exc:
            if exc.errno not in _LINK_UNSUPPORTED:
                raise
            try:
                fd = os.open(
                    destination, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o666
                )
            except FileExistsError:
                return False
            try:
                with os.fdopen(fd, "wb") as target, part.open("rb") as source:
                    shutil.copyfileobj(source, target)
                    _flush_file(target)
            except BaseException as exc:
                try:
                    destination.unlink(missing_ok=True)
                except OSError as cleanup_error:
                    exc.add_note(f"Could not remove the incomplete archive file ({cleanup_error})")
                raise
    fsync_directory_best_effort(destination.parent)
    return True


def _flush_file(file: BinaryIO) -> None:
    file.flush()
    os.fsync(file.fileno())


def write_bytes(
    destination: Path,
    tmp_dir: Path,
    data: bytes,
    *,
    prefix: str = "archive",
    replace: bool = True,
) -> tuple[bool, AtomicWriteResult]:
    with staged_file(tmp_dir, prefix=prefix) as (layout, part):
        layout.work_file(destination)
        with part.open("wb") as file:
            file.write(data)
            _flush_file(file)
        result = AtomicWriteResult(hashlib.sha256(data).hexdigest(), len(data))
        return publish_staged_file(layout, part, destination, replace=replace), result


async def write_atomic_bytes(
    destination: Path,
    tmp_dir: Path,
    data: bytes,
    *,
    prefix: str = "archive",
) -> AtomicWriteResult:
    _, result = await run_file_io(write_bytes, destination, tmp_dir, data, prefix=prefix)
    return result


async def write_stream(
    destination: Path,
    tmp_dir: Path,
    chunks: AsyncIterable[bytes],
    *,
    prefix: str = "archive",
    asset_id: int | None = None,
    task_id: int | None = None,
    expected_size: int | None = None,
) -> AtomicWriteResult:
    with staged_file(tmp_dir, prefix=prefix, asset_id=asset_id, task_id=task_id) as (layout, part):
        layout.work_file(destination)
        size = 0
        digest = hashlib.sha256()
        with part.open("wb") as file:
            async for chunk in chunks:
                await run_file_io(file.write, chunk)
                size += len(chunk)
                digest.update(chunk)
            if size == 0 or expected_size is not None and size != expected_size:
                raise ValueError("File size does not match a nonempty download")
            await run_file_io(_flush_file, file)
        await run_file_io(publish_staged_file, layout, part, destination)
    return AtomicWriteResult(digest.hexdigest(), size)


def inspect_staged_file(part: Path) -> AtomicWriteResult:
    with part.open("rb") as file:
        size = os.fstat(file.fileno()).st_size
        if size == 0:
            raise ValueError("Generated media is empty")
        digest = hashlib.file_digest(file, "sha256").hexdigest()
        os.fsync(file.fileno())
    return AtomicWriteResult(digest, size)


def cleanup_orphan_part_files(
    tmp_dir: Path, active_prefixes: set[str] | None = None, *, prefix: str | None = None,
) -> int:
    if tmp_dir.is_symlink() or not tmp_dir.is_dir():
        return 0
    active = active_prefixes or set()
    prefixes = tuple(name if name.endswith("_") else f"{name}_" for name in active)
    removed = 0
    with os.scandir(tmp_dir) as entries:
        for entry in entries:
            if (
                not entry.name.endswith(".part")
                or prefix is not None and not entry.name.startswith(prefix)
                or entry.name in active
                or entry.name.startswith(prefixes)
            ):
                continue
            if entry.is_file(follow_symlinks=False):
                try:
                    os.unlink(entry.path)
                except FileNotFoundError:
                    continue
                removed += 1
    return removed
