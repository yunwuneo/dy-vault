from dataclasses import replace

import pytest
from sqlalchemy import select
from test_m3_api import API, ORIGIN, client_for
from test_m3_sync import FixtureCollector, finish, page

from app.collectors.base import CollectedCreatorProfile, CollectedWork, PageResult
from app.collectors.errors import CollectorError, SessionExpiredError, VerificationRequiredError
from app.collectors.registry import CollectorRegistry
from app.config import Settings
from app.db.models import CreatorWork, ImportBatch, ImportItem, SyncCursor, Work, utc_now
from app.main import create_app
from app.storage.exporter import read_work_meta_json

CAPABILITIES = {"X-DyVault-Capabilities": "example, creators"}
PROFILE = "https://www.douyin.com/user/example-creator"
CREATORS = f"{API}/creators"


class CreatorCollector(FixtureCollector):
    def __init__(self):
        super().__init__()
        self.posts = {}
        self.post_calls = []
        self.following_calls = []
        self.profile_calls = []
        self.profile = CollectedCreatorProfile(
            "example-creator",
            nickname="Creator Example",
            aweme_count=3,
            avatar_urls=["https://cdn.douyinpic.com/avatar.webp"],
        )
        self.following_error = None

    async def fetch_user_profile(self, credentials, sec_uid):
        self.profile_calls.append(sec_uid)
        return replace(self.profile, sec_uid=sec_uid)

    async def fetch_user_posts_page(self, credentials, sec_uid, cursor=None, count=18):
        self.post_calls.append((sec_uid, cursor))
        result = self.posts.get(cursor, page())
        if isinstance(result, Exception):
            raise result
        return result

    async def fetch_user_following_page(self, credentials, cursor=None, count=20, *, source_type=4):
        self.following_calls.append((cursor, source_type))
        if self.following_error:
            raise self.following_error
        return PageResult(
            [self.profile],
            "fixture-cursor" if cursor is None else None,
            cursor is None,
            {"total": 2},
        )


@pytest.fixture
async def vault(tmp_path):
    adapter = CreatorCollector()
    registry = CollectorRegistry()
    registry.register("fixture", lambda **_: adapter)
    (tmp_path / "library").mkdir(exist_ok=True)
    app = create_app(
        Settings(
            data_dir=tmp_path / "data",
            library_dir=tmp_path / "library",
            scheduler_enabled=False,
        ),
        collectors=registry,
    )
    async with client_for(app) as client:
        result = await client.post(
            f"{API}/accounts", json={"label": "Fixture", "adapter_name": "fixture"}
        )
        account_id = result.json()["id"]
        imported = await client.put(
            f"{API}/accounts/{account_id}/credentials",
            json={
                "raw": "sessionid=fixture; ttwid=fixture",
            },
        )
        assert imported.json()["auth_status"] == "active"
        yield app, client, adapter, account_id


async def create(client, account_id, **fields):
    result = await client.post(CREATORS, headers=ORIGIN, json={"account_id": account_id, **fields})
    assert result.status_code == 201, result.text
    return result.json()["creator"]


async def test_following_cursor_and_resolution(vault):
    _, client, adapter, account = vault
    adapter.profile = replace(adapter.profile, avatar_urls=[
        "https://example.com/invalid-avatar.webp", "https://cdn.douyinpic.com/avatar.webp",
    ])
    path = f"{API}/accounts/{account}/following"
    local = await create(client, account, local_nickname="Ｃｒｅａｔｏｒ Example")
    first = await client.get(path)
    assert first.status_code == 200 and first.headers["Cache-Control"] == "no-store"
    (item,) = first.json()["items"]
    assert item["local_match_creator_id"] == local["id"]
    assert item["avatar_preview_url"] == "https://cdn.douyinpic.com/avatar.webp"
    token = first.json()["next_cursor"]
    assert token.startswith("v1:") and "fixture-cursor" not in token
    assert adapter.following_calls == [(None, 4)]
    assert (await client.get(path, params={"cursor": token, "source_type": 1})).json()["error"][
        "code"
    ] == "INVALID_CURSOR"
    assert len(adapter.following_calls) == 1
    assert (await client.get(path, params={"cursor": token})).json()["next_cursor"] is None
    assert adapter.following_calls[-1] == ("fixture-cursor", 4)

    body = {"account_id": account, "input_text": PROFILE, "bind_creator_id": local["id"]}
    assert (await client.post(f"{CREATORS}/resolve", json=body)).status_code == 403
    online = await create(client, account, input_text=PROFILE)
    preview = (await client.post(f"{CREATORS}/resolve", headers=ORIGIN, json=body)).json()
    assert preview["existing_creator"]["id"] == online["id"]
    assert preview["local_match_creator"]["id"] == local["id"]
    assert preview["source_works_count"] == preview["overlap_works_count"] == 0
    adapter.following_error = VerificationRequiredError("Manual verification required")
    assert (await client.get(path)).json()["error"]["code"] == "ACCOUNT_VERIFICATION_REQUIRED"
    assert (await client.get(f"{API}/accounts/{account}")).json()[
        "auth_status"
    ] == "verification_required"


async def test_following_cursor_rejects_replay_tampering_and_expiration(vault):
    app, client, adapter, account = vault
    path = f"{API}/accounts/{account}/following"
    token = (await client.get(path)).json()["next_cursor"]

    second = (await client.post(f"{API}/accounts", json={
        "label": "Second", "adapter_name": "fixture",
    })).json()["id"]
    await client.put(
        f"{API}/accounts/{second}/credentials",
        json={"raw": "sessionid=second; ttwid=second"},
    )
    replay = await client.get(f"{API}/accounts/{second}/following", params={"cursor": token})
    assert replay.status_code == 422 and replay.json()["error"]["code"] == "INVALID_CURSOR"

    altered = token[:-1] + ("A" if token[-1] != "A" else "B")
    tampered = await client.get(path, params={"cursor": altered})
    assert tampered.status_code == 422 and tampered.json()["error"]["code"] == "INVALID_CURSOR"

    aad = f"dy-vault:account:{account}:following_cursor:4:v1".encode()
    payload = app.state.accounts.cipher.decrypt_json_with_aad(aad, token)
    payload["exp"] = 1
    expired = app.state.accounts.cipher.encrypt_json_with_aad(aad, payload)
    response = await client.get(path, params={"cursor": expired})
    assert response.status_code == 422 and response.json()["error"]["code"] == "INVALID_CURSOR"
    assert adapter.following_calls == [(None, 4)]


async def test_following_session_expiration_pauses_the_account(vault):
    _, client, adapter, account = vault
    adapter.following_error = SessionExpiredError("Session expired")

    response = await client.get(f"{API}/accounts/{account}/following")

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "ACCOUNT_SESSION_EXPIRED"
    account_view = (await client.get(f"{API}/accounts/{account}")).json()
    assert account_view["auth_status"] == "session_expired"
    bound = await client.post(f"{CREATORS}/batch", headers=ORIGIN, json={
        "account_id": account, "sync_now": False,
        "items": [{"sec_uid": adapter.profile.sec_uid, "nickname": adapter.profile.nickname}],
    })
    assert bound.status_code == 200, bound.text
    assert bound.json()["created_count"] == 1 and bound.json()["job_id"] is None


async def test_resolve_checks_account_and_binding_before_expanding_links(vault, monkeypatch):
    _, client, adapter, account = vault

    async def unexpected_resolution(*_args, **_kwargs):
        pytest.fail("Ineligible requests must not expand a short link")

    monkeypatch.setattr("app.services.creator_service.resolve_douyin_creator_url", unexpected_resolution)
    data = {"input_text": "https://v.douyin.com/example/"}
    for overrides in ({"account_id": 9999}, {"account_id": account, "bind_creator_id": 9999}):
        response = await client.post(f"{CREATORS}/resolve", headers=ORIGIN, json={**data, **overrides})
        assert response.status_code == 404, response.text
    adapter.following_error = SessionExpiredError("Session expired")
    await client.get(f"{API}/accounts/{account}/following")
    blocked = await client.post(f"{CREATORS}/resolve", headers=ORIGIN, json={**data, "account_id": account})
    assert blocked.status_code == 409 and blocked.json()["error"]["code"] == "ACCOUNT_SESSION_EXPIRED"


async def test_creator_batch_sync_scope_and_enqueue_conflict(vault):
    app, client, adapter, account = vault
    first_profile = adapter.profile
    second_profile = replace(first_profile, sec_uid="second-creator", nickname="Second creator")
    third_profile = replace(first_profile, sec_uid="third-creator", nickname="Third creator")

    single = await client.post(
        f"{CREATORS}/batch",
        headers=ORIGIN,
        json={
            "account_id": account,
            "sync_now": True,
            "items": [{"sec_uid": first_profile.sec_uid, "nickname": first_profile.nickname}],
        },
    )
    assert single.status_code == 200, single.text
    assert single.json()["sync_enqueue_error"] is None
    single_job = await finish(client, single.json()["job_id"])
    assert single_job["scope"] == "single_creator"

    multiple = await client.post(
        f"{CREATORS}/batch",
        headers=ORIGIN,
        json={
            "account_id": account,
            "sync_now": True,
            "items": [
                {"sec_uid": second_profile.sec_uid, "nickname": second_profile.nickname},
                {"sec_uid": third_profile.sec_uid, "nickname": third_profile.nickname},
            ],
        },
    )
    assert multiple.status_code == 200, multiple.text
    assert multiple.json()["sync_enqueue_error"] is None
    multiple_job = await finish(client, multiple.json()["job_id"])
    assert multiple_job["scope"] == "creators"

    await app.state.jobs.create_sync_job(
        account, "creators", "incremental", "manual", status="queued",
    )
    conflicted = await client.post(
        f"{CREATORS}/batch",
        headers=ORIGIN,
        json={
            "account_id": account,
            "sync_now": True,
            "items": [{"sec_uid": "fourth-creator", "nickname": "Fourth creator"}],
        },
    )
    assert conflicted.status_code == 200, conflicted.text
    body = conflicted.json()
    assert body["sync_enqueue_error"] == "CONFLICT_JOB_RUNNING" and body["job_id"] is None
    assert body["created_count"] == 1
    assert body["items"][0]["sec_uid"] == "fourth-creator"


async def test_creator_jobs_and_capability_negotiation(vault):
    _, client, adapter, account = vault
    path = f"{API}/accounts/{account}"
    saved = await client.patch(path, json={"sync_creators_enabled": True})
    assert saved.json()["sync_creators_enabled"] is True
    assert "creators" not in saved.json()["sync_scopes"]
    response = await client.patch(path, json={"sync_scopes": ["like"]})
    assert response.json()["sync_creators_enabled"] is True
    response = await client.get(path, headers=CAPABILITIES)
    assert response.headers["Vary"] == "X-DyVault-Capabilities"
    assert response.json()["sync_scopes"] == ["like", "creators"]
    assert (await client.get(path, params={"include_extended_scopes": "true"})).json()[
        "sync_scopes"
    ] == ["like", "creators"]

    result = await client.post(
        f"{CREATORS}/batch",
        headers=ORIGIN,
        json={
            "account_id": account,
            "sync_now": True,
            "items": [{"sec_uid": adapter.profile.sec_uid, "nickname": adapter.profile.nickname}],
        },
    )
    assert result.status_code == 200, result.text
    payload = result.json()
    assert payload["created_count"] == 1 and payload["job_id"] and not payload["sync_enqueue_error"]
    job = await finish(client, payload["job_id"])
    assert job["status"] == "succeeded" and job["target_creator_nickname"] == "Creator Example"
    assert (await client.get(f"{API}/jobs")).json()["total"] == 0
    assert (await client.get(f"{API}/jobs", params={"scope": "single_creator"})).json()[
        "total"
    ] == 1
    assert (await client.get(f"{API}/jobs", headers=CAPABILITIES)).json()["items"][0]["id"] == job[
        "id"
    ]
    assert (await client.get(f"{API}/system/dashboard")).json()["recent_jobs"] == []
    capable_dashboard = await client.get(f"{API}/system/dashboard", headers=CAPABILITIES)
    assert capable_dashboard.json()["recent_jobs"][0]["target_creator_nickname"] == "Creator Example"
    extended = await client.get(
        f"{API}/system/dashboard", params={"include_creator_scopes": "true"}
    )
    assert extended.json()["recent_jobs"][0]["target_creator_nickname"] == "Creator Example"
    assert extended.json()["summary"]["total_creators"] == 1


async def test_merge_preserves_hybrid_links_and_repoints_import_preview(vault):
    app, client, _, account = vault
    source = await create(client, account, local_nickname="Local nickname", note="Local note")
    target = await create(client, account, input_text=PROFILE)
    works = app.state.works
    shared = await works.upsert_work("101", {"aweme_id": "101"})
    only_local = await works.upsert_work("102", {"aweme_id": "102"})
    for work in (shared, only_local):
        await works.upsert_creator_work(source["id"], work.id, has_remote=False)
    await works.upsert_creator_work(target["id"], shared.id, is_pinned=True)
    job = await app.state.jobs.create_sync_job(
        account,
        "single_creator",
        "deep",
        "manual",
        target_ref=str(target["id"]),
        status="succeeded",
    )
    await works.reconcile_deep_scan(job.id, completed=True, completed_creator_ids=[target["id"]])
    async with works.db.write_transaction() as session:
        batch = ImportBatch(
            mode="upload",
            status="preview_ready",
            target_mode="creator",
            target_account_id=account,
            creator_strategy="single_creator",
            default_creator_id=source["id"],
        )
        session.add(batch)
        await session.flush()
        session.add(
            ImportItem(
                batch_id=batch.id,
                group_key="test",
                detected_format="pure_media",
                match_status="new",
                creator_action="match_existing",
                creator_group_key=f"id:{source['id']}",
                target_creator_id=source["id"],
                creator_override_json='{"creator_id": %d}' % source["id"],
            )
        )
    conflict = await client.post(
        f"{CREATORS}/{source['id']}/bind", headers=ORIGIN, json={"input_text": PROFILE}
    )
    assert conflict.status_code == 409
    assert conflict.json()["error"]["details"]["overlap_works_count"] == 1

    response = await client.post(
        f"{CREATORS}/{source['id']}/merge",
        headers=ORIGIN,
        json={
            "target_creator_id": target["id"],
        },
    )
    assert response.status_code == 200, response.text
    value = response.json()
    assert (value["moved_works"], value["deduplicated_works"]) == (1, 1)
    assert value["creator"]["note"] == "Local note"
    assert value["creator"]["local_works"] == 2 and value["creator"]["remote_works"] == 1
    await app.state.creators._meta_queue.join()
    async with works.db.read_session() as session:
        source_view = (await client.get(f"{CREATORS}/{source['id']}")).json()
        assert (
            source_view["state"] == "merged"
            and source_view["merged_into_creator_id"] == target["id"]
        )
        assert (await session.get(ImportBatch, batch.id)).default_creator_id == target["id"]
        preview = await session.scalar(select(ImportItem))
        assert (
            preview.target_creator_id == target["id"]
            and preview.creator_override_json == '{"creator_id": %d}' % target["id"]
        )
        assert (await session.get(Work, only_local.id)).author_sec_uid == "example-creator"
    archive = works.layout.work_dir(shared.storage_rel_dir, aweme_id=shared.aweme_id)
    (relation,) = read_work_meta_json(archive)["relations"]
    assert relation["creator"]["has_local_source"] == relation["creator"]["has_remote_source"] == 1
    assert relation["state"] == "removed_from_source"
    result = await client.get(
        f"{API}/works",
        params={
            "creator_id": target["id"],
            "include_removed_relations": "false",
            "sort": "source_order",
        },
    )
    assert result.status_code == 200 and result.json()["total"] == 2
    detail = (await client.get(f"{API}/works/{shared.id}")).json()
    assert detail["creators"][0]["origin"] == "hybrid"
    assert detail["accounts"][0]["sources"] == ["creator"]


async def test_pinned_items_are_neutral_and_hybrid_items_remain_visible(vault):
    app, client, adapter, account = vault
    target = await create(client, account, input_text=PROFILE)
    creator_id = target["id"]
    await client.patch(f"{API}/settings", json={"incremental_stop_threshold": 1})
    pinned = CollectedWork(
        "101",
        "image_album",
        "active",
        False,
        {
            "aweme_id": "101",
            "images": [{}],
            "author": {"sec_uid": "example-creator"},
        },
        is_top=True,
    )
    new_item = CollectedWork(
        "102", "unknown", "active", False, {"aweme_id": "102"}, author_sec_uid="collaborator"
    )
    works = app.state.works
    stored = await works.upsert_work(**pinned.as_upsert_kwargs())
    async with works.db.write_transaction() as session:
        (await session.get(Work, stored.id)).archive_status = "metadata_only"
        await works.attach_local_creator_work(session, creator_id, stored.id, utc_now())
    await works.upsert_creator_work(creator_id, stored.id, is_pinned=True)
    await app.state.jobs.upsert_sync_cursor(account, f"creator:{creator_id}", backfill_completed=1)
    adapter.posts = {None: page([pinned], "second"), "second": page([pinned, new_item])}
    response = await client.post(f"{CREATORS}/{creator_id}/sync", headers=ORIGIN, json={})
    assert response.status_code == 202, response.text
    job = await finish(client, response.json()["id"])
    assert job["status"] == "succeeded", job
    assert job["works_seen"] == 2 and job["pages_fetched"] == 2
    adapter.posts = {None: page([new_item])}
    response = await client.post(
        f"{CREATORS}/{creator_id}/sync", headers=ORIGIN, json={"mode": "deep"}
    )
    job = await finish(client, response.json()["id"])
    assert job["status"] == "succeeded" and job["works_disappeared"] == 1, job
    async with works.db.read_session() as session:
        link = await session.scalar(select(CreatorWork).where(CreatorWork.work_id == stored.id))
        assert (link.state, link.is_pinned, link.has_local_source) == ("removed_from_source", 0, 1)
        assert (await session.get(Work, stored.id)).availability == "missing_from_source"


@pytest.mark.parametrize(("mode", "expected", "second_page"), [
    ("incremental", "ANOMALOUS_EMPTY_SYNC", False),
    ("incremental", "ANOMALOUS_EMPTY_SYNC", True),
    ("deep", "ANOMALOUS_EMPTY_DEEP_SYNC", False),
    ("deep", "ANOMALOUS_TRUNCATED_DEEP_SYNC", False),
    ("deep", "ANOMALOUS_TRUNCATED_DEEP_SYNC", True),
    ("incremental", "INCOMPLETE_POST_PAGE", True),
])
async def test_incomplete_creator_scans_preserve_nonobserved_links(vault, mode, expected, second_page):
    app, client, adapter, account = vault
    adapter.profile = replace(adapter.profile, aweme_count=35)
    target = await create(client, account, input_text=PROFILE)
    creator_id = target["id"]
    db = app.state.db_manager
    scope_key = f"creator:{creator_id}"
    await app.state.jobs.upsert_sync_cursor(account, scope_key, backfill_cursor="historical")
    async with db.write_transaction() as session:
        seed = []
        for i in range(300, 330):
            work = Work(aweme_id=str(i), storage_rel_dir=f"works/unknown/{i}")
            session.add(work)
            seed.append(work)
        await session.flush()
        session.add_all(CreatorWork(creator_id=creator_id, work_id=work.id, has_remote_source=1)
                        for work in seed)
    if expected in {"ANOMALOUS_TRUNCATED_DEEP_SYNC", "INCOMPLETE_POST_PAGE"}:
        items = [
            CollectedWork(str(i), "unknown", "active", False, {"aweme_id": str(i)})
            for i in range(300, 306)
        ]
        adapter.posts[None] = page(items, "second" if second_page else None)
        if second_page:
            adapter.posts["second"] = page(items)
    if expected == "ANOMALOUS_EMPTY_SYNC" and second_page:
        adapter.posts[None] = page([
            CollectedWork("300", "unknown", "active", False, {"aweme_id": "300"}, is_ignored=True),
        ], "second")
    if expected == "INCOMPLETE_POST_PAGE":
        adapter.posts["second"] = CollectorError("Incomplete upstream page", code=expected)
    response = await client.post(f"{CREATORS}/{creator_id}/sync", headers=ORIGIN, json={"mode": mode})
    job = await finish(client, response.json()["id"])
    assert job["error_code"] == expected
    assert job["status"] == ("failed" if expected == "INCOMPLETE_POST_PAGE" else "partial_succeeded")
    if expected == "ANOMALOUS_TRUNCATED_DEEP_SYNC" and second_page:
        assert job["pages_fetched"] == 2 and job["works_seen"] == 6
    async with db.read_session() as session:
        cursor = await session.scalar(select(SyncCursor).where(SyncCursor.scope_key == scope_key))
        assert cursor.backfill_cursor == "historical" and not cursor.backfill_completed
        assert set(await session.scalars(select(CreatorWork.state))) == {"present"}


@pytest.mark.parametrize("scope", ["creators", "single_creator"])
async def test_creator_deep_scan_settles_previously_removed_links(vault, scope):
    app, client, _, account = vault
    creator = await create(client, account, input_text=PROFILE)
    creator_id = creator["id"]
    works, jobs = app.state.works, app.state.jobs
    work = await works.upsert_work(
        "100", {"aweme_id": "100", "images": [{}], "author": {"sec_uid": creator["sec_uid"]}},
        work_type="image_album",
    )
    await works.upsert_creator_work(creator_id, work.id)
    previous = await jobs.create_sync_job(account, "creators", "deep", "manual", status="succeeded")
    await works.reconcile_deep_scan(
        previous.id, completed=True, completed_creator_ids=[creator_id], settle_availability=False,
    )
    assert (await works.get_work(work.id)).availability == "active"
    target_ref = str(creator_id) if scope == "single_creator" else None
    current = await jobs.create_sync_job(
        account, scope, "deep", "manual", status="succeeded", target_ref=target_ref,
    )
    assert await works.reconcile_deep_scan(
        current.id, completed=True, completed_creator_ids=[creator_id], write_missing_tombstones=True,
    ) == {work.id}
    assert (await works.get_work(work.id)).availability == "missing_from_source"
