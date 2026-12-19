from datetime import UTC, datetime, timedelta

import pytest
from test_m3_sync import API, finish, media_files, page, trigger, vault  # noqa: F401

from app.collectors.errors import CollectorError, RateLimitedError
from app.collectors.pacer import CompositeRequestPacer, RequestPacer
from app.db.models import SystemEvent, parse_utc
from app.repositories.jobs_repo import compact_duplicate_unacknowledged_events


async def test_adaptive_pacer_escalates_on_throttle_and_decays_on_success():
    now = 0.0

    async def advance(delay: float) -> None:
        nonlocal now
        now += delay

    local = RequestPacer(2.0, 2.0, clock=lambda: now, sleeper=advance)
    shared = RequestPacer(1.0, 1.0, clock=lambda: now, sleeper=advance)
    pacer = CompositeRequestPacer(local, shared)

    async with pacer.request_slot():
        pass
    assert now == 0.0

    pacer.record_throttle(2.0)
    assert local.backoff_factor == pytest.approx(2.0)
    assert shared.backoff_factor == pytest.approx(1.25)

    async with pacer.request_slot():
        pass
    assert now == pytest.approx(4.0)

    for _ in range(8):
        pacer.record_success()
    assert local.backoff_factor == 1.0
    assert shared.backoff_factor == 1.0


async def test_argus_rejection_aborts_without_hammering_and_sets_progressive_cooldown(vault):  # noqa: F811
    app, client, adapter, account_id, _ = vault
    adapter.pages = {
        None: RateLimitedError("Douyin Argus gateway rejected", code="ARGUS_REJECTED", http_status=403)
    }

    before = datetime.now(UTC)
    first = await finish(client, await trigger(client, account_id))
    assert first["status"] == "failed"
    assert first["error_code"] == "UPSTREAM_RATE_LIMITED"
    # Argus 403 must NOT retry 3 times in a tight loop.
    assert adapter.page_calls == [None]

    account = (await client.get(f"{API}/accounts/{account_id}")).json()
    first_cooldown = parse_utc(account["cooldown_until"])
    assert first_cooldown >= before + timedelta(minutes=4, seconds=50)

    # Clear cooldown and trigger a second hit -> progressive escalation to >= 15 minutes.
    await app.state.jobs.update(type(await app.state.accounts.get(account_id)), account_id, cooldown_until=None)
    second_before = datetime.now(UTC)
    second = await finish(client, await trigger(client, account_id))
    assert second["status"] == "failed"
    account = (await client.get(f"{API}/accounts/{account_id}")).json()
    second_cooldown = parse_utc(account["cooldown_until"])
    assert second_cooldown >= second_before + timedelta(minutes=14, seconds=50)

    # Both failures fold into ONE unread system event with occurrence_count == 2 and diagnostic detail.
    events = (await client.get(f"{API}/events", params={"unacknowledged_only": True})).json()
    assert events["total"] == 1
    event = events["items"][0]
    assert event["code"] == "UPSTREAM_RATE_LIMITED"
    assert event["occurrence_count"] == 2
    assert event["detail"]["upstream_code"] == "ARGUS_REJECTED"
    assert event["detail"]["http_status"] == 403
    assert event["detail"]["cooldown_minutes"] >= 15

    stats = (await client.get(f"{API}/system/stats", params={"account_id": account_id})).json()
    assert stats["unacknowledged_events"] == 1


async def test_repeated_upstream_errors_fold_and_auto_resolve_on_sync_success(vault):  # noqa: F811
    app, client, adapter, account_id, _ = vault
    adapter.pages = {
        None: CollectorError(
            "Douyin returned an unexpected business status",
            code="UPSTREAM_STATUS_ERROR",
            http_status=200,
            upstream_status_code=2154,
        )
    }

    # Three consecutive failures fold into one event with occurrence_count == 3.
    for _ in range(3):
        job = await finish(client, await trigger(client, account_id))
        assert job["error_code"] == "UPSTREAM_ERROR"

    events = (await client.get(f"{API}/events", params={"unacknowledged_only": True})).json()
    assert events["total"] == 1
    folded = events["items"][0]
    assert folded["code"] == "UPSTREAM_ERROR"
    assert folded["occurrence_count"] == 3
    assert folded["detail"]["upstream_code"] == "UPSTREAM_STATUS_ERROR"
    assert folded["detail"]["upstream_status_code"] == 2154
    assert len(folded["detail"]["recent_job_ids"]) == 3

    # Once a sync succeeds, the transient upstream warning auto-resolves.
    adapter.pages = {None: page()}
    ok = await finish(client, await trigger(client, account_id))
    assert ok["status"] == "succeeded"

    unread = (await client.get(f"{API}/events", params={"unacknowledged_only": True})).json()
    assert unread["total"] == 0
    stats = (await client.get(f"{API}/system/stats", params={"account_id": account_id})).json()
    assert stats["unacknowledged_events"] == 0


async def test_startup_compaction_folds_legacy_duplicate_unread_events(vault):  # noqa: F811
    app, client, _, account_id, _ = vault
    async with app.state.db_manager.write_transaction() as session:
        for idx in range(25):
            session.add(
                SystemEvent(
                    account_id=account_id,
                    level="warning",
                    category="sync",
                    code="UPSTREAM_ERROR",
                    message="Douyin could not complete the request",
                    created_at=f"2026-12-19T00:{idx:02d}:00.000000Z",
                )
            )
    before = (await client.get(f"{API}/events", params={"unacknowledged_only": True})).json()
    assert before["total"] == 25

    compacted = await compact_duplicate_unacknowledged_events(app.state.db_manager)
    assert compacted == 24

    after = (await client.get(f"{API}/events", params={"unacknowledged_only": True})).json()
    assert after["total"] == 1
    assert after["items"][0]["occurrence_count"] == 25
    assert after["items"][0]["first_seen_at"] == "2026-12-19T00:00:00.000000Z"
    assert after["items"][0]["last_seen_at"] == "2026-12-19T00:24:00.000000Z"
