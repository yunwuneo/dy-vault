import base64
import hashlib
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Annotated

import pytest
from argon2 import PasswordHasher
from fastapi import Depends, Request

from app.api.errors import AppError
from app.config import Settings
from app.main import create_app
from app.security.auth import (
    ApiKeyRecord,
    AuthContext,
    InMemoryApiKeyStore,
    InMemorySessionStore,
    SessionRecord,
    compute_password_fingerprint,
    generate_api_key,
    generate_session_token,
    get_auth_context,
    get_effective_origin,
    hash_token_sha256,
    is_non_loopback_exposure,
    require_api_key_list_access,
    require_api_key_manage_access,
    require_authenticated,
    should_set_secure_cookie,
    validate_password_hash,
    verify_csrf_same_origin,
    verify_password,
)


def test_password_hashes_and_fingerprint(argon2_hash, scrypt_hash):
    for encoded in (argon2_hash, scrypt_hash):
        assert verify_password("test password", encoded)
        assert not verify_password("wrong password", encoded)
        assert (
            compute_password_fingerprint(encoded)
            == hashlib.sha256(encoded.encode()).hexdigest()[:16]
        )
    assert not verify_password("test password", "$scrypt$invalid")


def _unexpected_password_verification(*args, **kwargs):
    pytest.fail("An invalid hash reached the password verifier")


@pytest.mark.parametrize("parameters", ["m=262145,t=1,p=1", "m=1024,t=17,p=1", "m=1024,t=1,p=17"])
def test_argon2_cost_limits_before_verification(monkeypatch, argon2_hash, parameters):
    monkeypatch.setattr(PasswordHasher, "verify", _unexpected_password_verification)
    parts = argon2_hash.split("$")
    parts[3] = parameters
    encoded = "$".join(parts)
    with pytest.raises(ValueError):
        validate_password_hash(encoded)
    assert not verify_password("test password", encoded)


@pytest.mark.parametrize("parameters", ["ln=7,r=8,p=9", "ln=19,r=1,p=8"])
def test_scrypt_cost_limits_before_verification(monkeypatch, scrypt_hash, parameters):
    monkeypatch.setattr(hashlib, "scrypt", _unexpected_password_verification)
    parts = scrypt_hash.split("$")
    parts[2] = parameters
    encoded = "$".join(parts)
    with pytest.raises(ValueError):
        validate_password_hash(encoded)
    assert not verify_password("test password", encoded)


@pytest.mark.parametrize("fixture", ["argon2_hash", "scrypt_hash"])
@pytest.mark.parametrize(("index", "length"), [(-2, 7), (-2, 65), (-1, 15), (-1, 129)])
def test_password_hash_salt_and_digest_bounds(request, fixture, index, length):
    parts = request.getfixturevalue(fixture).split("$")
    parts[index] = base64.b64encode(b"a" * length).decode().rstrip("=")
    with pytest.raises(ValueError):
        validate_password_hash("$".join(parts))


def test_password_hash_total_length(argon2_hash):
    oversized = argon2_hash.replace("$m=", "$m=" + "0" * 513)
    with pytest.raises(ValueError, match="too long"):
        validate_password_hash(oversized)
    assert not verify_password("test password", oversized)


def _request(
    host: str = "example.com", client: str = "172.17.0.1", scheme: str = "https", **headers: str
) -> Request:
    return Request(
        {
            "type": "http",
            "headers": [(b"host", host.encode())]
            + [
                (name.replace("_", "-").encode(), value.encode("latin-1"))
                for name, value in headers.items()
            ],
            "client": (client, 4321),
            "scheme": scheme,
        }
    )


@pytest.mark.parametrize(
    ("host", "origin"),
    [
        ("example.com", "https://example.com:443"),
        ("example.com", "https://EXAMPLE.com."),
        ("[::1]:443", "https://[0:0:0:0:0:0:0:1]"),
        ("xn--bcher-kva.example", "https://bücher.example"),
    ],
)
def test_same_origin(host, origin):
    verify_csrf_same_origin(_request(host, origin=origin), Settings())


@pytest.mark.parametrize(
    "headers",
    [
        {"origin": "https://example.com.evil.com"},
        {"origin": "https://example.com:444"},
        {"origin": "https://example.com:0"},
        {"origin": "https://example.com/"},
        {"origin": "null", "referer": "https://example.com/page"},
        {"referer": "/page"},
        {"referer": "https://other.example/page"},
        {"referer": "https://user@example.com/page"},
        {},
    ],
)
def test_bad_or_missing_origin_is_rejected(headers):
    with pytest.raises(AppError) as failure:
        verify_csrf_same_origin(_request(**headers), Settings())
    assert failure.value.status_code == 403


def test_referer_used_when_origin_absent():
    verify_csrf_same_origin(_request(referer="https://example.com/page?test=1"), Settings())


@pytest.mark.parametrize("client", ["172.17.0.1", "::ffff:172.17.0.1"])
def test_trusted_and_forged_proxy_origins(client):
    request = _request(
        "localhost:8080",
        client=client,
        scheme="http",
        x_forwarded_proto="HTTPS, http",
        x_forwarded_host=", example.com, localhost:8080",
        origin="https://example.com",
    )
    trusted = Settings(trusted_proxies=["172.17.0.0/16"])
    assert get_effective_origin(request, trusted) == ("https", "example.com", 443)
    verify_csrf_same_origin(request, trusted)
    assert should_set_secure_cookie(request, trusted)
    with pytest.raises(AppError):
        verify_csrf_same_origin(request, Settings())
    assert not should_set_secure_cookie(request, Settings())
    assert should_set_secure_cookie(request, Settings(cookie_secure="true"))
    assert not should_set_secure_cookie(request, Settings(cookie_secure="false"))


@pytest.mark.parametrize(
    ("name", "valid"),
    [(b"x-forwarded-proto", b"https"), (b"x-forwarded-host", b"example.com")],
)
@pytest.mark.parametrize("invalid", [None, [b""], [b" , \t"]])
def test_invalid_forwarded_headers_fail_closed(name, valid, invalid):
    request = _request(scheme="http")
    values = [valid, valid] if invalid is None else invalid
    request.scope["headers"].extend((name, value) for value in values)
    settings = Settings(trusted_proxies=["172.17.0.0/16"])
    with pytest.raises(ValueError, match="Empty or ambiguous"):
        get_effective_origin(request, settings)
    assert should_set_secure_cookie(request, settings)


@pytest.mark.parametrize("host", [None, "", "invalid host", "example.com:bad"])
def test_secure_cookie_auto_fails_closed_on_invalid_host(host):
    request = _request(host=host or "", scheme="http")
    if host is None:
        request.scope["headers"].clear()
    assert should_set_secure_cookie(request, Settings())


@pytest.mark.parametrize(
    ("host", "client", "headers", "exposed"),
    [
        ("localhost:8080", "172.17.0.1", {}, False),
        ("[::1]:8080", "172.17.0.1", {"forwarded": 'for="[::1]";proto=https'}, False),
        ("example.com", "172.17.0.1", {}, True),
        ("localhost", "8.8.8.8", {}, True),
        ("localhost", "172.17.0.1", {"x_forwarded_for": "127.0.0.1, 192.168.1.10"}, True),
        ("localhost", "172.17.0.1", {"x_forwarded_host": "example.com"}, True),
        ("localhost", "172.17.0.1", {"forwarded": 'for="192.168.1.2:4422"'}, True),
    ],
)
def test_local_exposure(host, client, headers, exposed):
    assert is_non_loopback_exposure(_request(host, client, **headers)) is exposed


def _app_with_auth_routes(settings):
    app = create_app(settings)

    @app.api_route("/test", methods=["GET", "POST"])
    def require_auth(auth: Annotated[AuthContext, Depends(require_authenticated)]):
        return auth.via

    @app.post("/api/v1/auth/login")
    @app.post("/api/v1/auth/logout")
    def auth_path(auth: Annotated[AuthContext, Depends(get_auth_context)]):
        return auth.via

    @app.get("/api/v1/auth/api-keys")
    def list_keys(auth: Annotated[AuthContext, Depends(require_api_key_list_access)]):
        return auth.via

    @app.post("/api/v1/auth/api-keys")
    @app.delete("/api/v1/auth/api-keys/1")
    def manage_keys(auth: Annotated[AuthContext, Depends(require_api_key_manage_access)]):
        return auth.via

    return app


async def test_password_mode_session_validation_and_csrf(tmp_path, argon2_hash, app_client):
    app = _app_with_auth_routes(
        Settings(
            auth_mode="password",
            admin_password_hash=argon2_hash,
            admin_password="ignored",
            data_dir=tmp_path,
            library_dir=tmp_path / "library",
        )
    )
    async with app_client(app) as client:
        app.state.session_store = InMemorySessionStore()
        assert app.state.password_hash == argon2_hash
        now = datetime.now(UTC)
        raw = generate_session_token()
        token_hash = hash_token_sha256(raw)
        record = SessionRecord(
            1, token_hash, app.state.password_fingerprint, now + timedelta(days=1)
        )
        app.state.session_store.records[token_hash] = record
        assert (await client.get("/test", params={"token": raw})).status_code == 401
        client.cookies.set("dy_vault_session", raw)
        assert (await client.get("/test")).json() == "session"
        app.state.session_store.records[token_hash] = replace(
            record, expires_at=record.expires_at.replace(tzinfo=None)
        )
        assert (await client.get("/test")).json() == "session"
        assert (await client.post("/test")).status_code == 403
        assert (
            await client.post("/test", headers={"origin": "http://testserver"})
        ).json() == "session"
        assert (
            await client.post("/api/v1/auth/api-keys", headers={"origin": "http://testserver"})
        ).status_code == 200
        for invalid in (
            replace(record, revoked_at=now),
            replace(record, expires_at=now),
            replace(record, expires_at=now.replace(tzinfo=None)),
            replace(record, password_fingerprint=compute_password_fingerprint("changed")),
        ):
            app.state.session_store.records[token_hash] = invalid
            assert (await client.get("/test")).status_code == 401


async def test_bearer_and_login_logout_policy(tmp_path, argon2_hash, app_client):
    app = _app_with_auth_routes(
        Settings(
            auth_mode="password",
            admin_password_hash=argon2_hash,
            data_dir=tmp_path,
            library_dir=tmp_path / "library",
        )
    )
    async with app_client(app) as client:
        app.state.api_key_store = InMemoryApiKeyStore()
        key, prefix = generate_api_key()
        assert prefix == key[:8]
        key_hash = hash_token_sha256(key)
        record = ApiKeyRecord(1, key_hash, prefix)
        app.state.api_key_store.records[key_hash] = record
        auth = {"authorization": f"Bearer {key}"}
        assert (await client.get("/test", params={"api_key": key})).status_code == 401
        assert (await client.post("/test", headers=auth)).json() == "bearer"
        assert (await client.get("/api/v1/auth/api-keys", headers=auth)).status_code == 200
        assert (await client.post("/api/v1/auth/api-keys", headers=auth)).status_code == 403
        assert (await client.delete("/api/v1/auth/api-keys/1", headers=auth)).status_code == 403
        for endpoint in ("login", "logout"):
            assert (await client.post(f"/api/v1/auth/{endpoint}", headers=auth)).status_code == 403
            assert (
                await client.post(
                    f"/api/v1/auth/{endpoint}", headers={"origin": "http://testserver"}
                )
            ).json() == "anonymous"
        app.state.api_key_store.records[key_hash] = replace(record, revoked_at=datetime.now(UTC))
        assert (await client.get("/test", headers=auth)).status_code == 401


async def test_local_mode_disables_api_keys(tmp_path, app_client):
    app = _app_with_auth_routes(Settings(data_dir=tmp_path, library_dir=tmp_path / "library"))
    async with app_client(app) as client:
        assert (await client.get("/test")).json() == "local"
        assert (await client.get("/api/v1/auth/api-keys")).status_code == 403
        assert (await client.post("/api/v1/auth/api-keys")).status_code == 403
        assert (await client.delete("/api/v1/auth/api-keys/1")).status_code == 403
