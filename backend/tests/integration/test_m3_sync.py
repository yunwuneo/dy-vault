import asyncio
import errno
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from pathlib import Path

import httpx
import pytest
from starlette.applications import Starlette
from starlette.responses import FileResponse, Response
from starlette.routing import Route

from app.collectors.base import (
    CollectedCollection,
    CollectedWork,
    MediaCandidate,
    PageResult,
    SessionHealth,
)
from app.collectors.errors import CollectorError, SessionExpiredError, VerificationRequiredError
from app.collectors.normalizer import normalize_aweme_item
from app.collectors.registry import CollectorRegistry
from app.config import Settings
from app.db.models import DownloadTask, SyncJob, format_utc, utc_now
from app.main import create_app
from app.repositories import works_repo
from app.services.downloader import DiskSpaceLowError

API = "/api/v1"
IMAGE_HOST = "https://media.example.com"
TERMINAL = {
    "succeeded",
    "partial_succeeded",
    "failed",
    "paused_auth",
    "paused_verification",
    "canceled",
}


def album(aweme_id: str, *, folder: str = "ok", images: int = 1) -> CollectedWork:
    return CollectedWork(
        aweme_id,
        "image_album",
        "active",
        False,
        {"aweme_id": aweme_id, "images": [{}] * images, "author": {"sec_uid": "author-demo"}},
        desc_text=f"Archive example {aweme_id}",
        author_sec_uid="author-demo",
        image_count=images,
        media_candidates=[
            *(
                MediaCandidate(
                    "image_slide",
                    order,
                    [f"{IMAGE_HOST}/{folder}/{order}"],
                    {
                        "Referer": "https://www.douyin.com/",
                        "User-Agent": "Archive test",
                    },
                )
                for order in range(1, images + 1)
            ),
            MediaCandidate("cover_origin", 0, [f"{IMAGE_HOST}/{folder}/cover"], {}),
        ],
    )


def stub(aweme_id: str) -> CollectedWork:
    return CollectedWork(
        aweme_id,
        "unknown",
        "private_upstream",
        True,
        {"aweme_id": aweme_id},
    )


def article(aweme_id: str) -> CollectedWork:
    return normalize_aweme_item({"aweme_id": aweme_id, "aweme_type": 163})


def page(items=(), next_cursor=None):
    return PageResult(list(items), next_cursor, next_cursor is not None, {})


class FixtureCollector:
    name = "fixture"

    def __init__(self):
        self.pages = {}
        self.detail = {}
        self.catalog = {}
        self.members = {}
        self.page_calls = []
        self.detail_calls = []
        self.health = SessionHealth(True, sec_uid="fixture-account", uid="123", nickname="Fixture")
        self.gate: asyncio.Event | None = None
        self.page_started = asyncio.Event()
        self.detail_gate: asyncio.Event | None = None

    async def check_session(self, credentials):
        return self.health

    async def fetch_likes_page(self, credentials, cursor=None, count=18):
        self.page_calls.append(cursor)
        self.page_started.set()
        if self.gate:
            await self.gate.wait()
        result = self.pages[cursor]
        if isinstance(result, Exception):
            raise result
        return result

    async def fetch_bookmarks_page(self, credentials, cursor=None, count=18):
        return page()

    async def fetch_collections_page(self, credentials, cursor=None, count=20):
        return self.catalog.get(cursor, page())

    async def fetch_collection_items_page(
        self, credentials, collection_remote_id, cursor=None, count=18
    ):
        return self.members.get((collection_remote_id, cursor), page())

    async def fetch_work_detail(self, credentials, aweme_id):
        self.detail_calls.append(aweme_id)
        if self.detail_gate is not None:
            await self.detail_gate.wait()
        result = self.detail[aweme_id]
        if isinstance(result, Exception):
            raise result
        return result


@pytest.fixture
async def media_files(tmp_path):
    image = tmp_path / "fixture.png"
    video = tmp_path / "fixture.mp4"
    for target, options in (
        (image, ["-frames:v", "1"]),
        (video, ["-t", "0.2", "-c:v", "libx264", "-pix_fmt", "yuv420p"]),
    ):
        process = await asyncio.create_subprocess_exec(
            "ffmpeg",
            "-nostdin",
            "-loglevel",
            "error",
            "-f",
            "lavfi",
            "-i",
            "color=c=blue:s=64x32:d=1",
            "-threads",
            "1",
            *options,
            str(target),
        )
        assert await process.wait() == 0
    return image, video


@pytest.fixture
def image_bytes(media_files):
    return media_files[0].read_bytes()


@pytest.fixture
async def vault(tmp_path, media_files):
    collector = FixtureCollector()
    registry = CollectorRegistry()
    registry.register("fixture", lambda **_: collector)
    calls = []

    async def media(request):
        folder = request.path_params["folder"]
        calls.append((request.url.path, dict(request.headers)))
        if folder == "expired":
            return Response(status_code=403, headers={"Set-Cookie": "sid=fixture; Path=/"})
        if folder == "gone":
            return Response(status_code=410)
        if folder == "large":
            return Response(headers={"Content-Length": str(1 << 30), "Content-Type": "image/png"})
        if folder == "wrong-mime":
            return Response(b"<html></html>", media_type="text/html")
        if folder == "wrong-magic":
            return Response(b"fake PNG", media_type="image/png")
        if folder == "blocked":
            return Response(status_code=302, headers={"Location": "https://127.0.0.1/"})
        if folder == "wrong-length":
            return Response(
                media_files[0].read_bytes(),
                headers={
                    "Content-Type": "image/png",
                    "Content-Length": "1000",
                },
            )
        if folder == "video":
            return FileResponse(media_files[1], media_type="video/mp4")
        return FileResponse(media_files[0], media_type="image/png")

    cdn = Starlette(routes=[Route("/{folder}/{name}", media)])
    (tmp_path / "library").mkdir(exist_ok=True)
    app = create_app(
        Settings(
            data_dir=tmp_path / "data", library_dir=tmp_path / "library", scheduler_enabled=False
        ),
        collectors=registry,
        media_transport=httpx.ASGITransport(app=cdn),
    )
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://localhost",
        ) as client:
            account = (
                await client.post(
                    f"{API}/accounts",
                    json={
                        "label": "Fixture",
                        "adapter_name": "fixture",
                    },
                )
            ).json()
            account_id = account["id"]
            imported = await client.put(
                f"{API}/accounts/{account_id}/credentials",
                json={
                    "raw": "sessionid=fixture-secret; ttwid=fixture-tracking",
                },
            )
            assert imported.status_code == 200, imported.text
            assert imported.json()["auth_status"] == "active"
            assert "fixture-secret" not in imported.text
            yield app, client, collector, account_id, calls


async def finish(client, job_id):
    async with asyncio.timeout(10):
        while True:
            response = await client.get(f"{API}/jobs/{job_id}")
            assert response.status_code == 200, response.text
            job = response.json()
            if job["status"] in TERMINAL:
                return job
            await asyncio.sleep(0.01)


async def trigger(client, account_id, mode="incremental", scope="like"):
    response = await client.post(
        f"{API}/jobs/trigger",
        json={
            "account_id": account_id,
            "scope": scope,
            "mode": mode,
        },
    )
    assert response.status_code == 202, response.text
    return response.json()["id"]


async def works(client, **params):
    return (await client.get(f"{API}/works", params=params)).json()["items"]


async def test_backfill_budget_and_incremental_never_reconciles(vault):
    _, client, adapter, account_id, _ = vault
    settings = await client.patch(
        f"{API}/settings",
        json={
            "backfill_max_pages_per_run": 2,
            "incremental_stop_threshold": 1,
        },
    )
    assert settings.status_code == 200, settings.text
    adapter.pages = {
        None: page([stub("100")], "a"),
        "a": page([stub("200")], "b"),
        "b": page([stub("300")]),
    }
    first = await finish(client, await trigger(client, account_id))
    assert (first["status"], first["pages_fetched"]) == ("succeeded", 2)
    summary = (await client.get(f"{API}/accounts")).json()[0]
    assert summary["sync_cursors"][0]["backfill_cursor"] == "b"
    adapter.page_calls.clear()
    second = await finish(client, await trigger(client, account_id))
    assert (second["status"], second["pages_fetched"]) == ("succeeded", 2)
    assert adapter.page_calls == [None, "b"]
    summary = (await client.get(f"{API}/accounts")).json()[0]
    assert summary["sync_cursors"][0]["backfill_completed"] is True
    assert summary["sync_cursors"][0]["backfill_cursor"] is None
    assert [
        work["aweme_id"] for work in await works(client, source="like", sort="source_order")
    ] == [
        "100",
        "200",
        "300",
    ]
    third = await finish(client, await trigger(client, account_id))
    assert third["pages_fetched"] == 1
    assert len(await works(client, source="like", include_removed_relations="false")) == 3


async def test_tail_resume_accepts_cursors_already_seen_in_the_head(vault):
    app, client, adapter, account_id, _ = vault
    adapter.pages = {None: page([stub("100")])}
    assert (await finish(client, await trigger(client, account_id)))["status"] == "succeeded"
    await app.state.jobs.upsert_sync_cursor(
        account_id, "like", backfill_cursor="saved", backfill_completed=0
    )
    response = await client.patch(f"{API}/settings", json={"incremental_stop_threshold": 1})
    assert response.status_code == 200
    adapter.page_calls.clear()
    adapter.pages = {
        None: page([], "overlap"),
        "overlap": page([stub("100")], "next"),
        "saved": page([stub("200")], "overlap"),
        "next": page([stub("300")]),
    }
    job = await finish(client, await trigger(client, account_id))
    assert job["status"] == "succeeded", job
    assert adapter.page_calls == [None, "overlap", "saved", "overlap", "next"]
    assert {item["aweme_id"] for item in await works(client)} == {"100", "200", "300"}


async def test_article_in_sync_page_preserves_incremental_early_stop(vault):
    app, client, adapter, account_id, calls = vault
    adapter.pages = {None: page([stub("100"), stub("200")])}
    await finish(client, await trigger(client, account_id))
    response = await client.patch(f"{API}/settings", json={"incremental_stop_threshold": 2})
    assert response.status_code == 200

    adapter.page_calls.clear()
    adapter.pages = {
        None: page([stub("100"), article("300"), stub("200")], "tail"),
        "tail": page([stub("400")]),
    }
    job = await finish(client, await trigger(client, account_id))
    assert (job["status"], job["pages_fetched"], job["works_seen"]) == ("succeeded", 1, 2)
    assert adapter.page_calls == [None]
    assert {work["aweme_id"] for work in await works(client)} == {"100", "200"}
    assert not list(app.state.library_layout.root.glob("works/*/300"))
    assert not calls
    assert (await client.get(f"{API}/downloads")).json()["total"] == 0
    assert (await client.get(f"{API}/events", params={"category": "download"})).json()["total"] == 0


async def test_deep_sync_keeps_existing_article_relation_present(vault):
    app, client, adapter, account_id, calls = vault
    work = await app.state.works.upsert_work(**album("100").as_upsert_kwargs())
    await app.state.works.upsert_work_relation(account_id, work.id, "like")
    adapter.pages = {None: page([article("100")])}

    job = await finish(client, await trigger(client, account_id, mode="deep"))
    assert (job["status"], job["works_disappeared"]) == ("succeeded", 0)
    detail = (await client.get(f"{API}/works/{work.id}")).json()
    assert detail["relations"][0]["state"] == "present"
    assert (detail["archive_status"], detail["upstream_reason"]) == (
        "metadata_only", "unsupported_article",
    )
    assert not calls


@pytest.mark.parametrize("scope", ["like", "manual_url"])
async def test_adapter_cursor_error_keeps_its_code_and_account_active(vault, scope):
    _, client, adapter, account_id, _ = vault
    adapter.pages = {None: CollectorError("fixture error")}
    for _ in range(4):
        job = await finish(client, await trigger(client, account_id))
        assert job["error_code"] == "UPSTREAM_ERROR"

    error = CollectorError("Repeated upstream cursor", code="CURSOR_LOOP_DETECTED")
    if scope == "like":
        adapter.pages[None] = error
        job_id = await trigger(client, account_id)
    else:
        adapter.detail["100"] = error
        response = await client.post(
            f"{API}/works/ingest",
            json={"account_id": account_id, "input_text": "https://www.douyin.com/note/100"},
        )
        assert response.status_code == 202
        job_id = response.json()["job_id"]
    job = await finish(client, job_id)
    assert (job["status"], job["error_code"]) == ("failed", "CURSOR_LOOP_DETECTED")
    assert (await client.get(f"{API}/accounts")).json()[0]["auth_status"] == "active"


async def test_deep_reconciliation_keeps_archive_and_blocks_anomalies(vault):
    app, client, adapter, account_id, _ = vault
    adapter.pages = {
        None: page([album("100"), album("200"), *[stub(str(300 + i)) for i in range(8)]])
    }
    synced = await finish(client, await trigger(client, account_id))
    assert synced["status"] == "succeeded", synced
    original = next(work for work in await works(client) if work["aweme_id"] == "100")
    stored = await app.state.works.get_work(original["id"])
    directory = Path(app.state.library_layout.root) / stored.storage_rel_dir
    files = {
        path: path.read_bytes()
        for path in directory.rglob("*")
        if path.is_file() and path.name != "meta.json"
    }

    adapter.pages = {None: page()}
    anomalous = await finish(client, await trigger(client, account_id, "deep"))
    assert anomalous["error_code"] == "ANOMALOUS_EMPTY_DEEP_SYNC"
    assert len(await works(client, source="like", include_removed_relations="false")) == 10

    adapter.pages = {None: page([album("200")], "a"), "a": page([], "a")}
    loop = await finish(client, await trigger(client, account_id, "deep"))
    assert loop["error_code"] == "CURSOR_LOOP_DETECTED"
    assert len(await works(client, source="like", include_removed_relations="false")) == 10

    adapter.pages = {None: page([album("200")])}
    completed = await finish(client, await trigger(client, account_id, "deep"))
    assert completed["status"] == "succeeded", completed
    assert completed["works_disappeared"] == 1
    detail = (await client.get(f"{API}/works/{original['id']}")).json()
    assert detail["availability"] == "missing_from_source"
    assert detail["relations"][0]["state"] == "removed_from_source"
    assert detail["has_raw_tombstone"]
    assert all(path.read_bytes() == old for path, old in files.items())
    assert (await client.get(f"{API}/system/stats")).json()["archived_works"] == 2


@pytest.mark.parametrize(
    ("error", "job_status", "account_status"),
    [
        (
            VerificationRequiredError("security challenge"),
            "paused_verification",
            "verification_required",
        ),
        (SessionExpiredError("session expired"), "paused_auth", "session_expired"),
    ],
)
async def test_upstream_auth_circuit_breaker_and_manual_resume(
    vault, error, job_status, account_status
):
    _, client, adapter, account_id, _ = vault
    adapter.pages = {None: error, "a": page()}
    job = await finish(client, await trigger(client, account_id))
    assert job["status"] == job_status
    assert adapter.page_calls == [None]
    assert (await client.get(f"{API}/accounts")).json()[0]["auth_status"] == account_status
    blocked = await client.post(
        f"{API}/works/ingest",
        json={
            "account_id": account_id,
            "input_text": "https://www.douyin.com/video/100",
        },
    )
    assert blocked.status_code == 409
    saved = await client.put(
        f"{API}/accounts/{account_id}/credentials",
        json={
            "raw": "sessionid=replacement-fixture",
            "verify_now": False,
        },
    )
    assert saved.json()["auth_status"] == "paused_manual"
    checked = await client.post(f"{API}/accounts/{account_id}/check-session")
    assert checked.json()["auth_status"] == "paused_manual"
    assert (await client.post(f"{API}/accounts/{account_id}/check-session")).status_code == 429
    resumed = await client.post(f"{API}/accounts/{account_id}/resume")
    assert resumed.json()["auth_status"] == "active"
    adapter.pages[None] = page()
    assert (await finish(client, await trigger(client, account_id)))["status"] == "succeeded"


@pytest.mark.parametrize(
    ("error", "expected_code", "prior_failures"),
    [
        (SessionExpiredError("old session expired"), "ACCOUNT_SESSION_EXPIRED", 0),
        (VerificationRequiredError("old session challenged"), "ACCOUNT_VERIFICATION_REQUIRED", 0),
        (CollectorError("old session failed"), "UPSTREAM_ERROR", 4),
    ],
)
async def test_old_job_cannot_trip_reimported_credentials(
    vault, error, expected_code, prior_failures
):
    _, client, adapter, account_id, _ = vault
    adapter.pages = {None: error}
    for _ in range(prior_failures):
        assert (await finish(client, await trigger(client, account_id)))["error_code"] == expected_code

    adapter.page_started.clear()
    adapter.gate = asyncio.Event()
    job_id = await trigger(client, account_id)
    try:
        async with asyncio.timeout(3):
            await adapter.page_started.wait()
            reimported = await client.put(
                f"{API}/accounts/{account_id}/credentials",
                json={"raw": "sessionid=replacement-fixture", "verify_now": True},
            )
        assert reimported.status_code == 200 and reimported.json()["auth_status"] == "active"
    finally:
        adapter.gate.set()
    assert (await finish(client, job_id))["error_code"] == expected_code
    account = (await client.get(f"{API}/accounts")).json()[0]
    assert account["auth_status"] == "active"
    assert account["credentials_updated_at"] == reimported.json()["credentials_updated_at"]
    adapter.pages[None] = page()
    assert (await finish(client, await trigger(client, account_id)))["status"] == "succeeded"


async def test_refresh_singleflight_thumbnail_and_media_http(vault, image_bytes):
    app, client, adapter, account_id, calls = vault
    adapter.pages = {None: page([album("100", folder="expired", images=4)])}
    adapter.detail["100"] = album("100", images=4)
    synced = await finish(client, await trigger(client, account_id))
    assert synced["status"] == "succeeded", synced
    assert adapter.detail_calls == ["100"]
    assert synced["assets_downloaded"] == 6
    assert all("cookie" not in headers for _, headers in calls)
    (work,) = await works(client)
    assert work["cover_thumb_url"]
    detail = (await client.get(f"{API}/works/{work['id']}")).json()
    asset = next(item for item in detail["media_assets"] if item["role"] == "image_slide")
    url = asset["stream_url"]
    first = await client.get(url, headers={"Range": "bytes=0-1"})
    assert (first.status_code, first.content) == (206, image_bytes[:2])
    assert first.headers["content-range"] == f"bytes 0-1/{len(image_bytes)}"
    assert first.headers["x-content-type-options"] == "nosniff"
    assert first.headers["etag"] == f'"{asset["sha256"]}"'
    assert (await client.get(url, headers={"Range": "bytes=-2"})).content == image_bytes[-2:]
    assert (await client.get(url, headers={"Range": "bytes=2-"})).content == image_bytes[2:]
    assert (await client.get(url, headers={"Range": "bytes=2-4"})).content == image_bytes[2:5]
    head = await client.head(url)
    assert head.content == b"" and head.headers["content-length"] == str(len(image_bytes))
    assert (
        await client.get(url, headers={"If-None-Match": first.headers["etag"]})
    ).status_code == 304
    outside = await client.get(url, headers={"Range": "bytes=999999-"})
    assert outside.status_code == 416
    assert outside.headers["content-range"] == f"bytes */{len(image_bytes)}"
    assert outside.json()["error"]["code"] == "RANGE_NOT_SATISFIABLE"
    download = await client.get(asset["download_url"])
    assert (
        download.headers["content-disposition"] == 'attachment; filename="100_image_slide_001.png"'
    )
    assert download.content == image_bytes
    thumb = next(item for item in detail["media_assets"] if item["role"] == "cover_thumb")
    thumb_response = await client.get(thumb["stream_url"])
    assert thumb_response.content[:4] == b"RIFF"
    async with app.state.db_manager.write_transaction() as session:
        from app.db.models import MediaAsset

        row = await session.get(MediaAsset, thumb["id"])
        row.status = "failed"
    assert (await client.get(thumb["stream_url"])).status_code == 409
    cdn_call_count = len(calls)
    retry = await client.post(f"{API}/works/{work['id']}/retry")
    assert retry.status_code == 202, retry.text
    assert (await finish(client, retry.json()["id"]))["assets_downloaded"] == 1
    assert len(calls) == cdn_call_count
    assert (await client.get(thumb["stream_url"])).status_code == 200


async def test_expired_refresh_trips_verification_and_stops_pagination(vault):
    _, client, adapter, account_id, _ = vault
    adapter.pages = {None: page([album("100", folder="expired", images=4)], "next"), "next": page()}
    adapter.detail["100"] = VerificationRequiredError("verify DNS-neutral fixture")
    job = await finish(client, await trigger(client, account_id))
    assert job["status"] == "paused_verification", job
    assert adapter.page_calls == [None]
    assert adapter.detail_calls == ["100"]
    downloads = (await client.get(f"{API}/downloads", params={"status": "url_expired"})).json()
    assert downloads["total"] == 5
    assert {item["aweme_id"] for item in downloads["items"]} == {"100"}


@pytest.mark.parametrize("auto_retry", [False, True])
async def test_refresh_identifies_article_without_scheduling_another_failure(vault, auto_retry):
    app, client, adapter, account_id, calls = vault
    original = album("100", folder="expired")
    adapter.detail["100"] = article("100")
    if auto_retry:
        work = await app.state.works.upsert_work(**original.as_upsert_kwargs())
        image = next(
            asset for asset in await app.state.downloader._assets(work.id)
            if asset.role == "image_slide"
        )
        await app.state.works.set_asset_status(image.id, "failed")
        async with app.state.db_manager.write_transaction() as session:
            session.add(DownloadTask(
                work_id=work.id, asset_id=image.id, account_id=account_id, status="url_expired",
                error_code="DOWNLOAD_URL_EXPIRED", next_retry_at=utc_now(), finished_at=utc_now(),
            ))
        await app.state.scheduler.tick()
        jobs = (await client.get(f"{API}/jobs", params={"scope": "retry_downloads"})).json()["items"]
        (retry,) = jobs
        job_id = retry["id"]
    else:
        adapter.pages = {None: page([original])}
        job_id = await trigger(client, account_id)

    job = await finish(client, job_id)
    assert (job["status"], job["assets_failed"], job["assets_downloaded"]) == ("succeeded", 0, 0)
    assert adapter.detail_calls == ["100"]
    assert sorted(path for path, _ in calls) == ([] if auto_retry else ["/expired/1", "/expired/cover"])
    (work,) = await works(client)
    assert (work["archive_status"], work["upstream_reason"]) == ("metadata_only", "unsupported_article")
    tasks = (await client.get(f"{API}/downloads")).json()["items"]
    assert tasks and all(task["status"] == "canceled" and task["next_retry_at"] is None for task in tasks)
    assert (await client.get(f"{API}/events", params={"category": "download"})).json()["total"] == 0


async def test_manual_ingest_keeps_article_metadata_without_download_tasks(vault):
    _, client, adapter, account_id, calls = vault
    adapter.detail["100"] = article("100")
    response = await client.post(
        f"{API}/works/ingest",
        json={"account_id": account_id, "input_text": "https://www.douyin.com/note/100"},
    )
    assert response.status_code == 202, response.text
    record = response.json()
    job = await finish(client, record["job_id"])
    assert (job["status"], job["works_created"], job["assets_failed"]) == ("succeeded", 1, 0)
    detail = (await client.get(f"{API}/works/{record['work_id']}")).json()
    assert detail["is_stub"] and detail["availability"] == "active"
    assert (detail["archive_status"], detail["upstream_reason"]) == ("metadata_only", "unsupported_article")
    assert detail["accounts"][0]["sources"] == ["manual_url"]
    assert detail["media_assets"] == [] and not calls
    assert (await client.get(f"{API}/downloads")).json()["total"] == 0
    assert (await client.get(f"{API}/events", params={"category": "download"})).json()["total"] == 0


async def test_ingest_idempotency_mirror_guards_and_raw(vault):
    app, client, adapter, account_id, calls = vault
    candidate = album("100")
    slide = replace(
        candidate.media_candidates[0],
        url_list=[
            f"{IMAGE_HOST}/{folder}/1"
            for folder in ("blocked", "large", "wrong-mime", "wrong-magic", "wrong-length", "ok")
        ],
    )
    adapter.detail["100"] = replace(
        candidate, media_candidates=[slide, candidate.media_candidates[1]]
    )
    payload = {
        "account_id": account_id,
        "input_text": "示例 https://www.douyin.com/note/100?track=discard",
    }
    response = await client.post(f"{API}/works/ingest", json=payload)
    assert response.status_code == 202, response.text
    queued = response.json()
    assert (await finish(client, queued["job_id"]))["status"] == "succeeded"
    assert [path for path, _ in calls if path.endswith("/1")] == [
        "/blocked/1",
        "/large/1",
        "/wrong-mime/1",
        "/wrong-magic/1",
        "/wrong-length/1",
        "/ok/1",
    ]
    assert adapter.detail_calls == ["100"]
    work_id = queued["work_id"]
    again = await client.post(f"{API}/works/ingest", json=payload)
    assert again.status_code == 200 and again.json()["status"] == "already_archived"
    assert again.json()["job_id"] is None and adapter.detail_calls == ["100"]
    async with app.state.db_manager.write_transaction() as session:
        from sqlalchemy import update

        from app.db.models import WorkRelation

        await session.execute(
            update(WorkRelation)
            .where(WorkRelation.work_id == work_id)
            .values(
                state="removed_from_source",
            )
        )
    restored = await client.post(f"{API}/works/ingest", json=payload)
    assert restored.json()["status"] == "relation_added"
    raw = await client.get(f"{API}/works/{work_id}/raw", params={"variant": "initial"})
    assert raw.json() == candidate.raw_payload
    blocked = await client.post(
        f"{API}/works/ingest",
        json={
            "account_id": account_id,
            "input_text": "https://127.0.0.1/video/100",
        },
    )
    assert blocked.status_code == 403
    assert blocked.json()["error"]["code"] == "SSRF_BLOCKED"
    assert adapter.detail_calls == ["100"]


async def test_cancel_deep_and_serial_queue(vault):
    _, client, adapter, account_id, _ = vault
    adapter.pages = {None: page([album("100"), album("200")])}
    await finish(client, await trigger(client, account_id))
    adapter.pages = {None: page([album("200")])}
    adapter.gate = asyncio.Event()
    job_id = await trigger(client, account_id, "deep")
    async with asyncio.timeout(5):
        while adapter.page_calls.count(None) != 2:
            await asyncio.sleep(0.005)
    duplicate = await client.post(
        f"{API}/jobs/trigger", json={"account_id": account_id, "scope": "all"}
    )
    assert duplicate.status_code == 409
    cancel = await client.post(f"{API}/jobs/{job_id}/cancel")
    assert cancel.status_code == 200
    adapter.gate.set()
    done = await finish(client, job_id)
    assert done["status"] == "canceled" and done["error_code"] == "USER_CANCELED"
    assert len(await works(client, source="like", include_removed_relations="false")) == 2


async def test_stub_raw_and_scheduler_respects_scope(vault):
    app, client, adapter, account_id, _ = vault
    adapter.pages = {None: page([stub("100")])}
    patched = await client.patch(f"{API}/accounts/{account_id}", json={"sync_scopes": ["like"]})
    assert patched.status_code == 200
    await app.state.scheduler.tick()
    jobs = (await client.get(f"{API}/jobs")).json()
    assert jobs["total"] == 1 and jobs["items"][0]["trigger"] == "scheduled"
    assert (await finish(client, jobs["items"][0]["id"]))["status"] == "succeeded"
    (work,) = await works(client)
    assert (await client.get(f"{API}/works/{work['id']}/raw")).status_code == 404
    assert (await client.get(f"{API}/works/{work['id']}/raw?variant=tombstone")).status_code == 200


async def test_manual_pending_reuses_job_and_downloads_h264(vault, media_files):
    app, client, adapter, account_id, _ = vault
    adapter.detail_gate = asyncio.Event()
    adapter.detail["100"] = CollectedWork(
        "100",
        "video",
        "active",
        False,
        {"aweme_id": "100", "author": {"uid": "42"}, "video": {"play_addr": {"uri": "demo"}}},
        published_at="2025-06-03T00:00:00Z",
        media_candidates=[
            MediaCandidate("video_primary", 0, [f"{IMAGE_HOST}/video/primary"], {}),
            MediaCandidate("cover_origin", 0, [f"{IMAGE_HOST}/ok/cover"], {}),
            MediaCandidate("author_avatar", 0, [f"{IMAGE_HOST}/ok/avatar"], {}),
        ],
    )
    data = {"account_id": account_id, "input_text": "https://www.douyin.com/video/100"}
    first, second = await asyncio.gather(
        *(client.post(f"{API}/works/ingest", json=data) for _ in range(2))
    )
    assert first.status_code == second.status_code == 202
    assert first.json() == second.json()
    root = app.state.library_layout.root
    work_id = first.json()["work_id"]
    placeholder_dir = root / "works/unknown/100"
    assert not placeholder_dir.exists()
    placeholder = (await client.get(f"{API}/works/{work_id}")).json()
    assert (placeholder["availability"], placeholder["archive_status"]) == ("active", "pending")
    assert placeholder["snapshots"] == []
    assert placeholder["author_avatar_url"] is None
    stats = (await client.get(f"{API}/system/stats")).json()
    assert stats["unavailable_works"] == 0
    assert stats["by_archive_status"] == {
        "pending": 1, "downloading": 0, "archived": 0,
        "partial": 0, "metadata_only": 0, "failed": 0,
    }
    adapter.detail_gate.set()
    result = await finish(client, first.json()["job_id"])
    assert result["status"] == "succeeded", result
    assert adapter.detail_calls == ["100"]
    (work,) = await works(client, codec="h264")
    detail = (await client.get(f"{API}/works/{work['id']}")).json()
    rel_dir = "works/2025-06/100"
    assert work["id"] == work_id and detail["storage_rel_dir"] == rel_dir
    assert not placeholder_dir.exists()
    assert {path.name for path in (root / rel_dir).iterdir()} >= {
        "meta.json", "raw_initial.json", "raw_latest.json",
    }
    assert [snapshot["reason"] for snapshot in detail["snapshots"]] == ["initial"]
    assert detail["primary_width"] == 64 and detail["primary_height"] == 32
    video = next(asset for asset in detail["media_assets"] if asset["role"] == "video_primary")
    avatar = next(asset for asset in detail["media_assets"] if asset["role"] == "author_avatar")
    assert avatar["rel_path"] == f"{rel_dir}/avatar.png"
    assert work["author_avatar_url"] == detail["author_avatar_url"] == avatar["stream_url"]
    assert video["rel_path"] == f"{rel_dir}/video.mp4"
    assert video["video_codec"] == "h264" and video["duration_ms"] > 0
    probe = await client.get(video["stream_url"], headers={"Range": "bytes=0-1"})
    assert probe.status_code == 206 and probe.content == media_files[1].read_bytes()[:2]
    after_refresh = await app.state.works.upsert_work(
        **replace(adapter.detail["100"], published_at="2025-07-01T00:00:00Z").as_upsert_kwargs()
    )
    assert after_refresh.storage_rel_dir == rel_dir


async def test_ingest_rejects_cooling_account_before_resolving_url(vault):
    app, client, _, account_id, _ = vault
    await app.state.accounts.update(
        await app.state.accounts.get(account_id),
        cooldown_until=format_utc(datetime.now(UTC) + timedelta(minutes=1)),
    )
    response = await client.post(
        f"{API}/works/ingest", json={"account_id": account_id, "input_text": "not a URL"}
    )
    assert response.status_code == 429
    assert response.json()["error"]["code"] == "UPSTREAM_RATE_LIMITED"
    assert (await client.get(f"{API}/jobs")).json()["total"] == 0


async def test_manual_ingest_waits_for_background_publication(vault, monkeypatch):
    app, client, adapter, account_id, _ = vault
    repo = app.state.works
    candidate = replace(album("100"), published_at="2025-06-03T00:00:00Z")
    adapter.detail["100"] = candidate
    publishing = asyncio.Event()
    release = asyncio.Event()
    ingest_waiting = asyncio.Event()
    file_io = works_repo.run_file_io
    ingest_lock = repo.ingest_lock

    async def gate_initial_write(action, *args, **kwargs):
        if action is works_repo.write_raw_initial_once and not publishing.is_set():
            publishing.set()
            await release.wait()
        return await file_io(action, *args, **kwargs)

    def observe_lock(aweme_id):
        if publishing.is_set():
            ingest_waiting.set()
        return ingest_lock(aweme_id)

    monkeypatch.setattr(works_repo, "run_file_io", gate_initial_write)
    monkeypatch.setattr(repo, "ingest_lock", observe_lock)
    async with asyncio.TaskGroup() as group:
        background = group.create_task(repo.upsert_work(**candidate.as_upsert_kwargs()))
        try:
            await asyncio.wait_for(publishing.wait(), 3)
            manual = group.create_task(
                client.post(
                    f"{API}/works/ingest",
                    json={
                        "account_id": account_id,
                        "input_text": "https://www.douyin.com/note/100",
                    },
                )
            )
            await asyncio.wait_for(ingest_waiting.wait(), 3)
            assert not manual.done()
        finally:
            release.set()
    ingested = manual.result()
    assert ingested.status_code == 202
    assert ingested.json()["work_id"] == background.result().id
    assert (await finish(client, ingested.json()["job_id"]))["status"] == "succeeded"
    assert not (repo.layout.root / "works/unknown/100").exists()


async def test_full_scan_accounts_for_moved_work_and_collection_covers(vault):
    _, client, adapter, account_id, _ = vault
    adapter.pages = {None: page([album("100"), album("200")])}
    folder = CollectedCollection("research", "Research", "Fixture folder", 1, {})
    adapter.catalog = {None: page([folder])}
    adapter.members = {("research", None): page()}
    assert (await finish(client, await trigger(client, account_id, scope="all")))[
        "status"
    ] == "succeeded"
    adapter.pages = {None: page([album("200")])}
    adapter.members[("research", None)] = page([album("100")])
    result = await finish(client, await trigger(client, account_id, "deep", "all"))
    assert result["status"] == "succeeded" and result["works_disappeared"] == 0
    (collection,) = (await client.get(f"{API}/collections")).json()
    assert collection["last_sync_at"] and collection["archived_works"] == 1
    assert len(collection["cover_thumb_urls"]) == 1
    (work,) = await works(client, collection_id=collection["id"], sort="source_order")
    assert work["aweme_id"] == "100" and work["availability"] == "active"
    detail = (await client.get(f"{API}/works/{work['id']}")).json()
    assert detail["relations"][0]["state"] == "removed_from_source"
    assert detail["collections"][0]["name"] == "Research"


async def test_download_io_detach_requeues_without_charging_an_attempt(vault, monkeypatch):
    app, client, adapter, account_id, _ = vault
    original = album("100")
    adapter.pages = {None: page([replace(original, media_candidates=original.media_candidates[:1])])}
    storage = app.state.storage_manager

    async def detach(layout, *_args):
        layout.root.rename(layout.root.with_name("removed-drive"))
        layout.root.mkdir()
        raise OSError(errno.ESTALE, "Archive volume detached")

    monkeypatch.setattr(app.state.downloader, "_mirrors", detach)
    job = await finish(client, await trigger(client, account_id))
    assert job["status"] == "failed" and job["error_code"] == "STORAGE_OFFLINE"
    assert storage.health_code == "STORAGE_VOLUME_DETACHED"
    assert not app.state.downloader.has_running()
    downloads = (await client.get(f"{API}/downloads", params={"job_id": job["id"]})).json()["items"]
    assert downloads and all(
        row["status"] == "queued" and row["attempt_count"] == 0 for row in downloads
    )
    assert not list(storage.configured_dir.iterdir())


async def test_low_disk_fails_job_before_cdn_requests(vault):
    app, client, adapter, account_id, calls = vault
    update = await client.patch(f"{API}/settings", json={"min_free_disk_mb": 2**30})
    assert update.status_code == 200
    adapter.pages = {None: page([album("100")])}
    result = await finish(client, await trigger(client, account_id))
    assert result["status"] == "failed" and result["error_code"] == "DISK_SPACE_LOW"
    assert calls == []
    assert not list(app.state.library_layout.tmp_dir.glob("*.part"))


@pytest.mark.parametrize(
    ("interruption", "job_code", "task_status", "asset_status"),
    [
        ("user", "USER_CANCELED", "canceled", "pending"),
        ("disk", "DISK_SPACE_LOW", "failed", "failed"),
        ("worker_cancel", "STARTUP_RECOVERY", "queued", "pending"),
        ("shutdown", "STARTUP_RECOVERY", "queued", "pending"),
    ],
)
async def test_interrupted_media_stream_cleans_up(
    vault, monkeypatch, interruption, job_code, task_status, asset_status
):
    app, client, adapter, account_id, _ = vault
    downloader = app.state.downloader
    bus = app.state.event_bus
    low_space = asyncio.Event()
    advance = asyncio.Event()
    reading = asyncio.Event()
    closed = asyncio.Event()
    chunk_size = 64 * 1024
    chunks_total = 256
    chunks_sent = 0

    class MediaStream(httpx.AsyncByteStream):
        async def __aiter__(self):
            nonlocal chunks_sent
            signature = b"\x89PNG\r\n\x1a\n"
            chunks_sent += 1
            yield signature.ljust(chunk_size, b"\0")
            reading.set()
            await advance.wait()
            for _ in range(chunks_total - 1):
                chunks_sent += 1
                yield bytes(chunk_size)

        async def aclose(self):
            closed.set()

    async def check_space(_layout):
        if low_space.is_set():
            raise DiskSpaceLowError

    def serve(request):
        assert "cookie" not in request.headers
        return httpx.Response(
            200,
            headers={
                "Content-Type": "image/png",
                "Content-Length": str(chunk_size * chunks_total),
                "Set-Cookie": "sid=cdn-fixture; Path=/",
            },
            stream=MediaStream(),
        )

    work = album("100")
    adapter.pages = {None: page([replace(work, media_candidates=work.media_candidates[:1])])}
    subscriber = bus.subscribe()
    async with httpx.AsyncClient(transport=httpx.MockTransport(serve)) as cdn:
        with monkeypatch.context() as patch:
            patch.setattr(downloader, "client", cdn)
            patch.setattr(downloader, "_check_space", check_space)
            job_id = await trigger(client, account_id)
            shutdown = None
            try:
                await asyncio.wait_for(reading.wait(), 3)
                assert list(app.state.library_layout.tmp_dir.glob("*.part"))
                running = await client.get(f"{API}/downloads?status=queued&status=running")
                assert running.status_code == 200
                (task,) = running.json()["items"]
                assert task["status"] == "running" and task["bytes_downloaded"] == chunk_size
                while (event := subscriber.queue.get_nowait()).name != "download.progress":
                    pass
                assert {key: event.data[key] for key in ("job_id", "work_id", "asset_id")} == {
                    key: task[key] for key in ("job_id", "work_id", "asset_id")
                }
                if interruption == "disk":
                    low_space.set()
                elif interruption == "worker_cancel":
                    app.state.coordinator._workers[account_id].cancel()
                    await asyncio.wait_for(closed.wait(), 3)
                elif interruption == "shutdown":
                    shutdown = asyncio.create_task(app.state.coordinator.close())
                    await asyncio.wait_for(app.state.coordinator._cancel[job_id].wait(), 3)
                else:
                    assert (await client.post(f"{API}/jobs/{job_id}/cancel")).status_code == 200
            finally:
                advance.set()
                if shutdown is not None:
                    await shutdown
            assert (await finish(client, job_id))["error_code"] == job_code
            assert closed.is_set() and not cdn.cookies and chunks_sent < chunks_total

    (task,) = (await client.get(f"{API}/downloads", params={"status": task_status})).json()["items"]
    assert (task["finished_at"] is None) == (task_status == "queued")
    if interruption == "disk":
        assert task["error_code"] == "DISK_SPACE_LOW"
        assert task["retry_state"] == "non_retryable" and task["next_retry_at"] is None
    assert task["id"] not in bus.live_progress and task["id"] not in bus._last_progress
    detail = (await client.get(f"{API}/works/{task['work_id']}")).json()
    asset = next(asset for asset in detail["media_assets"] if asset["id"] == task["asset_id"])
    assert asset["status"] == asset_status and asset["rel_path"] is None
    assert not list(app.state.library_layout.tmp_dir.glob("*.part"))
    assert not (app.state.library_layout.root / detail["storage_rel_dir"] / "images/001.png").exists()


@pytest.mark.parametrize("stage", [None, "auto_retry", "retry_work:999", "retry_failed"])
async def test_only_generic_retry_job_suppresses_startup_recovery(vault, stage):
    app, client, _, account_id, _ = vault
    work = await app.state.works.upsert_work(**album("100").as_upsert_kwargs())
    asset = next(
        asset for asset in await app.state.downloader._assets(work.id)
        if asset.role == "image_slide"
    )
    async with app.state.db_manager.write_transaction() as session:
        interrupted = SyncJob(
            account_id=account_id, scope="like", mode="incremental",
            trigger="manual", status="failed", error_code="STARTUP_RECOVERY",
        )
        queued = SyncJob(
            account_id=account_id, scope="retry_downloads", mode="single", trigger="manual",
            current_stage=stage,
        )
        session.add_all([interrupted, queued])
        await session.flush()
        session.add(DownloadTask(job_id=interrupted.id, work_id=work.id, asset_id=asset.id))

    await app.state.coordinator.start()
    assert (await finish(client, queued.id))["status"] == "succeeded"
    jobs = (await client.get(f"{API}/jobs", params={"scope": "retry_downloads"})).json()
    if stage is None:
        assert [job["id"] for job in jobs["items"]] == [queued.id]
    else:
        recovery, original = jobs["items"]
        assert original["id"] == queued.id and recovery["trigger"] == "startup_recovery"
        assert (await finish(client, recovery["id"]))["status"] == "succeeded"


@pytest.mark.parametrize("has_ready_asset", [False, True])
async def test_startup_cancels_legacy_article_retries_and_acks_download_alerts(
    vault, image_bytes, has_ready_asset,
):
    app, client, adapter, account_id, calls = vault
    repo = app.state.works
    legacy = album("100")
    work = await repo.upsert_work(**replace(
        legacy, raw_payload={**legacy.raw_payload, "aweme_type": 163},
    ).as_upsert_kwargs())
    layout = app.state.library_layout
    directory = layout.work_dir(work.storage_rel_dir, aweme_id=work.aweme_id)
    initial, latest = directory / "raw_initial.json", directory / "raw_latest.json"
    assets = {asset.role: asset for asset in await app.state.downloader._assets(work.id)}
    if has_ready_asset:
        latest.write_text("invalid JSON")
        ready_path = directory / "images/001.png"
        ready_path.parent.mkdir()
        ready_path.write_bytes(image_bytes)
        await repo.set_asset_status(
            assets["image_slide"].id, "ready", rel_path=ready_path.relative_to(layout.root),
            mime_type="image/png", file_size_bytes=len(image_bytes), sha256=sha256(image_bytes).hexdigest(),
        )
    original_payloads = initial.read_bytes(), latest.read_bytes()
    cover = assets["cover_origin"]
    await repo.set_asset_status(cover.id, "failed")
    async with app.state.db_manager.write_transaction() as session:
        interrupted = SyncJob(
            account_id=account_id, scope="like", mode="incremental", trigger="manual",
            status="failed", error_code="STARTUP_RECOVERY",
        )
        session.add(interrupted)
        await session.flush()
        session.add_all([
            DownloadTask(job_id=interrupted.id, work_id=work.id, asset_id=cover.id),
            DownloadTask(
                work_id=work.id, asset_id=cover.id, account_id=account_id, status="url_expired",
                error_code="DOWNLOAD_URL_EXPIRED", next_retry_at=utc_now(),
            ),
            DownloadTask(work_id=work.id, asset_id=cover.id, status="failed", error_code="DOWNLOAD_TIMEOUT"),
        ])
    alert = await app.state.notifier.notify(
        "warning", "download", "DOWNLOAD_URL_EXPIRED", "Fixture", account_id=account_id, work_id=work.id,
    )
    unrelated = await app.state.notifier.notify(
        "warning", "availability", "FIXTURE", "Fixture", account_id=account_id, work_id=work.id,
    )

    await app.state.coordinator.start()

    detail = (await client.get(f"{API}/works/{work.id}")).json()
    assert detail["upstream_reason"] == "unsupported_article"
    assert detail["archive_status"] == ("archived" if has_ready_asset else "metadata_only")
    statuses = {asset["role"]: asset["status"] for asset in detail["media_assets"]}
    assert statuses == {
        "image_slide": "ready" if has_ready_asset else "unavailable", "cover_origin": "unavailable",
    }
    assert (initial.read_bytes(), latest.read_bytes()) == original_payloads
    if has_ready_asset:
        assert ready_path.read_bytes() == image_bytes
    tasks = (await client.get(f"{API}/downloads")).json()["items"]
    assert len(tasks) == 3
    for task in tasks:
        assert task["status"] == "canceled" and task["next_retry_at"] is None
        assert task["error_code"] is None
        assert task["last_error"] == "Ignored unsupported Douyin article work"
    alerts = (await client.get(f"{API}/events")).json()["items"]
    ack = {event["id"]: event["acknowledged_at"] for event in alerts}
    assert ack[alert.id] is not None and ack[unrelated.id] is None
    assert (await client.get(f"{API}/jobs", params={"scope": "retry_downloads"})).json()["total"] == 0
    assert not calls and not adapter.detail_calls


@pytest.mark.parametrize("auto_retry", [False, True])
async def test_article_raw_payload_stops_retries_before_downloading(vault, auto_retry):
    app, client, adapter, account_id, calls = vault
    repo = app.state.works
    legacy = album("100")
    work = await repo.upsert_work(**replace(
        legacy, raw_payload={**legacy.raw_payload, "aweme_type": 163},
    ).as_upsert_kwargs())
    await repo.upsert_work_relation(account_id, work.id, "like")
    image = next(
        asset for asset in await app.state.downloader._assets(work.id)
        if asset.role == "image_slide"
    )
    await repo.set_asset_status(image.id, "failed")
    async with app.state.db_manager.write_transaction() as session:
        session.add(DownloadTask(
            work_id=work.id, asset_id=image.id, account_id=account_id, status="failed",
            error_code="DOWNLOAD_TIMEOUT", next_retry_at=utc_now(),
        ))
    if auto_retry:
        await app.state.scheduler.tick()
        (queued,) = (await client.get(f"{API}/jobs", params={"scope": "retry_downloads"})).json()["items"]
        job_id = queued["id"]
    else:
        response = await client.post(f"{API}/works/{work.id}/retry")
        assert response.status_code == 202, response.text
        job_id = response.json()["id"]

    job = await finish(client, job_id)
    assert (job["status"], job["assets_downloaded"], job["assets_failed"]) == ("succeeded", 0, 0)
    assert not calls and not adapter.detail_calls
    (task,) = (await client.get(f"{API}/downloads")).json()["items"]
    assert task["status"] == "canceled" and task["next_retry_at"] is None


async def test_duplicate_identity_and_decryption_failure_are_handled(vault):
    from app.db.models import Account
    from app.security.crypto import CredentialCipher

    app, client, _, account_id, _ = vault
    other = await client.post(f"{API}/accounts", json={"adapter_name": "fixture", "label": "Other"})
    other_id = other.json()["id"]
    duplicate = await client.put(
        f"{API}/accounts/{other_id}/credentials",
        json={
            "raw": "sessionid=other-cookie",
        },
    )
    assert duplicate.status_code == 409
    assert duplicate.json()["error"]["code"] == "CONFLICT_ACCOUNT_DUPLICATE"
    assert "other-cookie" not in duplicate.text
    async with app.state.db_manager.write_transaction() as session:
        row = await session.get(Account, account_id)
        row.credentials_enc = CredentialCipher(b"x" * 32).encrypt_json(
            account_id, {"irrelevant": 42}
        )
        row.last_health_check_at = None
    checked = await client.post(f"{API}/accounts/{account_id}/check-session")
    assert checked.status_code == 200
    assert checked.json()["auth_status"] == "error"
    assert "Reimport" in checked.json()["auth_status_reason"]


async def test_consecutive_upstream_failures_pause_unhealthy_account(vault):
    _, client, adapter, account_id, _ = vault
    adapter.pages = {None: CollectorError("fixture error")}
    for _ in range(5):
        job = await finish(client, await trigger(client, account_id))
        assert job["status"] == "failed" and job["error_code"] == "UPSTREAM_ERROR"
    assert adapter.page_calls == [None] * 5
    accounts = (await client.get(f"{API}/accounts")).json()
    assert accounts[0]["auth_status"] == "error"


async def test_scheduled_retry_consumes_exact_assets_and_advances_failed_refresh(vault):
    app, client, adapter, account_id, calls = vault
    original = album("100", folder="expired")
    cover = album("100").media_candidates[1]
    adapter.pages = {None: page([replace(original, media_candidates=[original.media_candidates[0], cover])])}
    adapter.detail["100"] = CollectorError("Detail unavailable for fixture")
    assert (await client.patch(f"{API}/accounts/{account_id}", json={"sync_enabled": False})).status_code == 200
    first = await finish(client, await trigger(client, account_id))
    assert first["status"] == "partial_succeeded"
    pending = (await client.get(f"{API}/downloads", params={"retry_pending": "true"})).json()["items"]
    assert len(pending) == 1
    initial = pending[0]
    assert initial["attempt_count"] == 1 and initial["error_code"] == "DOWNLOAD_URL_EXPIRED"
    assert initial["retry_state"] == "scheduled"

    adapter.detail_calls.clear()
    app.state.downloader._last_refresh_at.clear()
    await app.state.jobs.update(DownloadTask, initial["id"], next_retry_at=utc_now())
    await app.state.scheduler.tick()
    scheduled = (await client.get(f"{API}/jobs", params={"scope": "retry_downloads"})).json()["items"]
    assert len(scheduled) == 1, scheduled
    job = await finish(client, scheduled[0]["id"])
    assert job["assets_failed"] == 1
    assert adapter.detail_calls == ["100"]
    rows = (await client.get(f"{API}/downloads", params={"retry_pending": "true"})).json()["items"]
    assert len(rows) == 1
    assert rows[0]["asset_id"] == initial["asset_id"] and rows[0]["id"] != initial["id"]
    assert rows[0]["attempt_count"] == 2 and rows[0]["error_code"] == "DOWNLOAD_REFRESH_FAILED"
    assert rows[0]["next_retry_at"] > utc_now()
    assert (await app.state.jobs.get(DownloadTask, initial["id"])).next_retry_at is None
    assert sorted(path for path, _ in calls) == ["/expired/1", "/ok/cover"]

    app.state.downloader._last_refresh_at.clear()
    await app.state.jobs.update(DownloadTask, rows[0]["id"], next_retry_at=utc_now())
    await app.state.scheduler.tick()
    jobs = (await client.get(f"{API}/jobs", params={"scope": "retry_downloads"})).json()["items"]
    assert len(jobs) == 2
    await finish(client, jobs[0]["id"])
    failures = (await client.get(f"{API}/downloads", params={"job_id": jobs[0]["id"]})).json()["items"]
    assert len(failures) == 1
    assert failures[0]["retry_state"] == "exhausted" and failures[0]["attempt_count"] == 3
    assert failures[0]["next_retry_at"] is None
    assert adapter.detail_calls == ["100", "100"]
    alerts = (await client.get(f"{API}/events", params={"category": "download"})).json()["items"]
    assert alerts[0]["code"] == "DOWNLOAD_REFRESH_FAILED"


async def test_account_concurrency_gate_rechecks_stagger_on_settings_change(vault):
    _, client, adapter, first_account, _ = vault
    second_account = (await client.post(f"{API}/accounts", json={
        "label": "Second", "adapter_name": "fixture",
    })).json()["id"]
    adapter.health = SessionHealth(True, sec_uid="second-fixture-account", nickname="Other")
    imported = await client.put(f"{API}/accounts/{second_account}/credentials", json={
        "raw": "sessionid=fixture-second",
    })
    assert imported.json()["auth_status"] == "active"
    adapter.pages = {None: page()}
    adapter.gate = asyncio.Event()
    first_job = await trigger(client, first_account)
    try:
        async with asyncio.timeout(3):
            await adapter.page_started.wait()
        waiting = await trigger(client, second_account, scope="bookmark")
        assert (await client.get(f"{API}/jobs/{waiting}")).json()["status"] == "queued"
        assert (await client.post(f"{API}/accounts/{second_account}/archive")).status_code == 409
        changed = await client.patch(f"{API}/settings", json={
            "max_concurrent_sync_accounts": 2, "account_sync_stagger_sec": 0,
        })
        assert changed.status_code == 200
        assert (await finish(client, waiting))["status"] == "succeeded"
        assert (await client.get(f"{API}/jobs/{first_job}")).json()["status"] == "running"
    finally:
        adapter.gate.set()
    assert (await finish(client, first_job))["status"] == "succeeded"
