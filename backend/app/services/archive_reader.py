import json
import os

from app.api.errors import AppError
from app.db.models import Work
from app.security.redaction import redact_mapping
from app.storage.atomic import run_file_io
from app.storage.layout import LibraryLayout


def _raw_path(layout: LibraryLayout, work: Work, variant: str):
    if variant not in {"initial", "latest", "tombstone", "import_source"}:
        raise ValueError("Unsupported raw JSON variant")
    directory = layout.work_dir(work.storage_rel_dir, aweme_id=work.aweme_id)
    name = "import_source.json" if variant == "import_source" else f"raw_{variant}.json"
    return layout.work_file(directory / name)


async def has_tombstones(layout: LibraryLayout, works: list[Work]) -> set[int]:
    def find() -> set[int]:
        result = set()
        for work in works:
            try:
                if _raw_path(layout, work, "tombstone").is_file():
                    result.add(work.id)
            except (OSError, ValueError):
                continue
        return result

    return await run_file_io(find) if works else set()


async def read_raw(layout: LibraryLayout, work: Work, variant: str) -> dict:
    def read() -> dict:
        path = _raw_path(layout, work, variant)
        if variant == "import_source" and not work.has_import_source:
            raise FileNotFoundError
        if variant in {"initial", "latest"} and not getattr(work, f"has_raw_{variant}"):
            raise FileNotFoundError
        with open(
            path, "rb", opener=lambda name, flags: os.open(name, flags | os.O_NOFOLLOW)
        ) as source:
            return redact_mapping(json.loads(source.read()))

    try:
        return await run_file_io(read)
    except (OSError, ValueError):
        raise AppError(404, "NOT_FOUND", "Raw JSON not found") from None
