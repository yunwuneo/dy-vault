from __future__ import annotations

import json
import re
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Any, TypeVar

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import (
    Account,
    AppSetting,
    DownloadTask,
    MediaAsset,
    NotificationChannel,
    SyncCursor,
    SyncJob,
    SystemEvent,
    Work,
    format_utc,
    parse_utc,
    utc_now,
)
from app.db.session import DatabaseManager
from app.repositories.works_repo import WorksRepository, clear_asset_retries, record_change
from app.security.crypto import is_valid_encrypted_credential
from app.security.redaction import redact_mapping, redact_text
from app.storage.layout import validate_aweme_id

Record = TypeVar("Record", Account, AppSetting, DownloadTask, NotificationChannel, SyncCursor, SyncJob, SystemEvent)
_JOB_RECORDS = {Account, AppSetting, DownloadTask, NotificationChannel, SyncCursor, SyncJob, SystemEvent}
_MUTABLE_FIELDS = {
    Account: {
        "label",
        "archived_at",
        "sec_uid",
        "uid",
        "nickname",
        "adapter_name",
        "credentials_enc",
        "credentials_meta_json",
        "credentials_updated_at",
        "auth_status",
        "auth_status_reason",
        "last_health_check_at",
        "cooldown_until",
        "sync_enabled",
        "sync_scopes_json",
        "poll_interval_minutes",
        "deep_sync_interval_days",
        "quiet_hours_enabled",
        "quiet_hours_json",
        "quiet_hours_tz_offset_minutes",
    },
    SyncJob: {
        "status",
        "pages_fetched",
        "works_seen",
        "works_created",
        "works_updated",
        "works_disappeared",
        "assets_downloaded",
        "assets_failed",
        "current_stage",
        "error_code",
        "error_message",
        "started_at",
        "finished_at",
    },
    DownloadTask: {
        "account_id",
        "error_code",
        "status",
        "attempt_count",
        "max_attempts",
        "bytes_downloaded",
        "bytes_total",
        "next_retry_at",
        "last_error",
        "started_at",
        "finished_at",
    },
    NotificationChannel: {
        "name", "enabled", "config_enc", "config_meta_json", "levels_json", "categories_json",
        "account_id", "cooldown_seconds", "last_attempt_at", "last_sent_at", "last_status",
        "last_error_code", "last_error", "consecutive_failures",
    },
    SyncCursor: {
        "backfill_cursor",
        "backfill_completed",
        "last_incremental_at",
        "last_deep_sync_at",
    },
    SystemEvent: {"acknowledged_at"},
}
_ERROR_FIELDS = {"auth_status_reason", "error_message", "last_error"}


def account_fields(account: Account | None, *, empty_label: bool = False) -> dict:
    return {
        "account_label": account.label if account else "" if empty_label else None,
        "account_nickname": account.nickname if account else None,
        "account_archived_at": account.archived_at if account else None,
    }


def _apply_fields(record: Record, fields: Mapping[str, Any]) -> None:
    if fields.keys() - _MUTABLE_FIELDS[type(record)]:
        raise ValueError("Unknown or immutable repository field")
    for key, value in fields.items():
        if value is not None:
            if key.endswith("_at") or key == "cooldown_until":
                value = format_utc(value if isinstance(value, datetime) else parse_utc(value))
            elif key in _ERROR_FIELDS:
                value = redact_text(value)
            elif key in {"credentials_enc", "config_enc"} and not is_valid_encrypted_credential(value):
                raise ValueError("Credentials must be encrypted before persistence")
            elif key in {"credentials_meta_json", "config_meta_json"}:
                value = json.dumps(redact_mapping(json.loads(value)), ensure_ascii=False)
        setattr(record, key, value)
    if hasattr(record, "updated_at"):
        record.updated_at = utc_now()


@dataclass(frozen=True)
class StartupRecovery:
    sync_jobs: int
    download_tasks: int


async def recover_interrupted_tasks_on_startup(db: DatabaseManager) -> StartupRecovery:
    async with db.write_transaction() as session:
        now = utc_now()
        jobs = await session.execute(
            update(SyncJob)
            .where(SyncJob.status == "running")
            .values(
                status="failed",
                error_code="STARTUP_RECOVERY",
                error_message="Interrupted by a previous process exit",
                finished_at=now,
            )
        )
        downloads = await session.execute(
            update(DownloadTask)
            .where(DownloadTask.status == "running")
            .values(
                status="queued",
                error_code="STARTUP_RECOVERY",
                next_retry_at=None,
                started_at=None,
                finished_at=None,
                updated_at=now,
            )
        )
        interrupted_assets = MediaAsset.status == "downloading"
        work_ids = (
            await session.scalars(select(MediaAsset.work_id).where(interrupted_assets).distinct())
        ).all()
        if work_ids:
            await session.execute(
                update(MediaAsset)
                .where(interrupted_assets)
                .values(status="pending", updated_at=now)
            )
            for work in await session.scalars(select(Work).where(Work.id.in_(work_ids))):
                previous_archive = work.archive_status
                await WorksRepository.recalculate_archive(session, work, now)
                if work.archive_status != previous_archive:
                    work.updated_at = now
                    record_change(session, "work", work.id, "upsert", now)
        return StartupRecovery(jobs.rowcount, downloads.rowcount)


class JobsRepository:
    def __init__(self, db: DatabaseManager, works: WorksRepository) -> None:
        self.db = db
        self.works = works

    async def get(self, model: type[Record], key: int | str) -> Record | None:
        if model not in _JOB_RECORDS:
            raise ValueError("Unsupported jobs repository model")
        if model is AppSetting and str(key).startswith("_"):
            return None
        async with self.db.read_session() as session:
            return await session.get(model, key)

    async def list(
        self,
        model: type[Record],
        *,
        limit: int = 100,
        offset: int = 0,
        **filters: Any,
    ) -> list[Record]:
        if model not in _JOB_RECORDS or not 1 <= limit <= 100 or offset < 0:
            raise ValueError("Unsupported repository list request")
        columns = model.__table__.c
        if filters.keys() - set(columns.keys()):
            raise ValueError("Unknown repository filter")
        key = columns["key"] if model is AppSetting else columns["id"]
        statement = select(model).filter_by(**filters)
        if model is AppSetting:
            statement = statement.where(~AppSetting.key.startswith("_", autoescape=True))
        statement = statement.order_by(key.desc()).limit(limit).offset(offset)
        async with self.db.read_session() as session:
            return list(await session.scalars(statement))

    async def delete(self, model: type[Record], key: int | str) -> bool:
        if model not in _JOB_RECORDS or model is AppSetting and str(key).startswith("_"):
            raise ValueError("Unsupported repository delete request")
        async with self.db.write_transaction() as session:
            record = await session.get(model, key)
            if record is None:
                return False
            await session.delete(record)
            return True

    async def _create(self, record: Record, **fields: Any) -> Record:
        _apply_fields(record, fields)
        async with self.db.write_transaction() as session:
            session.add(record)
            await session.flush()
        return record

    async def create_account(
        self, label: str, *, platform: str = "douyin", **fields: Any
    ) -> Account:
        return await self._create(Account(label=label, platform=platform), **fields)

    async def create_sync_job(
        self,
        account_id: int,
        scope: str,
        mode: str,
        trigger: str,
        *,
        target_ref: str | None = None,
        **fields: Any,
    ) -> SyncJob:
        if scope == "manual_url":
            validate_aweme_id(target_ref)
        elif scope in {"single_collection", "single_creator"}:
            if not isinstance(target_ref, str) or not re.fullmatch(r"[1-9][0-9]{0,18}", target_ref):
                raise ValueError("target_ref must identify the selected collection or creator")
        elif target_ref is not None:
            raise ValueError("This sync scope does not accept target_ref")
        return await self._create(
            SyncJob(
                account_id=account_id,
                scope=scope,
                mode=mode,
                trigger=trigger,
                target_ref=target_ref,
            ),
            **fields,
        )

    async def create_download_task(
        self,
        work_id: int,
        asset_id: int,
        *,
        job_id: int | None = None,
        account_id: int | None = None,
        **fields: Any,
    ) -> DownloadTask:
        task = DownloadTask(work_id=work_id, asset_id=asset_id, job_id=job_id)
        _apply_fields(task, fields)
        async with self.db.write_transaction() as session:
            asset = await session.get(MediaAsset, asset_id)
            if asset is None or asset.work_id != work_id:
                raise ValueError("Download task asset must belong to its work")
            if asset.status == "ready":
                raise ValueError("Ready assets must not be queued")
            if account_id is None and job_id is not None:
                account_id = await session.scalar(select(SyncJob.account_id).where(SyncJob.id == job_id))
            task.account_id = account_id
            if task.next_retry_at is not None:
                await clear_asset_retries(session, asset_id)
            session.add(task)
            await session.flush()
        return task

    async def upsert_sync_cursor(
        self, account_id: int, scope_key: str, **fields: Any
    ) -> SyncCursor:
        if scope_key not in {"like", "bookmark", "collections"} and not (
            (scope_key.startswith("collection:") and scope_key.removeprefix("collection:"))
            or re.fullmatch(r"creator:[1-9][0-9]{0,18}", scope_key)
        ):
            raise ValueError("Invalid cursor scope")
        async with self.db.write_transaction() as session:
            record = await session.scalar(
                select(SyncCursor).where(
                    SyncCursor.account_id == account_id,
                    SyncCursor.scope_key == scope_key,
                )
            )
            if record is None:
                record = SyncCursor(account_id=account_id, scope_key=scope_key)
                session.add(record)
            _apply_fields(record, fields)
            await session.flush()
        return record

    async def create_system_event(
        self,
        level: str,
        category: str,
        code: str,
        message: str,
        *,
        account_id: int | None = None,
        job_id: int | None = None,
        work_id: int | None = None,
        detail: Mapping[str, Any] | None = None,
    ) -> SystemEvent:
        return await self._create(
            SystemEvent(
                level=level,
                category=category,
                code=redact_text(code),
                message=redact_text(message),
                account_id=account_id,
                job_id=job_id,
                work_id=work_id,
                detail_json=json.dumps(redact_mapping(detail), ensure_ascii=False)
                if detail is not None
                else None,
            )
        )

    async def set_setting(self, key: str, value: Any) -> AppSetting:
        if not key or key.startswith("_"):
            raise ValueError("Setting key is empty or reserved")
        value_json = json.dumps(value, ensure_ascii=False, allow_nan=False)
        async with self.db.write_transaction() as session:
            setting = await session.get(AppSetting, key)
            if setting is None:
                setting = AppSetting(key=key)
                session.add(setting)
            setting.value_json = value_json
            setting.updated_at = utc_now()
        return setting

    async def update(self, model: type[Record], key: int, **fields: Any) -> Record | None:
        if model not in _MUTABLE_FIELDS:
            raise ValueError("Unsupported jobs repository update")
        if model is DownloadTask and fields.get("status") == "url_expired":
            async with self.works.archive_transaction() as (session, affected):
                task = await self._update(session, DownloadTask, key, fields)
                if task:
                    await self.works.update_asset_in_transaction(
                        session,
                        affected,
                        task.asset_id,
                        "failed",
                        last_error=task.last_error or "Download URL expired",
                    )
                return task
        async with self.db.write_transaction() as session:
            return await self._update(session, model, key, fields)

    @staticmethod
    async def _update(
        session: AsyncSession,
        model: type[Record],
        key: int,
        fields: Mapping[str, Any],
    ) -> Record | None:
        record = await session.get(model, key)
        if record is not None:
            if isinstance(record, DownloadTask) and fields.get("next_retry_at") is not None:
                await clear_asset_retries(session, record.asset_id, except_task_id=record.id)
            _apply_fields(record, fields)
        return record
