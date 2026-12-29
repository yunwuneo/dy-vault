import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta

import httpx
import pytest

from app.config import Settings
from app.db.models import AuthSession
from app.main import create_app
from app.services.event_bus import EventBus

API = "/api/v1"
ORIGIN = {"Origin": "http://localhost"}


@asynccontextmanager
async def client_for(app):
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://localhost",
        ) as client,
    ):
        yield client


async def drain_notifications(app):
    dispatcher = app.state.notification_dispatcher
    async with asyncio.timeout(3):
        await dispatcher._queue.join()
        await asyncio.gather(*dispatcher._deliveries)


async def test_password_login_csrf_session_persistence_and_api_keys(tmp_path):
    settings = Settings(
        data_dir=tmp_path / "data",
        library_dir=tmp_path / "library",
        auth_mode="password",
        admin_password="fixture password",
        scheduler_enabled=False,
    )
    app = create_app(settings)
    async with client_for(app) as client:
        me = await client.get(f"{API}/auth/me")
        assert me.headers["cache-control"] == "no-store"
        assert me.json() == {
            "auth_mode": "password",
            "authenticated": False,
        }
        assert (await client.get(f"{API}/system/stats")).status_code == 401
        assert (
            await client.post(f"{API}/auth/login", json={"password": "fixture password"})
        ).status_code == 403
        for _ in range(5):
            wrong = await client.post(
                f"{API}/auth/login", headers=ORIGIN, json={"password": "wrong"}
            )
            assert wrong.status_code == 401
        limited = await client.post(
            f"{API}/auth/login", headers=ORIGIN, json={"password": "fixture password"}
        )
        assert limited.status_code == 429 and limited.json()["error"]["code"] == "AUTH_RATE_LIMITED"
        app.state.login_limiter.clear("127.0.0.1")
        signed_in = await client.post(
            f"{API}/auth/login", headers=ORIGIN, json={"password": "fixture password"}
        )
        assert signed_in.status_code == 200, signed_in.text
        cookie = signed_in.headers["set-cookie"].lower()
        assert "httponly" in cookie and "samesite=lax" in cookie
        token = client.cookies.get("dy_vault_session")
        assert (
            await client.patch(f"{API}/settings", json={"download_concurrency": 3})
        ).status_code == 403
        assert (
            await client.patch(f"{API}/settings", headers=ORIGIN, json={"download_concurrency": 3})
        ).status_code == 200
        issue = await client.post(
            f"{API}/auth/api-keys", headers=ORIGIN, json={"name": "Fixture key"}
        )
        assert issue.status_code == 201, issue.text
        key = issue.json()["key"]
        key_id = issue.json()["id"]
        listed = await client.get(f"{API}/auth/api-keys")
        assert key not in listed.text
        assert set(listed.json()[0]) == {"id", "name", "key_prefix", "last_used_at", "revoked_at"}

    async with client_for(create_app(settings)) as client:
        client.cookies.set("dy_vault_session", token, domain="localhost.local", path="/")
        me = await client.get(f"{API}/auth/me")
        assert me.headers["cache-control"] == "no-store"
        assert me.json()["authenticated"]
        assert (await client.get(f"{API}/settings")).json()["download_concurrency"] == 3
        no_csrf = await client.post(f"{API}/auth/logout")
        assert no_csrf.status_code == 403
        assert (await client.post(f"{API}/auth/logout", headers=ORIGIN)).status_code == 204
        client.cookies.set("dy_vault_session", token, domain="localhost.local", path="/")
        assert (await client.get(f"{API}/system/stats")).status_code == 401
        client.cookies.clear()
        bearer = {"Authorization": f"Bearer {key}"}
        assert (await client.get(f"{API}/system/stats", headers=bearer)).status_code == 200
        notification_path = f"{API}/notification-channels"
        assert (await client.get(notification_path, headers=bearer)).status_code == 200
        blocked = await client.post(notification_path, headers=bearer, json={
            "name": "Fixture", "channel_type": "webhook", "config": {"url": "https://alerts.example.com"},
        })
        assert blocked.status_code == 403 and blocked.headers["cache-control"] == "no-store"
        assert (
            await client.patch(f"{API}/settings", headers=bearer, json={"download_concurrency": 1})
        ).status_code == 200
        assert (
            await client.delete(f"{API}/auth/api-keys/{key_id}", headers=bearer)
        ).status_code == 403
        assert (
            await client.post(
                f"{API}/auth/login", headers=ORIGIN, json={"password": "fixture password"}
            )
        ).status_code == 200
        assert (
            await client.delete(f"{API}/auth/api-keys/{key_id}", headers=ORIGIN)
        ).status_code == 204
        client.cookies.clear()
        assert (await client.get(f"{API}/system/stats", headers=bearer)).status_code == 401


async def test_local_validation_credentials_limit_and_contract(tmp_path):
    app = create_app(
        Settings(
            data_dir=tmp_path / "data",
            library_dir=tmp_path / "library",
            scheduler_enabled=False,
        )
    )
    async with client_for(app) as client:
        for method, path in (
            ("GET", "auth/api-keys"),
            ("POST", "auth/api-keys"),
            ("DELETE", "auth/api-keys/1"),
        ):
            response = await client.request(
                method, f"{API}/{path}", json={"name": "trial"} if method == "POST" else None
            )
            assert response.status_code == 403
        assert (await client.get(f"{API}/auth/me")).json()["non_loopback_warning"] is False
        account_id = (await client.post(f"{API}/accounts", json={"label": "Archive"})).json()["id"]
        paused = await client.post(f"{API}/accounts/{account_id}/pause")
        assert paused.status_code == 409 and paused.json()["error"]["code"] == "ACCOUNT_UNCONFIGURED"
        path = f"{API}/accounts/{account_id}/credentials"
        invalid = await client.put(path, json={"raw": "PRIVATE_FIXTURE"})
        assert invalid.status_code == 422 and "PRIVATE_FIXTURE" not in invalid.text

        async def chunks() -> AsyncIterator[bytes]:
            for _ in range(9):
                yield b"x" * 65536

        assert (await client.put(path, content=chunks())).status_code == 413
        for payload in (
            {"poll_interval_minutes": 14},
            {"poll_interval_minutes": 43201},
            {"deep_sync_interval_days": 366},
        ):
            response = await client.patch(f"{API}/accounts/{account_id}", json=payload)
            assert response.status_code == 422
        for payload in (
            {"min_free_disk_mb": 63},
            {"download_concurrency": 5},
            {"request_delay_max_sec": 2.1},
            {"request_delay_max_sec": 301},
            {"request_delay_min_sec": 301, "request_delay_max_sec": 301},
            {"jitter_minutes": -1},
            {"jitter_minutes": 1441},
        ):
            assert (await client.patch(f"{API}/settings", json=payload)).status_code == 422
        for query in ("page=1&cursor=garbage", "q=" + "word+" * 13, "sort=source_order"):
            assert (await client.get(f"{API}/works?{query}")).status_code == 422
        spec = (await client.get("/api/openapi.json")).json()
        assert {
            f"{API}/accounts/{{account_id}}/following",
            f"{API}/creators",
            f"{API}/creators/resolve",
            f"{API}/creators/batch",
            f"{API}/creators/{{creator_id}}",
            f"{API}/creators/{{creator_id}}/bind",
            f"{API}/creators/{{creator_id}}/merge",
            f"{API}/creators/{{creator_id}}/sync",
        } <= spec["paths"].keys()
        dashboard = spec["paths"][f"{API}/system/dashboard"]["get"]
        assert {item["name"] for item in dashboard["parameters"]} == {
            "account_id", "days", "tz_offset_minutes", "include_creator_scopes", "scope",
        }
        assert dashboard["responses"]["200"]["content"]["application/json"]["schema"] == {
            "$ref": "#/components/schemas/DashboardResponse",
        }
        assert {"get", "head"} <= spec["paths"][f"{API}/media/{{asset_id}}"].keys()
        assert {"get", "delete"} <= spec["paths"][f"{API}/imports/batches/{{batch_id}}"].keys()
        assert "WorksPage" in spec["components"]["schemas"]
        assert "JobView" in spec["components"]["schemas"]


async def test_works_random_feed_api(tmp_path):
    (tmp_path / "library").mkdir(exist_ok=True)
    app = create_app(
        Settings(
            data_dir=tmp_path / "data",
            library_dir=tmp_path / "library",
            scheduler_enabled=False,
        )
    )
    async with client_for(app) as client:
        for index in range(10):
            work = await app.state.works.upsert_work(
                aweme_id=str(910001 + index),
                payload={
                    "aweme_id": str(910001 + index),
                    "author": {"sec_uid": f"sec-{index % 3}", "nickname": f"Author {index % 3}"},
                },
            )
            async with app.state.db_manager.write_transaction() as session:
                row = await session.get(type(work), work.id)
                row.archive_status = "archived" if index < 7 else "pending"

        # Auto-seed cursor traversal.
        seen_auto = []
        cursor = None
        while True:
            params = {"sort": "random", "page_size": 3}
            if cursor is not None:
                params["cursor"] = cursor
            resp = await client.get(f"{API}/works", params=params)
            assert resp.status_code == 200
            body = resp.json()
            assert body["total"] == 10
            seen_auto.extend(item["id"] for item in body["items"])
            cursor = body["next_cursor"]
            if cursor is None:
                break
        assert len(seen_auto) == 10 and len(set(seen_auto)) == 10

        # Explicit seed repeatability.
        r1 = await client.get(f"{API}/works", params={"sort": "random", "seed": 42, "page_size": 4})
        r2 = await client.get(f"{API}/works", params={"sort": "random", "seed": 42, "page_size": 4})
        assert r1.status_code == 200 and r2.status_code == 200
        assert [i["id"] for i in r1.json()["items"]] == [i["id"] for i in r2.json()["items"]]
        next_cursor = r1.json()["next_cursor"]
        assert next_cursor is not None

        # Validation errors -> 422 VALIDATION_ERROR.
        for bad_params in (
            {"sort": "first_seen_desc", "seed": 42},
            {"sort": "random", "seed": 0},
            {"sort": "random", "seed": 43, "cursor": next_cursor},
        ):
            bad = await client.get(f"{API}/works", params=bad_params)
            assert bad.status_code == 422, bad_params
            assert bad.json()["error"]["code"] == "VALIDATION_ERROR"


async def test_expired_sessions_are_purged_on_startup_and_scheduler_tick(tmp_path):
    settings = Settings(
        data_dir=tmp_path / "data",
        library_dir=tmp_path / "library",
        scheduler_enabled=False,
    )
    expired_at = datetime.now(UTC) - timedelta(minutes=1)
    app = create_app(settings)
    async with client_for(app):
        store = app.state.session_store
        expired = await store.create("0" * 64, "a" * 64, expires_at=expired_at)
        active = await store.create("1" * 64, "a" * 64)

    restarted = create_app(settings)
    async with client_for(restarted):
        db = restarted.state.db_manager
        async with db.read_session() as session:
            assert await session.get(AuthSession, expired.id) is None
            assert await session.get(AuthSession, active.id) is not None
        expired_again = await restarted.state.session_store.create(
            "2" * 64, "a" * 64, expires_at=expired_at
        )
        await restarted.state.scheduler.tick()
        async with db.read_session() as session:
            assert await session.get(AuthSession, expired_again.id) is None
            assert await session.get(AuthSession, active.id) is not None


class SSEConnection:
    """Exercise a live ASGI stream without httpx's ASGI response buffering."""

    def __init__(self, app, last_event_id=None):
        self.out = asyncio.Queue()
        self.inbox = asyncio.Queue()
        self.app = app
        self.headers = [(b"host", b"localhost")]
        if last_event_id:
            self.headers.append((b"last-event-id", last_event_id.encode()))
        self.task = None

    async def __aenter__(self):
        scope = {
            "type": "http",
            "asgi": {"spec_version": "2.4"},
            "http_version": "1.1",
            "method": "GET",
            "scheme": "http",
            "path": f"{API}/events/stream",
            "query_string": b"",
            "headers": self.headers,
            "client": ("127.0.0.1", 1234),
            "server": ("localhost", 80),
        }
        self.inbox.put_nowait({"type": "http.request", "body": b"", "more_body": False})
        self.task = asyncio.create_task(self.app(scope, self.inbox.get, self.out.put))
        return self

    async def next(self):
        return await asyncio.wait_for(self.out.get(), timeout=3)

    async def __aexit__(self, *_exc):
        if not self.task.done():
            self.task.cancel()
        await asyncio.gather(self.task, return_exceptions=True)


async def test_sse_replay_resync_capacity_and_shutdown(tmp_path):
    app = create_app(
        Settings(
            data_dir=tmp_path / "data",
            library_dir=tmp_path / "library",
            scheduler_enabled=False,
            sse_max_connections=1,
            sse_heartbeat_seconds=0.02,
        )
    )
    async with client_for(app) as client:
        bus = app.state.event_bus
        bus.publish("job.updated", {"id": 1, "status": "running"})
        first_id = f"{bus.boot_id}:{bus.seq}"
        bus.progress(5, 10, 100, job_id=1, work_id=2, asset_id=3)
        bus.progress(5, 20, 100, job_id=1, work_id=2, asset_id=3)
        assert bus.live_progress[5] == (20, 100)
        bus.publish("download.updated", {"id": 5, "status": "succeeded"})
        assert 5 not in bus.live_progress
        async with SSEConnection(app, first_id) as connection:
            start = await connection.next()
            headers = dict(start["headers"])
            assert start["status"] == 200
            assert headers[b"cache-control"] == b"no-cache, no-transform"
            assert headers[b"x-accel-buffering"] == b"no"
            assert (await connection.next())["body"] == b": connected\n\n"
            replay = (await connection.next())["body"]
            assert b"download.updated" in replay and b"succeeded" in replay
            assert (await connection.next())["body"] == b": ping\n\n"
            refused = await client.get(f"{API}/events/stream")
            assert refused.status_code == 503 and "error" in refused.json()
        async with SSEConnection(app, "another-process:4") as connection:
            assert (await connection.next())["status"] == 200
            await connection.next()
            assert b"resync.required" in (await connection.next())["body"]
            bus.shutdown()
            assert (await connection.next())["more_body"] is False
        assert (await client.get(f"{API}/events/stream")).status_code == 503


async def test_sse_queues_drop_progress_before_state():
    bus = EventBus(capacity=2, queue_size=2)
    subscriber = bus.subscribe()
    bus.progress(1, 10, 20, job_id=1, work_id=2, asset_id=3)
    bus.publish("job.updated", {"id": 1})
    first = f"{bus.boot_id}:{bus.seq}"
    bus.publish("download.updated", {"id": 1})
    assert (await subscriber.queue.get()).name == "job.updated"
    assert (await subscriber.queue.get()).name == "download.updated"
    bus.publish("job.updated", {"id": 2})
    bus.publish("job.updated", {"id": 3})
    bus.publish("job.updated", {"id": 4})
    assert await subscriber.queue.get() is None
    assert bus.subscribe(first).replay[0].name == "resync.required"


def test_import_progress_preserves_state_in_queue_and_replay():
    bus = EventBus(capacity=2, queue_size=2)
    subscriber = bus.subscribe()
    bus.publish("import.updated", {"id": 1, "status": "running"})
    cursor = f"{bus.boot_id}:{bus.seq}"
    for index in range(200):
        bus.import_progress(1, {"bytes_copied": index})
        # Separate batch IDs reach the queues regardless of per-batch throttling.
        bus.import_progress(index + 2, {"bytes_copied": index})
    assert bus.live_import_progress[1]["bytes_copied"] == 199
    bus.publish("import.updated", {"id": 1, "status": "succeeded"})
    assert 1 not in bus.live_import_progress
    assert [(event.name, event.data["status"]) for event in bus._history] == [
        ("import.updated", "running"), ("import.updated", "succeeded"),
    ]
    assert [subscriber.queue.get_nowait().data["status"] for _ in range(2)] == [
        "running", "succeeded",
    ]
    assert [event.data["status"] for event in bus.subscribe(cursor).replay] == ["succeeded"]


async def test_uvicorn_shutdown_finishes_active_sse(tmp_path):
    import socket

    import uvicorn

    from app.serve import VaultServer

    app = create_app(
        Settings(
            data_dir=tmp_path / "data",
            library_dir=tmp_path / "library",
            scheduler_enabled=False,
        )
    )
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        _, port = listener.getsockname()
        server = VaultServer(uvicorn.Config(app, log_config=None, lifespan="on"), app)
        run = asyncio.create_task(server.serve(sockets=[listener]))
        try:
            async with asyncio.timeout(5):
                while not server.started:
                    await asyncio.sleep(0.01)
                async with httpx.AsyncClient(base_url=f"http://127.0.0.1:{port}") as client:
                    async with client.stream("GET", f"{API}/events/stream") as response:
                        assert response.status_code == 200
                        lines = response.aiter_lines()
                        assert await anext(lines) == ": connected"
                        server.should_exit = True
                        assert [line async for line in lines] == [""]
                await run
        finally:
            server.should_exit = True
            if not run.done():
                run.cancel()
            await asyncio.gather(run, return_exceptions=True)


async def test_account_archival_and_account_scoped_views(tmp_path):
    from app.db.models import utc_now

    (tmp_path / "library").mkdir(exist_ok=True)
    app = create_app(Settings(
        data_dir=tmp_path / "data", library_dir=tmp_path / "library", scheduler_enabled=False,
    ))
    async with client_for(app) as client:
        first = (await client.post(f"{API}/accounts", json={
            "label": "First", "sec_uid": "fixture-first", "sync_scopes": ["like"],
        })).json()
        second = (await client.post(f"{API}/accounts", json={"label": "Second"})).json()
        assert first["can_delete"] and not first["is_archived"]
        work = await app.state.works.upsert_work(
            aweme_id="123", work_type="image_album",
            payload={"aweme_id": "123", "images": [{}], "author": {"sec_uid": "fixture-author"}},
        )
        await app.state.works.upsert_work_relation(first["id"], work.id, "bookmark", job_id=None)
        await app.state.works.upsert_work_relation(first["id"], work.id, "like", job_id=None)
        await app.state.works.upsert_work_relation(second["id"], work.id, "manual_url", job_id=None)
        asset = (await app.state.downloader._assets(work.id))[0]
        await app.state.works.set_asset_status(asset.id, "failed")
        task = await app.state.jobs.create_download_task(
            work.id, asset.id, account_id=first["id"], status="failed",
            error_code="DOWNLOAD_TIMEOUT", attempt_count=1, next_retry_at=utc_now(),
        )
        event = await app.state.notifier.notify("warning", "auth", "TEST", "Fixture", account_id=first["id"])
        await app.state.notifier.notify("error", "sync", "TEST", "Fixture", account_id=second["id"])
        first_path = f"{API}/accounts/{first['id']}"
        assert (await client.get(first_path)).json()["works_count"] == 1
        assert (await client.get(f"{API}/works", params={"source": "like", "sort": "source_order"})).status_code == 422
        assert (await client.get(f"{API}/works", params={
            "source": "local_import", "account_id": first["id"],
        })).status_code == 422
        assert (await client.get(f"{API}/downloads", params={
            "retry_pending": "true", "account_id": first["id"],
        })).json()["items"][0]["retry_state"] == "paused_account"
        detail = (await client.get(f"{API}/works/{work.id}")).json()
        assert [owner["sources"] for owner in detail["accounts"]] == [["like", "bookmark"], ["manual_url"]]
        assert detail["relations"][0]["account_label"] == "First"
        assert next(a for a in detail["media_assets"] if a["id"] == asset.id)["error_code"] == "DOWNLOAD_TIMEOUT"
        counts = (await client.get(f"{API}/system/stats", params={"account_id": first["id"]})).json()
        assert counts["total_works"] == counts["pending_retry_downloads"] == counts["unacknowledged_events"] == 1
        assert (await client.post(f"{API}/events/ack-all", json={
            "account_id": first["id"], "level": "warning", "category": "auth",
        })).json()["acknowledged_count"] == 1
        ack = (await client.post(f"{API}/events/{event.id}/ack")).json()
        assert ack["account_label"] == "First" and ack["acknowledged_at"]
        archived = (await client.post(first_path + "/archive")).json()
        assert archived["is_archived"] and archived["archived_at"] and not archived["sync_enabled"]
        assert (await client.post(first_path + "/archive")).json()["archived_at"] == archived["archived_at"]
        assert (await client.get(f"{API}/accounts")).json() == [
            (await client.get(f"{API}/accounts/{second['id']}")).json(),
        ]
        duplicate = await client.post(f"{API}/accounts", json={"sec_uid": "fixture-first"})
        assert duplicate.status_code == 409
        assert duplicate.json()["error"]["details"] == {"existing_account_id": first["id"], "archived": True}
        for method, path, body in (
            ("PATCH", first_path, {"sync_enabled": True}),
            ("POST", first_path + "/resume", None),
            ("POST", f"{API}/jobs/trigger", {"account_id": first["id"], "scope": "all"}),
        ):
            refused = await client.request(method, path, json=body)
            assert refused.status_code == 409 and refused.json()["error"]["code"] == "ACCOUNT_ARCHIVED"
        download = (await client.get(f"{API}/downloads", params={"account_id": first["id"]})).json()["items"][0]
        assert download["id"] == task.id and download["next_retry_at"] is None
        assert download["account_archived_at"] == archived["archived_at"]
        deleted = await client.delete(first_path)
        assert deleted.status_code == 409
        assert deleted.json()["error"]["details"]["references"] == {
            "work_relations": 2, "work_interactions": 1, "collections": 0, "sync_cursors": 0, "sync_jobs": 0,
            "download_tasks": 1, "notification_channels": 0, "creators": 0, "import_batches": 0,
        }
        restored = (await client.post(first_path + "/unarchive")).json()
        assert not restored["is_archived"] and not restored["sync_enabled"]
        empty = (await client.post(f"{API}/accounts", json={})).json()
        assert (await client.delete(f"{API}/accounts/{empty['id']}")).status_code == 204
        assert (await client.get(f"{API}/accounts/{empty['id']}")).status_code == 404


async def test_notification_channel_config_merge_signing_and_ssrf(tmp_path):
    import hashlib
    import hmac
    import json

    from app.db.models import NotificationChannel

    outbound = []

    def deliver(request):
        outbound.append(request)
        if request.url.path == "/redirect":
            return httpx.Response(307, headers={"Location": "https://127.0.0.1/fixture"})
        return httpx.Response(204)

    app = create_app(Settings(
        data_dir=tmp_path / "data", library_dir=tmp_path / "library", scheduler_enabled=False,
    ), notification_transport=httpx.MockTransport(deliver))
    path = f"{API}/notification-channels"
    async with client_for(app) as client:
        created = await client.post(path, json={
            "name": "Warning webhook", "channel_type": "webhook",
            "config": {"url": "https://alerts.example.com/fixture", "signing_secret": "fixture-hmac"},
        })
        assert created.status_code == 201, created.text
        assert created.headers["cache-control"] == "no-store"
        assert "fixture-hmac" not in created.text and "alerts.example.com" not in created.text
        channel_id = created.json()["id"]
        ciphertext = (await app.state.jobs.get(NotificationChannel, channel_id)).config_enc
        assert ciphertext.startswith("v1:") and "fixture-hmac" not in ciphertext
        channel = f"{path}/{channel_id}"
        assert (await client.patch(channel, json={"config": {"url": "", "signing_secret": ""}})).status_code == 200
        assert (await app.state.jobs.get(NotificationChannel, channel_id)).config_enc == ciphertext
        conflict = await client.patch(channel, json={
            "config": {"signing_secret": "do-not-return", "clear_signing_secret": True},
        })
        assert conflict.status_code == 422 and "do-not-return" not in conflict.text
        assert conflict.headers["cache-control"] == "no-store"
        sent = await client.post(channel + "/test")
        assert sent.status_code == 200 and sent.json()["ok"]
        request = outbound[0]
        timestamp = request.headers["X-Dy-Vault-Timestamp"]
        assert request.headers["X-Dy-Vault-Signature"] == "sha256=" + hmac.new(
            b"fixture-hmac", timestamp.encode() + b"." + request.content, hashlib.sha256,
        ).hexdigest()
        assert json.loads(request.content)["is_test"] is True
        limited = await client.post(channel + "/test")
        assert (limited.status_code, limited.headers["retry-after"]) == (429, "5")
        assert (await client.patch(channel, json={"config": {"clear_signing_secret": True}})).status_code == 200
        await app.state.notifier.notify("warning", "download", "TEST", "Test warning")
        await drain_notifications(app)
        assert len(outbound) == 2 and "X-Dy-Vault-Signature" not in outbound[1].headers
        assert json.loads(outbound[1].content)["is_test"] is False
        async with app.state.db_manager.write_transaction() as session:
            (await session.get(NotificationChannel, channel_id)).config_enc = "corrupt"
        assert (await client.patch(channel, json={"config": {}})).json()["error"]["code"] == "CHANNEL_CONFIG_CORRUPT"
        assert (await client.patch(channel, json={"config": {"url": None}})).status_code == 422
        assert (await client.patch(channel, json={"config": {"url": "https://alerts.example.com/new"}})).status_code == 200
        blocked = await client.post(path, json={
            "name": "Private", "channel_type": "webhook", "config": {"url": "https://127.0.0.1/secret"},
        })
        assert blocked.status_code == 403 and blocked.json()["error"]["code"] == "SSRF_BLOCKED"
        assert "127.0.0.1" not in blocked.text and len(outbound) == 2
        redirect = (await client.post(path, json={
            "name": "Redirect", "channel_type": "webhook", "config": {
                "url": "https://alerts.example.com/redirect",
            },
        })).json()["id"]
        rejected = await client.post(f"{path}/{redirect}/test")
        assert rejected.status_code == 200 and not rejected.json()["ok"]
        assert rejected.json()["error_code"] == "NOTIFICATION_REDIRECT_BLOCKED"
        assert "127.0.0.1" not in rejected.text and len(outbound) == 3
        oversize = await client.post(path, content=b"x" * 65537)
        assert oversize.status_code == 413 and oversize.headers["cache-control"] == "no-store"
        assert (await client.delete(channel)).status_code == 204


@pytest.mark.parametrize("kind,config,reply", [
    ("bark", {"device_key": "fixture-device"}, {"code": 200}),
    ("telegram", {"bot_token": "123456:abcdefghijklmnopqrstuv", "chat_id": "-123"}, {"ok": True}),
    ("feishu", {
        "webhook_url": "https://alerts.example.com/open-apis/bot/v2/hook/fixture", "signing_secret": "fixture-hmac",
    }, {"StatusCode": 0}),
    ("wecom", {"webhook_url": "https://alerts.example.com/push?key=fixture"}, {"errcode": 0}),
])
async def test_notification_provider_contracts(tmp_path, kind, config, reply):
    import base64
    import hmac
    import json

    calls = []

    def provider(request):
        calls.append(request)
        return httpx.Response(200, json=reply)

    app = create_app(Settings(
        data_dir=tmp_path / "data", library_dir=tmp_path / "library", scheduler_enabled=False,
    ), notification_transport=httpx.MockTransport(provider))
    async with client_for(app) as client:
        path = f"{API}/notification-channels"
        response = await client.post(path, json={
            "name": "Provider fixture", "channel_type": kind, "config": config,
        })
        assert response.status_code == 201, response.text
        for credential in config.values():
            if len(credential) > 5:
                assert credential not in response.text
        if kind == "wecom":
            await app.state.notifier.notify("warning", "download", "TEST", "测" * 1000)
            await drain_notifications(app)
        else:
            assert (await client.post(f"{path}/{response.json()['id']}/test")).json()["ok"]
        request = calls[0]
        data = json.loads(request.content)
        assert request.method == "POST"
        match kind:
            case "bark":
                assert request.url.path == "/push" and data["device_key"] == config["device_key"]
            case "telegram":
                assert request.url.path == f"/bot{config['bot_token']}/sendMessage"
                assert data["disable_web_page_preview"] and "parse_mode" not in data
            case "feishu":
                key = f"{data['timestamp']}\n{config['signing_secret']}".encode()
                assert data["sign"] == base64.b64encode(hmac.digest(key, b"", "sha256")).decode()
            case "wecom":
                assert data["msgtype"] == "text"
                assert len(data["text"]["content"].encode()) in (2046, 2047, 2048)
        overview = (await client.get(f"{path}/{response.json()['id']}")).json()
        assert overview["last_status"] == "succeeded" and overview["last_error"] is None
