import json
from collections import defaultdict
from datetime import datetime
from pathlib import PurePosixPath
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Query, Request, Response
from pydantic import Field
from sqlalchemy import and_, case, func, literal, or_, select

from app.api.errors import AppError
from app.api.v1.common import IdPath, PageNumber, PageSize, Protected, not_found, page_rows
from app.api.v1.schemas import (
    ArchiveStatus,
    AssetView,
    AuthorView,
    Availability,
    Counts,
    CreatorMembershipView,
    InputModel,
    JobView,
    MembershipView,
    MusicView,
    Page,
    RecordId,
    RetryInput,
    SnapshotView,
    Source,
    WorkAccountSummary,
    WorkDetail,
    WorkRelationView,
    WorksPage,
    WorkSummary,
    WorkType,
    media_url,
)
from app.db.models import (
    Account,
    Collection,
    CollectionItem,
    Creator,
    CreatorWork,
    DownloadTask,
    MediaAsset,
    Work,
    WorkRelation,
    WorkSnapshot,
)
from app.repositories.creators_repo import creator_links_visible
from app.repositories.jobs_repo import account_fields
from app.repositories.random_feed import RANDOM_SEED_MAX
from app.repositories.work_meta import statistics
from app.repositories.work_query import list_works as query_works
from app.repositories.work_query import work_belongs_to_account, work_has_present_source
from app.services.archive_reader import has_tombstones, read_raw
from app.services.download_retry import (
    pending_retry_condition,
    retry_summary,
    scheduled_retry_condition,
)
from app.storage.layout import is_local_work_id

router = APIRouter(tags=["works"], dependencies=Protected)


class WorksQuery(InputModel):
    q: Annotated[str, Field(max_length=256)] | None = None
    account_id: RecordId | None = None
    source: Source | Literal["all", "creator"] = "all"
    creator_id: RecordId | None = None
    collection_id: RecordId | None = None
    include_removed_relations: bool = True
    availability: Availability | Literal["all", "unavailable"] = "all"
    archive_status: ArchiveStatus | Literal["all"] = "all"
    work_type: WorkType | Literal["all"] = "all"
    codec: Literal["all", "h264", "hevc", "other"] = "all"
    author_sec_uid: Annotated[str, Field(max_length=256)] | None = None
    published_from: datetime | None = None
    published_to: datetime | None = None
    sort: Literal[
        "first_seen_desc",
        "published_desc",
        "published_asc",
        "disappeared_desc",
        "size_desc",
        "source_order",
        "random",
    ] = "first_seen_desc"
    seed: Annotated[int, Field(ge=1, le=RANDOM_SEED_MAX)] | None = None
    page: RecordId | None = None
    page_size: Annotated[int, Field(ge=1, le=100)] = 24
    cursor: Annotated[str, Field(max_length=512)] | None = None


class IngestInput(InputModel):
    account_id: RecordId
    input_text: Annotated[str, Field(min_length=1, max_length=16384)]


class IngestView(InputModel):
    status: Literal["already_archived", "relation_added", "queued"]
    work_id: int
    aweme_id: str
    job_id: int | None


class AuthorAggregate(AuthorView):
    archived_works: int


_ACCOUNT_SOURCES = {
    source: index
    for index, source in enumerate(("like", "bookmark", "collection", "manual_url", "local_import", "creator"))
}


async def _summaries(request: Request, session, works: list[Work]) -> list[WorkSummary]:
    if not works:
        return []
    ids = [work.id for work in works]
    images = await session.scalars(
        select(MediaAsset).where(
            MediaAsset.work_id.in_(ids),
            MediaAsset.status == "ready",
            MediaAsset.role.in_(("cover_thumb", "cover_origin", "author_avatar")),
        )
    )
    by_work = {(asset.work_id, asset.role): media_url(asset.id) for asset in images}
    ownership = select(
        WorkRelation.work_id, WorkRelation.account_id, WorkRelation.source_type.label("source"),
        (WorkRelation.state == "present").label("present"),
    ).where(WorkRelation.work_id.in_(ids), WorkRelation.account_id.is_not(None)).union_all(
        select(
            CollectionItem.work_id, Collection.account_id, literal("collection"),
            and_(CollectionItem.state == "present", Collection.state == "present"),
        ).join(Collection, Collection.id == CollectionItem.collection_id)
        .where(CollectionItem.work_id.in_(ids)),
        select(CreatorWork.work_id, Creator.account_id, literal("creator"), creator_links_visible())
        .join(Creator, Creator.id == CreatorWork.creator_id).where(CreatorWork.work_id.in_(ids)),
    ).subquery()
    account_rows = await session.execute(
        select(ownership.c.work_id, Account, ownership.c.source, ownership.c.present)
        .join(Account, Account.id == ownership.c.account_id).order_by(Account.id)
    )
    owners = defaultdict(dict)
    for work_id, account, source, present in account_rows:
        summary = owners[work_id].setdefault(account.id, WorkAccountSummary(
            id=account.id, label=account.label, nickname=account.nickname,
            archived_at=account.archived_at, sources=[], has_present_relation=False,
        ))
        if source not in summary.sources:
            summary.sources.append(source)
        summary.has_present_relation |= bool(present)
    tombstones = await has_tombstones(request.app.state.storage_manager, works)
    result = []
    for work in works:
        view = WorkSummary.model_validate(work)
        view.accounts = list(owners[work.id].values())
        for owner in view.accounts:
            owner.sources.sort(
                key=lambda source: (_ACCOUNT_SOURCES.get(source, len(_ACCOUNT_SOURCES)), source)
            )
        view.is_local_id = is_local_work_id(work.aweme_id)
        view.hashtags = json.loads(work.hashtags_json)
        view.cover_thumb_url = by_work.get((work.id, "cover_thumb"))
        view.cover_origin_url = by_work.get((work.id, "cover_origin"))
        view.author_avatar_url = by_work.get((work.id, "author_avatar"))
        view.has_raw_tombstone = work.id in tombstones
        result.append(view)
    return result


@router.get("/works")
async def list_works(request: Request, query: Annotated[WorksQuery, Query()]) -> WorksPage:
    if query.q and len(query.q.split()) > 12:
        raise AppError(422, "VALIDATION_ERROR", "Search accepts at most 12 terms")
    try:
        async with request.app.state.db_manager.read_session() as session:
            result = await query_works(session, **query.model_dump())
            summaries = await _summaries(request, session, result.items)
    except (ValueError, OverflowError):
        raise AppError(422, "VALIDATION_ERROR", "Invalid works filter or pagination") from None
    return WorksPage(
        items=summaries,
        total=result.total,
        next_cursor=result.next_cursor,
        page=result.page,
        page_size=result.page_size,
    )


@router.post("/works/ingest", status_code=202, responses={200: {"model": IngestView}})
async def ingest(request: Request, data: IngestInput, response: Response) -> IngestView:
    result = await request.app.state.ingest.ingest(data.account_id, data.input_text)
    if result.job_id is None:
        response.status_code = 200
    return IngestView.model_validate(result, from_attributes=True)


@router.get("/works/{work_id}")
async def work_detail(request: Request, work_id: IdPath) -> WorkDetail:
    state = request.app.state
    async with state.db_manager.read_session() as session:
        work = await session.get(Work, work_id)
        if work is None:
            raise not_found("Work not found")
        relations = (
            await session.execute(
                select(WorkRelation, Account).outerjoin(Account, Account.id == WorkRelation.account_id)
                .where(WorkRelation.work_id == work_id)
                .order_by(WorkRelation.id)
            )
        ).all()
        items = (
            await session.execute(
                select(CollectionItem, Collection, Account)
                .join(Collection, Collection.id == CollectionItem.collection_id)
                .join(Account, Account.id == Collection.account_id)
                .where(CollectionItem.work_id == work_id)
                .order_by(CollectionItem.id)
            )
        ).all()
        creator_rows = (await session.execute(
            select(CreatorWork, Creator, Account)
            .join(Creator, Creator.id == CreatorWork.creator_id)
            .join(Account, Account.id == Creator.account_id)
            .where(CreatorWork.work_id == work_id)
            .order_by(CreatorWork.id)
        )).all()
        assets = list(
            await session.scalars(
                select(MediaAsset)
                .where(MediaAsset.work_id == work_id)
                .order_by(MediaAsset.sort_order, MediaAsset.id)
            )
        )
        snapshots = list(
            await session.scalars(
                select(WorkSnapshot)
                .where(WorkSnapshot.work_id == work_id)
                .order_by(WorkSnapshot.id.desc())
                .limit(30)
            )
        )
        (summary,) = await _summaries(request, session, [work])
        newest = (
            select(func.coalesce(
                func.max(case((scheduled_retry_condition(), DownloadTask.id))),
                func.max(DownloadTask.id),
            )).where(
                DownloadTask.asset_id.in_([asset.id for asset in assets if asset.status != "ready"])
            ).group_by(DownloadTask.asset_id)
        )
        retries = {
            task.asset_id: retry_summary(task, account, pending=is_pending)
            for task, account, is_pending in await session.execute(
                select(DownloadTask, Account, pending_retry_condition().label("retry_pending"))
                .outerjoin(Account, Account.id == DownloadTask.account_id)
                .join(MediaAsset, MediaAsset.id == DownloadTask.asset_id)
                .join(Work, Work.id == DownloadTask.work_id)
                .where(DownloadTask.id.in_(newest))
            )
        }
    memberships = [
        MembershipView(
            **{
                field: getattr(item, field)
                for field in (
                    "id",
                    "state",
                    "sort_position",
                    "first_seen_at",
                    "last_seen_at",
                    "removed_at",
                )
            },
            collection_id=collection.id,
            account_id=collection.account_id,
            remote_id=collection.remote_id,
            name=collection.name,
            collection_state=collection.state,
            **account_fields(account),
        )
        for item, collection, account in items
    ]
    creator_memberships = [
        CreatorMembershipView(
            **{field: getattr(link, field) for field in (
                "id", "state", "sort_position", "first_seen_at", "last_seen_at", "removed_at",
                "has_remote_source", "has_local_source", "is_pinned",
            )},
            creator_id=creator.id, account_id=creator.account_id,
            sec_uid=creator.sec_uid, nickname=creator.nickname, creator_state=creator.state,
            is_local=creator.sec_uid is None,
            origin="hybrid" if link.has_local_source and link.has_remote_source else
                   "local_import" if link.has_local_source else "remote_sync",
            **account_fields(account),
        )
        for link, creator, account in creator_rows
    ]
    media = []
    directory = PurePosixPath(work.storage_rel_dir)
    for asset in assets:
        view = AssetView.model_validate(asset).model_copy(update=retries.get(asset.id, {}))
        if view.rel_path is not None:
            path = PurePosixPath(view.rel_path)
            if (
                path.is_absolute()
                or not path.is_relative_to(directory)
                or path == directory
                or ".." in path.parts
                or "\\" in view.rel_path
                or "\x00" in view.rel_path
            ):
                view.rel_path = None
        if asset.status == "ready":
            view.stream_url = media_url(asset.id)
            view.download_url = view.stream_url + "/download"
        media.append(view)
    history = []
    for snapshot in snapshots:
        view = SnapshotView.model_validate(snapshot)
        view.statistics = Counts.model_validate_json(snapshot.stats_json)
        history.append(view)
    return WorkDetail(
        **summary.model_dump(),
        storage_rel_dir=work.storage_rel_dir,
        author=AuthorView(
            **{key: getattr(work, f"author_{key}") for key in AuthorView.model_fields}
        ),
        music=MusicView(id=work.music_id, title=work.music_title, author=work.music_author),
        statistics=Counts(**statistics(work)),
        author_signature=work.author_signature,
        music_id=work.music_id,
        music_author=work.music_author,
        ip_label=work.ip_label,
        relations=[
            WorkRelationView.model_validate(relation).model_copy(update=account_fields(account))
            for relation, account in relations
        ],
        collections=memberships,
        creators=creator_memberships,
        media_assets=media,
        snapshots=history,
    )


@router.get("/works/{work_id}/raw")
async def raw(
    request: Request,
    work_id: IdPath,
    variant: Literal["initial", "latest", "tombstone", "import_source"] = "latest",
) -> dict[str, Any]:
    state = request.app.state
    work = await state.works.get_work(work_id)
    if work is None:
        raise not_found("Work not found")
    return await read_raw(state.storage_manager, work, variant)


@router.post("/works/{work_id}/retry", status_code=202)
async def retry(request: Request, work_id: IdPath, data: RetryInput | None = None) -> JobView:
    state = request.app.state
    job = await state.ingest.retry_work(work_id, data.account_id if data else None)
    return JobView.model_validate(job).model_copy(update=account_fields(
        await state.accounts.get(job.account_id), empty_label=True,
    ))


@router.get("/authors")
async def authors(
    request: Request,
    q: Annotated[str, Query(max_length=256)] = "",
    account_id: RecordId | None = None,
    include_removed_relations: bool = True,
    page: PageNumber = 1,
    page_size: PageSize = 24,
) -> Page[AuthorAggregate]:
    identity = func.coalesce(Work.author_sec_uid, Work.author_uid)
    archive_count = func.count().label("archived_works")
    statement = select(
        identity.label("identity"), func.max(Work.id).label("latest"), archive_count
    ).where(
        identity.is_not(None),
        Work.archive_status == "archived",
    )
    if account_id is not None:
        statement = statement.where(work_belongs_to_account(
            account_id, include_removed=include_removed_relations,
        ))
    elif not include_removed_relations:
        statement = statement.where(work_has_present_source())
    if q.strip():
        keyword = q.strip()
        statement = statement.where(
            or_(
                Work.author_nickname.icontains(keyword, autoescape=True),
                Work.author_unique_id.icontains(keyword, autoescape=True),
                identity.contains(keyword, autoescape=True),
            )
        )
    grouped = statement.group_by(identity).subquery()
    query = (
        select(Work, grouped.c.archived_works)
        .join(
            grouped,
            grouped.c.latest == Work.id,
        )
        .order_by(grouped.c.archived_works.desc(), grouped.c.identity)
    )
    async with request.app.state.db_manager.read_session() as session:
        rows, total = await page_rows(session, query, page, page_size, scalars=False)
    return Page[AuthorAggregate](
        items=[
            AuthorAggregate(
                sec_uid=work.author_sec_uid,
                uid=work.author_uid,
                unique_id=work.author_unique_id,
                nickname=work.author_nickname,
                signature=work.author_signature,
                archived_works=count,
            )
            for work, count in rows
        ],
        total=total,
        page=page,
        page_size=page_size,
    )
