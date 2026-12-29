import sqlite3
from contextlib import closing
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest
from alembic.config import Config
from sqlalchemy.engine import URL
from test_m3_sync import API, album, finish, page, trigger
from test_m3_sync import media_files as media_files
from test_m3_sync import vault as vault

from alembic import command
from app.collectors.base import SessionHealth
from app.db.models import Account, DownloadTask, SyncJob, format_utc


def _live_quiet_window(now: datetime | None = None) -> dict[str, str]:
    current = (now or datetime.now(UTC)).astimezone(UTC)
    start = (current - timedelta(hours=1)).strftime("%H:%M")
    end = (current + timedelta(hours=1)).strftime("%H:%M")
    return {"start": start, "end": end}


async def _create_active_account(
    client, adapter, *, label: str, sec_uid: str, uid: str, extra: dict | None = None
) -> int:
    created = await client.post(
        f"{API}/accounts",
        json={"label": label, "adapter_name": "fixture", **(extra or {})},
    )
    assert created.status_code == 201, created.text
    account_id = created.json()["id"]
    previous_health = adapter.health
    try:
        adapter.health = SessionHealth(True, sec_uid=sec_uid, uid=uid, nickname=label)
        imported = await client.put(
            f"{API}/accounts/{account_id}/credentials",
            json={"raw": f"sessionid=secret-{uid}; ttwid=track-{uid}"},
        )
        assert imported.status_code == 200, imported.text
        assert imported.json()["auth_status"] == "active"
    finally:
        adapter.health = previous_health
    return account_id


async def _insert_completed_all_job(app, account_id: int, mode: str, created_at: datetime) -> None:
    ts = format_utc(created_at)
    async with app.state.db_manager.write_transaction() as session:
        session.add(
            SyncJob(
                account_id=account_id,
                scope="all",
                mode=mode,
                trigger="scheduled",
                status="succeeded",
                started_at=ts,
                finished_at=ts,
                created_at=ts,
            )
        )


def test_migration_0006_round_trip_and_check_constraints(tmp_path):
    db_path = tmp_path / "quiet_hours.db"
    config = Config(Path(__file__).resolve().parents[2] / "alembic.ini")
    config.attributes["sqlalchemy_url"] = URL.create("sqlite", database=str(db_path))
    command.upgrade(config, "0005")
    with closing(sqlite3.connect(db_path)) as db, db:
        db.execute(
            "INSERT INTO accounts(id, label, created_at, updated_at) VALUES (1, 'Legacy', 't', 't')"
        )

    command.upgrade(config, "0006")
    with closing(sqlite3.connect(db_path)) as db:
        assert db.execute("SELECT version_num FROM alembic_version").fetchone() == ("0006",)

    with closing(sqlite3.connect(db_path)) as db, db:
        row = db.execute(
            "SELECT quiet_hours_enabled, quiet_hours_json, quiet_hours_tz_offset_minutes "
            "FROM accounts WHERE id = 1"
        ).fetchone()
        assert row == (0, "[]", 480)
        with pytest.raises(sqlite3.IntegrityError):
            db.execute("UPDATE accounts SET quiet_hours_enabled = 2 WHERE id = 1")
        with pytest.raises(sqlite3.IntegrityError):
            db.execute("UPDATE accounts SET quiet_hours_tz_offset_minutes = 841 WHERE id = 1")
        with pytest.raises(sqlite3.IntegrityError):
            db.execute("UPDATE accounts SET quiet_hours_tz_offset_minutes = -721 WHERE id = 1")

    command.downgrade(config, "0005")
    with closing(sqlite3.connect(db_path)) as db:
        assert db.execute("SELECT version_num FROM alembic_version").fetchone() == ("0005",)
        cols = {row[1] for row in db.execute("PRAGMA table_info('accounts')")}
        assert "quiet_hours_enabled" not in cols
        assert "quiet_hours_json" not in cols
        assert "quiet_hours_tz_offset_minutes" not in cols


async def test_accounts_api_quiet_hours_validation_and_archived_behavior(vault):
    _app, client, _adapter, account_id, _ = vault

    # Defaults on existing account
    view = (await client.get(f"{API}/accounts/{account_id}")).json()
    assert view["quiet_hours_enabled"] is False
    assert view["quiet_hours"] == []
    assert view["quiet_hours_tz_offset_minutes"] == 480
    assert view["quiet_hours_active"] is False
    assert view["quiet_hours_until"] is None

    # Create with quiet hours enabled and valid windows
    created = await client.post(
        f"{API}/accounts",
        json={
            "label": "Night Owl",
            "quiet_hours_enabled": True,
            "quiet_hours": [{"start": "23:00", "end": "07:00"}, {"start": "12:00", "end": "13:30"}],
            "quiet_hours_tz_offset_minutes": 480,
        },
    )
    assert created.status_code == 201, created.text
    created_body = created.json()
    assert created_body["quiet_hours_enabled"] is True
    assert created_body["quiet_hours"] == [
        {"start": "23:00", "end": "07:00"},
        {"start": "12:00", "end": "13:30"},
    ]
    assert created_body["quiet_hours_tz_offset_minutes"] == 480

    # Create rejections
    for payload in (
        {"label": "BadNoWindows", "quiet_hours_enabled": True},
        {"label": "Bad1", "quiet_hours_enabled": True, "quiet_hours": []},
        {
            "label": "Bad2",
            "quiet_hours": [
                {"start": "00:00", "end": "12:00"},
                {"start": "12:00", "end": "00:00"},
            ],
        },
        {"label": "Bad3", "quiet_hours": [{"start": "０９:００", "end": "10:00"}]},
        {"label": "Bad4", "quiet_hours_tz_offset_minutes": True},
        {"label": "Bad5", "quiet_hours_enabled": 1},
    ):
        resp = await client.post(f"{API}/accounts", json=payload)
        assert resp.status_code == 422, (payload, resp.text)

    # PATCH rejections: explicit null, merged-state violations, invalid types
    for payload in (
        {"quiet_hours_enabled": None},
        {"quiet_hours": None},
        {"quiet_hours_tz_offset_minutes": None},
        {"quiet_hours_enabled": True},  # account_id has empty windows
        {"quiet_hours_enabled": 1},
        {"quiet_hours_tz_offset_minutes": True},
        {"quiet_hours_tz_offset_minutes": False},
        {"quiet_hours_tz_offset_minutes": 841},
        {
            "quiet_hours": [
                {"start": "01:00", "end": "02:00"},
                {"start": "03:00", "end": "04:00"},
                {"start": "05:00", "end": "06:00"},
                {"start": "07:00", "end": "08:00"},
            ]
        },
        {"quiet_hours": [{"start": "01:00", "end": "02:00"}, {"start": "01:00", "end": "02:00"}]},
        {"quiet_hours": [{"start": "01:00", "end": "01:00"}]},
    ):
        resp = await client.patch(f"{API}/accounts/{account_id}", json=payload)
        assert resp.status_code == 422, (payload, resp.text)

    # Configure windows first (still disabled), then enable
    step1 = await client.patch(
        f"{API}/accounts/{account_id}",
        json={"quiet_hours": [{"start": "00:00", "end": "23:59"}], "quiet_hours_tz_offset_minutes": 0},
    )
    assert step1.status_code == 200, step1.text
    assert step1.json()["quiet_hours_enabled"] is False
    assert step1.json()["quiet_hours_active"] is False

    step2 = await client.patch(
        f"{API}/accounts/{account_id}",
        json={"quiet_hours_enabled": True},
    )
    assert step2.status_code == 200, step2.text
    assert step2.json()["quiet_hours_enabled"] is True

    # Disable then re-enable with only quiet_hours_enabled=True preserves existing windows
    disabled = await client.patch(
        f"{API}/accounts/{account_id}",
        json={"quiet_hours_enabled": False},
    )
    assert disabled.status_code == 200, disabled.text
    assert disabled.json()["quiet_hours_enabled"] is False
    assert disabled.json()["quiet_hours"] == [{"start": "00:00", "end": "23:59"}]

    reenabled = await client.patch(
        f"{API}/accounts/{account_id}",
        json={"quiet_hours_enabled": True},
    )
    assert reenabled.status_code == 200, reenabled.text
    assert reenabled.json()["quiet_hours_enabled"] is True
    assert reenabled.json()["quiet_hours"] == [{"start": "00:00", "end": "23:59"}]

    # Cannot clear windows while enabled
    clear_while_enabled = await client.patch(
        f"{API}/accounts/{account_id}",
        json={"quiet_hours": []},
    )
    assert clear_while_enabled.status_code == 422

    # Simultaneously disabling and clearing windows succeeds
    disable_and_clear = await client.patch(
        f"{API}/accounts/{account_id}",
        json={"quiet_hours_enabled": False, "quiet_hours": []},
    )
    assert disable_and_clear.status_code == 200, disable_and_clear.text
    assert disable_and_clear.json()["quiet_hours_enabled"] is False
    assert disable_and_clear.json()["quiet_hours"] == []

    # Re-enable with a live window covering current UTC time so it is actively sleeping before archive
    live_enabled = await client.patch(
        f"{API}/accounts/{account_id}",
        json={
            "quiet_hours_enabled": True,
            "quiet_hours": [_live_quiet_window()],
            "quiet_hours_tz_offset_minutes": 0,
        },
    )
    assert live_enabled.status_code == 200, live_enabled.text
    assert live_enabled.json()["quiet_hours_active"] is True
    assert live_enabled.json()["quiet_hours_until"] is not None

    # Archive account: quiet_hours_active forced False and quiet_hours_until None, PATCH rejected with 409
    archived = await client.post(f"{API}/accounts/{account_id}/archive")
    assert archived.status_code == 200, archived.text
    assert archived.json()["quiet_hours_active"] is False
    assert archived.json()["quiet_hours_until"] is None

    listed = await client.get(f"{API}/accounts", params={"include_archived": True})
    assert listed.status_code == 200, listed.text
    archived_item = next(item for item in listed.json() if item["id"] == account_id)
    assert archived_item["is_archived"] is True
    assert archived_item["quiet_hours_active"] is False
    assert archived_item["quiet_hours_until"] is None

    for archived_patch in (
        {"quiet_hours_enabled": False},
        {"quiet_hours": [{"start": "01:00", "end": "02:00"}]},
        {"quiet_hours_tz_offset_minutes": 480},
    ):
        patch_archived = await client.patch(
            f"{API}/accounts/{account_id}",
            json=archived_patch,
        )
        assert patch_archived.status_code == 409, (archived_patch, patch_archived.text)
        assert patch_archived.json()["error"]["code"] == "ACCOUNT_ARCHIVED"


async def test_scheduler_quiet_hours_skips_deep_and_incremental_preserves_jitter_and_wakes_on_boundary(
    vault,
):
    app, client, adapter, account_a, _ = vault
    adapter.pages = {None: page()}

    # Account A: quiet hours 01:00-08:00 UTC+8, poll=60m, deep=7d
    resp_a = await client.patch(
        f"{API}/accounts/{account_a}",
        json={
            "poll_interval_minutes": 60,
            "deep_sync_interval_days": 7,
            "quiet_hours_enabled": True,
            "quiet_hours": [{"start": "01:00", "end": "08:00"}],
            "quiet_hours_tz_offset_minutes": 480,
        },
    )
    assert resp_a.status_code == 200, resp_a.text

    # Account B: long-interval account (poll=1440m, deep=30d) also with quiet hours 01:00-08:00 UTC+8,
    # NOT due at wake time — must not trigger prematurely when quiet hours end.
    account_b = await _create_active_account(
        client,
        adapter,
        label="Long Interval",
        sec_uid="fixture-long-interval",
        uid="201",
        extra={
            "poll_interval_minutes": 1440,
            "deep_sync_interval_days": 30,
            "quiet_hours_enabled": True,
            "quiet_hours": [{"start": "01:00", "end": "08:00"}],
            "quiet_hours_tz_offset_minutes": 480,
        },
    )

    # Local 2030-06-10 01:00:00+08:00 == 2030-06-09 17:00:00Z
    quiet_start = datetime(2030, 6, 9, 17, 0, 0, tzinfo=UTC)
    quiet_late = datetime(2030, 6, 9, 23, 59, 59, tzinfo=UTC)  # 07:59:59+08:00
    quiet_end = datetime(2030, 6, 10, 0, 0, 0, tzinfo=UTC)  # 08:00:00+08:00

    # Account B had a recent deep sync 2 hours before quiet_end -> neither incremental nor deep is due
    await _insert_completed_all_job(app, account_b, "deep", quiet_end - timedelta(hours=2))

    # Case 1: Account A has ONLY incremental due (deep ran 1 day ago, incremental ran 3 hours ago)
    await _insert_completed_all_job(app, account_a, "deep", quiet_start - timedelta(days=1))
    await _insert_completed_all_job(app, account_a, "incremental", quiet_start - timedelta(hours=3))

    sentinel_jitter = (("sentinel", 60, 15), 4.25)
    app.state.scheduler._jitter[account_a] = sentinel_jitter
    await app.state.scheduler.tick(now=quiet_start)
    await app.state.scheduler.tick(now=quiet_late)

    # Incremental skipped and jitter never overwritten during quiet hours
    assert app.state.scheduler._jitter[account_a] == sentinel_jitter
    scheduled_jobs = [
        job
        for job in (await client.get(f"{API}/jobs")).json()["items"]
        if job["trigger"] == "scheduled" and job["status"] != "succeeded"
    ]
    assert scheduled_jobs == []

    # Case 2: Deep sync is ALSO due for Account A (overwrite historical deep job timestamp to 10 days ago)
    old_ts = format_utc(quiet_start - timedelta(days=10))
    async with app.state.db_manager.write_transaction() as session:
        rows = (
            await session.execute(
                SyncJob.__table__.select().where(SyncJob.account_id == account_a)
            )
        ).all()
        assert rows
        await session.execute(
            SyncJob.__table__.update()
            .where(SyncJob.account_id == account_a)
            .values(created_at=old_ts, started_at=old_ts, finished_at=old_ts)
        )

    await app.state.scheduler.tick(now=quiet_start)
    await app.state.scheduler.tick(now=quiet_late)
    assert app.state.scheduler._jitter[account_a] == sentinel_jitter
    active_or_new = [
        job
        for job in (await client.get(f"{API}/jobs")).json()["items"]
        if job["account_id"] == account_a and job["created_at"] != old_ts
    ]
    assert active_or_new == []

    # Exact quiet-hours exit instant (08:00:00+08:00):
    # Account A enqueues due DEEP sync (takes priority over incremental), Account B stays idle.
    await app.state.scheduler.tick(now=quiet_end)
    jobs_after_wake = (await client.get(f"{API}/jobs")).json()["items"]
    woken_a = [
        job
        for job in jobs_after_wake
        if job["account_id"] == account_a and job["created_at"] != old_ts
    ]
    assert len(woken_a) == 1
    assert woken_a[0]["trigger"] == "scheduled"
    assert woken_a[0]["scope"] == "all"
    assert woken_a[0]["mode"] == "deep"
    await finish(client, woken_a[0]["id"])

    woken_b = [
        job
        for job in jobs_after_wake
        if job["account_id"] == account_b and job["created_at"] != format_utc(quiet_end - timedelta(hours=2))
    ]
    assert woken_b == []


async def test_scheduler_skips_sync_and_auto_retry_during_quiet_hours_and_keeps_retry_scheduled(
    vault, monkeypatch
):
    app, client, adapter, account_id, _ = vault
    # Live window wrapping current UTC time so GET /accounts, /downloads, /dashboard are checked while sleeping
    live_window = _live_quiet_window()
    patched = await client.patch(
        f"{API}/accounts/{account_id}",
        json={
            "quiet_hours_enabled": True,
            "quiet_hours": [live_window],
            "quiet_hours_tz_offset_minutes": 0,
        },
    )
    assert patched.status_code == 200, patched.text
    assert patched.json()["quiet_hours_active"] is True

    # Prepare one failed download with next_retry_at due
    work = album("100", images=1)
    adapter.pages = {None: page([replace(work, media_candidates=work.media_candidates[:1])])}
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(lambda _req: httpx.Response(502))
    ) as cdn:
        with monkeypatch.context() as mp:
            mp.setattr(app.state.downloader, "client", cdn)
            manual_job = await finish(client, await trigger(client, account_id))
            assert manual_job["status"] == "partial_succeeded"

    downloads = (await client.get(f"{API}/downloads", params={"retry_pending": True})).json()["items"]
    assert len(downloads) == 1
    task_id = downloads[0]["id"]

    # Switch to a deterministic window (23:00-07:00 UTC+8) AND keep live window?
    # Better: use live UTC time + past due_at for both live API checks and tick(now=now_in_quiet)!
    in_quiet = datetime.now(UTC)
    due_at = format_utc(in_quiet - timedelta(minutes=5))
    await app.state.jobs.update(DownloadTask, task_id, next_retry_at=due_at)

    app.state.scheduler._jitter.clear()
    await app.state.scheduler.tick(now=in_quiet)

    # No scheduled sync job enqueued, jitter untouched, no retry_downloads enqueued, next_retry_at intact
    assert account_id not in app.state.scheduler._jitter
    jobs_after_quiet = (await client.get(f"{API}/jobs")).json()["items"]
    assert all(job["trigger"] != "scheduled" for job in jobs_after_quiet)
    assert (await app.state.jobs.get(DownloadTask, task_id)).next_retry_at == due_at

    # While sleeping, GET /downloads and GET /system/dashboard classify the task as 'scheduled'
    # (NOT paused_account / attention_items)
    dl_list = (await client.get(f"{API}/downloads", params={"account_id": account_id})).json()["items"]
    dl_item = next(item for item in dl_list if item["id"] == task_id)
    assert dl_item["retry_state"] == "scheduled"
    assert dl_item["retry_scheduled"] is True
    assert dl_item["next_retry_at"] == due_at

    dashboard = (await client.get(f"{API}/system/dashboard", params={"account_id": account_id})).json()
    assert dashboard["downloads"]["scheduled_retry"] == 1
    assert dashboard["downloads"]["paused_account_retry"] == 0
    assert dashboard["downloads"]["attention_total"] == 0
    assert dashboard["downloads"]["attention_items"] == []

    # Outside quiet hours: 3 hours later (outside the [now-1h, now+1h] window)
    out_quiet = in_quiet + timedelta(hours=3)
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(lambda _req: httpx.Response(502))
    ) as cdn:
        monkeypatch.setattr(app.state.downloader, "client", cdn)
        await app.state.scheduler.tick(now=out_quiet)
        jobs_after_wake = (await client.get(f"{API}/jobs")).json()["items"]
        scheduled_scopes = {job["scope"] for job in jobs_after_wake if job["trigger"] == "scheduled"}
        assert "all" in scheduled_scopes
        assert "retry_downloads" in scheduled_scopes
        for job in jobs_after_wake:
            if job["trigger"] == "scheduled":
                await finish(client, job["id"])


async def test_scheduler_quiet_hours_multi_account_isolation(vault, monkeypatch):
    app, client, adapter, account_a, _ = vault

    # Disable multi-account stagger delay so consecutive account jobs complete immediately in test
    assert (
        await client.patch(
            f"{API}/settings",
            json={"account_sync_stagger_sec": 0, "global_request_delay_min_sec": 0, "global_request_delay_max_sec": 0},
        )
    ).status_code == 200

    # Account A: sleeping during 01:00-08:00 UTC+8
    assert (
        await client.patch(
            f"{API}/accounts/{account_a}",
            json={
                "quiet_hours_enabled": True,
                "quiet_hours": [{"start": "01:00", "end": "08:00"}],
                "quiet_hours_tz_offset_minutes": 480,
            },
        )
    ).status_code == 200

    # Account B: quiet hours disabled
    account_b = await _create_active_account(
        client, adapter, label="No Quiet", sec_uid="fixture-no-quiet", uid="301"
    )
    # Account C: quiet hours enabled (12:00-14:00 UTC+8), NOT sleeping at 03:00+08:00
    account_c = await _create_active_account(
        client,
        adapter,
        label="Midday Quiet",
        sec_uid="fixture-midday-quiet",
        uid="302",
        extra={
            "quiet_hours_enabled": True,
            "quiet_hours": [{"start": "12:00", "end": "14:00"}],
            "quiet_hours_tz_offset_minutes": 480,
        },
    )

    # Create a distinct failed download for each account
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(lambda _req: httpx.Response(502))
    ) as cdn:
        with monkeypatch.context() as mp:
            mp.setattr(app.state.downloader, "client", cdn)
            for idx, acc_id in enumerate((account_a, account_b, account_c), start=1):
                work = album(f"50{idx}", images=1)
                adapter.pages = {None: page([replace(work, media_candidates=work.media_candidates[:1])])}
                job = await finish(client, await trigger(client, acc_id))
                assert job["status"] == "partial_succeeded"

    # Tick at 2030-01-01 19:00:00Z == 2030-01-02 03:00:00+08:00 (A sleeping, B & C active)
    tick_time = datetime(2030, 1, 1, 19, 0, 0, tzinfo=UTC)
    due_at = format_utc(tick_time - timedelta(minutes=10))
    task_ids: dict[int, int] = {}
    for acc_id in (account_a, account_b, account_c):
        items = (
            await client.get(f"{API}/downloads", params={"account_id": acc_id, "retry_pending": True})
        ).json()["items"]
        assert len(items) == 1
        task_ids[acc_id] = items[0]["id"]
        await app.state.jobs.update(DownloadTask, task_ids[acc_id], next_retry_at=due_at)

    adapter.pages = {None: page()}
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(lambda _req: httpx.Response(502))
    ) as cdn:
        with monkeypatch.context() as mp:
            mp.setattr(app.state.downloader, "client", cdn)
            await app.state.scheduler.tick(now=tick_time)
            jobs = (await client.get(f"{API}/jobs", params={"page_size": 50})).json()["items"]
            scheduled = [job for job in jobs if job["trigger"] == "scheduled"]

            # Account A completely skipped
            assert [job for job in scheduled if job["account_id"] == account_a] == []
            assert (await app.state.jobs.get(DownloadTask, task_ids[account_a])).next_retry_at == due_at

            # Account B and Account C both get list sync and auto download retry
            for active_acc in (account_b, account_c):
                scopes = {job["scope"] for job in scheduled if job["account_id"] == active_acc}
                assert scopes == {"all", "retry_downloads"}

            for job in scheduled:
                await finish(client, job["id"])


async def test_manual_operations_and_recovery_not_blocked_during_active_quiet_hours(
    vault, monkeypatch
):
    app, client, adapter, account_id, _ = vault

    # Put account actively inside quiet hours right now
    patched = await client.patch(
        f"{API}/accounts/{account_id}",
        json={
            "quiet_hours_enabled": True,
            "quiet_hours": [_live_quiet_window()],
            "quiet_hours_tz_offset_minutes": 0,
        },
    )
    assert patched.status_code == 200, patched.text
    assert patched.json()["quiet_hours_active"] is True
    assert patched.json()["quiet_hours_until"] is not None

    # 1. POST /jobs/trigger succeeds during active quiet hours
    work_like = album("701", images=1)
    adapter.pages = {None: page([replace(work_like, media_candidates=work_like.media_candidates[:1])])}
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(lambda _req: httpx.Response(502))
    ) as cdn:
        with monkeypatch.context() as mp:
            mp.setattr(app.state.downloader, "client", cdn)
            trigger_job = await finish(client, await trigger(client, account_id))
            assert trigger_job["status"] == "partial_succeeded"

    # 2. POST /works/ingest succeeds during active quiet hours
    work_ingest = album("702", images=1)
    adapter.detail["702"] = work_ingest
    ingest_resp = await client.post(
        f"{API}/works/ingest",
        json={"account_id": account_id, "input_text": "https://www.douyin.com/video/702"},
    )
    assert ingest_resp.status_code == 202, ingest_resp.text
    ingest_body = ingest_resp.json()
    assert ingest_body["status"] == "queued"
    assert ingest_body["job_id"] is not None
    ingest_job = await finish(client, ingest_body["job_id"])
    assert ingest_job["status"] == "succeeded"

    # 3. POST /downloads/retry-failed succeeds during active quiet hours
    retry_resp = await client.post(
        f"{API}/downloads/retry-failed",
        json={"account_id": account_id},
    )
    assert retry_resp.status_code == 202, retry_resp.text
    retry_job = await finish(client, retry_resp.json()["id"])
    assert retry_job["scope"] == "retry_downloads"
    assert retry_job["trigger"] == "manual"
    assert retry_job["status"] == "succeeded"

    # 4. POST /accounts/{id}/check-session succeeds during active quiet hours (clear 10s throttle)
    await app.state.jobs.update(
        Account, account_id, last_health_check_at=format_utc(datetime.now(UTC) - timedelta(minutes=5))
    )
    check_resp = await client.post(f"{API}/accounts/{account_id}/check-session")
    assert check_resp.status_code == 200, check_resp.text
    assert check_resp.json()["auth_status"] == "active"
    assert check_resp.json()["quiet_hours_active"] is True

    # 5. Pause & resume recovery also succeeds during active quiet hours
    pause_resp = await client.post(f"{API}/accounts/{account_id}/pause")
    assert pause_resp.status_code == 200, pause_resp.text
    assert pause_resp.json()["auth_status"] == "paused_manual"

    resume_resp = await client.post(f"{API}/accounts/{account_id}/resume")
    assert resume_resp.status_code == 200, resume_resp.text
    assert resume_resp.json()["auth_status"] == "active"
    assert resume_resp.json()["quiet_hours_active"] is True
