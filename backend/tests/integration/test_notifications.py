import asyncio
import json
import socket

import httpx
import pytest
from test_m3_api import API, ORIGIN, client_for
from test_m3_api import drain_notifications as drain

from app.config import Settings
from app.db.models import NotificationChannel
from app.main import create_app
from app.services import notification_service

CHANNELS = f"{API}/notification-channels"


@pytest.fixture
def notification_app(tmp_path):
    def build(handler, **options):
        return create_app(
            Settings(
                data_dir=tmp_path / "data",
                library_dir=tmp_path / "library",
                scheduler_enabled=False,
                **options,
            ),
            notification_transport=httpx.MockTransport(handler),
        )

    return build


def webhook(path="/sink", **config):
    return {
        "name": "Fixture",
        "channel_type": "webhook",
        "config": {"url": f"https://alerts.example.com{path}", **config},
    }


async def create_channel(client, path="/sink", **settings):
    response = await client.post(CHANNELS, json={**webhook(path), **settings})
    assert response.status_code == 201, response.text
    return response.json()["id"]


async def test_config_read_clear_recover_and_delete(notification_app, caplog):
    requests = []

    def deliver(request):
        requests.append(request)
        return httpx.Response(204)

    app = notification_app(deliver)
    secret = "fixture-signing-abc"
    authorization = "Bearer fixture-auth-xyz"
    payload = webhook(signing_secret=secret, authorization=authorization)
    async with client_for(app) as client:
        created = await client.post(CHANNELS, json=payload)
        assert created.status_code == 201, created.text
        channel_id = created.json()["id"]
        path = f"{CHANNELS}/{channel_id}"
        original = (await app.state.jobs.get(NotificationChannel, channel_id)).config_enc
        name_only = await client.patch(path, json={"name": "Renamed"})
        blanks = await client.patch(path, json={"config": {"authorization": "", "signing_secret": ""}})
        for response in (created, name_only, blanks, await client.get(path), await client.get(CHANNELS)):
            assert response.is_success
            assert response.headers["cache-control"] == "no-store"
            assert all(value not in response.text for value in (secret, authorization, original))
        assert (await app.state.jobs.get(NotificationChannel, channel_id)).config_enc == original
        assert (await client.patch(path, json={"channel_type": "telegram"})).status_code == 422

        changed = await client.patch(path, json={
            "config": {"clear_authorization": True, "clear_signing_secret": True},
        })
        assert changed.status_code == 200
        await app.state.notifier.notify("warning", "auth", "CLEARED", "Fixture")
        await drain(app)
        request, = requests
        assert "Authorization" not in request.headers and "X-Dy-Vault-Signature" not in request.headers

        assert (await client.patch(path, json={"enabled": False})).status_code == 200
        async with app.state.db_manager.write_transaction() as session:
            (await session.get(NotificationChannel, channel_id)).config_enc = "damaged-ciphertext"
        view = await client.get(path)
        assert view.status_code == 200 and "damaged-ciphertext" not in view.text
        for response in (
            await client.patch(path, json={"enabled": True}),
            await client.patch(path, json={"config": {"signing_secret": "replacement"}}),
            await client.post(path + "/test"),
        ):
            assert response.status_code == 409
            assert response.json()["error"]["code"] == "CHANNEL_CONFIG_CORRUPT"
            assert "damaged-ciphertext" not in response.text
        assert channel_id not in app.state.notification_dispatcher._test_until
        restored = await client.patch(path, json={
            "enabled": True, "config": {"url": "https://alerts.example.com/restored"},
        })
        assert restored.status_code == 200, restored.text
        assert restored.json()["channel_type"] == "webhook"
        await app.state.notifier.notify("warning", "auth", "RESTORED", "Fixture")
        await drain(app)
        assert [request.url.path for request in requests] == ["/sink", "/restored"]
        assert (await client.post(path + "/test")).json()["ok"]

        async with app.state.db_manager.write_transaction() as session:
            (await session.get(NotificationChannel, channel_id)).config_enc = "damaged-ciphertext"
        deleted = await client.delete(path)
        assert deleted.status_code == 204 and deleted.headers["cache-control"] == "no-store"
        assert (await client.get(path)).status_code == 404
        assert all(value not in caplog.text for value in (secret, authorization, original, "damaged-ciphertext"))


async def test_channel_count_and_streamed_request_limit(notification_app):
    app = notification_app(lambda _: pytest.fail("channel configuration must not send requests"))
    async with client_for(app) as client:
        for _ in range(50):
            await create_channel(client)
        full = await client.post(CHANNELS, json=webhook())
        assert full.status_code == 409
        assert len((await client.get(CHANNELS)).json()) == 50

        async def large_request():
            yield b" " * (32 * 1024)
            yield b" " * (32 * 1024)
            yield b"x"

        too_large = await client.post(CHANNELS, content=large_request())
        assert too_large.status_code == 413 and too_large.headers["cache-control"] == "no-store"


async def test_notification_authentication_and_csrf(notification_app):
    app = notification_app(lambda _: httpx.Response(204), auth_mode="password", admin_password="fixture password")
    async with client_for(app) as client:
        assert (await client.get(CHANNELS)).status_code == 401
        assert (await client.post(CHANNELS, json=webhook(), headers=ORIGIN)).status_code == 401
        login = await client.post(f"{API}/auth/login", headers=ORIGIN, json={"password": "fixture password"})
        assert login.status_code == 200
        for headers in ({}, {"Origin": "https://other.example.com"}):
            assert (await client.post(CHANNELS, headers=headers, json=webhook())).status_code == 403
        created = await client.post(CHANNELS, json=webhook(), headers=ORIGIN)
        assert created.status_code == 201
        path = f"{CHANNELS}/{created.json()['id']}"
        key = await client.post(f"{API}/auth/api-keys", headers=ORIGIN, json={"name": "fixture"})
        assert key.status_code == 201
        client.cookies.clear()
        bearer = {"Authorization": f"Bearer {key.json()['key']}"}
        for endpoint in (CHANNELS, path):
            assert (await client.get(endpoint, headers=bearer)).status_code == 200
        for method, endpoint, body in (
            ("POST", CHANNELS, webhook()),
            ("PATCH", path, {"name": "renamed"}),
            ("DELETE", path, None),
            ("POST", path + "/test", None),
        ):
            response = await client.request(method, endpoint, json=body, headers=bearer)
            assert response.status_code == 403, response.text


async def test_dispatch_filters_account_level_category_and_merges_cooldown(notification_app):
    deliveries = []

    def deliver(request):
        deliveries.append((request.url.path, json.loads(request.content)))
        return httpx.Response(204)

    app = notification_app(deliver)
    async with client_for(app) as client:
        first = (await client.post(f"{API}/accounts", json={"label": "First"})).json()["id"]
        second = (await client.post(f"{API}/accounts", json={"label": "Second"})).json()["id"]
        await create_channel(client, "/all", levels=["warning"], categories=["download"], cooldown_seconds=0)
        scoped = await create_channel(
            client, "/scoped", levels=["warning"], categories=["download"], account_id=first,
            cooldown_seconds=300,
        )
        disabled = await create_channel(client, "/disabled", enabled=False, levels=["error"])
        for level, category, account in (
            ("info", "download", first),
            ("warning", "verification", first),
            ("warning", "download", second),
            ("warning", "download", None),
            ("warning", "download", first),
            ("warning", "download", first),
            ("warning", "download", first),
        ):
            await app.state.notifier.notify(level, category, "MERGE", "fixture", account_id=account)
        await drain(app)
        assert [data["event"]["account_id"] for path, data in deliveries if path == "/all"] == [
            second, None, first, first, first,
        ]
        assert [data["event"]["message"] for path, data in deliveries if path == "/scoped"] == ["fixture"]

        cooldowns = app.state.notification_dispatcher._cooldowns
        key = (scoped, first, "download", "MERGE")
        expiry, count = cooldowns[key]
        assert expiry > asyncio.get_running_loop().time() and count == 2
        cooldowns[key] = (0, count)
        await app.state.notifier.notify("warning", "download", "MERGE", "fixture", account_id=first)
        await drain(app)
        messages = [data["event"]["message"] for path, data in deliveries if path == "/scoped"]
        assert messages == ["fixture", "fixture\n2 similar notifications merged"]
        assert not any(path == "/disabled" for path, _ in deliveries)
        tested = await client.post(f"{CHANNELS}/{disabled}/test")
        assert tested.status_code == 200 and tested.json()["ok"]
        assert deliveries[-1][0] == "/disabled" and deliveries[-1][1]["is_test"]


async def test_failed_delivery_updates_health_without_blocking_or_creating_events(
    notification_app, monkeypatch, caplog,
):
    started = asyncio.Event()
    release = asyncio.Event()
    attempts = []

    async def deliver(request):
        attempts.append(request)
        started.set()
        async with asyncio.timeout(3):
            await release.wait()
        return httpx.Response(500, content=b"fixture-peer-private-body")

    app = notification_app(deliver)
    monkeypatch.setattr(notification_service.random, "uniform", lambda *_: 0)
    async with client_for(app) as client:
        channel_id = await create_channel(client)
        path = f"{CHANNELS}/{channel_id}"
        try:
            async with asyncio.timeout(2):
                event = await app.state.notifier.notify("warning", "download", "FAILURE", "fixture")
                await started.wait()
            assert len(attempts) == 1
            assert (await client.get(path)).json()["last_status"] is None
        finally:
            release.set()
        await drain(app)
        assert len(attempts) == 2
        health = (await client.get(path)).json()
        assert health["last_status"] == "failed"
        assert health["last_error_code"] == "NOTIFICATION_HTTP_ERROR"
        assert health["consecutive_failures"] == 1 and health["last_attempt_at"]
        tested = await client.post(path + "/test")
        assert tested.status_code == 200 and tested.json()["ok"] is False
        assert tested.json()["error_code"] == "NOTIFICATION_HTTP_ERROR"
        assert "fixture-peer-private-body" not in (tested.text + json.dumps(health) + caplog.text)
        events = (await client.get(f"{API}/events")).json()["items"]
        assert [(row["id"], row["code"]) for row in events] == [(event.id, "FAILURE")]


@pytest.mark.parametrize("field", ["levels", "categories"])
async def test_notification_filters_require_nonempty_lists(notification_app, field):
    app = notification_app(lambda _: pytest.fail("configuration must not send requests"))
    async with client_for(app) as client:
        assert (await client.post(CHANNELS, json={**webhook(), field: []})).status_code == 422
        channel_id = await create_channel(client)
        assert (await client.patch(f"{CHANNELS}/{channel_id}", json={field: []})).status_code == 422


async def test_notification_url_and_provider_fields_are_validated_on_save(notification_app):
    app = notification_app(lambda _: pytest.fail("configuration must not send requests"))
    async with client_for(app) as client:
        channel_id = await create_channel(client)
        path = f"{CHANNELS}/{channel_id}"
        for url, code in (
            ("https://alerts.example.com:/sink", 422),
            ("https://:password@alerts.example.com/sink", 422),
            ("https://127.0.0.1/sink", 403),
            ("http://alerts.example.com/sink", 403),
        ):
            for response in (
                await client.post(CHANNELS, json=webhook(url=url)),
                await client.patch(path, json={"config": {"url": url}}),
            ):
                assert response.status_code == code and url not in response.text
                if code == 403:
                    assert response.json()["error"]["code"] == "SSRF_BLOCKED"
        for key in ("group", "sound"):
            bark = {"name": "Bark", "channel_type": "bark", "config": {"device_key": "fixture", key: "x" * 65}}
            assert (await client.post(CHANNELS, json=bark)).status_code == 422
        bark["config"] = {"device_key": "fixture", "server_url": "https://127.0.0.1"}
        assert (await client.post(CHANNELS, json=bark)).status_code == 403


async def test_notification_saved_hostname_is_rechecked_at_delivery(tmp_path, monkeypatch):
    app = create_app(Settings(
        data_dir=tmp_path / "data", library_dir=tmp_path / "library", scheduler_enabled=False,
    ))
    resolved = []

    async def resolve(host, port, **kwargs):
        resolved.append((host, port))
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", port))]

    async def connect(*args, **kwargs):
        pytest.fail("the rejected DNS address must not be contacted")

    async with client_for(app) as client:
        monkeypatch.setattr(asyncio.get_running_loop(), "getaddrinfo", resolve)
        dispatcher = app.state.notification_dispatcher
        network = dispatcher.client._transport._transport._pool._network_backend
        monkeypatch.setattr(network._backend, "connect_tcp", connect)
        channel_id = await create_channel(client)
        assert not resolved
        response = await client.post(f"{CHANNELS}/{channel_id}/test")
        assert response.status_code == 403 and response.json()["error"]["code"] == "SSRF_BLOCKED"
        assert resolved == [("alerts.example.com", 443)]


async def test_new_notification_bindings_reject_archived_accounts(notification_app):
    app = notification_app(lambda _: pytest.fail("configuration must not send requests"))
    async with client_for(app) as client:
        account_id = (await client.post(f"{API}/accounts", json={"label": "Fixture"})).json()["id"]
        bound = await create_channel(client, account_id=account_id)
        unbound = await create_channel(client)
        assert (await client.post(f"{API}/accounts/{account_id}/archive")).status_code == 200
        for response in (
            await client.post(CHANNELS, json={**webhook(), "account_id": account_id}),
            await client.patch(f"{CHANNELS}/{unbound}", json={"account_id": account_id}),
        ):
            assert response.status_code == 409 and response.json()["error"]["code"] == "ACCOUNT_ARCHIVED"
        path = f"{CHANNELS}/{bound}"
        assert (await client.patch(path, json={"name": "Renamed"})).status_code == 200
        assert (await client.patch(path, json={"account_id": account_id})).status_code == 200
        response = await client.patch(path, json={"account_id": None})
        assert response.status_code == 200 and response.json()["account_id"] is None


async def test_slow_notification_channels_are_isolated_and_awaited_at_shutdown(notification_app):
    slow_started = set()
    slow_cleaned_up = set()
    fast_delivered = []
    ready = asyncio.Event()
    hold = asyncio.Event()

    async def deliver(request):
        path = request.url.path
        if path != "/fast":
            assert path not in slow_started
            slow_started.add(path)
            try:
                await hold.wait()
            finally:
                await asyncio.sleep(0)
                slow_cleaned_up.add(path)
        else:
            fast_delivered.append(json.loads(request.content)["event"]["code"])
            if len(fast_delivered) == 2:
                ready.set()
        return httpx.Response(204)

    app = notification_app(deliver)
    async with client_for(app) as client:
        for index in range(4):
            await create_channel(client, f"/slow-{index}", cooldown_seconds=0)
        await create_channel(client, "/fast", cooldown_seconds=0)
        for code in ("FIRST", "SECOND"):
            await app.state.notifier.notify("warning", "download", code, "Fixture")
        async with asyncio.timeout(3):
            await ready.wait()
        assert fast_delivered == ["FIRST", "SECOND"]
        assert len(slow_started) == 4 and not slow_cleaned_up
    assert slow_cleaned_up == slow_started
    dispatcher = app.state.notification_dispatcher
    assert not dispatcher._deliveries and not dispatcher._channel_tasks and dispatcher.client.is_closed


async def test_notification_revision_is_invalidated_inside_writer_lock(notification_app, monkeypatch):
    started = asyncio.Event()
    release = asyncio.Event()

    async def deliver(request):
        if not json.loads(request.content)["is_test"]:
            started.set()
            await release.wait()
            return httpx.Response(403)
        return httpx.Response(204)

    app = notification_app(deliver)
    async with client_for(app) as client:
        channel_id = await create_channel(client)
        path = f"{CHANNELS}/{channel_id}"
        dispatcher = app.state.notification_dispatcher
        assert (await client.post(path + "/test")).json()["ok"]
        await app.state.notifier.notify("warning", "download", "IN_FLIGHT", "Fixture")
        invalidate = dispatcher._invalidate

        def check_lock(*args, **kwargs):
            assert app.state.db_manager._writer_lock.locked()
            invalidate(*args, **kwargs)

        monkeypatch.setattr(dispatcher, "_invalidate", check_lock)
        try:
            async with asyncio.timeout(3):
                await started.wait()
            assert (await client.patch(path, json={"name": "New revision"})).status_code == 200
            assert channel_id not in dispatcher._test_until
        finally:
            release.set()
        await drain(app)
        view = (await client.get(path)).json()
        assert view["last_status"] == "succeeded" and view["consecutive_failures"] == 0
        assert (await client.post(path + "/test")).json()["ok"]
