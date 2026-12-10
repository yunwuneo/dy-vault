"""Free-space checks shared by local imports and downloads."""

import shutil
from pathlib import Path

from app.storage.atomic import run_file_io


class DiskSpaceLowError(Exception):
    pass


async def check_disk_space(
    library_dir: Path,
    data_dir: Path,
    min_free_mb: int,
    *,
    extra_bytes: int = 0,
) -> None:
    required = min_free_mb * 1024 * 1024
    for root, reserve in ((library_dir, extra_bytes), (data_dir, 0)):
        free = await run_file_io(shutil.disk_usage, root)
        if free.free < required + reserve:
            raise DiskSpaceLowError("Insufficient free space for archiving")
