import json
from collections import defaultdict
from datetime import UTC, datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Request, Response
from pydantic import Field, StrictBool, StrictInt, ValidationError, field_validator, model_validator
from sqlalchemy import func, select

from app.api.errors import AppError
from app.api.v1.common import IdPath, Protected, has_creator_capability, vary_capabilities
from app.api.v1.schemas import (
    AccountView,
    CredentialsMeta,
    CursorSummary,
    InputModel,
    QuietHoursWindow,
)
from app.db.models import (
    Account,
    Collection,
    CollectionItem,
    Creator,
    CreatorWork,
    SyncCursor,
    WorkRelation,
    format_utc,
)
from app.services.account_service import account_by_id, account_reference_counts
from app.services.quiet_hours import (
    DEFAULT_TZ_OFFSET_MINUTES,
    MAX_QUIET_HOURS_WINDOWS,
    MAX_TZ_OFFSET_MINUTES,
    MIN_TZ_OFFSET_MINUTES,
    evaluate_quiet_hours,
    parse_quiet_hours_json,
    validate_quiet_hours_policy,
    validate_quiet_windows,
)
from app.services.runtime_settings import MAX_DEEP_SYNC_INTERVAL_DAYS, MAX_POLL_INTERVAL_MINUTES


async def _account_scope_visibility(
    request: Request, response: Response, include_extended_scopes: bool = False,
) -> None:
    vary_capabilities(response)
    request.state.extended_account_scopes = include_extended_scopes or has_creator_capability(request)


router = APIRouter(
    prefix="/accounts", tags=["accounts"], dependencies=[*Protected, Depends(_account_scope_visibility)],
)
_LIMIT = 512 * 1024
type Label = Annotated[str, Field(min_length=1, max_length=128)]
type Scope = Literal["like", "bookmark", "collections", "creators"]


class AccountPatch(InputModel):
    label: Label = None
    sec_uid: Annotated[str, Field(max_length=2048)] | None = None
    sync_enabled: bool = None
    sync_scopes: Annotated[list[Scope], Field(max_length=4)] = None
    poll_interval_minutes: Annotated[int, Field(ge=15, le=MAX_POLL_INTERVAL_MINUTES)] = None
    deep_sync_interval_days: Annotated[int, Field(ge=1, le=MAX_DEEP_SYNC_INTERVAL_DAYS)] = None
    quiet_hours_enabled: StrictBool = None
    quiet_hours: Annotated[list[QuietHoursWindow], Field(max_length=MAX_QUIET_HOURS_WINDOWS)] = None
    quiet_hours_tz_offset_minutes: Annotated[
        StrictInt, Field(ge=MIN_TZ_OFFSET_MINUTES, le=MAX_TZ_OFFSET_MINUTES)
    ] = None

    sync_creators_enabled: bool | None = None

    @model_validator(mode="after")
    def consistent_creator_scope(self):
        if self.sync_creators_enabled is not None and "sync_scopes" in self.model_fields_set:
            if ("creators" in self.sync_scopes) != self.sync_creators_enabled:
                raise ValueError("Conflicting creator scope settings")
        return self

    @field_validator("sync_scopes")
    @classmethod
    def unique_scopes(cls, value):
        if len(value) != len(set(value)):
            raise ValueError("Duplicate scope")
        return value

    @field_validator("quiet_hours")
    @classmethod
    def valid_quiet_hours(cls, value: list[QuietHoursWindow]) -> list[QuietHoursWindow]:
        validate_quiet_windows([(window.start, window.end) for window in value])
        return value


class AccountCreate(AccountPatch):
    label: Label = "Douyin"
    adapter_name: Annotated[str, Field(min_length=1, max_length=64)] = "f2"
    sync_enabled: bool = True
    sync_scopes: Annotated[list[Scope], Field(max_length=4)] = Field(
        default_factory=lambda: ["like", "bookmark", "collections"]
    )
    poll_interval_minutes: Annotated[int, Field(ge=15, le=MAX_POLL_INTERVAL_MINUTES)] = 120
    deep_sync_interval_days: Annotated[int, Field(ge=1, le=MAX_DEEP_SYNC_INTERVAL_DAYS)] = 7
    quiet_hours_enabled: StrictBool = False
    quiet_hours: Annotated[
        list[QuietHoursWindow], Field(max_length=MAX_QUIET_HOURS_WINDOWS)
    ] = Field(default_factory=list)
    quiet_hours_tz_offset_minutes: Annotated[
        StrictInt, Field(ge=MIN_TZ_OFFSET_MINUTES, le=MAX_TZ_OFFSET_MINUTES)
    ] = DEFAULT_TZ_OFFSET_MINUTES

    @model_validator(mode="after")
    def consistent_quiet_hours(self):
        windows = validate_quiet_windows([(window.start, window.end) for window in self.quiet_hours])
        validate_quiet_hours_policy(self.quiet_hours_enabled, windows)
        return self


class CredentialsInput(InputModel):
    raw: Annotated[str, Field(min_length=1)]
    format: Literal[
        "auto", "header", "cookie_editor_json", "storage_state_json", "netscape_txt"
    ] = "auto"
    user_agent: Annotated[str, Field(max_length=1024)] | None = None
    sec_uid: Annotated[str, Field(max_length=2048)] | None = None
    verify_now: bool = True


async def _views(session, accounts: list[Account], extended: bool) -> list[AccountView]:
    if not accounts:
        return []
    ids = [account.id for account in accounts]
    cursors = defaultdict(list)
    for row in await session.scalars(
        select(SyncCursor).where(SyncCursor.account_id.in_(ids)).order_by(SyncCursor.scope_key)
    ):
        if extended or not row.scope_key.startswith("creator:"):
            cursors[row.account_id].append(CursorSummary.model_validate(row))
    ownership = select(WorkRelation.account_id, WorkRelation.work_id).where(
        WorkRelation.account_id.in_(ids)
    ).union_all(
        select(Collection.account_id, CollectionItem.work_id).join(
            CollectionItem, CollectionItem.collection_id == Collection.id,
        ).where(Collection.account_id.in_(ids)),
        select(Creator.account_id, CreatorWork.work_id).join(
            CreatorWork, CreatorWork.creator_id == Creator.id,
        ).where(Creator.account_id.in_(ids)),
    ).subquery()
    works = dict((await session.execute(select(
        ownership.c.account_id, func.count(func.distinct(ownership.c.work_id)),
    ).group_by(ownership.c.account_id))).all())
    references = {
        row.id: row for row in await session.execute(account_reference_counts(ids))
    }
    creator_counts = dict((await session.execute(select(
        Creator.account_id, func.count(),
    ).where(Creator.account_id.in_(ids), Creator.state == "active")
      .group_by(Creator.account_id))).all())
    now = datetime.now(UTC)
    result = []
    for account in accounts:
        view = AccountView.model_validate(account)
        view.credentials_meta = CredentialsMeta.model_validate_json(account.credentials_meta_json)
        scopes = json.loads(account.sync_scopes_json)
        view.sync_creators_enabled = "creators" in scopes
        view.sync_scopes = scopes if extended else [scope for scope in scopes if scope != "creators"]
        view.creators_count = creator_counts.get(account.id, 0)
        view.sync_cursors = cursors[account.id]
        view.is_archived = account.archived_at is not None
        view.works_count = works.get(account.id, 0)
        view.collections_count = references[account.id].collections or 0
        view.can_delete = not any(references[account.id][1:])
        windows = parse_quiet_hours_json(account.quiet_hours_json)
        view.quiet_hours = [QuietHoursWindow(start=window.start, end=window.end) for window in windows]
        if account.archived_at is not None:
            view.quiet_hours_active = False
            view.quiet_hours_until = None
        else:
            status = evaluate_quiet_hours(
                bool(account.quiet_hours_enabled),
                windows,
                account.quiet_hours_tz_offset_minutes,
                now,
            )
            view.quiet_hours_active = status.active
            view.quiet_hours_until = format_utc(status.until) if status.until else None
        result.append(view)
    return result


async def _account_view(request: Request, account: Account) -> AccountView:
    async with request.app.state.db_manager.read_session() as session:
        return (await _views(
            session, [account_by_id(await session.get(Account, account.id))],
            request.state.extended_account_scopes,
        ))[0]


@router.get("")
async def list_accounts(request: Request, include_archived: bool = False) -> list[AccountView]:
    statement = select(Account).order_by(Account.id)
    if not include_archived:
        statement = statement.where(Account.archived_at.is_(None))
    async with request.app.state.db_manager.read_session() as session:
        return await _views(session, list(await session.scalars(statement)), request.state.extended_account_scopes)


@router.post("", status_code=201)
async def create_account(request: Request, data: AccountCreate) -> AccountView:
    if not data.label.strip():
        raise AppError(422, "VALIDATION_ERROR", "Account label cannot be blank")
    fields = data.model_dump(exclude={"label", "adapter_name", "sync_creators_enabled"})
    if data.sync_creators_enabled and "creators" not in fields["sync_scopes"]:
        fields["sync_scopes"].append("creators")
    account = await request.app.state.accounts.create(data.label.strip(), data.adapter_name, **fields)
    return await _account_view(request, account)


@router.get("/{account_id}")
async def get_account(request: Request, account_id: IdPath) -> AccountView:
    async with request.app.state.db_manager.read_session() as session:
        return (await _views(
            session, [account_by_id(await session.get(Account, account_id))],
            request.state.extended_account_scopes,
        ))[0]


@router.post("/{account_id}/archive")
async def archive_account(request: Request, account_id: IdPath) -> AccountView:
    state = request.app.state
    account = await state.accounts.archive(account_id, state.coordinator.enqueue_lock, state.scheduler._jitter)
    return await _account_view(request, account)


@router.post("/{account_id}/unarchive")
async def unarchive_account(request: Request, account_id: IdPath) -> AccountView:
    state = request.app.state
    return await _account_view(request, await state.accounts.unarchive(account_id, state.coordinator.enqueue_lock))


@router.delete("/{account_id}", status_code=204)
async def delete_account(request: Request, account_id: IdPath) -> Response:
    state = request.app.state
    await state.accounts.delete(account_id, state.coordinator.enqueue_lock, state.scheduler._jitter)
    return Response(status_code=204)


@router.patch("/{account_id}")
async def patch_account(request: Request, account_id: IdPath, data: AccountPatch) -> AccountView:
    fields = data.model_dump(exclude_unset=True)
    if "label" in fields:
        fields["label"] = fields["label"].strip()
        if not fields["label"]:
            raise AppError(422, "VALIDATION_ERROR", "Account label cannot be blank")
    creator_flag = fields.pop("sync_creators_enabled", None)
    account = await request.app.state.accounts.patch(
        account_id, fields, sync_creators_enabled=creator_flag,
        preserve_creator_scope=creator_flag is None and not has_creator_capability(request),
    )
    return await _account_view(request, account)


@router.put(
    "/{account_id}/credentials",
    openapi_extra={
        "requestBody": {
            "required": True,
            "content": {
                "application/json": {
                    "schema": CredentialsInput.model_json_schema(),
                }
            },
        }
    },
)
async def import_credentials(request: Request, account_id: IdPath) -> AccountView:
    service = request.app.state.accounts
    service.require_unarchived(await service.get(account_id))
    size = request.headers.get("content-length")
    if size and size.isdecimal() and (len(size) > 12 or int(size) > _LIMIT):
        raise AppError(413, "VALIDATION_ERROR", "Credentials request exceeds 512 KiB")
    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > _LIMIT:
            raise AppError(413, "VALIDATION_ERROR", "Credentials request exceeds 512 KiB")
        body.extend(chunk)
    try:
        data = CredentialsInput.model_validate_json(body)
    except ValidationError:
        raise AppError(422, "VALIDATION_ERROR", "Invalid credentials request") from None
    account = await request.app.state.accounts.import_credentials(
        account_id,
        data.raw,
        data.format,
        data.user_agent,
        data.sec_uid,
        data.verify_now,
    )
    return await _account_view(request, account)


@router.post("/{account_id}/check-session")
async def check_session(request: Request, account_id: IdPath) -> AccountView:
    return await _account_view(request, await request.app.state.accounts.check(account_id))


@router.post("/{account_id}/pause")
async def pause(request: Request, account_id: IdPath) -> AccountView:
    return await _account_view(request, await request.app.state.accounts.pause(account_id))


@router.post("/{account_id}/resume")
async def resume(request: Request, account_id: IdPath) -> AccountView:
    return await _account_view(
        request, await request.app.state.accounts.check(account_id, resume=True)
    )
