import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta

import httpx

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
        assert len(spec["paths"]) == 47
        assert {"get", "head"} <= spec["paths"][f"{API}/media/{{asset_id}}"].keys()
        assert {"get", "delete"} <= spec["paths"][f"{API}/imports/batches/{{batch_id}}"].keys()
        assert "WorksPage" in spec["components"]["schemas"]
        assert "JobView" in spec["components"]["schemas"]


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
