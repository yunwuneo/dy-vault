import asyncio
import logging
import random
from contextlib import suppress
from datetime import UTC, datetime, timedelta

from sqlalchemy import or_, select

from app.api.errors import AppError
from app.db.models import LIST_SCOPES, Account, SyncJob, format_utc, parse_utc
from app.repositories.auth_repo import SqlSessionStore
from app.services.runtime_settings import MAX_DEEP_SYNC_INTERVAL_DAYS, MAX_POLL_INTERVAL_MINUTES
from app.services.sync_coordinator import ACTIVE_JOB_STATUSES, SyncCoordinator

logger = logging.getLogger(__name__)


class SyncScheduler:
    def __init__(
        self, coordinator: SyncCoordinator, sessions: SqlSessionStore, interval: float = 30
    ):
        self.coordinator = coordinator
        self.sessions = sessions
        self.interval = interval
        self._task: asyncio.Task | None = None
        self._jitter: dict[int, tuple[tuple, float]] = {}

    def start(self) -> None:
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
        now = now or datetime.now(UTC)
        db = self.coordinator.jobs.db
        async with db.read_session() as session:
            accounts = list(
                await session.scalars(
                    select(Account).where(
                        Account.sync_enabled == 1,
                        Account.auth_status == "active",
                        or_(
                            Account.cooldown_until.is_(None),
                            Account.cooldown_until <= format_utc(now),
                        ),
                        ~select(SyncJob.id)
                        .where(
                            SyncJob.account_id == Account.id,
                            SyncJob.scope.in_(LIST_SCOPES),
                            SyncJob.status.in_(ACTIVE_JOB_STATUSES),
                        )
                        .exists(),
                    )
                )
            )
        for account in accounts:
            async with db.read_session() as session:
                # A canceled or failed attempt also advances the scheduler clock to
                # avoid immediately repeating it at each inspection.
                latest = (
                    select(SyncJob.created_at)
                    .where(
                        SyncJob.account_id == account.id,
                        SyncJob.scope == "all",
                    )
                    .order_by(SyncJob.id.desc())
                    .limit(1)
                )
                any_run = await session.scalar(latest)
                last_deep = await session.scalar(latest.where(SyncJob.mode == "deep"))
            base = parse_utc(account.credentials_updated_at or account.created_at)
            deep_due = parse_utc(last_deep) if last_deep else base
            last_run = parse_utc(any_run) if any_run else None
            jitter = self.coordinator.settings.current.jitter_minutes
            poll = min(account.poll_interval_minutes, MAX_POLL_INTERVAL_MINUTES)
            deep_interval = min(account.deep_sync_interval_days, MAX_DEEP_SYNC_INTERVAL_DAYS)
            key = (any_run, poll, jitter)
            if self._jitter.get(account.id, (None,))[0] != key:
                self._jitter[account.id] = (key, random.uniform(-jitter, jitter))
            interval = max(1, poll + self._jitter[account.id][1])
            if now >= deep_due + timedelta(days=deep_interval):
                mode = "deep"
            elif last_run is None or now >= last_run + timedelta(minutes=interval):
                mode = "incremental"
            else:
                continue
            try:
                await self.coordinator.enqueue(account.id, "all", mode, trigger="scheduled")
            except AppError as error:
                if error.code not in {
                    "NOT_FOUND",
                    "CONFLICT_JOB_RUNNING",
                    "UPSTREAM_RATE_LIMITED",
                    "ACCOUNT_UNCONFIGURED",
                    "ACCOUNT_VERIFICATION_REQUIRED",
                    "ACCOUNT_SESSION_EXPIRED",
                    "ACCOUNT_PAUSED",
                    "ACCOUNT_ERROR",
                }:
                    raise
