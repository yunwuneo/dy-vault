"""Filesystem discovery and probes. Call from the storage probe executor."""

import errno
import json
import os
import re
import shutil
import stat
import unicodedata
from collections.abc import Collection, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path, PureWindowsPath
from time import monotonic
from uuid import UUID, uuid4

from app.storage.atomic import _LINK_UNSUPPORTED, fsync_directory_best_effort
from app.storage.layout import validate_archive_work_id

VAULT_MARKER_NAME = ".dy-vault-library.json"
_MOUNTINFO = Path("/proc/self/mountinfo")
_MOUNTS = Path("/proc/mounts")
_SYSTEM_PREFIXES = frozenset(
    {"proc", "sys", "dev", "etc", "root", "boot", "bin", "sbin", "usr", "lib", "lib64"}
)
_MEMORY_FS = frozenset({"tmpfs", "devtmpfs", "ramfs"})
_PSEUDO_FS = _MEMORY_FS | {
    "proc",
    "sysfs",
    "devpts",
    "overlay",
    "squashfs",
    "autofs",
    "nsfs",
    "pstore",
    "securityfs",
    "debugfs",
    "tracefs",
    "configfs",
    "fusectl",
    "mqueue",
    "hugetlbfs",
    "efivarfs",
    "bpf",
    "rpc_pipefs",
    "binfmt_misc",
    "fuse.lxcfs",
    "fuse.portal",
    "rootfs",
    "selinuxfs",
    "systemd-1",
    "fuse.gvfsd-fuse",
}
_IGNORED_ENTRIES = frozenset(
    {
        "works",
        ".tmp",
        VAULT_MARKER_NAME,
        "lost+found",
        "system volume information",
        "$recycle.bin",
        ".ds_store",
        "thumbs.db",
        "desktop.ini",
        ".spotlight-v100",
        ".trashes",
        ".fseventsd",
        ".temporaryitems",
        ".volumeicon.icns",
    }
)
_READ_ONLY = {errno.EROFS, errno.EACCES, errno.EPERM}
_DIR_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
_BUCKET = re.compile(r"\d{4}-(?:0[1-9]|1[0-2])|unknown", re.ASCII)
_MOUNT_ESCAPE = re.compile(r"\\(040|011|012|134)")


class StoragePathError(ValueError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class MountInfo:
    mount_point: Path
    fs_type: str
    read_only: bool
    device: str | None = field(default=None, compare=False, repr=False)
    root: Path | None = field(default=None, compare=False, repr=False)


@dataclass(frozen=True)
class VaultMarker:
    schema_version: int
    vault_id: str
    created_at: str


@dataclass(frozen=True)
class MountCandidate:
    path: Path
    fs_type: str
    is_network_fs: bool
    read_only: bool
    total_bytes: int | None
    used_bytes: int | None
    free_bytes: int | None
    is_current: bool
    is_same_fs_as_current: bool | None
    has_existing_library: bool
    writable_hint: bool
    warnings: tuple[str, ...]


@dataclass(frozen=True)
class StorageProbe:
    path: Path
    exists: bool
    creatable: bool
    writable: bool
    read_only_fs: bool
    supports_hardlink: bool | None
    fs_type: str | None
    mount_point: Path | None
    is_network_fs: bool | None
    max_file_bytes: int | None
    marker: VaultMarker | None
    existing_works_count: int
    works_count_truncated: bool
    is_empty: bool
    has_unrelated_entries: bool
    warnings: tuple[str, ...]


def _invalid_path() -> StoragePathError:
    return StoragePathError("STORAGE_PATH_INVALID", "Invalid storage directory path")


def _parse_path(value: str | Path) -> Path:
    raw = str(value)
    if (
        not raw.strip()
        or len(raw) > 1024
        or not raw.startswith("/")
        or "\\" in raw
        or PureWindowsPath(raw).drive
        or re.match(r"^/+[A-Za-z]:", raw) is not None
        or any(unicodedata.category(char) in {"Cc", "Cs"} for char in raw)
        or any(part in {".", ".."} or len(part.encode()) > 255 for part in raw.split("/"))
    ):
        raise _invalid_path()
    return Path("/" + raw.lstrip("/"))


def _is_run_media(path: Path) -> bool:
    return len(path.parts) >= 5 and path.parts[1:3] == ("run", "media")


def _check_system_path(path: Path, mount: MountInfo | None) -> None:
    if path == Path("/") or path.parts[1] in _SYSTEM_PREFIXES:
        raise _invalid_path()
    if path.parts[1] == "run" and not (
        _is_run_media(path)
        and mount is not None
        and mount.mount_point.is_relative_to(Path(*path.parts[:5]))
        and mount.fs_type not in _MEMORY_FS
        and not _is_pseudo_fs(mount.fs_type)
    ):
        raise _invalid_path()


def parse_storage_allowed_root(value: str | Path) -> Path:
    path = _parse_path(value)
    # An allowlist entry can outlive its removable mount. Verify the mount when using it.
    if not _is_run_media(path):
        _check_system_path(path, None)
    return path


def _existing_ancestor(path: Path) -> tuple[Path, bool]:
    ancestor = Path("/")
    for prefix in (*reversed(path.parents), path):
        try:
            entry = prefix.lstat()
        except FileNotFoundError:
            return ancestor, False
        if not stat.S_ISDIR(entry.st_mode):
            raise _invalid_path()
        ancestor = prefix
    return path, True


def validate_storage_path(
    value: str | Path,
    *,
    allowed_roots: Collection[Path] = (),
    data_dir: Path | None = None,
    import_dir: Path | None = None,
    frontend_dist_dir: Path | None = None,
    current_dir: Path | None = None,
) -> Path:
    path = _parse_path(value)
    mount = get_mount_info_for_path(path) if _is_run_media(path) else None
    _validate_path(path, mount, allowed_roots, data_dir, import_dir, frontend_dist_dir, current_dir)
    return path


def _validate_path(
    path: Path,
    mount: MountInfo | None,
    allowed_roots: Collection[Path],
    data_dir: Path | None,
    import_dir: Path | None,
    frontend_dist_dir: Path | None,
    current_dir: Path | None,
) -> tuple[Path, bool]:
    _check_system_path(path, mount)
    if allowed_roots and not any(path.is_relative_to(root) for root in allowed_roots):
        raise StoragePathError("STORAGE_PATH_NOT_ALLOWED", "Storage path is outside allowed roots")
    ancestor, exists = _existing_ancestor(path)
    if allowed_roots:
        resolved = ancestor.resolve(strict=True)
        if not any(
            path.is_relative_to(root) and resolved.is_relative_to(root) for root in allowed_roots
        ):
            raise StoragePathError(
                "STORAGE_PATH_NOT_ALLOWED", "Storage path is outside allowed roots"
            )
    check_separate_roots(
        path, current_dir=current_dir, data_dir=data_dir, import_dir=import_dir,
        frontend_dist_dir=frontend_dist_dir,
    )
    return ancestor, exists


def physical_identity(info: os.stat_result) -> tuple[int, int]:
    return info.st_dev, info.st_ino


def check_separate_roots(
    target: Path,
    *,
    current_dir: Path | None = None,
    data_dir: Path | None = None,
    import_dir: Path | None = None,
    frontend_dist_dir: Path | None = None,
) -> None:
    current = current_dir.resolve() if current_dir is not None else None
    if target == current:
        raise StoragePathError("STORAGE_PATH_SAME_AS_CURRENT", "Storage path is already active")
    protected = [path.resolve() for path in (data_dir, import_dir, frontend_dist_dir) if path is not None]
    if current is not None:
        protected.append(current)
    if not protected:
        return

    detached_errors = frozenset(
        {
            errno.ENOENT,
            errno.ENOTDIR,
            errno.EIO,
            errno.ESTALE,
            errno.ENODEV,
            errno.ENXIO,
            errno.ENOTCONN,
        }
    )

    def identities(
        path: Path, *, ignore_detached: bool = False
    ) -> Iterator[tuple[int, int] | None]:
        for item in (path, *path.parents):
            try:
                yield physical_identity(item.stat())
            except FileNotFoundError:
                yield None
            except OSError as exc:
                if ignore_detached and exc.errno in detached_errors:
                    yield None
                    continue
                raise

    def overlaps(first: Path, second: Path) -> bool:
        return first.is_relative_to(second) or second.is_relative_to(first)

    def conflict() -> StoragePathError:
        return StoragePathError(
            "STORAGE_PATH_CONFLICT", "Storage path overlaps an application directory"
        )

    if any(overlaps(target, other) for other in protected):
        raise conflict()

    target_identity, *target_parents = identities(target)
    target_ancestors = {target_identity, *target_parents} - {None}
    mounts = _mounts()
    target_mount = _find_mount(target, mounts)
    for other in protected:
        other_identity, *other_parents = identities(other, ignore_detached=True)
        if other_identity in target_ancestors or (
            target_identity is not None and target_identity in other_parents
        ):
            raise conflict()

        # A bind mount of a descendant hides its physical parents from stat().
        other_mount = _find_mount(other, mounts)
        if (
            target_mount is not None
            and other_mount is not None
            and target_mount.device is not None
            and target_mount.device == other_mount.device
            and target_mount.root is not None
            and other_mount.root is not None
            and overlaps(
                target_mount.root / target.relative_to(target_mount.mount_point),
                other_mount.root / other.relative_to(other_mount.mount_point),
            )
        ):
            raise conflict()


def _decode_mount_path(value: str) -> Path:
    return Path(_MOUNT_ESCAPE.sub(lambda match: chr(int(match[1], 8)), value))


def _mounts() -> list[MountInfo]:
    for source in (_MOUNTINFO, _MOUNTS):
        try:
            lines = source.read_text(errors="surrogateescape").splitlines()
        except OSError:
            continue
        mounts = []
        for line in lines:
            if source == _MOUNTINFO:
                before, sep, after = line.partition(" - ")
                fields, tail = before.split(), after.split()
                if not sep or len(fields) < 6 or len(tail) < 3:
                    continue
                mount, options, fs_type = fields[4], fields[5], tail[0]
                device, root = fields[2], _decode_mount_path(fields[3])
                options += "," + tail[2]
            else:
                fields = line.split()
                if len(fields) < 4:
                    continue
                mount, fs_type, options = fields[1:4]
                device = root = None
            mount_point = _decode_mount_path(mount)
            if mount_point.is_absolute():
                mounts.append(MountInfo(mount_point, fs_type, "ro" in options.split(","), device, root))
        if mounts:
            return mounts
    return []


def _find_mount(path: Path, mounts: Collection[MountInfo]) -> MountInfo | None:
    return max(
        (mount for mount in reversed(list(mounts)) if path.is_relative_to(mount.mount_point)),
        key=lambda mount: len(mount.mount_point.parts),
        default=None,
    )


def get_mount_info_for_path(path: Path) -> MountInfo | None:
    return _find_mount(path, _mounts())


def _is_pseudo_fs(fs_type: str) -> bool:
    return fs_type in _PSEUDO_FS or fs_type.startswith("cgroup")


def is_network_fs_type(fs_type: str) -> bool:
    return fs_type.lower().startswith(("nfs", "smb", "davfs")) or fs_type.lower() in {
        "cifs",
        "smbfs",
        "sshfs",
        "fuse.sshfs",
        "fuse.davfs",
        "fuse.davfs2",
        "webdav",
        "fuse.rclone",
        "9p",
        "ceph",
        "glusterfs",
        "fuse.glusterfs",
        "afs",
    }


def _warnings(fs_type: str | None, network: bool | None) -> tuple[str, ...]:
    warnings = []
    if network:
        warnings.append("NETWORK_FILESYSTEM")
    if fs_type in {"vfat", "msdos"}:
        warnings.append("FAT32_FILE_SIZE_LIMIT")
    return tuple(warnings)


def list_mount_candidates(
    *,
    allowed_roots: Collection[Path] = (),
    current_dir: Path | None = None,
    data_dir: Path | None = None,
    import_dir: Path | None = None,
    frontend_dist_dir: Path | None = None,
) -> list[MountCandidate]:
    try:
        current_dev = current_dir.stat().st_dev if current_dir is not None else None
    except OSError:
        current_dev = None

    candidates = []
    visible_mounts = {mount.mount_point: mount for mount in _mounts()}
    for mount in sorted(visible_mounts.values(), key=lambda mount: mount.mount_point):
        if _is_pseudo_fs(mount.fs_type):
            continue
        try:
            path = _parse_path(mount.mount_point)
            _, exists = _validate_path(
                path,
                mount,
                allowed_roots,
                data_dir,
                import_dir,
                frontend_dist_dir,
                None,
            )
            if not exists:
                continue
            dev = path.stat().st_dev
        except (StoragePathError, OSError):
            continue
        try:
            total, used, free = shutil.disk_usage(path)
        except OSError:
            total = used = free = None
        try:
            with _open_directory(path) as fd:
                existing = _read_marker(fd) is not None
                if not existing:
                    existing = _works_stats(fd, stop_at_first=True)[0] > 0
        except (StoragePathError, OSError):
            existing = False
        network = is_network_fs_type(mount.fs_type)
        candidates.append(
            MountCandidate(
                path,
                mount.fs_type,
                network,
                mount.read_only,
                total,
                used,
                free,
                path == current_dir,
                None if current_dev is None else dev == current_dev,
                existing,
                not mount.read_only and os.access(path, os.W_OK | os.X_OK),
                _warnings(mount.fs_type, network),
            )
        )
    return candidates


@contextmanager
def _open_directory(path: Path) -> Iterator[int]:
    if not path.is_absolute() or ".." in path.parts:
        raise _invalid_path()
    fd = os.open("/", _DIR_FLAGS)
    try:
        for part in path.parts[1:]:
            child = os.open(part, _DIR_FLAGS, dir_fd=fd)
            os.close(fd)
            fd = child
        yield fd
    finally:
        os.close(fd)


def normalize_vault_id(value: str) -> str:
    parsed = UUID(value)
    if parsed.version != 4 or str(parsed) != value:
        raise ValueError("Invalid vault identity")
    return value


def _read_marker(fd: int) -> VaultMarker | None:
    try:
        marker = os.open(
            VAULT_MARKER_NAME,
            os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK,
            dir_fd=fd,
        )
    except FileNotFoundError:
        return None
    except OSError as exc:
        if exc.errno == errno.ELOOP:
            raise StoragePathError("STORAGE_IDENTITY_MISMATCH", "Invalid storage marker") from None
        raise
    try:
        with os.fdopen(marker, "rb") as source:
            info = os.fstat(source.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_size > 4096:
                raise ValueError
            raw = source.read(4097)
            if len(raw) > 4096:
                raise ValueError
            data = json.loads(raw)
        if not isinstance(data, dict) or type(data.get("schema_version")) is not int:
            raise ValueError
        if data["schema_version"] != 1 or not isinstance(data.get("vault_id"), str):
            raise ValueError
        vault_id = normalize_vault_id(data["vault_id"])
        created_at = data.get("created_at")
        if not isinstance(created_at, str) or datetime.fromisoformat(created_at).tzinfo is None:
            raise ValueError
    except (ValueError, RecursionError):
        raise StoragePathError("STORAGE_IDENTITY_MISMATCH", "Invalid storage marker") from None
    return VaultMarker(1, vault_id, created_at)


def read_vault_marker(root: Path) -> VaultMarker | None:
    with _open_directory(root) as fd:
        return _read_marker(fd)


def _write_marker_once(fd: int, vault_id: str | None) -> VaultMarker:
    marker = VaultMarker(
        1,
        str(uuid4()) if vault_id is None else normalize_vault_id(vault_id),
        datetime.now(UTC).isoformat().replace("+00:00", "Z"),
    )
    try:
        marker_fd = os.open(
            VAULT_MARKER_NAME,
            os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
            0o600,
            dir_fd=fd,
        )
    except FileExistsError:
        existing = _read_marker(fd)
        if existing is None or vault_id is not None and existing.vault_id != vault_id:
            raise StoragePathError("STORAGE_IDENTITY_MISMATCH", "Storage identity differs")
        return existing
    try:
        with os.fdopen(marker_fd, "wb") as target:
            target.write(json.dumps(vars(marker)).encode() + b"\n")
            target.flush()
            os.fsync(target.fileno())
    except BaseException as exc:
        try:
            os.unlink(VAULT_MARKER_NAME, dir_fd=fd)
        except OSError as cleanup_error:
            exc.add_note(f"Could not remove the incomplete marker (errno={cleanup_error.errno})")
        raise
    fsync_directory_best_effort(fd)
    return marker


def write_vault_marker_once(root: Path, vault_id: str | None = None) -> VaultMarker:
    with _open_directory(root) as fd:
        return _write_marker_once(fd, vault_id)


def _open_layout_dir(parent: int, name: str, root_dev: int) -> int | None:
    try:
        fd = os.open(name, _DIR_FLAGS, dir_fd=parent)
    except FileNotFoundError:
        return None
    except OSError as exc:
        if exc.errno in {errno.ELOOP, errno.ENOTDIR}:
            raise _invalid_path() from None
        raise
    try:
        if os.fstat(fd).st_dev != root_dev:
            raise StoragePathError(
                "STORAGE_CROSS_DEVICE_LAYOUT", "Storage directories span devices"
            )
    except BaseException:
        os.close(fd)
        raise
    return fd


def _check_layout(fd: int) -> None:
    root_dev = os.fstat(fd).st_dev
    works = _open_layout_dir(fd, "works", root_dev)
    if works is not None:
        os.close(works)
    staging = _open_layout_dir(fd, ".tmp", root_dev)
    if staging is not None:
        try:
            uploads = _open_layout_dir(staging, "imports", root_dev)
            if uploads is not None:
                os.close(uploads)
        finally:
            os.close(staging)


def _probe_layout_writes(fd: int) -> tuple[bool, bool]:
    device = os.fstat(fd).st_dev
    writable, read_only = True, False

    def probe(directory: int) -> None:
        nonlocal writable, read_only
        can_write, is_read_only, _ = _probe_write(directory)
        writable &= can_write
        read_only |= is_read_only

    works = _open_layout_dir(fd, "works", device)
    if works is not None:
        try:
            probe(works)
        finally:
            os.close(works)
    staging = _open_layout_dir(fd, ".tmp", device)
    if staging is None:
        raise FileNotFoundError("Storage staging directory disappeared")
    try:
        probe(staging)
        uploads = _open_layout_dir(staging, "imports", device)
        if uploads is not None:
            try:
                probe(uploads)
            finally:
                os.close(uploads)
    finally:
        os.close(staging)
    return writable, read_only


def _probe_write(fd: int) -> tuple[bool, bool, bool | None]:
    part = f".dy-vault-probe-{uuid4().hex}"
    renamed, linked = f"{part}.2", f"{part}.link"
    created = []
    try:
        probe_fd = os.open(
            part,
            os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
            0o600,
            dir_fd=fd,
        )
        created.append(part)
        with os.fdopen(probe_fd, "wb") as probe:
            probe.write(b"dy-vault storage probe\n")
            probe.flush()
            os.fsync(probe.fileno())
        os.replace(part, renamed, src_dir_fd=fd, dst_dir_fd=fd)
        created[0] = renamed
        try:
            os.link(renamed, linked, src_dir_fd=fd, dst_dir_fd=fd, follow_symlinks=False)
        except OSError as exc:
            if exc.errno not in _LINK_UNSUPPORTED:
                raise
            return True, False, False
        created.append(linked)
        return True, False, True
    except OSError as exc:
        if exc.errno not in _READ_ONLY:
            raise
        return False, exc.errno == errno.EROFS, None
    finally:
        for name in reversed(created):
            try:
                os.unlink(name, dir_fd=fd)
            except FileNotFoundError:
                pass


def _works_stats(fd: int, *, stop_at_first: bool = False) -> tuple[int, bool, bool]:
    try:
        works = os.open("works", _DIR_FLAGS, dir_fd=fd)
    except FileNotFoundError:
        return 0, False, True
    except OSError as exc:
        if exc.errno not in {errno.ELOOP, errno.ENOTDIR}:
            raise
        return 0, False, False
    try:
        deadline = monotonic() + 2.0
        scanned = count = 0
        empty = True
        with os.scandir(works) as buckets:
            for bucket in buckets:
                if scanned >= 50_000 or monotonic() >= deadline:
                    return count, True, False
                scanned += 1
                if not _BUCKET.fullmatch(bucket.name) or not bucket.is_dir(follow_symlinks=False):
                    empty = False
                    continue
                try:
                    month = os.open(bucket.name, _DIR_FLAGS, dir_fd=works)
                except FileNotFoundError:
                    continue
                try:
                    with os.scandir(month) as entries:
                        for entry in entries:
                            empty = False
                            if scanned >= 50_000 or monotonic() >= deadline:
                                return count, True, False
                            scanned += 1
                            try:
                                validate_archive_work_id(entry.name)
                            except ValueError:
                                continue
                            if entry.is_dir(follow_symlinks=False):
                                count += 1
                                if stop_at_first:
                                    return count, True, False
                finally:
                    os.close(month)
        return count, False, empty
    finally:
        os.close(works)


def _has_unrelated_entries(fd: int) -> bool:
    with os.scandir(fd) as entries:
        return any(
            entry.name.casefold() not in _IGNORED_ENTRIES and not entry.name.startswith("._")
            for entry in entries
        )


def probe_storage_path(
    value: str | Path,
    *,
    allowed_roots: Collection[Path] = (),
    data_dir: Path | None = None,
    import_dir: Path | None = None,
    frontend_dist_dir: Path | None = None,
    current_dir: Path | None = None,
    expected_vault_id: str | None = None,
    initialize: bool = False,
    inspect_contents: bool = True,
) -> StorageProbe:
    path = _parse_path(value)
    mount = get_mount_info_for_path(path)
    ancestor, exists = _validate_path(
        path,
        mount,
        allowed_roots,
        data_dir,
        import_dir,
        frontend_dist_dir,
        current_dir,
    )
    fs_type = mount.fs_type if mount else None
    network = is_network_fs_type(fs_type) if fs_type else None
    max_bytes = 2**32 - 1 if fs_type in {"vfat", "msdos"} else None
    warnings = _warnings(fs_type, network)
    read_only = bool(mount and mount.read_only)
    marker = None
    count = 0
    truncated = unrelated = writable = False
    empty = True
    hardlink = None
    creatable = not exists and not read_only and os.access(ancestor, os.W_OK | os.X_OK)
    if exists:
        with _open_directory(path) as fd:
            marker = _read_marker(fd)
            if expected_vault_id is not None:
                if marker is None:
                    raise StoragePathError("STORAGE_VOLUME_DETACHED", "Storage marker is missing")
                if marker.vault_id != expected_vault_id:
                    raise StoragePathError("STORAGE_IDENTITY_MISMATCH", "Storage identity differs")
            _check_layout(fd)
            writable, probe_read_only, hardlink = _probe_write(fd)
            read_only = read_only or probe_read_only
            writable = writable and not read_only
            if writable and initialize:
                try:
                    try:
                        os.mkdir(".tmp", dir_fd=fd)
                    except FileExistsError:
                        pass
                    writable, read_only = _probe_layout_writes(fd)
                    if writable and marker is None:
                        marker = _write_marker_once(fd, None)
                except OSError as exc:
                    if exc.errno not in _READ_ONLY:
                        raise
                    writable, read_only = False, exc.errno == errno.EROFS
            if inspect_contents:
                count, truncated, works_empty = _works_stats(fd)
                unrelated = _has_unrelated_entries(fd)
                empty = works_empty and not unrelated
    return StorageProbe(
        path,
        exists,
        creatable,
        writable,
        read_only,
        hardlink,
        fs_type,
        mount.mount_point if mount else None,
        network,
        max_bytes,
        marker,
        count,
        truncated,
        empty,
        unrelated,
        warnings,
    )


open_storage_directory = _open_directory
parse_storage_path = _parse_path
