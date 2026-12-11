import json
import os
import stat

from app.api.errors import AppError
from app.db.models import Work
from app.security.redaction import redact_mapping
from app.storage.atomic import run_file_io
from app.storage.layout import LibraryLayout
from app.storage.manager import StorageManager, StorageUnavailableError


def _raw_path(layout: LibraryLayout, work: Work, variant: str):
    if variant not in {"initial", "latest", "tombstone", "import_source"}:
        raise ValueError("Unsupported raw JSON variant")
    directory = layout.work_dir(work.storage_rel_dir, aweme_id=work.aweme_id)
    name = "import_source.json" if variant == "import_source" else f"raw_{variant}.json"
    return layout.work_file(directory / name)


async def has_tombstones(storage: StorageManager, works: list[Work]) -> set[int]:
    if not works or not storage.is_readable:
        return set()

    def find(layout: LibraryLayout) -> set[int]:
        result = set()
        for work in works:
            try:
                if stat.S_ISREG(_raw_path(layout, work, "tombstone").stat().st_mode):
                    result.add(work.id)
            except (FileNotFoundError, PermissionError, ValueError):
                continue
        return result

    try:
        async with storage.track_read() as layout:
            try:
                return await run_file_io(find, layout)
            except OSError as exc:
                await storage.report_io_error(exc, root=layout.root)
    except StorageUnavailableError:
        pass
    return set()


async def read_raw(storage: StorageManager, work: Work, variant: str) -> dict:
    def read(layout: LibraryLayout) -> dict:
        path = _raw_path(layout, work, variant)
        if variant == "import_source" and not work.has_import_source:
            raise FileNotFoundError
        if variant in {"initial", "latest"} and not getattr(work, f"has_raw_{variant}"):
            raise FileNotFoundError
        with open(
            path, "rb", opener=lambda name, flags: os.open(name, flags | os.O_NOFOLLOW)
        ) as source:
            return redact_mapping(json.loads(source.read()))

    async with storage.track_read() as layout:
        try:
            return await run_file_io(read, layout)
        except OSError as exc:
            await storage.report_io_error(exc, root=layout.root)
            if not storage.is_readable:
                raise StorageUnavailableError() from None
        except ValueError:
            pass
    raise AppError(404, "NOT_FOUND", "Raw JSON not found") from None
