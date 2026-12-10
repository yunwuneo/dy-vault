import base64
import hmac
import json

import httpx
import pytest

from app.db.models import NotificationChannel
from app.security.crypto import CredentialCipher
from app.security.url_guard import OutboundUrlPolicy
from app.services.notification_service import (
    MAX_NOTIFICATION_BODY,
    NotificationDispatcher,
    _parse_config,
)


@pytest.fixture
def event():
    return {"id": 41, "level": "warning", "code": "FIXTURE_CODE", "message": "plain_text [REDACTED]"}


async def send(kind, config, event, respond, *, suppressed=0):
    requests = []

    def handler(request):
        requests.append(request)
        return respond()

    dispatcher = NotificationDispatcher(
        None, CredentialCipher(b"a" * 32), OutboundUrlPolicy(), transport=httpx.MockTransport(handler)
    )
    try:
        delivery, _ = await dispatcher._deliver(
            NotificationChannel(channel_type=kind),
            event,
            config=_parse_config(kind, config),
            suppressed=suppressed,
        )
    finally:
        await dispatcher.close()
    request, = requests
    assert request.method == "POST"
    return delivery, request, json.loads(request.content)


async def test_webhook_signs_exact_wire_bytes_with_authorization(event):
    result, request, body = await send(
        "webhook",
        {
            "url": "https://alerts.example.com/webhook",
            "authorization": "Bearer fixture-auth",
            "signing_secret": "fixture-signing",
        },
        event,
        lambda: httpx.Response(204),
    )
    message = request.headers["X-Dy-Vault-Timestamp"].encode() + b"." + request.content
    expected = hmac.digest(b"fixture-signing", message, "sha256").hex()
    assert result.ok and body["event"] == event
    assert request.headers["X-Dy-Vault-Signature"] == f"sha256={expected}"
    assert request.headers["X-Dy-Vault-Event-Id"] == "41"
    assert request.headers["Authorization"] == "Bearer fixture-auth"


async def test_bark_device_key_only_goes_in_post_body(event):
    result, request, body = await send(
        "bark", {"device_key": "fixture-key"}, event, lambda: httpx.Response(200, json={"code": 200})
    )
    assert result.ok
    assert str(request.url) == "https://api.day.app/push"
    assert body["device_key"] == "fixture-key"


@pytest.mark.parametrize(("reply", "ok"), [(True, True), (False, False), (1, False)])
async def test_telegram_plain_text_and_strict_ok(event, reply, ok):
    token = "123456:abcdefghijklmnopqrstuv"
    result, request, body = await send(
        "telegram",
        {"bot_token": token, "chat_id": "-123"},
        event,
        lambda: httpx.Response(200, json={"ok": reply, "description": f"peer-body {token}"}),
    )
    assert result.ok is ok
    assert request.url.path == f"/bot{token}/sendMessage"
    assert body["text"].endswith(event["message"])
    assert "parse_mode" not in body
    assert "peer-body" not in result.message and token not in result.message


@pytest.mark.parametrize("provider_code", [0, 123])
async def test_feishu_signs_empty_message_and_checks_business_code(event, provider_code):
    result, _, body = await send(
        "feishu",
        {"webhook_url": "https://alerts.example.com/hook", "signing_secret": "fixture-sign"},
        event,
        lambda: httpx.Response(200, json={"code": provider_code, "msg": "peer-body"}),
    )
    key = f"{body['timestamp']}\nfixture-sign".encode()
    assert body["sign"] == base64.b64encode(hmac.digest(key, b"", "sha256")).decode()
    assert result.ok is (provider_code == 0)
    assert "peer-body" not in result.message


@pytest.mark.parametrize("provider_code", [0, 123])
async def test_wecom_truncates_utf8_and_checks_business_code(event, provider_code):
    event["message"] = "汉字" * 500
    result, _, body = await send(
        "wecom",
        {"webhook_url": "https://alerts.example.com/hook?key=fixture-key"},
        event,
        lambda: httpx.Response(200, json={"errcode": provider_code, "errmsg": "peer-body"}),
        suppressed=2,
    )
    message, merged = body["text"]["content"].rsplit("\n", 1)
    assert merged == "2 similar notifications merged"
    assert 2046 <= len(body["text"]["content"].encode()) <= 2048
    assert event["message"].startswith(message.split("\n", 1)[1])
    assert result.ok is (provider_code == 0)
    assert "peer-body" not in result.message


@pytest.mark.parametrize("over_limit", [False, True])
async def test_provider_stream_enforces_64_kib_limit(event, over_limit):
    class Stream(httpx.AsyncByteStream):
        reads = 0
        closed = False

        async def __aiter__(self):
            prefix = b'{"ok": true}'
            self.reads += 1
            yield prefix.ljust(MAX_NOTIFICATION_BODY)
            if over_limit:
                self.reads += 1
                yield b"peer-body"
                pytest.fail("sender kept reading after the body limit")

        async def aclose(self):
            self.closed = True

    stream = Stream()
    result, _, _ = await send(
        "telegram",
        {"bot_token": "123456:abcdefghijklmnopqrstuv", "chat_id": "-123"},
        event,
        lambda: httpx.Response(200, stream=stream),
    )
    assert result.ok is not over_limit
    assert stream.reads == (2 if over_limit else 1)
    assert stream.closed
    assert "peer-body" not in result.message
