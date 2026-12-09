from datetime import UTC, datetime, timedelta, timezone

import httpx
from sqlalchemy import select, update

from app.config import Settings
from app.db.models import ApiKey, AuthSession, format_utc, parse_utc
from app.main import create_app
from app.repositories.auth_repo import SqlApiKeyStore, SqlSessionStore
from app.security.auth import generate_api_key, generate_session_token, hash_token_sha256


async def test_sql_auth_session_and_api_key_lifecycle(archive):
    db, _, _ = archive
    sessions = SqlSessionStore(db)
    keys = SqlApiKeyStore(db)
    future = datetime.now(timezone(timedelta(hours=-5))) + timedelta(days=1)
    record = await sessions.create("token-hash", "fingerprint", expires_at=future)
    assert record.expires_at == future and record.expires_at.tzinfo is UTC
    assert format_utc(future).endswith("Z") and len(format_utc(future)) == 27
    assert parse_utc(format_utc(future)) == future
    old_use = format_utc(datetime.now(UTC) - timedelta(hours=1))
    async with db.write_transaction() as session:
        await session.execute(
            update(AuthSession).where(AuthSession.id == record.id).values(last_seen_at=old_use)
        )
    assert await SqlSessionStore(db).get_by_token_hash("token-hash") == record
    async with db.read_session() as session:
        assert (await session.get(AuthSession, record.id)).last_seen_at > old_use
    assert await sessions.revoke(record.id)
    assert not await sessions.revoke(record.id)
    assert await sessions.get_by_token_hash("token-hash") is None
    past = datetime.now(UTC).replace(tzinfo=None) - timedelta(seconds=1)
    await sessions.create("expired-hash", "fingerprint", expires_at=past)
    assert await sessions.get_by_token_hash("expired-hash") is None
    async with db.read_session() as session:
        assert (
            await session.scalar(
                select(AuthSession).where(AuthSession.token_hash_sha256 == "expired-hash")
            )
            is None
        )
    await sessions.create("also-expired", "fingerprint", expires_at=past)
    assert await sessions.purge_expired() == 1

    key = await keys.create("Demo", "dyv_demo", "api-key-hash")
    assert await SqlApiKeyStore(db).get_by_key_hash("api-key-hash") == key
    async with db.read_session() as session:
        assert (await session.get(ApiKey, key.id)).last_used_at is not None
    assert await keys.revoke(key.id) and not await keys.revoke(key.id)
    assert await keys.get_by_key_hash("api-key-hash") is None


async def test_password_mode_persistence_and_password_rotation(tmp_path):
    options = {
        "auth_mode": "password",
        "enable_docs": True,
        "data_dir": tmp_path / "data",
        "library_dir": tmp_path / "library",
    }
    token = generate_session_token()
    key, prefix = generate_api_key()
    app = create_app(Settings(**options, admin_password="original password"))
    async with app.router.lifespan_context(app):
        await app.state.session_store.create(
            hash_token_sha256(token), app.state.password_fingerprint
        )
        api = await app.state.api_key_store.create("Client", prefix, hash_token_sha256(key))

    for password, status in (("original password", 200), ("changed password", 401)):
        restarted = create_app(Settings(**options, admin_password=password))
        async with restarted.router.lifespan_context(restarted):
            transport = httpx.ASGITransport(app=restarted)
            async with httpx.AsyncClient(
                transport=transport, base_url="http://testserver"
            ) as client:
                response = await client.get(
                    "/api/openapi.json", headers={"cookie": f"dy_vault_session={token}"}
                )
                assert response.status_code == status
                bearer = {"authorization": f"Bearer {key}"}
                assert (await client.get("/api/openapi.json", headers=bearer)).status_code == 200
                if status == 401:
                    await restarted.state.api_key_store.revoke(api.id)
                    assert (
                        await client.get("/api/openapi.json", headers=bearer)
                    ).status_code == 401
