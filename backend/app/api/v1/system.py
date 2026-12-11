from typing import Annotated, Literal

from fastapi import APIRouter, Query, Request, Response
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app import __version__
from app.api.v1.common import Protected, has_creator_capability, not_found, vary_capabilities
from app.api.v1.schemas import (
    AuthMode,
    DashboardDistributions,
    DashboardDownloads,
    DashboardJobItem,
    DashboardQuery,
    DashboardResponse,
    DashboardStorage,
    DashboardSummary,
    DashboardTrend,
    RecordId,
    WorkType,
)
from app.db.models import Account, parse_utc, utc_now
from app.repositories import system_stats
from app.repositories.jobs_repo import account_fields

router = APIRouter(prefix="/system", tags=["system"])


class Health(BaseModel):
    status: str
    version: str
    auth_mode: AuthMode


class Stats(BaseModel):
    account_id: int | None = None
    pending_retry_downloads: int = 0
    total_works: int
    archived_works: int
    pending_or_failed_works: int
    unavailable_works: int
    by_work_type: dict[WorkType, int]
    by_archive_status: dict[str, int]
    total_collections: int
    total_creators: int = 0
    total_size_bytes: int
    data_free_bytes: int
    library_free_bytes: int
    last_sync_at: str | None
    unacknowledged_events: int
    storage_status: Literal["online", "read_only", "offline"] = "online"
    storage_migration_active: bool = False


@router.get("/health")
async def health(request: Request) -> Health:
    return Health(status="ok", version=__version__, auth_mode=request.app.state.settings.auth_mode)


async def _check_account(session: AsyncSession, account_id: int | None) -> None:
    if account_id is not None and await session.get(Account, account_id) is None:
        raise not_found("Account not found")


@router.get("/stats", dependencies=Protected)
async def stats(request: Request, account_id: RecordId | None = None) -> Stats:
    state = request.app.state
    async with state.db_manager.read_session() as session:
        await _check_account(session, account_id)
        totals = await system_stats.read_work_totals(session, system_stats.scoped_works(account_id))
        activity = await system_stats.read_activity_totals(session, account_id)
        downloads = await system_stats.read_download_totals(session, account_id)
    disk = await system_stats.read_disk_usage(state.settings.data_dir, state.storage_manager)
    return Stats(
        account_id=account_id,
        pending_retry_downloads=downloads.pending_retry,
        total_works=totals.total_works,
        archived_works=totals.archived_works,
        pending_or_failed_works=totals.pending_or_failed_works,
        unavailable_works=totals.unavailable_works,
        by_work_type=totals.by_work_type,
        by_archive_status=totals.by_archive_status,
        total_size_bytes=totals.total_size_bytes,
        data_free_bytes=disk["data_free_bytes"] or 0,
        library_free_bytes=disk["library_free_bytes"] or 0,
        storage_status=state.storage_manager.health_status,
        storage_migration_active=state.storage_service.has_active_migration(),
        **activity,
    )


@router.get("/dashboard", dependencies=Protected)
async def dashboard(
    request: Request,
    response: Response,
    query: Annotated[DashboardQuery, Query()],
) -> DashboardResponse:
    state = request.app.state
    account_id = query.account_id
    generated_at = utc_now()
    async with state.db_manager.read_session() as session:
        await _check_account(session, account_id)
        works = system_stats.scoped_works(account_id)
        totals = await system_stats.read_work_totals(session, works)
        activity = await system_stats.read_activity_totals(session, account_id)
        sources = await system_stats.read_sources(session, account_id)
        downloads = await system_stats.read_download_totals(
            session,
            account_id,
            include_attention=True,
        )
        points = await system_stats.read_trend(
            session,
            works,
            now=parse_utc(generated_at),
            days=query.days,
            tz_offset_minutes=query.tz_offset_minutes,
        )
        recent_jobs = [
            DashboardJobItem.model_validate(job).model_copy(
                update={
                    **account_fields(account, empty_label=True),
                    "error_message": system_stats.sanitize_summary_error(job.error_message),
                    "target_creator_nickname": nickname,
                }
            )
            for job, account, nickname in await system_stats.read_recent_jobs(
                session,
                account_id,
                scope=query.scope,
                include_creator_scopes=query.include_creator_scopes
                or has_creator_capability(request),
            )
        ]
    disk = await system_stats.read_disk_usage(state.settings.data_dir, state.storage_manager)
    response.headers["Cache-Control"] = "no-store"
    vary_capabilities(response)
    return DashboardResponse(
        generated_at=generated_at,
        account_id=account_id,
        summary=DashboardSummary(
            total_works=totals.total_works,
            archived_works=totals.archived_works,
            pending_or_failed_works=totals.pending_or_failed_works,
            metadata_only_works=totals.by_archive_status["metadata_only"],
            unavailable_works=totals.unavailable_works,
            unavailable_retained_works=totals.unavailable_retained_works,
            **activity,
        ),
        downloads=DashboardDownloads.model_validate(downloads, from_attributes=True),
        storage=DashboardStorage(
            total_size_bytes=totals.total_size_bytes,
            by_work_type=totals.size_by_work_type,
            storage_status=state.storage_manager.health_status,
            storage_migration_active=state.storage_service.has_active_migration(),
            **disk,
        ),
        distributions=DashboardDistributions(
            by_archive_status=totals.by_archive_status,
            by_work_type=totals.by_work_type,
            by_source=sources,
            by_availability=totals.by_availability,
            by_codec=totals.by_codec,
        ),
        trend=DashboardTrend(
            days=query.days,
            tz_offset_minutes=query.tz_offset_minutes,
            points=points,
        ),
        recent_jobs=recent_jobs,
    )
