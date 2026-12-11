from dataclasses import dataclass

import httpx
from sqlalchemy import or_, select

from app.api.errors import AppError
from app.db.models import (
    Account,
    Collection,
    CollectionItem,
    Creator,
    CreatorWork,
    DownloadTask,
    SyncJob,
    Work,
    WorkRelation,
    utc_now,
)
from app.repositories.creators_repo import creator_links_visible
from app.repositories.works_repo import WorksRepository, record_change
from app.services.account_service import AccountService
from app.services.sync_coordinator import ACTIVE_JOB_STATUSES, SyncCoordinator
from app.services.url_resolver import resolve_douyin_work_url
from app.storage.layout import is_local_work_id


@dataclass(frozen=True)
class IngestResult:
    status: str
    aweme_id: str
    work_id: int
    job_id: int | None


class IngestService:
    def __init__(
        self,
        works: WorksRepository,
        accounts: AccountService,
        coordinator: SyncCoordinator,
        *,
        client: httpx.AsyncClient | None = None,
    ):
        self.works = works
        self.accounts = accounts
        self.coordinator = coordinator
        self.client = client

    async def ingest(self, account_id: int, input_text: str) -> IngestResult:
        self.works.storage.require_writable_layout()
        self.accounts.require_sync_ready(await self.accounts.get(account_id))
        resolved = await resolve_douyin_work_url(input_text, client=self.client)
        aweme_id = resolved.aweme_id
        async with self.works.ingest_lock(aweme_id), self.coordinator.enqueue_lock:
            layout = self.works.storage.require_writable_layout()
            self.accounts.require_sync_ready(await self.accounts.get(account_id))
            job = None
            async with self.works.archive_transaction(layout=layout) as (session, affected):
                now = utc_now()
                work = await session.scalar(
                    select(Work).where(
                        Work.aweme_id == aweme_id,
                        Work.platform == "douyin",
                    )
                )
                if work is None:
                    work = Work(
                        platform="douyin",
                        aweme_id=aweme_id,
                        work_type="unknown",
                        availability="active",
                        archive_status="pending",
                        is_stub=1,
                        storage_rel_dir=layout.compute_work_rel_dir(aweme_id, None),
                        first_seen_at=now,
                        last_seen_at=now,
                    )
                    session.add(work)
                    await session.flush()
                    record_change(session, "work", work.id, "upsert", now)
                relation = await session.scalar(
                    select(WorkRelation).where(
                        WorkRelation.work_id == work.id,
                        WorkRelation.account_id == account_id,
                        WorkRelation.source_type == "manual_url",
                    )
                )
                restored = relation is not None and relation.state != "present"
                new_relation = relation is None or restored
                if relation is None:
                    relation = WorkRelation(
                        account_id=account_id,
                        work_id=work.id,
                        source_type="manual_url",
                        first_seen_at=now,
                    )
                    session.add(relation)
                relation.state = "present"
                relation.removed_at = None
                relation.last_seen_at = now
                relation.source_input_url = resolved.canonical_source_url
                if work.archive_status == "archived":
                    status = "relation_added" if new_relation else "already_archived"
                    job_id = None
                else:
                    job_id = await session.scalar(
                        select(SyncJob.id)
                        .where(
                            SyncJob.account_id == account_id,
                            SyncJob.scope == "manual_url",
                            SyncJob.target_ref == aweme_id,
                            SyncJob.status.in_(ACTIVE_JOB_STATUSES),
                        )
                        .order_by(SyncJob.id)
                        .limit(1)
                    )
                    if job_id is None and work.archive_status in {"pending", "downloading"}:
                        job_id = await self._existing_download_job(session, work.id, account_id)
                    if job_id is None:
                        job = SyncJob(
                            account_id=account_id,
                            scope="manual_url",
                            mode="single",
                            target_ref=aweme_id,
                            trigger="manual",
                        )
                        session.add(job)
                        await session.flush()
                        job_id = job.id
                    status = "queued"
                    relation.last_seen_job_id = job_id
                await session.flush()
                record_change(
                    session,
                    "work_relation",
                    relation.id,
                    "state_changed" if restored else "upsert",
                    now,
                )
                if not self.works.is_ingest_placeholder(work):
                    affected.add(work.id)
            if job is not None:
                await self.coordinator.submitted(job)
            return IngestResult(status, aweme_id, work.id, job_id)

    @staticmethod
    async def _existing_download_job(session, work_id: int, account_id: int) -> int | None:
        job_id = await session.scalar(
            select(DownloadTask.job_id)
            .join(SyncJob, SyncJob.id == DownloadTask.job_id)
            .where(
                DownloadTask.work_id == work_id,
                DownloadTask.status.in_(ACTIVE_JOB_STATUSES),
                SyncJob.status.in_(ACTIVE_JOB_STATUSES),
                SyncJob.account_id == account_id,
            )
            .order_by(DownloadTask.id)
            .limit(1)
        )
        if job_id is not None:
            return job_id
        return await session.scalar(
            select(SyncJob.id)
            .where(
                SyncJob.status.in_(ACTIVE_JOB_STATUSES),
                SyncJob.account_id == account_id,
                or_(
                    select(WorkRelation.id)
                    .where(
                        WorkRelation.work_id == work_id,
                        WorkRelation.last_seen_job_id == SyncJob.id,
                    )
                    .exists(),
                    select(CreatorWork.id).join(Creator).where(
                        Creator.account_id == account_id, CreatorWork.work_id == work_id,
                        CreatorWork.last_seen_job_id == SyncJob.id,
                    ).exists(),
                    select(CollectionItem.id)
                    .where(
                        CollectionItem.work_id == work_id,
                        CollectionItem.last_seen_job_id == SyncJob.id,
                    )
                    .exists(),
                ),
            )
            .order_by(SyncJob.id)
            .limit(1)
        )

    async def retry_work(self, work_id: int, account_id: int | None) -> SyncJob:
        self.works.storage.require_writable_layout()
        work = await self.works.get_work(work_id)
        if work is None:
            raise AppError(404, "NOT_FOUND", "Work not found")
        if is_local_work_id(work.aweme_id):
            raise AppError(422, "UNSUPPORTED_OPERATION", "Local-only works cannot be fetched from Douyin")
        if account_id is None:
            async with self.works.db.read_session() as session:
                linked = select(WorkRelation.id).where(
                    WorkRelation.account_id == Account.id,
                    WorkRelation.work_id == work_id,
                )
                member = (
                    select(CollectionItem.id)
                    .join(Collection)
                    .where(
                        Collection.account_id == Account.id,
                        CollectionItem.work_id == work_id,
                    )
                )
                creator_link = select(CreatorWork.id).join(Creator).where(
                    Creator.account_id == Account.id, CreatorWork.work_id == work_id,
                )
                present = or_(
                    creator_link.where(creator_links_visible()).exists(),
                    linked.where(WorkRelation.state == "present").exists(),
                    member.where(
                        CollectionItem.state == "present", Collection.state == "present"
                    ).exists(),
                )
                account_id = await session.scalar(
                    select(Account.id)
                    .where(
                        Account.auth_status == "active",
                        Account.archived_at.is_(None),
                        or_(linked.exists(), member.exists(), creator_link.exists()),
                    )
                    .order_by(
                        or_(Account.cooldown_until.is_(None), Account.cooldown_until <= utc_now()).desc(),
                        present.desc(), Account.id,
                    )
                    .limit(1)
                )
            if account_id is None:
                raise AppError(
                    409, "ACCOUNT_UNCONFIGURED", "No active account is linked to this work"
                )
        return await self.coordinator.enqueue(
            account_id, "retry_downloads", "single", work_id=work_id
        )
