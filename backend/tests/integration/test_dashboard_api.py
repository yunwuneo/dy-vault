import errno
import threading
from contextlib import asynccontextmanager
from datetime import date, timedelta
from types import SimpleNamespace

import pytest
from test_m3_api import API, ORIGIN, client_for

from app.api.v1 import system
from app.config import Settings
from app.db.models import (
    ARCHIVE_STATUSES,
    AVAILABILITIES,
    WORK_TYPES,
    Account,
    Collection,
    CollectionItem,
    DownloadTask,
    MediaAsset,
    SyncJob,
    SystemEvent,
    Work,
    WorkRelation,
    format_utc,
    parse_utc,
)
from app.main import create_app
from app.repositories import system_stats
from app.storage.layout import LibraryLayout

DASHBOARD = f"{API}/system/dashboard"
STATS = f"{API}/system/stats"
NOW = "2026-12-10T20:15:00.000000Z"
EARLIER = "2026-12-09T12:00:00.000000Z"
RETRY_AT = "2026-12-11T12:00:00.000000Z"


def make_app(tmp_path, **settings):
    (tmp_path / "library").mkdir(exist_ok=True)
    return create_app(Settings(
        data_dir=tmp_path / "data", library_dir=tmp_path / "library",
        scheduler_enabled=False, **settings,
    ))


@pytest.fixture
async def vault(tmp_path, monkeypatch):
    monkeypatch.setattr(system, "utc_now", lambda: NOW)
    app = make_app(tmp_path)
    async with client_for(app) as client:
        yield app, client


async def add_work(session, aweme_id, **fields):
    work = Work(
        aweme_id=aweme_id, storage_rel_dir=LibraryLayout.compute_work_rel_dir(aweme_id, None),
        **fields,
    )
    session.add(work)
    await session.flush()
    return work


async def add_asset(session, aweme_id, *, status="pending", **work_fields):
    work = await add_work(session, aweme_id, **work_fields)
    asset = MediaAsset(
        work_id=work.id, role="video_primary", status=status,
        rel_path="video.mp4" if status == "ready" else None,
    )
    session.add(asset)
    await session.flush()
    return asset


async def add_download(session, asset, account=None, *, status="failed", **fields):
    task = DownloadTask(
        asset_id=asset.id, work_id=asset.work_id, account_id=account.id if account else None,
        status=status, **fields,
    )
    session.add(task)
    await session.flush()
    return task


async def get_dashboard(client, **params):
    result = await client.get(DASHBOARD, params=params)
    assert result.status_code == 200, result.text
    assert result.headers["cache-control"] == "no-store"
    return result.json()


async def test_password_dashboard_accepts_cookie_and_bearer(tmp_path):
    app = make_app(tmp_path, auth_mode="password", admin_password="fixture password")
    async with client_for(app) as client:
        denied = await client.get(DASHBOARD)
        assert denied.status_code == 401
        assert denied.json()["error"]["code"] == "UNAUTHORIZED"
        login = await client.post(
            f"{API}/auth/login", headers=ORIGIN, json={"password": "fixture password"},
        )
        assert login.status_code == 200
        await get_dashboard(client)
        issued = await client.post(
            f"{API}/auth/api-keys", headers=ORIGIN, json={"name": "Dashboard example"},
        )
        assert issued.status_code == 201
        client.cookies.clear()
        bearer = await client.get(DASHBOARD, headers={"Authorization": f"Bearer {issued.json()['key']}"})
        assert bearer.status_code == 200
        assert bearer.headers["cache-control"] == "no-store"


async def test_empty_dashboard_has_all_buckets_and_default_trend(vault, monkeypatch):
    _, client = vault

    def unexpected_classification(*_args):
        pytest.fail("Empty assets should skip download failure classification")

    monkeypatch.setattr(system_stats, "_classified_downloads", unexpected_classification)
    payload = await get_dashboard(client)
    assert payload["generated_at"] == NOW and payload["account_id"] is None
    assert payload["summary"] == {
        "total_works": 0, "archived_works": 0, "pending_or_failed_works": 0,
        "metadata_only_works": 0, "unavailable_works": 0, "unavailable_retained_works": 0,
        "total_collections": 0, "total_creators": 0, "last_sync_at": None, "unacknowledged_events": 0,
    }
    assert payload["distributions"] == {
        "by_archive_status": dict.fromkeys(ARCHIVE_STATUSES, 0),
        "by_work_type": dict.fromkeys(WORK_TYPES, 0),
        "by_availability": dict.fromkeys(AVAILABILITIES, 0),
        "by_source": dict.fromkeys(("like", "bookmark", "collection", "manual_url", "local_import", "creator"), 0),
        "by_codec": dict.fromkeys(("h264", "hevc", "other", "unknown"), 0),
    }
    assert payload["storage"]["by_work_type"] == dict.fromkeys(WORK_TYPES, 0)
    assert payload["storage"]["total_size_bytes"] == 0
    assert payload["downloads"] == {
        "queued": 0, "running": 0, "pending_retry": 0, "scheduled_retry": 0,
        "paused_account_retry": 0, "exhausted": 0, "non_retryable": 0,
        "manual_attention": 0, "attention_total": 0, "attention_items": [],
    }
    assert payload["trend"] == {
        "days": 30, "tz_offset_minutes": 0,
        "points": [
            {"date": (date(2026, 11, 11) + timedelta(days=day)).isoformat(),
             "discovered": 0, "archived": 0}
            for day in range(30)
        ],
    }
    assert payload["recent_jobs"] == []


@pytest.mark.parametrize(("field", "value"), [
    ("account_id", "0"), ("account_id", "-1"), ("account_id", str(2**63)),
    ("account_id", "abc"), ("account_id", "true"), ("account_id", "1.0"),
    ("days", "6"), ("days", "91"), ("days", "0"), ("days", "-7"), ("days", "30.5"),
    ("days", "30.0"), ("days", " 30"), ("days", "３0"), ("days", "0" * 19 + "30"),
    ("tz_offset_minutes", "-721"), ("tz_offset_minutes", "841"), ("tz_offset_minutes", "true"),
    ("unexpected", "unrecognized-must-not-be-echoed"),
])
async def test_dashboard_rejects_invalid_queries(vault, field, value):
    _, client = vault
    result = await client.get(DASHBOARD, params={field: value})
    assert result.status_code == 422, result.text
    assert result.json()["error"]["code"] == "VALIDATION_ERROR"
    assert "unrecognized-must-not-be-echoed" not in result.text


async def test_dashboard_distinguishes_missing_and_archived_accounts(vault):
    app, client = vault
    async with app.state.db_manager.write_transaction() as session:
        archived = Account(label="Archived", archived_at=EARLIER)
        session.add(archived)
    missing = await client.get(DASHBOARD, params={"account_id": 2**63 - 1})
    assert missing.status_code == 404
    assert missing.json()["error"] == {
        "code": "NOT_FOUND", "message": "Account not found", "details": {},
    }
    payload = await get_dashboard(client, account_id=f"+{archived.id}", days="+90")
    assert payload["account_id"] == archived.id
    assert len(payload["trend"]["points"]) == 90


async def test_account_scope_deduplicates_work_and_source_membership(vault):
    app, client = vault
    async with app.state.db_manager.write_transaction() as session:
        first, second = Account(label="First"), Account(label="Second")
        session.add_all([first, second])
        shared = await add_work(session, "101", total_size_bytes=100, first_seen_at=NOW)
        removed = await add_work(session, "102", total_size_bytes=20, first_seen_at=NOW)
        second_only = await add_work(session, "103", total_size_bytes=7, first_seen_at=NOW)
        collection_only = await add_work(session, "104", total_size_bytes=3, first_seen_at=NOW)
        session.add_all([
            WorkRelation(account_id=first.id, work_id=shared.id, source_type="like"),
            WorkRelation(account_id=first.id, work_id=shared.id, source_type="bookmark"),
            WorkRelation(account_id=first.id, work_id=removed.id, source_type="like",
                         state="removed_from_source"),
            WorkRelation(account_id=second.id, work_id=shared.id, source_type="like"),
            WorkRelation(account_id=second.id, work_id=second_only.id, source_type="manual_url"),
        ])
        a1 = Collection(account_id=first.id, remote_id="1", name="First folder")
        a2 = Collection(account_id=first.id, remote_id="2", name="Old folder", state="removed_from_source")
        b1 = Collection(account_id=second.id, remote_id="1", name="Second folder")
        session.add_all([a1, a2, b1])
        await session.flush()
        session.add_all([
            CollectionItem(collection_id=a1.id, work_id=shared.id),
            CollectionItem(collection_id=a2.id, work_id=shared.id),
            CollectionItem(collection_id=a2.id, work_id=collection_only.id, state="removed_from_source"),
            CollectionItem(collection_id=b1.id, work_id=shared.id),
        ])

    for scope, total, size, folders, sources in (
        ({}, 4, 130, 3, (2, 1, 2, 1)),
        ({"account_id": first.id}, 3, 123, 2, (2, 1, 2, 0)),
        ({"account_id": second.id}, 2, 107, 1, (1, 0, 1, 1)),
    ):
        payload = await get_dashboard(client, **scope)
        assert payload["summary"]["total_works"] == total
        assert payload["summary"]["total_collections"] == folders
        assert payload["storage"]["total_size_bytes"] == size
        assert payload["trend"]["points"][-1]["discovered"] == total
        assert payload["distributions"]["by_source"] == dict(zip(
            ("like", "bookmark", "collection", "manual_url", "local_import", "creator"), (*sources, 0, 0),
            strict=True,
        ))


async def test_local_import_source_has_no_account_owner(vault):
    app, client = vault
    async with app.state.db_manager.write_transaction() as session:
        account = Account(label="Owner")
        session.add(account)
        local = await add_work(session, "local_0123456789abcdef", work_type="video")
        shared = await add_work(session, "201", work_type="video")
        session.add_all([
            WorkRelation(work_id=local.id, source_type="local_import"),
            WorkRelation(work_id=shared.id, source_type="local_import"),
            WorkRelation(account_id=account.id, work_id=shared.id, source_type="like"),
        ])
    globally = await get_dashboard(client)
    assert globally["summary"]["total_works"] == globally["distributions"]["by_source"]["local_import"] == 2
    scoped = await get_dashboard(client, account_id=account.id)
    assert scoped["summary"]["total_works"] == 1
    assert scoped["distributions"]["by_source"]["local_import"] == 0


async def test_unavailable_retention_storage_and_codec_buckets(vault):
    app, client = vault
    async with app.state.db_manager.write_transaction() as session:
        for index, (kind, availability, archive, codec, size) in enumerate((
            ("video", "deleted_upstream", "archived", "h264", 100),
            ("video", "private_upstream", "partial", "hevc", 50),
            ("video", "active", "archived", "vvc", 25),
            ("video", "missing_from_source", "metadata_only", None, 0),
            ("image_album", "active", "archived", None, 7),
            ("live_album", "unknown", "failed", None, 0),
            ("unknown", "active", "pending", None, 0),
            ("live_album", "active", "downloading", None, 0),
        )):
            await add_work(
                session, str(300 + index), work_type=kind, availability=availability,
                archive_status=archive, primary_codec=codec, total_size_bytes=size,
            )
    payload = await get_dashboard(client)
    assert payload["summary"] == {
        "total_works": 8, "archived_works": 3, "pending_or_failed_works": 4,
        "metadata_only_works": 1, "unavailable_works": 4, "unavailable_retained_works": 2,
        "total_collections": 0, "total_creators": 0, "last_sync_at": None, "unacknowledged_events": 0,
    }
    assert payload["distributions"]["by_codec"] == {"h264": 1, "hevc": 1, "other": 1, "unknown": 1}
    assert payload["distributions"]["by_work_type"] == {
        "video": 4, "image_album": 1, "live_album": 2, "unknown": 1,
    }
    assert payload["storage"]["by_work_type"] == {
        "video": 175, "image_album": 7, "live_album": 0, "unknown": 0,
    }
    assert payload["storage"]["total_size_bytes"] == 182


async def test_downloads_choose_one_global_representative_and_rank_attention(vault):
    app, client = vault
    async with app.state.db_manager.write_transaction() as session:
        active = Account(label="Active", auth_status="active", cooldown_until=RETRY_AT)
        expired = Account(label="Expired", auth_status="session_expired")
        archived = Account(label="Archived", nickname="History", auth_status="active", archived_at=EARLIER)
        session.add_all([active, expired, archived])

        scheduled = await add_asset(session, "401")
        await add_download(session, scheduled, active, status="url_expired", next_retry_at=RETRY_AT)
        await add_download(session, scheduled, expired, error_code="DOWNLOAD_HTTP_403")

        exhausted = {"error_code": "DOWNLOAD_TIMEOUT", "attempt_count": 3}
        takeover = await add_asset(session, "402")
        await add_download(session, takeover, active, **exhausted)
        newest = await add_download(session, takeover, expired, finished_at=NOW, attempt_count=3)

        queued = await add_asset(session, "403")
        await add_download(session, queued, active, next_retry_at=RETRY_AT)
        await add_download(session, queued, expired, status="queued")
        running = await add_asset(session, "404")
        await add_download(session, running, expired, **exhausted)
        await add_download(session, running, active, status="running")

        for index, (aweme_id, fields) in enumerate((
            ("405", {"availability": "private_upstream"}),
            ("local_0123456789abcdef", {}),
            ("406", {"status": "ready"}),
        )):
            excluded = await add_asset(session, aweme_id, **fields)
            await add_download(session, excluded, active, **exhausted)
            await add_download(session, excluded, expired, next_retry_at=RETRY_AT, attempt_count=index)

        oldest = await add_download(
            session, await add_asset(session, "407", status="failed"), active,
            finished_at=EARLIER, updated_at=RETRY_AT, **exhausted,
        )
        tied_first = await add_download(
            session, await add_asset(session, "408"), active, finished_at=NOW, **exhausted,
        )
        tied_second = await add_download(
            session, await add_asset(session, "409"), active, updated_at=NOW, **exhausted,
        )
        non_retryable = [newest.id]
        for index in range(5):
            task = await add_download(
                session, await add_asset(session, str(410 + index)), expired, updated_at=NOW,
                error_code="DOWNLOAD_TIMEOUT", attempt_count=1,
            )
            non_retryable.append(task.id)
        paused_archived = await add_download(
            session, await add_asset(session, "415", desc_text="first  \n\tsecond " + "文" * 200),
            archived, next_retry_at=RETRY_AT, finished_at=RETRY_AT, status="url_expired",
        )
        paused_expired = await add_download(
            session, await add_asset(session, "416"), expired, next_retry_at=RETRY_AT, updated_at=NOW,
        )
        paused_accountless = await add_download(
            session, await add_asset(session, "417"), next_retry_at=RETRY_AT, updated_at=EARLIER,
        )

    for account, expected in (
        (None, (1, 1, 1, 3, 3, 6)),
        (active, (0, 1, 1, 0, 3, 0)),
        (expired, (1, 0, 0, 1, 0, 6)),
        (archived, (0, 0, 0, 1, 0, 0)),
    ):
        scope = {"account_id": account.id} if account else {}
        downloads = (await get_dashboard(client, **scope))["downloads"]
        queued_count, running_count, scheduled_count, paused_count, exhausted_count, non_count = expected
        assert {key: value for key, value in downloads.items() if key != "attention_items"} == {
            "queued": queued_count, "running": running_count, "scheduled_retry": scheduled_count,
            "paused_account_retry": paused_count, "pending_retry": scheduled_count + paused_count,
            "exhausted": exhausted_count, "non_retryable": non_count,
            "manual_attention": exhausted_count + non_count,
            "attention_total": exhausted_count + non_count + paused_count,
        }
        stats = (await client.get(STATS, params=scope)).json()
        assert downloads["pending_retry"] == stats["pending_retry_downloads"]
        if account is None:
            items = downloads["attention_items"]
            assert [item["id"] for item in items] == [
                tied_second.id, tied_first.id, oldest.id, *reversed(non_retryable), paused_archived.id,
            ]
            assert [item["retry_state"] for item in items] == (
                ["exhausted"] * 3 + ["non_retryable"] * 6 + ["paused_account"]
            )
            assert all(item["next_retry_at"] is None for item in items[:-1])
            assert items[-1] == {
                "id": paused_archived.id, "job_id": None, "work_id": paused_archived.work_id,
                "aweme_id": "415", "work_desc": "first second " + "文" * 107,
                "asset_id": paused_archived.asset_id, "asset_role": "video_primary", "asset_sort_order": 0,
                "account_id": archived.id, "account_label": "Archived", "account_nickname": "History",
                "account_archived_at": EARLIER, "status": "url_expired", "retry_state": "paused_account",
                "error_code": None, "last_error": None, "attempt_count": 0, "max_attempts": 3,
                "next_retry_at": RETRY_AT, "finished_at": RETRY_AT, "updated_at": paused_archived.updated_at,
            }
            assert paused_accountless.id not in {item["id"] for item in items}
        elif account is expired:
            items = downloads["attention_items"]
            assert [item["id"] for item in items] == [*reversed(non_retryable), paused_expired.id]
            assert items[-1]["next_retry_at"] == RETRY_AT


@pytest.mark.parametrize(("offset", "first_date", "window_start"), [
    ("+330", date(2026, 12, 5), "2026-12-04T18:30:00.000000Z"),
    ("-330", date(2026, 12, 4), "2026-12-04T05:30:00.000000Z"),
    ("+840", date(2026, 12, 5), "2026-12-04T10:00:00.000000Z"),
    ("-720", date(2026, 12, 4), "2026-12-04T12:00:00.000000Z"),
])
async def test_trend_respects_offset_and_fractional_midnight(vault, offset, first_date, window_start):
    app, client = vault
    start = parse_utc(window_start)
    one_microsecond = timedelta(microseconds=1)
    next_day = start + timedelta(days=1)
    end = start + timedelta(days=7)
    async with app.state.db_manager.write_transaction() as session:
        for index, (seen, archived, status) in enumerate((
            (start - one_microsecond, start - one_microsecond, "archived"),
            (start, start, "archived"),
            (next_day - one_microsecond, next_day, "archived"),
            (next_day, next_day - one_microsecond, "archived"),
            (next_day, next_day, "partial"),
            (next_day, None, "archived"),
            (end - one_microsecond, end - one_microsecond, "archived"),
            (end, end, "archived"),
            (end + timedelta(days=1), end + timedelta(days=1), "archived"),
        )):
            await add_work(
                session, str(500 + index), first_seen_at=format_utc(seen), archive_status=status,
                archived_at=format_utc(archived) if archived else None,
            )
    trend = (await get_dashboard(client, days=7, tz_offset_minutes=offset))["trend"]
    assert trend == {
        "days": 7, "tz_offset_minutes": int(offset),
        "points": [
            {"date": (first_date + timedelta(days=day)).isoformat(),
             "discovered": discovered, "archived": archived}
            for day, (discovered, archived) in enumerate([(2, 2), (3, 1), *[(0, 0)] * 4, (1, 1)])
        ],
    }


async def test_recent_jobs_and_download_errors_are_scoped_redacted_and_bounded(vault):
    app, client = vault
    token = "dyv_" + "fixture_token" * 3
    error = (
        "Network error\nCookie: sessionid=fixture_cookie; custom=fixture_custom\n"
        f"Token {token}\n"
        "https://cdn.example.com/path?x-signature=fixture_signature&X-Bogus=fixture_bogus"
        "&a_bogus=fixture_also_bogus#fixture_fragment\n"
        "HTTP://example.com/path#fixture_other_fragment\n"
        "socks5://user:fixture_proxy@example.com:1080 SOCKS5H://example.com/fixture_proxy\n"
        "ws://example.com/fixture_socket WSS://example.com/fixture_socket\n"
        + "text " * 80
    )
    async with app.state.db_manager.write_transaction() as session:
        first = Account(label="First", nickname="Nick", archived_at=EARLIER)
        second = Account(label="Second")
        session.add_all([first, second])
        asset = await add_asset(session, "601")
        job_ids = {first.id: [], second.id: []}
        for index in range(14):
            account = first if index % 3 else second
            job = SyncJob(
                account_id=account.id, scope="like", mode="deep", trigger="manual", status="failed",
                error_message=error, error_code="EXAMPLE", works_seen=index, created_at=EARLIER,
            )
            session.add(job)
            await session.flush()
            job_ids[account.id].append(job.id)
        failed = await add_download(session, asset, first, last_error=error, job_id=job_ids[first.id][-1])

    for account, ids in (
        (None, sorted(job_ids[first.id] + job_ids[second.id], reverse=True)[:8]),
        (first, job_ids[first.id][::-1][:8]),
        (second, job_ids[second.id][::-1]),
    ):
        payload = await get_dashboard(client, **({"account_id": account.id} if account else {}))
        jobs = payload["recent_jobs"]
        assert [job["id"] for job in jobs] == ids
        for job in jobs:
            if job["account_id"] == first.id:
                assert (job["account_label"], job["account_nickname"], job["account_archived_at"]) == (
                    "First", "Nick", EARLIER,
                )
            assert "pages_fetched" not in job
            assert job["error_code"] == "EXAMPLE"
        errors = [job["error_message"] for job in jobs]
        if account is not second:
            item, = payload["downloads"]["attention_items"]
            assert (item["id"], item["job_id"]) == (failed.id, job_ids[first.id][-1])
            errors.append(item["last_error"])
        else:
            assert payload["downloads"]["attention_items"] == []
        for summary in errors:
            assert len(summary) == 240 and summary.endswith("…")
            assert summary.startswith("Network error Cookie: [REDACTED] Token [REDACTED] ")
            assert summary.count("[URL_REDACTED]") == 6
            assert "fixture_" not in summary and "\n" not in summary
            assert all(fragment not in summary for fragment in ("x-signature", "X-Bogus", "a_bogus"))


async def test_downloader_redacts_failure_before_persisting_task(vault):
    app, _ = vault
    db = app.state.db_manager
    async with db.write_transaction() as session:
        asset = await add_asset(session, "602", status="downloading")
        task = await add_download(session, asset, status="running")

    await app.state.downloader._finish(
        task, "failed", "failed", "Cookie: sessionid=fixture_cookie\nToken dyv_fixture_token",
    )
    async with db.read_session() as session:
        saved = await session.get(DownloadTask, task.id)
        saved_asset = await session.get(MediaAsset, asset.id)
        assert saved.last_error == "Cookie: [REDACTED]\nToken [REDACTED]"
        assert saved_asset.last_error == saved.last_error


@pytest.mark.parametrize(("data_dev", "library_dev", "same"), [(1, 1, True), (1, 2, False)])
async def test_disk_probes_run_in_threads_after_read_transaction(vault, monkeypatch, data_dev, library_dev, same):
    app, client = vault
    db = app.state.db_manager
    read_session = db.read_session
    reader_active = False
    request_thread = threading.get_ident()

    @asynccontextmanager
    async def track_reader():
        nonlocal reader_active
        async with read_session() as session:
            reader_active = True
            yield session
        reader_active = False

    def probe(path, label):
        assert not reader_active and threading.get_ident() != request_thread
        assert path == getattr(app.state.settings, f"{label}_dir")
        if label == "data":
            return 1000, 400, 600, data_dev
        return 2000, 1200, 800, library_dev

    monkeypatch.setattr(db, "read_session", track_reader)
    monkeypatch.setattr(system_stats, "_read_disk_usage", probe)
    assert (await get_dashboard(client))["storage"] == {
        "total_size_bytes": 0, "by_work_type": dict.fromkeys(WORK_TYPES, 0),
        "data_total_bytes": 1000, "data_used_bytes": 400, "data_free_bytes": 600,
        "library_total_bytes": 2000, "library_used_bytes": 1200, "library_free_bytes": 800,
        "same_filesystem": same, "storage_status": "online", "storage_migration_active": False,
    }


async def test_disk_usage_error_only_nulls_the_failed_probe(vault, monkeypatch, caplog):
    app, client = vault
    data_dir = app.state.settings.data_dir

    def disk_usage(path):
        if path == data_dir:
            raise OSError(errno.EACCES, "private path", str(path))
        return 100, 30, 70

    monkeypatch.setattr(system_stats, "shutil", SimpleNamespace(disk_usage=disk_usage))
    storage = (await get_dashboard(client))["storage"]
    assert [storage[f"data_{field}_bytes"] for field in ("total", "used", "free")] == [None] * 3
    assert [storage[f"library_{field}_bytes"] for field in ("total", "used", "free")] == [100, 30, 70]
    assert storage["same_filesystem"] is None
    stats = (await client.get(STATS)).json()
    assert stats["data_free_bytes"] == 0 and stats["library_free_bytes"] == 70
    messages = [r.getMessage() for r in caplog.records if r.name == system_stats.__name__]
    assert messages == [f"Disk usage probe failed for data (errno={errno.EACCES})"] * 2
    assert str(data_dir) not in caplog.text


def stats_fields(dashboard):
    return {
        "account_id": dashboard["account_id"],
        "pending_retry_downloads": dashboard["downloads"]["pending_retry"],
        **{key: dashboard["summary"][key] for key in (
            "total_works", "archived_works", "pending_or_failed_works", "unavailable_works",
            "total_collections", "total_creators", "last_sync_at", "unacknowledged_events",
        )},
        **{key: dashboard["distributions"][key] for key in ("by_work_type", "by_archive_status")},
        **{key: dashboard["storage"][key] for key in (
            "total_size_bytes", "data_free_bytes", "library_free_bytes",
            "storage_status", "storage_migration_active",
        )},
    }


async def test_stats_parity_and_dashboard_snapshot_during_a_commit(vault, monkeypatch):
    app, client = vault
    db = app.state.db_manager
    monkeypatch.setattr(system_stats, "shutil", SimpleNamespace(disk_usage=lambda _path: (100, 30, 70)))
    async with db.write_transaction() as session:
        first = Account(label="First", auth_status="active")
        second = Account(label="Second")
        session.add_all([first, second])
        asset = await add_asset(
            session, "701", first_seen_at=NOW, archived_at=NOW,
            archive_status="archived", work_type="video", total_size_bytes=35,
        )
        await add_download(session, asset, first, next_retry_at=RETRY_AT)
        session.add_all([
            WorkRelation(account_id=first.id, work_id=asset.work_id, source_type="bookmark"),
            Collection(account_id=first.id, name="One", remote_id="1"),
            SyncJob(account_id=first.id, scope="like", mode="deep", trigger="manual",
                    status="partial_succeeded", finished_at=EARLIER),
            SyncJob(account_id=second.id, scope="manual_url", mode="single", trigger="manual",
                    status="succeeded", finished_at=NOW),
            SyncJob(account_id=first.id, scope="like", mode="incremental", trigger="manual",
                    status="failed", finished_at=NOW),
            SystemEvent(account_id=first.id, level="warning", category="sync", code="FIRST", message="Example"),
            SystemEvent(level="error", category="system", code="GLOBAL", message="Example"),
            SystemEvent(account_id=first.id, level="info", category="sync", code="INFO", message="Example"),
            SystemEvent(account_id=first.id, level="error", category="sync", code="ACK", message="Example",
                        acknowledged_at=NOW),
        ])

    for account_id, event_count in ((first.id, 1), (None, 2)):
        scope = {"account_id": account_id} if account_id is not None else {}
        before = await get_dashboard(client, **scope)
        assert stats_fields(before) == (await client.get(STATS, params=scope)).json()
        assert before["summary"]["unacknowledged_events"] == event_count
        assert before["summary"]["last_sync_at"] == EARLIER
        assert before["downloads"]["pending_retry"] == 1

    read_work_totals = system_stats.read_work_totals

    async def commit_after_first_select(session, works):
        totals = await read_work_totals(session, works)
        async with db.write_transaction() as writer:
            new_asset = await add_asset(writer, "702", first_seen_at=NOW)
            await add_download(writer, new_asset, first, next_retry_at=RETRY_AT)
            writer.add_all([
                WorkRelation(account_id=first.id, work_id=new_asset.work_id, source_type="like"),
                Collection(account_id=first.id, name="Two", remote_id="2"),
                SyncJob(account_id=first.id, scope="all", mode="deep", trigger="manual",
                        status="succeeded", finished_at=NOW),
            ])
        return totals

    with monkeypatch.context() as patch:
        patch.setattr(system_stats, "read_work_totals", commit_after_first_select)
        assert await get_dashboard(client) == before

    after = await get_dashboard(client)
    assert after["summary"]["total_works"] == after["summary"]["total_collections"] == 2
    assert after["summary"]["last_sync_at"] == NOW
    assert after["downloads"]["pending_retry"] == 2
    assert after["trend"]["points"][-1]["discovered"] == 2
    assert stats_fields(after) == (await client.get(STATS)).json()
