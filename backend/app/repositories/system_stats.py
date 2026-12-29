"""Read-only aggregates shared by the system statistics endpoints."""

import asyncio
import logging
import re
import shutil
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime, time, timedelta, timezone
from pathlib import Path
from typing import Any

from sqlalchemy import case, func, literal, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased
from sqlalchemy.sql.selectable import CTE, FromClause

from app.db.models import (
    ARCHIVE_STATUSES,
    AVAILABILITIES,
    WORK_TYPES,
    Account,
    Collection,
    CollectionItem,
    Creator,
    CreatorWork,
    DownloadTask,
    MediaAsset,
    SyncJob,
    SystemEvent,
    Work,
    WorkInteraction,
    WorkRelation,
    format_utc,
)
from app.repositories.creators_repo import CREATOR_SCOPES, creator_job_join
from app.repositories.jobs_repo import account_fields
from app.security.redaction import redact_text
from app.services.download_retry import (
    FAILED_DOWNLOAD_STATUSES,
    RETRYABLE_DOWNLOAD_ERROR_CODES,
    scheduled_retry_condition,
)
from app.storage.manager import StorageManager

logger = logging.getLogger(__name__)

DASHBOARD_ATTENTION_LIMIT = 10
DASHBOARD_RECENT_JOBS_LIMIT = 8
_ACTIVE_DOWNLOAD_STATUSES = ("queued", "running")
_RETRY_ASSET_STATUSES = ("pending", "failed")
_ATTENTION_STATES = ("exhausted", "non_retryable", "paused_account")
_SUMMARY_URL = re.compile(r"(?:https?|socks5h?|wss?)://[^\s<>]+", re.IGNORECASE)


@dataclass(frozen=True)
class WorkTotals:
    total_works: int
    total_size_bytes: int
    unavailable_works: int
    unavailable_retained_works: int
    by_archive_status: dict[str, int]
    by_work_type: dict[str, int]
    size_by_work_type: dict[str, int]
    by_availability: dict[str, int]
    by_codec: dict[str, int]

    @property
    def archived_works(self) -> int:
        return self.by_archive_status["archived"]

    @property
    def pending_or_failed_works(self) -> int:
        statuses = ("pending", "downloading", "partial", "failed")
        return sum(self.by_archive_status[status] for status in statuses)


@dataclass(frozen=True)
class DownloadTotals:
    queued: int
    running: int
    scheduled_retry: int = 0
    paused_account_retry: int = 0
    exhausted: int = 0
    non_retryable: int = 0
    attention_items: list[dict[str, Any]] = field(default_factory=list)

    @property
    def pending_retry(self) -> int:
        return self.scheduled_retry + self.paused_account_retry

    @property
    def manual_attention(self) -> int:
        return self.exhausted + self.non_retryable

    @property
    def attention_total(self) -> int:
        return self.manual_attention + self.paused_account_retry


def scoped_works(account_id: int | None) -> FromClause:
    works = Work.__table__
    if account_id is None:
        return works
    relations = select(WorkRelation.work_id).where(
        WorkRelation.account_id.is_not(None), WorkRelation.account_id == account_id,
    )
    memberships = (
        select(CollectionItem.work_id)
        .join(Collection, Collection.id == CollectionItem.collection_id)
        .where(Collection.account_id == account_id)
    )
    creator_links = select(CreatorWork.work_id).join(Creator).where(Creator.account_id == account_id)
    interactions = select(WorkInteraction.work_id).where(
        WorkInteraction.account_id == account_id,
        or_(WorkInteraction.liked == 1, WorkInteraction.bookmarked == 1),
    )
    owned = relations.union(memberships, creator_links, interactions).cte("owned_works")
    return works.join(owned, owned.c.work_id == Work.id)


async def read_work_totals(session: AsyncSession, works: FromClause) -> WorkTotals:
    unavailable = Work.availability != "active"
    known_codec = Work.primary_codec.is_not(None)
    codecs = {
        "h264": Work.primary_codec == "h264",
        "hevc": Work.primary_codec == "hevc",
        "other": known_codec & Work.primary_codec.not_in(("h264", "hevc")),
        "unknown": (Work.work_type == "video") & Work.primary_codec.is_(None),
    }
    statement = select(
        func.count().label("total_works"),
        func.coalesce(func.sum(Work.total_size_bytes), 0).label("total_size_bytes"),
        func.count().filter(unavailable).label("unavailable_works"),
        func.count().filter(unavailable, Work.archive_status.in_(("archived", "partial")))
        .label("unavailable_retained_works"),
        *(
            func.count().filter(Work.archive_status == status).label(f"archive_{status}")
            for status in ARCHIVE_STATUSES
        ),
        *(func.count().filter(Work.work_type == kind).label(f"type_{kind}") for kind in WORK_TYPES),
        *(
            func.coalesce(func.sum(Work.total_size_bytes).filter(Work.work_type == kind), 0)
            .label(f"size_{kind}")
            for kind in WORK_TYPES
        ),
        *(
            func.count().filter(Work.availability == status).label(f"availability_{status}")
            for status in AVAILABILITIES
        ),
        *(
            func.count().filter(condition).label(f"codec_{codec}")
            for codec, condition in codecs.items()
        ),
    ).select_from(works)
    row = (await session.execute(statement)).mappings().one()
    return WorkTotals(
        total_works=row["total_works"],
        total_size_bytes=row["total_size_bytes"],
        unavailable_works=row["unavailable_works"],
        unavailable_retained_works=row["unavailable_retained_works"],
        by_archive_status={status: row[f"archive_{status}"] for status in ARCHIVE_STATUSES},
        by_work_type={kind: row[f"type_{kind}"] for kind in WORK_TYPES},
        size_by_work_type={kind: row[f"size_{kind}"] for kind in WORK_TYPES},
        by_availability={status: row[f"availability_{status}"] for status in AVAILABILITIES},
        by_codec={codec: row[f"codec_{codec}"] for codec in codecs},
    )


async def read_activity_totals(
    session: AsyncSession, account_id: int | None,
) -> dict[str, int | str | None]:
    collections = select(func.count(Collection.id))
    creators = select(func.count(Creator.id)).where(Creator.state == "active")
    last_sync = select(func.max(SyncJob.finished_at)).where(
        SyncJob.status.in_(("succeeded", "partial_succeeded")),
        SyncJob.mode.in_(("deep", "incremental")),
    )
    events = select(func.count(SystemEvent.id)).where(
        SystemEvent.acknowledged_at.is_(None), SystemEvent.level.in_(("warning", "error")),
    )
    if account_id is not None:
        collections = collections.where(Collection.account_id == account_id)
        creators = creators.where(Creator.account_id == account_id)
        last_sync = last_sync.where(SyncJob.account_id == account_id)
        events = events.where(SystemEvent.account_id == account_id)
    statement = select(
        collections.scalar_subquery().label("total_collections"),
        creators.scalar_subquery().label("total_creators"),
        last_sync.scalar_subquery().label("last_sync_at"),
        events.scalar_subquery().label("unacknowledged_events"),
    )
    return dict((await session.execute(statement)).mappings().one())


async def read_sources(session: AsyncSession, account_id: int | None) -> dict[str, int]:
    counts = dict.fromkeys(("like", "bookmark", "collection", "manual_url", "local_import", "creator"), 0)
    relations = select(
        WorkRelation.source_type, func.count(WorkRelation.work_id.distinct()),
    ).where(WorkRelation.source_type.not_in(("like", "bookmark"))).group_by(WorkRelation.source_type)
    memberships = select(func.count(CollectionItem.work_id.distinct()))
    creator_links = select(func.count(CreatorWork.work_id.distinct()))
    if account_id is not None:
        relations = relations.where(
            WorkRelation.account_id.is_not(None), WorkRelation.account_id == account_id,
        )
        memberships = memberships.join(Collection).where(Collection.account_id == account_id)
        creator_links = creator_links.join(Creator).where(Creator.account_id == account_id)
    counts.update((await session.execute(relations)).all())
    for source_type, flag in (("like", WorkInteraction.liked), ("bookmark", WorkInteraction.bookmarked)):
        cleared = (
            select(WorkInteraction.id)
            .where(
                WorkInteraction.work_id == WorkRelation.work_id,
                WorkInteraction.account_id == WorkRelation.account_id,
                flag == 0,
            )
            .exists()
        )
        rel_ids = select(WorkRelation.work_id).where(
            WorkRelation.source_type == source_type,
            ~cleared,
        )
        int_ids = select(WorkInteraction.work_id).where(flag == 1)
        if account_id is not None:
            rel_ids = rel_ids.where(
                WorkRelation.account_id.is_not(None), WorkRelation.account_id == account_id,
            )
            int_ids = int_ids.where(WorkInteraction.account_id == account_id)
        union_ids = rel_ids.union(int_ids).subquery()
        counts[source_type] = await session.scalar(select(func.count()).select_from(union_ids)) or 0
    counts["collection"] = await session.scalar(memberships)
    counts["creator"] = await session.scalar(creator_links)
    return counts


def _classified_downloads(account_id: int | None) -> CTE:
    active = aliased(DownloadTask)
    active_on_asset = select(active.id).where(
        active.asset_id == DownloadTask.asset_id, active.status.in_(_ACTIVE_DOWNLOAD_STATUSES),
    ).exists()
    representatives = (
        select(func.coalesce(
            func.max(case((scheduled_retry_condition(), DownloadTask.id))),
            func.max(DownloadTask.id),
        ).label("id"))
        .join(MediaAsset, MediaAsset.id == DownloadTask.asset_id)
        .join(Work, Work.id == DownloadTask.work_id)
        .where(
            DownloadTask.status.in_(FAILED_DOWNLOAD_STATUSES),
            MediaAsset.status.in_(_RETRY_ASSET_STATUSES),
            Work.availability == "active",
            ~Work.aweme_id.startswith("local_", autoescape=True),
            ~active_on_asset,
        )
        .group_by(DownloadTask.asset_id)
        .cte("representative_downloads")
    )
    retry_state = case(
        (
            DownloadTask.next_retry_at.is_not(None) & Account.archived_at.is_(None)
            & (Account.auth_status == "active"),
            "scheduled",
        ),
        (DownloadTask.next_retry_at.is_not(None), "paused_account"),
        (
            DownloadTask.error_code.in_(sorted(RETRYABLE_DOWNLOAD_ERROR_CODES))
            & (DownloadTask.attempt_count >= DownloadTask.max_attempts),
            "exhausted",
        ),
        else_="non_retryable",
    )
    # Pick the owner globally before applying the requested account scope.
    classified = (
        select(DownloadTask.id, retry_state.label("retry_state"))
        .join(representatives, representatives.c.id == DownloadTask.id)
        .outerjoin(Account, Account.id == DownloadTask.account_id)
    )
    if account_id is not None:
        classified = classified.where(DownloadTask.account_id == account_id)
    return classified.cte("classified_downloads")


async def _read_attention_items(session: AsyncSession, classified: CTE) -> list[dict[str, Any]]:
    state = classified.c.retry_state
    priority = case({key: rank for rank, key in enumerate(_ATTENTION_STATES)}, value=state)
    latest = func.coalesce(DownloadTask.finished_at, DownloadTask.updated_at, DownloadTask.created_at)
    statement = (
        select(
            DownloadTask, Account, Work.aweme_id, Work.desc_text,
            MediaAsset.role, MediaAsset.sort_order, state,
        )
        .join(classified, classified.c.id == DownloadTask.id)
        .outerjoin(Account, Account.id == DownloadTask.account_id)
        .join(Work, Work.id == DownloadTask.work_id)
        .join(MediaAsset, MediaAsset.id == DownloadTask.asset_id)
        .where(state.in_(_ATTENTION_STATES))
        .order_by(priority, latest.desc(), DownloadTask.id.desc())
        .limit(DASHBOARD_ATTENTION_LIMIT)
    )
    return [
        {
            "id": task.id,
            "job_id": task.job_id,
            "work_id": task.work_id,
            "aweme_id": aweme_id,
            "work_desc": " ".join(desc.split())[:120],
            "asset_id": task.asset_id,
            "asset_role": role,
            "asset_sort_order": sort_order,
            "account_id": task.account_id,
            **account_fields(account),
            "status": task.status,
            "retry_state": retry_state,
            "error_code": task.error_code,
            "last_error": sanitize_summary_error(task.last_error),
            "attempt_count": task.attempt_count,
            "max_attempts": task.max_attempts,
            "next_retry_at": task.next_retry_at if retry_state == "paused_account" else None,
            "finished_at": task.finished_at,
            "updated_at": task.updated_at,
        }
        for task, account, aweme_id, desc, role, sort_order, retry_state in (
            await session.execute(statement)
        )
    ]


async def read_download_totals(
    session: AsyncSession, account_id: int | None, *, include_attention: bool = False,
) -> DownloadTotals:
    active = (
        select(DownloadTask.status, func.count())
        .where(DownloadTask.status.in_(_ACTIVE_DOWNLOAD_STATUSES))
        .group_by(DownloadTask.status)
    )
    if account_id is not None:
        active = active.where(DownloadTask.account_id == account_id)
    counts = dict.fromkeys(_ACTIVE_DOWNLOAD_STATUSES, 0)
    counts.update((await session.execute(active)).all())
    eligible = (
        select(literal(1)).select_from(MediaAsset)
        .where(MediaAsset.status.in_(_RETRY_ASSET_STATUSES)).limit(1)
    )
    if await session.scalar(eligible) is None:
        return DownloadTotals(**counts)

    classified = _classified_downloads(account_id)
    state = classified.c.retry_state
    statement = select(state, func.count()).group_by(state)
    states = dict((await session.execute(statement)).all())
    attention = (
        await _read_attention_items(session, classified)
        if include_attention and any(states.get(key) for key in _ATTENTION_STATES)
        else []
    )
    return DownloadTotals(
        **counts,
        scheduled_retry=states.get("scheduled", 0),
        paused_account_retry=states.get("paused_account", 0),
        exhausted=states.get("exhausted", 0),
        non_retryable=states.get("non_retryable", 0),
        attention_items=attention,
    )


async def read_trend(
    session: AsyncSession, works: FromClause, *, now: datetime, days: int, tz_offset_minutes: int,
) -> list[dict[str, str | int]]:
    tz = timezone(timedelta(minutes=tz_offset_minutes))
    today = now.astimezone(tz).date()
    first_day = today - timedelta(days=days - 1)
    window_start = format_utc(datetime.combine(first_day, time.min, tz))
    window_end = format_utc(datetime.combine(today + timedelta(days=1), time.min, tz))
    offset = literal(f"{tz_offset_minutes:+d} minutes")
    counts = []
    for column, filters in (
        (Work.first_seen_at, ()),
        (Work.archived_at, (Work.archive_status == "archived", Work.archived_at.is_not(None))),
    ):
        # SQLite date() can round fractional seconds into the next day.
        day = func.date(func.substr(column, 1, 19), offset)
        statement = (
            select(day, func.count()).select_from(works)
            .where(*filters, column >= window_start, column < window_end).group_by(day)
        )
        counts.append(dict((await session.execute(statement)).all()))
    discovered, archived = counts
    points = []
    for delta in range(days):
        date = (first_day + timedelta(days=delta)).isoformat()
        points.append({
            "date": date, "discovered": discovered.get(date, 0), "archived": archived.get(date, 0),
        })
    return points


async def read_recent_jobs(
    session: AsyncSession, account_id: int | None, *, include_creator_scopes: bool = False,
    scope: str | None = None,
) -> Sequence[tuple[SyncJob, Account, str | None]]:
    statement = (select(SyncJob, Account, Creator.nickname).select_from(SyncJob).join(Account)
                 .outerjoin(Creator, creator_job_join()).order_by(SyncJob.id.desc()))
    if not include_creator_scopes and scope not in CREATOR_SCOPES:
        statement = statement.where(SyncJob.scope.not_in(CREATOR_SCOPES))
    if scope is not None:
        statement = statement.where(SyncJob.scope == scope)
    if account_id is not None:
        statement = statement.where(SyncJob.account_id == account_id)
    return (await session.execute(statement.limit(DASHBOARD_RECENT_JOBS_LIMIT))).tuples().all()


def _read_disk_usage(
    path: Path, label: str,
) -> tuple[int | None, int | None, int | None, int | None]:
    try:
        total, used, free = shutil.disk_usage(path)
        return total, used, free, path.stat().st_dev
    except OSError as exc:
        logger.warning("Disk usage probe failed for %s (errno=%s)", label, exc.errno)
        return None, None, None, None


async def read_disk_usage(data_dir: Path, storage: StorageManager) -> dict[str, int | bool | None]:
    library_dir = storage.configured_dir

    async def library_usage() -> tuple[int | None, int | None, int | None, int | None]:
        if storage.is_readable:
            try:
                usage = await storage.run_probe(lambda: _read_disk_usage(library_dir, "library"))
                if storage.is_readable and library_dir == storage.configured_dir:
                    return usage
            except TimeoutError:
                pass
        return None, None, None, None

    (data_total, data_used, data_free, data_dev), (lib_total, lib_used, lib_free, lib_dev) = (
        await asyncio.gather(asyncio.to_thread(_read_disk_usage, data_dir, "data"), library_usage())
    )
    return {
        "data_total_bytes": data_total,
        "data_used_bytes": data_used,
        "data_free_bytes": data_free,
        "library_total_bytes": lib_total,
        "library_used_bytes": lib_used,
        "library_free_bytes": lib_free,
        "same_filesystem": None if data_dev is None or lib_dev is None else data_dev == lib_dev,
    }


def sanitize_summary_error(value: str | None, *, max_len: int = 240) -> str | None:
    if value is None:
        return None
    if max_len <= 0:
        return ""
    summary = " ".join(_SUMMARY_URL.sub("[URL_REDACTED]", redact_text(value)).split())
    return summary if len(summary) <= max_len else summary[:max_len - 1] + "…"
