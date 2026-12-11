"""Subscription lifecycle and interactive Douyin profile requests."""

import asyncio
import json
import logging
import math
import time
from collections.abc import Awaitable, Callable
from contextlib import asynccontextmanager, suppress
from datetime import UTC, datetime
from typing import TYPE_CHECKING
from weakref import WeakValueDictionary

import httpx
from sqlalchemy import case, delete, func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import aliased

from app.api.errors import AppError
from app.collectors.base import AccountCredentials, CollectedCreatorProfile, CollectorAdapter
from app.collectors.errors import (
    CollectorError,
    CreatorUnavailableError,
    RateLimitedError,
    SessionExpiredError,
    VerificationRequiredError,
)
from app.collectors.identifiers import clean_creator_display_name, normalize_creator_nickname
from app.db.models import (
    Account,
    Creator,
    CreatorWork,
    ImportBatch,
    ImportItem,
    SyncCursor,
    SyncJob,
    Work,
    utc_now,
)
from app.repositories.creators_repo import (
    ACTIVE_CREATOR_IMPORT_STATUSES,
    ACTIVE_CREATOR_JOB_SCOPES,
    CreatorsRepository,
    apply_creator_profile,
)
from app.repositories.works_repo import WorksRepository, record_change
from app.security.crypto import CredentialDecryptionError
from app.security.redaction import redact_text
from app.security.url_guard import sanitize_and_validate_url
from app.services.account_service import AUTH_FAILURES, AccountService, account_by_id
from app.services.url_resolver import resolve_douyin_creator_url

if TYPE_CHECKING:
    from app.importers.service import ImportService
    from app.services.sync_coordinator import SyncCoordinator

logger = logging.getLogger(__name__)
_AVATAR_CDN_DOMAINS = ("douyinpic.com", "bytedance.com", "byteimg.com", "pstatp.com", "snssdk.com")


def require_creator(creator: Creator | None, account_id: int | None = None) -> Creator:
    if creator is None or (account_id is not None and creator.account_id != account_id):
        raise AppError(404, "NOT_FOUND", "Creator not found")
    return creator


def require_not_merged(creator: Creator) -> None:
    if creator.state == "merged":
        raise AppError(
            409,
            "CREATOR_ALREADY_MERGED",
            "Creator has been merged",
            {
                "merged_into_creator_id": creator.merged_into_creator_id,
            },
        )


def require_active_creator(creator: Creator) -> None:
    require_not_merged(creator)
    if creator.state != "active":
        raise AppError(409, "CREATOR_NOT_ACTIVE", "Creator is not subscribed")


def require_syncable_creator(creator: Creator) -> None:
    require_active_creator(creator)
    if creator.sec_uid is None:
        raise AppError(409, "CREATOR_LOCAL_ONLY", "Bind this creator to a Douyin profile first")


def _require_bindable(creator: Creator) -> None:
    require_active_creator(creator)
    if creator.sec_uid is not None:
        raise AppError(409, "CREATOR_ALREADY_BOUND", "Creator already has a Douyin profile")


def _name(value: str) -> str:
    name = clean_creator_display_name(value)
    if not name or not normalize_creator_nickname(name):
        raise AppError(422, "VALIDATION_ERROR", "A creator nickname is required")
    return name


def _duplicate() -> AppError:
    return AppError(409, "CONFLICT_CREATOR_DUPLICATE", "A matching creator already exists")


def _local_creators(account_id: int, nickname: str):
    return select(Creator).where(
        Creator.account_id == account_id,
        Creator.platform == "douyin",
        Creator.sec_uid.is_(None),
        Creator.normalized_nickname == normalize_creator_nickname(nickname),
    )


def _online_creators(account_id: int, *sec_uids: str):
    return select(Creator).where(
        Creator.account_id == account_id,
        Creator.platform == "douyin",
        Creator.sec_uid.in_(sec_uids),
        Creator.state != "merged",
    )


def _profile_view(profile: CollectedCreatorProfile) -> dict:
    avatar = None
    for url in profile.avatar_urls:
        with suppress(AppError):
            avatar = sanitize_and_validate_url(
                url,
                allowed_domains=_AVATAR_CDN_DOMAINS,
                upgrade_http=True,
            )
            break
    return {
        "sec_uid": profile.sec_uid,
        "uid": profile.uid,
        "unique_id": profile.unique_id,
        "nickname": profile.nickname,
        "signature": redact_text(profile.signature) if profile.signature else None,
        "avatar_preview_url": avatar,
        "aweme_count": profile.aweme_count,
        "follower_count": profile.follower_count,
        "is_private": profile.is_private,
        "is_banned": profile.is_banned,
    }


async def _link_counts(session, source_id: int, target_id: int) -> dict[str, int]:
    target = aliased(CreatorWork)
    overlap = (
        select(target.id)
        .where(
            target.work_id == CreatorWork.work_id,
            target.creator_id == target_id,
        )
        .exists()
    )
    count, shared = (
        await session.execute(
            select(func.count(), func.count().filter(overlap)).where(
                CreatorWork.creator_id == source_id
            )
        )
    ).one()
    return {"source_works_count": count, "overlap_works_count": shared}


class CreatorService:
    def __init__(
        self,
        works: WorksRepository,
        accounts: AccountService,
        coordinator: "SyncCoordinator",
        importer: "ImportService",
        *,
        resolver_client: httpx.AsyncClient | None = None,
    ) -> None:
        self.works = works
        self.db = works.db
        self.repo = CreatorsRepository(self.db)
        self.accounts = accounts
        self.coordinator = coordinator
        self.importer = importer
        self.resolver_client = resolver_client
        self._interactive: WeakValueDictionary[int, asyncio.Lock] = WeakValueDictionary()
        self._meta_queue: asyncio.Queue[int] = asyncio.Queue()
        self._meta_queued: set[int] = set()
        self._deferred_meta_ids: set[int] = set()
        self._meta_paused = False
        self._meta_idle = asyncio.Event()
        self._meta_idle.set()
        self._meta_task: asyncio.Task | None = None

    def start(self) -> None:
        if self._meta_task is None:
            self._meta_task = asyncio.create_task(self._refresh_metadata())

    async def close(self) -> None:
        if self._meta_task is not None:
            await self._meta_queue.join()
            self._meta_task.cancel()
            with suppress(asyncio.CancelledError):
                await self._meta_task
            self._meta_task = None

    async def pause_meta_refresh(self, timeout: float = 10.0) -> None:
        self._meta_paused = True
        self._deferred_meta_ids.update(self._meta_queued)
        self._meta_queued.clear()
        while not self._meta_queue.empty():
            self._meta_queue.get_nowait()
            self._meta_queue.task_done()
        async with asyncio.timeout(timeout):
            await self._meta_idle.wait()

    def resume_meta_refresh(self) -> None:
        self._meta_paused = False
        if self.works.storage.is_writable:
            for creator_id in self._deferred_meta_ids - self._meta_queued:
                self._meta_queued.add(creator_id)
                self._meta_queue.put_nowait(creator_id)
            self._deferred_meta_ids.clear()

    async def refresh_metadata(self, creator_id: int) -> None:
        if self._meta_paused or not self.works.storage.is_writable:
            self._deferred_meta_ids.add(creator_id)
        elif self._meta_task is not None and creator_id not in self._meta_queued:
            self._meta_queued.add(creator_id)
            self._meta_queue.put_nowait(creator_id)

    async def _refresh_metadata(self) -> None:
        while True:
            creator_id = await self._meta_queue.get()
            self._meta_queued.discard(creator_id)
            try:
                if not await self._refresh_creator_works(creator_id):
                    if self._meta_paused or not self.works.storage.is_writable:
                        self._deferred_meta_ids.add(creator_id)
                    else:
                        await self.refresh_metadata(creator_id)
            except Exception:
                logger.exception("Failed to enumerate metadata for creator %s", creator_id)
            finally:
                self._meta_queue.task_done()

    async def _refresh_creator_works(self, creator_id: int) -> bool:
        after = 0
        generation = self.works.storage.layout_generation
        while not self._meta_paused and self.works.storage.is_writable:
            async with self.db.read_session() as session:
                ids = list(
                    await session.scalars(
                        select(CreatorWork.work_id)
                        .where(CreatorWork.creator_id == creator_id, CreatorWork.work_id > after)
                        .order_by(CreatorWork.work_id)
                        .limit(64)
                    )
                )
            for work_id in ids:
                if (
                    self._meta_paused
                    or not self.works.storage.is_writable
                    or self.works.storage.layout_generation != generation
                ):
                    return False
                self._meta_idle.clear()
                try:
                    await self.works.refresh_work_meta(work_id)
                except Exception:
                    logger.exception("Failed to refresh metadata for work %s", work_id)
                finally:
                    self._meta_idle.set()
            if not ids:
                return True
            after = ids[-1]
        return False

    async def _call_upstream[T](
        self,
        account_id: int,
        fn: Callable[[CollectorAdapter, AccountCredentials], Awaitable[T]],
    ) -> T:
        # Serialize interactive calls before reading credentials so queued calls see the breaker.
        async with self._interactive.setdefault(account_id, asyncio.Lock()):
            async with self.accounts.lock(account_id):
                account = await self.accounts.get(account_id)
                self.accounts.require_sync_ready(account)
                adapter = self.accounts.adapter(account)
                credentials = await self.accounts.credentials(account)
                cred_ts = account.credentials_updated_at
            try:
                return await fn(adapter, credentials)
            except (SessionExpiredError, VerificationRequiredError) as error:
                status = (
                    "session_expired"
                    if isinstance(error, SessionExpiredError)
                    else "verification_required"
                )
                await self.accounts.trip(
                    account_id, expected_credentials_updated_at=cred_ts, status=status
                )
                raise AppError(409, *AUTH_FAILURES[status]) from None
            except RateLimitedError as error:
                await self.accounts.apply_rate_limit(
                    account_id, cred_ts, error.account_cooldown_until
                )
                retry = max(
                    1, math.ceil((error.account_cooldown_until - datetime.now(UTC)).total_seconds())
                )
                raise AppError(
                    429,
                    "UPSTREAM_RATE_LIMITED",
                    "Douyin request rate limited",
                    headers={"Retry-After": str(retry)},
                ) from None
            except CreatorUnavailableError as error:
                raise AppError(404, error.code or "CREATOR_NOT_FOUND", str(error)) from None
            except CollectorError as error:
                status, code = {
                    "MISSING_SEC_UID": (409, "ACCOUNT_IDENTITY_MISSING"),
                    "FOLLOWING_LIST_PRIVATE": (403, "FOLLOWING_LIST_PRIVATE"),
                    "INVALID_CURSOR": (422, "INVALID_CURSOR"),
                    "SSRF_BLOCKED": (403, "SSRF_BLOCKED"),
                }.get(error.code, (502, error.code or "UPSTREAM_ERROR"))
                message = (
                    "Check the account session or supply its Douyin sec_uid first"
                    if code == "ACCOUNT_IDENTITY_MISSING"
                    else str(error)
                )
                raise AppError(status, code, message) from None

    async def _profile(
        self, account_id: int, input_text: str, bind_creator_id: int | None = None
    ) -> CollectedCreatorProfile:
        self.accounts.require_sync_ready(await self.accounts.get(account_id))
        if bind_creator_id is not None:
            async with self.db.read_session() as session:
                source = require_creator(await session.get(Creator, bind_creator_id), account_id)
                _require_bindable(source)
        resolved = await resolve_douyin_creator_url(input_text, client=self.resolver_client)
        profile = await self._call_upstream(
            account_id,
            lambda adapter, creds: adapter.fetch_user_profile(creds, resolved.sec_uid),
        )
        if profile.sec_uid != resolved.sec_uid:
            raise AppError(502, "UNEXPECTED_SEC_UID", "Douyin returned a different creator")
        return profile

    async def resolve(self, account_id: int, input_text: str, bind_creator_id: int | None) -> dict:
        profile = await self._profile(account_id, input_text, bind_creator_id)
        counts = {"source_works_count": None, "overlap_works_count": None}
        async with self.db.read_session() as session:
            existing = await session.scalar(_online_creators(account_id, profile.sec_uid))
            local = await session.scalar(
                _local_creators(account_id, profile.nickname).where(Creator.state == "active")
            )
            if bind_creator_id is not None:
                source = require_creator(await session.get(Creator, bind_creator_id), account_id)
                _require_bindable(source)
                if existing is not None:
                    counts = await _link_counts(session, source.id, existing.id)
        views = await self.repo.views([item.id for item in (existing, local) if item is not None])
        return {
            **_profile_view(profile),
            **counts,
            "existing_creator": views.get(existing.id) if existing else None,
            "local_match_creator": views.get(local.id) if local else None,
        }

    async def following(
        self, account_id: int, cursor: str | None, count: int, source_type: int
    ) -> dict:
        cipher = self.accounts.cipher
        aad = f"dy-vault:account:{account_id}:following_cursor:{source_type}:v1".encode()
        upstream_cursor = None
        if cursor is not None:
            try:
                if len(cursor) > 1024:
                    raise ValueError
                value = cipher.decrypt_json_with_aad(aad, cursor)
                if (
                    not isinstance(value, dict)
                    or set(value) != {"c", "exp"}
                    or type(value["exp"]) is not int
                    or value["exp"] < int(time.time())
                    or not isinstance(value["c"], str)
                    or not 1 <= len(value["c"]) <= 256
                ):
                    raise ValueError
                upstream_cursor = value["c"]
            except (ValueError, CredentialDecryptionError):
                raise AppError(
                    422, "INVALID_CURSOR", "Invalid or expired following cursor"
                ) from None
        page = await self._call_upstream(
            account_id,
            lambda adapter, creds: adapter.fetch_user_following_page(
                creds,
                upstream_cursor,
                count,
                source_type=source_type,
            ),
        )
        async with self.db.read_session() as session:
            creators = list(
                await session.scalars(
                    select(Creator).where(
                        Creator.account_id == account_id,
                        Creator.platform == "douyin",
                        Creator.state != "merged",
                    )
                )
            )
        online = {item.sec_uid: item for item in creators if item.sec_uid is not None}
        local: dict[str, list[int]] = {}
        for item in creators:
            if item.sec_uid is None and item.state == "active":
                local.setdefault(item.normalized_nickname, []).append(item.id)
        items = []
        for profile in page.items:
            existing = online.get(profile.sec_uid)
            matches = local.get(normalize_creator_nickname(profile.nickname), [])
            items.append(
                {
                    **_profile_view(profile),
                    "already_subscribed": bool(existing and existing.state == "active"),
                    "creator_id": existing.id if existing else None,
                    "creator_state": existing.state if existing else None,
                    "local_match_creator_id": matches[0] if len(matches) == 1 else None,
                }
            )
        next_cursor = (
            cipher.encrypt_json_with_aad(
                aad, {"c": page.next_cursor, "exp": int(time.time()) + 3600}
            )
            if page.has_more and page.next_cursor
            else None
        )
        return {
            "account_id": account_id,
            "items": items,
            "next_cursor": next_cursor,
            "has_more": page.has_more,
            "total": page.raw_page_meta.get("total"),
        }

    async def get(self, creator_id: int) -> Creator:
        async with self.db.read_session() as session:
            return require_creator(await session.get(Creator, creator_id))

    async def detail(self, creator_id: int) -> dict:
        view = (await self.repo.views([creator_id])).get(creator_id)
        if view is None:
            raise AppError(404, "NOT_FOUND", "Creator not found")
        return view

    async def _account_in_transaction(self, session, account_id: int) -> Account:
        account = account_by_id(await session.get(Account, account_id))
        self.accounts.require_unarchived(account)
        return account

    @staticmethod
    async def _check_creator_jobs(session, account_id: int, creator_id: int | None = None) -> None:
        query = select(SyncJob.id).where(
            SyncJob.account_id == account_id,
            SyncJob.scope.in_(ACTIVE_CREATOR_JOB_SCOPES),
            SyncJob.status.in_(("queued", "running")),
        )
        if creator_id is not None:
            query = query.where(
                (SyncJob.scope != "single_creator") | (SyncJob.target_ref == str(creator_id))
            )
        if await session.scalar(query.limit(1)) is not None:
            raise AppError(409, "CONFLICT_JOB_RUNNING", "A creator sync is queued or running")

    def _publish_update(self, creator: Creator) -> None:
        self.coordinator.bus.publish(
            "creator.updated",
            {
                "id": creator.id,
                "creator_id": creator.id,
                "account_id": creator.account_id,
                "state": creator.state,
            },
        )

    async def _enqueue(self, account_id: int, creator_ids: list[int]) -> dict:
        job_id = enqueue_error = None
        if creator_ids:
            try:
                job = await self.coordinator.enqueue(
                    account_id,
                    "single_creator" if len(creator_ids) == 1 else "creators",
                    "incremental",
                    creator_id=creator_ids[0] if len(creator_ids) == 1 else None,
                )
                job_id = job.id
            except AppError as error:
                enqueue_error = error.code
        return {"job_id": job_id, "sync_enqueue_error": enqueue_error}

    async def create(
        self,
        account_id: int,
        input_text: str | None,
        local_nickname: str | None,
        sync_enabled: bool | None,
        sync_now: bool,
        note: str | None,
    ) -> dict:
        self.accounts.require_unarchived(await self.accounts.get(account_id))
        profile = await self._profile(account_id, input_text) if input_text is not None else None
        nickname = _name(local_nickname) if local_nickname is not None else None
        enabled = (sync_enabled is not False) if profile else False
        if profile is None and sync_enabled:
            raise AppError(422, "VALIDATION_ERROR", "A local creator cannot enable online sync")
        try:
            async with self.db.write_transaction() as session:
                await self._account_in_transaction(session, account_id)
                query = (
                    _online_creators(account_id, profile.sec_uid)
                    if profile
                    else _local_creators(account_id, nickname).where(Creator.state != "merged")
                )
                creator = await session.scalar(query)
                status = "already_exists"
                now = utc_now()
                if creator is None:
                    creator = Creator(
                        account_id=account_id,
                        platform="douyin",
                        sec_uid=profile.sec_uid if profile else None,
                        nickname=nickname or "",
                        normalized_nickname=normalize_creator_nickname(nickname or ""),
                        origin="manual_url" if profile else "local_import",
                        state="active",
                        sync_enabled=int(enabled),
                        note=redact_text(note) if note else None,
                    )
                    session.add(creator)
                    status = "created"
                elif creator.state == "unsubscribed":
                    creator.state, creator.unsubscribed_at, creator.sync_enabled = (
                        "active",
                        None,
                        int(enabled),
                    )
                    creator.updated_at = now
                    if note is not None:
                        creator.note = redact_text(note)
                    status = "reactivated"
                if status != "already_exists":
                    if profile:
                        apply_creator_profile(creator, profile, now, authoritative=True)
                    await session.flush()
                    record_change(session, "creator", creator.id, "upsert", now)
        except IntegrityError:
            raise _duplicate() from None
        if status != "already_exists":
            self._publish_update(creator)
        if status == "reactivated":
            await self.refresh_metadata(creator.id)
        requested = [creator.id] if sync_now and profile and status != "already_exists" else []
        return {
            "status": status,
            "creator": await self.detail(creator.id),
            **await self._enqueue(account_id, requested),
        }

    async def create_batch(
        self,
        account_id: int,
        profiles: list[CollectedCreatorProfile],
        sync_enabled: bool,
        sync_now: bool,
    ) -> dict:
        counts = {"created_count": 0, "reactivated_count": 0, "already_exists_count": 0}
        changed, restored, all_items = [], [], []
        try:
            async with self.db.write_transaction() as session:
                await self._account_in_transaction(session, account_id)
                known = {
                    creator.sec_uid: creator
                    for creator in await session.scalars(
                        _online_creators(account_id, *(p.sec_uid for p in profiles))
                    )
                }
                now = utc_now()
                for profile in profiles:
                    creator = known.get(profile.sec_uid)
                    if creator is None:
                        creator = Creator(
                            account_id=account_id,
                            platform="douyin",
                            sec_uid=profile.sec_uid,
                            origin="following",
                            state="active",
                            sync_enabled=int(sync_enabled),
                            nickname="",
                            normalized_nickname="",
                        )
                        apply_creator_profile(creator, profile, now, authoritative=True)
                        creator.profile_synced_at = None
                        session.add(creator)
                        changed.append(creator)
                        counts["created_count"] += 1
                    elif creator.state == "unsubscribed":
                        creator.state, creator.unsubscribed_at = "active", None
                        creator.sync_enabled, creator.updated_at = int(sync_enabled), now
                        changed.append(creator)
                        restored.append(creator)
                        counts["reactivated_count"] += 1
                    else:
                        counts["already_exists_count"] += 1
                    all_items.append(creator)
                await session.flush()
                for creator in changed:
                    record_change(session, "creator", creator.id, "upsert", now)
        except IntegrityError:
            raise _duplicate() from None
        for creator in changed:
            self._publish_update(creator)
        for creator in restored:
            await self.refresh_metadata(creator.id)
        jobs = await self._enqueue(
            account_id, [c.id for c in changed if c.sync_enabled] if sync_now else []
        )
        views = await self.repo.views([creator.id for creator in all_items])
        return {**counts, **jobs, "items": [views[creator.id] for creator in all_items]}

    async def patch(self, creator_id: int, changes: dict) -> dict:
        refresh = False
        try:
            async with self.db.write_transaction() as session:
                creator = require_creator(await session.get(Creator, creator_id))
                await self._account_in_transaction(session, creator.account_id)
                require_not_merged(creator)
                if changes.get("reactivate") and creator.state == "unsubscribed":
                    creator.state, creator.unsubscribed_at = "active", None
                    refresh = True
                if (nickname := changes.get("nickname")) is not None:
                    if creator.sec_uid is not None:
                        raise AppError(
                            422, "VALIDATION_ERROR", "Online creator nicknames are set by Douyin"
                        )
                    creator.nickname = _name(nickname)
                    creator.normalized_nickname = normalize_creator_nickname(creator.nickname)
                    refresh = True
                if (enabled := changes.get("sync_enabled")) is not None:
                    if enabled:
                        require_syncable_creator(creator)
                    creator.sync_enabled = int(enabled)
                if "note" in changes:
                    creator.note = redact_text(changes["note"]) if changes["note"] else None
                creator.updated_at = utc_now()
                record_change(session, "creator", creator.id, "upsert", creator.updated_at)
        except IntegrityError:
            raise _duplicate() from None
        self._publish_update(creator)
        if refresh:
            await self.refresh_metadata(creator.id)
        return await self.detail(creator.id)

    async def unsubscribe(self, creator_id: int) -> dict:
        async with self.coordinator.enqueue_lock, self.db.write_transaction() as session:
            creator = require_creator(await session.get(Creator, creator_id))
            await self._account_in_transaction(session, creator.account_id)
            require_not_merged(creator)
            changed = creator.state != "unsubscribed"
            if changed:
                await self._check_creator_jobs(session, creator.account_id, creator.id)
                creator.state, creator.sync_enabled = "unsubscribed", 0
                creator.unsubscribed_at = creator.updated_at = utc_now()
                record_change(session, "creator", creator.id, "state_changed", creator.updated_at)
        if changed:
            self._publish_update(creator)
            await self.refresh_metadata(creator.id)
        return await self.detail(creator.id)

    async def sync(self, creator_id: int, mode: str) -> SyncJob:
        creator = await self.get(creator_id)
        return await self.coordinator.enqueue(
            creator.account_id, "single_creator", mode, creator_id=creator_id
        )

    @asynccontextmanager
    async def _binding_transaction(self, creator_id: int, account_id: int):
        async with (
            self.accounts.lock(account_id),
            self.coordinator.enqueue_lock,
            self.importer.control_lock,
        ):
            async with self.db.write_transaction() as session:
                await self._account_in_transaction(session, account_id)
                await self._check_creator_jobs(session, account_id)
                if (
                    await session.scalar(
                        select(ImportBatch.id)
                        .where(
                            ImportBatch.target_account_id == account_id,
                            ImportBatch.status.in_(ACTIVE_CREATOR_IMPORT_STATUSES),
                        )
                        .limit(1)
                    )
                    is not None
                ):
                    raise AppError(409, "IMPORT_BATCH_ACTIVE", "A creator import is active")
                source = require_creator(await session.get(Creator, creator_id), account_id)
                _require_bindable(source)
                yield session, source

    async def bind(
        self,
        creator_id: int,
        input_text: str,
        merge_if_exists: bool,
        sync_enabled: bool,
        keep_local_nickname: bool,
        sync_now: bool,
    ) -> dict:
        source = await self.get(creator_id)
        _require_bindable(source)
        profile = await self._profile(source.account_id, input_text, creator_id)
        result = {
            "action": "bound",
            "merged_from_creator_id": None,
            "moved_works": 0,
            "deduplicated_works": 0,
        }
        try:
            async with self._binding_transaction(creator_id, source.account_id) as (
                session,
                source,
            ):
                target = await session.scalar(_online_creators(source.account_id, profile.sec_uid))
                now = utc_now()
                if target is None:
                    target = source
                    target.sec_uid, target.sync_enabled = profile.sec_uid, int(sync_enabled)
                    works = await session.scalars(
                        select(Work)
                        .join(CreatorWork, CreatorWork.work_id == Work.id)
                        .where(CreatorWork.creator_id == source.id, Work.author_sec_uid.is_(None))
                    )
                    for work in works:
                        self._backfill_author(
                            session, work, source.normalized_nickname, profile.sec_uid, now
                        )
                    apply_creator_profile(
                        target,
                        profile,
                        now,
                        authoritative=True,
                        keep_nickname=keep_local_nickname,
                    )
                    record_change(session, "creator", target.id, "upsert", now)
                elif not merge_if_exists:
                    raise AppError(
                        409,
                        "CONFLICT_CREATOR_DUPLICATE",
                        "A matching creator already exists",
                        {
                            "existing_creator_id": target.id,
                            "existing_nickname": target.nickname,
                            "existing_state": target.state,
                            "existing_sec_uid": target.sec_uid,
                            **await _link_counts(session, source.id, target.id),
                        },
                    )
                else:
                    result = {
                        "action": "merged",
                        **await self._merge_rows(session, source, target, now),
                    }
                    target.sync_enabled = int(sync_enabled)
                    apply_creator_profile(target, profile, now, authoritative=True)
        except IntegrityError:
            raise _duplicate() from None
        await self._publish_binding(source, target)
        return {
            **result,
            "creator": await self.detail(target.id),
            **await self._enqueue(target.account_id, [target.id] if sync_now else []),
        }

    async def merge(self, creator_id: int, target_creator_id: int) -> dict:
        if creator_id == target_creator_id:
            raise AppError(422, "VALIDATION_ERROR", "Source and target must be different creators")
        source = await self.get(creator_id)
        async with self._binding_transaction(creator_id, source.account_id) as (session, source):
            target = require_creator(
                await session.get(Creator, target_creator_id), source.account_id
            )
            if target.platform != source.platform:
                raise AppError(422, "VALIDATION_ERROR", "Creators must belong to the same platform")
            require_not_merged(target)
            result = await self._merge_rows(session, source, target, utc_now())
        await self._publish_binding(source, target)
        return {**result, "creator": await self.detail(target.id)}

    async def _publish_binding(self, source: Creator, target: Creator) -> None:
        self._publish_update(target)
        if source.id != target.id:
            self.coordinator.bus.publish(
                "creator.merged",
                {
                    "id": source.id,
                    "creator_id": source.id,
                    "account_id": source.account_id,
                    "merged_from_creator_id": source.id,
                    "merged_into_creator_id": target.id,
                },
            )
        await self.refresh_metadata(target.id)

    @staticmethod
    def _backfill_author(session, work: Work, nickname: str, sec_uid: str | None, now: str) -> None:
        if (
            sec_uid
            and work.author_sec_uid is None
            and (
                not work.author_nickname
                or normalize_creator_nickname(work.author_nickname) == nickname
            )
        ):
            work.author_sec_uid, work.updated_at = sec_uid, now
            record_change(session, "work", work.id, "upsert", now)

    async def _merge_rows(self, session, source: Creator, target: Creator, now: str) -> dict:
        restored = target.state == "unsubscribed"
        if restored:
            target.state, target.unsubscribed_at = "active", None
        if source.note:
            target.note = "\n".join(part for part in (target.note, source.note) if part)[:1024]
        existing = aliased(CreatorWork)
        rows = (
            await session.execute(
                select(CreatorWork, existing, Work)
                .outerjoin(
                    existing,
                    (existing.creator_id == target.id) & (existing.work_id == CreatorWork.work_id),
                )
                .join(Work, Work.id == CreatorWork.work_id)
                .where(CreatorWork.creator_id == source.id)
            )
        ).all()
        moved = deduplicated = 0
        for old, current, work in rows:
            if current is None:
                old.creator_id = target.id
                record_change(session, "creator_work", old.id, "upsert", now)
                moved += 1
            else:
                current.has_local_source |= old.has_local_source
                current.first_seen_at = min(current.first_seen_at, old.first_seen_at)
                current.last_seen_at = max(current.last_seen_at, old.last_seen_at)
                if old.has_remote_source:
                    if not current.has_remote_source or old.state == "present":
                        current.state, current.removed_at = old.state, old.removed_at
                    current.has_remote_source = 1
                    current.is_pinned |= old.is_pinned
                    positions = [
                        x for x in (current.sort_position, old.sort_position) if x is not None
                    ]
                    jobs = [
                        x for x in (current.last_seen_job_id, old.last_seen_job_id) if x is not None
                    ]
                    current.sort_position = min(positions, default=None)
                    current.last_seen_job_id = max(jobs, default=None)
                await session.delete(old)
                record_change(session, "creator_work", old.id, "deleted", now)
                record_change(session, "creator_work", current.id, "upsert", now)
                deduplicated += 1
            self._backfill_author(session, work, source.normalized_nickname, target.sec_uid, now)

        await session.execute(
            update(ImportBatch)
            .where(ImportBatch.default_creator_id == source.id)
            .values(default_creator_id=target.id, updated_at=now)
        )
        await session.execute(
            update(ImportItem)
            .where(ImportItem.target_creator_id == source.id)
            .values(
                target_creator_id=target.id, creator_group_key=f"id:{target.id}", updated_at=now
            )
        )
        override = case(
            (
                func.json_valid(ImportItem.creator_override_json) == 1,
                func.json_extract(ImportItem.creator_override_json, "$.creator_id"),
            )
        )
        await session.execute(
            update(ImportItem)
            .where(
                ImportItem.batch_id.in_(
                    select(ImportBatch.id).where(
                        ImportBatch.status == "preview_ready",
                        ImportBatch.target_account_id == source.account_id,
                    )
                ),
                override == source.id,
            )
            .values(creator_override_json=json.dumps({"creator_id": target.id}), updated_at=now)
        )
        await session.execute(
            delete(SyncCursor).where(
                SyncCursor.account_id == source.account_id,
                SyncCursor.scope_key == f"creator:{source.id}",
            )
        )
        source.state, source.sync_enabled = "merged", 0
        source.merged_into_creator_id, source.merged_at = target.id, now
        source.updated_at = target.updated_at = now
        record_change(session, "creator", source.id, "state_changed", now)
        record_change(session, "creator", target.id, "upsert", now)
        return {
            "merged_from_creator_id": source.id,
            "moved_works": moved,
            "deduplicated_works": deduplicated,
            "reactivated_target": restored,
        }
