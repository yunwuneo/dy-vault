from __future__ import annotations

import json
import secrets
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, select, update

from app.db.models import ApiKey, AppSetting, AuthSession, format_utc, parse_utc, utc_now
from app.db.session import DatabaseManager
from app.security.auth import ApiKeyRecord, SessionRecord

_PASSWORD_SALT_KEY = "_auth_password_salt"
_USAGE_WRITE_INTERVAL = timedelta(minutes=5)


def _session_record(row: AuthSession) -> SessionRecord:
    return SessionRecord(
        row.id,
        row.token_hash_sha256,
        row.password_fingerprint,
        parse_utc(row.expires_at),
        parse_utc(row.revoked_at) if row.revoked_at else None,
    )


def _api_key_record(row: ApiKey) -> ApiKeyRecord:
    return ApiKeyRecord(
        row.id,
        row.key_hash_sha256,
        row.key_prefix,
        parse_utc(row.revoked_at) if row.revoked_at else None,
    )


class SqlSessionStore:
    def __init__(self, db: DatabaseManager, *, ttl_days: int = 14) -> None:
        self.db = db
        self._ttl = timedelta(days=ttl_days)

    async def password_salt(self) -> bytes:
        # The salt is public. A stable per-installation salt keeps plaintext-configured
        # sessions valid across restarts while a password change changes the fingerprint.
        async with self.db.write_transaction() as session:
            row = await session.get(AppSetting, _PASSWORD_SALT_KEY)
            if row is None:
                salt = secrets.token_bytes(16)
                session.add(AppSetting(key=_PASSWORD_SALT_KEY, value_json=json.dumps(salt.hex())))
            else:
                salt = bytes.fromhex(json.loads(row.value_json))
                if len(salt) != 16:
                    raise ValueError("Invalid persisted administrator password salt")
            return salt

    async def create(
        self,
        token_hash_sha256: str,
        password_fingerprint: str,
        *,
        expires_at: datetime | None = None,
    ) -> SessionRecord:
        now = datetime.now(UTC)
        async with self.db.write_transaction() as session:
            row = AuthSession(
                token_hash_sha256=token_hash_sha256,
                password_fingerprint=password_fingerprint,
                created_at=format_utc(now),
                last_seen_at=format_utc(now),
                expires_at=format_utc(expires_at if expires_at is not None else now + self._ttl),
            )
            session.add(row)
            await session.flush()
            return _session_record(row)

    async def get_by_token_hash(self, token_hash_sha256: str) -> SessionRecord | None:
        now = datetime.now(UTC)
        cutoff = format_utc(now - _USAGE_WRITE_INTERVAL)
        async with self.db.read_session() as session:
            row = await session.scalar(
                select(AuthSession).where(
                    AuthSession.token_hash_sha256 == token_hash_sha256,
                )
            )
            if row is None or row.revoked_at is not None:
                return None
            record = _session_record(row)
            expires_at = row.expires_at
            if record.expires_at > now and row.last_seen_at >= cutoff:
                return record
        async with self.db.write_transaction() as session:
            if record.expires_at <= now:
                await session.execute(
                    delete(AuthSession).where(
                        AuthSession.id == record.id,
                        AuthSession.expires_at == expires_at,
                    )
                )
                return None
            await session.execute(
                update(AuthSession)
                .where(
                    AuthSession.id == record.id,
                    AuthSession.revoked_at.is_(None),
                    AuthSession.last_seen_at < cutoff,
                )
                .values(last_seen_at=format_utc(now))
            )
        return record

    async def revoke(self, session_id: int) -> bool:
        async with self.db.write_transaction() as session:
            result = await session.execute(
                update(AuthSession)
                .where(
                    AuthSession.id == session_id,
                    AuthSession.revoked_at.is_(None),
                )
                .values(revoked_at=utc_now())
            )
            return bool(result.rowcount)

    async def purge_expired(self) -> int:
        async with self.db.write_transaction() as session:
            result = await session.execute(
                delete(AuthSession).where(AuthSession.expires_at <= utc_now())
            )
            return result.rowcount


class SqlApiKeyStore:
    def __init__(self, db: DatabaseManager) -> None:
        self.db = db

    async def create(self, name: str, key_prefix: str, key_hash_sha256: str) -> ApiKeyRecord:
        async with self.db.write_transaction() as session:
            row = ApiKey(name=name, key_prefix=key_prefix, key_hash_sha256=key_hash_sha256)
            session.add(row)
            await session.flush()
            return _api_key_record(row)

    async def get_by_key_hash(self, key_hash_sha256: str) -> ApiKeyRecord | None:
        now = datetime.now(UTC)
        cutoff = format_utc(now - _USAGE_WRITE_INTERVAL)
        async with self.db.read_session() as session:
            row = await session.scalar(
                select(ApiKey).where(
                    ApiKey.key_hash_sha256 == key_hash_sha256,
                    ApiKey.revoked_at.is_(None),
                )
            )
            if row is None:
                return None
            record = _api_key_record(row)
            if row.last_used_at is not None and row.last_used_at >= cutoff:
                return record
        async with self.db.write_transaction() as session:
            await session.execute(
                update(ApiKey)
                .where(
                    ApiKey.id == record.id,
                    ApiKey.revoked_at.is_(None),
                    (ApiKey.last_used_at.is_(None) | (ApiKey.last_used_at < cutoff)),
                )
                .values(last_used_at=format_utc(now))
            )
        return record

    async def revoke(self, key_id: int) -> bool:
        async with self.db.write_transaction() as session:
            result = await session.execute(
                update(ApiKey)
                .where(
                    ApiKey.id == key_id,
                    ApiKey.revoked_at.is_(None),
                )
                .values(revoked_at=utc_now())
            )
            return bool(result.rowcount)
