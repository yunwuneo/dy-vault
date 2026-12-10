from __future__ import annotations

import asyncio
import json
import math
from contextlib import suppress
from dataclasses import asdict, dataclass, replace
from fractions import Fraction
from pathlib import Path

from app.storage.atomic import (
    AtomicWriteResult,
    inspect_staged_file,
    publish_staged_file,
    run_file_io,
    staged_file,
)
from app.storage.layout import LibraryLayout


@dataclass(frozen=True)
class MediaProbeResult:
    width: int | None
    height: int | None
    duration_ms: int | None
    video_codec: str | None
    audio_codec: str | None
    bitrate: int | None
    fps: float | None
    is_h265: bool
    probe_json: str


async def _run(*command: str, timeout: float) -> bytes:
    process = await asyncio.create_subprocess_exec(
        *command,
        stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    try:
        stdout, _ = await asyncio.wait_for(process.communicate(), timeout)
    finally:
        if process.returncode is None:
            with suppress(ProcessLookupError):
                process.kill()
            await process.communicate()
    if process.returncode:
        raise ValueError(f"{command[0]} failed with exit status {process.returncode}")
    return stdout


def _number(value, converter):
    try:
        number = converter(value)
        if number >= 0 and math.isfinite(number):
            return number
    except (ValueError, TypeError, OverflowError, ZeroDivisionError):
        pass
    return None


async def probe_media(file_path: Path, *, timeout: float = 30.0) -> MediaProbeResult:
    work_dir = file_path.parent
    if work_dir.name == "images":
        work_dir = work_dir.parent
    source = LibraryLayout.from_work_dir(work_dir).work_file(file_path)
    data = json.loads(
        await _run(
            "ffprobe",
            "-v",
            "error",
            "-protocol_whitelist",
            "file",
            "-print_format",
            "json",
            "-show_format",
            "-show_streams",
            "--",
            f"file:{source}",
            timeout=timeout,
        )
    )
    streams = data.get("streams", [])
    visual = next(
        (
            stream
            for stream in streams
            if stream.get("codec_type") == "video"
            and not stream.get("disposition", {}).get("attached_pic")
        ),
        {},
    )
    audio = next((stream for stream in streams if stream.get("codec_type") == "audio"), {})
    container = data.get("format", {})
    duration = _number(container.get("duration"), float)
    if duration is None:
        duration = _number(visual.get("duration"), float)
    if duration is None:
        duration = _number(audio.get("duration"), float)
    codec = visual.get("codec_name")
    # ffprobe exposes a still image as a video stream. Only keep a playback codec
    # and frame rate for actual video containers.
    still_image = container.get("format_name", "").endswith("_pipe")
    result = MediaProbeResult(
        width=_number(visual.get("width"), int),
        height=_number(visual.get("height"), int),
        duration_ms=round(duration * 1000) if duration is not None else None,
        video_codec=None if still_image else codec,
        audio_codec=audio.get("codec_name"),
        bitrate=_number(container.get("bit_rate"), int),
        fps=None
        if still_image
        else (
            _number(visual.get("avg_frame_rate"), lambda value: float(Fraction(value)))
            or _number(visual.get("r_frame_rate"), lambda value: float(Fraction(value)))
        ),
        is_h265=not still_image and codec in {"hevc", "h265"},
        probe_json="",
    )
    summary = asdict(result)
    del summary["probe_json"]
    summary["format_name"] = container.get("format_name")
    return replace(result, probe_json=json.dumps(summary, separators=(",", ":")))


async def generate_cover_thumbnail(
    cover_path: Path,
    dest_path: Path,
    tmp_dir: Path,
    *,
    max_width: int = 480,
    timeout: float = 30.0,
    asset_id: int | None = None,
    task_id: int | None = None,
    replace: bool = True,
) -> AtomicWriteResult:
    if not 1 <= max_width <= 480:
        raise ValueError("Thumbnail width must be between 1 and 480")
    with staged_file(
        tmp_dir, prefix="cover_thumb", asset_id=asset_id, task_id=task_id
    ) as (layout, part):
        source = layout.work_file(cover_path)
        destination = layout.work_file(dest_path)
        if source.parent != destination.parent or destination.name != "cover_thumb.webp":
            raise ValueError("Thumbnail must be written alongside its source cover")
        await _run(
            "ffmpeg",
            "-v",
            "error",
            "-nostdin",
            "-y",
            "-protocol_whitelist",
            "file",
            "-threads",
            "2",
            "-i",
            f"file:{source}",
            "-vf",
            f"scale='min(iw,{max_width})':-1",
            "-frames:v",
            "1",
            "-c:v",
            "libwebp",
            "-f",
            "webp",
            "--",
            str(part),
            timeout=timeout,
        )
        result = await run_file_io(inspect_staged_file, part)
        created = await run_file_io(
            publish_staged_file, layout, part, destination, replace=replace
        )
    return result if created else await run_file_io(inspect_staged_file, destination)


async def extract_video_cover(
    video_path: Path, dest_path: Path, tmp_dir: Path, *, seek_seconds: float = 1.0,
    timeout: float = 30.0,
) -> AtomicWriteResult:
    with staged_file(tmp_dir, prefix="import_cover") as (layout, part):
        source = layout.work_file(video_path)
        destination = layout.work_file(dest_path)
        if source.parent != destination.parent or destination.name != "cover.jpeg":
            raise ValueError("Video cover must be written alongside its source")
        for seek in (seek_seconds, 0.0) if seek_seconds > 0 else (0.0,):
            try:
                await _run(
                    "ffmpeg", "-v", "error", "-nostdin", "-y", "-protocol_whitelist", "file",
                    "-threads", "2", "-ss", str(seek), "-i", f"file:{source}", "-map", "0:v:0",
                    "-frames:v", "1", "-q:v", "2", "-f", "image2", "-c:v", "mjpeg",
                    "--", str(part), timeout=timeout,
                )
                result = await run_file_io(inspect_staged_file, part)
                break
            except (ValueError, TimeoutError):
                if not seek:
                    raise
        created = await run_file_io(
            publish_staged_file, layout, part, destination, replace=False
        )
    return result if created else await run_file_io(inspect_staged_file, destination)
