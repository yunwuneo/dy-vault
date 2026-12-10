import json
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select

from app.api.errors import AppError, _response
from app.api.v1.common import IdPath, Protected, not_found
from app.api.v1.schemas import EventCategory, EventLevel, InputModel, RecordId
from app.db.models import NOTIFICATION_LAST_STATUSES, NotificationChannel
from app.security.auth import require_notification_manage_access
from app.security.redaction import redact_mapping, redact_text
from app.services.notification_service import (
    DEFAULT_CATEGORIES,
    DEFAULT_LEVELS,
    MAX_NOTIFICATION_BODY,
    ChannelType,
    NotificationTestResult,
)

router = APIRouter(prefix="/notification-channels", tags=["notifications"])
Manage = [Depends(require_notification_manage_access)]
type Name = Annotated[str, Field(min_length=1, max_length=128)]
type Cooldown = Annotated[int, Field(ge=0, le=86400)]


class NotificationChannelPatch(InputModel):
    name: Name = None
    enabled: bool = None
    config: dict[str, Any] | None = None
    levels: Annotated[list[EventLevel], Field(min_length=1, max_length=3)] = None
    categories: Annotated[list[EventCategory], Field(min_length=1, max_length=7)] = None
    account_id: RecordId | None = None
    cooldown_seconds: Cooldown = None

    @field_validator("levels", "categories")
    @classmethod
    def unique_filters(cls, values):
        if len(set(values)) != len(values):
            raise ValueError("Notification filters must be unique")
        return values

    @field_validator("name")
    @classmethod
    def nonblank_name(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Notification channel name is required")
        return value.strip()


class NotificationChannelCreate(NotificationChannelPatch):
    name: Name
    channel_type: ChannelType
    enabled: bool = True
    config: dict[str, Any]
    levels: Annotated[list[EventLevel], Field(min_length=1, max_length=3)] = Field(
        default_factory=lambda: list(DEFAULT_LEVELS)
    )
    categories: Annotated[list[EventCategory], Field(min_length=1, max_length=7)] = Field(
        default_factory=lambda: list(DEFAULT_CATEGORIES)
    )
    cooldown_seconds: Cooldown = 300


class NotificationChannelView(BaseModel):
    id: int
    name: str
    channel_type: ChannelType
    enabled: bool
    config_meta: dict[str, Any]
    levels: list[EventLevel]
    categories: list[EventCategory]
    account_id: int | None
    cooldown_seconds: int
    last_attempt_at: str | None
    last_sent_at: str | None
    last_status: Literal[*NOTIFICATION_LAST_STATUSES] | None
    last_error_code: str | None
    last_error: str | None
    consecutive_failures: int
    created_at: str
    updated_at: str


def _view(channel: NotificationChannel) -> NotificationChannelView:
    data = {
        key: getattr(channel, key)
        for key in NotificationChannelView.model_fields.keys()
        - {"config_meta", "levels", "categories"}
    }
    return NotificationChannelView(
        **data,
        config_meta=redact_mapping(json.loads(channel.config_meta_json)),
        levels=json.loads(channel.levels_json),
        categories=json.loads(channel.categories_json),
    )


def _fields(data: NotificationChannelPatch, *, create: bool = False) -> dict:
    fields = data.model_dump(exclude={"channel_type", "config"}, exclude_unset=not create)
    for field in ("levels", "categories"):
        if field in fields:
            fields[f"{field}_json"] = json.dumps(fields.pop(field), separators=(",", ":"))
    if "name" in fields:
        fields["name"] = redact_text(fields["name"])
    return fields


async def _get(request: Request, channel_id: int) -> NotificationChannel:
    result = await request.app.state.jobs.get(NotificationChannel, channel_id)
    if result is None:
        raise not_found("Notification channel not found")
    return result


@router.get("", dependencies=Protected)
async def list_channels(request: Request) -> list[NotificationChannelView]:
    async with request.app.state.db_manager.read_session() as session:
        rows = await session.scalars(select(NotificationChannel).order_by(NotificationChannel.id))
        return [_view(channel) for channel in rows]


@router.post("", status_code=201, dependencies=Manage)
async def create_channel(
    request: Request, data: NotificationChannelCreate
) -> NotificationChannelView:
    return _view(
        await request.app.state.notification_dispatcher.create(
            data.channel_type, data.config, **_fields(data, create=True)
        )
    )


@router.get("/{channel_id}", dependencies=Protected)
async def get_channel(request: Request, channel_id: IdPath) -> NotificationChannelView:
    return _view(await _get(request, channel_id))


@router.patch("/{channel_id}", dependencies=Manage)
async def patch_channel(
    request: Request,
    channel_id: IdPath,
    data: NotificationChannelPatch,
) -> NotificationChannelView:
    return _view(
        await request.app.state.notification_dispatcher.patch(
            channel_id, data.config, **_fields(data)
        )
    )


@router.delete("/{channel_id}", status_code=204, dependencies=Manage)
async def delete_channel(request: Request, channel_id: IdPath) -> Response:
    await request.app.state.notification_dispatcher.delete(channel_id)
    return Response(status_code=204)


@router.post("/{channel_id}/test", dependencies=Manage)
async def test_channel(request: Request, channel_id: IdPath) -> NotificationTestResult:
    return await request.app.state.notification_dispatcher.test(channel_id)


class NotificationRequestMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        prefix = "/api/v1/notification-channels"
        path = scope.get("path", "")
        root = scope.get("root_path", "")
        if root and path.startswith(root + "/"):
            path = path[len(root) :]
        if scope["type"] != "http" or not (path == prefix or path.startswith(prefix + "/")):
            await self.app(scope, receive, send)
            return

        async def send_no_store(message):
            if message["type"] == "http.response.start":
                message["headers"] = [
                    (key, value)
                    for key, value in message.get("headers", [])
                    if key.lower() != b"cache-control"
                ] + [(b"cache-control", b"no-store")]
            await send(message)

        receive_body = receive
        if scope["method"] in {"POST", "PATCH"} and not path.rstrip("/").endswith("/test"):
            request = Request(scope, receive=receive)
            declared = request.headers.get("content-length", "")
            too_large = declared.isdecimal() and (
                len(declared) > 12 or int(declared) > MAX_NOTIFICATION_BODY
            )
            body = bytearray()
            while not too_large:
                message = await receive()
                if message["type"] == "http.disconnect":
                    return
                chunk = message.get("body", b"")
                if len(body) + len(chunk) > MAX_NOTIFICATION_BODY:
                    too_large = True
                    break
                body.extend(chunk)
                if not message.get("more_body", False):
                    break
            if too_large:
                error = AppError(
                    413, "VALIDATION_ERROR", "Notification channel request exceeds 64 KiB"
                )
                await _response(error)(scope, receive, send_no_store)
                return

            replayed = False

            async def receive_body():
                nonlocal replayed
                if not replayed:
                    replayed = True
                    return {"type": "http.request", "body": bytes(body), "more_body": False}
                return await receive()

        await self.app(scope, receive_body, send_no_store)
