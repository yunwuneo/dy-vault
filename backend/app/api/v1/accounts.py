import json
from collections import defaultdict
from typing import Annotated, Literal

from fastapi import APIRouter, Request
from pydantic import Field, ValidationError, field_validator
from sqlalchemy import select

from app.api.errors import AppError
from app.api.v1.common import IdPath, Protected
from app.api.v1.schemas import AccountView, CredentialsMeta, CursorSummary, InputModel
from app.db.models import Account, SyncCursor
from app.services.runtime_settings import MAX_DEEP_SYNC_INTERVAL_DAYS, MAX_POLL_INTERVAL_MINUTES

router = APIRouter(prefix="/accounts", tags=["accounts"], dependencies=Protected)
_LIMIT = 512 * 1024
type Label = Annotated[str, Field(min_length=1, max_length=128)]
type Scope = Literal["like", "bookmark", "collections"]


class AccountCreate(InputModel):
    label: Label = "Douyin"
    adapter_name: Annotated[str, Field(min_length=1, max_length=64)] = "f2"


class AccountPatch(InputModel):
    label: Label = None
    sec_uid: Annotated[str, Field(max_length=2048)] | None = None
    sync_enabled: bool = None
    sync_scopes: Annotated[list[Scope], Field(max_length=3)] = None
    poll_interval_minutes: Annotated[int, Field(ge=15, le=MAX_POLL_INTERVAL_MINUTES)] = None
    deep_sync_interval_days: Annotated[int, Field(ge=1, le=MAX_DEEP_SYNC_INTERVAL_DAYS)] = None

    @field_validator("sync_scopes")
    @classmethod
    def unique_scopes(cls, value):
        if len(value) != len(set(value)):
            raise ValueError("Duplicate scope")
        return value


class CredentialsInput(InputModel):
    raw: Annotated[str, Field(min_length=1)]
    format: Literal[
        "auto", "header", "cookie_editor_json", "storage_state_json", "netscape_txt"
    ] = "auto"
    user_agent: Annotated[str, Field(max_length=1024)] | None = None
    sec_uid: Annotated[str, Field(max_length=2048)] | None = None
    verify_now: bool = True


def _view(account: Account, cursors: list[SyncCursor]) -> AccountView:
    view = AccountView.model_validate(account)
    view.credentials_meta = CredentialsMeta.model_validate_json(account.credentials_meta_json)
    view.sync_scopes = json.loads(account.sync_scopes_json)
    view.sync_cursors = [CursorSummary.model_validate(cursor) for cursor in cursors]
    return view


async def _account_view(request: Request, account: Account) -> AccountView:
    async with request.app.state.db_manager.read_session() as session:
        cursors = list(
            await session.scalars(
                select(SyncCursor)
                .where(
                    SyncCursor.account_id == account.id,
                )
                .order_by(SyncCursor.scope_key)
            )
        )
    return _view(account, cursors)


@router.get("")
async def list_accounts(request: Request) -> list[AccountView]:
    async with request.app.state.db_manager.read_session() as session:
        accounts = list(await session.scalars(select(Account).order_by(Account.id)))
        cursors = defaultdict(list)
        for row in await session.scalars(select(SyncCursor).order_by(SyncCursor.scope_key)):
            cursors[row.account_id].append(row)
    return [_view(account, cursors[account.id]) for account in accounts]


@router.post("", status_code=201)
async def create_account(request: Request, data: AccountCreate) -> AccountView:
    if not data.label.strip():
        raise AppError(422, "VALIDATION_ERROR", "Account label cannot be blank")
    return _view(await request.app.state.accounts.create(data.label.strip(), data.adapter_name), [])


@router.patch("/{account_id}")
async def patch_account(request: Request, account_id: IdPath, data: AccountPatch) -> AccountView:
    fields = data.model_dump(exclude_unset=True)
    if "label" in fields:
        fields["label"] = fields["label"].strip()
        if not fields["label"]:
            raise AppError(422, "VALIDATION_ERROR", "Account label cannot be blank")
    account = await request.app.state.accounts.patch(account_id, fields)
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
