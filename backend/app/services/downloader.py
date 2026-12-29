import asyncio
import errno
import hashlib
import json
import os
import random
from collections import OrderedDict
from collections.abc import Awaitable, Callable, Iterable
from contextlib import asynccontextmanager, suppress
from dataclasses import asdict, dataclass
from datetime import UTC, datetime, timedelta
from email.utils import parsedate_to_datetime
from pathlib import Path
from urllib.parse import urljoin

import httpx
from sqlalchemy import or_, select

from app.api.errors import AppError
from app.collectors.errors import RateLimitedError
from app.collectors.normalizer import UNSUPPORTED_ARTICLE
from app.db.models import Account, DownloadTask, MediaAsset, Work, format_utc, utc_now
from app.repositories.jobs_repo import JobsRepository
from app.repositories.works_repo import WorksRepository, clear_asset_retries
from app.security.redaction import redact_text
from app.security.url_guard import build_guarded_async_client, sanitize_and_validate_url
from app.services.download_retry import (
    FAILED_DOWNLOAD_STATUSES,
    RETRYABLE_DOWNLOAD_ERROR_CODES,
    due_retry_conditions,
    pending_retry_condition,
    retry_summary,
)
from app.services.event_bus import EventBus
from app.services.notifier import Notifier
from app.services.runtime_settings import SettingsStore
from app.storage.atomic import (
    AtomicWriteResult,
    publish_staged_file,
    run_file_io,
    staged_file,
)
from app.storage.disk_space import DiskSpaceLowError, check_disk_space
from app.storage.layout import LibraryLayout, asset_filename, resolve_download_media
from app.storage.manager import STORAGE_IO_ERRORS, StorageUnavailableError, StorageWriteFrozenError
from app.storage.media_probe import generate_cover_thumbnail, probe_media

_MIB = 1024 * 1024
_CHUNK = 64 * 1024
_SPACE_CHECK_BYTES = 8 * _MIB
_REDIRECTS = {301, 302, 303, 307, 308}
_VIDEO_ROLES = {"video_primary", "live_photo_video"}
_REFRESH_COOLDOWN_SECONDS = 60


class DownloadCanceled(Exception):
    pass


_ERROR_MESSAGES = {
    "DOWNLOAD_TIMEOUT": "Media download timed out",
    "DOWNLOAD_NETWORK_ERROR": "Media connection failed",
    "DOWNLOAD_RATE_LIMITED": "Media provider rate limited the download",
    "DOWNLOAD_UPSTREAM_5XX": "Media provider temporarily failed",
    "DOWNLOAD_INCOMPLETE": "Media response was incomplete",
    "DOWNLOAD_URL_EXPIRED": "Media URL expired",
    "DOWNLOAD_NO_CANDIDATE_URL": "No media URL is available",
    "DOWNLOAD_REFRESH_FAILED": "Could not refresh media URLs",
    "DISK_SPACE_LOW": "Insufficient free space for archiving",
    "DOWNLOAD_IO_ERROR": "Could not write media to disk",
    "SSRF_BLOCKED": "Media destination is blocked by the outbound URL policy",
    "DOWNLOAD_HTTP_4XX": "Media provider rejected the download",
    "DOWNLOAD_TOO_LARGE": "Media exceeds the configured size limit",
    "DOWNLOAD_INVALID_MEDIA": "Media response has an invalid format",
    "USER_CANCELED": "Download canceled",
    "STARTUP_RECOVERY": "Download interrupted",
}


class DownloadError(Exception):
    def __init__(self, code: str):
        super().__init__(_ERROR_MESSAGES[code])
        self.code = code


class TransientDownloadError(DownloadError):
    def __init__(self, code: str, retry_after_seconds: float | None = None):
        super().__init__(code)
        self.retry_after_seconds = retry_after_seconds


class ExpiredUrl(DownloadError):
    def __init__(self):
        super().__init__("DOWNLOAD_URL_EXPIRED")


class NoCandidateUrl(DownloadError):
    def __init__(self):
        super().__init__("DOWNLOAD_NO_CANDIDATE_URL")


class InvalidMedia(DownloadError):
    def __init__(self):
        super().__init__("DOWNLOAD_INVALID_MEDIA")


@dataclass(frozen=True)
class Attempt:
    status: str
    task: DownloadTask | None = None


def download_payload(task: DownloadTask, account: Account | None = None) -> dict:
    return {
        "id": task.id,
        "task_id": task.id,
        "job_id": task.job_id,
        "account_id": task.account_id,
        "work_id": task.work_id,
        "asset_id": task.asset_id,
        "status": task.status,
        "bytes_downloaded": task.bytes_downloaded,
        "bytes_total": task.bytes_total,
        "last_error": task.last_error,
        **retry_summary(task, account),
    }


def retry_after_seconds(value: str | None, maximum: float) -> float | None:
    if value is None:
        return None
    value = value.strip()
    if value.isascii() and value.isdecimal():
        return maximum if len(value) > 12 else min(maximum, float(value))
    try:
        date = parsedate_to_datetime(value)
        if date.tzinfo is None:
            return None
        return max(0.0, min(maximum, (date - datetime.now(UTC)).total_seconds()))
    except (TypeError, ValueError, OverflowError):
        return None


class MediaDownloader:
    def __init__(
        self,
        jobs: JobsRepository,
        works: WorksRepository,
        settings: SettingsStore,
        bus: EventBus,
        *,
        client: httpx.AsyncClient | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
        notifier: Notifier | None = None,
    ):
        self.jobs = jobs
        self.works = works
        self.storage = works.storage
        self.settings = settings
        self.bus = bus
        self.notifier = notifier
        self._last_refresh_at: OrderedDict[str, float] = OrderedDict()
        self._owns_client = client is None
        if client is not None:
            self.client = client
        elif transport is not None:
            self.client = httpx.AsyncClient(
                transport=transport,
                trust_env=False,
                follow_redirects=False,
                timeout=httpx.Timeout(60, connect=15),
            )
        else:
            self.client = build_guarded_async_client(connect_timeout=15, read_timeout=60)
        self._slots = asyncio.Condition()
        self._running = 0

    @property
    def layout(self) -> LibraryLayout:
        return self.storage.layout

    def has_running(self) -> bool:
        return self._running > 0

    async def close(self) -> None:
        if self._owns_client:
            await self.client.aclose()

    async def settings_changed(self) -> None:
        async with self._slots:
            self._slots.notify_all()

    @asynccontextmanager
    async def _slot(self):
        async with self._slots:
            await self._slots.wait_for(
                lambda: self._running < self.settings.current.download_concurrency
            )
            self._running += 1
        try:
            yield
        finally:
            async with self._slots:
                self._running -= 1
                self._slots.notify_all()

    async def _check_space(self, layout: LibraryLayout) -> None:
        await check_disk_space(
            layout.root, self.jobs.db.db_path.parent, self.settings.current.min_free_disk_mb,
        )

    async def _assets(self, work_id: int) -> list[MediaAsset]:
        async with self.jobs.db.read_session() as session:
            return list(
                await session.scalars(
                    select(MediaAsset).where(MediaAsset.work_id == work_id).order_by(MediaAsset.id)
                )
            )

    async def download_work(
        self,
        job_id: int,
        work: Work,
        refresh: Callable[[Work, set[int]], Awaitable[bool]],
        canceled: Callable[[], bool],
        *,
        account_id: int,
        failed_only: bool = False,
        reset_attempts: bool = False,
        due_asset_ids: set[int] | None = None,
        refresh_budget_exhausted: bool = False,
    ) -> tuple[int, int]:
        async with self.works.work_lock(work.aweme_id):
            if canceled() or await self._is_unsupported_article(work.id):
                return 0, 0
            layout = self.storage.require_writable_layout()
            original = await self._assets(work.id)
            carry = {}
            refresh_failures = 0
            pre_refreshed = False
            auto_retry = due_asset_ids is not None
            if auto_retry:
                due = await self._due_tasks(work.id, account_id, due_asset_ids)
                if not due:
                    return 0, 0
                pre_refreshed, refresh_failures = await self._refresh_due(
                    layout, work, job_id, due, original, refresh,
                    not_before=self._refresh_not_before(work, refresh_budget_exhausted),
                )
                if not due:
                    return 0, refresh_failures
                targets = set(due)
                carry = {asset_id: task.attempt_count for asset_id, task in due.items()}
                original = await self._assets(work.id)
            else:
                eligible = {"failed", "pending"} if not failed_only else {"failed"}
                targets = {asset.id for asset in original if asset.status in eligible}
                if failed_only:
                    async with self.jobs.db.read_session() as session:
                        targets.update(await session.scalars(
                            select(DownloadTask.asset_id)
                            .join(MediaAsset, MediaAsset.id == DownloadTask.asset_id)
                            .join(Work, Work.id == DownloadTask.work_id)
                            .where(
                                DownloadTask.work_id == work.id, DownloadTask.account_id == account_id,
                                or_(DownloadTask.status == "queued", pending_retry_condition()),
                            )
                        ))
            origin = next((asset for asset in original if asset.role == "cover_origin"), None)
            thumb = next((asset for asset in original if asset.role == "cover_thumb"), None)
            if origin and (
                origin.id in targets or auto_retry and origin.status == "ready"
                or not auto_retry and not failed_only and thumb is None
            ):
                thumb = await self._ensure_thumbnail(work, thumb)
                if thumb.status != "ready":
                    targets.add(thumb.id)
            selected = [
                asset for asset in original
                if asset.id in targets and asset.role != "cover_thumb"
                and asset.status in {"failed", "pending"}
            ]

            async def attempt_batch(
                assets: list[MediaAsset], carry_attempts: dict[int, int], *, defer_refresh: bool,
            ) -> dict[int, Attempt]:
                await self._queue_assets(job_id, account_id, assets)
                stop = asyncio.Event()

                async def attempt(asset: MediaAsset) -> Attempt:
                    try:
                        return await self._attempt(
                            job_id, account_id, work, asset, lambda: canceled() or stop.is_set(),
                            prior_attempts=carry_attempts.get(asset.id), reset_attempts=reset_attempts,
                            defer_refresh=defer_refresh,
                        )
                    except (DiskSpaceLowError, StorageUnavailableError, StorageWriteFrozenError):
                        stop.set()
                        raise

                outcomes = await asyncio.gather(*(attempt(asset) for asset in assets), return_exceptions=True)
                for outcome in outcomes:
                    if isinstance(outcome, BaseException):
                        raise outcome
                return dict(zip((asset.id for asset in assets), outcomes, strict=True))

            result = await attempt_batch(selected, carry, defer_refresh=not pre_refreshed)
            expired = {
                asset_id: outcome.task for asset_id, outcome in result.items()
                if outcome.status in {"url_expired", "needs_refresh"}
            }
            if expired:
                try:
                    if not canceled():
                        not_before = self._refresh_not_before(work, refresh_budget_exhausted) if auto_retry else None
                        if not_before and refresh_budget_exhausted:
                            await self._defer_due(expired.values(), not_before, prior_attempts=carry)
                            for asset_id in expired:
                                result[asset_id] = Attempt("deferred")
                            expired.clear()
                        elif not_before is None:
                            if await self._refresh(work, set(expired), refresh):
                                current = await self._assets(work.id)
                                retry = [
                                    asset for asset in current if asset.id in expired
                                    and asset.status == "pending" and asset.candidate_urls_json != "[]"
                                ]
                                retry_carry = {asset_id: task.attempt_count for asset_id, task in expired.items()}
                                result.update(await attempt_batch(retry, retry_carry, defer_refresh=False))
                                for asset in retry:
                                    expired.pop(asset.id)
                            elif await self._is_unsupported_article(work.id):
                                for asset_id in expired:
                                    result[asset_id] = Attempt("canceled")
                                expired.clear()
                                thumb = None
                        await self._schedule_failures(expired.values(), min_not_before=not_before)
                except RateLimitedError as error:
                    until = format_utc(error.account_cooldown_until)
                    await self._schedule_failures(expired.values(), min_not_before=until)
                    raise
                except asyncio.CancelledError:
                    await self._schedule_failures(expired.values())
                    raise
            if thumb and thumb.id in targets and not canceled():
                # Thumbnail generation depends on the origin attempt and its refresh.
                if not auto_retry or any(
                    asset.role == "cover_origin" and asset.status == "ready"
                    for asset in await self._assets(work.id)
                ):
                    await self._queue_assets(job_id, account_id, [thumb])
                    result[thumb.id] = await self._attempt(
                        job_id, account_id, work, thumb, canceled, reset_attempts=reset_attempts,
                    )
            return (
                sum(outcome.status == "succeeded" for outcome in result.values()),
                refresh_failures + sum(
                    outcome.status in {"failed", "url_expired", "needs_refresh"} for outcome in result.values()
                ),
            )

    async def _is_unsupported_article(self, work_id: int) -> bool:
        work = await self.works.get_work(work_id)
        return work is not None and work.upstream_reason == UNSUPPORTED_ARTICLE

    async def _due_tasks(self, work_id: int, account_id: int, asset_ids: set[int]) -> dict[int, DownloadTask]:
        async with self.jobs.db.read_session() as session:
            return {
                task.asset_id: task
                for task in await session.scalars(
                    select(DownloadTask).join(Account, Account.id == DownloadTask.account_id)
                    .join(MediaAsset, MediaAsset.id == DownloadTask.asset_id)
                    .join(Work, Work.id == DownloadTask.work_id)
                    .where(
                        DownloadTask.work_id == work_id, DownloadTask.account_id == account_id,
                        DownloadTask.asset_id.in_(asset_ids), *due_retry_conditions(utc_now()),
                    ).order_by(DownloadTask.id)
                )
            }

    async def _refresh(self, work: Work, ids: set[int], refresh) -> bool:
        self._last_refresh_at[work.aweme_id] = asyncio.get_running_loop().time()
        self._last_refresh_at.move_to_end(work.aweme_id)
        if len(self._last_refresh_at) > 4096:
            self._last_refresh_at.popitem(last=False)
        return await refresh(work, ids)

    def _refresh_not_before(self, work: Work, budget_exhausted: bool) -> str | None:
        now = asyncio.get_running_loop().time()
        remaining = _REFRESH_COOLDOWN_SECONDS
        if not budget_exhausted:
            remaining -= now - self._last_refresh_at.get(work.aweme_id, float("-inf"))
        if remaining > 0:
            return format_utc(datetime.now(UTC) + timedelta(seconds=remaining))
        return None

    async def _refresh_due(
        self, layout: LibraryLayout, work: Work, job_id: int, due: dict[int, DownloadTask],
        assets: list[MediaAsset], refresh,
        *, not_before: str | None,
    ) -> tuple[bool, int]:
        needs_refresh = {
            asset.id for asset in assets if (task := due.get(asset.id)) is not None
            and (
                asset.candidate_urls_json == "[]"
                or (task.status == "url_expired" or task.error_code in {
                    "DOWNLOAD_NO_CANDIDATE_URL", "DOWNLOAD_REFRESH_FAILED",
                })
                and task.finished_at is not None and asset.updated_at <= task.finished_at
            )
        }
        if not needs_refresh:
            return False, 0
        if not_before:
            await self._defer_due([due.pop(asset_id) for asset_id in needs_refresh], not_before)
            return False, 0
        try:
            refreshed = await self._refresh(work, needs_refresh, refresh)
        except RateLimitedError as error:
            await self._defer_due(due.values(), format_utc(error.account_cooldown_until))
            raise
        if refreshed:
            return True, 0
        current = await self.works.get_work(work.id)
        if current.availability == "active" and current.upstream_reason != UNSUPPORTED_ARTICLE:
            failures = 0
            for asset in assets:
                if asset.id not in needs_refresh:
                    continue
                previous = due.pop(asset.id)
                claimed = await self._claim(
                    job_id, previous.account_id, asset, prior_attempts=previous.attempt_count, layout=layout,
                )
                if claimed is not None:
                    task, _ = claimed
                    await self._finish(
                        task, "failed", "failed", error_code="DOWNLOAD_REFRESH_FAILED", layout=layout,
                    )
                    failures += 1
            # Other due assets can still use their current links.
            return True, failures
        due.clear()
        return True, 0

    async def _defer_due(
        self, tasks: Iterable[DownloadTask], until: str, *, prior_attempts: dict[int, int] | None = None,
    ) -> None:
        deferred = []
        async with self.jobs.db.write_transaction() as session:
            rows = await session.execute(
                select(DownloadTask, Account).outerjoin(Account, Account.id == DownloadTask.account_id)
                .where(DownloadTask.id.in_([task.id for task in tasks]))
            )
            for row, account in rows:
                if prior_attempts is not None:
                    row.attempt_count = prior_attempts[row.asset_id]
                    if account is None or account.archived_at is not None:
                        continue
                elif row.next_retry_at is None or row.next_retry_at >= until:
                    continue
                row.next_retry_at = until
                row.updated_at = utc_now()
                deferred.append((row, account))
        for row, account in deferred:
            self.bus.publish("download.updated", download_payload(row, account))

    async def _queue_assets(self, job_id: int, account_id: int, assets: list[MediaAsset]) -> None:
        if not assets:
            return
        created = []
        async with self.jobs.db.write_transaction() as session:
            active = set(await session.scalars(select(DownloadTask.asset_id).where(
                DownloadTask.asset_id.in_([asset.id for asset in assets]),
                DownloadTask.status.in_(("queued", "running")),
            )))
            for asset in assets:
                current = await session.get(MediaAsset, asset.id)
                if asset.id not in active and current.status in {"pending", "failed"}:
                    task = DownloadTask(
                        job_id=job_id, account_id=account_id, work_id=asset.work_id,
                        asset_id=asset.id, max_attempts=self.settings.current.download_max_attempts,
                    )
                    session.add(task)
                    created.append(task)
            await session.flush()
        for task in created:
            self.bus.publish("download.updated", download_payload(task))

    async def close_queued(self, job_id: int, *, recover: bool) -> None:
        if recover:
            return
        async with self.jobs.db.write_transaction() as session:
            tasks = list(
                await session.scalars(
                    select(DownloadTask).where(
                        DownloadTask.job_id == job_id,
                        DownloadTask.status == "queued",
                    )
                )
            )
            for task in tasks:
                task.status = "canceled"
                task.error_code = "USER_CANCELED"
                task.next_retry_at = None
                task.finished_at = task.updated_at = utc_now()
                task.last_error = "Job ended before download started"
        for task in tasks:
            self.bus.publish("download.updated", download_payload(task))

    async def _ensure_thumbnail(
        self,
        work: Work,
        thumb: MediaAsset | None,
    ) -> MediaAsset:
        if thumb is not None:
            return thumb
        async with self.jobs.db.write_transaction() as session:
            thumb = MediaAsset(work_id=work.id, role="cover_thumb", sort_order=0, status="pending")
            session.add(thumb)
            await session.flush()
        return thumb

    async def _claim(
        self, job_id: int, account_id: int, asset: MediaAsset, *,
        prior_attempts: int | None = None, reset_attempts: bool = False, layout: LibraryLayout,
    ) -> tuple[DownloadTask, int] | None:
        async with self.works.archive_transaction(layout=layout) as (session, affected):
            self.storage.require_writable_layout()
            current = await session.get(MediaAsset, asset.id)
            if current.status not in {"pending", "failed"}:
                return None
            task = await session.scalar(select(DownloadTask).where(
                DownloadTask.asset_id == asset.id, DownloadTask.status.in_(("queued", "running")),
            ))
            if task is not None and task.status == "running":
                return None
            if task is None:
                task = DownloadTask(job_id=job_id, work_id=asset.work_id, asset_id=asset.id)
                session.add(task)
            if prior_attempts is None and not reset_attempts:
                # Honor the retry chain if a normal sync reaches the asset before its retry job.
                prior_attempts = await session.scalar(select(DownloadTask.attempt_count).where(
                    DownloadTask.asset_id == asset.id, DownloadTask.next_retry_at.is_not(None),
                ))
            await clear_asset_retries(session, asset.id)
            task.job_id = job_id
            task.account_id = account_id
            task.status = "running"
            previous_count = task.attempt_count or 0
            if prior_attempts is None:
                prior_attempts = 0 if reset_attempts else previous_count
            restore_count = previous_count if reset_attempts else prior_attempts
            task.attempt_count = prior_attempts + 1
            task.max_attempts = self.settings.current.download_max_attempts
            task.next_retry_at = None
            task.error_code = task.last_error = None
            task.started_at = task.updated_at = utc_now()
            task.bytes_downloaded = 0
            task.bytes_total = None
            await session.flush()
            await self.works.update_asset_in_transaction(session, affected, asset.id, "downloading")
        self.bus.publish("download.updated", download_payload(task))
        return task, restore_count

    def _retry_at(
        self, task: DownloadTask, account: Account | None, work: Work,
        *, retry_after: float | None = None, min_not_before: str | None = None,
    ) -> str | None:
        settings = self.settings.current
        if (
            not settings.download_auto_retry_enabled or task.attempt_count >= task.max_attempts
            or task.error_code not in RETRYABLE_DOWNLOAD_ERROR_CODES or work.availability != "active"
            or account is None or account.archived_at is not None
        ):
            return None
        base = settings.download_retry_base_delay_sec
        cap = settings.download_retry_max_delay_sec
        raw = min(cap, base * 2 ** (task.attempt_count - 1))
        jittered = max(base * 0.5, min(float(cap), raw * random.uniform(0.75, 1.25)))
        if retry_after is not None:
            jittered = min(float(cap), max(jittered, retry_after))
        return max(
            format_utc(datetime.now(UTC) + timedelta(seconds=jittered)),
            account.cooldown_until or "", min_not_before or "",
        )

    async def _publish_failure(self, task: DownloadTask, account: Account | None) -> None:
        self.bus.publish("download.updated", download_payload(task, account))
        if (
            self.notifier is not None and task.next_retry_at is None
            and task.error_code not in {None, "DISK_SPACE_LOW", "USER_CANCELED"}
        ):
            await self.notifier.notify(
                "warning", "download", task.error_code, task.last_error,
                account_id=task.account_id, job_id=task.job_id, work_id=task.work_id,
                detail={"asset_id": task.asset_id, "attempt_count": task.attempt_count},
            )

    async def _schedule_failures(self, tasks, *, min_not_before: str | None = None) -> None:
        for task in tasks:
            async with self.works.archive_transaction() as (session, affected):
                row = await session.get(DownloadTask, task.id)
                work = await session.get(Work, task.work_id)
                asset = await session.get(MediaAsset, task.asset_id)
                if asset.status not in {"pending", "failed"} or work.availability != "active":
                    continue
                if await session.scalar(select(DownloadTask.id).where(
                    DownloadTask.asset_id == asset.id, DownloadTask.job_id == row.job_id,
                    DownloadTask.id > row.id, DownloadTask.status != "canceled",
                ).limit(1)) is not None:
                    # A second-pass task already owns retry or startup recovery for this asset.
                    continue
                account = await session.get(Account, row.account_id) if row.account_id is not None else None
                was_pending = asset.status == "pending"
                if was_pending:
                    # Refresh may leave this asset pending without a usable candidate.
                    await self.works.update_asset_in_transaction(
                        session, affected, asset.id, "failed", last_error=row.last_error,
                    )
                retry_at = self._retry_at(row, account, work, min_not_before=min_not_before)
                if retry_at is not None:
                    await clear_asset_retries(session, row.asset_id, except_task_id=row.id)
                row.next_retry_at = retry_at
                row.updated_at = utc_now()
                if was_pending:
                    row.finished_at = row.updated_at
            await self._publish_failure(row, account)

    async def _finish(
        self,
        task: DownloadTask,
        status: str,
        asset_status: str,
        message: str | None = None,
        *,
        error_code: str | None = None,
        retry_after: float | None = None,
        defer_refresh: bool = False,
        layout: LibraryLayout | None = None,
        restore_attempts: int | None = None,
        **asset_fields,
    ) -> DownloadTask:
        message = message or _ERROR_MESSAGES.get(error_code)
        async with self.works.archive_transaction(layout=layout) as (session, affected):
            row = await session.get(DownloadTask, task.id)
            account = await session.get(Account, row.account_id) if row.account_id is not None else None
            row.status = status
            if restore_attempts is not None:
                row.attempt_count = restore_attempts
                row.started_at = None
            row.updated_at = utc_now()
            row.last_error = redact_text(message) if message is not None else None
            row.error_code = error_code
            row.next_retry_at = None
            row.bytes_downloaded, row.bytes_total = self.bus.live_progress.get(task.id, (0, None))
            if restore_attempts is not None:
                row.bytes_downloaded, row.bytes_total = 0, None
            if size := asset_fields.get("file_size_bytes"):
                row.bytes_downloaded = size
                row.bytes_total = row.bytes_total or size
            work = await session.get(Work, task.work_id)
            was_archived = work.archive_status == "archived"
            await self.works.update_asset_in_transaction(
                session, affected, task.asset_id, asset_status,
                layout=layout, last_error=row.last_error, **asset_fields,
            )
            row.finished_at = None if status == "queued" else utc_now()
            if status in FAILED_DOWNLOAD_STATUSES and not defer_refresh:
                retry_at = self._retry_at(row, account, work, retry_after=retry_after)
                if retry_at is not None:
                    await clear_asset_retries(session, row.asset_id, except_task_id=row.id)
                row.next_retry_at = retry_at
        if status in FAILED_DOWNLOAD_STATUSES and not defer_refresh:
            await self._publish_failure(row, account)
        else:
            self.bus.publish("download.updated", download_payload(row, account))
        if not was_archived and work.archive_status == "archived":
            self.bus.publish("work.archived", {
                "id": work.id, "work_id": work.id, "aweme_id": work.aweme_id,
                "archive_status": work.archive_status,
            })
        return row

    async def _attempt(
        self, job_id: int, account_id: int, work: Work, asset: MediaAsset,
        canceled: Callable[[], bool], *, prior_attempts: int | None = None,
        reset_attempts: bool = False, defer_refresh: bool = False,
    ) -> Attempt:
        async with self._slot():
            if canceled():
                return Attempt("canceled")
            layout = self.storage.require_writable_layout()
            await self.storage.verify_writable_layout(layout)
            claimed = await self._claim(
                job_id, account_id, asset, prior_attempts=prior_attempts,
                reset_attempts=reset_attempts, layout=layout,
            )
            if claimed is None:
                return Attempt("skipped")
            task, restore_count = claimed
            try:
                self.storage.require_writable_layout()
                await self._check_space(layout)
                if asset.role == "cover_thumb":
                    result = await self._thumbnail(layout, work, task)
                    if result is None:
                        await self._finish(task, "canceled", "unavailable", "Origin cover unavailable", layout=layout)
                        return Attempt("unavailable")
                    path, mime, written = result
                else:
                    path, mime, written = await self._mirrors(layout, work, asset, task, canceled)
                try:
                    probe = asdict(await probe_media(path))
                except OSError as exc:
                    if exc.errno in STORAGE_IO_ERRORS:
                        raise
                    probe = {}
                except (ValueError, TimeoutError):
                    # Keep a validated original even if ffprobe cannot extract optional metadata.
                    probe = {}
                await self._finish(
                    task, "succeeded", "ready", rel_path=path.relative_to(layout.root),
                    mime_type=mime, layout=layout, **asdict(written), **probe,
                )
                return Attempt("succeeded")
            except (StorageUnavailableError, StorageWriteFrozenError) as error:
                await self._finish(
                    task, "queued", "pending", error.message, error_code=error.code,
                    layout=layout, restore_attempts=restore_count,
                )
                raise
            except DownloadCanceled:
                await self._finish(task, "canceled", "pending", error_code="USER_CANCELED", layout=layout)
                return Attempt("canceled")
            except (ExpiredUrl, NoCandidateUrl) as error:
                expired = isinstance(error, ExpiredUrl)
                status = "url_expired" if expired else "failed"
                row = await self._finish(task, status, "failed", error_code=error.code, defer_refresh=defer_refresh, layout=layout)
                return Attempt(("url_expired" if expired else "needs_refresh") if defer_refresh else "failed", row)
            except DiskSpaceLowError:
                await self._finish(task, "failed", "failed", error_code="DISK_SPACE_LOW", layout=layout)
                raise
            except asyncio.CancelledError:
                await self._finish(task, "queued", "pending", error_code="STARTUP_RECOVERY", layout=layout)
                raise
            except DownloadError as error:
                await self._finish(
                    task, "failed", "failed", error_code=error.code, layout=layout,
                    retry_after=error.retry_after_seconds if isinstance(error, TransientDownloadError) else None,
                )
                return Attempt("failed")
            except OSError as error:
                if error.errno in STORAGE_IO_ERRORS:
                    await self.storage.report_io_error(error, root=layout.root)
                    if not self.storage.is_online:
                        unavailable = StorageUnavailableError(
                            "STORAGE_READ_ONLY" if self.storage.is_readable else "STORAGE_OFFLINE"
                        )
                        await self._finish(
                            task, "queued", "pending", unavailable.message,
                            error_code=unavailable.code, layout=layout, restore_attempts=restore_count,
                        )
                        raise unavailable from error
                if error.errno in {errno.ENOSPC, errno.EDQUOT}:
                    await self._finish(task, "failed", "failed", error_code="DISK_SPACE_LOW", layout=layout)
                    raise DiskSpaceLowError from None
                await self._finish(task, "failed", "failed", error_code="DOWNLOAD_IO_ERROR", layout=layout)
                return Attempt("failed")
            except TimeoutError:
                await self._finish(task, "failed", "failed", error_code="DOWNLOAD_TIMEOUT", layout=layout)
                return Attempt("failed")
            except ValueError:
                await self._finish(task, "failed", "failed", error_code="DOWNLOAD_INVALID_MEDIA", layout=layout)
                return Attempt("failed")
            finally:
                self.bus.clear_progress(task.id)

    async def _thumbnail(
        self,
        layout: LibraryLayout,
        work: Work,
        task: DownloadTask,
    ) -> tuple[Path, str, AtomicWriteResult] | None:
        origin = next(
            (
                asset
                for asset in await self._assets(work.id)
                if asset.role == "cover_origin" and asset.status == "ready"
            ),
            None,
        )
        if origin is None:
            return None
        directory = layout.work_dir(work.storage_rel_dir, aweme_id=work.aweme_id)
        source = layout.work_file(layout.root / origin.rel_path)
        destination = directory / "cover_thumb.webp"
        written = await generate_cover_thumbnail(
            source,
            destination,
            layout.tmp_dir,
            asset_id=task.asset_id,
            task_id=task.id,
        )
        return destination, "image/webp", written

    async def _mirrors(
        self,
        layout: LibraryLayout,
        work: Work,
        asset: MediaAsset,
        task: DownloadTask,
        canceled: Callable[[], bool],
    ) -> tuple[Path, str, AtomicWriteResult]:
        if canceled():
            raise DownloadCanceled
        urls = json.loads(asset.candidate_urls_json)
        headers = {
            name: value
            for name, value in json.loads(asset.required_headers_json).items()
            if name.lower() in {"referer", "user-agent"}
        }
        expired = False
        transient = None
        permanent = None
        for url in urls:
            try:
                return await self._mirror(layout, work, asset, task, url, headers, canceled)
            except ExpiredUrl:
                expired = True
            except TransientDownloadError as error:
                if transient is None or (
                    error.retry_after_seconds is not None and (
                        transient.retry_after_seconds is None
                        or error.retry_after_seconds > transient.retry_after_seconds
                    )
                ):
                    transient = error
            except DownloadError as error:
                permanent = error
        if not urls:
            raise NoCandidateUrl
        if transient is not None:
            raise transient
        if expired:
            raise ExpiredUrl
        raise permanent or InvalidMedia()

    async def _mirror(
        self,
        layout: LibraryLayout,
        work: Work,
        asset: MediaAsset,
        task: DownloadTask,
        url: str,
        headers: dict,
        canceled: Callable[[], bool],
    ) -> tuple[Path, str, AtomicWriteResult]:
        self.bus.live_progress[task.id] = (0, None)
        for hop in range(6):
            if canceled():
                raise DownloadCanceled
            # A raw Request excludes client cookies, default auth, and client headers.
            response = None
            try:
                url = sanitize_and_validate_url(url, allowed_domains=None, upgrade_http=True)
                request = httpx.Request("GET", url, headers=headers)
                response = await self.client.send(
                    request, stream=True, auth=None, follow_redirects=False
                )
                if canceled():
                    raise DownloadCanceled
                if response.status_code in _REDIRECTS:
                    location = response.headers.get("location", "")
                    if (
                        hop == 5
                        or not location
                        or any(c.isspace() or not c.isprintable() for c in location)
                    ):
                        raise InvalidMedia
                    url = urljoin(url, location)
                    continue
                if response.status_code in {403, 410}:
                    raise ExpiredUrl
                if response.status_code == 429:
                    raise TransientDownloadError("DOWNLOAD_RATE_LIMITED", retry_after_seconds(
                        response.headers.get("retry-after"), self.settings.current.download_retry_max_delay_sec,
                    ))
                if response.status_code in {408, 425} or 500 <= response.status_code <= 599:
                    raise TransientDownloadError("DOWNLOAD_UPSTREAM_5XX")
                if response.status_code != 200:
                    raise DownloadError("DOWNLOAD_HTTP_4XX")
                return await self._write_response(layout, work, asset, task, response, canceled)
            except (StorageUnavailableError, StorageWriteFrozenError):
                raise
            except AppError:
                raise DownloadError("SSRF_BLOCKED") from None
            except (TimeoutError, httpx.TimeoutException):
                raise TransientDownloadError("DOWNLOAD_TIMEOUT") from None
            except httpx.RemoteProtocolError:
                raise TransientDownloadError("DOWNLOAD_INCOMPLETE") from None
            except httpx.TransportError as error:
                code = (
                    "DOWNLOAD_INCOMPLETE" if response is not None and isinstance(error, httpx.ReadError)
                    else "DOWNLOAD_NETWORK_ERROR"
                )
                raise TransientDownloadError(code) from None
            except (ValueError, httpx.HTTPError, httpx.InvalidURL):
                raise InvalidMedia from None
            finally:
                try:
                    if response is not None:
                        with suppress(httpx.HTTPError, OSError):
                            await response.aclose()
                finally:
                    self.client.cookies.clear()
        raise InvalidMedia

    async def _write_response(
        self,
        layout: LibraryLayout,
        work: Work,
        asset: MediaAsset,
        task: DownloadTask,
        response: httpx.Response,
        canceled: Callable[[], bool],
    ) -> tuple[Path, str, AtomicWriteResult]:
        settings = self.settings.current
        limit = _MIB * (
            settings.max_video_size_mb
            if asset.role in _VIDEO_ROLES
            else settings.max_other_asset_size_mb
        )
        length = response.headers.get("content-length")
        total = int(length) if length is not None else None
        if total is not None and total > limit:
            raise DownloadError("DOWNLOAD_TOO_LARGE")
        if total is not None and total <= 0:
            raise InvalidMedia
        if response.headers.get("content-encoding", "identity").lower() != "identity":
            total = None
        mime = response.headers.get("content-type", "").partition(";")[0].strip().lower()
        resolved_mime = mime
        directory = layout.work_dir(work.storage_rel_dir, aweme_id=work.aweme_id)
        digest, header, size = hashlib.sha256(), bytearray(), 0
        next_space_check = _SPACE_CHECK_BYTES
        destination = None
        with staged_file(
            layout.tmp_dir, prefix="media", asset_id=asset.id, task_id=task.id
        ) as (_, part):
            with part.open("wb") as output:
                async for chunk in response.aiter_bytes(_CHUNK):
                    self.storage.require_writable_layout()
                    if canceled():
                        raise DownloadCanceled
                    size += len(chunk)
                    if size > limit:
                        raise DownloadError("DOWNLOAD_TOO_LARGE")
                    if total is not None and size > total:
                        raise TransientDownloadError("DOWNLOAD_INCOMPLETE")
                    if destination is None:
                        header.extend(chunk[: 64 - len(header)])
                        if len(header) == 64:
                            extension, resolved_mime = resolve_download_media(
                                asset.role, mime, bytes(header)
                            )
                            filename = asset_filename(asset.role, asset.sort_order, extension)
                            destination = directory / filename
                    await run_file_io(output.write, chunk)
                    digest.update(chunk)
                    self.bus.progress(
                        task.id, size, total,
                        job_id=task.job_id, work_id=task.work_id, asset_id=task.asset_id, account_id=task.account_id,
                    )
                    if size >= next_space_check:
                        await self._check_space(layout)
                        next_space_check += _SPACE_CHECK_BYTES
                    if canceled():
                        raise DownloadCanceled
                if total is not None and size != total:
                    raise TransientDownloadError("DOWNLOAD_INCOMPLETE")
                if not size:
                    raise InvalidMedia
                if destination is None:
                    extension, resolved_mime = resolve_download_media(
                        asset.role, mime, bytes(header)
                    )
                    filename = asset_filename(asset.role, asset.sort_order, extension)
                    destination = directory / filename
                await run_file_io(output.flush)
                await run_file_io(os.fsync, output.fileno())
                await self._check_space(layout)
                if canceled():
                    raise DownloadCanceled
            await self.storage.verify_writable_layout(layout)
            await run_file_io(publish_staged_file, layout, part, destination)
        return destination, resolved_mime, AtomicWriteResult(digest.hexdigest(), size)
