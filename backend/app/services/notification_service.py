import asyncio
import base64
import hashlib
import hmac
import json
import logging
import random
import re
import ssl
from collections import OrderedDict, deque
from contextlib import suppress
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Annotated, Any, Literal
from urllib.parse import urlsplit, urlunsplit
from weakref import WeakValueDictionary

import httpx
from pydantic import AfterValidator, BaseModel, ConfigDict, Field, SecretStr, ValidationError
from sqlalchemy import func, select

from app.api.errors import AppError
from app.db.models import NOTIFICATION_CHANNEL_TYPES, Account, NotificationChannel, utc_now
from app.repositories.jobs_repo import JobsRepository, _apply_fields
from app.security.crypto import (
    CredentialCipher,
    CredentialDecryptionError,
    notification_channel_aad,
)
from app.security.redaction import redact_mapping, redact_text
from app.security.url_guard import (
    MAX_NOTIFICATION_CHANNELS,
    OutboundUrlPolicy,
    build_notification_async_client,
    sanitize_notification_url,
)

logger = logging.getLogger(__name__)
MAX_NOTIFICATION_BODY = 64 * 1024
DEFAULT_LEVELS = ("warning", "error")
DEFAULT_CATEGORIES = ("auth", "verification", "sync", "download")
type ChannelType = Literal[*NOTIFICATION_CHANNEL_TYPES]
type MessageThreadId = Annotated[int, Field(ge=1, lt=2**63)]


def _pattern(expression: str):
    def validate(secret: SecretStr) -> SecretStr:
        if re.fullmatch(expression, secret.get_secret_value()) is None:
            raise ValueError("Invalid notification configuration field")
        return secret

    return AfterValidator(validate)


def _header_value(secret: SecretStr) -> SecretStr:
    value = secret.get_secret_value()
    if (
        value != value.strip()
        or not value.isascii()
        or any(not character.isprintable() for character in value)
    ):
        raise ValueError("Invalid HTTP header value")
    return secret


def _http_url(secret: SecretStr, *, base: bool = False) -> SecretStr:
    value = secret.get_secret_value()
    try:
        url = urlsplit(value)
        if (
            url.scheme not in {"http", "https"}
            or not url.hostname
            or url.username is not None
            or url.password is not None
            or url.netloc.endswith(":")
            or "\\" in value
            or any(c.isspace() or not c.isprintable() for c in value)
            or base
            and ("?" in value or "#" in value)
            or url.port == 0
        ):
            raise ValueError
    except ValueError:
        raise ValueError("Invalid notification URL") from None
    return secret


def _base_url(secret: SecretStr) -> SecretStr:
    return _http_url(secret, base=True)


type Endpoint = Annotated[
    SecretStr, Field(min_length=1, max_length=2048), AfterValidator(_http_url)
]
type BaseEndpoint = Annotated[
    SecretStr, Field(min_length=1, max_length=1024), AfterValidator(_base_url)
]


class ChannelConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True, strict=True)

    def plaintext(self) -> dict[str, Any]:
        return {
            field: value.get_secret_value() if isinstance(value, SecretStr) else value
            for field in type(self).model_fields
            if (value := getattr(self, field)) is not None
        }


class WebhookConfig(ChannelConfig):
    url: Endpoint
    signing_secret: Annotated[SecretStr, Field(min_length=1, max_length=512)] | None = None
    authorization: (
        Annotated[SecretStr, Field(min_length=1, max_length=1024), AfterValidator(_header_value)]
        | None
    ) = None


class BarkConfig(ChannelConfig):
    device_key: Annotated[SecretStr, _pattern(r"[A-Za-z0-9_-]{1,256}")]
    server_url: BaseEndpoint = SecretStr("https://api.day.app")
    group: Annotated[SecretStr, Field(max_length=64)] = SecretStr("dy-vault")
    sound: Annotated[SecretStr, Field(max_length=64)] | None = None
    icon: Annotated[Endpoint, _pattern(r"https://.+")] | None = None
    level: Annotated[SecretStr, _pattern(r"active|timeSensitive|passive|critical")] | None = None


class TelegramConfig(ChannelConfig):
    bot_token: Annotated[SecretStr, _pattern(r"[0-9]{5,20}:[A-Za-z0-9_-]{20,128}")]
    chat_id: Annotated[SecretStr, _pattern(r"(?:-?[0-9]{1,32}|@[A-Za-z0-9_]{5,64})")]
    api_base_url: BaseEndpoint = SecretStr("https://api.telegram.org")
    message_thread_id: MessageThreadId | None = None
    disable_notification: bool = False


class FeishuConfig(ChannelConfig):
    webhook_url: Endpoint
    signing_secret: Annotated[SecretStr, Field(min_length=1, max_length=256)] | None = None


class WecomConfig(ChannelConfig):
    webhook_url: Endpoint


_CONFIGS = {
    "webhook": WebhookConfig,
    "bark": BarkConfig,
    "telegram": TelegramConfig,
    "feishu": FeishuConfig,
    "wecom": WecomConfig,
}
_TARGET_FIELDS = {
    "webhook": "url", "bark": "server_url", "telegram": "api_base_url",
    "feishu": "webhook_url", "wecom": "webhook_url",
}
_REQUIRED = {
    kind: frozenset(key for key, field in model.model_fields.items() if field.is_required())
    for kind, model in _CONFIGS.items()
}
_CLEARABLE = {"webhook": {"signing_secret", "authorization"}, "feishu": {"signing_secret"}}
_ERRORS = {
    "NOTIFICATION_SSRF_BLOCKED": "Destination is blocked by the outbound URL policy",
    "NOTIFICATION_TIMEOUT": "Notification delivery timed out",
    "NOTIFICATION_CONNECT_ERROR": "Could not connect to the notification provider",
    "NOTIFICATION_TLS_ERROR": "TLS verification or negotiation failed",
    "NOTIFICATION_REDIRECT_BLOCKED": "Notification provider returned a redirect",
    "NOTIFICATION_HTTP_ERROR": "Notification provider returned an HTTP error",
    "NOTIFICATION_PROVIDER_ERROR": "Notification provider rejected the message",
    "NOTIFICATION_CONFIG_ERROR": "Notification channel configuration is invalid",
}


def _invalid_config() -> AppError:
    return AppError(422, "VALIDATION_ERROR", "Invalid notification channel configuration")


def _corrupt_config() -> AppError:
    return AppError(
        409, "CHANNEL_CONFIG_CORRUPT", "Notification channel configuration could not be decrypted"
    )


def _parse_config(kind: str, fields: dict[str, Any]) -> dict[str, Any]:
    try:
        return _CONFIGS[kind].model_validate(fields).plaintext()
    except ValidationError:
        raise _invalid_config() from None


def _merge_config(kind: str, existing: dict[str, Any], changes: dict[str, Any]) -> dict[str, Any]:
    fields = dict(existing)
    changes = dict(changes)
    for field in _CLEARABLE.get(kind, ()):
        clear = changes.pop(f"clear_{field}", False)
        if type(clear) is not bool:
            raise _invalid_config()
        if clear:
            if changes.get(field) not in (None, ""):
                raise _invalid_config()
            fields.pop(field, None)
            changes.pop(field, None)
        elif changes.get(field) is None:
            changes.pop(field, None)
    for field, value in changes.items():
        if field not in _CONFIGS[kind].model_fields:
            raise _invalid_config()
        if value == "" and field not in {"message_thread_id", "disable_notification"}:
            continue
        fields[field] = value
    return _parse_config(kind, fields)


def _endpoint(base: str, suffix: str) -> str:
    parts = urlsplit(base)
    return urlunsplit((parts.scheme, parts.netloc, parts.path.rstrip("/") + suffix, "", ""))


def _event_text(event: dict) -> str:
    prefix = f"[dy-vault] {event['level'].upper()} · {event['code']}"
    if account := event.get("account_label"):
        prefix += f" · {account}"
    return f"{prefix}\n{event['message']}"


def _request_parts(
    kind: str,
    config: dict,
    event: dict,
    *,
    is_test: bool,
    suppressed: int,
) -> tuple[str, dict[str, str], bytes]:
    headers = {"Content-Type": "application/json", "Accept-Encoding": "identity"}
    timestamp = str(int(datetime.now(UTC).timestamp()))
    text = _event_text(event)
    merged = f"\n{suppressed} similar notifications merged" if suppressed else ""
    match kind:
        case "webhook":
            url = config["url"]
            payload = {
                "schema_version": 1,
                "is_test": is_test,
                "sent_at": utc_now(),
                "event": {
                    **event,
                    "message": event["message"] + merged,
                }
                if suppressed
                else event,
            }
        case "bark":
            url = _endpoint(config["server_url"], "/push")
            payload = {"title": "dy-vault", "body": text + merged}
            payload.update(
                {
                    key: config[key]
                    for key in ("device_key", "group", "sound", "icon", "level")
                    if key in config
                }
            )
        case "telegram":
            url = _endpoint(config["api_base_url"], f"/bot{config['bot_token']}/sendMessage")
            payload = {
                "chat_id": config["chat_id"],
                "text": text[: 4096 - len(merged)] + merged,
                "disable_web_page_preview": True,
                "disable_notification": config["disable_notification"],
            }
            if "message_thread_id" in config:
                payload["message_thread_id"] = config["message_thread_id"]
        case "feishu":
            url = config["webhook_url"]
            payload = {"msg_type": "text", "content": {"text": text + merged}}
            if secret := config.get("signing_secret"):
                key = f"{timestamp}\n{secret}".encode()
                payload["timestamp"] = timestamp
                payload["sign"] = base64.b64encode(hmac.digest(key, b"", "sha256")).decode("ascii")
        case "wecom":
            url = config["webhook_url"]
            limit = 2048 - len(merged.encode())
            content = text.encode()[:limit].decode("utf-8", errors="ignore") + merged
            payload = {"msgtype": "text", "text": {"content": content}}
        case _:
            raise ValueError("Unknown notification channel type")
    body = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode()
    if kind == "webhook":
        if secret := config.get("signing_secret"):
            signature = hmac.new(secret.encode(), timestamp.encode() + b"." + body, hashlib.sha256)
            headers["X-Dy-Vault-Timestamp"] = timestamp
            headers["X-Dy-Vault-Event-Id"] = str(event["id"])
            headers["X-Dy-Vault-Signature"] = "sha256=" + signature.hexdigest()
        if authorization := config.get("authorization"):
            headers["Authorization"] = authorization
    return url, headers, body


@dataclass(frozen=True)
class Delivery:
    error_code: str | None = None
    transient: bool = False

    @property
    def ok(self) -> bool:
        return self.error_code is None

    @property
    def message(self) -> str:
        return _ERRORS[self.error_code] if self.error_code else "Notification sent"


class NotificationTestResult(BaseModel):
    ok: bool
    error_code: str | None = None
    message: str
    sent_at: str | None = None


def _provider_ok(kind: str, payload: object) -> bool:
    if not isinstance(payload, dict):
        return False
    if kind == "telegram":
        return payload.get("ok") is True
    field = {"bark": "code", "feishu": "code", "wecom": "errcode"}[kind]
    value = payload.get(field, payload.get("StatusCode") if kind == "feishu" else None)
    return type(value) is int and value == (200 if kind == "bark" else 0)


def _is_tls_error(error: BaseException) -> bool:
    while error is not None:
        if isinstance(error, ssl.SSLError):
            return True
        error = error.__cause__
    return False


async def _provider_reply(response: httpx.Response, kind: str) -> Delivery:
    if response.headers.get("content-encoding", "identity").lower() != "identity":
        return Delivery("NOTIFICATION_PROVIDER_ERROR")
    declared = response.headers.get("content-length")
    if declared and (
        not declared.isdecimal() or len(declared) > 8 or int(declared) > MAX_NOTIFICATION_BODY
    ):
        return Delivery("NOTIFICATION_PROVIDER_ERROR")
    body = bytearray()
    async for chunk in response.aiter_bytes():
        if len(body) + len(chunk) > MAX_NOTIFICATION_BODY:
            return Delivery("NOTIFICATION_PROVIDER_ERROR")
        body.extend(chunk)
    try:
        if _provider_ok(kind, json.loads(body)):
            return Delivery()
    except (ValueError, RecursionError):
        pass
    return Delivery("NOTIFICATION_PROVIDER_ERROR")


class NotificationDispatcher:
    def __init__(
        self,
        jobs: JobsRepository,
        cipher: CredentialCipher,
        policy: OutboundUrlPolicy,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ):
        self.jobs = jobs
        self.cipher = cipher
        self.policy = policy
        self.client = build_notification_async_client(policy, transport=transport)
        self._queue: asyncio.Queue[dict] = asyncio.Queue(maxsize=256)
        self._worker: asyncio.Task | None = None
        self._channel_queues: dict[int, deque[tuple[NotificationChannel, int, dict]]] = {}
        self._channel_tasks: dict[int, asyncio.Task[None]] = {}
        self._deliveries: set[asyncio.Task[None]] = set()
        self._channel_locks: WeakValueDictionary[int, asyncio.Lock] = WeakValueDictionary()
        self._cooldowns: OrderedDict[tuple, tuple[float, int]] = OrderedDict()
        self._test_until: dict[int, float] = {}
        self._revisions: dict[int, int] = {}
        self._sequence = 0
        self._dropped = 0

    def start(self) -> None:
        self._worker = asyncio.create_task(self._consume())

    async def close(self) -> None:
        if self._worker is not None:
            worker, self._worker = self._worker, None
            worker.cancel()
            with suppress(asyncio.CancelledError):
                await worker
        deliveries = tuple(self._deliveries)
        for task in deliveries:
            task.cancel()
        await asyncio.gather(*deliveries, return_exceptions=True)
        self._channel_queues.clear()
        self._channel_tasks.clear()
        while not self._queue.empty():
            self._queue.get_nowait()
            self._queue.task_done()
        await self.client.aclose()

    def enqueue(self, snapshot: dict) -> None:
        if self._worker is None:
            return
        try:
            self._queue.put_nowait(snapshot)
        except asyncio.QueueFull:
            self._drop()

    def _drop(self) -> None:
        self._dropped += 1
        if self._dropped & (self._dropped - 1) == 0:
            logger.warning("Notification queue full. Dropped events: %d", self._dropped)

    def _invalidate(self, channel_id: int, *, deleted: bool = False) -> None:
        self._sequence += 1
        self._test_until.pop(channel_id, None)
        if deleted:
            self._revisions.pop(channel_id, None)
            self._channel_queues.pop(channel_id, None)
            if worker := self._channel_tasks.pop(channel_id, None):
                worker.cancel()
        else:
            self._revisions[channel_id] = self._sequence
            if pending := self._channel_queues.get(channel_id):
                pending.clear()
        for key in list(self._cooldowns):
            if key[0] == channel_id:
                del self._cooldowns[key]

    async def _consume(self) -> None:
        while True:
            event = await self._queue.get()
            try:
                revisions = self._revisions.copy()
                async with self.jobs.db.read_session() as session:
                    channels = list(
                        await session.scalars(
                            select(NotificationChannel)
                            .where(NotificationChannel.enabled == 1)
                            .order_by(NotificationChannel.id)
                        )
                    )
                    matches = [
                        (channel, revisions.get(channel.id, 0))
                        for channel in channels
                        if event["level"] in json.loads(channel.levels_json)
                        and event["category"] in json.loads(channel.categories_json)
                        and (
                            channel.account_id is None or channel.account_id == event["account_id"]
                        )
                    ]
                for channel, revision in matches:
                    if self._revisions.get(channel.id, 0) == revision:
                        self._enqueue_channel(channel, revision, event)
            except Exception as error:
                logger.warning("Notification dispatch failed (%s)", type(error).__name__)
            finally:
                self._queue.task_done()

    def _enqueue_channel(self, channel: NotificationChannel, revision: int, event: dict) -> None:
        channel_id = channel.id
        pending = self._channel_queues.get(channel_id)
        if pending is None:
            pending = self._channel_queues[channel_id] = deque()
            worker = asyncio.create_task(self._consume_channel(channel_id, pending))
            self._channel_tasks[channel_id] = worker
            self._deliveries.add(worker)
            worker.add_done_callback(self._deliveries.discard)
        if len(pending) >= self._queue.maxsize:
            self._drop()
            return
        pending.append((channel, revision, event))

    async def _consume_channel(
        self, channel_id: int, pending: deque[tuple[NotificationChannel, int, dict]],
    ) -> None:
        try:
            while pending:
                try:
                    await self._dispatch(*pending.popleft())
                except Exception as error:
                    logger.warning("Notification dispatch failed (%s)", type(error).__name__)
        finally:
            self._channel_queues.pop(channel_id, None)
            self._channel_tasks.pop(channel_id, None)

    async def _dispatch(
        self, channel: NotificationChannel, revision: int, event: dict
    ) -> None:
        key = (channel.id, event["account_id"], event["category"], event["code"])
        async with self._channel_locks.setdefault(channel.id, asyncio.Lock()):
            if self._revisions.get(channel.id, 0) != revision:
                return
            current = await self.jobs.get(NotificationChannel, channel.id)
            if (
                self._revisions.get(channel.id, 0) != revision or current is None
                or not current.enabled or current.config_enc != channel.config_enc
            ):
                return
            loop = asyncio.get_running_loop()
            expires, suppressed = self._cooldowns.get(key, (0, 0))
            if loop.time() < expires:
                self._cooldowns[key] = (expires, suppressed + 1)
                self._cooldowns.move_to_end(key)
                return
            result, attempted_at = await self._deliver(channel, event, suppressed=suppressed)
            if result.transient:
                await asyncio.sleep(random.uniform(1.5, 2.5))
                if self._revisions.get(channel.id, 0) != revision:
                    return
                result, attempted_at = await self._deliver(channel, event, suppressed=suppressed)
            if self._revisions.get(channel.id, 0) != revision:
                return
            seconds = channel.cooldown_seconds if result.ok else 30
            self._cooldowns[key] = (loop.time() + seconds, 0 if result.ok else suppressed)
            self._cooldowns.move_to_end(key)
            if len(self._cooldowns) > 4096:
                self._cooldowns.popitem(last=False)
            await self._record(channel, attempted_at, result, revision)

    def _decrypt(self, channel: NotificationChannel) -> dict:
        if channel.config_enc is None:
            raise _corrupt_config()
        try:
            raw = self.cipher.decrypt_json_with_aad(
                notification_channel_aad(channel.id), channel.config_enc
            )
            if not isinstance(raw, dict):
                raise CredentialDecryptionError
            return _parse_config(channel.channel_type, raw)
        except (CredentialDecryptionError, AppError):
            raise _corrupt_config() from None

    async def _deliver(
        self,
        channel: NotificationChannel,
        event: dict,
        *,
        config: dict | None = None,
        is_test: bool = False,
        suppressed: int = 0,
    ) -> tuple[Delivery, str]:
        at = utc_now()
        try:
            config = self._decrypt(channel) if config is None else config
            url, headers, body = _request_parts(
                channel.channel_type, config, event, is_test=is_test, suppressed=suppressed
            )
            url = sanitize_notification_url(url, self.policy)
            # A raw request carries only the selected channel's headers and no shared cookies.
            request = httpx.Request("POST", url, headers=headers, content=body)
            request.extensions["timeout"] = self.client.timeout.as_dict()
            async with asyncio.timeout(15):
                response = await self.client.send(request, stream=True)
                try:
                    status = response.status_code
                    if 300 <= status < 400:
                        return Delivery("NOTIFICATION_REDIRECT_BLOCKED"), at
                    if status not in range(200, 300):
                        return Delivery(
                            "NOTIFICATION_HTTP_ERROR", status == 429 or status >= 500
                        ), at
                    if channel.channel_type == "webhook":
                        return Delivery(), at
                    if status != 200:
                        return Delivery("NOTIFICATION_HTTP_ERROR"), at
                    return await _provider_reply(response, channel.channel_type), at
                finally:
                    await response.aclose()
                    self.client.cookies.clear()
        except AppError as error:
            code = (
                "NOTIFICATION_SSRF_BLOCKED"
                if error.code == "SSRF_BLOCKED"
                else "NOTIFICATION_CONFIG_ERROR"
            )
            return Delivery(code), at
        except (TimeoutError, httpx.TimeoutException):
            return Delivery("NOTIFICATION_TIMEOUT", True), at
        except (httpx.LocalProtocolError, httpx.UnsupportedProtocol):
            return Delivery("NOTIFICATION_CONFIG_ERROR"), at
        except httpx.TransportError as error:
            if _is_tls_error(error):
                return Delivery("NOTIFICATION_TLS_ERROR"), at
            return Delivery("NOTIFICATION_CONNECT_ERROR", True), at
        except (ValueError, TypeError, KeyError, UnicodeError, httpx.InvalidURL, httpx.HTTPError):
            return Delivery("NOTIFICATION_CONFIG_ERROR"), at

    async def _record(
        self,
        channel: NotificationChannel,
        attempted_at: str,
        result: Delivery,
        revision: int,
    ) -> str | None:
        sent_at = utc_now() if result.ok else None
        async with self.jobs.db.write_transaction() as session:
            row = await session.get(NotificationChannel, channel.id)
            if (
                row is not None
                and row.config_enc == channel.config_enc
                and self._revisions.get(channel.id, 0) == revision
            ):
                row.last_attempt_at = max(row.last_attempt_at or attempted_at, attempted_at)
                if result.ok:
                    row.last_sent_at = sent_at
                row.last_status = "succeeded" if result.ok else "failed"
                row.last_error_code = result.error_code
                row.last_error = None if result.ok else result.message
                row.consecutive_failures = 0 if result.ok else row.consecutive_failures + 1
                row.updated_at = utc_now()
        return sent_at

    def _set_config(self, channel: NotificationChannel, config: dict) -> None:
        _apply_fields(
            channel,
            {
                "config_enc": self.cipher.encrypt_json_with_aad(
                    notification_channel_aad(channel.id), config
                ),
                "config_meta_json": json.dumps(
                    {
                        "configured": True,
                        **{f"has_{key}": True for key in config if isinstance(config[key], str)},
                    }
                ),
            },
        )

    @staticmethod
    async def _check_account(session, account_id: int | None) -> None:
        if account_id is None:
            return
        account = await session.get(Account, account_id)
        if account is None:
            raise AppError(404, "NOT_FOUND", "Account not found")
        if account.archived_at is not None:
            raise AppError(409, "ACCOUNT_ARCHIVED", "Account is archived")

    def _validate_target(self, kind: str, config: dict) -> None:
        sanitize_notification_url(config[_TARGET_FIELDS[kind]], self.policy)

    async def create(self, kind: str, config: dict, **fields) -> NotificationChannel:
        config = _merge_config(kind, {}, config)
        self._validate_target(kind, config)
        enabled = fields.pop("enabled")
        async with self.jobs.db.write_transaction() as session:
            if await session.scalar(select(func.count(NotificationChannel.id))) >= MAX_NOTIFICATION_CHANNELS:
                raise AppError(
                    409, "NOTIFICATION_CHANNEL_LIMIT_REACHED", "Notification channel limit reached"
                )
            await self._check_account(session, fields.get("account_id"))
            channel = NotificationChannel(channel_type=kind, enabled=0, config_enc=None)
            _apply_fields(channel, fields)
            session.add(channel)
            await session.flush()
            self._set_config(channel, config)
            channel.enabled = enabled
        return channel

    async def patch(self, channel_id: int, changes: dict | None, **fields) -> NotificationChannel:
        async def invalidate(_session):
            self._invalidate(channel_id)

        async with self.jobs.db.write_transaction(after_commit=invalidate) as session:
            channel = await session.get(NotificationChannel, channel_id)
            if channel is None:
                raise AppError(404, "NOT_FOUND", "Notification channel not found")
            if "account_id" in fields and fields["account_id"] != channel.account_id:
                await self._check_account(session, fields["account_id"])
            if changes is not None:
                self._patch_config(channel, changes)
            elif fields.get("enabled"):
                self._validate_target(channel.channel_type, self._decrypt(channel))
            _apply_fields(channel, fields)
        return channel

    def _patch_config(self, channel: NotificationChannel, changes: dict) -> None:
        kind = channel.channel_type
        if any(key in changes and changes[key] is None for key in _REQUIRED[kind]):
            raise _invalid_config()
        try:
            existing = self._decrypt(channel)
        except AppError:
            if any(not changes.get(key) for key in _REQUIRED[kind]):
                raise
            existing = {}
        merged = _merge_config(kind, existing, changes)
        self._validate_target(kind, merged)
        if merged != existing:
            self._set_config(channel, merged)

    async def delete(self, channel_id: int) -> None:
        async def invalidate(_session):
            self._invalidate(channel_id, deleted=True)

        async with self.jobs.db.write_transaction(after_commit=invalidate) as session:
            channel = await session.get(NotificationChannel, channel_id)
            if channel is None:
                raise AppError(404, "NOT_FOUND", "Notification channel not found")
            await session.delete(channel)

    async def test(self, channel_id: int) -> NotificationTestResult:
        async with self._channel_locks.setdefault(channel_id, asyncio.Lock()):
            while True:
                revision = self._revisions.get(channel_id, 0)
                async with self.jobs.db.read_session() as session:
                    channel = await session.get(NotificationChannel, channel_id)
                    if channel is None:
                        raise AppError(404, "NOT_FOUND", "Notification channel not found")
                    account = await session.get(Account, channel.account_id) if channel.account_id is not None else None
                if self._revisions.get(channel_id, 0) == revision:
                    break
            now = asyncio.get_running_loop().time()
            if now < self._test_until.get(channel_id, 0):
                raise AppError(
                    429, "NOTIFICATION_TEST_RATE_LIMITED",
                    "Wait before testing this notification channel again", headers={"Retry-After": "5"},
                )
            config = self._decrypt(channel)
            self._validate_target(channel.channel_type, config)
            event = redact_mapping(
                {
                    "id": 0,
                    "account_id": channel.account_id,
                    "account_label": redact_text(account.label) if account else None,
                    "job_id": None,
                    "work_id": None,
                    "level": "info",
                    "category": "system",
                    "code": "NOTIFICATION_TEST",
                    "message": "Test notification from dy-vault",
                    "detail": None,
                    "acknowledged_at": None,
                    "created_at": utc_now(),
                }
            )
            self._test_until[channel_id] = now + 5
            result, at = await self._deliver(channel, event, config=config, is_test=True)
            sent_at = await self._record(channel, at, result, revision)
        if result.error_code == "NOTIFICATION_SSRF_BLOCKED":
            raise AppError(403, "SSRF_BLOCKED", result.message)
        return NotificationTestResult(
            ok=result.ok, error_code=result.error_code, message=result.message, sent_at=sent_at
        )
