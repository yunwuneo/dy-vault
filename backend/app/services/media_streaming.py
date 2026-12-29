import os
import re
import stat
from contextlib import AsyncExitStack, ExitStack, aclosing
from pathlib import Path

from anyio import CancelScope
from sqlalchemy import select
from starlette.responses import Response, StreamingResponse
from starlette.types import Receive, Scope, Send

from app.api.errors import AppError
from app.db.models import MediaAsset, Work
from app.repositories.works_repo import WorksRepository
from app.storage.atomic import run_file_io
from app.storage.layout import LibraryLayout, canonical_mime_type
from app.storage.manager import StorageUnavailableError

_RANGE = re.compile(r"bytes=([0-9]{0,20})-([0-9]{0,20})", re.IGNORECASE)


def _parse_range(value: str, size: int) -> tuple[int, int]:
    match = _RANGE.fullmatch(value.strip())
    if match and size > 0:
        first, last = match.groups()
        if not first and last and int(last) > 0:
            return max(0, size - int(last)), size - 1
        if first:
            start, end = int(first), int(last) if last else size - 1
            if start < size and start <= end:
                return start, min(end, size - 1)
    raise AppError(
        416,
        "RANGE_NOT_SATISFIABLE",
        "Requested range cannot be served",
        headers={"Content-Range": f"bytes */{size}", "Accept-Ranges": "bytes"},
    )


class _MediaResponse(StreamingResponse):
    def __init__(self, chunks, *, lease: AsyncExitStack, **kwargs):
        super().__init__(chunks, **kwargs)
        self._lease = lease

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        try:
            await super().__call__(scope, receive, send)
        finally:
            with CancelScope(shield=True):
                async with self._lease, aclosing(self.body_iterator):
                    pass


class MediaStreaming:
    def __init__(self, works: WorksRepository):
        self.works = works
        self.storage = works.storage

    async def respond(
        self,
        asset_id: int,
        *,
        method: str,
        range_header: str | None,
        if_none_match: str | None,
        if_range: str | None,
        attachment: bool = False,
    ) -> Response:
        if not self.storage.is_readable:
            raise StorageUnavailableError()
        async with self.works.db.read_session() as session:
            result = (
                await session.execute(
                    select(MediaAsset, Work).join(Work).where(MediaAsset.id == asset_id)
                )
            ).one_or_none()
        if result is None:
            raise AppError(404, "NOT_FOUND", "Media asset not found")
        asset, work = result
        if asset.status != "ready":
            raise AppError(409, "ASSET_NOT_READY", "Media asset is not ready")
        def locate(layout: LibraryLayout) -> tuple[Path, int]:
            directory = layout.work_dir(work.storage_rel_dir, aweme_id=work.aweme_id)
            path = layout.work_file(layout.root / asset.rel_path)
            if not path.is_relative_to(directory):
                raise ValueError
            info = path.stat()
            if not stat.S_ISREG(info.st_mode):
                raise ValueError
            return path, info.st_size

        async with AsyncExitStack() as lease:
            layout = await lease.enter_async_context(self.storage.track_read())
            try:
                path, size = await run_file_io(locate, layout)
            except OSError as exc:
                await self.storage.report_io_error(exc, root=layout.root)
                if not self.storage.is_readable:
                    raise StorageUnavailableError() from None
                raise AppError(404, "NOT_FOUND", "Archived media file not found") from None
            except (ValueError, TypeError):
                raise AppError(404, "NOT_FOUND", "Archived media file not found") from None
            etag = f'"{asset.sha256}"'
            headers = {
                "ETag": etag,
                "Accept-Ranges": "bytes",
                "X-Content-Type-Options": "nosniff",
                "Cache-Control": "private, max-age=86400",
            }
            if if_none_match and any(
                tag.strip().removeprefix("W/") in {"*", etag} for tag in if_none_match.split(",")
            ):
                return Response(status_code=304, headers=headers)
            if attachment:
                index = f"_{asset.sort_order:03d}" if asset.sort_order else ""
                filename = f"{work.aweme_id}_{asset.role}{index}{path.suffix}"
                headers["Content-Disposition"] = f'attachment; filename="{filename}"'
            start, end, status = 0, size - 1, 200
            if range_header and (if_range is None or if_range.strip() == etag):
                start, end = _parse_range(range_header, size)
                status = 206
                headers["Content-Range"] = f"bytes {start}-{end}/{size}"
            length = end - start + 1
            headers["Content-Length"] = str(length)
            media_type = canonical_mime_type(path.suffix, asset.mime_type)
            if method == "HEAD":
                return Response(status_code=status, headers=headers, media_type=media_type)
            active_lease = lease.pop_all()
            return _MediaResponse(
                self._chunks(path, start, length, layout.root, active_lease),
                lease=active_lease,
                status_code=status,
                headers=headers,
                media_type=media_type,
            )

    async def _chunks(
        self, path: Path, start: int, remaining: int, root: Path, lease: AsyncExitStack,
    ):
        async with lease:
            try:
                with ExitStack() as files:
                    def open_source():
                        file = open(
                            path, "rb", opener=lambda name, flags: os.open(name, flags | os.O_NOFOLLOW)
                        )
                        return files.enter_context(file)

                    source = await run_file_io(open_source)
                    await run_file_io(source.seek, start)
                    while remaining:
                        chunk = await run_file_io(source.read, min(remaining, 64 * 1024))
                        if not chunk:
                            break
                        remaining -= len(chunk)
                        yield chunk
            except OSError as exc:
                await self.storage.report_io_error(exc, root=root)
                raise
