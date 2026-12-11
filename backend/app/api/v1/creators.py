from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query, Request, Response
from pydantic import BaseModel, Field, field_validator, model_validator

from app.api.errors import AppError
from app.api.v1.common import IdPath, PageNumber, PageSize, Protected, require_same_origin_mutation
from app.api.v1.jobs import job_view
from app.api.v1.schemas import CreatorState, InputModel, JobView, Page, RecordId
from app.collectors.base import CollectedCreatorProfile
from app.collectors.identifiers import validate_sec_uid

router = APIRouter(tags=["creators"], dependencies=Protected)
_MUTATION = [Depends(require_same_origin_mutation)]

type CreatorInputText = Annotated[str, Field(min_length=1, max_length=2048)]
type Nickname = Annotated[str, Field(min_length=1, max_length=256)]
type Note = Annotated[str, Field(max_length=1024)]
type SyncMode = Literal["incremental", "deep"]
type NonnegativeCount = Annotated[int, Field(ge=0, lt=2**63)]


class CreatorView(BaseModel):
    id: int
    account_id: int
    account_label: str
    account_nickname: str | None
    account_archived_at: str | None
    platform: str
    kind: Literal["online", "local"]
    sec_uid: str | None
    uid: str | None
    unique_id: str | None
    nickname: str
    signature: str | None
    origin: Literal["manual_url", "following", "local_import"]
    state: CreatorState
    upstream_status: Literal["unknown", "normal", "private", "banned", "not_found"]
    sync_enabled: bool
    is_private: bool
    reported_aweme_count: int | None
    follower_count: int | None
    note: str | None
    avatar_url: str | None
    cover_thumb_urls: list[str]
    total_works: int
    archived_works: int
    remote_works: int
    local_works: int
    unavailable_works: int
    profile_synced_at: str | None
    last_incremental_at: str | None
    last_deep_sync_at: str | None
    backfill_completed: bool
    last_import_at: str | None
    unsubscribed_at: str | None
    merged_into_creator_id: int | None
    merged_at: str | None
    created_at: str
    updated_at: str


class ProfileView(BaseModel):
    sec_uid: str
    uid: str | None
    unique_id: str | None
    nickname: str
    signature: str | None
    avatar_preview_url: str | None
    aweme_count: int | None
    follower_count: int | None
    is_private: bool
    is_banned: bool


class ResolveInput(InputModel):
    account_id: RecordId
    input_text: CreatorInputText
    bind_creator_id: RecordId | None = None


class ResolveView(ProfileView):
    existing_creator: CreatorView | None
    local_match_creator: CreatorView | None
    source_works_count: int | None
    overlap_works_count: int | None


class FollowingCreatorItem(ProfileView):
    already_subscribed: bool
    creator_id: int | None
    creator_state: CreatorState | None
    local_match_creator_id: int | None


class FollowingView(BaseModel):
    account_id: int
    items: list[FollowingCreatorItem]
    next_cursor: str | None
    has_more: bool
    total: int | None


class CreatorCreate(InputModel):
    account_id: RecordId
    input_text: CreatorInputText | None = None
    local_nickname: Nickname | None = None
    sync_enabled: bool | None = None
    sync_now: bool = False
    note: Note | None = None

    @model_validator(mode="after")
    def one_creator_source(self):
        if (self.input_text is None) == (self.local_nickname is None):
            raise ValueError("Supply a profile link or a local nickname")
        return self


class PendingSyncView(BaseModel):
    job_id: int | None = None
    sync_enqueue_error: str | None = None


class CreatorCreateView(PendingSyncView):
    status: Literal["created", "reactivated", "already_exists"]
    creator: CreatorView


class BatchCreatorInput(InputModel):
    sec_uid: Annotated[str, Field(min_length=1, max_length=256)]
    nickname: Nickname
    uid: Annotated[str, Field(pattern=r"^[0-9]{1,32}$")] | None = None
    unique_id: Annotated[str, Field(max_length=256)] | None = None
    signature: Annotated[str, Field(max_length=2048)] | None = None
    reported_aweme_count: NonnegativeCount | None = None
    follower_count: NonnegativeCount | None = None
    is_private: bool = False

    @field_validator("sec_uid")
    @classmethod
    def valid_sec_uid(cls, value: str) -> str:
        return validate_sec_uid(value)

    def profile(self) -> CollectedCreatorProfile:
        return CollectedCreatorProfile(
            sec_uid=self.sec_uid,
            nickname=self.nickname,
            uid=self.uid,
            unique_id=self.unique_id,
            signature=self.signature,
            aweme_count=self.reported_aweme_count,
            follower_count=self.follower_count,
            is_private=self.is_private,
            raw_meta=self.model_dump(),
        )


class CreatorBatchInput(InputModel):
    account_id: RecordId
    origin: Literal["following"] = "following"
    sync_enabled: bool = True
    sync_now: bool = False
    items: Annotated[list[BatchCreatorInput], Field(min_length=1, max_length=100)]

    @field_validator("items")
    @classmethod
    def unique_creators(cls, items):
        if len({item.sec_uid for item in items}) != len(items):
            raise ValueError("Duplicate creator")
        return items


class CreatorBatchView(PendingSyncView):
    created_count: int
    reactivated_count: int
    already_exists_count: int
    items: list[CreatorView]


class CreatorPatch(InputModel):
    sync_enabled: bool | None = None
    nickname: Nickname | None = None
    note: Note | None = None
    reactivate: bool = False


class CreatorSyncInput(InputModel):
    mode: SyncMode = "incremental"


class CreatorBindInput(InputModel):
    input_text: CreatorInputText
    merge_if_exists: bool = False
    sync_enabled: bool = True
    keep_local_nickname: bool = False
    sync_now: bool = False


class CreatorBindView(PendingSyncView):
    action: Literal["bound", "merged"]
    creator: CreatorView
    merged_from_creator_id: int | None
    moved_works: int
    deduplicated_works: int


class CreatorMergeInput(InputModel):
    target_creator_id: RecordId


class CreatorMergeView(BaseModel):
    creator: CreatorView
    merged_from_creator_id: int
    moved_works: int
    deduplicated_works: int
    reactivated_target: bool


@router.get("/accounts/{account_id}/following", response_model=FollowingView)
async def following(
    request: Request,
    response: Response,
    account_id: IdPath,
    cursor: str | None = None,
    count: Annotated[int, Query(ge=1, le=50)] = 20,
    source_type: Annotated[int, Query()] = 4,
):
    if source_type not in {1, 3, 4}:
        raise AppError(422, "VALIDATION_ERROR", "Invalid following list order")
    response.headers["Cache-Control"] = "no-store"
    return await request.app.state.creators.following(account_id, cursor, count, source_type)


@router.get("/creators", response_model=Page[CreatorView])
async def list_creators(
    request: Request,
    account_id: RecordId | None = None,
    q: Annotated[str | None, Query(max_length=256)] = None,
    kind: Literal["all", "online", "remote", "local"] = "all",
    sync_enabled: bool | None = None,
    include_unsubscribed: bool = False,
    sort: Literal["works_desc", "created_desc", "name_asc", "last_sync_desc"] = "last_sync_desc",
    page: PageNumber = 1,
    page_size: PageSize = 20,
):
    return await request.app.state.creators.repo.list(
        account_id=account_id,
        q=q,
        kind=kind,
        sync_enabled=sync_enabled,
        include_unsubscribed=include_unsubscribed,
        sort=sort,
        page=page,
        page_size=page_size,
    )


@router.post(
    "/creators",
    dependencies=_MUTATION,
    response_model=CreatorCreateView,
    status_code=201,
    responses={200: {"model": CreatorCreateView}},
)
async def create_creator(request: Request, response: Response, data: CreatorCreate):
    result = await request.app.state.creators.create(**data.model_dump())
    if result["status"] != "created":
        response.status_code = 200
    return result


@router.post("/creators/resolve", dependencies=_MUTATION, response_model=ResolveView)
async def resolve_creator(request: Request, data: ResolveInput, response: Response):
    response.headers["Cache-Control"] = "no-store"
    return await request.app.state.creators.resolve(**data.model_dump())


@router.post("/creators/batch", dependencies=_MUTATION, response_model=CreatorBatchView)
async def create_creator_batch(request: Request, data: CreatorBatchInput):
    return await request.app.state.creators.create_batch(
        data.account_id,
        [item.profile() for item in data.items],
        data.sync_enabled,
        data.sync_now,
    )


@router.get("/creators/{creator_id}", response_model=CreatorView)
async def creator_detail(request: Request, creator_id: IdPath):
    return await request.app.state.creators.detail(creator_id)


@router.patch("/creators/{creator_id}", dependencies=_MUTATION, response_model=CreatorView)
async def patch_creator(request: Request, creator_id: IdPath, data: CreatorPatch):
    return await request.app.state.creators.patch(creator_id, data.model_dump(exclude_unset=True))


@router.delete("/creators/{creator_id}", dependencies=_MUTATION, response_model=CreatorView)
async def unsubscribe_creator(request: Request, creator_id: IdPath):
    return await request.app.state.creators.unsubscribe(creator_id)


@router.post("/creators/{creator_id}/sync", dependencies=_MUTATION, status_code=202)
async def sync_creator(
    request: Request,
    creator_id: IdPath,
    data: CreatorSyncInput | None = None,
) -> JobView:
    state = request.app.state
    job = await state.creators.sync(creator_id, (data or CreatorSyncInput()).mode)
    return await job_view(state, job)


@router.post("/creators/{creator_id}/bind", dependencies=_MUTATION, response_model=CreatorBindView)
async def bind_creator(request: Request, creator_id: IdPath, data: CreatorBindInput):
    return await request.app.state.creators.bind(creator_id, **data.model_dump())


@router.post(
    "/creators/{creator_id}/merge", dependencies=_MUTATION, response_model=CreatorMergeView
)
async def merge_creators(request: Request, creator_id: IdPath, data: CreatorMergeInput):
    return await request.app.state.creators.merge(creator_id, data.target_creator_id)
