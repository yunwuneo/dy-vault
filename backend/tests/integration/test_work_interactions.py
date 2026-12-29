"""Integration tests for like/bookmark metadata and bidirectional Douyin sync."""

from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
from alembic.config import Config
from sqlalchemy import text
from sqlalchemy.engine import URL

from alembic import command
from app.collectors.base import (
    CollectedCreatorProfile,
    CollectedWork,
    MediaCandidate,
    PageResult,
    SessionHealth,
)
from app.collectors.errors import (
    ContentUnavailableError,
    RateLimitedError,
    SessionExpiredError,
    VerificationRequiredError,
)
from app.collectors.registry import CollectorRegistry
from app.config import Settings
from app.db.models import Creator, Work, utc_now
from app.main import create_app

API = "/api/v1"


def _active_work(
    aweme_id: str,
    *,
    user_digged: bool | None = False,
    user_collected: bool | None = False,
    digg_count: int = 10,
    collect_count: int = 3,
    work_type: str = "video",
) -> CollectedWork:
    raw = {
        "aweme_id": aweme_id,
        "aweme_type": 68 if work_type != "video" else 0,
        "desc": f"Work {aweme_id}",
        "author": {"sec_uid": "creator-sec-1", "nickname": "Creator One"},
        "statistics": {
            "digg_count": digg_count,
            "comment_count": 1,
            "collect_count": collect_count,
            "share_count": 2,
        },
        "video": {
            "play_addr": {"url_list": ["https://cdn.example.com/v.mp4"]},
            "origin_cover": {"url_list": ["https://cdn.example.com/c.jpg"]},
        },
    }
    if user_digged is not None:
        raw["user_digged"] = int(user_digged)
    if user_collected is not None:
        raw["collect_stat"] = int(user_collected)
    return CollectedWork(
        aweme_id=aweme_id,
        work_type=work_type,
        availability="active",
        is_stub=False,
        raw_payload=raw,
        desc_text=f"Work {aweme_id}",
        author_sec_uid="creator-sec-1",
        author_nickname="Creator One",
        digg_count=digg_count,
        collect_count=collect_count,
        media_candidates=[
            MediaCandidate("video_primary", 0, ["https://cdn.example.com/v.mp4"], {}),
            MediaCandidate("cover_origin", 0, ["https://cdn.example.com/c.jpg"], {}),
        ],
        user_digged=user_digged,
        user_collected=user_collected,
        aweme_type=68 if work_type != "video" else 0,
    )


class InteractionFakeCollector:
    name = "fake_interaction"

    def __init__(self) -> None:
        self.health = SessionHealth(True, sec_uid="acct-sec-1", uid="1001", nickname="主号")
        self.details: dict[str, CollectedWork | Exception] = {}
        self.likes_pages: dict[str | None, PageResult[CollectedWork]] = {}
        self.bookmarks_pages: dict[str | None, PageResult[CollectedWork]] = {}
        self.posts_pages: dict[tuple[str, str | None], PageResult[CollectedWork]] = {}
        self.profiles: dict[str, CollectedCreatorProfile] = {}
        self.detail_calls: list[tuple[str | None, str]] = []
        self.like_calls: list[tuple[str | None, str, bool]] = []
        self.bookmark_calls: list[tuple[str | None, str, bool, int]] = []
        self.like_error: Exception | None = None
        self.bookmark_error: Exception | None = None

    async def check_session(self, credentials):
        if credentials.sec_uid:
            return SessionHealth(
                True,
                sec_uid=credentials.sec_uid,
                uid=credentials.uid or "1001",
                nickname=f"Nick-{credentials.sec_uid}",
            )
        return self.health

    async def fetch_likes_page(self, credentials, cursor=None, count=18):
        return self.likes_pages.get(cursor, PageResult([], None, False, {}))

    async def fetch_bookmarks_page(self, credentials, cursor=None, count=18):
        return self.bookmarks_pages.get(cursor, PageResult([], None, False, {}))

    async def fetch_collections_page(self, credentials, cursor=None, count=20):
        return PageResult([], None, False, {})

    async def fetch_collection_items_page(self, credentials, collection_remote_id, cursor=None, count=18):
        return PageResult([], None, False, {})

    async def fetch_user_profile(self, credentials, sec_uid):
        return self.profiles.get(
            sec_uid,
            CollectedCreatorProfile(sec_uid=sec_uid, nickname="Creator One", aweme_count=1),
        )

    async def fetch_user_posts_page(self, credentials, sec_uid, cursor=None, count=18):
        return self.posts_pages.get((sec_uid, cursor), PageResult([], None, False, {}))

    async def fetch_user_following_page(self, credentials, cursor=None, count=20, *, source_type=4):
        return PageResult([], None, False, {})

    async def fetch_work_detail(self, credentials, aweme_id):
        self.detail_calls.append((credentials.sec_uid, aweme_id))
        result = self.details[aweme_id]
        if isinstance(result, Exception):
            raise result
        return result

    async def set_work_like(self, credentials, aweme_id, *, liked: bool):
        self.like_calls.append((credentials.sec_uid, aweme_id, liked))
        if self.like_error is not None:
            raise self.like_error

    async def set_work_bookmark(self, credentials, aweme_id, *, bookmarked: bool, aweme_type: int = 0):
        self.bookmark_calls.append((credentials.sec_uid, aweme_id, bookmarked, aweme_type))
        if self.bookmark_error is not None:
            raise self.bookmark_error


@pytest.fixture
async def env(tmp_path):
    adapter = InteractionFakeCollector()
    collectors = CollectorRegistry()
    collectors.register(adapter.name, lambda **_: adapter)
    (tmp_path / "data").mkdir(parents=True, exist_ok=True)
    (tmp_path / "library").mkdir(parents=True, exist_ok=True)
    settings = Settings(
        data_dir=tmp_path / "data",
        library_dir=tmp_path / "library",
        scheduler_enabled=False,
        auth_mode="local",
    )
    app = create_app(settings, collectors=collectors)
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://127.0.0.1:8080",
        ) as client:
            created = await client.post(
                f"{API}/accounts",
                json={"label": "主账号", "adapter_name": adapter.name, "sec_uid": "acct-sec-1"},
            )
            assert created.status_code == 201, created.text
            account_id = created.json()["id"]
            creds = await client.put(
                f"{API}/accounts/{account_id}/credentials",
                json={"raw": "sessionid=valid-cookie; ttwid=t1", "verify_now": True},
            )
            assert creds.status_code == 200, creds.text
            assert creds.json()["auth_status"] == "active"
            yield SimpleNamespace(app=app, client=client, adapter=adapter, account_id=account_id)


def test_migration_0007_backfill_and_round_trip(tmp_path):
    db_path = tmp_path / "mig0007.db"
    config = Config(Path(__file__).resolve().parents[2] / "alembic.ini")
    config.attributes["sqlalchemy_url"] = URL.create("sqlite", database=str(db_path))

    command.upgrade(config, "0006")
    now = utc_now()
    with closing(sqlite3.connect(db_path)) as conn:
        conn.execute("PRAGMA foreign_keys=ON")
        conn.execute(
            "INSERT INTO accounts (id, label, sec_uid, created_at, updated_at) "
            "VALUES (1, 'Main', 'sec-1', ?, ?)",
            (now, now),
        )
        conn.execute(
            "INSERT INTO works (id, aweme_id, availability, storage_rel_dir, first_seen_at, last_seen_at, created_at, updated_at) "
            "VALUES (1, '7001', 'active', 'works/2026-01/7001', ?, ?, ?, ?)",
            (now, now, now, now),
        )
        conn.execute(
            "INSERT INTO works (id, aweme_id, availability, storage_rel_dir, first_seen_at, last_seen_at, created_at, updated_at) "
            "VALUES (2, '7002', 'deleted_upstream', 'works/2026-01/7002', ?, ?, ?, ?)",
            (now, now, now, now),
        )
        conn.execute(
            "INSERT INTO works (id, aweme_id, availability, storage_rel_dir, first_seen_at, last_seen_at, created_at, updated_at) "
            "VALUES (3, '7003', 'active', 'works/2026-01/7003', ?, ?, ?, ?)",
            (now, now, now, now),
        )
        # Work 1: active, present like + present bookmark -> liked=1, bookmarked=1, synced
        conn.execute(
            "INSERT INTO work_relations (account_id, work_id, source_type, state, first_seen_at, last_seen_at) "
            "VALUES (1, 1, 'like', 'present', ?, ?), (1, 1, 'bookmark', 'present', ?, ?)",
            (now, now, now, now),
        )
        # Work 2: deleted_upstream, removed_from_source like -> preserved liked=1, upstream_unavailable
        conn.execute(
            "INSERT INTO work_relations (account_id, work_id, source_type, state, first_seen_at, last_seen_at) "
            "VALUES (1, 2, 'like', 'removed_from_source', ?, ?)",
            (now, now),
        )
        # Work 3: active, removed_from_source like -> liked=0, synced
        conn.execute(
            "INSERT INTO work_relations (account_id, work_id, source_type, state, first_seen_at, last_seen_at) "
            "VALUES (1, 3, 'like', 'removed_from_source', ?, ?)",
            (now, now),
        )
        conn.commit()

    command.upgrade(config, "0007")
    with closing(sqlite3.connect(db_path)) as conn:
        rows = {
            row[0]: row[1:]
            for row in conn.execute(
                "SELECT work_id, liked, bookmarked, liked_sync_status, bookmarked_sync_status "
                "FROM work_interactions ORDER BY work_id"
            ).fetchall()
        }
        assert rows == {
            1: (1, 1, "synced", "synced"),
            2: (1, 0, "upstream_unavailable", "local_only"),
            3: (0, 0, "synced", "local_only"),
        }
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []

    command.downgrade(config, "0006")
    with closing(sqlite3.connect(db_path)) as conn:
        tables = {
            row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
        }
        assert "work_interactions" not in tables

    command.upgrade(config, "0007")
    command.check(config)


async def _enable_upstream_interaction_sync(client) -> None:
    patched = await client.patch(
        f"{API}/settings", json={"interaction_upstream_sync_enabled": True}
    )
    assert patched.status_code == 200, patched.text
    assert patched.json()["interaction_upstream_sync_enabled"] is True


async def test_upstream_interaction_sync_disabled_by_default_keeps_actions_local(env):
    app, client, adapter, account_id = env.app, env.client, env.adapter, env.account_id
    settings = (await client.get(f"{API}/settings")).json()
    assert settings["interaction_upstream_sync_enabled"] is False

    work_obj = _active_work("7100000", user_digged=False, user_collected=False, digg_count=20, collect_count=5)
    work = await app.state.works.upsert_work(**work_obj.as_upsert_kwargs())
    adapter.details["7100000"] = work_obj

    # Liking & bookmarking when setting is OFF saves locally and makes ZERO upstream calls.
    res = await client.put(
        f"{API}/works/{work.id}/interaction",
        json={"account_id": account_id, "liked": True, "bookmarked": True},
    )
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["liked"] is True
    assert body["bookmarked"] is True
    assert body["liked_sync_status"] == "local_only"
    assert body["bookmarked_sync_status"] == "local_only"
    assert body["sync_outcome"] == "local_only"
    assert body["video_available"] is None
    assert adapter.detail_calls == []
    assert adapter.like_calls == []
    assert adapter.bookmark_calls == []

    # Passive sync observing user_digged=False does NOT overwrite explicit local-only like.
    await app.state.works.sync_upstream_interaction(
        account_id, work.id, liked=False, bookmarked=False
    )
    detail = (await client.get(f"{API}/works/{work.id}", params={"account_id": account_id})).json()
    assert detail["liked"] is True
    assert detail["bookmarked"] is True
    assert detail["liked_sync_status"] == "local_only"

    # Explicit push is rejected with 409 while disabled.
    push_res = await client.post(
        f"{API}/works/{work.id}/interaction/sync",
        json={"account_id": account_id, "direction": "push"},
    )
    assert push_res.status_code == 409
    assert push_res.json()["error"]["code"] == "INTERACTION_UPSTREAM_SYNC_DISABLED"
    assert adapter.like_calls == []
    assert adapter.bookmark_calls == []

    # Auto sync while disabled never pushes failed/local changes to Douyin (read-only pull).
    await app.state.works.set_local_interaction(
        account_id, work.id, liked=True, liked_sync_status="sync_failed", last_sync_error="UPSTREAM_ERROR"
    )
    adapter.details["7100000"] = _active_work("7100000", user_digged=False, user_collected=True)
    auto_res = await client.post(
        f"{API}/works/{work.id}/interaction/sync",
        json={"account_id": account_id, "direction": "auto"},
    )
    assert auto_res.status_code == 200, auto_res.text
    assert auto_res.json()["sync_outcome"] == "synced"
    assert auto_res.json()["liked"] is False
    assert auto_res.json()["bookmarked"] is True
    assert adapter.like_calls == []
    assert adapter.bookmark_calls == []


async def test_creator_work_like_checks_upstream_and_syncs_bidirectionally(env):
    app, client, adapter, account_id = env.app, env.client, env.adapter, env.account_id
    await _enable_upstream_interaction_sync(client)
    # Seed a creator work ("博主下载") that has NOT been liked/bookmarked yet.
    work_obj = _active_work("7100001", user_digged=False, user_collected=False, digg_count=20, collect_count=5)
    work = await app.state.works.upsert_work(**work_obj.as_upsert_kwargs())
    async with app.state.db_manager.write_transaction() as session:
        creator = Creator(
            account_id=account_id,
            sec_uid="creator-sec-1",
            nickname="Creator One",
            normalized_nickname="creator one",
            origin="manual_url",
            sync_enabled=1,
        )
        session.add(creator)
        await session.flush()
        creator_id = creator.id
    await app.state.works.upsert_creator_work(creator_id, work.id)

    adapter.details["7100001"] = work_obj
    sub = app.state.event_bus.subscribe(None)
    try:
        # User likes the creator work without specifying account_id -> auto-resolves creator's account!
        res = await client.put(f"{API}/works/{work.id}/interaction", json={"liked": True})
        assert res.status_code == 200, res.text
        body = res.json()
        assert body["liked"] is True
        assert body["bookmarked"] is False
        assert body["account_id"] == account_id
        assert body["sync_outcome"] == "synced"
        assert body["video_available"] is True
        assert body["liked_sync_status"] == "synced"
        assert body["digg_count"] == 21
        assert adapter.detail_calls == [("acct-sec-1", "7100001")]
        assert adapter.like_calls == [("acct-sec-1", "7100001", True)]

        # SSE event published
        event = sub.queue.get_nowait()
        assert event.name == "work.interaction_updated"
        assert event.data["work_id"] == work.id
        assert event.data["liked"] is True

        # Appears immediately in source=like filter & work detail & meta.json
        liked_list = (await client.get(f"{API}/works", params={"source": "like"})).json()
        assert [item["id"] for item in liked_list["items"]] == [work.id]
        assert liked_list["items"][0]["liked"] is True
        assert liked_list["items"][0]["digg_count"] == 21

        meta_path = app.state.storage_manager.layout.root / work.storage_rel_dir / "meta.json"
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        assert meta["interactions"][0]["liked"] is True
        assert meta["interactions"][0]["liked_sync_status"] == "synced"

        # Now bookmark it (album type test -> aweme_type 0 for video)
        adapter.details["7100001"] = _active_work(
            "7100001", user_digged=True, user_collected=False, digg_count=21, collect_count=5
        )
        bm_res = await client.put(f"{API}/works/{work.id}/interaction", json={"bookmarked": True})
        assert bm_res.status_code == 200, bm_res.text
        bm_body = bm_res.json()
        assert bm_body["liked"] is True
        assert bm_body["bookmarked"] is True
        assert bm_body["collect_count"] == 6
        assert adapter.bookmark_calls == [("acct-sec-1", "7100001", True, 0)]

        # Unlike it -> removed from source=like filter
        adapter.details["7100001"] = _active_work(
            "7100001", user_digged=True, user_collected=True, digg_count=21, collect_count=6
        )
        unlike_res = await client.put(f"{API}/works/{work.id}/interaction", json={"liked": False})
        assert unlike_res.status_code == 200
        assert unlike_res.json()["liked"] is False
        assert unlike_res.json()["digg_count"] == 20
        assert adapter.like_calls[-1] == ("acct-sec-1", "7100001", False)

        liked_after = (await client.get(f"{API}/works", params={"source": "like"})).json()
        assert liked_after["items"] == []
        bookmarked_after = (await client.get(f"{API}/works", params={"source": "bookmark"})).json()
        assert [item["id"] for item in bookmarked_after["items"]] == [work.id]
    finally:
        app.state.event_bus.unsubscribe(sub)


async def test_expired_video_uses_local_state_and_preserves_archive(env):
    app, client, adapter, account_id = env.app, env.client, env.adapter, env.account_id
    await _enable_upstream_interaction_sync(client)
    work_obj = _active_work("7100002", user_digged=True, user_collected=False)
    work = await app.state.works.upsert_work(**work_obj.as_upsert_kwargs())
    await app.state.works.upsert_work_relation(account_id, work.id, "like")
    work_dir = app.state.storage_manager.layout.root / work.storage_rel_dir
    original_raw = (work_dir / "raw_latest.json").read_bytes()

    # Upstream video was deleted!
    adapter.details["7100002"] = ContentUnavailableError(
        "deleted_upstream", "is_delete", raw_payload={"aweme_id": "7100002", "status": {"is_delete": True}}
    )

    # User bookmarks the expired video -> detects deleted upstream, keeps ReDou local state!
    res = await client.put(
        f"{API}/works/{work.id}/interaction",
        json={"account_id": account_id, "bookmarked": True},
    )
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["availability"] == "deleted_upstream"
    assert body["sync_outcome"] == "upstream_unavailable"
    assert body["video_available"] is False
    assert body["liked"] is True
    assert body["bookmarked"] is True
    assert body["bookmarked_sync_status"] == "upstream_unavailable"
    assert adapter.bookmark_calls == []
    # Immutable archive: raw_latest.json NOT overwritten, raw_tombstone.json created!
    assert (work_dir / "raw_latest.json").read_bytes() == original_raw
    assert (work_dir / "raw_tombstone.json").is_file()

    # Pulling sync on unavailable video NEVER overwrites ReDou's stored state!
    sync_res = await client.post(
        f"{API}/works/{work.id}/interaction/sync",
        json={"account_id": account_id, "direction": "pull"},
    )
    assert sync_res.status_code == 200
    assert sync_res.json()["liked"] is True
    assert sync_res.json()["bookmarked"] is True
    assert sync_res.json()["sync_outcome"] == "upstream_unavailable"

    # User can still toggle locally on the expired video
    unlike_res = await client.put(
        f"{API}/works/{work.id}/interaction",
        json={"account_id": account_id, "liked": False},
    )
    assert unlike_res.status_code == 200
    assert unlike_res.json()["liked"] is False
    assert unlike_res.json()["bookmarked"] is True


async def test_deep_scan_reconciles_active_vs_unavailable_interactions(env):
    app, _, _, account_id = env.app, env.client, env.adapter, env.account_id
    # Work A: in both like and bookmark; removed from like only -> stays active -> liked becomes False!
    # Work B: in like only; removed from like -> becomes missing_from_source -> liked STAYS True!
    work_a = await app.state.works.upsert_work(**_active_work("7100010").as_upsert_kwargs())
    work_b = await app.state.works.upsert_work(**_active_work("7100011").as_upsert_kwargs())
    await app.state.works.upsert_work_relation(account_id, work_a.id, "like")
    await app.state.works.upsert_work_relation(account_id, work_a.id, "bookmark")
    await app.state.works.upsert_work_relation(account_id, work_b.id, "like")

    job = await app.state.jobs.create_sync_job(account_id, "like", "deep", "manual", status="running")
    missing = await app.state.works.reconcile_deep_scan(
        job.id, completed=True, completed_sources=["like"]
    )
    assert missing == {work_b.id}

    async with app.state.db_manager.read_session() as session:
        int_a = await session.scalar(
            text(
                "SELECT liked || ':' || liked_sync_status FROM work_interactions "
                "WHERE account_id = :a AND work_id = :w"
            ),
            {"a": account_id, "w": work_a.id},
        )
        int_b = await session.scalar(
            text(
                "SELECT liked || ':' || liked_sync_status FROM work_interactions "
                "WHERE account_id = :a AND work_id = :w"
            ),
            {"a": account_id, "w": work_b.id},
        )
    assert int_a == "0:synced"
    assert int_b == "1:upstream_unavailable"


async def test_local_work_never_touches_douyin_upstream(env):
    app, client, adapter = env.app, env.client, env.adapter
    async with app.state.db_manager.write_transaction() as session:
        local_work = Work(
            aweme_id="local_0123456789abcdef",
            work_type="video",
            availability="active",
            archive_status="archived",
            storage_rel_dir="works/unknown/local_0123456789abcdef",
            desc_text="Local video",
        )
        session.add(local_work)
        await session.flush()
        work_id = local_work.id

    res = await client.put(f"{API}/works/{work_id}/interaction", json={"liked": True, "bookmarked": True})
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["account_id"] is None
    assert body["liked"] is True
    assert body["bookmarked"] is True
    assert body["sync_outcome"] == "local_only"
    assert body["video_available"] is None
    assert adapter.detail_calls == []
    assert adapter.like_calls == []
    assert adapter.bookmark_calls == []

    # Local work shows up under source=like and source=bookmark
    liked_works = (await client.get(f"{API}/works", params={"source": "like"})).json()["items"]
    assert [w["id"] for w in liked_works] == [work_id]


@pytest.mark.parametrize(
    ("error", "expected_code", "expected_auth_status"),
    [
        (SessionExpiredError("expired"), "ACCOUNT_SESSION_EXPIRED", "session_expired"),
        (
            VerificationRequiredError("captcha"),
            "ACCOUNT_VERIFICATION_REQUIRED",
            "verification_required",
        ),
        (RateLimitedError("slow down", retry_after_seconds=600), "UPSTREAM_RATE_LIMITED", "active"),
    ],
)
async def test_upstream_auth_and_rate_limit_errors_preserve_local_and_trip_account(
    env, error, expected_code, expected_auth_status
):
    app, client, adapter, account_id = env.app, env.client, env.adapter, env.account_id
    await _enable_upstream_interaction_sync(client)
    work = await app.state.works.upsert_work(**_active_work("7100020").as_upsert_kwargs())
    adapter.details["7100020"] = error

    res = await client.put(
        f"{API}/works/{work.id}/interaction",
        json={"account_id": account_id, "liked": True},
    )
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["liked"] is True
    assert body["liked_sync_status"] == "sync_failed"
    assert body["sync_outcome"] == "sync_failed"
    assert body["sync_error_code"] == expected_code

    account = (await client.get(f"{API}/accounts/{account_id}")).json()
    assert account["auth_status"] == expected_auth_status
    if expected_code == "UPSTREAM_RATE_LIMITED":
        assert account["cooldown_until"] is not None


async def test_manual_sync_pushes_failed_and_pulls_upstream_state(env):
    app, client, adapter, account_id = env.app, env.client, env.adapter, env.account_id
    await _enable_upstream_interaction_sync(client)
    work = await app.state.works.upsert_work(**_active_work("7100030").as_upsert_kwargs())
    await app.state.works.set_local_interaction(
        account_id,
        work.id,
        liked=True,
        liked_sync_status="sync_failed",
        last_sync_error="UPSTREAM_ERROR",
    )
    adapter.details["7100030"] = _active_work("7100030", user_digged=False, user_collected=True)

    res = await client.post(
        f"{API}/works/{work.id}/interaction/sync",
        json={"account_id": account_id, "direction": "auto"},
    )
    assert res.status_code == 200, res.text
    body = res.json()
    # Pushed failed liked=True AND pulled bookmarked=True from upstream!
    assert body["liked"] is True
    assert body["bookmarked"] is True
    assert body["liked_sync_status"] == "synced"
    assert body["bookmarked_sync_status"] == "synced"
    assert body["sync_outcome"] == "synced"
    assert adapter.like_calls == [("acct-sec-1", "7100030", True)]
    assert adapter.bookmark_calls == []


async def test_multi_account_interaction_scoping_and_archived_account_rejected(env):
    app, client, adapter, account_1 = env.app, env.client, env.adapter, env.account_id
    await _enable_upstream_interaction_sync(client)
    created_2 = await client.post(
        f"{API}/accounts",
        json={"label": "副账号", "adapter_name": adapter.name, "sec_uid": "acct-sec-2"},
    )
    assert created_2.status_code == 201
    account_2 = created_2.json()["id"]
    await client.put(
        f"{API}/accounts/{account_2}/credentials",
        json={"raw": "sessionid=valid-cookie-2; ttwid=t2", "verify_now": True},
    )

    work = await app.state.works.upsert_work(**_active_work("7100040").as_upsert_kwargs())
    adapter.details["7100040"] = _active_work("7100040", user_digged=False, user_collected=False)

    # Account 1 likes it
    r1 = await client.put(
        f"{API}/works/{work.id}/interaction",
        json={"account_id": account_1, "liked": True},
    )
    assert r1.status_code == 200
    assert r1.json()["liked"] is True

    # Account 1 scope sees liked=True; Account 2 scope sees liked=False
    d1 = (await client.get(f"{API}/works/{work.id}", params={"account_id": account_1})).json()
    d2 = (await client.get(f"{API}/works/{work.id}", params={"account_id": account_2})).json()
    assert d1["liked"] is True
    assert d2["liked"] is False
    assert len(d1["interactions"]) == 1

    # Archive account 2 -> cannot mutate interactions for archived account
    archived = await client.post(f"{API}/accounts/{account_2}/archive")
    assert archived.status_code == 200
    r2 = await client.put(
        f"{API}/works/{work.id}/interaction",
        json={"account_id": account_2, "liked": True},
    )
    assert r2.status_code == 409
    assert r2.json()["error"]["code"] == "ACCOUNT_ARCHIVED"


async def test_sync_coordinator_imports_user_digged_and_collect_stat_from_creator_posts(env):
    app, client, adapter, account_id = env.app, env.client, env.adapter, env.account_id
    post_liked = _active_work("7100050", user_digged=True, user_collected=False, digg_count=42, collect_count=9)
    post_both = _active_work("7100051", user_digged=True, user_collected=True, digg_count=88, collect_count=15)
    post_none = _active_work("7100052", user_digged=False, user_collected=False, digg_count=5, collect_count=1)
    adapter.posts_pages[("creator-sec-1", None)] = PageResult(
        [post_liked, post_both, post_none], None, False, {}
    )

    async with app.state.db_manager.write_transaction() as session:
        creator = Creator(
            account_id=account_id,
            sec_uid="creator-sec-1",
            nickname="Creator One",
            normalized_nickname="creator one",
            origin="manual_url",
            sync_enabled=1,
        )
        session.add(creator)
        await session.flush()
        creator_id = creator.id

    # Trigger single_creator sync and wait until finished
    trigger = await client.post(
        f"{API}/jobs/trigger",
        json={"account_id": account_id, "scope": "single_creator", "mode": "incremental", "creator_id": creator_id},
    )
    assert trigger.status_code == 202, trigger.text
    job_id = trigger.json()["id"]
    import asyncio
    for _ in range(100):
        job = (await client.get(f"{API}/jobs/{job_id}")).json()
        if job["status"] not in {"queued", "running"}:
            break
        await asyncio.sleep(0.02)

    works = {
        item["aweme_id"]: item
        for item in (await client.get(f"{API}/works", params={"account_id": account_id})).json()["items"]
    }
    assert (works["7100050"]["liked"], works["7100050"]["bookmarked"]) == (True, False)
    assert (works["7100051"]["liked"], works["7100051"]["bookmarked"]) == (True, True)
    assert (works["7100052"]["liked"], works["7100052"]["bookmarked"]) == (False, False)
    assert works["7100050"]["digg_count"] == 42 and works["7100050"]["collect_count"] == 9

    # Upstream unliked 7100050 while still active -> next sync reflects liked=False
    adapter.posts_pages[("creator-sec-1", None)] = PageResult(
        [_active_work("7100050", user_digged=False, user_collected=True, digg_count=41, collect_count=10)],
        None,
        False,
        {},
    )
    trigger2 = await client.post(
        f"{API}/jobs/trigger",
        json={"account_id": account_id, "scope": "single_creator", "mode": "incremental", "creator_id": creator_id},
    )
    job_id2 = trigger2.json()["id"]
    for _ in range(100):
        job = (await client.get(f"{API}/jobs/{job_id2}")).json()
        if job["status"] not in {"queued", "running"}:
            break
        await asyncio.sleep(0.02)

    refreshed = (await client.get(f"{API}/works/{works['7100050']['id']}", params={"account_id": account_id})).json()
    assert (refreshed["liked"], refreshed["bookmarked"]) == (False, True)
