import asyncio
import json
import logging
import random
from collections import deque
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any, TypeVar
from weakref import WeakValueDictionary

from sqlalchemy import func, or_, select, update
from sqlalchemy.orm import aliased

from app.api.errors import AppError
from app.collectors.base import (
    AccountCredentials,
    CollectedCollection,
    CollectedCreatorProfile,
    CollectedWork,
    CollectorAdapter,
)
from app.collectors.errors import (
    CollectorError,
    ContentUnavailableError,
    CreatorUnavailableError,
    RateLimitedError,
    SessionExpiredError,
    VerificationRequiredError,
)
from app.db.models import (
    LIST_SCOPES,
    Account,
    Collection,
    CollectionItem,
    Creator,
    CreatorWork,
    DownloadTask,
    MediaAsset,
    SyncCursor,
    SyncJob,
    Work,
    WorkRelation,
    parse_utc,
    utc_now,
)
from app.repositories.creators_repo import apply_creator_profile, enabled_creators
from app.repositories.jobs_repo import JobsRepository, account_fields
from app.repositories.work_query import work_belongs_to_account
from app.repositories.works_repo import WorksRepository, record_change
from app.services.account_service import AUTH_FAILURES, AccountService
from app.services.creator_service import require_creator, require_syncable_creator
from app.services.download_retry import due_retry_conditions, pending_retry_condition
from app.services.downloader import DiskSpaceLowError, MediaDownloader
from app.services.event_bus import EventBus
from app.services.notifier import Notifier
from app.services.runtime_settings import SettingsStore
from app.storage.layout import is_local_work_id
from app.storage.manager import StorageUnavailableError, StorageWriteFrozenError

_RECOVER_DOWNLOAD_CODES = (
    "STARTUP_RECOVERY",
    "STORAGE_OFFLINE",
    "STORAGE_READ_ONLY",
    "STORAGE_MIGRATION_ACTIVE",
)

logger = logging.getLogger(__name__)
ACTIVE_JOB_STATUSES = ("queued", "running")
CURSOR_LOOP_CODE = "CURSOR_LOOP_DETECTED"
_IMMEDIATE_COOLDOWN_RATE_LIMIT_CODES = frozenset({"ARGUS_REJECTED", "GATEWAY_REJECTED"})
_PROGRESSIVE_COOLDOWN_STEPS_SEC = (300.0, 900.0, 2700.0, 7200.0, 21600.0)
_TRANSIENT_SYNC_ERROR_CODES = (
    "UPSTREAM_ERROR",
    "UPSTREAM_RATE_LIMITED",
    "INCOMPLETE_POST_PAGE",
    "ANOMALOUS_EMPTY_SYNC",
)
T = TypeVar("T")


class CursorLoop(Exception):
    pass


class JobCanceled(Exception):
    pass


def job_payload(job: SyncJob, account: Account | None = None) -> dict:
    return {
        **{column.name: getattr(job, column.name) for column in SyncJob.__table__.columns},
        **account_fields(account, empty_label=True),
    }


@dataclass
class Run:
    job: SyncJob
    account: Account
    adapter: CollectorAdapter
    credentials: AccountCredentials
    cancellation: asyncio.Event
    refreshed: set[str] = field(default_factory=set)
    refresh_failures: int = 0
    anomalous: bool = False
    anomaly_code: str | None = None
    completed_dimensions: list[str] = field(default_factory=list)

    def check_canceled(self) -> None:
        if self.cancellation.is_set():
            raise JobCanceled


@dataclass(frozen=True)
class Dimension:
    key: str
    collection: Collection | None = None
    creator: Creator | None = None

    def present(self, account_id: int):
        if self.creator is not None:
            return CreatorWork, (
                CreatorWork.creator_id == self.creator.id,
                CreatorWork.has_remote_source == 1,
                CreatorWork.state == "present",
            )
        if self.key == "collections":
            return Collection, (Collection.account_id == account_id, Collection.state == "present")
        if self.collection:
            return CollectionItem, (
                CollectionItem.collection_id == self.collection.id,
                CollectionItem.state == "present",
            )
        return WorkRelation, (
            WorkRelation.account_id == account_id,
            WorkRelation.source_type == self.key,
            WorkRelation.state == "present",
        )


class SyncCoordinator:
    def __init__(
        self,
        jobs: JobsRepository,
        works: WorksRepository,
        accounts: AccountService,
        downloader: MediaDownloader,
        settings: SettingsStore,
        bus: EventBus,
        notifier: Notifier,
    ):
        self.jobs = jobs
        self.works = works
        self.accounts = accounts
        self.downloader = downloader
        self.settings = settings
        self.bus = bus
        self.creator_meta_refresh: Callable[[int], Awaitable[None]] | None = None
        self.notifier = notifier
        self._workers: dict[int, asyncio.Task] = {}
        self._cancel: dict[int, asyncio.Event] = {}
        self._finish_locks: WeakValueDictionary[int, asyncio.Lock] = WeakValueDictionary()
        self.enqueue_lock = asyncio.Lock()
        self._stopping = False
        self.startup_lock = asyncio.Lock()
        self._startup_initialized = False
        self._slots = asyncio.Condition()
        self._waiting: deque[int] = deque()
        self._active_accounts: set[int] = set()
        self._last_start: tuple[int, float] | None = None

    async def settings_changed(self) -> None:
        async with self._slots:
            self._slots.notify_all()

    async def _acquire_slot(self, job: SyncJob, cancellation: asyncio.Event) -> bool:
        account_id = job.account_id
        loop = asyncio.get_running_loop()
        async with self._slots:
            if account_id not in self._waiting:
                self._waiting.append(account_id)
            try:
                current = await self.jobs.get(SyncJob, job.id)
                if current is None or current.status != "queued":
                    return False
                while not self._stopping and not cancellation.is_set():
                    delay = None
                    config = self.settings.current
                    if (
                        self._waiting[0] == account_id
                        and len(self._active_accounts) < config.max_concurrent_sync_accounts
                    ):
                        delay = 0
                        if self._last_start and self._last_start[0] != account_id:
                            delay = (
                                self._last_start[1] + config.account_sync_stagger_sec - loop.time()
                            )
                        if delay <= 0:
                            self._active_accounts.add(account_id)
                            self._last_start = (account_id, loop.time())
                            return True
                    try:
                        async with asyncio.timeout(delay):
                            await self._slots.wait()
                    except TimeoutError:
                        continue
                return False
            finally:
                self._waiting.remove(account_id)
                self._slots.notify_all()

    async def _release_slot(self, account_id: int) -> None:
        async with self._slots:
            self._active_accounts.discard(account_id)
            self._slots.notify_all()

    def has_active_workers(self) -> bool:
        return any(not worker.done() for worker in self._workers.values())

    async def start(self) -> None:
        await self.on_storage_online(force_startup_checks=True)

    async def on_storage_online(self, *, force_startup_checks: bool = False) -> None:
        async with self.startup_lock:
            if self._stopping or not self.works.storage.is_writable:
                return
            if force_startup_checks or not self._startup_initialized:
                await self.works.cleanup_ignored_article_works()
                self._startup_initialized = True
            await self._recover_queued_jobs()

    async def _recover_queued_jobs(self) -> None:
        queued_retry = aliased(SyncJob)
        async with self.jobs.db.read_session() as session:
            queued = list(
                await session.scalars(
                    select(SyncJob.account_id)
                    .join(Account)
                    .where(SyncJob.status == "queued", Account.archived_at.is_(None))
                    .group_by(SyncJob.account_id)
                    .order_by(func.min(SyncJob.id))
                )
            )
            recovered = list(
                await session.scalars(
                    select(SyncJob.account_id)
                    .join(DownloadTask, DownloadTask.job_id == SyncJob.id)
                    .join(Account, Account.id == SyncJob.account_id)
                    .where(
                        SyncJob.error_code.in_(_RECOVER_DOWNLOAD_CODES),
                        DownloadTask.status == "queued",
                        Account.auth_status == "active",
                        Account.archived_at.is_(None),
                        ~select(queued_retry.id)
                        .where(
                            queued_retry.account_id == SyncJob.account_id,
                            queued_retry.scope == "retry_downloads",
                            queued_retry.status == "queued",
                            queued_retry.current_stage.is_(None),
                        )
                        .exists(),
                    )
                    .distinct()
                )
            )
        for account_id in queued:
            self.wake(account_id)
        for account_id in recovered:
            try:
                await self.enqueue(
                    account_id, "retry_downloads", "single", trigger="startup_recovery"
                )
            except AppError as error:
                if error.code not in {
                    "UPSTREAM_RATE_LIMITED",
                    "ACCOUNT_ARCHIVED",
                    "STORAGE_OFFLINE",
                    "STORAGE_READ_ONLY",
                    "STORAGE_MIGRATION_ACTIVE",
                }:
                    raise

    async def close(self) -> None:
        self._stopping = True
        for event in self._cancel.values():
            event.set()
        await self.settings_changed()
        workers = list(self._workers.values())
        if workers:
            _, pending = await asyncio.wait(workers, timeout=5)
            for worker in pending:
                worker.cancel()
            await asyncio.gather(*workers, return_exceptions=True)

    async def enqueue(
        self,
        account_id: int,
        scope: str,
        mode: str,
        *,
        collection_id: int | None = None,
        creator_id: int | None = None,
        trigger: str = "manual",
        work_id: int | None = None,
        failed_only: bool = False,
        auto_retry: bool = False,
    ) -> SyncJob:
        if (scope == "single_creator") != (creator_id is not None) or (
            scope == "single_collection"
        ) != (collection_id is not None):
            raise AppError(422, "VALIDATION_ERROR", "Invalid sync scope and target combination")
        if scope in {"creators", "single_creator"} and mode not in {"incremental", "deep"}:
            raise AppError(422, "VALIDATION_ERROR", "Invalid creator sync mode")
        async with self.enqueue_lock:
            self.works.storage.require_writable_layout()
            account = await self.accounts.get(account_id)
            async with self.jobs.db.write_transaction() as session:
                if creator_id is not None:
                    creator = require_creator(await session.get(Creator, creator_id), account_id)
                    require_syncable_creator(creator)
                self.accounts.require_sync_ready(account)
                if collection_id is not None:
                    collection = await session.get(Collection, collection_id)
                    if collection is None or collection.account_id != account_id:
                        raise AppError(404, "NOT_FOUND", "Collection not found for this account")
                    if collection.state != "present":
                        raise AppError(422, "VALIDATION_ERROR", "Collection was removed upstream")
                if scope in LIST_SCOPES and await session.scalar(
                    select(SyncJob.id)
                    .where(
                        SyncJob.account_id == account_id,
                        SyncJob.scope.in_(LIST_SCOPES),
                        SyncJob.status.in_(ACTIVE_JOB_STATUSES),
                    )
                    .limit(1)
                ):
                    raise AppError(
                        409, "CONFLICT_JOB_RUNNING", "A list sync is already queued or running"
                    )
                if (
                    auto_retry
                    and await session.scalar(
                        select(SyncJob.id)
                        .where(
                            SyncJob.account_id == account_id,
                            SyncJob.scope == "retry_downloads",
                            SyncJob.status.in_(ACTIVE_JOB_STATUSES),
                        )
                        .limit(1)
                    )
                    is not None
                ):
                    raise AppError(
                        409,
                        "CONFLICT_JOB_RUNNING",
                        "An automatic retry is already queued or running",
                    )
                job = SyncJob(
                    account_id=account_id,
                    scope=scope,
                    mode=mode,
                    trigger=trigger,
                    target_ref=str(creator_id or collection_id)
                    if creator_id or collection_id
                    else None,
                    current_stage=(
                        f"retry_work:{work_id}"
                        if work_id is not None
                        else "retry_failed"
                        if failed_only
                        else "auto_retry"
                        if auto_retry
                        else None
                    ),
                )
                session.add(job)
                await session.flush()
            await self.submitted(job, account)
            return job

    async def submitted(self, job: SyncJob, account: Account | None = None) -> None:
        account = account or await self.jobs.get(Account, job.account_id)
        self.bus.publish("job.updated", job_payload(job, account))
        self.wake(job.account_id)

    def wake(self, account_id: int) -> None:
        if (
            not self._stopping
            and self.works.storage.is_writable
            and account_id not in self._workers
        ):
            self._waiting.append(account_id)
            self._workers[account_id] = asyncio.create_task(self._worker(account_id))

    async def _change(self, job: SyncJob, **values) -> None:
        account = await self.jobs.get(Account, job.account_id)
        updated = await self.jobs.update(SyncJob, job.id, **values)
        for key, value in values.items():
            setattr(job, key, value)
        self.bus.publish("job.updated", job_payload(updated, account))

    async def cancel_job(self, job_id: int) -> SyncJob:
        async with self._finish_locks.setdefault(job_id, asyncio.Lock()):
            job = await self.jobs.get(SyncJob, job_id)
            if job is None:
                raise AppError(404, "NOT_FOUND", "Sync job not found")
            if job.status == "queued":
                await self._terminal(job, "canceled", "USER_CANCELED", "Canceled by the user")
                if cancellation := self._cancel.get(job.id):
                    cancellation.set()
                await self.settings_changed()
            elif job.status == "running":
                self._cancel.setdefault(job.id, asyncio.Event()).set()
                await self._change(job, current_stage="canceling")
            return job

    async def _terminal(
        self,
        job: SyncJob,
        status: str,
        code: str | None = None,
        message: str | None = None,
        **fields,
    ) -> None:
        await self.downloader.close_queued(job.id, recover=code in _RECOVER_DOWNLOAD_CODES)
        if status in {"paused_auth", "paused_verification"}:
            async with self.jobs.db.write_transaction() as session:
                await session.execute(
                    update(DownloadTask)
                    .where(
                        DownloadTask.job_id == job.id,
                        DownloadTask.next_retry_at.is_not(None),
                    )
                    .values(next_retry_at=None)
                )
        if status in {"paused_auth", "paused_verification", "failed", "canceled"}:
            async with self.jobs.db.read_session() as session:
                latest = (
                    select(func.max(DownloadTask.id))
                    .where(
                        DownloadTask.job_id == job.id,
                    )
                    .group_by(DownloadTask.asset_id)
                )
                counts = dict(
                    (
                        await session.execute(
                            select(DownloadTask.status, func.count())
                            .where(
                                DownloadTask.id.in_(latest),
                            )
                            .group_by(DownloadTask.status)
                        )
                    ).all()
                )
            fields.update(
                assets_downloaded=counts.get("succeeded", 0),
                assets_failed=counts.get("failed", 0) + counts.get("url_expired", 0),
            )
        await self._change(
            job,
            status=status,
            error_code=code,
            error_message=message,
            current_stage=None,
            finished_at=utc_now(),
            **fields,
        )

    async def _worker(self, account_id: int) -> None:
        try:
            # Jobs are durable; read each next ID rather than keeping a second in-memory queue.
            while not self._stopping and self.works.storage.is_writable:
                async with self.jobs.db.read_session() as session:
                    job = await session.scalar(
                        select(SyncJob)
                        .where(
                            SyncJob.account_id == account_id,
                            SyncJob.status == "queued",
                        )
                        .order_by(SyncJob.id)
                        .limit(1)
                    )
                if job is None:
                    return
                cancellation = self._cancel.setdefault(job.id, asyncio.Event())
                try:
                    if await self._acquire_slot(job, cancellation):
                        try:
                            await self._run(job)
                        finally:
                            await self._release_slot(account_id)
                finally:
                    self._cancel.pop(job.id, None)
        finally:
            async with self._slots:
                if account_id in self._waiting:
                    self._waiting.remove(account_id)
                    self._slots.notify_all()
            self._workers.pop(account_id, None)
            # A submission can race the last SELECT and the worker's exit.
            if not self._stopping and self.works.storage.is_writable:
                async with self.jobs.db.read_session() as session:
                    queued = await session.scalar(
                        select(SyncJob.id)
                        .where(
                            SyncJob.account_id == account_id,
                            SyncJob.status == "queued",
                        )
                        .limit(1)
                    )
                if queued is not None:
                    self.wake(account_id)

    async def _run(self, job: SyncJob) -> None:
        stage = job.current_stage
        finish_lock = self._finish_locks.setdefault(job.id, asyncio.Lock())
        async with finish_lock:
            current = await self.jobs.get(SyncJob, job.id)
            if current.status != "queued" or self._stopping:
                return
            cancellation = self._cancel.setdefault(job.id, asyncio.Event())
            await self._change(
                job, status="running", started_at=utc_now(), current_stage="starting"
            )
        try:
            self.works.storage.require_writable_layout()
            async with self.accounts.lock(job.account_id):
                account = await self.accounts.get(job.account_id)
                self.accounts.require_sync_ready(account)
                run = Run(
                    job,
                    account,
                    self.accounts.adapter(account),
                    await self.accounts.credentials(account),
                    cancellation,
                )
            if job.scope == "manual_url":
                await self._manual(run)
            elif job.scope == "retry_downloads":
                await self._retry(run, stage)
            else:
                await self._sync(run)
                return
            async with finish_lock:
                run.check_canceled()
                await self._terminal(job, "partial_succeeded" if job.assets_failed else "succeeded")
        except (Exception, asyncio.CancelledError) as error:
            async with finish_lock:
                match error:
                    case SessionExpiredError() | VerificationRequiredError():
                        verification = isinstance(error, VerificationRequiredError)
                        status = "verification_required" if verification else "session_expired"
                        await self.accounts.trip(
                            account.id,
                            job.id,
                            expected_credentials_updated_at=account.credentials_updated_at,
                            status=status,
                        )
                        await self._terminal(
                            job,
                            "paused_verification" if verification else "paused_auth",
                            *AUTH_FAILURES[status],
                        )
                    case RateLimitedError():
                        cooldown_until, cooldown_seconds = await self._progressive_cooldown(
                            account,
                            floor_seconds=max(300.0, error.retry_after_seconds or 0.0),
                        )
                        await self.accounts.apply_rate_limit(
                            account.id,
                            account.credentials_updated_at,
                            cooldown_until,
                        )
                        detail = self._collector_error_detail(
                            error, stage=job.current_stage, cooldown_seconds=cooldown_seconds
                        )
                        await self._problem(
                            job,
                            "UPSTREAM_RATE_LIMITED",
                            "Douyin request rate limited",
                            detail=detail,
                        )
                    case JobCanceled() if not self._stopping:
                        await self._terminal(
                            job, "canceled", "USER_CANCELED", "Canceled by the user"
                        )
                    case JobCanceled() | asyncio.CancelledError():
                        await self._terminal(
                            job, "failed", "STARTUP_RECOVERY", "Interrupted by shutdown"
                        )
                        if isinstance(error, asyncio.CancelledError):
                            raise
                    case CursorLoop() | CollectorError(code="CURSOR_LOOP_DETECTED"):
                        await self._problem(
                            job, CURSOR_LOOP_CODE, "Upstream pagination did not terminate"
                        )
                    case DiskSpaceLowError():
                        await self._problem(
                            job, "DISK_SPACE_LOW", "Insufficient free space for archiving"
                        )
                    case StorageUnavailableError() | StorageWriteFrozenError():
                        await self._terminal(job, "failed", error.code, error.message)
                    case AppError():
                        paused = {
                            "ACCOUNT_SESSION_EXPIRED": "paused_auth",
                            "ACCOUNT_VERIFICATION_REQUIRED": "paused_verification",
                        }
                        await self._terminal(
                            job, paused.get(error.code, "failed"), error.code, error.message
                        )
                    case CollectorError(code="INCOMPLETE_POST_PAGE"):
                        detail = self._collector_error_detail(error, stage=job.current_stage)
                        await self._problem(
                            job,
                            "INCOMPLETE_POST_PAGE",
                            "Douyin returned an incomplete creator page",
                            detail=detail,
                        )
                    case CollectorError():
                        await self._record_upstream_failure(job, account, error)
                    case _:
                        logger.error("Sync job %s failed (%s)", job.id, type(error).__name__)
                        await self._problem(job, "INTERNAL_ERROR", "Sync failed")
        finally:
            self._cancel.pop(job.id, None)

    @staticmethod
    def _collector_error_detail(
        error: CollectorError,
        *,
        stage: str | None = None,
        cooldown_seconds: float | None = None,
    ) -> dict[str, Any]:
        detail: dict[str, Any] = {}
        if error.code:
            detail["upstream_code"] = error.code
        if error.http_status is not None:
            detail["http_status"] = error.http_status
        if error.upstream_status_code is not None:
            detail["upstream_status_code"] = error.upstream_status_code
        if stage:
            detail["stage"] = stage
        if cooldown_seconds is not None:
            detail["cooldown_minutes"] = max(1, round(cooldown_seconds / 60))
        return detail

    async def _progressive_cooldown(
        self,
        account: Account,
        *,
        floor_seconds: float,
    ) -> tuple[datetime, float]:
        async with self.jobs.db.read_session() as session:
            recent = (
                select(SyncJob.status, SyncJob.error_code)
                .where(
                    SyncJob.account_id == account.id,
                    SyncJob.finished_at.is_not(None),
                    SyncJob.scope != "retry_downloads",
                )
                .order_by(SyncJob.id.desc())
                .limit(len(_PROGRESSIVE_COOLDOWN_STEPS_SEC))
            )
            cutoff = max(
                (t for t in (account.last_health_check_at, account.credentials_updated_at) if t),
                default=None,
            )
            if cutoff:
                recent = recent.where(SyncJob.started_at >= cutoff)
            rows = (await session.execute(recent)).all()
        streak = 0
        for status, error_code in rows:
            if status == "failed" and error_code in _TRANSIENT_SYNC_ERROR_CODES:
                streak += 1
            else:
                break
        step = _PROGRESSIVE_COOLDOWN_STEPS_SEC[
            min(streak, len(_PROGRESSIVE_COOLDOWN_STEPS_SEC) - 1)
        ]
        seconds = min(21600.0, max(floor_seconds, step))
        return datetime.now(UTC) + timedelta(seconds=seconds), seconds

    async def _record_upstream_failure(
        self, job: SyncJob, account: Account, error: CollectorError | None = None
    ) -> None:
        code = "UPSTREAM_ERROR"
        async with self.jobs.db.read_session() as session:
            recent = (
                select(SyncJob.error_code)
                .where(
                    SyncJob.account_id == account.id,
                    SyncJob.finished_at.is_not(None),
                    SyncJob.scope != "retry_downloads",
                )
                .order_by(SyncJob.id.desc())
                .limit(4)
            )
            if account.last_health_check_at:
                recent = recent.where(SyncJob.started_at >= account.last_health_check_at)
            failures = list(await session.scalars(recent))
        cooldown_seconds: float | None = None
        if job.trigger == "scheduled":
            cooldown_until, cooldown_seconds = await self._progressive_cooldown(
                account, floor_seconds=600.0
            )
            await self.accounts.apply_rate_limit(
                account.id, account.credentials_updated_at, cooldown_until
            )
        if failures == [code] * 4:
            await self.accounts.trip(
                account.id,
                job.id,
                expected_credentials_updated_at=account.credentials_updated_at,
                status="error",
                reason="Consecutive Douyin requests failed. Check the session and retry",
            )
        detail = (
            self._collector_error_detail(
                error, stage=job.current_stage, cooldown_seconds=cooldown_seconds
            )
            if error is not None
            else None
        )
        await self._problem(
            job, code, "Douyin could not complete the request", detail=detail or None
        )

    async def _problem(
        self,
        job: SyncJob,
        code: str,
        message: str,
        *,
        detail: dict[str, Any] | None = None,
    ) -> None:
        await self._terminal(job, "failed", code, message)
        await self.notifier.notify(
            "warning",
            "sync",
            code,
            message,
            account_id=job.account_id,
            job_id=job.id,
            detail=detail,
        )

    async def _page_request(self, run: Run, call: Callable[[], Awaitable[T]]) -> T:
        # Avoid hammering Argus / 403 rejections; allow at most one conservative retry on soft 429/empty responses.
        for attempt in range(2):
            run.check_canceled()
            self.works.storage.require_writable_layout()
            try:
                return await call()
            except RateLimitedError as error:
                if attempt == 1 or error.code in _IMMEDIATE_COOLDOWN_RATE_LIMIT_CODES:
                    raise
                delay = max(10.0, error.retry_after_seconds or 0.0)
                if delay > 60.0:
                    raise
                try:
                    await asyncio.wait_for(
                        run.cancellation.wait(), delay + random.uniform(0.5, 2.5)
                    )
                except TimeoutError:
                    pass
            except CollectorError as error:
                if error.code == CURSOR_LOOP_CODE:
                    raise CursorLoop from error
                raise
        raise AssertionError("Page request exhausted")

    async def _lookup(self, aweme_id: str) -> Work | None:
        async with self.jobs.db.read_session() as session:
            return await session.scalar(
                select(Work).where(
                    Work.platform == "douyin",
                    Work.aweme_id == aweme_id,
                )
            )

    async def _persist(self, collected: CollectedWork) -> Work:
        config = self.settings.current
        fields = collected.as_upsert_kwargs(config.download_video_audio_track)
        if not config.download_author_avatar:
            fields["assets"] = [
                asset for asset in fields["assets"] if asset.role != "author_avatar"
            ]
        return await self.works.upsert_work(**fields)

    async def _unavailable(self, aweme_id: str, error: ContentUnavailableError) -> Work:
        return await self.works.upsert_work(
            aweme_id,
            error.raw_payload or {"aweme_id": aweme_id},
            availability=error.availability,
            upstream_reason=error.upstream_reason,
        )

    async def _refresh(self, run: Run, work: Work, expired: set[int]) -> bool:
        if (
            is_local_work_id(work.aweme_id)
            or work.aweme_id in run.refreshed
            or run.refresh_failures >= 5
        ):
            return False
        run.check_canceled()
        run.refreshed.add(work.aweme_id)
        try:
            detail = await run.adapter.fetch_work_detail(run.credentials, work.aweme_id)
            if detail.aweme_id != work.aweme_id:
                raise CollectorError("Work identity does not match")
        except (SessionExpiredError, VerificationRequiredError, RateLimitedError):
            raise
        except ContentUnavailableError as error:
            await self._unavailable(work.aweme_id, error)
            run.refresh_failures += 1
            return False
        except CollectorError as error:
            if error.code == CURSOR_LOOP_CODE:
                raise CursorLoop from error
            run.refresh_failures += 1
            return False
        if detail.is_ignored:
            # The downloader holds the work lock while refreshing its URLs.
            await self.works.ignore_unsupported_work(work.id)
            return False
        current = await self._persist(detail)
        if current.availability == "active" and (
            detail.user_digged is not None or detail.user_collected is not None
        ):
            await self.works.sync_upstream_interaction(
                run.account.id,
                current.id,
                liked=detail.user_digged,
                bookmarked=detail.user_collected,
            )
        if current.availability == "active":
            async with self.jobs.db.read_session() as session:
                usable = await session.scalar(
                    select(MediaAsset.id)
                    .where(
                        MediaAsset.id.in_(expired),
                        MediaAsset.status == "pending",
                        MediaAsset.candidate_urls_json != "[]",
                    )
                    .limit(1)
                )
            if usable is not None:
                run.refresh_failures = 0
                return True
        run.refresh_failures += 1
        return False

    async def _download(
        self,
        run: Run,
        work: Work,
        *,
        failed_only: bool = False,
        reset_attempts: bool = False,
        due_asset_ids: set[int] | None = None,
    ) -> None:
        run.check_canceled()
        if work.availability != "active" and run.job.scope != "retry_downloads":
            return

        def canceled() -> bool:
            if not run.cancellation.is_set():
                return False
            if self._stopping:
                # Preserve interrupted downloads for startup recovery.
                raise asyncio.CancelledError
            return True

        succeeded, failed = await self.downloader.download_work(
            run.job.id,
            work,
            lambda work, expired: self._refresh(run, work, expired),
            canceled,
            account_id=run.account.id,
            failed_only=failed_only,
            reset_attempts=reset_attempts,
            due_asset_ids=due_asset_ids,
            refresh_budget_exhausted=run.refresh_failures >= 5,
        )
        if succeeded or failed:
            await self._change(
                run.job,
                assets_downloaded=run.job.assets_downloaded + succeeded,
                assets_failed=run.job.assets_failed + failed,
            )

    async def _manual(self, run: Run) -> None:
        aweme_id = run.job.target_ref
        run.check_canceled()
        if is_local_work_id(aweme_id):
            return
        existing = await self._lookup(aweme_id)
        if existing and existing.archive_status == "archived":
            return
        ignored = False
        try:
            detail = await run.adapter.fetch_work_detail(run.credentials, aweme_id)
            if detail.aweme_id != aweme_id:
                raise CollectorError("Work identity does not match")
        except ContentUnavailableError as error:
            work = await self._unavailable(aweme_id, error)
        else:
            ignored = detail.is_ignored
            work = existing if ignored and existing else await self._persist(detail)
            if ignored:
                async with self.works.work_lock(aweme_id):
                    await self.works.ignore_unsupported_work(work.id)
            elif work.availability == "active" and (
                detail.user_digged is not None or detail.user_collected is not None
            ):
                await self.works.sync_upstream_interaction(
                    run.account.id,
                    work.id,
                    liked=detail.user_digged,
                    bookmarked=detail.user_collected,
                )
        await self._change(
            run.job,
            works_seen=1,
            works_created=int(
                existing is None or (existing.is_stub and existing.archive_status == "pending")
            ),
            works_updated=int(existing is not None and existing.archive_status != "pending"),
            current_stage=run.job.current_stage if ignored else "downloading",
        )
        if not ignored:
            await self._download(run, work)

    async def _retry_due(self, run: Run) -> None:
        if not self.settings.current.download_auto_retry_enabled:
            return
        async with self.jobs.db.read_session() as session:
            due = (
                select(
                    DownloadTask.work_id,
                    DownloadTask.asset_id,
                    DownloadTask.next_retry_at,
                    DownloadTask.id,
                )
                .join(Account, Account.id == DownloadTask.account_id)
                .join(MediaAsset, MediaAsset.id == DownloadTask.asset_id)
                .join(Work, Work.id == DownloadTask.work_id)
                .where(DownloadTask.account_id == run.account.id, *due_retry_conditions(utc_now()))
                .cte()
            )
            first_works = (
                select(due.c.work_id, func.min(due.c.next_retry_at).label("due_at"))
                .group_by(due.c.work_id)
                .order_by("due_at", due.c.work_id)
                .limit(20)
                .subquery()
            )
            rows = await session.execute(
                select(Work, due.c.asset_id)
                .join(first_works, first_works.c.work_id == Work.id)
                .join(due, due.c.work_id == Work.id)
                .order_by(first_works.c.due_at, Work.id, due.c.id)
            )
            targets = {}
            for work, asset_id in rows:
                targets.setdefault(work.id, (work, set()))[1].add(asset_id)
        await self._change(run.job, current_stage="downloading")
        for work, asset_ids in targets.values():
            if (
                not is_local_work_id(work.aweme_id)
                and self.settings.current.download_auto_retry_enabled
                and not await self.works.ignore_article_if_needed(work)
            ):
                await self._download(run, work, due_asset_ids=asset_ids)

    async def _retry(self, run: Run, stage: str | None) -> None:
        if stage == "auto_retry":
            await self._retry_due(run)
            return
        failed_only = stage == "retry_failed"
        specific_work = bool(stage and stage.startswith("retry_work:"))
        async with self.jobs.db.read_session() as session:
            candidates = select(MediaAsset.id).where(
                MediaAsset.work_id == Work.id,
                MediaAsset.status.in_(("pending", "failed")),
            )
            owned_tasks = select(DownloadTask.id).where(
                DownloadTask.work_id == Work.id,
                or_(
                    DownloadTask.account_id == run.account.id,
                    (
                        DownloadTask.account_id.is_(None)
                        & select(SyncJob.id)
                        .where(
                            SyncJob.id == DownloadTask.job_id,
                            SyncJob.account_id == run.account.id,
                        )
                        .exists()
                    ),
                ),
            )
            if failed_only:
                candidates = candidates.where(
                    or_(
                        MediaAsset.status == "failed",
                        owned_tasks.where(
                            DownloadTask.asset_id == MediaAsset.id,
                            or_(DownloadTask.status == "queued", pending_retry_condition()),
                        )
                        .correlate(Work, MediaAsset)
                        .exists(),
                    )
                )
            wanted = select(Work).where(candidates.exists())
            if specific_work:
                wanted = wanted.where(Work.id == int(stage.split(":")[1]))
            else:
                wanted = wanted.where(
                    or_(
                        work_belongs_to_account(run.account.id),
                        owned_tasks.where(
                            DownloadTask.status.in_(
                                ("queued", "failed", "url_expired") if failed_only else ("queued",)
                            )
                        ).exists(),
                    )
                )
            works = list(await session.scalars(wanted.order_by(Work.id)))
        await self._change(run.job, current_stage="downloading")
        for work in works:
            if not is_local_work_id(
                work.aweme_id
            ) and not await self.works.ignore_article_if_needed(work):
                await self._download(
                    run,
                    work,
                    failed_only=failed_only,
                    reset_attempts=failed_only or specific_work,
                )

    async def _sync(self, run: Run) -> None:
        job = run.job
        scopes = json.loads(run.account.sync_scopes_json) if job.scope == "all" else [job.scope]
        sources = set()
        collection_ids = set()
        creator_ids = set()
        creators_scanned = catalog = False
        dimensions_scanned = 0

        async def scan_dimension(dimension: Dimension) -> bool:
            nonlocal dimensions_scanned
            if dimensions_scanned > 0:
                await self._pause_between_dimensions(run)
            dimensions_scanned += 1
            return await self._scan(run, dimension)

        for scope in dict.fromkeys(scopes):
            if scope in {"like", "bookmark"}:
                if await scan_dimension(Dimension(scope)):
                    sources.add(scope)
            elif scope == "single_collection":
                collection = await self._collection(run, int(job.target_ref))
                if await scan_dimension(
                    Dimension(f"collection:{collection.remote_id}", collection)
                ):
                    collection_ids.add(collection.id)
            elif scope in {"creators", "single_creator"}:
                if scope == "single_creator":
                    async with self.jobs.db.read_session() as session:
                        creator = require_creator(
                            await session.get(Creator, int(job.target_ref)), job.account_id
                        )
                        require_syncable_creator(creator)
                    creators = [creator]
                else:
                    async with self.jobs.db.read_session() as session:
                        creators = list(
                            await session.scalars(
                                enabled_creators(job.account_id).order_by(Creator.id)
                            )
                        )
                    creators_scanned = True
                for creator in creators:
                    run.check_canceled()
                    dimension = Dimension(f"creator:{creator.id}", creator=creator)
                    if await scan_dimension(dimension):
                        creator_ids.add(creator.id)
            elif scope == "collections":
                catalog = await scan_dimension(Dimension("collections"))
                if job.mode == "deep" and not catalog:
                    continue
                async with self.jobs.db.read_session() as session:
                    query = select(Collection).where(
                        Collection.account_id == job.account_id,
                        Collection.state == "present",
                    )
                    if job.mode == "deep":
                        query = query.where(Collection.last_seen_job_id == job.id)
                    collections = list(await session.scalars(query.order_by(Collection.id)))
                for collection in collections:
                    if await scan_dimension(
                        Dimension(f"collection:{collection.remote_id}", collection)
                    ):
                        collection_ids.add(collection.id)
        async with self._finish_locks.setdefault(job.id, asyncio.Lock()):
            run.check_canceled()
            missing = set()
            if job.mode == "deep":
                missing = await self.works.reconcile_deep_scan(
                    job.id,
                    completed=True,
                    completed_sources=sources,
                    catalog_completed=catalog,
                    completed_collection_ids=collection_ids,
                    creators_completed=creators_scanned,
                    completed_creator_ids=creator_ids,
                    settle_availability=not run.anomalous,
                    write_missing_tombstones=True,
                )
                for key in run.completed_dimensions:
                    await self.jobs.upsert_sync_cursor(
                        job.account_id,
                        key,
                        backfill_completed=1,
                        backfill_cursor=None,
                        last_deep_sync_at=utc_now(),
                    )
            final_status = "partial_succeeded" if job.assets_failed or run.anomalous else "succeeded"
            await self._terminal(
                job,
                final_status,
                run.anomaly_code,
                "Skipped an incomplete or unavailable upstream dimension"
                if run.anomalous
                else None,
                works_disappeared=len(missing),
            )
            if final_status == "succeeded":
                await self._on_sync_succeeded(run.account.id)

    async def _pause_between_dimensions(self, run: Run) -> None:
        pacer = getattr(run.adapter, "pacer", None)
        if getattr(pacer, "max_delay_sec", 0.0) < 0.5:
            return
        delay = random.uniform(1.2, 2.8)
        try:
            await asyncio.wait_for(run.cancellation.wait(), delay)
        except TimeoutError:
            pass
        run.check_canceled()

    async def _on_sync_succeeded(self, account_id: int) -> None:
        self.accounts.reset_pacer_backoff(account_id)
        await self.jobs.acknowledge_matching_events(
            account_id=account_id,
            categories=("sync",),
            codes=_TRANSIENT_SYNC_ERROR_CODES,
        )

    async def _collection(self, run: Run, collection_id: int) -> Collection:
        async with self.jobs.db.read_session() as session:
            collection = await session.get(Collection, collection_id)
        if (
            not collection
            or collection.account_id != run.account.id
            or collection.state != "present"
        ):
            raise AppError(404, "NOT_FOUND", "Collection not found for this account")
        return collection

    async def _scan_warning(self, run: Run, dimension: Dimension, code: str) -> None:
        run.anomalous = True
        run.anomaly_code = run.anomaly_code or code
        detail = {"scope": dimension.key}
        if dimension.creator is not None:
            detail["creator_id"] = dimension.creator.id
        await self.notifier.notify(
            "warning",
            "sync",
            code,
            "Skipped an incomplete or unavailable upstream dimension",
            account_id=run.account.id,
            job_id=run.job.id,
            detail=detail,
        )

    async def _profile_changed(self, creator: Creator) -> None:
        self.bus.publish(
            "creator.updated",
            {
                "id": creator.id,
                "creator_id": creator.id,
                "account_id": creator.account_id,
                "state": creator.state,
            },
        )
        if self.creator_meta_refresh is not None:
            await self.creator_meta_refresh(creator.id)

    async def _refresh_creator(
        self,
        run: Run,
        dimension: Dimension,
    ) -> tuple[Creator, bool, bool]:
        creator = dimension.creator
        fresh = creator.profile_synced_at and (
            datetime.now(UTC) - parse_utc(creator.profile_synced_at) < timedelta(hours=24)
        )
        if run.job.mode != "deep" and fresh:
            return creator, False, creator.upstream_status not in {"banned", "not_found"}
        try:
            profile = await self._page_request(
                run,
                lambda: run.adapter.fetch_user_profile(
                    run.credentials,
                    creator.sec_uid,
                ),
            )
            if profile.sec_uid != creator.sec_uid:
                raise CollectorError(
                    "Douyin returned a different creator", code="UNEXPECTED_SEC_UID"
                )
        except CreatorUnavailableError as error:
            async with self.jobs.db.write_transaction() as session:
                current = require_creator(await session.get(Creator, creator.id), run.account.id)
                current.profile_synced_at = current.updated_at = utc_now()
                current.upstream_status = error.upstream_status
                record_change(session, "creator", current.id, "upsert", current.updated_at)
            await self._profile_changed(current)
            return current, True, False
        current = await self._save_creator_profile(creator.id, profile, authoritative=True)
        return current, True, not profile.is_banned

    async def _save_creator_profile(
        self,
        creator_id: int,
        profile: CollectedCreatorProfile,
        *,
        authoritative: bool,
    ) -> Creator:
        async with self.jobs.db.write_transaction() as session:
            creator = require_creator(await session.get(Creator, creator_id))
            previous_nickname = creator.nickname
            now = utc_now()
            apply_creator_profile(creator, profile, now, authoritative=authoritative)
            record_change(session, "creator", creator.id, "upsert", now)
        self.bus.publish(
            "creator.updated",
            {
                "id": creator.id,
                "creator_id": creator.id,
                "account_id": creator.account_id,
                "state": creator.state,
            },
        )
        if previous_nickname != creator.nickname and self.creator_meta_refresh is not None:
            await self.creator_meta_refresh(creator.id)
        return creator

    async def _scan(self, run: Run, dimension: Dimension) -> bool:
        job = run.job
        key = dimension.key
        deep = job.mode == "deep"
        config = self.settings.current
        budget = config.deep_max_pages_safety_limit if deep else config.backfill_max_pages_per_run
        creator = dimension.creator
        refreshed = False
        if creator is not None:
            creator, refreshed, scan = await self._refresh_creator(run, dimension)
            if not scan:
                await self._scan_warning(run, dimension, "CREATOR_UNAVAILABLE")
                return False
        model, filters = dimension.present(job.account_id)
        async with self.jobs.db.read_session() as session:
            checkpoint = await session.scalar(
                select(SyncCursor).where(
                    SyncCursor.account_id == job.account_id,
                    SyncCursor.scope_key == key,
                )
            )
            previous = (
                await session.scalar(select(func.count()).select_from(model).where(*filters))
                if deep or creator is not None
                else 0
            )
        saved = checkpoint.backfill_cursor if checkpoint else None
        completed = bool(checkpoint and checkpoint.backfill_completed)
        offset, streak, seen_count = 0, 0, 0
        seen_aweme_ids: set[str] = set()
        progress_cursor = saved
        reported = (creator.reported_aweme_count or 0) if creator is not None else 0
        cursor = None
        tail = False
        seen_cursors = set()
        await self._change(job, current_stage=key)
        for number in range(budget):
            page = await self._page_request(run, lambda: self._fetch(run, dimension, cursor))
            run.check_canceled()
            items = page.items
            if creator is not None:
                unique_items = []
                for item in items:
                    if item.aweme_id not in seen_aweme_ids:
                        unique_items.append(item)
                        if not item.is_ignored:
                            seen_aweme_ids.add(item.aweme_id)
                items = unique_items
                seen_count = len(seen_aweme_ids)
                if not refreshed:
                    profile_item = next(
                        (
                            item
                            for item in items
                            if (
                                item.author_sec_uid == creator.sec_uid
                                and not item.is_stub
                                and not item.is_ignored
                            )
                        ),
                        None,
                    )
                    if profile_item is not None:
                        await self._save_creator_profile(
                            creator.id,
                            CollectedCreatorProfile(
                                sec_uid=creator.sec_uid,
                                nickname=profile_item.author_nickname,
                                unique_id=profile_item.author_unique_id,
                                signature=profile_item.author_signature,
                            ),
                            authoritative=False,
                        )
                        refreshed = True
            else:
                seen_count += len(items)
            if page.has_more and (
                not page.next_cursor
                or page.next_cursor == cursor
                or page.next_cursor in seen_cursors
            ):
                raise CursorLoop
            if page.has_more:
                seen_cursors.add(page.next_cursor)
            created, updated, streak = await self._save_page(
                run,
                dimension,
                items,
                offset,
                streak,
                tail,
            )
            offset += len(items)
            await self._change(
                job,
                pages_fetched=job.pages_fetched + 1,
                works_seen=job.works_seen + created + updated,
                works_created=job.works_created + created,
                works_updated=job.works_updated + updated,
            )
            run.check_canceled()
            if not page.has_more:
                if seen_count == 0 and (previous >= 10 or reported >= 10):
                    if deep:
                        await self._scan_warning(run, dimension, "ANOMALOUS_EMPTY_DEEP_SYNC")
                        return False
                    if creator is not None:
                        await self._scan_warning(run, dimension, "ANOMALOUS_EMPTY_SYNC")
                        await self.jobs.upsert_sync_cursor(
                            job.account_id, key, last_incremental_at=utc_now()
                        )
                        return False
                if (
                    deep
                    and creator is not None
                    and previous >= 30
                    and seen_count < max(10, int(previous * 0.3))
                    and reported >= int(previous * 0.8)
                ):
                    await self._scan_warning(run, dimension, "ANOMALOUS_TRUNCATED_DEEP_SYNC")
                    return False
                if deep:
                    run.completed_dimensions.append(key)
                else:
                    await self.jobs.upsert_sync_cursor(
                        job.account_id,
                        key,
                        backfill_completed=1,
                        backfill_cursor=None,
                        last_incremental_at=utc_now(),
                    )
                return True
            cursor = page.next_cursor
            if deep:
                if number + 1 == budget:
                    raise CursorLoop
                continue

            if not completed and (tail or not saved):
                if creator is None:
                    await self.jobs.upsert_sync_cursor(job.account_id, key, backfill_cursor=cursor)
                else:
                    progress_cursor = cursor
            if not tail and streak >= config.incremental_stop_threshold:
                if completed or number + 1 == budget:
                    break
                cursor = saved or cursor
                tail = True
                seen_cursors = {cursor}
            elif not tail and saved == cursor:
                tail = True
                seen_cursors = {cursor}
        progress = {"backfill_cursor": progress_cursor} if creator is not None else {}
        await self.jobs.upsert_sync_cursor(
            job.account_id, key, last_incremental_at=utc_now(), **progress
        )
        return True

    async def _fetch(self, run: Run, dimension: Dimension, cursor: str | None):
        adapter, credentials = run.adapter, run.credentials
        if dimension.creator is not None:
            return await adapter.fetch_user_posts_page(
                credentials, dimension.creator.sec_uid, cursor
            )
        if dimension.collection:
            return await adapter.fetch_collection_items_page(
                credentials, dimension.collection.remote_id, cursor
            )
        method = {
            "like": adapter.fetch_likes_page,
            "bookmark": adapter.fetch_bookmarks_page,
            "collections": adapter.fetch_collections_page,
        }[dimension.key]
        return await method(credentials, cursor)

    async def _save_page(
        self,
        run: Run,
        dimension: Dimension,
        items,
        offset: int,
        streak: int,
        tail: bool,
    ) -> tuple[int, int, int]:
        run.check_canceled()
        job = run.job
        if dimension.key == "collections":
            for item in items:
                assert isinstance(item, CollectedCollection)
                run.check_canceled()
                async with self.jobs.db.read_session() as session:
                    known = await session.scalar(
                        select(Collection.id).where(
                            Collection.account_id == job.account_id,
                            Collection.remote_id == item.remote_id,
                            Collection.state == "present",
                        )
                    )
                streak = streak + 1 if known else 0
                await self.works.upsert_collection(
                    job.account_id,
                    item.remote_id,
                    item.name,
                    job_id=job.id,
                    description=item.description,
                    reported_item_count=item.reported_item_count,
                    raw_meta=item.raw_meta,
                )
            return 0, 0, streak
        created = updated = 0
        downloads = {}
        model, filters = dimension.present(job.account_id)
        early = None
        for index, item in enumerate(items):
            assert isinstance(item, CollectedWork)
            run.check_canceled()
            existing = await self._lookup(item.aweme_id)
            known = False
            if existing and (
                item.is_ignored
                and job.mode == "deep"
                or not item.is_ignored
                and existing.archive_status in {"archived", "metadata_only"}
            ):
                async with self.jobs.db.read_session() as session:
                    known = bool(
                        await session.scalar(
                            select(model.id).where(
                                *filters,
                                model.work_id == existing.id,
                            )
                        )
                    )
            if item.is_ignored:
                if existing is None:
                    continue
                async with self.works.work_lock(item.aweme_id):
                    await self.works.ignore_unsupported_work(existing.id)
                downloads.pop(existing.id, None)
                if not known:
                    continue
                # Keep an existing relation seen during deep reconciliation.
                work = existing
            else:
                if dimension.creator is None or not item.is_top:
                    streak = streak + 1 if known else 0
                    if not tail and streak >= self.settings.current.incremental_stop_threshold:
                        early = streak
                work = await self._persist(item)
                created += existing is None
                updated += existing is not None
                downloads[work.id] = work
            position = {"backfill": True} if tail else {"offset_in_scope": offset + index}
            if dimension.creator is not None:
                await self.works.upsert_creator_work(
                    dimension.creator.id,
                    work.id,
                    job_id=job.id,
                    is_pinned=item.is_top,
                    **position,
                )
            elif dimension.collection:
                await self.works.upsert_collection_item(
                    dimension.collection.id,
                    work.id,
                    job_id=job.id,
                    **position,
                )
            else:
                await self.works.upsert_work_relation(
                    job.account_id,
                    work.id,
                    dimension.key,
                    job_id=job.id,
                    **position,
                )
            if not item.is_ignored:
                observed_liked = True if dimension.key == "like" else item.user_digged
                observed_bookmarked = (
                    True if dimension.key == "bookmark" else item.user_collected
                )
                if observed_liked is not None or observed_bookmarked is not None:
                    await self.works.sync_upstream_interaction(
                        job.account_id,
                        work.id,
                        liked=observed_liked,
                        bookmarked=observed_bookmarked,
                    )
        for work in downloads.values():
            await self._download(run, work)
        return created, updated, early or streak
