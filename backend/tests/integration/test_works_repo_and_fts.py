import asyncio
import hashlib
import json
from pathlib import Path

import pytest
from sqlalchemy import delete, select, text

from app.db.models import (
    ChangeLog,
    Collection,
    CollectionItem,
    DownloadTask,
    MediaAsset,
    Work,
    WorkRelation,
    WorkSnapshot,
)
from app.repositories import works_repo
from app.repositories.works_repo import AssetCandidate, calculate_archive_status
from app.storage.atomic import write_atomic_bytes
from app.storage.exporter import read_work_meta_json, write_raw_latest

_MP4 = b"\x00\x00\x00\x18ftypisom\x00\x00\x00\x00"
_PNG = b"\x89PNG\r\n\x1a\n"


def _payload(desc="猫去旅行真开心", **extra):
    return {
        "work_type": "video",
        "availability": "active",
        "desc": desc,
        "video": {"play_addr": {"url_list": ["https://example.com/video"]}},
        "author": {"sec_uid": "example-author", "unique_id": "demo123", "nickname": "演示作者"},
        **extra,
    }


def _candidates():
    return (
        AssetCandidate(
            "video_primary",
            urls=("https://example.com/video",),
            headers={
                "Cookie": "private",
                "User-Agent": "demo",
            },
        ),
        AssetCandidate("cover_origin", urls=("https://example.com/cover",)),
        AssetCandidate("author_avatar", urls=("https://example.com/avatar",)),
    )


@pytest.mark.parametrize("has_import_source", [0, 1])
async def test_upstream_ingest_keeps_placeholder_with_import_provenance(archive, has_import_source):
    db, works, _ = archive
    identity = "123456"
    storage_rel_dir = works.layout.compute_work_rel_dir(identity, None)
    async with db.write_transaction() as session:
        session.add(Work(
            aweme_id=identity, storage_rel_dir=storage_rel_dir, is_stub=1,
            archive_status="pending", has_import_source=has_import_source,
        ))
    if not has_import_source:
        directory = works.layout.work_dir(storage_rel_dir, aweme_id=identity)
        directory.mkdir(parents=True)
        (directory / "import_source.json").write_text("{}", encoding="utf-8")

    work = await works.upsert_work(identity, _payload(create_time=1767225600))
    assert work.storage_rel_dir == storage_rel_dir


async def test_deduplicated_ingest_raw_sidecars_and_offline_meta(archive):
    db, works, jobs = archive
    account = await jobs.create_account("Demo", sec_uid="example-account")
    movie = await works.upsert_work(
        "123456",
        _payload(create_time=1767225600, music={"title": "example audio"}),
        assets=_candidates(),
        metadata={"hashtags": ["旅行", "猫咪"]},
    )
    directory = works.layout.root / movie.storage_rel_dir
    raw_initial = (directory / "raw_initial.json").read_bytes()
    await works.upsert_work_relation(account.id, movie.id, "like", backfill=True)
    await works.upsert_work_relation(account.id, movie.id, "bookmark", backfill=True)
    for index in (1, 2):
        collection = await works.upsert_collection(account.id, f"remote-{index}", f"Demo {index}")
        await works.upsert_collection_item(collection.id, movie.id, backfill=True)

    duplicate = await works.upsert_work(
        movie.aweme_id,
        _payload("", create_time=1796083200, author={"uid": 123}),
        metadata={"music_title": None, "author_nickname": "", "desc_text": None},
    )
    assert duplicate.id == movie.id
    assert duplicate.storage_rel_dir == movie.storage_rel_dir
    assert duplicate.desc_text == movie.desc_text
    assert duplicate.author_nickname == "演示作者"
    assert duplicate.music_title == "example audio"
    assert (directory / "raw_initial.json").read_bytes() == raw_initial
    raw_latest = (directory / "raw_latest.json").read_bytes()
    denied = await works.upsert_work(
        movie.aweme_id,
        {"availability": "private_upstream", "desc": "private response"},
        upstream_reason="private",
    )
    for availability in ("active", "unknown"):
        await works.upsert_work(
            movie.aweme_id, {"availability": availability, "work_type": "video"}
        )
    assert (await works.get_work(movie.id)).availability == "private_upstream"
    with pytest.raises(ValueError):
        write_raw_latest(directory, {"availability": "private_upstream"})
    assert (directory / "raw_latest.json").read_bytes() == raw_latest
    assert (directory / "raw_initial.json").read_bytes() == raw_initial
    assert (directory / "raw_tombstone.json").exists()
    assert (await works.list_works(account_id=account.id)).total == 1
    assert (await works.list_works(source="like", collection_id=collection.id)).total == 1
    meta = read_work_meta_json(directory)
    assert meta["schema_version"] == 1 and meta["aweme_id"] == movie.aweme_id
    assert meta["availability"] == "private_upstream"
    assert meta["author"]["nickname"] == "演示作者" and meta["hashtags"] == ["旅行", "猫咪"]
    assert meta["statistics"] == {"digg": None, "comment": None, "collect": None, "share": None}
    assert meta["timestamps"]["disappeared_at"] == denied.disappeared_at
    assert len(meta["assets"]) == 3 and len(meta["relations"]) == 4
    assert meta["relations"][-1]["collection"]["remote_id"] == "remote-2"
    assert meta["relations"][0]["account"]["sec_uid"] == "example-account"
    async with db.read_session() as session:
        snapshots = list(
            await session.scalars(select(WorkSnapshot.reason).order_by(WorkSnapshot.id))
        )
        assert snapshots == ["initial", "availability_changed"]
        video = await session.scalar(select(MediaAsset).where(MediaAsset.role == "video_primary"))
        assert video.required_headers_json == '{"User-Agent": "demo"}'


async def test_stub_recovers_in_original_directory_and_records_availability(archive):
    db, works, _ = archive
    stub = await works.upsert_work(
        "230001", {"availability": "deleted_upstream"}, upstream_reason="is_delete"
    )
    directory = works.layout.root / stub.storage_rel_dir
    assert stub.is_stub == 1 and stub.archive_status == "metadata_only"
    assert stub.has_raw_initial == stub.has_raw_latest == 0 and stub.disappeared_at
    assert stub.storage_rel_dir == "works/unknown/230001"
    assert {p.name for p in directory.iterdir()} == {"raw_tombstone.json", "meta.json"}

    recovered = await works.upsert_work(
        stub.aweme_id, _payload(create_time=1767225600), assets=_candidates()
    )
    assert recovered.id == stub.id and recovered.storage_rel_dir == stub.storage_rel_dir
    assert recovered.is_stub == 0 and recovered.archive_status == "pending"
    assert recovered.has_raw_initial == recovered.has_raw_latest == 1
    assert (
        recovered.availability == "active"
        and recovered.disappeared_at is recovered.upstream_reason is None
    )
    assert {p.name for p in directory.iterdir()} == {
        "raw_tombstone.json",
        "raw_initial.json",
        "raw_latest.json",
        "meta.json",
    }
    async with db.read_session() as session:
        assert list(
            await session.scalars(select(WorkSnapshot.reason).order_by(WorkSnapshot.id))
        ) == [
            "initial",
            "availability_changed",
        ]


@pytest.mark.parametrize(
    ("statuses", "expected"),
    [
        ((), "metadata_only"),
        (("unavailable", "unavailable"), "metadata_only"),
        (("ready", "ready"), "archived"),
        (("pending", "pending"), "pending"),
        (("failed", "pending"), "downloading"),
        (("downloading", "unavailable"), "downloading"),
        (("unavailable", "ready"), "partial"),
        (("failed", "unavailable"), "failed"),
    ],
)
def test_archive_status_rules(statuses, expected):
    assets = [
        MediaAsset(role=role, status=status)
        for role, status in zip(
            ("video_primary", "cover_origin"),
            statuses,
        )
    ]
    assets += [
        MediaAsset(role="cover_thumb", status="failed"),
        MediaAsset(role="audio_bgm", status="failed"),
    ]
    assert calculate_archive_status("video", assets) == expected


def test_live_album_requires_live_segments_and_bgm_when_present():
    assets = [
        MediaAsset(role=role, status="ready")
        for role in (
            "image_slide",
            "image_slide",
            "live_photo_video",
            "audio_bgm",
            "cover_origin",
        )
    ]
    assets.append(MediaAsset(role="author_avatar", status="failed"))
    assert calculate_archive_status("live_album", assets) == "archived"
    for index in (2, 3):
        assets[index].status = "failed"
        assert calculate_archive_status("live_album", assets) == "partial"
        assets[index].status = "ready"


async def test_asset_updates_size_and_change_log(archive):
    db, works, jobs = archive
    work = await works.upsert_work("456789", _payload(), assets=_candidates())
    async with db.read_session() as session:
        assets = {row.role: row for row in await session.scalars(select(MediaAsset))}
        newest = await session.scalar(select(ChangeLog.seq).order_by(ChangeLog.seq.desc()).limit(1))
    video = assets["video_primary"]
    cover = assets["cover_origin"]
    avatar = assets["author_avatar"]
    task = await jobs.create_download_task(work.id, avatar.id)
    await jobs.update(DownloadTask, task.id, status="url_expired", last_error="sessionid=secret")
    await works.set_asset_status(avatar.id, "failed", file_size_bytes=99999)
    assert (await works.get_work(work.id)).total_size_bytes == 0
    for asset, filename, content, mime in (
        (video, "video.mp4", _MP4, "video/mp4"),
        (cover, "cover.png", _PNG, "image/png"),
    ):
        path = Path(work.storage_rel_dir) / filename
        result = await write_atomic_bytes(works.layout.root / path, works.layout.tmp_dir, content)
        row = await works.set_asset_status(
            asset.id,
            "ready",
            rel_path=path,
            mime_type=mime,
            sha256=result.sha256,
            file_size_bytes=result.file_size_bytes,
        )
        assert row.candidate_urls_json == "[]"
    await works.upsert_work(work.aweme_id, _payload(), assets=_candidates()[:2])
    assert (await works.set_asset_status(video.id, "failed", file_size_bytes=2)).status == "ready"
    current = await works.get_work(work.id)
    assert current.archive_status == "archived" and current.archived_at
    assert current.total_size_bytes == len(_MP4) + len(_PNG)
    async with db.read_session() as session:
        changes = list(
            await session.scalars(
                select(ChangeLog).where(ChangeLog.seq > newest).order_by(ChangeLog.seq)
            )
        )
        assert len(changes) == 4 and all(row.entity_id == work.id for row in changes)
        assert [row.seq for row in changes] == list(range(newest + 1, newest + 5))
        assert "secret" not in (await session.get(MediaAsset, avatar.id)).last_error
    assert {
        asset["filename"]
        for asset in read_work_meta_json(works.layout.root / work.storage_rel_dir)["assets"]
    } == {
        "video.mp4",
        "cover.png",
        None,
    }


async def test_trigram_like_id_and_external_content_updates(archive):
    db, works, _ = archive
    movie = await works.upsert_work(
        "1234567",
        _payload('猫去旅行真开心 a-b* c:d x"y 100% z_ z\\'),
        metadata={"music_title": "会消失的音乐"},
    )
    await works.upsert_work("2345678", _payload("旅游无关 1000 za z"))
    for query in (
        "猫",
        "旅行",
        "旅行真",
        "  旅行真 开心  ",
        "a-b*",
        "c:d",
        'x"y',
        "%",
        "_",
        "\\",
        "1234567",
    ):
        assert [work.id for work in (await works.list_works(q=query)).items] == [movie.id], query
    for query in ("123456", "猫 无关", 'xyz OR "bad', "不存在"):
        assert (await works.list_works(q=query)).total == 0
    async with db.write_transaction() as session:
        work = await session.get(Work, movie.id)
        work.desc_text = "替换文本 1234567"
        work.music_title = None
        work.author_unique_id = None
    assert (await works.list_works(q="旅行真")).total == 0
    assert (await works.list_works(q="会消失")).total == 0
    assert (await works.list_works(q="替换文")).total == 1
    async with db.write_transaction() as session:
        await session.execute(delete(MediaAsset).where(MediaAsset.work_id == movie.id))
        await session.execute(delete(WorkSnapshot).where(WorkSnapshot.work_id == movie.id))
        await session.execute(delete(Work).where(Work.id == movie.id))
        await session.execute(
            text("INSERT INTO works_fts(works_fts, rank) VALUES('integrity-check', 1)")
        )
    assert (await works.list_works(q="替换文")).total == 0


async def test_pagination_nulls_and_source_order(archive):
    _, works, jobs = archive
    account = await jobs.create_account("Demo")
    job = await jobs.create_sync_job(account.id, "like", "incremental", "manual")
    entries = []
    for index, date in enumerate((None, "2026-12-01T00:00:00Z", "2026-11-01T00:00:00Z", None)):
        work = await works.upsert_work(
            str(500001 + index), _payload(), metadata={"published_at": date}
        )
        relation = await works.upsert_work_relation(
            account.id,
            work.id,
            "like",
            job_id=job.id,
            offset_in_scope=index,
        )
        assert relation.sort_position == -job.id * 1_000_000 + index
        entries.append(work.id)

    for sort, expected in (
        ("published_desc", [entries[i] for i in (1, 2, 3, 0)]),
        ("published_asc", [entries[i] for i in (2, 1, 0, 3)]),
        ("source_order", entries),
    ):
        result = await works.list_works(sort=sort, source="like", page_size=1)
        visited = []
        while True:
            assert result.total == 4
            visited += [work.id for work in result.items]
            if result.next_cursor is None:
                break
            result = await works.list_works(
                sort=sort, source="like", page_size=1, cursor=result.next_cursor
            )
            assert result.page is None
        assert visited == expected

    first = await works.list_works(page=1, page_size=1)
    with pytest.raises(ValueError, match="mutually exclusive"):
        await works.list_works(page=2, cursor=first.next_cursor)
    with pytest.raises(ValueError, match="Invalid cursor"):
        await works.list_works(sort="published_desc", cursor=first.next_cursor)
    with pytest.raises(ValueError, match="Invalid cursor"):
        await works.list_works(cursor="%%%")
    with pytest.raises(ValueError, match="requires"):
        await works.list_works(sort="source_order")
    collection = await works.upsert_collection(account.id, "ordered", "Ordered")
    await works.upsert_collection_item(collection.id, entries[0])
    result = await works.list_works(sort="source_order", collection_id=collection.id)
    assert [work.id for work in result.items] == [entries[0]]
    with pytest.raises(ValueError, match="requires exactly one"):
        await works.list_works(sort="source_order", source="like", collection_id=collection.id)
    tail = await works.upsert_work("500099", _payload())
    relation = await works.upsert_work_relation(account.id, tail.id, "like", backfill=True)
    assert relation.sort_position == -job.id * 1_000_000 + 4
    assert (
        await works.upsert_work_relation(account.id, tail.id, "like", backfill=True)
    ).sort_position == relation.sort_position


async def test_random_feed_pagination_tiering_and_validation(archive):
    db, works, _jobs = archive
    playable_ids = []
    unplayable_ids = []
    for index in range(12):
        work = await works.upsert_work(
            str(800001 + index),
            _payload(),
            metadata={"author_sec_uid": f"author-{index % 4}"},
        )
        status = "archived" if index < 8 else ("pending" if index < 10 else "metadata_only")
        async with db.write_transaction() as session:
            row = await session.get(Work, work.id)
            row.archive_status = status
        if status == "archived":
            playable_ids.append(work.id)
        else:
            unplayable_ids.append(work.id)

    # Explicit seed + page_size=1 cursor traversal covers every item once, playable first.
    result = await works.list_works(sort="random", seed=42, page_size=1)
    visited = []
    while True:
        assert result.total == 12
        visited.extend(work.id for work in result.items)
        if result.next_cursor is None:
            break
        result = await works.list_works(
            sort="random", seed=42, page_size=1, cursor=result.next_cursor
        )
        assert result.page is None
    assert len(visited) == 12 and set(visited) == set(playable_ids + unplayable_ids)
    assert set(visited[:8]) == set(playable_ids)
    assert set(visited[8:]) == set(unplayable_ids)

    # Offset page=1/page=2 with same seed matches cursor traversal.
    p1 = await works.list_works(sort="random", seed=42, page=1, page_size=5)
    p2 = await works.list_works(sort="random", seed=42, page=2, page_size=5)
    p3 = await works.list_works(sort="random", seed=42, page=3, page_size=5)
    assert [w.id for w in (*p1.items, *p2.items, *p3.items)] == visited

    # Auto-generated seed carried smoothly across cursor pages without passing seed.
    auto_visited = []
    auto_page = await works.list_works(sort="random", page_size=4)
    while True:
        assert auto_page.total == 12
        auto_visited.extend(work.id for work in auto_page.items)
        if auto_page.next_cursor is None:
            break
        auto_page = await works.list_works(
            sort="random", page_size=4, cursor=auto_page.next_cursor
        )
    assert len(auto_visited) == 12 and set(auto_visited) == set(visited)

    # Validation failures.
    first = await works.list_works(sort="random", seed=42, page_size=2)
    with pytest.raises(ValueError, match="only allowed when sort is random"):
        await works.list_works(sort="first_seen_desc", seed=42)
    with pytest.raises(ValueError, match="Invalid cursor for the selected random seed"):
        await works.list_works(sort="random", seed=43, cursor=first.next_cursor)
    with pytest.raises(ValueError, match="Invalid cursor"):
        await works.list_works(sort="random", cursor="%%%")
    with pytest.raises(ValueError, match="Invalid random seed"):
        await works.list_works(sort="random", seed=0)


async def test_complete_deep_scan_preserves_manual_works_and_removed_folder_snapshots(archive):
    db, works, jobs = archive
    account = await jobs.create_account("Demo")
    library = [await works.upsert_work(str(index), _payload()) for index in range(666001, 666005)]
    removed, manual, still_present, collection_only = library
    upstream = {"availability": "private_upstream", "detail": "upstream tombstone"}
    await works.upsert_work(collection_only.aweme_id, upstream)
    await works.upsert_work(collection_only.aweme_id, _payload())
    removed_dir = works.layout.root / removed.storage_rel_dir
    collection_dir = works.layout.root / collection_only.storage_rel_dir
    last_valid_raw = (collection_dir / "raw_latest.json").read_bytes()
    collection = await works.upsert_collection(account.id, "gone-folder", "Past collection")
    live = await works.upsert_collection(account.id, "live-folder", "Live collection")
    moved = await works.upsert_work_relation(account.id, removed.id, "like")
    await works.upsert_work_relation(account.id, manual.id, "manual_url")
    await works.upsert_work_relation(account.id, still_present.id, "like")
    old_item = await works.upsert_collection_item(collection.id, removed.id)
    await works.upsert_collection_item(collection.id, collection_only.id)
    job = await jobs.create_sync_job(account.id, "all", "deep", "manual", status="running")
    await works.upsert_collection(account.id, "live-folder", "Live collection", job_id=job.id)
    await works.upsert_collection_item(live.id, still_present.id, job_id=job.id)
    assert await works.reconcile_deep_scan(job.id, completed=False) == set()
    assert (
        await works.reconcile_deep_scan(job.id, completed=True, completed_sources=["like"]) == set()
    )
    assert (
        await works.reconcile_deep_scan(
            job.id,
            completed=True,
            completed_sources=["like", "bookmark"],
            catalog_completed=True,
        )
        == set()
    )
    assert (await works.get_work(removed.id)).availability == "active"
    assert await works.reconcile_deep_scan(
        job.id,
        completed=True,
        completed_sources=["like", "bookmark"],
        catalog_completed=True,
        completed_collection_ids=[collection.id, live.id],
    ) == {removed.id, collection_only.id}
    async with db.read_session() as session:
        assert (await session.get(WorkRelation, moved.id)).state == "removed_from_source"
        assert (await session.get(Collection, collection.id)).state == "removed_from_source"
        assert (await session.get(CollectionItem, old_item.id)).state == "present"
        missing_snapshots = await session.scalars(
            select(WorkSnapshot).where(WorkSnapshot.availability == "missing_from_source")
        )
        assert {snapshot.work_id: snapshot.raw_sha256 for snapshot in missing_snapshots} == {
            removed.id: None,
            collection_only.id: None,
        }
    for work in (removed, collection_only):
        assert (await works.get_work(work.id)).availability == "missing_from_source"
    for work in (manual, still_present):
        assert (await works.get_work(work.id)).availability == "active"
    assert not (removed_dir / "raw_tombstone.json").exists()
    assert json.loads((collection_dir / "raw_tombstone.json").read_bytes()) == upstream
    assert (collection_dir / "raw_latest.json").read_bytes() == last_valid_raw
    assert len((await works.list_works(collection_id=collection.id)).items) == 2
    assert (
        await works.list_works(collection_id=collection.id, include_removed_relations=False)
    ).total == 0
    restored = await works.upsert_work(removed.aweme_id, _payload())
    relation = await works.upsert_work_relation(account.id, removed.id, "like", job_id=job.id)
    assert restored.availability == "active" and restored.disappeared_at is None
    assert relation.state == "present" and relation.removed_at is None


async def test_collection_items_reconcile_without_a_completed_catalog(archive):
    db, works, jobs = archive
    account = await jobs.create_account("Demo")
    scanned = await works.upsert_collection(account.id, "scanned", "Scanned")
    unscanned = await works.upsert_collection(account.id, "unscanned", "Unscanned")
    work = await works.upsert_work("712001", _payload())
    item = await works.upsert_collection_item(scanned.id, work.id)
    job = await jobs.create_sync_job(account.id, "collections", "deep", "manual", status="running")
    assert await works.reconcile_deep_scan(
        job.id, completed=True, catalog_completed=False, completed_collection_ids=[scanned.id]
    ) == {work.id}
    async with db.read_session() as session:
        assert (await session.get(Collection, scanned.id)).state == "present"
        assert (await session.get(Collection, unscanned.id)).state == "present"
        assert (await session.get(CollectionItem, item.id)).state == "removed_from_source"
    assert (await works.get_work(work.id)).availability == "missing_from_source"


@pytest.mark.parametrize("scope", ["like", "bookmark", "single_collection"])
async def test_deep_scan_infers_omitted_scope_but_skips_explicit_empty_scope(archive, scope):
    _, works, jobs = archive
    account = await jobs.create_account("Demo")
    work = await works.upsert_work("712002", _payload())
    options = {}
    if scope == "single_collection":
        collection = await works.upsert_collection(account.id, "demo", "Demo")
        await works.upsert_collection_item(collection.id, work.id)
        options["target_ref"] = str(collection.id)
        dimensions = {"completed_collection_ids": []}
    else:
        await works.upsert_work_relation(account.id, work.id, scope)
        dimensions = {"completed_sources": []}
    job = await jobs.create_sync_job(
        account.id, scope, "deep", "manual", status="running", **options
    )
    assert await works.reconcile_deep_scan(job.id, completed=True, **dimensions) == set()
    assert (await works.get_work(work.id)).availability == "active"
    assert await works.reconcile_deep_scan(job.id, completed=True) == {work.id}


async def test_upserts_keep_sidecars_ordered_without_holding_the_db_write_lock(archive, monkeypatch):
    _, works, jobs = archive
    first_sidecar = asyncio.Event()
    release_sidecar = asyncio.Event()
    run_file_io = works_repo.run_file_io

    async def pause_latest(action, *args, **kwargs):
        if action is write_raw_latest and args[1].get("desc") == "first":
            first_sidecar.set()
            await release_sidecar.wait()
        return await run_file_io(action, *args, **kwargs)

    monkeypatch.setattr(works_repo, "run_file_io", pause_latest)
    tasks = [asyncio.create_task(works.upsert_work("712003", _payload("first")))]
    try:
        await asyncio.wait_for(first_sidecar.wait(), timeout=5)
        tasks.append(asyncio.create_task(works.upsert_work("712003", _payload("last"))))
        await asyncio.wait_for(jobs.create_account("Unrelated writer"), timeout=5)
    finally:
        release_sidecar.set()
        await asyncio.gather(*tasks)

    work = tasks[0].result()
    updated = await works.get_work(work.id)
    directory = works.layout.root / work.storage_rel_dir
    assert json.loads((directory / "raw_initial.json").read_bytes())["desc"] == "first"
    latest = (directory / "raw_latest.json").read_bytes()
    assert json.loads(latest)["desc"] == updated.desc_text == "last"
    assert hashlib.sha256(latest).hexdigest() == updated.raw_latest_sha256


@pytest.mark.parametrize("bucket", ["unknown", "2026-01"])
async def test_upsert_rechecks_directory_after_a_concurrent_insert(archive, monkeypatch, bucket):
    db, works, _ = archive
    aweme_id = "712008"
    inserted_id = None
    run_file_io = works_repo.run_file_io

    async def insert_before_transaction(action, *args, **kwargs):
        nonlocal inserted_id
        if action is write_raw_latest:
            async with db.write_transaction() as session:
                work = Work(aweme_id=aweme_id, storage_rel_dir=f"works/{bucket}/{aweme_id}")
                session.add(work)
                await session.flush()
                inserted_id = work.id
        return await run_file_io(action, *args, **kwargs)

    monkeypatch.setattr(works_repo, "run_file_io", insert_before_transaction)
    if bucket == "unknown":
        work = await works.upsert_work(aweme_id, _payload("Updated"))
        assert work.id == inserted_id and work.desc_text == "Updated"
    else:
        with pytest.raises(RuntimeError, match="Work directory changed"):
            await works.upsert_work(aweme_id, _payload("Updated"))
        assert (await works.get_work(inserted_id)).storage_rel_dir == f"works/{bucket}/{aweme_id}"


async def test_export_failure_after_commit_keeps_exporting_other_works(archive, monkeypatch, caplog):
    _, works, _ = archive
    first = await works.upsert_work("712004", _payload())
    second = await works.upsert_work("712005", _payload())
    exported = []
    export = works_repo.export_committed_work

    async def fail_first(session, layout, work):
        exported.append(work.id)
        if work.id == first.id:
            raise OSError("Cannot write metadata")
        await export(session, layout, work)

    monkeypatch.setattr(works_repo, "export_committed_work", fail_first)
    async with works.archive_transaction() as (session, affected):
        for work in (first, second):
            (await session.get(Work, work.id)).desc_text = "Committed"
            affected.add(work.id)

    assert exported == [first.id, second.id]
    assert "Cannot write metadata" in caplog.text
    assert (await works.get_work(first.id)).desc_text == "Committed"
    assert read_work_meta_json(works.layout.root / second.storage_rel_dir)["desc_text"] == "Committed"


async def test_first_image_copies_dimensions_only_and_ready_retry_skips_export(archive, monkeypatch):
    db, works, _ = archive
    work = await works.upsert_work(
        "712006",
        _payload(work_type="image_album", images=[{}]),
        metadata={"duration_ms": 90, "primary_codec": "h264", "is_h265": 0},
        assets=(AssetCandidate("image_slide", 1),),
    )
    async with db.read_session() as session:
        asset_id = await session.scalar(select(MediaAsset.id).where(MediaAsset.role == "image_slide"))
    relative = Path(work.storage_rel_dir) / "images/001.png"
    result = await write_atomic_bytes(works.layout.root / relative, works.layout.tmp_dir, _PNG)
    asset = await works.set_asset_status(
        asset_id, "ready", rel_path=relative, mime_type="image/png",
        sha256=result.sha256, file_size_bytes=result.file_size_bytes,
        width=100, height=160, duration_ms=1000, video_codec="hevc", is_h265=2, bitrate=900, fps=20,
    )
    updated = await works.get_work(work.id)
    assert asset.is_h265 == 1
    assert (updated.primary_width, updated.primary_height) == (100, 160)
    assert (updated.duration_ms, updated.primary_codec, updated.is_h265) == (90, "h264", 0)
    assert (updated.primary_bitrate, updated.primary_fps) == (None, None)

    async def unexpected_export(*args):
        pytest.fail("A ready asset should skip metadata export")

    monkeypatch.setattr(works_repo, "export_committed_work", unexpected_export)
    assert (await works.set_asset_status(asset_id, "ready")).status == "ready"


async def test_collection_cover_is_stored_as_a_safe_relative_path(archive):
    _, works, jobs = archive
    account = await jobs.create_account("Demo")
    cover = "works/unknown/712007/cover_thumb.webp"
    collection = await works.upsert_collection(account.id, "demo", "Demo", cover_rel_path=f"./{cover}")
    assert collection.cover_rel_path == cover
    for invalid in (str(works.layout.root / cover), "works/../unsafe.webp"):
        with pytest.raises(ValueError, match="Invalid library path"):
            await works.upsert_collection(account.id, "demo", "Demo", cover_rel_path=invalid)
