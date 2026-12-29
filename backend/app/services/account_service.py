import asyncio
import json
import math
import re
from dataclasses import asdict
from datetime import UTC, datetime
from typing import Literal
from urllib.parse import urlsplit
from weakref import WeakValueDictionary

from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError

from app.api.errors import AppError
from app.collectors.base import AccountCredentials, CollectorAdapter
from app.collectors.errors import (
    CollectorError,
    CookieParseError,
    RateLimitedError,
    SessionExpiredError,
    VerificationRequiredError,
)
from app.collectors.identifiers import validate_sec_uid
from app.collectors.pacer import CompositeRequestPacer, RequestPacer
from app.collectors.registry import CollectorRegistry, parse_credentials
from app.db.models import (
    Account,
    Collection,
    Creator,
    DownloadTask,
    ImportBatch,
    NotificationChannel,
    SyncCursor,
    SyncJob,
    WorkInteraction,
    WorkRelation,
    format_utc,
    parse_utc,
    utc_now,
)
from app.repositories.jobs_repo import JobsRepository
from app.security.crypto import CredentialCipher, CredentialDecryptionError
from app.security.url_guard import DOUYIN_ALLOWED_DOMAINS, sanitize_and_validate_url
from app.services.event_bus import EventBus
from app.services.notifier import Notifier
from app.services.quiet_hours import (
    DEFAULT_TZ_OFFSET_MINUTES,
    parse_quiet_hours_json,
    serialize_quiet_hours,
    validate_quiet_hours_policy,
    validate_quiet_windows,
    validate_tz_offset_minutes,
)
from app.services.runtime_settings import SettingsStore

AUTH_FAILURES = {
    "unconfigured": ("ACCOUNT_UNCONFIGURED", "Import Douyin credentials first"),
    "session_expired": ("ACCOUNT_SESSION_EXPIRED", "Douyin session expired. Update credentials"),
    "verification_required": (
        "ACCOUNT_VERIFICATION_REQUIRED",
        "Complete Douyin verification manually and resume",
    ),
    "paused_manual": ("ACCOUNT_PAUSED", "Resume the account before starting a sync"),
    "error": ("ACCOUNT_ERROR", "Check the account session or reimport credentials"),
}


ACCOUNT_REFERENCE_MODELS = (
    (WorkRelation, WorkRelation.account_id), (WorkInteraction, WorkInteraction.account_id),
    (Collection, Collection.account_id),
    (SyncCursor, SyncCursor.account_id), (SyncJob, SyncJob.account_id),
    (DownloadTask, DownloadTask.account_id), (NotificationChannel, NotificationChannel.account_id),
    (Creator, Creator.account_id), (ImportBatch, ImportBatch.target_account_id),
)


def account_reference_counts(account_ids: list[int]):
    counts = [
        select(fk.label("account_id"), func.count().label(model.__tablename__))
        .where(fk.in_(account_ids))
        .group_by(fk)
        .subquery()
        for model, fk in ACCOUNT_REFERENCE_MODELS
    ]
    query = select(Account.id, *(list(count.c)[1] for count in counts))
    for count in counts:
        query = query.outerjoin(count, count.c.account_id == Account.id)
    return query.where(Account.id.in_(account_ids))


def account_by_id(account: Account | None) -> Account:
    if account is None:
        raise AppError(404, "NOT_FOUND", "Account not found")
    return account


def normalize_sec_uid(value: str) -> str:
    if value.startswith(("http://", "https://")):
        url = sanitize_and_validate_url(value, allowed_domains=DOUYIN_ALLOWED_DOMAINS)
        match = re.fullmatch(r"/user/([A-Za-z0-9_-]{1,256})/?", urlsplit(url).path)
        value = match[1] if match else ""
    try:
        return validate_sec_uid(value)
    except ValueError:
        raise AppError(422, "VALIDATION_ERROR", "Invalid Douyin profile identifier") from None


class AccountService:
    def __init__(
        self,
        jobs: JobsRepository,
        cipher: CredentialCipher,
        registry: CollectorRegistry,
        settings: SettingsStore,
        bus: EventBus,
        notifier: Notifier,
    ):
        self.jobs = jobs
        self.cipher = cipher
        self.registry = registry
        self.settings = settings
        self.bus = bus
        self.notifier = notifier
        self.locks = WeakValueDictionary[int, asyncio.Lock]()
        config = settings.current
        self._global_pacer = RequestPacer(
            config.global_request_delay_min_sec, config.global_request_delay_max_sec
        )
        self._adapters: dict[int, tuple[str, RequestPacer, CollectorAdapter]] = {}

    def lock(self, account_id: int) -> asyncio.Lock:
        return self.locks.setdefault(account_id, asyncio.Lock())

    def adapter(self, account: Account) -> CollectorAdapter:
        item = self._adapters.get(account.id)
        if item is None or item[0] != account.adapter_name:
            config = self.settings.current
            pacer = RequestPacer(config.request_delay_min_sec, config.request_delay_max_sec)
            item = (
                account.adapter_name,
                pacer,
                self.registry.get(account.adapter_name, pacer=CompositeRequestPacer(pacer, self._global_pacer)),
            )
            self._adapters[account.id] = item
        return item[2]

    def refresh_pacers(self) -> None:
        config = self.settings.current
        self._global_pacer.update_delays(
            config.global_request_delay_min_sec, config.global_request_delay_max_sec
        )
        for _, pacer, _ in self._adapters.values():
            pacer.update_delays(config.request_delay_min_sec, config.request_delay_max_sec)

    def reset_pacer_backoff(self, account_id: int) -> None:
        if item := self._adapters.get(account_id):
            item[1].reset_backoff()

    async def close(self) -> None:
        adapters = list(self._adapters.values())
        self._adapters.clear()
        for _, _, adapter in adapters:
            aclose = getattr(adapter, "aclose", None)
            if callable(aclose):
                await aclose()

    async def get(self, account_id: int) -> Account:
        return account_by_id(await self.jobs.get(Account, account_id))

    @staticmethod
    def require_unarchived(account: Account) -> None:
        if account.archived_at is not None:
            raise AppError(409, "ACCOUNT_ARCHIVED", "The account is archived")

    @staticmethod
    def require_active(account: Account) -> None:
        AccountService.require_unarchived(account)
        if account.auth_status == "active":
            return
        raise AppError(409, *AUTH_FAILURES[account.auth_status])

    def require_sync_ready(self, account: Account) -> None:
        self.require_active(account)
        if account.cooldown_until:
            remaining = (parse_utc(account.cooldown_until) - datetime.now(UTC)).total_seconds()
            if remaining > 0:
                raise AppError(429, "UPSTREAM_RATE_LIMITED", "Account is cooling down",
                               headers={"Retry-After": str(math.ceil(remaining))})

    async def _duplicate(self, sec_uid: str | None) -> AppError:
        async with self.jobs.db.read_session() as session:
            existing = await session.scalar(
                select(Account).where(Account.platform == "douyin", Account.sec_uid == sec_uid)
            ) if sec_uid is not None else None
        return AppError(
            409, "CONFLICT_ACCOUNT_DUPLICATE", "Douyin account already exists",
            {"existing_account_id": existing.id, "archived": existing.archived_at is not None}
            if existing is not None else None,
        )

    async def create(self, label: str, adapter_name: str, **fields) -> Account:
        try:
            self.registry.get(adapter_name)
        except CollectorError:
            raise AppError(422, "VALIDATION_ERROR", "Unknown collector adapter") from None
        if fields.get("sec_uid") is not None:
            fields["sec_uid"] = normalize_sec_uid(fields["sec_uid"])
        if "sync_scopes" in fields:
            fields["sync_scopes_json"] = json.dumps(fields.pop("sync_scopes"))
        raw_enabled = fields.pop("quiet_hours_enabled", False)
        if not isinstance(raw_enabled, bool):
            raise AppError(422, "VALIDATION_ERROR", "quiet_hours_enabled must be a boolean")
        raw_windows = fields.pop("quiet_hours", ())
        raw_tz_offset = fields.pop("quiet_hours_tz_offset_minutes", DEFAULT_TZ_OFFSET_MINUTES)
        try:
            windows = validate_quiet_windows(raw_windows)
            validate_quiet_hours_policy(raw_enabled, windows)
            tz_offset = validate_tz_offset_minutes(raw_tz_offset)
        except ValueError as error:
            raise AppError(422, "VALIDATION_ERROR", str(error)) from None
        fields["quiet_hours_enabled"] = int(raw_enabled)
        fields["quiet_hours_json"] = serialize_quiet_hours(windows)
        fields["quiet_hours_tz_offset_minutes"] = tz_offset
        try:
            return await self.jobs.create_account(label, adapter_name=adapter_name, **fields)
        except IntegrityError:
            raise await self._duplicate(fields.get("sec_uid")) from None

    def _publish(self, account: Account) -> None:
        self.bus.publish("account.status_changed", {
            "id": account.id, "account_id": account.id, "auth_status": account.auth_status,
            "auth_status_reason": account.auth_status_reason, "archived_at": account.archived_at,
        })

    async def update(self, account: Account, **fields) -> Account:
        try:
            updated = await self.jobs.update(Account, account.id, **fields)
        except IntegrityError:
            raise await self._duplicate(fields.get("sec_uid")) from None
        if updated.auth_status != account.auth_status or updated.cooldown_until != account.cooldown_until:
            self._publish(updated)
        return updated

    async def patch(
        self, account_id: int, fields: dict, *, preserve_creator_scope: bool = False,
        sync_creators_enabled: bool | None = None,
    ) -> Account:
        fields = dict(fields)
        async with self.lock(account_id):
            account = await self.get(account_id)
            if fields.keys() - {"label"} or sync_creators_enabled is not None:
                self.require_unarchived(account)
            if fields.get("sec_uid") is not None:
                fields["sec_uid"] = normalize_sec_uid(fields["sec_uid"])
            if "sync_scopes" in fields:
                scopes = fields.pop("sync_scopes")
                if preserve_creator_scope and "creators" in json.loads(account.sync_scopes_json):
                    scopes = [*scopes, "creators"] if "creators" not in scopes else scopes
                fields["sync_scopes_json"] = json.dumps(scopes)
            elif sync_creators_enabled is not None:
                scopes = [scope for scope in json.loads(account.sync_scopes_json) if scope != "creators"]
                if sync_creators_enabled:
                    scopes.append("creators")
                fields["sync_scopes_json"] = json.dumps(scopes)
            if fields.keys() & {
                "quiet_hours_enabled",
                "quiet_hours",
                "quiet_hours_tz_offset_minutes",
            }:
                has_enabled = "quiet_hours_enabled" in fields
                if has_enabled:
                    raw_enabled = fields.pop("quiet_hours_enabled")
                    if not isinstance(raw_enabled, bool):
                        raise AppError(
                            422, "VALIDATION_ERROR", "quiet_hours_enabled must be a boolean"
                        )
                    effective_enabled = raw_enabled
                else:
                    effective_enabled = bool(account.quiet_hours_enabled)

                try:
                    if "quiet_hours" in fields:
                        effective_windows = validate_quiet_windows(fields.pop("quiet_hours"))
                        fields["quiet_hours_json"] = serialize_quiet_hours(effective_windows)
                    else:
                        effective_windows = parse_quiet_hours_json(account.quiet_hours_json)
                    validate_quiet_hours_policy(effective_enabled, effective_windows)
                    if "quiet_hours_tz_offset_minutes" in fields:
                        fields["quiet_hours_tz_offset_minutes"] = validate_tz_offset_minutes(
                            fields["quiet_hours_tz_offset_minutes"]
                        )
                except ValueError as error:
                    raise AppError(422, "VALIDATION_ERROR", str(error)) from None

                if has_enabled:
                    fields["quiet_hours_enabled"] = int(effective_enabled)
            return await self.update(account, **fields)

    async def archive(self, account_id: int, enqueue_lock: asyncio.Lock, jitter: dict) -> Account:
        async with self.lock(account_id), enqueue_lock:
            async with self.jobs.db.write_transaction() as session:
                account = account_by_id(await session.get(Account, account_id))
                if account.archived_at is not None:
                    return account
                if await session.scalar(select(SyncJob.id).where(
                    SyncJob.account_id == account_id, SyncJob.status.in_(("queued", "running")),
                ).limit(1)) is not None:
                    raise AppError(409, "CONFLICT_JOB_RUNNING", "A sync job is queued or running")
                if await session.scalar(select(ImportBatch.id).where(
                    ImportBatch.target_account_id == account_id,
                    ImportBatch.status.in_(("scanning", "queued", "running")),
                ).limit(1)) is not None:
                    raise AppError(409, "IMPORT_BATCH_ACTIVE", "A creator import is active")
                account.archived_at = account.updated_at = utc_now()
                account.sync_enabled = 0
                account.credentials_enc = account.credentials_updated_at = account.cooldown_until = None
                account.credentials_meta_json = "{}"
                account.auth_status = "unconfigured"
                account.auth_status_reason = "Account archived"
                await session.execute(update(DownloadTask).where(
                    DownloadTask.account_id == account_id, DownloadTask.next_retry_at.is_not(None),
                ).values(next_retry_at=None))
            self._adapters.pop(account_id, None)
            jitter.pop(account_id, None)
            self._publish(account)
            return account

    async def unarchive(self, account_id: int, enqueue_lock: asyncio.Lock) -> Account:
        async with self.lock(account_id), enqueue_lock:
            async with self.jobs.db.write_transaction() as session:
                account = account_by_id(await session.get(Account, account_id))
                if account.archived_at is None:
                    return account
                account.archived_at = None
                account.updated_at = utc_now()
                account.sync_enabled = 0
                account.auth_status = "unconfigured"
                account.auth_status_reason = "Restored from archive; import credentials to resume"
            self._publish(account)
            return account

    async def delete(self, account_id: int, enqueue_lock: asyncio.Lock, jitter: dict) -> None:
        async with self.lock(account_id), enqueue_lock:
            async with self.jobs.db.write_transaction() as session:
                account = account_by_id(await session.get(Account, account_id))
                row = (await session.execute(account_reference_counts([account_id]))).one()
                references = {model.__tablename__: count or 0 for (model, _), count in zip(
                    ACCOUNT_REFERENCE_MODELS, row[1:], strict=True,
                )}
                if any(references.values()):
                    raise AppError(409, "ACCOUNT_HAS_DATA", "Account has linked data", {"references": references})
                await session.delete(account)
            self._adapters.pop(account_id, None)
            jitter.pop(account_id, None)
            self.bus.publish("account.deleted", {"id": account_id, "account_id": account_id})

    async def credentials(self, account: Account) -> AccountCredentials:
        self.require_unarchived(account)
        if not account.credentials_enc:
            raise AppError(409, *AUTH_FAILURES["unconfigured"])
        try:
            payload = self.cipher.decrypt_json(account.id, account.credentials_enc)
            return AccountCredentials(
                cookie_header=payload["cookie_header"],
                cookies=payload["cookies"],
                user_agent=payload.get("user_agent"),
                sec_uid=account.sec_uid,
                uid=account.uid,
            )
        except (CredentialDecryptionError, KeyError, TypeError):
            message = "Credentials could not be decrypted. Reimport Douyin cookies"
            await self.update(account, auth_status="error", auth_status_reason=message)
            raise AppError(409, "ACCOUNT_ERROR", message) from None

    async def import_credentials(
        self,
        account_id: int,
        raw: str,
        format: str,
        user_agent: str | None,
        sec_uid: str | None,
        verify_now: bool,
    ) -> Account:
        if sec_uid is not None:
            sec_uid = normalize_sec_uid(sec_uid)
        try:
            parsed = parse_credentials(raw, format, user_agent=user_agent, sec_uid=sec_uid)
        except CookieParseError as error:
            raise AppError(
                422,
                "VALIDATION_ERROR",
                "Invalid Douyin credentials",
                {
                    "format": error.format_hint,
                    "line_number": error.line_number,
                },
            ) from None
        async with self.lock(account_id):
            account = await self.get(account_id)
            self.require_unarchived(account)
            encrypted = self.cipher.encrypt_json(
                account_id,
                {
                    **asdict(parsed.credentials),
                    "format": parsed.detected_format,
                },
            )
            # Probe the submitted credentials before replacing the previous cookie. This
            # also lets identity conflicts roll back the entire import in one transaction.
            fields = {
                "credentials_enc": encrypted,
                "credentials_meta_json": json.dumps(parsed.meta),
                "credentials_updated_at": utc_now(),
                "last_health_check_at": None,
                "auth_status": "paused_manual",
                "auth_status_reason": "Credentials saved; verify to resume",
            }
            if sec_uid is not None:
                fields["sec_uid"] = sec_uid
            if verify_now:
                proposed = AccountCredentials(
                    parsed.credentials.cookie_header,
                    parsed.credentials.cookies,
                    user_agent,
                    sec_uid or account.sec_uid,
                    account.uid,
                )
                fields.update(await self._probe(account, proposed, activate=True))
            updated = await self.update(account, **fields)
            await self._notify_probe_failure(updated)
            if updated.auth_status == "active":
                await self._on_account_recovered(updated.id)
            return updated

    async def _probe(
        self,
        account: Account,
        credentials: AccountCredentials,
        *,
        activate: bool,
    ) -> dict:
        fields = {"last_health_check_at": utc_now()}
        try:
            result = await self.adapter(account).check_session(credentials)
            if not result.valid:
                raise SessionExpiredError("Invalid session")
        except SessionExpiredError:
            status = "session_expired"
        except VerificationRequiredError:
            status = "verification_required"
        except RateLimitedError as error:
            return {
                **fields,
                "auth_status_reason": "Douyin request rate limited",
                "cooldown_until": format_utc(error.account_cooldown_until),
            }
        except CollectorError:
            status = "error"
        else:
            fields.update(
                {
                    key: value
                    for key in ("sec_uid", "uid", "nickname")
                    if (value := getattr(result, key))
                }
            )
            return {
                **fields,
                "auth_status": (
                    "paused_manual"
                    if account.auth_status == "paused_manual" and not activate
                    else "active"
                ),
                "auth_status_reason": None,
                "cooldown_until": None,
            }
        return {**fields, "auth_status": status, "auth_status_reason": AUTH_FAILURES[status][1]}

    async def _notify_probe_failure(self, account: Account, job_id: int | None = None) -> None:
        if account.auth_status not in {"session_expired", "verification_required"}:
            return
        verification = account.auth_status == "verification_required"
        code, message = AUTH_FAILURES[account.auth_status]
        await self.notifier.notify(
            "error" if verification else "warning",
            "verification" if verification else "auth",
            code,
            message,
            account_id=account.id,
            job_id=job_id,
        )

    async def check(self, account_id: int, *, resume: bool = False) -> Account:
        async with self.lock(account_id):
            account = await self.get(account_id)
            self.require_unarchived(account)
            if (
                not resume
                and account.last_health_check_at
                and (datetime.now(UTC) - parse_utc(account.last_health_check_at)).total_seconds()
                < 10
            ):
                raise AppError(
                    429, "UPSTREAM_RATE_LIMITED", "Wait before checking the session again"
                )
            try:
                credentials = await self.credentials(account)
            except AppError as error:
                if error.code == "ACCOUNT_ERROR":
                    return await self.get(account_id)
                raise
            updated = await self.update(
                account, **await self._probe(account, credentials, activate=resume)
            )
            await self._notify_probe_failure(updated)
            if updated.auth_status == "active":
                await self._on_account_recovered(updated.id)
            return updated

    async def _on_account_recovered(self, account_id: int) -> None:
        self.reset_pacer_backoff(account_id)
        await self.jobs.acknowledge_matching_events(
            account_id=account_id,
            categories=("auth", "verification"),
        )
        await self.jobs.acknowledge_matching_events(
            account_id=account_id,
            categories=("sync",),
            codes=("UPSTREAM_ERROR", "UPSTREAM_RATE_LIMITED", "INCOMPLETE_POST_PAGE"),
        )

    async def pause(self, account_id: int) -> Account:
        async with self.lock(account_id):
            account = await self.get(account_id)
            self.require_unarchived(account)
            if account.auth_status == "unconfigured":
                raise AppError(409, *AUTH_FAILURES["unconfigured"])
            return await self.update(
                account, auth_status="paused_manual", auth_status_reason="Paused by the user"
            )

    async def apply_rate_limit(
        self, account_id: int, expected_credentials_updated_at: str | None, cooldown_until: datetime,
    ) -> None:
        async with self.lock(account_id):
            current = await self.get(account_id)
            if current.archived_at is not None or current.credentials_updated_at != expected_credentials_updated_at:
                return
            until = format_utc(cooldown_until)
            if current.cooldown_until is None or parse_utc(current.cooldown_until) < cooldown_until:
                await self.update(current, cooldown_until=until)

    async def trip(
        self,
        account_id: int,
        job_id: int | None = None,
        *,
        expected_credentials_updated_at: str | None,
        status: Literal["session_expired", "verification_required", "error"],
        reason: str | None = None,
    ) -> None:
        async with self.lock(account_id):
            current = await self.get(account_id)
            if current.archived_at is not None or current.credentials_updated_at != expected_credentials_updated_at:
                return
            updated = await self.update(
                current, auth_status=status, auth_status_reason=reason or AUTH_FAILURES[status][1]
            )
        await self._notify_probe_failure(updated, job_id)
