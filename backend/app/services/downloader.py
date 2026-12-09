import asyncio
import errno
import hashlib
import json
import os
import shutil
from collections.abc import Awaitable, Callable
from contextlib import asynccontextmanager
from dataclasses import asdict
from pathlib import Path
from urllib.parse import urljoin
from weakref import WeakValueDictionary

import httpx
from sqlalchemy import select

from app.api.errors import AppError
from app.db.models import DownloadTask, MediaAsset, Work, utc_now
from app.repositories.jobs_repo import JobsRepository
from app.repositories.works_repo import WorksRepository
from app.security.url_guard import build_guarded_async_client, sanitize_and_validate_url
from app.services.event_bus import EventBus
from app.services.runtime_settings import SettingsStore
from app.storage.atomic import (
    AtomicWriteResult,
    publish_staged_file,
    run_file_io,
    staged_file,
)
from app.storage.layout import asset_filename, media_extension
from app.storage.media_probe import generate_cover_thumbnail, probe_media

_MIB = 1024 * 1024
_CHUNK = 64 * 1024
_SPACE_CHECK_BYTES = 8 * _MIB
_REDIRECTS = {301, 302, 303, 307, 308}
_VIDEO_ROLES = {"video_primary", "live_photo_video"}


class DiskSpaceLowError(Exception):
    pass


class DownloadCanceled(Exception):
    pass


class ExpiredUrl(Exception):
    pass


class NoCandidateUrl(Exception):
    pass


class InvalidMedia(Exception):
    pass


def download_payload(task: DownloadTask) -> dict:
    return {
        "id": task.id,
        "task_id": task.id,
        "job_id": task.job_id,
        "work_id": task.work_id,
        "asset_id": task.asset_id,
        "status": task.status,
        "bytes_downloaded": task.bytes_downloaded,
        "bytes_total": task.bytes_total,
        "last_error": task.last_error,
    }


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
    ):
        self.jobs = jobs
        self.works = works
        self.layout = works.layout
        self.settings = settings
        self.bus = bus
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
        self._work_locks: WeakValueDictionary[str, asyncio.Lock] = WeakValueDictionary()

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

    async def _check_space(self) -> None:
        required = self.settings.current.min_free_disk_mb * _MIB
        for root in (self.layout.root, self.jobs.db.db_path.parent):
            free = await run_file_io(shutil.disk_usage, root)
            if free.free < required:
                raise DiskSpaceLowError("Insufficient free space for archiving")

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
        failed_only: bool = False,
    ) -> tuple[int, int]:
        async with self._work_locks.setdefault(work.aweme_id, asyncio.Lock()):
            if canceled():
                return 0, 0
            original = await self._assets(work.id)
            eligible = {"failed"} if failed_only else {"pending", "failed"}
            targets = {asset.id for asset in original if asset.status in eligible}
            origin = next((asset for asset in original if asset.role == "cover_origin"), None)
            thumb = next((asset for asset in original if asset.role == "cover_thumb"), None)
            if origin and (origin.id in targets or not failed_only and thumb is None):
                thumb = await self._ensure_thumbnail(work, thumb)
                if thumb.status != "ready":
                    targets.add(thumb.id)
            selected = [
                asset for asset in original if asset.id in targets and asset.role != "cover_thumb"
            ]
            await self._queue_assets(job_id, selected)
            stop = asyncio.Event()

            async def attempt(asset: MediaAsset) -> str:
                try:
                    return await self._download(
                        job_id, work, asset, lambda: canceled() or stop.is_set()
                    )
                except DiskSpaceLowError:
                    stop.set()
                    raise

            # Drain the page's active writers before allowing the worker to advance or pause.
            outcomes = await asyncio.gather(
                *(attempt(asset) for asset in selected), return_exceptions=True
            )
            for outcome in outcomes:
                if isinstance(outcome, BaseException):
                    raise outcome
            expired = {
                asset.id
                for asset, outcome in zip(selected, outcomes)
                if outcome in {"url_expired", "needs_refresh"}
            }
            result = dict(zip((asset.id for asset in selected), outcomes))
            if expired and not canceled() and await refresh(work, expired):
                current = await self._assets(work.id)
                retry = [
                    asset for asset in current if asset.id in expired and asset.status == "pending"
                ]
                await self._queue_assets(job_id, retry)
                retried = await asyncio.gather(
                    *(attempt(asset) for asset in retry), return_exceptions=True
                )
                for asset, outcome in zip(retry, retried):
                    if isinstance(outcome, BaseException):
                        raise outcome
                    result[asset.id] = outcome
            if thumb and thumb.id in targets and not canceled():
                # Wait for the origin attempt (including refresh) before deriving its thumbnail.
                await self._queue_assets(job_id, [thumb])
                result[thumb.id] = await self._download(job_id, work, thumb, canceled)
            return (
                sum(status == "succeeded" for status in result.values()),
                sum(
                    status in {"failed", "url_expired", "needs_refresh"}
                    for status in result.values()
                ),
            )

    async def _queue_assets(self, job_id: int, assets: list[MediaAsset]) -> None:
        if not assets:
            return
        created = []
        async with self.jobs.db.write_transaction() as session:
            active = set(
                await session.scalars(
                    select(DownloadTask.asset_id).where(
                        DownloadTask.asset_id.in_([asset.id for asset in assets]),
                        DownloadTask.status.in_(("queued", "running")),
                    )
                )
            )
            for asset in assets:
                current = await session.get(MediaAsset, asset.id)
                if asset.id not in active and current.status != "ready":
                    task = DownloadTask(job_id=job_id, work_id=asset.work_id, asset_id=asset.id)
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

    async def _claim(self, job_id: int, asset: MediaAsset) -> DownloadTask | None:
        async with self.works.archive_transaction() as (session, affected):
            current = await session.get(MediaAsset, asset.id)
            if current.status == "ready":
                return None
            task = await session.scalar(
                select(DownloadTask).where(
                    DownloadTask.asset_id == asset.id,
                    DownloadTask.status.in_(("queued", "running")),
                )
            )
            if task is None:
                task = DownloadTask(job_id=job_id, work_id=asset.work_id, asset_id=asset.id)
                session.add(task)
            task.job_id = job_id
            task.status = "running"
            task.attempt_count = (task.attempt_count or 0) + 1
            task.started_at = task.updated_at = utc_now()
            task.bytes_downloaded = 0
            task.bytes_total = None
            await session.flush()
            await self.works.update_asset_in_transaction(
                session,
                affected,
                asset.id,
                "downloading",
            )
        self.bus.publish("download.updated", download_payload(task))
        return task

    async def _finish(
        self,
        task: DownloadTask,
        status: str,
        asset_status: str,
        message: str | None = None,
        **asset_fields,
    ) -> None:
        async with self.works.archive_transaction() as (session, affected):
            row = await session.get(DownloadTask, task.id)
            row.status = status
            row.updated_at = utc_now()
            row.finished_at = None if status == "queued" else row.updated_at
            row.last_error = message
            row.bytes_downloaded, row.bytes_total = self.bus.live_progress.get(task.id, (0, None))
            if size := asset_fields.get("file_size_bytes"):
                row.bytes_downloaded = size
                row.bytes_total = row.bytes_total or size
            work = await session.get(Work, task.work_id)
            was_archived = work.archive_status == "archived"
            await self.works.update_asset_in_transaction(
                session,
                affected,
                task.asset_id,
                asset_status,
                last_error=message,
                **asset_fields,
            )
        self.bus.publish("download.updated", download_payload(row))
        if not was_archived and work.archive_status == "archived":
            self.bus.publish(
                "work.archived",
                {
                    "id": work.id,
                    "work_id": work.id,
                    "aweme_id": work.aweme_id,
                    "archive_status": work.archive_status,
                },
            )

    async def _download(
        self,
        job_id: int,
        work: Work,
        asset: MediaAsset,
        canceled: Callable[[], bool],
    ) -> str:
        async with self._slot():
            if canceled():
                return "canceled"
            task = await self._claim(job_id, asset)
            if task is None:
                return "skipped"
            try:
                await self._check_space()
                if asset.role == "cover_thumb":
                    result = await self._thumbnail(work, task)
                    if result is None:
                        await self._finish(
                            task, "canceled", "unavailable", "Origin cover unavailable"
                        )
                        return "unavailable"
                    path, mime, written = result
                else:
                    path, mime, written = await self._mirrors(work, asset, task, canceled)
                try:
                    probe = asdict(await probe_media(path))
                except (OSError, ValueError, TimeoutError):
                    # MIME and magic were already validated. Preserve the original even
                    # when ffprobe cannot extract optional technical metadata.
                    probe = {}
                await self._finish(
                    task,
                    "succeeded",
                    "ready",
                    rel_path=path.relative_to(self.layout.root),
                    mime_type=mime,
                    **asdict(written),
                    **probe,
                )
                return "succeeded"
            except DownloadCanceled:
                await self._finish(task, "canceled", "pending", "Download canceled")
                return "canceled"
            except ExpiredUrl:
                await self._finish(task, "url_expired", "failed", "Media URL expired")
                return "url_expired"
            except NoCandidateUrl:
                await self._finish(task, "failed", "failed", "No media URL is available")
                return "needs_refresh"
            except DiskSpaceLowError:
                await self._finish(
                    task, "failed", "failed", "Insufficient free space for archiving"
                )
                raise
            except asyncio.CancelledError:
                await self._finish(task, "queued", "pending", "Download interrupted")
                raise
            except (OSError, ValueError, InvalidMedia, TimeoutError, httpx.HTTPError):
                await self._finish(task, "failed", "failed", "Media download failed")
                return "failed"
            finally:
                self.bus.clear_progress(task.id)

    async def _thumbnail(
        self,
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
        directory = self.layout.work_dir(work.storage_rel_dir, aweme_id=work.aweme_id)
        source = self.layout.work_file(self.layout.root / origin.rel_path)
        destination = directory / "cover_thumb.webp"
        written = await generate_cover_thumbnail(
            source,
            destination,
            self.layout.tmp_dir,
            asset_id=task.asset_id,
            task_id=task.id,
        )
        return destination, "image/webp", written

    async def _mirrors(
        self,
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
        expired = 0
        for url in urls:
            try:
                return await self._mirror(work, asset, task, url, headers, canceled)
            except ExpiredUrl:
                expired += 1
            except OSError as error:
                if error.errno in {errno.ENOSPC, errno.EDQUOT}:
                    raise DiskSpaceLowError from error
                raise
            except (AppError, httpx.HTTPError, InvalidMedia, ValueError):
                continue
        if not urls:
            raise NoCandidateUrl
        if expired == len(urls):
            raise ExpiredUrl
        raise InvalidMedia

    async def _mirror(
        self,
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
            url = sanitize_and_validate_url(url, allowed_domains=None, upgrade_http=True)
            # A raw Request excludes client cookies, default auth, and client headers.
            request = httpx.Request("GET", url, headers=headers)
            response = None
            try:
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
                if response.status_code != 200:
                    raise InvalidMedia
                return await self._write_response(work, asset, task, response, canceled)
            finally:
                try:
                    if response is not None:
                        await response.aclose()
                finally:
                    self.client.cookies.clear()
        raise InvalidMedia

    async def _write_response(
        self,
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
        if total is not None and not 0 < total <= limit:
            raise InvalidMedia
        if response.headers.get("content-encoding", "identity").lower() != "identity":
            total = None
        mime = response.headers.get("content-type", "").partition(";")[0].strip().lower()
        directory = self.layout.work_dir(work.storage_rel_dir, aweme_id=work.aweme_id)
        digest, header, size = hashlib.sha256(), bytearray(), 0
        next_space_check = _SPACE_CHECK_BYTES
        destination = None
        with staged_file(
            self.layout.tmp_dir, prefix="media", asset_id=asset.id, task_id=task.id
        ) as (layout, part):
            with part.open("wb") as output:
                async for chunk in response.aiter_bytes(_CHUNK):
                    if canceled():
                        raise DownloadCanceled
                    size += len(chunk)
                    if size > limit or total is not None and size > total:
                        raise InvalidMedia
                    if destination is None:
                        header.extend(chunk[: 64 - len(header)])
                        if len(header) == 64:
                            filename = asset_filename(
                                asset.role, asset.sort_order, media_extension(mime, bytes(header))
                            )
                            destination = directory / filename
                    await run_file_io(output.write, chunk)
                    digest.update(chunk)
                    self.bus.progress(
                        task.id, size, total,
                        job_id=task.job_id, work_id=task.work_id, asset_id=task.asset_id,
                    )
                    if size >= next_space_check:
                        await self._check_space()
                        next_space_check += _SPACE_CHECK_BYTES
                    if canceled():
                        raise DownloadCanceled
                if not size or total is not None and size != total:
                    raise InvalidMedia
                if destination is None:
                    filename = asset_filename(
                        asset.role, asset.sort_order, media_extension(mime, bytes(header))
                    )
                    destination = directory / filename
                await run_file_io(output.flush)
                await run_file_io(os.fsync, output.fileno())
                await self._check_space()
                if canceled():
                    raise DownloadCanceled
            await run_file_io(publish_staged_file, layout, part, destination)
        return destination, mime, AtomicWriteResult(digest.hexdigest(), size)
