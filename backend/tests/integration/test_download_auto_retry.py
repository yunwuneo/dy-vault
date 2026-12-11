import asyncio
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from test_m3_sync import API, album, finish, page, stub, trigger
from test_m3_sync import media_files as media_files
from test_m3_sync import vault as vault

from app.collectors.errors import CollectorError, SessionExpiredError, VerificationRequiredError
from app.db.models import Account, DownloadTask, MediaAsset, Work, utc_now
from app.services.downloader import DiskSpaceLowError


def one_slide(aweme_id, **options):
    work = album(aweme_id, **options)
    return replace(work, media_candidates=work.media_candidates[:1])


async def settings(client, **values):
    response = await client.patch(f"{API}/settings", json=values)
    assert response.status_code == 200, response.text


async def history(client, resource, **filters):
    response = await client.get(f"{API}/{resource}", params=filters)
    assert response.status_code == 200, response.text
    return response.json()["items"]


@pytest.mark.parametrize(
    ("fault", "code"),
    [
        ("502", "DOWNLOAD_UPSTREAM_5XX"),
        ("429", "DOWNLOAD_RATE_LIMITED"),
        ("timeout", "DOWNLOAD_TIMEOUT"),
        ("truncated", "DOWNLOAD_INCOMPLETE"),
    ],
)
async def test_transient_failures_schedule_with_retry_after(vault, monkeypatch, media_files, fault, code):
    app, client, adapter, account_id, _ = vault
    adapter.pages = {None: page([one_slide("100")])}
    await settings(client, download_retry_base_delay_sec=10, download_retry_max_delay_sec=120)
    image = media_files[0].read_bytes()

    def serve(request):
        assert request.url.path == "/ok/1"
        if fault == "timeout":
            raise httpx.ReadTimeout("fixture")
        if fault == "truncated":
            return httpx.Response(
                200, content=image, headers={"Content-Type": "image/png", "Content-Length": str(len(image) + 10)}
            )
        return httpx.Response(int(fault), headers={"Retry-After": "90"} if fault == "429" else {})

    async with httpx.AsyncClient(transport=httpx.MockTransport(serve)) as cdn:
        monkeypatch.setattr(app.state.downloader, "client", cdn)
        job = await finish(client, await trigger(client, account_id))
    assert job["status"] == "partial_succeeded", job
    download, = await history(client, "downloads", retry_pending=True)
    assert (download["status"], download["retry_state"], download["error_code"]) == ("failed", "scheduled", code)
    due = datetime.fromisoformat(download["next_retry_at"])
    finished = datetime.fromisoformat(download["finished_at"])
    expected_window = (90, 91) if fault == "429" else (7.5, 13.5)
    assert expected_window[0] <= (due - finished).total_seconds() <= expected_window[1]
    assert await history(client, "events", category="download") == []


async def test_tick_is_idempotent_consumes_only_due_asset_and_notifies_once(vault, monkeypatch):
    app, client, adapter, account_id, _ = vault
    await client.patch(f"{API}/accounts/{account_id}", json={"sync_enabled": False})
    await settings(client, download_max_attempts=2)
    work = album("100", images=2)
    adapter.pages = {None: page([replace(work, media_candidates=work.media_candidates[:2])])}
    attempted = []
    retried = asyncio.Event()
    release = asyncio.Event()

    async def serve(request):
        attempted.append(request.url.path)
        if len(attempted) == 3:
            retried.set()
            async with asyncio.timeout(5):
                await release.wait()
        return httpx.Response(502)

    async with httpx.AsyncClient(transport=httpx.MockTransport(serve)) as cdn:
        monkeypatch.setattr(app.state.downloader, "client", cdn)
        initial = await finish(client, await trigger(client, account_id))
        due, later = sorted(await history(client, "downloads", retry_pending=True), key=lambda row: row["asset_sort_order"])
        await app.state.jobs.update(DownloadTask, due["id"], next_retry_at=utc_now())
        await app.state.scheduler.tick()
        try:
            await asyncio.wait_for(retried.wait(), 3)
            await app.state.scheduler.tick()
            scheduled, = await history(client, "jobs", scope="retry_downloads")
            assert scheduled["status"] == "running"
            assert (scheduled["trigger"], scheduled["account_id"]) == ("scheduled", account_id)
        finally:
            release.set()
        completed = await finish(client, scheduled["id"])
        assert completed["assets_failed"] == 1
    assert sorted(attempted[:2]) == ["/ok/1", "/ok/2"] and attempted[2:] == ["/ok/1"]
    exhausted, = await history(client, "downloads", job_id=scheduled["id"])
    assert exhausted["asset_id"] == due["asset_id"] and exhausted["job_id"] != initial["id"]
    assert (exhausted["attempt_count"], exhausted["retry_state"], exhausted["next_retry_at"]) == (2, "exhausted", None)
    assert (await app.state.jobs.get(DownloadTask, due["id"])).next_retry_at is None
    pending, = await history(client, "downloads", retry_pending=True)
    assert pending["id"] == later["id"] and pending["next_retry_at"] == later["next_retry_at"]
    await app.state.scheduler.tick()
    assert len(await history(client, "jobs", scope="retry_downloads")) == 1
    event, = await history(client, "events", category="download")
    assert event["code"] == "DOWNLOAD_UPSTREAM_5XX" and event["detail"]["asset_id"] == due["asset_id"]


@pytest.mark.parametrize(
    ("fault", "code"),
    [
        ("404", "DOWNLOAD_HTTP_4XX"),
        ("blocked", "SSRF_BLOCKED"),
        ("large", "DOWNLOAD_TOO_LARGE"),
        ("wrong-magic", "DOWNLOAD_INVALID_MEDIA"),
    ],
)
async def test_permanent_download_failures_do_not_schedule(vault, monkeypatch, fault, code):
    app, client, adapter, account_id, _ = vault
    adapter.pages = {None: page([one_slide("100", folder="ok" if fault == "404" else fault)])}
    if fault == "404":
        async with httpx.AsyncClient(transport=httpx.MockTransport(lambda _: httpx.Response(404))) as cdn:
            monkeypatch.setattr(app.state.downloader, "client", cdn)
            await finish(client, await trigger(client, account_id))
    else:
        await finish(client, await trigger(client, account_id))
    failure, = await history(client, "downloads", status="failed")
    assert failure["error_code"] == code
    assert failure["retry_state"] == "non_retryable" and failure["next_retry_at"] is None


async def seed_retry(app, account_id, collected, *, due_at=None):
    work = await app.state.works.upsert_work(**collected.as_upsert_kwargs())
    asset = next(row for row in await app.state.downloader._assets(work.id) if row.role == "image_slide")
    await app.state.works.set_asset_status(asset.id, "failed")
    task = await app.state.jobs.create_download_task(
        work.id, asset.id, account_id=account_id, status="failed",
        next_retry_at=due_at or utc_now(), error_code="DOWNLOAD_TIMEOUT", attempt_count=1,
    )
    await app.state.works.upsert_work_relation(account_id, work.id, "like")
    return work, task


@pytest.mark.parametrize("blocked_by", ["disk", "paused", "expired", "disabled"])
async def test_scheduler_skips_unavailable_retries(vault, monkeypatch, blocked_by):
    app, client, _, account_id, calls = vault
    await client.patch(f"{API}/accounts/{account_id}", json={"sync_enabled": False})
    _, task = await seed_retry(app, account_id, one_slide("100"))

    async def low_disk(_layout):
        raise DiskSpaceLowError

    if blocked_by == "disk":
        monkeypatch.setattr(app.state.downloader, "_check_space", low_disk)
    elif blocked_by == "disabled":
        await settings(client, download_auto_retry_enabled=False)
    elif blocked_by == "paused":
        assert (await client.post(f"{API}/accounts/{account_id}/pause")).status_code == 200
    else:
        await app.state.jobs.update(Account, account_id, auth_status="session_expired")
    await app.state.scheduler.tick()
    assert await history(client, "jobs") == []
    download, = await history(client, "downloads")
    assert download["id"] == task.id and download["next_retry_at"] == task.next_retry_at
    assert download["retry_state"] == ("paused_account" if blocked_by in {"paused", "expired"} else "scheduled")
    assert calls == []


async def test_disabled_auto_retry_does_not_create_new_schedule(vault, monkeypatch):
    app, client, adapter, account_id, _ = vault
    await settings(client, download_auto_retry_enabled=False)
    adapter.pages = {None: page([one_slide("100")])}
    async with httpx.AsyncClient(transport=httpx.MockTransport(lambda _: httpx.Response(502))) as cdn:
        monkeypatch.setattr(app.state.downloader, "client", cdn)
        await finish(client, await trigger(client, account_id))
    failure, = await history(client, "downloads", status="failed")
    assert failure["error_code"] == "DOWNLOAD_UPSTREAM_5XX" and failure["next_retry_at"] is None


async def test_scheduled_retry_downloads_refreshed_candidate_instead_of_expired_url(vault):
    app, client, adapter, account_id, calls = vault
    await client.patch(f"{API}/accounts/{account_id}", json={"sync_enabled": False})
    adapter.pages = {None: page([one_slide("100", folder="expired")])}
    adapter.detail["100"] = CollectorError("Fixture refresh failure")
    initial = await finish(client, await trigger(client, account_id))
    assert initial["status"] == "partial_succeeded"
    expired, = await history(client, "downloads", retry_pending=True)
    assert expired["status"] == "url_expired"
    assert adapter.detail_calls == ["100"]

    adapter.detail["100"] = one_slide("100")
    app.state.downloader._last_refresh_at.clear()
    await app.state.jobs.update(DownloadTask, expired["id"], next_retry_at=utc_now())
    await app.state.scheduler.tick()
    scheduled, = await history(client, "jobs", scope="retry_downloads")
    assert (await finish(client, scheduled["id"]))["status"] == "succeeded"
    downloaded, = await history(client, "downloads", job_id=scheduled["id"], status="succeeded")
    assert downloaded["asset_id"] == expired["asset_id"] and downloaded["attempt_count"] == 2
    assert adapter.detail_calls == ["100", "100"]
    assert [path for path, _ in calls] == ["/expired/1", "/ok/1"]
    assert await history(client, "downloads", retry_pending=True) == []


@pytest.mark.parametrize(
    ("error", "status"),
    [(VerificationRequiredError("fixture"), "paused_verification"), (SessionExpiredError("fixture"), "paused_auth")],
)
async def test_inline_refresh_auth_failure_clears_job_retry_times(vault, monkeypatch, error, status):
    app, client, adapter, account_id, _ = vault
    collected = album("100", images=2)
    adapter.pages = {None: page([replace(collected, media_candidates=collected.media_candidates[:2])], "next")}
    adapter.detail["100"] = error

    def serve(request):
        return httpx.Response(403 if request.url.path == "/ok/1" else 502)

    async with httpx.AsyncClient(transport=httpx.MockTransport(serve)) as cdn:
        monkeypatch.setattr(app.state.downloader, "client", cdn)
        job = await finish(client, await trigger(client, account_id))
    assert job["status"] == status
    assert adapter.page_calls == [None] and adapter.detail_calls == ["100"]
    failures = await history(client, "downloads", job_id=job["id"], status=["failed", "url_expired"])
    assert {row["error_code"] for row in failures} == {"DOWNLOAD_URL_EXPIRED", "DOWNLOAD_UPSTREAM_5XX"}
    assert all(row["next_retry_at"] is None for row in failures)


async def test_scheduled_retry_batch_limits_distinct_works_to_twenty(vault, monkeypatch):
    app, client, _, account_id, _ = vault
    await client.patch(f"{API}/accounts/{account_id}", json={"sync_enabled": False})
    tasks = []
    for index in range(21):
        _, task = await seed_retry(app, account_id, one_slide(str(100 + index)))
        tasks.append(task)
    async with httpx.AsyncClient(transport=httpx.MockTransport(lambda _: httpx.Response(404))) as cdn:
        monkeypatch.setattr(app.state.downloader, "client", cdn)
        await app.state.scheduler.tick()
        job, = await history(client, "jobs", scope="retry_downloads")
        done = await finish(client, job["id"])
    assert done["assets_failed"] == 20
    pending, = await history(client, "downloads", retry_pending=True)
    assert pending["id"] == tasks[-1].id


@pytest.mark.parametrize("action", ["retry-work", "retry-failed", "sync", "tombstone", "archive"])
async def test_reprocessing_or_archival_clears_old_retry(vault, action):
    app, client, adapter, account_id, _ = vault
    collected = album("100")
    work, task = await seed_retry(app, account_id, collected, due_at=datetime.now(UTC) + timedelta(hours=1))
    adapter.pages = {None: page([collected])}
    if action == "tombstone":
        await app.state.works.upsert_work(**stub("100").as_upsert_kwargs())
    elif action == "archive":
        assert (await client.post(f"{API}/accounts/{account_id}/archive")).status_code == 200
    else:
        if action == "sync":
            job_id = await trigger(client, account_id)
        else:
            endpoint = f"works/{work.id}/retry" if action == "retry-work" else "downloads/retry-failed"
            accepted = await client.post(f"{API}/{endpoint}")
            assert accepted.status_code == 202, accepted.text
            job_id = accepted.json()["id"]
        assert (await finish(client, job_id))["status"] == "succeeded"
        downloads = await history(client, "downloads", job_id=job_id)
        replacement = next(row for row in downloads if row["asset_id"] == task.asset_id)
        assert replacement["status"] == "succeeded"
        if action != "sync":
            assert replacement["attempt_count"] == 1
    assert (await app.state.jobs.get(DownloadTask, task.id)).next_retry_at is None
    assert await history(client, "downloads", retry_pending=True) == []


async def test_empty_candidates_refresh_even_after_metadata_was_updated(vault):
    app, client, adapter, account_id, calls = vault
    await client.patch(f"{API}/accounts/{account_id}", json={"sync_enabled": False})
    collected = one_slide("100")
    work, task = await seed_retry(app, account_id, collected)
    task = await app.state.jobs.update(
        DownloadTask, task.id, error_code="DOWNLOAD_NO_CANDIDATE_URL", finished_at=utc_now(),
    )
    await app.state.works.set_asset_status(task.asset_id, "pending")
    async with app.state.db_manager.write_transaction() as session:
        (await session.get(MediaAsset, task.asset_id)).candidate_urls_json = "[]"
    await app.state.downloader._schedule_failures([task])
    failure, = await history(client, "downloads", retry_pending=True)
    asset = next(asset for asset in await app.state.downloader._assets(work.id) if asset.id == task.asset_id)
    assert asset.status == "failed" and asset.candidate_urls_json == "[]"
    assert asset.updated_at <= failure["finished_at"] == failure["updated_at"]

    asset = await app.state.works.set_asset_status(task.asset_id, "pending")
    assert asset.status == "pending" and asset.updated_at > failure["finished_at"]
    adapter.detail["100"] = collected
    await app.state.jobs.update(DownloadTask, failure["id"], next_retry_at=utc_now())
    await app.state.scheduler.tick()
    retry, = await history(client, "jobs", scope="retry_downloads")
    assert (await finish(client, retry["id"]))["assets_downloaded"] == 1
    assert adapter.detail_calls == ["100"]
    assert [path for path, _ in calls] == ["/ok/1"]


@pytest.mark.parametrize("automatic", [True, False])
async def test_retry_pending_asset_survives_interrupted_page_persistence(vault, automatic):
    app, client, _, account_id, calls = vault
    await client.patch(f"{API}/accounts/{account_id}", json={"sync_enabled": False})
    collected = one_slide("100")
    work, task = await seed_retry(app, account_id, collected)
    await app.state.works.upsert_work(**collected.as_upsert_kwargs())
    asset = next(asset for asset in await app.state.downloader._assets(work.id) if asset.id == task.asset_id)
    assert asset.status == "pending"
    later = await app.state.jobs.create_download_task(
        work.id, asset.id, account_id=account_id, status="canceled",
    )
    pending, = await history(client, "downloads", retry_pending=True)
    other, = await history(client, "downloads", retry_pending=False)
    assert pending["id"] == task.id and pending["retry_scheduled"] and other["id"] == later.id
    stats = (await client.get(f"{API}/system/stats", params={"account_id": account_id})).json()
    assert stats["pending_retry_downloads"] == 1
    detail = (await client.get(f"{API}/works/{work.id}")).json()
    media = next(row for row in detail["media_assets"] if row["id"] == asset.id)
    assert media["next_retry_at"] == pending["next_retry_at"] and media["retry_scheduled"]
    if automatic:
        await app.state.scheduler.tick()
        retry, = await history(client, "jobs", scope="retry_downloads")
    else:
        response = await client.post(f"{API}/downloads/retry-failed")
        assert response.status_code == 202
        retry = response.json()
    assert (await finish(client, retry["id"]))["assets_downloaded"] == 1
    assert [path for path, _ in calls] == ["/ok/1"]
    assert not await history(client, "downloads", retry_pending=True)


@pytest.mark.parametrize("excluded", ["queued", "running", "local"])
async def test_pending_schedule_is_ignored_when_asset_is_already_claimed_or_local(vault, excluded):
    app, client, _, account_id, calls = vault
    await client.patch(f"{API}/accounts/{account_id}", json={"sync_enabled": False})
    work, task = await seed_retry(app, account_id, one_slide("100"))
    await app.state.works.set_asset_status(task.asset_id, "pending")
    if excluded == "local":
        async with app.state.db_manager.write_transaction() as session:
            (await session.get(Work, work.id)).aweme_id = "local_0123456789abcdef"
    else:
        await app.state.jobs.create_download_task(
            work.id, task.asset_id, account_id=account_id, status=excluded,
        )
    await app.state.scheduler.tick()
    assert not await history(client, "jobs") and not calls
    assert not await history(client, "downloads", retry_pending=True)
    history_rows = await history(client, "downloads", retry_pending=False)
    assert not next(row for row in history_rows if row["id"] == task.id)["retry_scheduled"]
    assert (await client.get(f"{API}/system/stats")).json()["pending_retry_downloads"] == 0


@pytest.mark.parametrize("cooling", [True, False])
async def test_transient_retry_with_newly_expired_url_can_refresh_inline(vault, cooling):
    app, client, adapter, account_id, calls = vault
    await client.patch(f"{API}/accounts/{account_id}", json={"sync_enabled": False})
    _, task = await seed_retry(app, account_id, one_slide("100", folder="gone"))
    adapter.detail["100"] = one_slide("100")
    if cooling:
        app.state.downloader._last_refresh_at["100"] = asyncio.get_running_loop().time()
    await app.state.scheduler.tick()
    job, = await history(client, "jobs", scope="retry_downloads")
    completed = await finish(client, job["id"])
    if cooling:
        pending, = await history(client, "downloads", retry_pending=True)
        assert pending["attempt_count"] == 2 and pending["error_code"] == "DOWNLOAD_URL_EXPIRED"
        assert datetime.fromisoformat(pending["next_retry_at"]) >= datetime.now(UTC) + timedelta(seconds=55)
        assert not adapter.detail_calls and completed["assets_failed"] == 1
    else:
        assert completed["assets_downloaded"] == 1 and completed["assets_failed"] == 0
        assert adapter.detail_calls == ["100"]
        assert not await history(client, "downloads", retry_pending=True)
    assert [path for path, _ in calls] == (["/gone/1"] if cooling else ["/gone/1", "/ok/1"])
    assert (await app.state.jobs.get(DownloadTask, task.id)).next_retry_at is None


async def test_refresh_budget_defers_remaining_assets_without_charging_attempts(vault):
    app, client, adapter, account_id, calls = vault
    await client.patch(f"{API}/accounts/{account_id}", json={"sync_enabled": False})
    tasks = []
    for index in range(8):
        aweme_id = str(100 + index)
        _, task = await seed_retry(app, account_id, one_slide(aweme_id, folder="expired" if index < 7 else "ok"))
        if index < 6:
            await app.state.jobs.update(
                DownloadTask, task.id, status="url_expired", error_code="DOWNLOAD_URL_EXPIRED",
            )
            task = await app.state.jobs.update(DownloadTask, task.id, finished_at=utc_now())
        tasks.append(task)
        adapter.detail[aweme_id] = CollectorError("Fixture refresh failure")
    subscription = app.state.event_bus.subscribe()
    try:
        await app.state.scheduler.tick()
        job, = await history(client, "jobs", scope="retry_downloads")
        completed = await finish(client, job["id"])
        events = [subscription.queue.get_nowait() for _ in range(subscription.queue.qsize())]
    finally:
        app.state.event_bus.unsubscribe(subscription)
    assert completed["assets_failed"] == 5 and completed["assets_downloaded"] == 1
    assert adapter.detail_calls == [str(index) for index in range(100, 105)]
    assert [path for path, _ in calls] == ["/expired/1", "/ok/1"]
    deferred = {event.data["asset_id"]: event.data for event in events if event.name == "download.updated"
                and event.data["next_retry_at"] and event.data["attempt_count"] == 1}
    assert set(deferred) == {task.asset_id for task in tasks[5:7]}
    pending = {row["asset_id"]: row for row in await history(client, "downloads", retry_pending=True)}
    for task in tasks[5:7]:
        row = pending[task.asset_id]
        assert row["attempt_count"] == 1 and row["updated_at"] > task.updated_at
        assert row["next_retry_at"] == deferred[task.asset_id]["next_retry_at"]
        assert datetime.fromisoformat(row["next_retry_at"]) >= datetime.now(UTC) + timedelta(seconds=55)
    assert pending[tasks[5].asset_id]["id"] == tasks[5].id


async def test_shutdown_between_download_passes_schedules_expired_assets(vault, monkeypatch):
    app, client, adapter, account_id, _ = vault
    adapter.pages = {None: page([one_slide("100", folder="expired")])}
    downloader = app.state.downloader
    finish_download = downloader._finish

    async def interrupt_after_expiry(*args, **kwargs):
        row = await finish_download(*args, **kwargs)
        if row.status == "url_expired":
            app.state.coordinator._stopping = True
            app.state.coordinator._cancel[row.job_id].set()
        return row

    monkeypatch.setattr(downloader, "_finish", interrupt_after_expiry)
    job = await finish(client, await trigger(client, account_id))
    assert job["error_code"] == "STARTUP_RECOVERY" and not adapter.detail_calls
    pending, = await history(client, "downloads", retry_pending=True)
    assert pending["status"] == "url_expired" and pending["next_retry_at"]
