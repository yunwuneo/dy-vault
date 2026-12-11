import asyncio
import hashlib
import json
import os
import re
import shutil
import sqlite3
import struct
import subprocess
import zlib
from contextlib import asynccontextmanager
from pathlib import Path

import httpx
import pytest
from alembic.config import Config
from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.engine import URL

from alembic import command
from app.config import Settings
from app.db.models import (
    Account,
    DownloadTask,
    ImportBatch,
    ImportItem,
    ImportStagingFile,
    MediaAsset,
)
from app.importers import service
from app.importers.models import SourceError
from app.main import create_app
from app.repositories.works_repo import AssetCandidate
from app.storage.exporter import read_work_meta_json

IMPORTS = "/api/v1/imports"
ORIGIN = {"Origin": "http://localhost"}


@asynccontextmanager
async def client_for(app):
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://localhost"
        ) as client,
    ):
        yield client


def png(pixel: bytes) -> bytes:
    def chunk(kind, payload):
        return (
            struct.pack(">I", len(payload))
            + kind
            + payload
            + struct.pack(
                ">I",
                zlib.crc32(kind + payload),
            )
        )

    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", 2, 2, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress((b"\x00" + pixel * 2) * 2))
        + chunk(b"IEND", b"")
    )


def app_for(tmp_path, **settings):
    (tmp_path / "library").mkdir(parents=True, exist_ok=True)
    return create_app(
        Settings(
            data_dir=tmp_path / "data",
            library_dir=tmp_path / "library",
            scheduler_enabled=False,
            **settings,
        )
    )


async def wait_for(client, batch_id, *statuses):
    async with asyncio.timeout(15):
        while True:
            response = await client.get(f"{IMPORTS}/batches/{batch_id}")
            assert response.status_code == 200, response.text
            batch = response.json()
            if batch["status"] in statuses or batch["status"] in {
                "succeeded",
                "partial_succeeded",
                "failed",
                "canceled",
                "expired",
            }:
                assert batch["status"] in statuses, batch
                return batch
            await asyncio.sleep(0.02)


async def scan_directory(client):
    response = await client.post(f"{IMPORTS}/scans", headers=ORIGIN, json={})
    assert response.status_code == 202, response.text
    batch_id = response.json()["id"]
    preview = await wait_for(client, batch_id, "preview_ready")
    items = await client.get(f"{IMPORTS}/batches/{batch_id}/items")
    assert items.status_code == 200, items.text
    return preview, items.json()["items"]


async def commit_batch(client, batch_id, *statuses, **options):
    response = await client.post(
        f"{IMPORTS}/batches/{batch_id}/commit", headers=ORIGIN, json=options
    )
    assert response.status_code == 202, response.text
    return await wait_for(client, batch_id, *(statuses or ("succeeded",)))


def make_video(path, color):
    subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            f"color={color}:s=32x32:r=10",
            "-t",
            "0.3",
            "-c:v",
            "libx264",
            "-threads",
            "1",
            str(path),
        ],
        check=True,
    )


def raw_video(aweme_id, title, **extras):
    return {
        "aweme_id": aweme_id,
        "desc": title,
        "video": {"play_addr": {"url_list": ["https://media.example.com/video.mp4"]}},
        "author": {"uid": "123", "nickname": "Original author"},
        **extras,
    }


def put_json(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="Requires ffmpeg")
async def test_import_archives_media_using_the_detected_container(tmp_path):
    source = tmp_path / "incoming"
    source.mkdir()
    quicktime = tmp_path / "sample.mov"
    webp = tmp_path / "sample.webp"
    make_video(quicktime, "red")
    subprocess.run(
        ["ffmpeg", "-v", "error", "-i", str(quicktime), "-frames:v", "1", str(webp)],
        check=True,
    )
    shutil.copyfile(quicktime, source / "clip.mp4")
    shutil.copyfile(quicktime, source / "slide_01_live.mp4")
    shutil.copyfile(webp, source / "slide_01.jpg")

    app = app_for(tmp_path, import_dir=source)
    async with client_for(app) as client:
        preview, items = await scan_directory(client)
        by_type = {item["work_type"]: item for item in items}
        assert set(by_type) == {"video", "image_album"}
        assert "UNSUPPORTED_MEDIA_FORMAT" in by_type["image_album"]["warnings"]
        assert all(item["match_status"] == "new" for item in items)
        committed = await commit_batch(client, preview["id"])
        assert committed["items_imported"] == 2

    layout = app.state.library_layout
    for work_type, path, original in (
        ("video", "video.mov", quicktime),
        ("image_album", "images/001.webp", webp),
    ):
        aweme_id = by_type[work_type]["effective_aweme_id"]
        directory = layout.work_dir(layout.compute_work_rel_dir(aweme_id, None), aweme_id=aweme_id)
        assert (directory / path).read_bytes() == original.read_bytes()
        assert not (directory / "images/001_live.mp4").exists()


@pytest.mark.parametrize(
    ("work_type", "required_role", "order"),
    [("video", "video_primary", 0), ("image_album", "image_slide", 1), ("live_album", "image_slide", 1)],
)
async def test_cover_only_import_does_not_mark_work_archived(tmp_path, work_type, required_role, order):
    source = tmp_path / "incoming"
    source.mkdir()
    identity = "7123456789012345610"
    put_json(source / "cover.json", {"aweme_id": identity, "title": "Cover", "work_type": work_type})
    (source / "cover.png").write_bytes(png(b"\x10\x20\x30"))
    app = app_for(tmp_path, import_dir=source)

    async with client_for(app) as client:
        batch, (item,) = await scan_directory(client)
        assert item["detected_format"] == "flat_json"
        assert (await commit_batch(client, batch["id"]))["items_imported"] == 1
        (work,) = (await client.get("/api/v1/works")).json()["items"]
        detail = (await client.get(f"/api/v1/works/{work['id']}")).json()
        assert detail["archive_status"] in {"partial", "metadata_only"}
        assert detail["archived_at"] is None
        async with app.state.db_manager.read_session() as session:
            assets = {
                (asset.role, asset.sort_order): asset
                for asset in await session.scalars(select(MediaAsset).where(MediaAsset.work_id == work["id"]))
            }
            assert assets["cover_origin", 0].status == "ready"
            primary = assets[required_role, order]
            assert (primary.status, primary.candidate_urls_json) == ("unavailable", "[]")


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="Requires ffmpeg")
async def test_raw_album_rescan_converges_and_can_upgrade_to_live_album(tmp_path):
    source = tmp_path / "incoming"
    source.mkdir()
    identity = "7123456789012345611"
    put_json(source / "album.json", {
        "aweme_id": identity,
        "desc": "Sample album",
        "images": [{"url_list": ["https://media.example.com/image.png"]}],
        "author": {"uid": "123"},
    })
    (source / "album.png").write_bytes(png(b"\x10\x20\x30"))
    app = app_for(tmp_path, import_dir=source)
    async with client_for(app) as client:
        batch, (item,) = await scan_directory(client)
        assert item["detected_format"] == "douyin_raw"
        assert (await commit_batch(client, batch["id"]))["items_imported"] == 1
        (work,) = (await client.get("/api/v1/works")).json()["items"]
        assert work["archive_status"] == "archived"
        _, (duplicate,) = await scan_directory(client)
        assert duplicate["match_status"] == "duplicate_skip"
        assert duplicate["diff"]["missing_fields"] == []

        make_video(source / "album_live.mp4", "blue")
        batch, (item,) = await scan_directory(client)
        assert (item["match_status"], item["work_type"]) == ("merge_missing", "live_album")
        assert item["diff"]["missing_fields"] == ["live_photo_count", "work_type"]
        assert (await commit_batch(client, batch["id"]))["items_merged"] == 1
        detail = (await client.get(f"/api/v1/works/{work['id']}")).json()
        assert detail["work_type"] == "live_album"


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="Requires ffmpeg")
async def test_batch_duplicate_promotes_healthy_group_after_primary_id_edit(tmp_path):
    source = tmp_path / "incoming"
    identity = "7123456789012345612"
    for name in ("a-error", "b-healthy", "c-peer"):
        group = source / name
        group.mkdir(parents=True)
        put_json(group / "sample.json", {"aweme_id": identity, "title": name})
        make_video(group / "sample.mp4", "blue")
    shutil.copyfile(source / "a-error/sample.mp4", source / "a-error/second.mp4")
    (source / "a-error/cover.png").write_bytes(png(b"\x10\x20\x30"))
    app = app_for(tmp_path, import_dir=source)
    async with client_for(app) as client:
        batch, items = await scan_directory(client)
        error, primary, peer = sorted(items, key=lambda item: item["group_key"])
        assert (error["match_status"], error["error_code"]) == ("error", "MULTIPLE_PRIMARY_VIDEOS")
        assert primary["match_status"] == "new"
        assert "DUPLICATE_IN_BATCH" not in primary["warnings"]
        assert (peer["match_status"], peer["match_reason"]) == ("duplicate_skip", "DUPLICATE_IN_BATCH")
        items_url = f"{IMPORTS}/batches/{batch['id']}/items"
        moved = await client.patch(
            f"{items_url}/{primary['id']}", headers=ORIGIN,
            json={"overrides": {"aweme_id": "7123456789012345613"}},
        )
        assert moved.status_code == 200, moved.text
        updated = {item["id"]: item for item in (await client.get(items_url)).json()["items"]}
        recovered = updated[peer["id"]]
        assert recovered["match_status"] == "new"
        assert "DUPLICATE_IN_BATCH" not in recovered["warnings"]


async def test_duplicate_content_in_scan_has_no_planned_writes(tmp_path):
    source = tmp_path / "incoming"
    source.mkdir()
    for name in ("a.png", "b.png"):
        (source / name).write_bytes(png(b"\x10\x20\x30"))
    app = app_for(tmp_path, import_dir=source)
    async with client_for(app) as client:
        _, items = await scan_directory(client)
        primary, duplicate = sorted(items, key=lambda item: item["group_key"])
        assert primary["diff"]["will_write_import_source"]
        assert duplicate["match_reason"] == "DUPLICATE_IN_BATCH"
        assert duplicate["diff"]["will_write_import_source"] is False


async def test_scan_timeout_preserves_items_finished_before_hashing_stops(tmp_path, monkeypatch):
    source = tmp_path / "incoming"
    source.mkdir()
    for name in ("a.png", "b.png", "c.png"):
        (source / name).write_bytes(png(b"\x10\x20\x30"))
    make_item = service.make_item

    def timeout_during_second_group(batch_id, reader, group, deadline, canceled):
        if group.key == "b":
            raise SourceError("SCAN_TIMEOUT", "Source scan timed out")
        return make_item(batch_id, reader, group, deadline, canceled)

    monkeypatch.setattr(service, "make_item", timeout_during_second_group)
    app = app_for(tmp_path, import_dir=source)
    async with client_for(app) as client:
        preview, (item,) = await scan_directory(client)
        assert preview["preview_truncated"]
        assert preview["truncation_reason"] == "SCAN_TIMEOUT"
        assert item["group_key"] == "a"


async def test_canceling_running_import_does_not_count_item_as_processed(tmp_path, monkeypatch):
    source = tmp_path / "incoming"
    source.mkdir()
    (source / "sample.png").write_bytes(png(b"\x10\x20\x30"))
    started = asyncio.Event()
    release = asyncio.Event()

    async def canceled_preparation(*_args, canceled, **_kwargs):
        started.set()
        await release.wait()
        assert canceled()
        raise SourceError("IMPORT_CANCELED", "Import batch was canceled")

    monkeypatch.setattr(service, "prepare_work", canceled_preparation)
    app = app_for(tmp_path, import_dir=source)
    async with client_for(app) as client:
        batch, _ = await scan_directory(client)
        url = f"{IMPORTS}/batches/{batch['id']}"
        queued = await client.post(f"{url}/commit", headers=ORIGIN)
        assert queued.status_code == 202, queued.text
        await asyncio.wait_for(started.wait(), timeout=5)
        signal = app.state.importer._cancels[batch["id"]]
        cancel_task = asyncio.create_task(client.post(f"{url}/cancel", headers=ORIGIN))
        try:
            assert await asyncio.to_thread(signal.wait, 5)
        finally:
            release.set()
            result = await cancel_task
        assert result.status_code == 200, result.text
        assert result.json()["status"] == "canceled"
        assert result.json()["items_processed"] == 0
        (item,) = (await client.get(f"{url}/items")).json()["items"]
        assert item["commit_status"] == "canceled"


@pytest.mark.skipif(
    not hasattr(os, "O_NOFOLLOW"), reason="Import requires Linux fd-relative filesystem APIs"
)
async def test_upload_archive_round_trip_and_content_duplicate(tmp_path):
    app = app_for(tmp_path)
    async with client_for(app) as client:
        async with app.state.db_manager.read_session() as session:
            assert await session.scalar(select(func.count(Account.id))) == 0
        assert (await client.post(f"{IMPORTS}/uploads")).status_code == 403
        image = png(b"\x01\x21\x45")
        batch_id = (await client.post(f"{IMPORTS}/uploads", headers=ORIGIN)).json()["id"]
        upload = await client.post(
            f"{IMPORTS}/uploads/{batch_id}/files",
            headers=ORIGIN,
            files=[
                ("files", ("sample.png", image, "image/png")),
                ("relative_paths", (None, "album/sample.png")),
                ("last_modified_ms", (None, "1700000000000")),
            ],
        )
        assert upload.status_code == 200, upload.text
        assert upload.json() == dict(
            batch_id=batch_id, accepted_count=1, uploaded_files=1, uploaded_bytes=len(image)
        )
        rejected = await client.post(
            f"{IMPORTS}/uploads/{batch_id}/files",
            headers=ORIGIN,
            files=[
                ("files", ("sample.png", image, "image/png")),
                ("relative_paths", (None, "../sample.png")),
            ],
        )
        assert rejected.status_code == 422
        staging = app.state.library_layout.import_batch_dir(batch_id)
        assert len(list(staging.glob("*.blob"))) == 1
        assert (
            await client.post(f"{IMPORTS}/uploads/{batch_id}/scan", headers=ORIGIN)
        ).status_code == 202
        preview = await wait_for(client, batch_id, "preview_ready")
        assert preview["items_selected"] == preview["items_total"] == 1
        batch_items = f"{IMPORTS}/batches/{batch_id}/items"
        item = (await client.get(batch_items)).json()["items"][0]
        digest = hashlib.sha256(image).hexdigest()
        expected_id = "local_" + hashlib.sha256(f"album:v1\n{digest}".encode()).hexdigest()[:16]
        assert item["is_local_id"] and item["detected_aweme_id"] == expected_id
        assert item["files"][0]["rel_path"] == "album/sample.png"
        assert "blob_name" not in item["files"][0]
        edited = await client.patch(
            f"{batch_items}/{item['id']}",
            headers=ORIGIN,
            json={
                "overrides": {"title": "Imported album"},
            },
        )
        assert edited.json()["display_title"] == "Imported album"
        attempts = await asyncio.gather(
            *(client.post(f"{IMPORTS}/batches/{batch_id}/commit", headers=ORIGIN) for _ in range(2))
        )
        assert sorted(response.status_code for response in attempts) == [202, 409]
        completed = await wait_for(client, batch_id, "succeeded")
        assert completed["items_imported"] == 1
        assert completed["bytes_copied"] == len(image)
        listed = await client.get(
            "/api/v1/works",
            params={
                "source": "local_import",
                "q": item["effective_aweme_id"].upper(),
            },
        )
        (work,) = listed.json()["items"]
        assert work["is_local_id"] and work["has_import_source"]
        work_id = work["id"]
        detail = (await client.get(f"/api/v1/works/{work_id}")).json()
        (relation,) = detail["relations"]
        assert relation["account_id"] is None and relation["source_type"] == "local_import"
        archive = app.state.library_layout.work_dir(detail["storage_rel_dir"], aweme_id=expected_id)
        meta = read_work_meta_json(archive)
        assert any(row["source_type"] == "local_import" for row in meta["relations"])
        assert (archive / "images/001.png").read_bytes() == (archive / "cover.png").read_bytes()
        assert (archive / "cover_thumb.webp").read_bytes()[8:12] == b"WEBP"
        provenance = await client.get(
            f"/api/v1/works/{work_id}/raw", params={"variant": "import_source"}
        )
        assert provenance.json()["files"][0]["rel_path"] == "album/sample.png"
        assert str(tmp_path) not in provenance.text
        assert not staging.exists()
        retry = await client.post(f"/api/v1/works/{work_id}/retry")
        assert retry.status_code == 422 and retry.json()["error"]["code"] == "UNSUPPORTED_OPERATION"

        duplicate_id = (await client.post(f"{IMPORTS}/uploads", headers=ORIGIN)).json()["id"]
        assert (
            await client.post(
                f"{IMPORTS}/uploads/{duplicate_id}/files",
                headers=ORIGIN,
                files={"files": ("renamed.png", image, "image/png")},
            )
        ).status_code == 200
        assert (
            await client.post(
                f"{IMPORTS}/uploads/{duplicate_id}/scan",
                headers=ORIGIN,
            )
        ).status_code == 202
        await wait_for(client, duplicate_id, "preview_ready")
        cards = (await client.get(f"{IMPORTS}/batches/{duplicate_id}/items")).json()["items"]
        (duplicate,) = cards
        assert not duplicate["selected"] and duplicate["match_status"] == "duplicate_skip"
        assert duplicate["detected_aweme_id"] == expected_id
        assert duplicate["match_reason"] == "MATCHED_BY_CONTENT_SHA256"
        assert duplicate["matched_work_id"] == work_id
        response = await client.patch(
            f"{IMPORTS}/batches/{duplicate_id}/items/{duplicate['id']}",
            headers=ORIGIN,
            json={"selected": True},
        )
        assert response.status_code == 200, response.text
        reimport = await commit_batch(client, duplicate_id, attach_relation_on_duplicate=True)
        assert reimport["items_skipped"] == 1
        assert (await client.get(f"/api/v1/works/{work_id}")).json()["relations"] == [relation]
        account = await app.state.jobs.create_account("Retry fixture")
        retry = await client.post(f"/api/v1/works/{work_id}/retry", json={"account_id": account.id})
        assert retry.status_code == 422 and retry.json()["error"]["code"] == "UNSUPPORTED_OPERATION"
        with pytest.raises(ValueError, match="aweme_id"):
            await app.state.jobs.create_sync_job(
                account.id, "manual_url", "single", "manual", target_ref=expected_id
            )


@pytest.mark.parametrize("change", ["bytes", "symlink", "bytes_with_preserved_mtime"])
async def test_directory_symlink_and_hardlink_skipped_and_changed_input_rejected(tmp_path, change):
    source = tmp_path / "incoming"
    source.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    content = png(b"\x30\x41\x52")
    target = source / "local.png"
    target.write_bytes(content)
    external_file = outside / "secret.key"
    external_file.write_bytes(content)
    (source / "link").symlink_to(outside, target_is_directory=True)
    (source / "secret.png").symlink_to(external_file)
    os.link(external_file, source / "hardlink.png")
    external_mtime = external_file.stat().st_mtime_ns
    app = app_for(tmp_path, import_dir=source)
    async with client_for(app) as client:
        config = (await client.get(f"{IMPORTS}/config")).json()
        assert config["directory_scan_enabled"] and config["scan_root_display"] == "/import"
        assert (
            await client.get(f"{IMPORTS}/directories", params={"subpath": "link"})
        ).status_code == 404
        started = await client.post(f"{IMPORTS}/scans", headers=ORIGIN, json={})
        assert started.status_code == 202, started.text
        batch_id = started.json()["id"]
        batch = await wait_for(client, batch_id, "preview_ready")
        assert batch["items_total"] == 1
        assert "HARDLINK_SKIPPED" in batch["warnings"]
        assert "SPECIAL_FILE_SKIPPED" in batch["warnings"]
        if change == "symlink":
            target.unlink()
            target.symlink_to(external_file)
        else:
            info = target.stat()
            target.write_bytes(png(b"\x77\xff\x11"))
            if change == "bytes_with_preserved_mtime":
                assert target.stat().st_size == info.st_size
                os.utime(target, ns=(info.st_atime_ns, info.st_mtime_ns))
        assert (
            await client.post(f"{IMPORTS}/batches/{batch_id}/commit", headers=ORIGIN)
        ).status_code == 202
        failed = await wait_for(client, batch_id, "failed")
        assert failed["items_failed"] == 1
        item = (await client.get(f"{IMPORTS}/batches/{batch_id}/items")).json()["items"][0]
        assert item["error_code"] == "SOURCE_FILE_CHANGED"
        assert (await client.get("/api/v1/works")).json()["total"] == 0
        assert external_file.read_bytes() == content
        assert external_file.stat().st_mtime_ns == external_mtime
        assert (source / "link").is_symlink() and (source / "secret.png").is_symlink()
        assert (source / "hardlink.png").samefile(external_file)


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="Requires ffmpeg")
async def test_directory_merge_keeps_raw_and_cancels_fulfilled_download(tmp_path):
    source = tmp_path / "incoming"
    (source / "videos").mkdir(parents=True)
    (source / "metadata").mkdir()
    aweme_id = "7123456789012345678"
    video = source / "videos" / f"{aweme_id}.mp4"
    make_video(video, "red")
    (source / "metadata" / f"{aweme_id}.json").write_text(
        f'{{"aweme_id":"{aweme_id}","title":"New title","published_at":"2025-02-01 20:00:00"}}'
    )
    app = app_for(tmp_path, import_dir=source)
    async with client_for(app) as client:
        work = await app.state.works.upsert_work(
            aweme_id,
            {
                "aweme_id": aweme_id,
                "desc": "Keep this title",
                "video": {"play_addr": {"url_list": ["https://media.example.com/video.mp4"]}},
                "author": {"uid": "123"},
                "work_type": "video",
            },
            assets=(AssetCandidate("video_primary"), AssetCandidate("cover_origin")),
        )
        async with app.state.db_manager.read_session() as session:
            asset = await session.scalar(
                select(MediaAsset).where(
                    MediaAsset.work_id == work.id,
                    MediaAsset.role == "video_primary",
                )
            )
        task = await app.state.jobs.create_download_task(work.id, asset.id)
        scheduled = await app.state.jobs.create_download_task(
            work.id, asset.id, status="failed", attempt_count=1,
            error_code="DOWNLOAD_TIMEOUT", next_retry_at="2030-01-01T00:00:00Z",
        )
        await app.state.works.set_asset_status(asset.id, "failed", last_error="Old failure")
        archive = app.state.library_layout.work_dir(work.storage_rel_dir, aweme_id=aweme_id)
        raw_initial = (archive / "raw_initial.json").read_bytes()
        raw_latest = (archive / "raw_latest.json").read_bytes()

        response = await client.post(f"{IMPORTS}/scans", headers=ORIGIN, json={})
        batch_id = response.json()["id"]
        batch = await wait_for(client, batch_id, "preview_ready")
        assert batch["items_total"] == batch["items_merge"] == 1
        (item,) = (await client.get(f"{IMPORTS}/batches/{batch_id}/items")).json()["items"]
        assert len(item["files"]) == 2
        assert (
            await client.post(f"{IMPORTS}/batches/{batch_id}/commit", headers=ORIGIN)
        ).status_code == 202
        completed = await wait_for(client, batch_id, "succeeded")
        assert completed["items_merged"] == 1
        detail = (await client.get(f"/api/v1/works/{work.id}")).json()
        assert detail["desc_text"] == "Keep this title"
        assert detail["published_at"] == "2025-02-01T12:00:00.000000Z"
        assert detail["storage_rel_dir"] == work.storage_rel_dir
        assert detail["archive_status"] == "archived"
        assert (archive / "video.mp4").read_bytes() == video.read_bytes()
        assert (archive / "cover.jpeg").is_file()
        assert (archive / "cover_thumb.webp").is_file()
        assert (archive / "raw_initial.json").read_bytes() == raw_initial
        assert (archive / "raw_latest.json").read_bytes() == raw_latest
        async with app.state.db_manager.read_session() as session:
            restored = await session.get(MediaAsset, asset.id)
            assert (restored.status, restored.last_error) == ("ready", None)
        video_meta = next(
            asset for asset in read_work_meta_json(archive)["assets"]
            if asset["role"] == "video_primary"
        )
        assert type(video_meta["is_h265"]) is int and video_meta["is_h265"] == 0
        fulfilled = await app.state.jobs.get(DownloadTask, task.id)
        assert (fulfilled.status, fulfilled.last_error) == ("canceled", "Fulfilled by local import")
        assert (await app.state.jobs.get(DownloadTask, scheduled.id)).next_retry_at is None


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="Requires ffmpeg")
async def test_detects_and_commits_supported_sidecar_formats(tmp_path):
    source = tmp_path / "incoming"
    for directory in ("vault", "videos", "covers", "meta"):
        (source / directory).mkdir(parents=True)
    ids = {
        name: str(7123456789012345600 + i)
        for i, name in enumerate(
            ("detail", "listed", "vault", "ytdlp", "locale", "array", "mapping", "nfo", "txt")
        )
    }
    template = tmp_path / "template.mp4"
    make_video(template, "blue")
    for name in ("detail", "ytdlp", "nfo", "txt"):
        shutil.copyfile(template, source / f"{name}.mp4")
    for name in ("listed", "array", "mapping"):
        shutil.copyfile(template, source / f"{ids[name]}.mp4")
    make_video(source / "other.mp4", "yellow")
    shutil.copyfile(template, source / "vault/video.mp4")
    shutil.copyfile(template, source / f"videos/{ids['locale']}.mp4")
    subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-i",
            str(template),
            "-frames:v",
            "1",
            "-threads",
            "1",
            str(source / f"covers/{ids['locale']}.jpg"),
        ],
        check=True,
    )
    put_json(
        source / "detail.json", {"response": {"aweme_detail": raw_video(ids["detail"], "Detail")}}
    )
    put_json(source / "list.json", {"data": {"aweme_list": [raw_video(ids["listed"], "Listed")]}})
    put_json(
        source / "vault/meta.json",
        {"schema_version": 1, "aweme_id": ids["vault"], "desc_text": "Vault export"},
    )
    put_json(source / "vault/raw_latest.json", raw_video(ids["vault"], "Upstream title"))
    put_json(
        source / "ytdlp.info.json",
        {"extractor_key": "Douyin", "id": ids["ytdlp"], "title": "Douyin info", "duration": 1.25},
    )
    put_json(
        source / "other.info.json",
        {"extractor_key": "Youtube", "id": "7123456789012345999", "title": "Other site"},
    )
    put_json(
        source / f"meta/{ids['locale']}.json",
        {"作品ID": ids["locale"], "作品标题": "中英混合", "uploader": "Fixture", "话题": "#备份"},
    )
    put_json(
        source / "array.json",
        [
            {
                "Video_ID": ids["array"],
                "Title": "Batch array",
                "webpage_url": f"https://www.douyin.com/video/{ids['array']}",
            }
        ],
    )
    put_json(source / "mapping.json", {ids["mapping"]: {"标题": "Batch mapping"}})
    (source / "nfo.nfo").write_text(
        f'<movie><title>NFO title</title><uniqueid type="douyin">{ids["nfo"]}</uniqueid>'
        "<tag>Archive</tag></movie>",
        encoding="utf-8",
    )
    (source / "txt.txt").write_text(
        f"标题：分享文案\nhttps://www.douyin.com/video/{ids['txt']}?from=share\n#备份 #抖音",
        encoding="utf-8",
    )

    app = app_for(tmp_path, import_dir=source)
    async with client_for(app) as client:
        preview, items = await scan_directory(client)
        assert preview["items_total"] == 10
        by_id = {item["detected_aweme_id"]: item for item in items}
        for name, expected_format, title in (
            ("detail", "douyin_raw", "Detail"),
            ("listed", "douyin_raw", "Listed"),
            ("vault", "dy_vault", "Vault export"),
            ("ytdlp", "ytdlp_info", "Douyin info"),
            ("locale", "flat_json", "中英混合"),
            ("array", "flat_json", "Batch array"),
            ("mapping", "flat_json", "Batch mapping"),
            ("nfo", "nfo_xml", "NFO title"),
            ("txt", "sidecar_txt", "分享文案"),
        ):
            item = by_id[ids[name]]
            assert (item["detected_format"], item["display_title"], item["work_type"]) == (
                expected_format,
                title,
                "video",
            )
            assert item["match_status"] == "new", item
        (foreign,) = [item for item in items if item["is_local_id"]]
        assert re.fullmatch(r"local_[0-9a-f]{16}", foreign["detected_aweme_id"])
        assert foreign["display_title"] == "Other site"
        assert "NON_DOUYIN_EXTRACTOR" in foreign["warnings"]
        assert by_id[ids["ytdlp"]]["parsed_metadata"]["duration_ms"] == 1250
        cross_directory = by_id[ids["locale"]]
        assert cross_directory["author_nickname"] == "Fixture"
        assert "DUPLICATE_IN_BATCH" not in cross_directory["warnings"]
        assert {file["role"]: file["rel_path"] for file in cross_directory["files"]} == {
            "video_primary": f"videos/{ids['locale']}.mp4",
            "cover_origin": f"covers/{ids['locale']}.jpg",
            None: f"meta/{ids['locale']}.json",
        }
        assert by_id[ids["txt"]]["parsed_metadata"]["hashtags"] == ["备份", "抖音"]
        assert by_id[ids["nfo"]]["parsed_metadata"]["hashtags"] == ["Archive"]
        assert by_id[ids["txt"]]["parsed_metadata"]["share_url"] == (
            f"https://www.douyin.com/video/{ids['txt']}"
        )

        result = await commit_batch(client, preview["id"])
        assert result["items_imported"] == 10
        works = (await client.get("/api/v1/works", params={"source": "local_import"})).json()
        archived = {work["aweme_id"]: work for work in works["items"]}
        for name, identity in ids.items():
            work = archived[identity]
            detail = (await client.get(f"/api/v1/works/{work['id']}")).json()
            archive = app.state.library_layout.work_dir(
                detail["storage_rel_dir"], aweme_id=identity
            )
            raw_expected = name in {"detail", "listed", "vault"}
            for variant in ("initial", "latest"):
                assert (archive / f"raw_{variant}.json").exists() == raw_expected
                raw = await client.get(
                    f"/api/v1/works/{work['id']}/raw", params={"variant": variant}
                )
                assert raw.status_code == (200 if raw_expected else 404), raw.text
                if raw_expected:
                    assert raw.json()["aweme_id"] == identity
            provenance = await client.get(
                f"/api/v1/works/{work['id']}/raw", params={"variant": "import_source"}
            )
            assert provenance.status_code == 200, provenance.text
            assert provenance.json()["detected_format"] == by_id[identity]["detected_format"]
            assert str(tmp_path) not in provenance.text


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="Requires ffmpeg")
async def test_archive_root_merge_never_rewrites_existing_payloads(tmp_path):
    source = tmp_path / "incoming"
    source.mkdir()
    identity = "7123456789012345650"
    first_raw = raw_video(identity, "Original upstream title")
    put_json(
        source / "meta.json",
        {"schema_version": 1, "aweme_id": identity, "desc_text": "Original archived title"},
    )
    put_json(source / "raw_initial.json", first_raw)
    put_json(source / "raw_latest.json", {**first_raw, "desc": "Original latest title"})
    make_video(source / "video.mp4", "red")
    make_video(source / "loose.mp4", "blue")

    app = app_for(tmp_path, import_dir=source)
    async with client_for(app) as client:
        preview, items = await scan_directory(client)
        (item,) = [item for item in items if item["detected_aweme_id"] == identity]
        assert item["detected_format"] == "dy_vault"
        assert {file["rel_path"] for file in item["files"]} == {
            "meta.json",
            "raw_initial.json",
            "raw_latest.json",
            "video.mp4",
        }
        (loose,) = [item for item in items if item["is_local_id"]]
        assert [file["rel_path"] for file in loose["files"]] == ["loose.mp4"]
        assert (await commit_batch(client, preview["id"]))["items_imported"] == 2
        (work,) = (await client.get("/api/v1/works", params={"q": identity})).json()["items"]
        work_url = f"/api/v1/works/{work['id']}"
        original = (await client.get(work_url)).json()
        assert original["archive_status"] == "archived"
        archive = app.state.library_layout.work_dir(original["storage_rel_dir"], aweme_id=identity)
        paths = [
            archive / filename
            for filename in (
                "video.mp4",
                "cover.jpeg",
                "cover_thumb.webp",
                "raw_initial.json",
                "raw_latest.json",
                "import_source.json",
            )
        ]
        snapshot = [
            (hashlib.sha256(path.read_bytes()).hexdigest(), path.stat().st_mtime_ns)
            for path in paths
        ]
        initial, latest = (path.read_bytes() for path in paths[3:5])
        assert json.loads(initial)["desc"] == "Original upstream title"
        assert json.loads(latest)["desc"] == "Original latest title"

        (source / "loose.mp4").unlink()
        (source / "video.mp4").unlink()
        make_video(source / "video.mp4", "green")
        assert hashlib.sha256((source / "video.mp4").read_bytes()).hexdigest() != snapshot[0][0]
        for variant in ("initial", "latest"):
            put_json(
                source / f"raw_{variant}.json",
                {
                    **first_raw,
                    "desc": "Replacement",
                    "author": {"uid": "456", "nickname": "Changed"},
                },
            )
        put_json(
            source / "meta.json",
            {
                "schema_version": 1,
                "aweme_id": identity,
                "desc_text": "Changed archived title",
                "published_at": "2025-02-01 20:00:00",
                "hashtags": ["Fixture"],
            },
        )
        preview, (item,) = await scan_directory(client)
        assert item["match_status"] == "merge_missing"
        assert item["diff"]["missing_fields"] == ["hashtags", "published_at"]
        assert not item["diff"]["missing_assets"]
        assert (
            not item["diff"]["will_write_raw_initial"] and not item["diff"]["will_write_raw_latest"]
        )
        assert (await commit_batch(client, preview["id"]))["items_merged"] == 1
        updated = (await client.get(work_url)).json()
        for field in (
            "desc_text",
            "author",
            "work_type",
            "duration_ms",
            "storage_rel_dir",
            "archived_at",
        ):
            assert updated[field] == original[field]
        assert updated["published_at"] == "2025-02-01T12:00:00.000000Z"
        assert [
            (hashlib.sha256(path.read_bytes()).hexdigest(), path.stat().st_mtime_ns)
            for path in paths
        ] == snapshot
        assert [path.read_bytes() for path in paths[3:5]] == [initial, latest]
        (local_relation,) = updated["relations"]
        assert (
            local_relation["account_id"] is None and local_relation["source_type"] == "local_import"
        )
        _, (duplicate,) = await scan_directory(client)
        assert duplicate["match_status"] == "duplicate_skip"
        assert duplicate["match_reason"] == "ALREADY_ARCHIVED"

        account = await app.state.jobs.create_account("Deep scan fixture")
        await app.state.works.upsert_work_relation(account.id, work["id"], "like")
        job = await app.state.jobs.create_sync_job(
            account.id, "like", "deep", "manual", status="running"
        )
        assert await app.state.works.reconcile_deep_scan(
            job.id,
            completed=True,
            completed_sources=["like"],
        ) == {work["id"]}
        after_scan = (await client.get(work_url)).json()
        assert after_scan["availability"] == "missing_from_source"
        assert {row["source_type"]: row["state"] for row in after_scan["relations"]} == {
            "like": "removed_from_source",
            "local_import": "present",
        }
        assert [
            (hashlib.sha256(path.read_bytes()).hexdigest(), path.stat().st_mtime_ns)
            for path in paths
        ] == snapshot


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="Requires ffmpeg")
async def test_numeric_filenames_remain_local_and_live_photos_pair_by_slide(tmp_path):
    source = tmp_path / "incoming"
    source.mkdir()
    timestamp_names = ("20250101123045", "20250101123045123", "1735734645", "1735734645000")
    for name, color in zip(
        (*timestamp_names, "vlog_1", "vlog_2"),
        ("red", "blue", "green", "white", "black", "yellow"),
        strict=True,
    ):
        make_video(source / f"{name}.mp4", color)
    for order, color in ((1, b"\x01\x21\x45"), (2, b"\x31\x21\x45")):
        (source / f"album_{order:02}.png").write_bytes(png(color))
        make_video(source / f"album_{order:02}_live.mp4", "purple")
    app = app_for(tmp_path, import_dir=source)
    async with client_for(app) as client:
        preview, items = await scan_directory(client)
        assert preview["items_total"] == 7
        videos = {
            file["rel_path"]: item["detected_aweme_id"]
            for item in items
            for file in item["files"]
            if file["role"] == "video_primary"
        }
        assert videos.keys() == {f"{name}.mp4" for name in (*timestamp_names, "vlog_1", "vlog_2")}
        for name, identity in videos.items():
            digest = hashlib.sha256((source / name).read_bytes()).hexdigest()
            assert identity == f"local_{digest[:16]}"
        assert videos["vlog_1.mp4"] != videos["vlog_2.mp4"]
        (album,) = [item for item in items if item["work_type"] == "live_album"]
        assert {
            file["rel_path"]: (file["role"], file["sort_order"]) for file in album["files"]
        } == {
            "album_01.png": ("image_slide", 1),
            "album_02.png": ("image_slide", 2),
            "album_01_live.mp4": ("live_photo_video", 1),
            "album_02_live.mp4": ("live_photo_video", 2),
        }


@pytest.mark.parametrize("prefix", ["/", "/etc", "/proc", "/root", "data", "library/subdir", "."])
def test_rejects_restricted_or_overlapping_import_root(tmp_path, prefix):
    with pytest.raises(ValidationError, match="restricted location|must be separate"):
        app_for(tmp_path, import_dir=tmp_path / prefix)


@pytest.mark.parametrize("path", ["../outside", "/etc", "C:\\secret", "C:secret"])
async def test_rejects_invalid_directory_subpaths(tmp_path, path):
    source = tmp_path / "incoming"
    source.mkdir()
    async with client_for(app_for(tmp_path, import_dir=source)) as client:
        browse = await client.get(f"{IMPORTS}/directories", params={"subpath": path})
        scan = await client.post(f"{IMPORTS}/scans", headers=ORIGIN, json={"subpath": path})
        assert browse.status_code == scan.status_code == 422


async def test_import_csrf_in_local_mode_and_bearer_in_password_mode(tmp_path):
    async with client_for(app_for(tmp_path / "local")) as client:
        for path in (
            "scans",
            "uploads",
            "uploads/1/files",
            "uploads/1/scan",
            "batches/1/commit",
            "batches/1/cancel",
        ):
            for headers in ({}, {"Origin": "https://evil.example"}):
                response = await client.post(f"{IMPORTS}/{path}", headers=headers)
                assert response.status_code == 403, (path, response.text)
                assert response.json()["error"]["code"] == "FORBIDDEN"
        assert (await client.post(f"{IMPORTS}/uploads", headers=ORIGIN)).status_code == 201

    password = "local import test password"
    app = app_for(tmp_path / "password", auth_mode="password", admin_password=password)
    async with client_for(app) as client:
        login = await client.post("/api/v1/auth/login", headers=ORIGIN, json={"password": password})
        assert login.status_code == 200, login.text
        issued = await client.post(
            "/api/v1/auth/api-keys", headers=ORIGIN, json={"name": "Import tests"}
        )
        assert issued.status_code == 201, issued.text
        client.cookies.clear()
        bearer = {"Authorization": f"Bearer {issued.json()['key']}"}
        created = await client.post(f"{IMPORTS}/uploads", headers=bearer)
        assert created.status_code == 201, created.text
        batch_id = created.json()["id"]
        uploaded = await client.post(
            f"{IMPORTS}/uploads/{batch_id}/files",
            headers=bearer,
            files={"files": ("sample.png", png(b"\x10\x20\x30"))},
        )
        assert uploaded.status_code == 200, uploaded.text


@pytest.mark.parametrize(
    "path",
    ["../outside", "nul\x00name", "/etc/file", "C:\\secret", "[]", "[" * 2000 + "]" * 2000],
    ids=["parent", "nul", "absolute", "drive", "empty-vector", "nested-vector"],
)
async def test_invalid_upload_relative_paths_are_rolled_back(tmp_path, path):
    app = app_for(tmp_path)
    async with client_for(app) as client:
        batch_id = (await client.post(f"{IMPORTS}/uploads", headers=ORIGIN)).json()["id"]
        result = await client.post(
            f"{IMPORTS}/uploads/{batch_id}/files",
            headers=ORIGIN,
            files=[
                ("files", ("sample.png", png(b"\x10\x20\x30"))),
                ("relative_paths", (None, path)),
            ],
        )
        assert result.status_code == 422, result.text
        assert not list(app.state.library_layout.import_batch_dir(batch_id).glob("*.blob"))


async def test_canceled_upload_releases_staging_and_upload_flags(tmp_path):
    app = app_for(tmp_path)
    staged = asyncio.Event()

    async def body():
        yield (
            b'--dy-boundary\r\nContent-Disposition: form-data; name="files"; filename="new.png"\r\n'
            b"Content-Type: image/png\r\n\r\n" + png(b"\x10\x20\x30")
        )
        staged.set()
        await asyncio.Future()

    async with client_for(app) as client:
        batch_id = (await client.post(f"{IMPORTS}/uploads", headers=ORIGIN)).json()["id"]
        url = f"{IMPORTS}/uploads/{batch_id}/files"
        first = await client.post(url, headers=ORIGIN, files={"files": ("old.png", png(b"\x01\x02\x03"))})
        assert first.status_code == 200, first.text
        task = asyncio.create_task(client.post(
            url,
            headers={**ORIGIN, "Content-Type": "multipart/form-data; boundary=dy-boundary"},
            content=body(),
        ))
        try:
            await asyncio.wait_for(staged.wait(), timeout=5)
            stage = app.state.library_layout.import_batch_dir(batch_id)
            assert len(list(stage.glob("*.blob"))) == 2
            canceled = await client.post(f"{IMPORTS}/batches/{batch_id}/cancel", headers=ORIGIN)
            assert canceled.json()["status"] == "canceled"
        finally:
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task

        assert batch_id not in app.state.importer._uploading
        assert batch_id not in app.state.importer._upload_canceled
        assert not stage.exists()
        async with app.state.db_manager.read_session() as session:
            assert await session.scalar(select(func.count(ImportStagingFile.id))) == 0


@pytest.mark.parametrize(
    ("file_mb", "batch_mb", "part_chunk_counts", "message"),
    [(1, 3, (24,), "file size"), (2, 1, (12, 12), "batch size")],
)
async def test_streaming_upload_stops_at_quota_and_discards_request(
    tmp_path, file_mb, batch_mb, part_chunk_counts, message
):
    app = app_for(tmp_path, import_max_upload_mb=batch_mb)
    completed_body = False
    block = b"x" * (64 * 1024)
    bytes_sent = 0

    async def body():
        nonlocal completed_body, bytes_sent
        for index, chunks in enumerate(part_chunk_counts):
            yield (
                "--dy-boundary\r\n"
                f'Content-Disposition: form-data; name="files"; filename="part{index}.mp4"\r\n'
                "Content-Type: video/mp4\r\n\r\n"
            ).encode()
            for _ in range(chunks):
                bytes_sent += len(block)
                yield block
            yield b"\r\n"
        completed_body = True
        yield b"--dy-boundary--\r\n"

    async with client_for(app) as client:
        settings = await client.patch("/api/v1/settings", json={"max_video_size_mb": file_mb})
        assert settings.status_code == 200, settings.text
        batch_id = (await client.post(f"{IMPORTS}/uploads", headers=ORIGIN)).json()["id"]
        rejected = await client.post(
            f"{IMPORTS}/uploads/{batch_id}/files",
            headers={**ORIGIN, "Content-Type": "multipart/form-data; boundary=dy-boundary"},
            content=body(),
        )
        assert rejected.status_code == 413, rejected.text
        assert rejected.json()["error"]["code"] == "IMPORT_UPLOAD_LIMIT"
        assert message in rejected.json()["error"]["message"]
        assert not completed_body and bytes_sent > 1024 * 1024
        assert not list(app.state.library_layout.import_batch_dir(batch_id).glob("*.blob"))
        batch = (await client.get(f"{IMPORTS}/batches/{batch_id}")).json()
        assert (batch["uploaded_files"], batch["uploaded_bytes"]) == (0, 0)
        async with app.state.db_manager.read_session() as session:
            assert await session.scalar(select(func.count(ImportStagingFile.id))) == 0


async def test_scan_rejects_unsafe_xml_and_spoofed_media_and_redacts_raw(tmp_path):
    source = tmp_path / "incoming"
    source.mkdir()
    outside = tmp_path / "secret.key"
    outside.write_text("SYNTHETIC_DO_NOT_READ", encoding="utf-8")
    (source / "unsafe.nfo").write_text(
        f'<!DOCTYPE movie [<!ENTITY external SYSTEM "{outside.as_uri()}">]>'
        "<movie><title>&external;</title></movie>",
        encoding="utf-8",
    )
    (source / "fake.mp4").write_text("<!doctype html><title>Not MP4</title>", encoding="utf-8")
    identity = "7123456789012345661"
    (source / f"{identity}.png").write_bytes(png(b"\x88\x22\x33"))
    secrets = {
        "Cookie": "synthetic-cookie",
        "msToken": "synthetic-ms",
        "sessionid": "synthetic-sid",
    }
    put_json(
        source / f"{identity}.json",
        {
            "aweme_detail": {
                "aweme_id": identity,
                "desc": "Test image",
                "images": [{"url_list": ["https://media.example.com/image.png"]}],
                "author": {"uid": "123"},
                "request_headers": secrets,
            },
            "capture_path": str(source),
            **secrets,
        },
    )
    app = app_for(tmp_path, import_dir=source)
    async with client_for(app) as client:
        preview, (item,) = await scan_directory(client)
        assert {"UNSAFE_NFO_XML", "UNSUPPORTED_MEDIA_FORMAT"} <= set(preview["warnings"])
        assert item["detected_aweme_id"] == identity
        assert {file["rel_path"] for file in item["files"]} == {
            f"{identity}.png",
            f"{identity}.json",
        }
        await commit_batch(client, preview["id"])
        (work,) = (await client.get("/api/v1/works")).json()["items"]
        raw_url = f"/api/v1/works/{work['id']}/raw"
        for variant in ("initial", "latest", "import_source"):
            result = await client.get(raw_url, params={"variant": variant})
            assert result.status_code == 200, result.text
            assert all(secret not in result.text for secret in secrets.values())
            assert str(tmp_path) not in result.text and "SYNTHETIC_DO_NOT_READ" not in result.text
            if variant != "import_source":
                assert set(result.json()["request_headers"].values()) == {"[REDACTED]"}
        detail = (await client.get(f"/api/v1/works/{work['id']}")).json()
        archive = app.state.library_layout.work_dir(detail["storage_rel_dir"], aweme_id=identity)
        for name in ("raw_initial.json", "raw_latest.json", "import_source.json"):
            on_disk = (archive / name).read_text(encoding="utf-8")
            assert all(secret not in on_disk for secret in secrets.values())
            assert str(tmp_path) not in on_disk


async def test_import_startup_recovers_active_batches_and_sweeps_orphan_staging(tmp_path):
    app = app_for(tmp_path)
    outside = tmp_path / "outside"
    outside.mkdir()
    sentinel = outside / "sentinel"
    sentinel.write_bytes(b"keep me")
    async with client_for(app):
        root = app.state.library_layout.import_tmp_dir
        async with app.state.db_manager.write_transaction() as session:
            batches = [
                ImportBatch(mode="upload", status="uploading"),
                ImportBatch(mode="directory", status="scanning", source_subpath=""),
                ImportBatch(mode="upload", status="running", items_imported=1),
            ]
            session.add_all(batches)
            await session.flush()
            session.add_all([
                ImportItem(
                    batch_id=batches[-1].id, group_key=f"item-{selected}",
                    detected_format="unknown", match_status="new", selected=selected,
                )
                for selected in (0, 1)
            ])
            for batch in batches:
                staging = root / str(batch.id)
                staging.mkdir()
                (staging / "000001_123456789abc.blob").write_bytes(b"old")
                (staging / "other").symlink_to(outside, target_is_directory=True)
                if batch.mode == "upload":
                    session.add(
                        ImportStagingFile(
                            batch_id=batch.id,
                            blob_name="000001_123456789abc.blob",
                            rel_path="sample.mp4",
                            file_size_bytes=3,
                        )
                    )
            ids = [batch.id for batch in batches]
        (root / "999").mkdir()
        (root / "999/untracked.blob").write_bytes(b"orphan")
        (root / "1000").symlink_to(outside, target_is_directory=True)

    app = app_for(tmp_path)
    async with client_for(app) as client:
        batches = [(await client.get(f"{IMPORTS}/batches/{identity}")).json() for identity in ids]
        assert [row["status"] for row in batches] == ["failed", "failed", "partial_succeeded"]
        assert {row["error_code"] for row in batches} == {"IMPORT_INTERRUPTED"}
        assert all(row["finished_at"] is not None for row in batches)
        assert list(root.iterdir()) == []
        assert list(outside.iterdir()) == [sentinel] and sentinel.read_bytes() == b"keep me"
        async with app.state.db_manager.read_session() as session:
            assert await session.scalar(select(func.count(ImportStagingFile.id))) == 0
            assert (await session.execute(
                select(ImportItem.selected, ImportItem.commit_status).order_by(ImportItem.selected)
            )).all() == [(0, "pending"), (1, "canceled")]


def test_upgrade_preserves_fts_and_relation_sequence_and_guards_downgrade(tmp_path):
    path = tmp_path / "upgrade.db"
    config = Config(Path(__file__).resolve().parents[2] / "alembic.ini")
    config.attributes["sqlalchemy_url"] = URL.create("sqlite", database=str(path))
    command.upgrade(config, "0001")
    with sqlite3.connect(path) as db:
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("INSERT INTO accounts(label,created_at,updated_at) VALUES ('A','a','a')")
        db.execute("""
            INSERT INTO works(aweme_id,desc_text,storage_rel_dir,first_seen_at,last_seen_at,created_at,updated_at)
            VALUES ('123456','searchable before upgrade','works/unknown/123456','a','a','a','a')
        """)
        db.execute("""
            INSERT INTO work_relations(id,account_id,work_id,source_type,first_seen_at,last_seen_at)
            VALUES (39,1,1,'like','a','a'), (40,1,1,'bookmark','a','a')
        """)
        db.execute("DELETE FROM work_relations WHERE id=40")
        db.execute("""
            INSERT INTO system_events(account_id,work_id,level,category,code,message,created_at)
            VALUES (1,1,'info','sync','LEGACY_EVENT','Legacy sync event','a')
        """)
    command.upgrade(config, "head")
    with sqlite3.connect(path) as db:
        db.execute("PRAGMA foreign_keys=ON")
        with pytest.raises(sqlite3.IntegrityError, match="ck_works_has_import_source"):
            db.execute("UPDATE works SET has_import_source = 2 WHERE id = 1")
        assert db.execute("SELECT id, label FROM accounts").fetchall() == [(1, "A")]
        assert db.execute(
            "SELECT id, account_id, work_id, source_type FROM work_relations"
        ).fetchall() == [(39, 1, 1, "like")]
        assert db.execute("SELECT account_id, work_id, code FROM system_events").fetchall() == [
            (1, 1, "LEGACY_EVENT")
        ]
        assert db.execute(
            "SELECT rowid FROM works_fts WHERE works_fts MATCH 'searchable'"
        ).fetchone() == (1,)
        db.execute("UPDATE works SET desc_text='modified after upgrade' WHERE id=1")
        assert db.execute(
            "SELECT rowid FROM works_fts WHERE works_fts MATCH 'modified'"
        ).fetchone() == (1,)
        assert (
            db.execute("SELECT rowid FROM works_fts WHERE works_fts MATCH 'searchable'").fetchone()
            is None
        )
        db.execute("""
            INSERT INTO works(aweme_id,desc_text,storage_rel_dir,first_seen_at,last_seen_at,created_at,updated_at)
            VALUES ('123457','newly indexed','works/unknown/123457','a','a','a','a')
        """)
        assert db.execute(
            "SELECT rowid FROM works_fts WHERE works_fts MATCH 'newly'"
        ).fetchone() == (2,)
        db.execute("DELETE FROM works WHERE id=2")
        assert (
            db.execute("SELECT rowid FROM works_fts WHERE works_fts MATCH 'newly'").fetchone()
            is None
        )
        local = db.execute("""
            INSERT INTO work_relations(account_id,work_id,source_type,first_seen_at,last_seen_at)
            VALUES (NULL,1,'local_import','a','a')
        """)
        assert local.lastrowid == 41
        assert not db.execute("PRAGMA foreign_key_check").fetchall()
        with pytest.raises(sqlite3.IntegrityError):
            db.execute("""
                INSERT INTO work_relations(account_id,work_id,source_type,first_seen_at,last_seen_at)
                VALUES (NULL,1,'local_import','a','a')
            """)
    with pytest.raises(RuntimeError, match="local import relations or events"):
        command.downgrade(config, "0001")
    with sqlite3.connect(path) as db:
        db.execute("DELETE FROM work_relations WHERE source_type = 'local_import'")
        db.execute("""
            INSERT INTO works(aweme_id,storage_rel_dir,first_seen_at,last_seen_at,created_at,updated_at)
            VALUES ('local_0123456789abcdef','works/local/local_0123456789abcdef','a','a','a','a')
        """)
    with pytest.raises(RuntimeError, match="local work IDs"):
        command.downgrade(config, "0001")
    with sqlite3.connect(path) as db:
        db.execute("DELETE FROM works WHERE aweme_id = 'local_0123456789abcdef'")
    command.downgrade(config, "0001")
    with sqlite3.connect(path) as db:
        assert db.execute(
            "SELECT rowid FROM works_fts WHERE works_fts MATCH 'modified'"
        ).fetchone() == (1,)
