from typing import Annotated, Literal

from fastapi import APIRouter, Query, Request
from sqlalchemy import select

from app.api.errors import AppError
from app.api.v1.common import IdPath, PageNumber, PageSize, Protected, not_found, page_rows
from app.api.v1.schemas import (
    DownloadStatus,
    DownloadView,
    InputModel,
    JobScope,
    JobStatus,
    JobView,
    Page,
    RecordId,
    RetryInput,
)
from app.db.models import Account, DownloadTask, MediaAsset, SyncJob, Work

router = APIRouter(tags=["jobs"], dependencies=Protected)


class JobInput(InputModel):
    account_id: RecordId
    scope: Literal["all", "like", "bookmark", "collections", "single_collection", "retry_downloads"]
    mode: Literal["incremental", "deep", "single"] | None = None
    collection_id: RecordId | None = None


@router.get("/jobs")
async def list_jobs(
    request: Request,
    status: JobStatus | None = None,
    scope: JobScope | None = None,
    page: PageNumber = 1,
    page_size: PageSize = 20,
) -> Page[JobView]:
    statement = select(SyncJob).order_by(SyncJob.id.desc())
    if status is not None:
        statement = statement.where(SyncJob.status == status)
    if scope is not None:
        statement = statement.where(SyncJob.scope == scope)
    async with request.app.state.db_manager.read_session() as session:
        items, total = await page_rows(session, statement, page, page_size)
    return Page[JobView](items=items, total=total, page=page, page_size=page_size)


@router.post("/jobs/trigger", status_code=202)
async def trigger(request: Request, data: JobInput) -> JobView:
    retry = data.scope == "retry_downloads"
    mode = data.mode or ("single" if retry else "incremental")
    if (data.scope == "single_collection") != (data.collection_id is not None) or retry != (
        mode == "single"
    ):
        raise AppError(422, "VALIDATION_ERROR", "Invalid scope, mode, or collection combination")
    return await request.app.state.coordinator.enqueue(
        data.account_id,
        data.scope,
        mode,
        collection_id=data.collection_id,
    )


@router.get("/jobs/{job_id}")
async def job_detail(request: Request, job_id: IdPath) -> JobView:
    job = await request.app.state.jobs.get(SyncJob, job_id)
    if job is None:
        raise not_found("Sync job not found")
    return job


@router.post("/jobs/{job_id}/cancel")
async def cancel(request: Request, job_id: IdPath) -> JobView:
    return await request.app.state.coordinator.cancel_job(job_id)


@router.get("/downloads")
async def list_downloads(
    request: Request,
    status: Annotated[list[DownloadStatus] | None, Query()] = None,
    page: PageNumber = 1,
    page_size: PageSize = 20,
) -> Page[DownloadView]:
    state = request.app.state
    statement = (
        select(
            DownloadTask,
            Work.aweme_id,
            Work.desc_text,
            MediaAsset.role,
            MediaAsset.sort_order,
        )
        .join(Work, Work.id == DownloadTask.work_id)
        .join(
            MediaAsset,
            MediaAsset.id == DownloadTask.asset_id,
        )
        .order_by(DownloadTask.id.desc())
    )
    if status is not None:
        statement = statement.where(DownloadTask.status.in_(status))
    async with state.db_manager.read_session() as session:
        rows, total = await page_rows(session, statement, page, page_size, scalars=False)
    items = []
    for task, aweme_id, desc, role, order in rows:
        row = DownloadView.model_validate(task)
        row.aweme_id, row.work_desc, row.asset_role, row.asset_sort_order = (
            aweme_id,
            desc,
            role,
            order,
        )
        if task.status == "running" and (progress := state.event_bus.live_progress.get(task.id)):
            row.bytes_downloaded, row.bytes_total = progress
        items.append(row)
    return Page[DownloadView](items=items, total=total, page=page, page_size=page_size)


@router.post("/downloads/retry-failed", status_code=202)
async def retry_failed(request: Request, data: RetryInput | None = None) -> JobView:
    state = request.app.state
    account_id = data.account_id if data else None
    if account_id is None:
        async with state.db_manager.read_session() as session:
            ids = list(await session.scalars(select(Account.id).limit(2)))
        if len(ids) != 1:
            raise AppError(422, "VALIDATION_ERROR", "An account ID is required")
        account_id = ids[0]
    return await state.coordinator.enqueue(
        account_id, "retry_downloads", "single", failed_only=True
    )
