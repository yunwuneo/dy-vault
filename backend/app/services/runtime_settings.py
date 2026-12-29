import asyncio
import json
from typing import Annotated, Any

from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import select

from app.api.errors import AppError
from app.db.models import AppSetting, utc_now
from app.db.session import DatabaseManager

MAX_REQUEST_DELAY_SECONDS = 300
MAX_POLL_INTERVAL_MINUTES = 43200
MAX_DEEP_SYNC_INTERVAL_DAYS = 365
MAX_JITTER_MINUTES = 1440


class RuntimeSettings(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    request_delay_min_sec: Annotated[float, Field(ge=1, le=MAX_REQUEST_DELAY_SECONDS, strict=True)] = 2.5
    request_delay_max_sec: Annotated[float, Field(ge=1, le=MAX_REQUEST_DELAY_SECONDS, strict=True)] = 5.5
    download_concurrency: Annotated[int, Field(ge=1, le=4, strict=True)] = 2
    incremental_stop_threshold: Annotated[int, Field(ge=1, strict=True)] = 20
    backfill_max_pages_per_run: Annotated[int, Field(ge=1, le=500, strict=True)] = 30
    deep_max_pages_safety_limit: Annotated[int, Field(ge=1, le=2000, strict=True)] = 2000
    max_video_size_mb: Annotated[int, Field(ge=1, le=2**31 - 1, strict=True)] = 2048
    max_other_asset_size_mb: Annotated[int, Field(ge=1, le=2**31 - 1, strict=True)] = 100
    min_free_disk_mb: Annotated[int, Field(ge=64, le=2**31 - 1, strict=True)] = 1024
    download_video_audio_track: Annotated[bool, Field(strict=True)] = False
    download_author_avatar: Annotated[bool, Field(strict=True)] = True
    interaction_upstream_sync_enabled: Annotated[bool, Field(strict=True)] = False
    jitter_minutes: Annotated[int, Field(ge=0, le=MAX_JITTER_MINUTES, strict=True)] = 15

    max_concurrent_sync_accounts: Annotated[int, Field(ge=1, le=4, strict=True)] = 1
    account_sync_stagger_sec: Annotated[int, Field(ge=0, le=3600, strict=True)] = 30
    global_request_delay_min_sec: Annotated[float, Field(ge=0, le=300, strict=True)] = 2.0
    global_request_delay_max_sec: Annotated[float, Field(ge=0, le=300, strict=True)] = 4.0
    download_auto_retry_enabled: Annotated[bool, Field(strict=True)] = True
    download_max_attempts: Annotated[int, Field(ge=1, le=10, strict=True)] = 3
    download_retry_base_delay_sec: Annotated[int, Field(ge=10, le=86400, strict=True)] = 60
    download_retry_max_delay_sec: Annotated[int, Field(ge=10, le=604800, strict=True)] = 3600

    @model_validator(mode="after")
    def ordered_delays(self):
        if self.request_delay_max_sec < self.request_delay_min_sec:
            raise ValueError("Maximum request delay must be at least the minimum")
        if self.global_request_delay_max_sec < self.global_request_delay_min_sec:
            raise ValueError("Maximum global request delay must be at least the minimum")
        if self.download_retry_max_delay_sec < self.download_retry_base_delay_sec:
            raise ValueError("Maximum retry delay must be at least the base delay")
        return self


class SettingsStore:
    def __init__(self, db: DatabaseManager):
        self.db = db
        self.current = RuntimeSettings()
        self.lock = asyncio.Lock()

    async def load(self) -> None:
        async with self.db.read_session() as session:
            values = await session.scalars(
                select(AppSetting).where(AppSetting.key.in_(RuntimeSettings.model_fields))
            )
            stored = {r.key: json.loads(r.value_json) for r in values}
        # Apply the new ceilings to settings saved before the API validated them.
        for key, limit in (
            ("request_delay_min_sec", MAX_REQUEST_DELAY_SECONDS),
            ("request_delay_max_sec", MAX_REQUEST_DELAY_SECONDS),
            ("jitter_minutes", MAX_JITTER_MINUTES),
        ):
            if key in stored:
                stored[key] = min(stored[key], limit)
        self.current = RuntimeSettings(**stored)

    async def patch(self, fields: dict[str, Any]) -> RuntimeSettings:
        async with self.lock:
            try:
                merged = RuntimeSettings.model_validate(self.current.model_dump() | fields)
            except ValueError:
                raise AppError(422, "VALIDATION_ERROR", "Invalid settings values") from None
            async with self.db.write_transaction() as session:
                for key in fields:
                    row = await session.get(AppSetting, key)
                    if row is None:
                        row = AppSetting(key=key)
                        session.add(row)
                    row.value_json = json.dumps(getattr(merged, key))
                    row.updated_at = utc_now()
            self.current = merged
            return merged
