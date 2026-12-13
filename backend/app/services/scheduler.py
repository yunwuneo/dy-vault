import asyncio
import logging
import random
from contextlib import suppress
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING

from sqlalchemy import func, or_, select

from app.api.errors import AppError
from app.db.models import (
    LIST_SCOPES,
    Account,
    DownloadTask,
    MediaAsset,
    SyncJob,
    Work,
    format_utc,
    parse_utc,
)
from app.repositories.auth_repo import SqlSessionStore
from app.services.download_retry import due_retry_conditions
from app.services.quiet_hours import is_account_in_quiet_hours
from app.services.runtime_settings import MAX_DEEP_SYNC_INTERVAL_DAYS, MAX_POLL_INTERVAL_MINUTES
from app.services.sync_coordinator import ACTIVE_JOB_STATUSES, SyncCoordinator
from app.storage.disk_space import DiskSpaceLowError
from app.storage.manager import StorageUnavailableError, StorageWriteFrozenError

if TYPE_CHECKING:
    from app.services.storage_service import StorageMigrationService

logger = logging.getLogger(__name__)
_ENQUEUE_GAPS = {
    "NOT_FOUND",
    "CONFLICT_JOB_RUNNING",
    "UPSTREAM_RATE_LIMITED",
    "ACCOUNT_ARCHIVED",
    "ACCOUNT_UNCONFIGURED",
    "ACCOUNT_VERIFICATION_REQUIRED",
    "ACCOUNT_SESSION_EXPIRED",
    "ACCOUNT_PAUSED",
    "ACCOUNT_ERROR",
    "STORAGE_OFFLINE",
    "STORAGE_READ_ONLY",
    "STORAGE_MIGRATION_ACTIVE",
}


class SyncScheduler:
    def __init__(
        self, coordinator: SyncCoordinator, sessions: SqlSessionStore, interval: float = 30
    ):
        self.coordinator = coordinator
        self.sessions = sessions
        self.interval = interval
        self.storage_service: StorageMigrationService | None = None
        self._task: asyncio.Task | None = None
        self._jitter: dict[int, tuple[tuple, float]] = {}

    def start(self) -> None:
        if self._task is None:
            self._task = asyncio.create_task(self._loop())

    async def close(self) -> None:
        if self._task is not None:
            self._task.cancel()
            with suppress(asyncio.CancelledError):
                await self._task
            self._task = None

    async def _loop(self):
        while True:
            await asyncio.sleep(self.interval)
            try:
                await self.tick()
            except Exception as error:
                logger.error("Scheduler inspection failed (%s)", type(error).__name__)

    async def tick(self, now: datetime | None = None) -> None:
        await self.sessions.purge_expired()
        if self.storage_service is not None and not self.coordinator.works.storage.is_online:
            await self.storage_service.maybe_auto_recover(min_interval_sec=60.0)
        if not self.coordinator.works.storage.is_writable:
            return
        now = now or datetime.now(UTC)
        async with (
            self.coordinator.enqueue_lock,
            self.coordinator.jobs.db.read_session() as session,
        ):
            # Calculate jitter while serialized against account archive and deletion.
            latest = (
                select(SyncJob.created_at)
                .where(SyncJob.account_id == Account.id, SyncJob.scope == "all")
                .order_by(SyncJob.id.desc())
                .limit(1)
            )
            rows = await session.execute(
                select(
                    Account,
                    latest.scalar_subquery(),
                    latest.where(SyncJob.mode == "deep").scalar_subquery(),
                )
                .where(
                    Account.sync_enabled == 1,
                    Account.archived_at.is_(None),
                    Account.auth_status == "active",
                    or_(
                        Account.cooldown_until.is_(None), Account.cooldown_until <= format_utc(now)
                    ),
                    ~select(SyncJob.id)
                    .where(
                        SyncJob.account_id == Account.id,
                        SyncJob.scope.in_(LIST_SCOPES),
                        SyncJob.status.in_(ACTIVE_JOB_STATUSES),
                    )
                    .exists(),
                )
                .order_by(Account.id)
            )
            due = []
            jitter = self.coordinator.settings.current.jitter_minutes
            for account, any_run, last_deep in rows:
                if is_account_in_quiet_hours(
                    account.quiet_hours_enabled,
                    account.quiet_hours_json,
                    account.quiet_hours_tz_offset_minutes,
                    now,
                ):
                    continue
                base = parse_utc(account.credentials_updated_at or account.created_at)
                deep_due = parse_utc(last_deep) if last_deep else base
                last_run = parse_utc(any_run) if any_run else None
                poll = min(account.poll_interval_minutes, MAX_POLL_INTERVAL_MINUTES)
                deep_interval = min(account.deep_sync_interval_days, MAX_DEEP_SYNC_INTERVAL_DAYS)
                key = (any_run, poll, jitter)
                if self._jitter.get(account.id, (None,))[0] != key:
                    self._jitter[account.id] = (key, random.uniform(-jitter, jitter))
                interval = max(1, poll + self._jitter[account.id][1])
                if now >= deep_due + timedelta(days=deep_interval):
                    due.append((account.id, "deep"))
                elif last_run is None or now >= last_run + timedelta(minutes=interval):
                    due.append((account.id, "incremental"))
        for account_id, mode in due:
            try:
                await self.coordinator.enqueue(account_id, "all", mode, trigger="scheduled")
            except AppError as error:
                if error.code not in _ENQUEUE_GAPS:
                    raise
        await self._tick_download_retries(now)

    async def _tick_download_retries(self, now: datetime) -> None:
        coordinator = self.coordinator
        if not coordinator.settings.current.download_auto_retry_enabled:
            return
        try:
            layout = coordinator.works.storage.require_writable_layout()
            await coordinator.downloader._check_space(layout)
        except (DiskSpaceLowError, StorageUnavailableError, StorageWriteFrozenError):
            return
        async with coordinator.jobs.db.read_session() as session:
            rows = (
                await session.execute(
                    select(
                        Account.id,
                        Account.quiet_hours_enabled,
                        Account.quiet_hours_json,
                        Account.quiet_hours_tz_offset_minutes,
                    )
                    .select_from(DownloadTask)
                    .join(Account, Account.id == DownloadTask.account_id)
                    .join(MediaAsset, MediaAsset.id == DownloadTask.asset_id)
                    .join(Work, Work.id == DownloadTask.work_id)
                    .where(
                        *due_retry_conditions(format_utc(now)),
                        ~select(SyncJob.id)
                        .where(
                            SyncJob.account_id == Account.id,
                            SyncJob.scope == "retry_downloads",
                            SyncJob.status.in_(ACTIVE_JOB_STATUSES),
                        )
                        .exists(),
                    )
                    .group_by(
                        Account.id,
                        Account.quiet_hours_enabled,
                        Account.quiet_hours_json,
                        Account.quiet_hours_tz_offset_minutes,
                    )
                    .order_by(func.min(DownloadTask.next_retry_at), Account.id)
                )
            ).all()
        accounts = [
            account_id
            for account_id, enabled, quiet_hours_json, tz_offset in rows
            if not is_account_in_quiet_hours(enabled, quiet_hours_json, tz_offset, now)
        ]
        for account_id in accounts:
            try:
                await coordinator.enqueue(
                    account_id,
                    "retry_downloads",
                    "single",
                    trigger="scheduled",
                    auto_retry=True,
                )
            except AppError as error:
                if error.code not in _ENQUEUE_GAPS:
                    raise
