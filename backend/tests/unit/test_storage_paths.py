import ctypes
import errno
import os
from dataclasses import replace
from hashlib import sha256
from pathlib import Path
from threading import Event
from types import SimpleNamespace
from uuid import uuid4

import pytest
from pydantic import ValidationError

from app.config import Settings
from app.storage import migration, paths
from app.storage.atomic import cleanup_orphan_part_files, fsync_directory_best_effort
from app.storage.paths import StoragePathError


@pytest.mark.parametrize("raw", [
    "", "relative", "C:/storage", "/C:/storage", "/a\\b", "/a/./b", "/a/../b",
    "/a\x00b", "/a\x85b", "/a\ud800b", "/" + "界" * 86, "/" + "a/" * 512,
    "/", "/proc/test", "/lib64/test", "/run/media/user", "/run/other/user/disk",
])
def test_validate_storage_path_rejects_unsafe_paths(raw):
    with pytest.raises(StoragePathError, match="Invalid storage directory"):
        paths.validate_storage_path(raw)


def test_physical_paths_allowlist_and_overlaps(tmp_path):
    allowed = tmp_path / "allowed"
    allowed.mkdir()
    target = allowed / "new"
    assert paths.validate_storage_path(target, allowed_roots=[allowed]) == target
    with pytest.raises(StoragePathError) as forbidden:
        paths.validate_storage_path(tmp_path / "other", allowed_roots=[allowed])
    assert forbidden.value.code == "STORAGE_PATH_NOT_ALLOWED"

    link = allowed / "link"
    link.symlink_to(tmp_path, target_is_directory=True)
    with pytest.raises(StoragePathError):
        paths.validate_storage_path(link / "subdir", allowed_roots=[allowed])
    with pytest.raises(StoragePathError) as overlap:
        paths.validate_storage_path(target, data_dir=target / "state")
    assert overlap.value.code == "STORAGE_PATH_CONFLICT"
    with pytest.raises(StoragePathError) as same:
        paths.validate_storage_path(target, current_dir=target)
    assert same.value.code == "STORAGE_PATH_SAME_AS_CURRENT"
    with pytest.raises(StoragePathError) as outside:
        paths.validate_storage_path(target, allowed_roots=[target])
    assert outside.value.code == "STORAGE_PATH_NOT_ALLOWED"


@pytest.mark.parametrize("directory", ["data_dir", "import_dir", "frontend_dist_dir"])
@pytest.mark.parametrize(("target_root", "protected_root"), [("/vault/child", "/vault"), ("/vault", "/vault/child")])
def test_bind_mount_subtree_hides_physical_parents(
    tmp_path, monkeypatch, directory, target_root, protected_root
):
    target, protected = tmp_path / "target", tmp_path / "protected"
    target.mkdir()
    protected.mkdir()
    mountinfo = tmp_path / "mountinfo"
    mountinfo.write_text(
        f"11 1 1:1 {target_root} {target} rw - ext4 /dev/sample rw\n"
        f"12 1 1:1 {protected_root} {protected} rw - ext4 /dev/sample rw\n"
    )
    monkeypatch.setattr(paths, "_MOUNTINFO", mountinfo)
    with pytest.raises(StoragePathError) as overlap:
        paths.probe_storage_path(target, **{directory: protected})
    assert overlap.value.code == "STORAGE_PATH_CONFLICT"


def test_run_media_needs_a_real_mount(monkeypatch):
    root = Path("/run/media/test-user/fixture-drive")
    mount = paths.MountInfo(root, "exfat", False)
    monkeypatch.setattr(paths, "get_mount_info_for_path", lambda _: mount)
    assert paths.validate_storage_path(root / "library") == root / "library"
    mount = replace(mount, fs_type="tmpfs")
    with pytest.raises(StoragePathError):
        paths.validate_storage_path(root / "library")
    mount = paths.MountInfo(Path("/"), "ext4", False)
    with pytest.raises(StoragePathError):
        paths.validate_storage_path(root)


def test_settings_accept_csv_and_json_and_reject_invalid_roots(monkeypatch):
    for value in ('/mnt/one, /mnt/two', '["/mnt/one", "/mnt/two"]'):
        monkeypatch.setenv("DY_VAULT_STORAGE_ALLOWED_ROOTS", value)
        assert Settings().storage_allowed_roots == [Path("/mnt/one"), Path("/mnt/two")]
    for value in ("relative", "/sys/media", "/mnt/../media", '["/mnt/media", 1]'):
        monkeypatch.setenv("DY_VAULT_STORAGE_ALLOWED_ROOTS", value)
        with pytest.raises(ValidationError):
            Settings()


def test_mount_discovery_handles_vfs_flags_and_fallback(tmp_path, monkeypatch):
    mountinfo, mounts = tmp_path / "mountinfo", tmp_path / "mounts"
    monkeypatch.setattr(paths, "_MOUNTINFO", mountinfo)
    monkeypatch.setattr(paths, "_MOUNTS", mounts)
    old = tmp_path / "old"
    old.mkdir()
    new = tmp_path / "library disk"
    new.mkdir()
    assert paths.write_vault_marker_once(new)
    is_file = tmp_path / "bound-file"
    is_file.touch()
    pseudo = tmp_path / "pseudo"
    pseudo.mkdir()
    escaped = str(new).replace(" ", r"\040")
    mountinfo.write_text(
        f"11 1 1:1 / {escaped} ro,nosuid shared:7 - cifs //sample/volume rw,username=private\n"
        f"12 1 1:2 / {is_file} rw - ext4 /dev/ignored rw\n"
        f"13 1 1:3 / {pseudo} rw - fuse.portal portal rw\n"
        "14 1 1:4 / /mnt/a\\011b\\012c\\134d rw - exfat /dev/ignored rw\n"
    )
    assert paths.get_mount_info_for_path(new / "library") == paths.MountInfo(new, "cifs", True)
    assert paths.get_mount_info_for_path(Path("/mnt/a\tb\nc\\d")).fs_type == "exfat"
    candidates = paths.list_mount_candidates(current_dir=old, allowed_roots=[tmp_path])
    assert [item.path for item in candidates] == [new]
    candidate = candidates[0]
    assert candidate.read_only and candidate.is_network_fs and candidate.has_existing_library
    assert not candidate.writable_hint
    assert candidate.is_same_fs_as_current and not candidate.is_current
    assert "private" not in repr(candidate) and "//sample" not in repr(candidate)

    mountinfo.write_text(f"11 1 1:1 / {escaped} rw - exfat /dev/sample ro\n")
    assert paths.get_mount_info_for_path(new) == paths.MountInfo(new, "exfat", True)

    mountinfo.unlink()
    mounts.write_text(f"host:/archive {escaped} nfs4 rw,port=2049 0 0\n")
    assert paths.get_mount_info_for_path(new) == paths.MountInfo(new, "nfs4", False)


def test_probe_nonexistent_and_existing_library(tmp_path, monkeypatch):
    monkeypatch.setattr(paths, "get_mount_info_for_path", lambda _: paths.MountInfo(tmp_path, "vfat", False))
    target = tmp_path / "target"
    missing = paths.probe_storage_path(target)
    assert not missing.exists and missing.creatable and not missing.writable
    assert not target.exists()
    bucket = target / "works" / "2026-12"
    for name in ("123", "local_0123456789abcdef", "unrelated-work"):
        (bucket / name).mkdir(parents=True)
    (bucket / "456").symlink_to(bucket / "123", target_is_directory=True)
    (target / ".DS_Store").touch()
    marker = paths.write_vault_marker_once(target)
    probe = paths.probe_storage_path(target)
    assert probe.marker == marker
    assert probe.writable and probe.supports_hardlink is True
    assert probe.existing_works_count == 2 and not probe.works_count_truncated
    assert not probe.is_empty and not probe.has_unrelated_entries
    assert probe.max_file_bytes == 2**32 - 1 and "FAT32_FILE_SIZE_LIMIT" in probe.warnings
    assert not list(target.glob(".dy-vault-probe-*"))
    (target / "documents").mkdir()
    assert paths.probe_storage_path(target).has_unrelated_entries

    times = iter((0.0, 0.0, 3.0))
    monkeypatch.setattr(paths, "monotonic", lambda: next(times))
    truncated = paths.probe_storage_path(target)
    assert truncated.works_count_truncated and truncated.existing_works_count == 0


def test_probe_rejects_layout_symlinks_and_cross_device_dirs(tmp_path, monkeypatch):
    (tmp_path / "other").mkdir()
    staging = tmp_path / ".tmp"
    staging.mkdir()
    uploads = staging / "imports"
    uploads.symlink_to(tmp_path / "other", target_is_directory=True)
    with pytest.raises(StoragePathError):
        paths.probe_storage_path(tmp_path)
    uploads.unlink()
    works = tmp_path / "works"
    works.mkdir()
    real_fstat = os.fstat

    def fstat(fd):
        result = real_fstat(fd)
        if Path(os.readlink(f"/proc/self/fd/{fd}")) == works:
            return SimpleNamespace(st_dev=result.st_dev + 1)
        return result

    monkeypatch.setattr(paths.os, "fstat", fstat)
    with pytest.raises(StoragePathError) as error:
        paths.probe_storage_path(tmp_path)
    assert error.value.code == "STORAGE_CROSS_DEVICE_LAYOUT"


def test_probe_access_errors_and_hardlink_fallback(tmp_path, monkeypatch):
    def unsupported(*args, **kwargs):
        raise OSError(errno.EACCES, "Hardlink not allowed")

    monkeypatch.setattr(paths.os, "link", unsupported)
    probe = paths.probe_storage_path(tmp_path)
    assert probe.writable and probe.supports_hardlink is False

    def readonly(*args, **kwargs):
        raise OSError(errno.EROFS, "Read-only filesystem")

    monkeypatch.setattr(paths.os, "replace", readonly)
    probe = paths.probe_storage_path(tmp_path)
    assert not probe.writable and probe.read_only_fs
    assert not list(tmp_path.glob(".dy-vault-probe-*"))


@pytest.mark.parametrize("name", [".tmp", "works"])
def test_initialize_write_probes_existing_layout_directories(tmp_path, monkeypatch, name):
    protected = tmp_path / name
    protected.mkdir()
    (tmp_path / ".tmp" / "imports").mkdir(parents=True)
    original = paths._probe_write

    def readonly(fd):
        if Path(f"/proc/self/fd/{fd}").readlink() == protected:
            return False, True, None
        return original(fd)

    monkeypatch.setattr(paths, "_probe_write", readonly)
    probe = paths.probe_storage_path(tmp_path, initialize=True)
    assert not probe.writable and probe.read_only_fs
    assert probe.marker is None


@pytest.mark.parametrize("unsupported", [errno.EINVAL, errno.EOPNOTSUPP, errno.ENOSYS])
def test_migration_exclusive_copy_fallback_and_incomplete_file_removal(
    tmp_path, monkeypatch, unsupported
):
    source, target = tmp_path / "source", tmp_path / "target"
    source.mkdir()
    migration.prepare_target(target)
    data = b"archive fixture"
    file = source / "video.mp4"
    file.write_bytes(data)
    entry = migration.ArchiveFile(file.name, len(data), sha256(data).hexdigest())

    def reject_rename(*_args):
        ctypes.set_errno(unsupported)
        return -1

    monkeypatch.setattr(migration, "_renameat2", reject_rename)
    with (
        paths.open_storage_directory(source) as src,
        paths.open_storage_directory(target) as dst,
        migration.staging_directory(dst) as staging,
    ):
        def copy():
            return migration.copy_file(
                src, dst, staging, entry, migration_id=1, hardlink=False,
                verify_readback=True, cancel=Event(),
            )

        original_verify = migration._verify_copy

        def fail_readback(parent, name, *args):
            if name == entry.rel:
                raise OSError(errno.EIO, "readback failed")
            return original_verify(parent, name, *args)

        with monkeypatch.context() as patch:
            patch.setattr(migration, "_verify_copy", fail_readback)
            with pytest.raises(OSError, match="readback failed"):
                copy()
        assert not (target / entry.rel).exists()
        assert not list((target / ".tmp").glob("*.part"))
        assert copy() == (entry.sha256, True)
        assert (target / entry.rel).read_bytes() == data
        assert copy() == (entry.sha256, False)


def test_marker_is_immutable_and_refuses_symlinks(tmp_path):
    expected = str(uuid4())
    assert paths.read_vault_marker(tmp_path) is None
    marker = paths.write_vault_marker_once(tmp_path, expected)
    assert paths.write_vault_marker_once(tmp_path) == marker
    with pytest.raises(StoragePathError, match="identity differs"):
        paths.write_vault_marker_once(tmp_path, str(uuid4()))
    assert paths.read_vault_marker(tmp_path) == marker
    original = tmp_path / paths.VAULT_MARKER_NAME
    moved = original.rename(tmp_path / "other")
    original.symlink_to(moved)
    with pytest.raises(StoragePathError) as error:
        paths.read_vault_marker(tmp_path)
    assert error.value.code == "STORAGE_IDENTITY_MISMATCH"


@pytest.mark.parametrize("code", [errno.EINVAL, errno.EOPNOTSUPP, errno.ENOSYS, errno.EIO, errno.ENOSPC, errno.EDQUOT, errno.EROFS])
def test_directory_fsync_only_ignores_unsupported_errors(tmp_path, monkeypatch, code):
    def fail(_fd):
        raise OSError(code, "fsync failed")

    monkeypatch.setattr(os, "fsync", fail)
    if code in {errno.EINVAL, errno.EOPNOTSUPP, errno.ENOSYS}:
        fsync_directory_best_effort(tmp_path)
    else:
        with pytest.raises(OSError) as error:
            fsync_directory_best_effort(tmp_path)
        assert error.value.errno == code


def test_orphan_cleanup_filters_by_prefix(tmp_path):
    for name in ("mig_keep_a.part", "mig_remove_b.part", "download_123.part", "mig_note.txt"):
        (tmp_path / name).touch()
    assert cleanup_orphan_part_files(tmp_path, {"mig_keep"}, prefix="mig_") == 1
    assert {path.name for path in tmp_path.iterdir()} == {
        "mig_keep_a.part", "download_123.part", "mig_note.txt",
    }


@pytest.mark.parametrize("code", [errno.ENOTCONN, errno.ESTALE])
def test_check_separate_roots_allows_detached_protected_mounts(tmp_path, monkeypatch, code):
    current = tmp_path / "detached-current"
    import_dir = tmp_path / "detached-import"
    target = tmp_path / "healthy-target"
    current.mkdir()
    import_dir.mkdir()
    target.mkdir()
    real_stat = Path.stat

    def flaky_stat(self, *args, **kwargs):
        if self in {current, import_dir}:
            raise OSError(code, "transport endpoint is not connected")
        return real_stat(self, *args, **kwargs)

    monkeypatch.setattr(Path, "stat", flaky_stat)
    # Healthy target passes even when current_dir and import_dir are detached
    paths.check_separate_roots(target, current_dir=current, import_dir=import_dir)
    # Lexical overlap with detached protected root is still rejected
    with pytest.raises(StoragePathError) as conflict:
        paths.check_separate_roots(import_dir / "nested", current_dir=current, import_dir=import_dir)
    assert conflict.value.code == "STORAGE_PATH_CONFLICT"
    # Detached target itself must still fail strictly
    with pytest.raises(OSError) as target_err:
        paths.check_separate_roots(current, current_dir=target)
    assert target_err.value.errno == code
