import os
import re
import stat
from contextlib import ExitStack
from pathlib import Path

from sqlalchemy import select
from starlette.responses import Response, StreamingResponse

from app.api.errors import AppError
from app.db.models import MediaAsset, Work
from app.repositories.works_repo import WorksRepository
from app.storage.atomic import run_file_io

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


class MediaStreaming:
    def __init__(self, works: WorksRepository):
        self.works = works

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
        layout = self.works.layout
        try:
            directory = layout.work_dir(work.storage_rel_dir, aweme_id=work.aweme_id)
            path = layout.work_file(layout.root / asset.rel_path)
            if not path.is_relative_to(directory):
                raise ValueError
            info = await run_file_io(path.stat)
            if not stat.S_ISREG(info.st_mode):
                raise ValueError
            size = info.st_size
        except (OSError, TypeError, ValueError):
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
        if method == "HEAD":
            return Response(status_code=status, headers=headers, media_type=asset.mime_type)
        return StreamingResponse(
            self._chunks(path, start, length),
            status_code=status,
            headers=headers,
            media_type=asset.mime_type,
        )

    @staticmethod
    async def _chunks(path: Path, start: int, remaining: int):
        # Open inside the iterator so HEAD/304 never hold a file descriptor.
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
