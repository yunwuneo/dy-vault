import asyncio
import json
import re
from dataclasses import asdict
from datetime import UTC, datetime, timedelta
from typing import Literal
from urllib.parse import urlsplit
from weakref import WeakValueDictionary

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
from app.collectors.registry import CollectorRegistry, RequestPacer, parse_credentials
from app.db.models import Account, format_utc, parse_utc, utc_now
from app.repositories.jobs_repo import JobsRepository
from app.security.crypto import CredentialCipher, CredentialDecryptionError
from app.security.url_guard import DOUYIN_ALLOWED_DOMAINS, sanitize_and_validate_url
from app.services.event_bus import EventBus
from app.services.notifier import Notifier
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


def normalize_sec_uid(value: str) -> str:
    if value.startswith(("http://", "https://")):
        url = sanitize_and_validate_url(value, allowed_domains=DOUYIN_ALLOWED_DOMAINS)
        match = re.fullmatch(r"/user/([A-Za-z0-9_-]{1,256})/?", urlsplit(url).path)
        value = match[1] if match else ""
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,256}", value):
        raise AppError(422, "VALIDATION_ERROR", "Invalid Douyin profile identifier")
    return value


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
                self.registry.get(account.adapter_name, pacer=pacer),
            )
            self._adapters[account.id] = item
        return item[2]

    def refresh_pacers(self) -> None:
        config = self.settings.current
        for _, pacer, _ in self._adapters.values():
            pacer.update_delays(config.request_delay_min_sec, config.request_delay_max_sec)

    async def get(self, account_id: int) -> Account:
        account = await self.jobs.get(Account, account_id)
        if account is None:
            raise AppError(404, "NOT_FOUND", "Account not found")
        return account

    @staticmethod
    def require_active(account: Account) -> None:
        if account.auth_status == "active":
            return
        raise AppError(409, *AUTH_FAILURES[account.auth_status])

    def require_sync_ready(self, account: Account) -> None:
        self.require_active(account)
        if account.cooldown_until and parse_utc(account.cooldown_until) > datetime.now(UTC):
            raise AppError(429, "UPSTREAM_RATE_LIMITED", "Account is cooling down")

    async def create(self, label: str, adapter_name: str) -> Account:
        try:
            self.registry.get(adapter_name)
        except CollectorError:
            raise AppError(422, "VALIDATION_ERROR", "Unknown collector adapter") from None
        return await self.jobs.create_account(label, adapter_name=adapter_name)

    async def update(self, account: Account, **fields) -> Account:
        try:
            updated = await self.jobs.update(Account, account.id, **fields)
        except IntegrityError:
            raise AppError(
                409, "CONFLICT_ACCOUNT_DUPLICATE", "Douyin account already exists"
            ) from None
        if updated.auth_status != account.auth_status:
            self.bus.publish(
                "account.status_changed",
                {
                    "id": updated.id,
                    "account_id": updated.id,
                    "auth_status": updated.auth_status,
                    "auth_status_reason": updated.auth_status_reason,
                },
            )
        return updated

    async def patch(self, account_id: int, fields: dict) -> Account:
        if fields.get("sec_uid") is not None:
            fields["sec_uid"] = normalize_sec_uid(fields["sec_uid"])
        if "sync_scopes" in fields:
            fields["sync_scopes_json"] = json.dumps(fields.pop("sync_scopes"))
        async with self.lock(account_id):
            return await self.update(await self.get(account_id), **fields)

    async def credentials(self, account: Account) -> AccountCredentials:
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
            seconds = min(3600.0, max(60.0, error.retry_after_seconds or 0.0))
            return {
                **fields,
                "auth_status_reason": "Douyin request rate limited",
                "cooldown_until": format_utc(datetime.now(UTC) + timedelta(seconds=seconds)),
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
            return updated

    async def pause(self, account_id: int) -> Account:
        async with self.lock(account_id):
            account = await self.get(account_id)
            if account.auth_status == "unconfigured":
                raise AppError(409, *AUTH_FAILURES["unconfigured"])
            return await self.update(
                account, auth_status="paused_manual", auth_status_reason="Paused by the user"
            )

    async def trip(
        self,
        account_id: int,
        job_id: int,
        *,
        expected_credentials_updated_at: str | None,
        status: Literal["session_expired", "verification_required", "error"],
        reason: str | None = None,
    ) -> None:
        async with self.lock(account_id):
            current = await self.get(account_id)
            if current.credentials_updated_at != expected_credentials_updated_at:
                return
            updated = await self.update(
                current, auth_status=status, auth_status_reason=reason or AUTH_FAILURES[status][1]
            )
        await self._notify_probe_failure(updated, job_id)
