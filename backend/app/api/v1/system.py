import asyncio
import shutil

from fastapi import APIRouter, Request
from pydantic import BaseModel
from sqlalchemy import case, func, select

from app import __version__
from app.api.v1.common import Protected
from app.api.v1.schemas import AuthMode, WorkType
from app.db.models import ARCHIVE_STATUSES, WORK_TYPES, Collection, SyncJob, SystemEvent, Work

router = APIRouter(prefix="/system", tags=["system"])


class Health(BaseModel):
    status: str
    version: str
    auth_mode: AuthMode


class Stats(BaseModel):
    total_works: int
    archived_works: int
    pending_or_failed_works: int
    unavailable_works: int
    by_work_type: dict[WorkType, int]
    by_archive_status: dict[str, int]
    total_collections: int
    total_size_bytes: int
    data_free_bytes: int
    library_free_bytes: int
    last_sync_at: str | None
    unacknowledged_events: int


@router.get("/health")
async def health(request: Request) -> Health:
    return Health(status="ok", version=__version__, auth_mode=request.app.state.settings.auth_mode)


@router.get("/stats", dependencies=Protected)
async def stats(request: Request) -> Stats:
    state = request.app.state
    async with state.db_manager.read_session() as session:
        count, unavailable, size = (
            await session.execute(
                select(
                    func.count(Work.id),
                    func.sum(case((Work.availability != "active", 1), else_=0)),
                    func.sum(Work.total_size_bytes),
                )
            )
        ).one()
        by_type = dict.fromkeys(WORK_TYPES, 0)
        by_type.update(
            (
                await session.execute(
                    select(
                        Work.work_type,
                        func.count(Work.id),
                    ).group_by(Work.work_type)
                )
            ).all()
        )
        by_archive = dict.fromkeys(ARCHIVE_STATUSES, 0)
        by_archive.update(
            (
                await session.execute(
                    select(Work.archive_status, func.count(Work.id)).group_by(Work.archive_status)
                )
            ).all()
        )
        collections = await session.scalar(select(func.count(Collection.id)))
        last_sync = await session.scalar(
            select(func.max(SyncJob.finished_at)).where(
                SyncJob.status.in_(("succeeded", "partial_succeeded")),
                SyncJob.mode.in_(("deep", "incremental")),
            )
        )
        events = await session.scalar(
            select(func.count(SystemEvent.id)).where(
                SystemEvent.acknowledged_at.is_(None),
                SystemEvent.level.in_(("warning", "error")),
            )
        )
    data, library = await asyncio.gather(
        asyncio.to_thread(shutil.disk_usage, state.settings.data_dir),
        asyncio.to_thread(shutil.disk_usage, state.settings.library_dir),
    )
    return Stats(
        total_works=count,
        archived_works=by_archive["archived"],
        pending_or_failed_works=sum(
            by_archive[status] for status in ("pending", "downloading", "partial", "failed")
        ),
        unavailable_works=unavailable or 0,
        by_work_type=by_type,
        by_archive_status=by_archive,
        total_collections=collections,
        total_size_bytes=size or 0,
        data_free_bytes=data.free,
        library_free_bytes=library.free,
        last_sync_at=last_sync,
        unacknowledged_events=events,
    )
