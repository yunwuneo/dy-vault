import io
import logging

import pytest

from app.security.redaction import (
    RedactingFilter,
    install_log_redaction,
    redact_mapping,
    redact_text,
)


@pytest.mark.parametrize(
    "text",
    [
        "Cookie: sessionid=private-value; other=private-value",
        "Set-Cookie: dy_vault_session=private-value; HttpOnly",
        "Authorization: Bearer private-value",
        "X-API-Key: private-value",
        "Authorization=Bearer private-value",
        "password='multiple private-value words'",
        "prefix Bearer \t\r\nprivate-value",
        "Authorization: Bearer\r\n \tprivate-value",
        "Authorization: Bearer\r\nprivate-value",
        'cookie={"k": "private-value", "k2": "private-value"}',
        "Cookie:\r\n other=private-value",
        "Set-Cookie: test=public\n \tother=private-value",
        "X-API-Key: first-part\r\n \tprivate-value",
        "[(b'cookie', b'other=private-value'), (b'authorization', b'Bearer private-value')]",
        "[('x-api-key' \t,\n 'private-value')]",
        '[(b"set-cookie","other=private-value")]',
        'headers={"cookie": "other=private-value", "authorization": "Bearer private-value"}',
        '{"cookie":\n    "private-value"}',
        "{'authorization':\r\n    b'Bearer private-value'}",
        "request={'cookie': {'value': 'private-value'}}",
        "key dyv_private-value",
        "https://example.com/?%73essionid=private-value",
        "/path?x-signature=private-value",
        "/path?Signature=private-value",
        "/path?X-Bogus=private-value",
        "/path?a%5Fbogus=private-value",
    ],
)
def test_header_and_token_redaction(text):
    result = redact_text(text)
    assert "private-value" not in result
    assert "[REDACTED]" in result
    assert redact_text(result) == result


@pytest.mark.parametrize(
    "field",
    [
        "sessionid",
        "sessionid_ss",
        "sid_tt",
        "uid_tt",
        "ttwid",
        "uifid",
        "msToken",
        "odin_tt",
        "passport_csrf_token",
        "sid_guard",
        "uid_tt_ss",
        "sid_ucp_v1",
        "ssid_ucp_v1",
        "passport_auth_status",
        "passport_auth_status_ss",
        "s_v_web_id",
        "csrf_session_id",
        "token",
        "access_token",
        "refresh_token",
        "api_key",
        "apikey",
        "password",
        "admin_password",
        "secret_key",
        "credentials_enc",
        "signing_secret",
        "bot_token",
        "device_key",
    ],
)
def test_sensitive_query_cookie_and_json_fields(field):
    assert (
        redact_text(f"/path?{field}=private&visible=yes") == f"/path?{field}=[REDACTED]&visible=yes"
    )
    assert "private" not in redact_text(f"{field}=private; path=/")
    assert redact_text(f'{{"{field}": "private"}}') == f'{{"{field}": "[REDACTED]"}}'


def test_assignment_keeps_whitespace_and_redacts_fragments_and_commas():
    assert redact_text("sessionid \t= private-value unrelated") == (
        "sessionid \t= [REDACTED] unrelated"
    )
    assert redact_text("password=part1#part2,part3; ok") == "password=[REDACTED]; ok"
    assert redact_text("/?%74oken=part1#part2,part3&show=1") == "/?%74oken=[REDACTED]&show=1"
    assert redact_text("/?%74oken='private value'&show=1") == "/?%74oken='[REDACTED]'&show=1"


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        (
            "https://api.telegram.org/bot123456:abcdefghijklmnopqrstuv/sendMessage",
            "https://api.telegram.org/bot[REDACTED]/sendMessage",
        ),
        (
            "https://open.feishu.cn/open-apis/bot/v2/hook/11111111-2222-4333-8444-555555555555",
            "https://open.feishu.cn/open-apis/bot/v2/hook/[REDACTED]",
        ),
        (
            "https://qyapi.weixin.qq.com/cgi-bin/webhook/send?key=fixture&show=1",
            "https://qyapi.weixin.qq.com/cgi-bin/webhook/send?key=[REDACTED]&show=1",
        ),
        (
            "https://qyapi.weixin.qq.com/cgi-bin/webhook/send?%6bey=fixture",
            "https://qyapi.weixin.qq.com/cgi-bin/webhook/send?%6bey=[REDACTED]",
        ),
        ("https://api.day.app/fixture-key/title", "https://api.day.app/[REDACTED]/title"),
        ("https://api.day.app/push", "https://api.day.app/push"),
        ('{"key": "download_concurrency"}', '{"key": "download_concurrency"}'),
    ],
)
def test_notification_url_redaction(source, expected):
    assert redact_text(source) == expected
    assert redact_text(expected) == expected


@pytest.mark.parametrize("field", ["authorization", "x-dy-vault-signature"])
def test_notification_header_redaction(field):
    assert redact_text(f"{field}: fixture-secret") == f"{field}: [REDACTED]"
    assert redact_mapping({field: "fixture-secret"}) == {field: "[REDACTED]"}


def test_multiline_sensitive_mapping_keeps_surrounding_fields():
    source = (
        '{\n  "cookie": {\n    "nested": {"value": "private } \\" {"},'
        '\n    "value": "private"\n  },\n  "status": "ok"\n}'
    )
    expected = '{\n  "cookie": "[REDACTED]",\n  "status": "ok"\n}'
    assert redact_text(source) == expected
    assert redact_text(expected) == expected
    incomplete = '{"cookie": ' + '{ "nested": ' * 64 + '"private"'
    assert redact_text(incomplete) == '{"cookie": "[REDACTED]"'


def test_nested_mapping():
    value = {"headers": {"Cookie": {"value": "private"}}, "items": [("dyv_private", 14)]}
    assert redact_mapping(value) == {
        "headers": {"Cookie": "[REDACTED]"},
        "items": [("[REDACTED]", 14)],
    }


def test_mapping_redacts_bytes_and_sets():
    value = {
        b"Cookie": b"arbitrary=private",
        "headers": [(b"Authorization", b"Basic private"), ("cookie", "arbitrary=private")],
        "values": {b"sessionid=private", b"hello\xff"},
        "frozen": frozenset({"Bearer private", "ok"}),
        "buffer": bytearray(b"password=private"),
    }
    assert redact_mapping(value) == {
        "Cookie": "[REDACTED]",
        "headers": [("Authorization", "[REDACTED]"), ("cookie", "[REDACTED]")],
        "values": {"sessionid=[REDACTED]", "hello\ufffd"},
        "frozen": frozenset({"Bearer [REDACTED]", "ok"}),
        "buffer": "password=[REDACTED]",
    }


def test_log_filter_preserves_format_and_sanitizes_traceback():
    output = io.StringIO()
    handler = logging.StreamHandler(output)
    handler.addFilter(RedactingFilter())
    logger = logging.Logger("redaction-test")
    logger.addHandler(handler)
    try:
        raise RuntimeError("Cookie: sessionid=private")
    except RuntimeError:
        logger.exception("Processed %d event for %s", 1, "dyv_private")
    logger.warning("User logged in %(name)s", {"name": "demo"})
    result = output.getvalue()
    assert "Processed 1 event for [REDACTED]" in result
    assert "User logged in demo" in result
    assert "Traceback" in result
    assert "RuntimeError: Cookie: [REDACTED]" in result
    assert "private" not in result


def test_installation_is_idempotent():
    logger = logging.getLogger("test-header-logger.independent")
    logger.propagate = False
    placeholder = logging.Logger.manager.loggerDict["test-header-logger"]
    output = io.StringIO()
    handler = logging.StreamHandler(output)
    logger.addHandler(handler)
    try:
        install_log_redaction()
        install_log_redaction()
        assert sum(isinstance(item, RedactingFilter) for item in logger.filters) == 1
        assert sum(isinstance(item, RedactingFilter) for item in handler.filters) == 1
        assert logging.Logger.manager.loggerDict["test-header-logger"] is placeholder
        logger.warning("Headers: %r", [(b"cookie", b"other=private-value")])
        assert "private-value" not in output.getvalue()
        assert "[REDACTED]" in output.getvalue()
    finally:
        logger.removeHandler(handler)
