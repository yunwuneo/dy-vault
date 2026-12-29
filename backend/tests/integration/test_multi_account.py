import asyncio
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select, text
from test_m3_api import API, ORIGIN, client_for
from test_m3_sync import album, finish, page, trigger
from test_m3_sync import media_files as media_files
from test_m3_sync import vault as vault

from app.collectors.base import SessionHealth
from app.config import Settings
from app.db.models import Account, ImportBatch, Work, WorkRelation, utc_now
from app.main import create_app


async def add_account(client, collector, label, **settings):
    response = await client.post(f"{API}/accounts", json={
        "label": label, "adapter_name": "fixture", "sync_enabled": False, **settings,
    })
    assert response.status_code == 201, response.text
    account_id = response.json()["id"]
    collector.health = SessionHealth(True, sec_uid=f"fixture-{account_id}", nickname=label)
    response = await client.put(
        f"{API}/accounts/{account_id}/credentials", json={"raw": f"sessionid=fixture-{account_id}"}
    )
    assert response.status_code == 200 and response.json()["auth_status"] == "active", response.text
    return account_id


async def test_archive_clears_credentials_and_blocks_mutations(vault):
    app, client, adapter, first, _ = vault
    second = await add_account(
        client, adapter, "Second", sync_scopes=["bookmark"], poll_interval_minutes=45,
        deep_sync_interval_days=12,
    )
    first_view = (await client.get(f"{API}/accounts/{first}")).json()
    path = f"{API}/accounts/{second}"
    second_view = (await client.get(path)).json()
    assert first_view["poll_interval_minutes"] == 120 and "like" in first_view["sync_scopes"]
    assert (second_view["sync_scopes"], second_view["poll_interval_minutes"], second_view["deep_sync_interval_days"]) == (
        ["bookmark"], 45, 12,
    )
    assert (await app.state.jobs.get(Account, second)).credentials_enc
    archived = await client.post(path + "/archive")
    assert archived.status_code == 200 and archived.json()["is_archived"]
    assert (await app.state.jobs.get(Account, second)).credentials_enc is None
    both = (await client.get(f"{API}/accounts", params={"include_archived": True})).json()
    assert [(row["id"], row["is_archived"]) for row in both] == [(first, False), (second, True)]
    duplicate = await client.post(f"{API}/accounts", json={"sec_uid": f"fixture-{second}"})
    assert duplicate.status_code == 409
    assert duplicate.json()["error"]["code"] == "CONFLICT_ACCOUNT_DUPLICATE"
    assert duplicate.json()["error"]["details"] == {"existing_account_id": second, "archived": True}
    for method, endpoint, body in (
        ("PUT", path + "/credentials", {"raw": "sessionid=replace"}),
        ("POST", path + "/pause", None),
        ("POST", f"{API}/works/ingest", {"account_id": second, "input_text": "https://www.douyin.com/note/100"}),
    ):
        refused = await client.request(method, endpoint, json=body)
        assert refused.status_code == 409 and refused.json()["error"]["code"] == "ACCOUNT_ARCHIVED"
    renamed = await client.patch(path, json={"label": "Renamed"})
    assert renamed.status_code == 200 and renamed.json()["label"] == "Renamed"
    restored = await client.post(path + "/unarchive")
    assert restored.status_code == 200
    assert restored.json()["auth_status"] == "unconfigured" and not restored.json()["sync_enabled"]


@pytest.mark.parametrize(
    "reference",
    [
        "work_relations", "work_interactions", "collections", "sync_cursors", "sync_jobs", "download_tasks",
        "notification_channels", "creators", "import_batches",
    ],
)
async def test_account_delete_checks_each_reference_independently(tmp_path, reference):
    (tmp_path / "library").mkdir(exist_ok=True)
    app = create_app(Settings(
        data_dir=tmp_path / "data", library_dir=tmp_path / "library", scheduler_enabled=False,
    ))
    async with client_for(app) as client:
        account = (await client.post(f"{API}/accounts", json={"label": "Fixture"})).json()["id"]
        if reference in ("work_relations", "work_interactions", "download_tasks"):
            work = await app.state.works.upsert_work(**album("100").as_upsert_kwargs())
        match reference:
            case "work_relations":
                await app.state.works.upsert_work_relation(account, work.id, "manual_url")
            case "work_interactions":
                await app.state.works.set_local_interaction(account, work.id, liked=True)
            case "collections":
                await app.state.works.upsert_collection(account, "folder", "Folder")
            case "sync_cursors":
                await app.state.jobs.upsert_sync_cursor(account, "like")
            case "sync_jobs":
                await app.state.jobs.create_sync_job(account, "like", "incremental", "manual", status="succeeded")
            case "download_tasks":
                asset = (await app.state.downloader._assets(work.id))[0]
                await app.state.jobs.create_download_task(work.id, asset.id, account_id=account, status="failed")
            case "notification_channels":
                created = await client.post(f"{API}/notification-channels", json={
                    "name": "Fixture", "account_id": account, "enabled": False, "channel_type": "webhook",
                    "config": {"url": "https://alerts.example.com/"},
                })
                assert created.status_code == 201, created.text
            case "creators":
                response = await client.post(f"{API}/creators", headers=ORIGIN, json={
                    "account_id": account, "local_nickname": "Fixture",
                })
                assert response.status_code == 201, response.text
            case "import_batches":
                async with app.state.db_manager.write_transaction() as session:
                    session.add(ImportBatch(
                        mode="upload", status="queued", target_mode="creator",
                        target_account_id=account, creator_strategy="auto_dir",
                    ))
                denied = await client.post(f"{API}/accounts/{account}/archive")
                assert denied.json()["error"]["code"] == "IMPORT_BATCH_ACTIVE"
        refused = await client.delete(f"{API}/accounts/{account}")
        assert refused.status_code == 409, refused.text
        error = refused.json()["error"]
        assert error["code"] == "ACCOUNT_HAS_DATA"
        assert error["details"]["references"] == {
            name: int(name == reference) for name in (
                "work_relations", "work_interactions", "collections", "sync_cursors", "sync_jobs", "download_tasks",
                "notification_channels", "creators", "import_batches",
            )
        }


async def test_delete_keeps_accountless_event_and_ack_all(vault):
    app, client, _, first, _ = vault
    temporary = (await client.post(f"{API}/accounts", json={"label": "Temporary"})).json()["id"]
    historical = await app.state.notifier.notify("warning", "auth", "HISTORY", "fixture", account_id=temporary)
    scoped = await app.state.notifier.notify("warning", "auth", "CURRENT", "fixture", account_id=first)
    assert (await client.delete(f"{API}/accounts/{temporary}")).status_code == 204
    account_events = await client.get(f"{API}/events", params={"account_id": first})
    assert [(row["id"], row["account_label"]) for row in account_events.json()["items"]] == [(scoped.id, "Fixture")]
    assert (await client.post(f"{API}/events/ack-all", json={"account_id": first})).json() == {"acknowledged_count": 1}
    remaining = (await client.get(f"{API}/events", params={"unacknowledged_only": True})).json()["items"]
    assert [(row["id"], row["account_id"]) for row in remaining] == [(historical.id, None)]
    assert (await client.post(f"{API}/events/ack-all")).json() == {"acknowledged_count": 1}
    assert (await client.get(f"{API}/events", params={"unacknowledged_only": True})).json()["items"] == []


async def test_scoped_collections_authors_work_sorting_jobs_and_stats(vault):
    app, client, adapter, first, _ = vault
    repo = app.state.works
    shared = await repo.upsert_work(**album("100").as_upsert_kwargs())
    other = await repo.upsert_work(**album("200").as_upsert_kwargs())
    params = {"source": "like", "sort": "source_order"}
    job = await app.state.jobs.create_sync_job(first, "like", "incremental", "manual", status="succeeded")
    for offset, work in enumerate((other, shared)):
        await repo.upsert_work_relation(first, work.id, "like", job_id=job.id, offset_in_scope=offset)
    await repo.upsert_work_relation(first, shared.id, "bookmark")
    single = await client.get(f"{API}/works", params=params)
    assert single.status_code == 200
    assert [row["id"] for row in single.json()["items"]] == [other.id, shared.id]

    second = await add_account(client, adapter, "Second")
    collection = await repo.upsert_collection(second, "folder", "Second folder")
    await repo.upsert_collection(first, "folder", "First folder")
    second_job = await app.state.jobs.create_sync_job(second, "collections", "incremental", "manual", status="succeeded")
    for offset, work in enumerate((shared, other)):
        await repo.upsert_collection_item(collection.id, work.id, job_id=second_job.id, offset_in_scope=offset)
    async with app.state.db_manager.write_transaction() as session:
        archived = await session.get(Work, shared.id)
        archived.archive_status = "archived"
        archived.total_size_bytes = 123
    assert (await client.get(f"{API}/works", params=params)).status_code == 422
    for filters, expected in (
        ({**params, "account_id": first}, [other.id, shared.id]),
        ({"sort": "source_order", "collection_id": collection.id}, [shared.id, other.id]),
    ):
        result = await client.get(f"{API}/works", params=filters)
        assert result.status_code == 200, result.text
        assert [row["id"] for row in result.json()["items"]] == expected
        assert next(row for row in result.json()["items"] if row["id"] == shared.id)["accounts"] == [
            {"id": first, "label": "Fixture", "nickname": "Fixture", "archived_at": None,
             "sources": ["like", "bookmark"], "has_present_relation": True},
            {"id": second, "label": "Second", "nickname": "Second", "archived_at": None,
             "sources": ["collection"], "has_present_relation": True},
        ]
    detail = (await client.get(f"{API}/works/{shared.id}")).json()
    membership, = detail["collections"]
    assert (membership["collection_id"], membership["account_id"], membership["account_label"]) == (
        collection.id, second, "Second",
    )
    owned = (await client.get(f"{API}/collections", params={"account_id": second})).json()
    assert [(row["id"], row["account_label"]) for row in owned] == [(collection.id, "Second")]
    author, = (await client.get(f"{API}/authors", params={"account_id": first})).json()["items"]
    assert author["archived_works"] == 1
    jobs = (await client.get(f"{API}/jobs", params={"account_id": second})).json()["items"]
    assert [(row["id"], row["account_label"]) for row in jobs] == [(second_job.id, "Second")]
    assert (await client.post(f"{API}/accounts/{second}/archive")).status_code == 200
    for scope in ({}, {"account_id": first}, {"account_id": second}):
        stats = await client.get(f"{API}/system/stats", params=scope)
        assert stats.status_code == 200 and stats.json()["total_works"] == 2
        assert stats.json()["total_size_bytes"] == 123
    assert (await client.get(f"{API}/system/stats", params={"account_id": 999})).status_code == 404


async def test_work_list_preserves_local_import_and_future_account_sources(vault):
    app, client, _, account_id, _ = vault
    work = await app.state.works.upsert_work(**album("100").as_upsert_kwargs())
    async with app.state.db_manager.write_transaction() as session:
        # Simulate stored account ownership from a different schema.
        await session.execute(text("PRAGMA ignore_check_constraints = ON"))
        try:
            session.add_all([
                WorkRelation(account_id=account_id, work_id=work.id, source_type=source)
                for source in ("future_source", "local_import", "manual_url", "like")
            ])
            await session.flush()
        finally:
            await session.execute(text("PRAGMA ignore_check_constraints = OFF"))

    response = await client.get(f"{API}/works", params={"account_id": account_id})
    assert response.status_code == 200, response.text
    (item,) = response.json()["items"]
    assert item["accounts"][0]["sources"] == ["like", "manual_url", "local_import", "future_source"]


async def test_same_work_ingest_keeps_job_and_observation_scoped(vault):
    app, client, adapter, first, _ = vault
    second = await add_account(client, adapter, "Second")
    adapter.detail_gate = asyncio.Event()
    adapter.detail["100"] = album("100")
    await client.patch(f"{API}/settings", json={"account_sync_stagger_sec": 0})
    try:
        jobs = {}
        for account in (first, second, first):
            result = await client.post(f"{API}/works/ingest", json={
                "account_id": account, "input_text": "https://www.douyin.com/note/100",
            })
            assert result.status_code == 202, result.text
            row = result.json()
            assert jobs.setdefault(account, row["job_id"]) == row["job_id"]
        assert jobs[first] != jobs[second]
        async with app.state.db_manager.read_session() as session:
            relations = await session.scalars(select(WorkRelation).where(WorkRelation.work_id == row["work_id"]))
            assert {rel.account_id: rel.last_seen_job_id for rel in relations} == jobs
    finally:
        adapter.detail_gate.set()
    for account, job in jobs.items():
        assert (await finish(client, job))["account_id"] == account


async def test_manual_retry_skips_archived_and_cooling_accounts(vault):
    app, client, adapter, first, _ = vault
    second = await add_account(client, adapter, "Second")
    third = await add_account(client, adapter, "Third")
    await client.patch(f"{API}/settings", json={"account_sync_stagger_sec": 0})
    work = await app.state.works.upsert_work(**album("100").as_upsert_kwargs())
    adapter.detail["100"] = album("100")
    for account in (first, second, third):
        await app.state.works.upsert_work_relation(account, work.id, "like")
    ambiguous = await client.post(f"{API}/downloads/retry-failed")
    assert ambiguous.status_code == 422
    assert (await client.post(f"{API}/accounts/{first}/archive")).status_code == 200
    await app.state.jobs.update(Account, second, cooldown_until=datetime.now(UTC) + timedelta(hours=1))
    retry = await client.post(f"{API}/works/{work.id}/retry")
    assert retry.status_code == 202 and retry.json()["account_id"] == third
    await finish(client, retry.json()["id"])
    assert (await client.post(f"{API}/accounts/{second}/archive")).status_code == 200
    only = await client.post(f"{API}/downloads/retry-failed")
    assert only.status_code == 202 and only.json()["account_id"] == third
    await finish(client, only.json()["id"])


async def test_fifo_gate_serializes_accounts_and_rejects_archive_while_busy(vault, monkeypatch):
    app, client, adapter, first, _ = vault
    second = await add_account(client, adapter, "Second")
    third = await add_account(client, adapter, "Third")
    await client.patch(f"{API}/settings", json={"max_concurrent_sync_accounts": 1, "account_sync_stagger_sec": 0})
    coordinator = app.state.coordinator
    original = coordinator._run
    order = []

    async def observe(job):
        assert coordinator._active_accounts == {job.account_id}
        order.append(job.account_id)
        await original(job)

    monkeypatch.setattr(coordinator, "_run", observe)
    adapter.pages = {None: page()}
    adapter.gate = asyncio.Event()
    running = await trigger(client, first)
    try:
        await asyncio.wait_for(adapter.page_started.wait(), 3)
        waiting = [await trigger(client, account) for account in (second, third)]
        waiting.append(await trigger(client, first, mode="single", scope="retry_downloads"))
        for account in (first, second):
            refused = await client.post(f"{API}/accounts/{account}/archive")
            assert refused.status_code == 409 and refused.json()["error"]["code"] == "CONFLICT_JOB_RUNNING"
        assert order == [first]
    finally:
        adapter.gate.set()
    for job in [running, *waiting]:
        assert (await finish(client, job))["status"] == "succeeded"
    assert order == [first, second, third, first]


@pytest.mark.parametrize("operation", ["archive", "unarchive", "delete"])
async def test_account_lifecycle_does_not_hold_global_lock_while_waiting_for_account(vault, operation, monkeypatch):
    app, client, adapter, first, _ = vault
    second = await add_account(client, adapter, "Second")
    if operation == "unarchive":
        assert (await client.post(f"{API}/accounts/{first}/archive")).status_code == 200
    waiting = asyncio.Event()
    accounts = app.state.accounts
    account_lock = accounts.lock(first)
    lock = accounts.lock

    def track_lock(account_id):
        if account_id == first:
            waiting.set()
        return lock(account_id)

    monkeypatch.setattr(accounts, "lock", track_lock)
    if operation == "delete":
        request = client.delete(f"{API}/accounts/{first}")
    else:
        request = client.post(f"{API}/accounts/{first}/{operation}")
    async with account_lock:
        mutation = asyncio.create_task(request)
        try:
            async with asyncio.timeout(3):
                await waiting.wait()
                other_job = await trigger(client, second, mode="single", scope="retry_downloads")
                assert (await finish(client, other_job))["status"] == "succeeded"
        except BaseException:
            mutation.cancel()
            await asyncio.gather(mutation, return_exceptions=True)
            raise
    assert (await mutation).status_code == (204 if operation == "delete" else 200)


@pytest.mark.parametrize("operation", ["cancel", "shutdown"])
async def test_long_stagger_wait_is_interruptible(vault, operation):
    app, client, adapter, first, _ = vault
    second = await add_account(client, adapter, "Second")
    await client.patch(f"{API}/settings", json={"account_sync_stagger_sec": 3600})
    adapter.pages = {None: page()}
    await finish(client, await trigger(client, first))
    waiting = await trigger(client, second)
    coordinator = app.state.coordinator
    worker = coordinator._workers[second]
    assert (await client.get(f"{API}/jobs/{waiting}")).json()["status"] == "queued"
    async with asyncio.timeout(2):
        if operation == "cancel":
            result = await client.post(f"{API}/jobs/{waiting}/cancel")
            assert result.status_code == 200
            assert (await finish(client, waiting))["status"] == "canceled"
            await worker
        else:
            await coordinator.close()
            assert worker.done()
    assert adapter.page_calls == [None]


async def test_deep_sync_respects_archived_accounts_present_relation(vault):
    app, client, adapter, first, _ = vault
    second = await add_account(client, adapter, "Second")
    adapter.pages = {None: page([album("100"), album("200")])}
    await finish(client, await trigger(client, first))
    work = next(row for row in (await client.get(f"{API}/works")).json()["items"] if row["aweme_id"] == "100")
    await app.state.works.upsert_work_relation(second, work["id"], "like")
    assert (await client.post(f"{API}/accounts/{second}/archive")).status_code == 200
    adapter.pages = {None: page([album("200")])}
    synced = await finish(client, await trigger(client, first, "deep"))
    assert synced["status"] == "succeeded"
    detail = (await client.get(f"{API}/works/{work['id']}")).json()
    assert detail["availability"] == "active"
    assert {rel["account_id"]: rel["state"] for rel in detail["relations"]} == {
        first: "removed_from_source", second: "present",
    }


async def test_retry_pending_filter_partitions_download_history(vault):
    app, client, _, first, _ = vault
    work = await app.state.works.upsert_work(**album("100").as_upsert_kwargs())
    asset = (await app.state.downloader._assets(work.id))[0]
    terminal = await app.state.jobs.create_download_task(work.id, asset.id, account_id=first, status="failed")
    scheduled = await app.state.jobs.create_download_task(
        work.id, asset.id, account_id=first, status="failed", next_retry_at=utc_now(),
        attempt_count=1, max_attempts=3, error_code="DOWNLOAD_TIMEOUT",
    )
    for flag, expected in ((None, [scheduled.id, terminal.id]), (True, [scheduled.id]), (False, [terminal.id])):
        filters = {"account_id": first}
        if flag is not None:
            filters["retry_pending"] = flag
        results = (await client.get(f"{API}/downloads", params=filters)).json()["items"]
        assert [row["id"] for row in results] == expected
    detail = (await client.get(f"{API}/works/{work.id}")).json()
    retry = next(row for row in detail["media_assets"] if row["id"] == asset.id)
    assert {key: retry[key] for key in (
        "error_code", "attempt_count", "max_attempts", "next_retry_at", "retry_state", "retry_scheduled",
    )} == {
        "error_code": "DOWNLOAD_TIMEOUT", "attempt_count": 1, "max_attempts": 3,
        "next_retry_at": scheduled.next_retry_at, "retry_state": "scheduled", "retry_scheduled": True,
    }
