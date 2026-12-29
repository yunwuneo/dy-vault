"""Like & bookmark metadata management and bidirectional Douyin sync."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Literal
from weakref import WeakValueDictionary

from sqlalchemy import select

from app.api.errors import AppError
from app.collectors.errors import (
    CollectorError,
    ContentUnavailableError,
    RateLimitedError,
    SessionExpiredError,
    VerificationRequiredError,
)
from app.db.models import (
    Account,
    Collection,
    CollectionItem,
    Creator,
    CreatorWork,
    Work,
    WorkInteraction,
    WorkRelation,
    parse_utc,
)
from app.repositories.jobs_repo import account_fields
from app.repositories.works_repo import WorksRepository
from app.services.account_service import AUTH_FAILURES, AccountService
from app.services.event_bus import EventBus
from app.services.runtime_settings import SettingsStore
from app.storage.layout import is_local_work_id
from app.storage.manager import StorageUnavailableError, StorageWriteFrozenError

SyncOutcome = Literal["synced", "local_only", "upstream_unavailable", "sync_failed"]
SyncDirection = Literal["auto", "pull", "push"]


@dataclass(frozen=True)
class InteractionMutationResult:
    work: Work
    account: Account | None
    interaction: WorkInteraction
    interactions: list[dict[str, Any]]
    sync_outcome: SyncOutcome
    video_available: bool | None
    sync_error_code: str | None = None
    message: str | None = None


def interaction_view_dict(
    row: WorkInteraction, account: Account | None = None
) -> dict[str, Any]:
    return {
        "account_id": row.account_id,
        **account_fields(account),
        "liked": bool(row.liked),
        "bookmarked": bool(row.bookmarked),
        "liked_updated_at": row.liked_updated_at,
        "bookmarked_updated_at": row.bookmarked_updated_at,
        "liked_sync_status": row.liked_sync_status,
        "bookmarked_sync_status": row.bookmarked_sync_status,
        "liked_synced_at": row.liked_synced_at,
        "bookmarked_synced_at": row.bookmarked_synced_at,
        "last_sync_error": row.last_sync_error,
        "updated_at": row.updated_at,
    }


def _interaction_event_payload(work: Work, row: WorkInteraction) -> dict[str, Any]:
    return {
        "id": work.id,
        "work_id": work.id,
        "aweme_id": work.aweme_id,
        "account_id": row.account_id,
        "liked": bool(row.liked),
        "bookmarked": bool(row.bookmarked),
        "liked_sync_status": row.liked_sync_status,
        "bookmarked_sync_status": row.bookmarked_sync_status,
        "availability": work.availability,
        "digg_count": work.digg_count,
        "collect_count": work.collect_count,
    }


def _is_cooling_down(account: Account) -> bool:
    if not account.cooldown_until:
        return False
    return parse_utc(account.cooldown_until) > datetime.now(UTC)


class InteractionService:
    def __init__(
        self,
        works: WorksRepository,
        accounts: AccountService,
        settings: SettingsStore,
        bus: EventBus,
    ) -> None:
        self.works = works
        self.accounts = accounts
        self.settings = settings
        self.bus = bus
        self._locks: WeakValueDictionary[tuple[int, int | None], asyncio.Lock] = (
            WeakValueDictionary()
        )

    def _lock(self, work_id: int, account_id: int | None) -> asyncio.Lock:
        return self._locks.setdefault((work_id, account_id), asyncio.Lock())

    async def _resolve_account(
        self, work: Work, requested_account_id: int | None
    ) -> Account | None:
        if requested_account_id is not None:
            account = await self.accounts.get(requested_account_id)
            self.accounts.require_unarchived(account)
            return account
        if is_local_work_id(work.aweme_id):
            return None

        async with self.works.db.read_session() as session:
            all_accounts = list(
                await session.scalars(
                    select(Account)
                    .where(Account.archived_at.is_(None))
                    .order_by(Account.id)
                )
            )
            if not all_accounts:
                return None

            present_ids: set[int] = set()
            any_ids: set[int] = set()

            for account_id, state in (
                await session.execute(
                    select(WorkRelation.account_id, WorkRelation.state).where(
                        WorkRelation.work_id == work.id,
                        WorkRelation.account_id.is_not(None),
                    )
                )
            ).all():
                if account_id is None:
                    continue
                any_ids.add(account_id)
                if state == "present":
                    present_ids.add(account_id)

            for account_id, item_state, col_state in (
                await session.execute(
                    select(Collection.account_id, CollectionItem.state, Collection.state)
                    .join(Collection, Collection.id == CollectionItem.collection_id)
                    .where(CollectionItem.work_id == work.id)
                )
            ).all():
                any_ids.add(account_id)
                if item_state == "present" and col_state == "present":
                    present_ids.add(account_id)

            for account_id, link_state, creator_state in (
                await session.execute(
                    select(Creator.account_id, CreatorWork.state, Creator.state)
                    .join(Creator, Creator.id == CreatorWork.creator_id)
                    .where(CreatorWork.work_id == work.id)
                )
            ).all():
                any_ids.add(account_id)
                if link_state == "present" and creator_state == "active":
                    present_ids.add(account_id)

            for account_id, liked, bookmarked in (
                await session.execute(
                    select(
                        WorkInteraction.account_id,
                        WorkInteraction.liked,
                        WorkInteraction.bookmarked,
                    ).where(
                        WorkInteraction.work_id == work.id,
                        WorkInteraction.account_id.is_not(None),
                    )
                )
            ).all():
                if account_id is None:
                    continue
                any_ids.add(account_id)
                if liked or bookmarked:
                    present_ids.add(account_id)

        for predicate in (
            lambda acc: acc.auth_status == "active" and acc.id in present_ids,
            lambda acc: acc.auth_status == "active" and acc.id in any_ids,
            lambda acc: acc.auth_status == "active",
            lambda acc: acc.id in present_ids,
            lambda acc: acc.id in any_ids,
        ):
            match = next((acc for acc in all_accounts if predicate(acc)), None)
            if match is not None:
                return match
        return all_accounts[0] if len(all_accounts) == 1 else None

    async def _list_interactions(self, work_id: int) -> list[dict[str, Any]]:
        async with self.works.db.read_session() as session:
            rows = (
                await session.execute(
                    select(WorkInteraction, Account)
                    .outerjoin(Account, Account.id == WorkInteraction.account_id)
                    .where(WorkInteraction.work_id == work_id)
                    .order_by(WorkInteraction.account_id.is_(None), WorkInteraction.account_id)
                )
            ).all()
        return [interaction_view_dict(row, account) for row, account in rows]

    async def _read_current(
        self, account_id: int | None, work_id: int
    ) -> tuple[bool, bool, WorkInteraction | None]:
        async with self.works.db.read_session() as session:
            owner = (
                WorkInteraction.account_id.is_(None)
                if account_id is None
                else WorkInteraction.account_id == account_id
            )
            row = await session.scalar(
                select(WorkInteraction).where(owner, WorkInteraction.work_id == work_id)
            )
            if row is not None:
                return bool(row.liked), bool(row.bookmarked), row
            if account_id is None:
                return False, False, None
            rels = set(
                await session.scalars(
                    select(WorkRelation.source_type).where(
                        WorkRelation.account_id == account_id,
                        WorkRelation.work_id == work_id,
                        WorkRelation.source_type.in_(("like", "bookmark")),
                        WorkRelation.state == "present",
                    )
                )
            )
            return ("like" in rels), ("bookmark" in rels), None

    async def _persist_refreshed_work(self, detail) -> Work | None:
        if not self.works.storage.is_writable:
            return None
        config = self.settings.current
        fields = detail.as_upsert_kwargs(config.download_video_audio_track)
        if not config.download_author_avatar:
            fields["assets"] = [
                asset for asset in fields["assets"] if asset.role != "author_avatar"
            ]
        try:
            return await self.works.upsert_work(**fields)
        except (StorageUnavailableError, StorageWriteFrozenError, OSError):
            return None

    async def _mark_unavailable_work(self, work: Work, error: ContentUnavailableError) -> Work:
        if self.works.storage.is_writable:
            try:
                return await self.works.upsert_work(
                    work.aweme_id,
                    error.raw_payload or {"aweme_id": work.aweme_id},
                    availability=error.availability,
                    upstream_reason=error.upstream_reason,
                )
            except (StorageUnavailableError, StorageWriteFrozenError, OSError):
                pass
        async with self.works.db.write_transaction() as session:
            current = await session.get(Work, work.id)
            if current is not None:
                from app.db.models import utc_now

                now = utc_now()
                current.availability = error.availability
                current.disappeared_at = current.disappeared_at or now
                current.upstream_reason = error.upstream_reason
                current.updated_at = now
                return current
        return work

    async def set_interaction(
        self,
        work_id: int,
        *,
        account_id: int | None = None,
        liked: bool | None = None,
        bookmarked: bool | None = None,
    ) -> InteractionMutationResult:
        if liked is None and bookmarked is None:
            raise AppError(
                422,
                "VALIDATION_ERROR",
                "Specify at least one of liked or bookmarked",
            )
        work = await self.works.get_work(work_id)
        if work is None:
            raise AppError(404, "NOT_FOUND", "Work not found")

        target_account = await self._resolve_account(work, account_id)
        target_account_id = target_account.id if target_account is not None else None

        async with self._lock(work_id, target_account_id):
            work = await self.works.get_work(work_id)
            if work is None:
                raise AppError(404, "NOT_FOUND", "Work not found")
            if target_account_id is not None:
                target_account = await self.accounts.get(target_account_id)
                self.accounts.require_unarchived(target_account)

            previous_liked, previous_bookmarked, _ = await self._read_current(
                target_account_id, work_id
            )

            # Local works (local_*) or accounts without active upstream credentials stay local.
            if (
                is_local_work_id(work.aweme_id)
                or target_account is None
                or not self.settings.current.interaction_upstream_sync_enabled
            ):
                row = await self.works.set_local_interaction(
                    target_account_id,
                    work_id,
                    liked=liked,
                    bookmarked=bookmarked,
                    liked_sync_status="local_only" if liked is not None else None,
                    bookmarked_sync_status="local_only" if bookmarked is not None else None,
                    clear_last_sync_error=True,
                )
                return await self._finish(
                    work,
                    target_account,
                    row,
                    sync_outcome="local_only",
                    video_available=None,
                    message=(
                        "Saved locally"
                        if is_local_work_id(work.aweme_id) or target_account is None
                        else "Saved locally (Douyin upstream interaction sync is disabled)"
                    ),
                )

            if target_account.auth_status != "active" or _is_cooling_down(target_account):
                if target_account.auth_status in {"unconfigured", "paused_manual"}:
                    code = AUTH_FAILURES[target_account.auth_status][0]
                    row = await self.works.set_local_interaction(
                        target_account.id,
                        work_id,
                        liked=liked,
                        bookmarked=bookmarked,
                        liked_sync_status="local_only" if liked is not None else None,
                        bookmarked_sync_status="local_only" if bookmarked is not None else None,
                        clear_last_sync_error=True,
                    )
                    return await self._finish(
                        work,
                        target_account,
                        row,
                        sync_outcome="local_only",
                        video_available=None,
                        sync_error_code=code,
                        message="Saved locally because the Douyin account is not active",
                    )

                code = (
                    "UPSTREAM_RATE_LIMITED"
                    if _is_cooling_down(target_account)
                    else AUTH_FAILURES[target_account.auth_status][0]
                )
                row = await self.works.set_local_interaction(
                    target_account.id,
                    work_id,
                    liked=liked,
                    bookmarked=bookmarked,
                    liked_sync_status="sync_failed" if liked is not None else None,
                    bookmarked_sync_status="sync_failed" if bookmarked is not None else None,
                    last_sync_error=code,
                )
                return await self._finish(
                    work,
                    target_account,
                    row,
                    sync_outcome="sync_failed",
                    video_available=None,
                    sync_error_code=code,
                    message="Saved locally; Douyin sync failed because the account needs attention",
                )

            # Persist local change immediately before making any upstream network calls.
            await self.works.set_local_interaction(
                target_account.id,
                work_id,
                liked=liked,
                bookmarked=bookmarked,
                liked_sync_status="pending_sync" if liked is not None else None,
                bookmarked_sync_status="pending_sync" if bookmarked is not None else None,
                clear_last_sync_error=True,
            )

            return await self._execute_upstream_sync(
                work,
                target_account,
                liked=liked,
                bookmarked=bookmarked,
                previous_liked=previous_liked,
                previous_bookmarked=previous_bookmarked,
            )

    async def sync_interaction(
        self,
        work_id: int,
        *,
        account_id: int | None = None,
        direction: SyncDirection = "auto",
    ) -> InteractionMutationResult:
        work = await self.works.get_work(work_id)
        if work is None:
            raise AppError(404, "NOT_FOUND", "Work not found")

        target_account = await self._resolve_account(work, account_id)
        target_account_id = target_account.id if target_account is not None else None

        async with self._lock(work_id, target_account_id):
            work = await self.works.get_work(work_id)
            if work is None:
                raise AppError(404, "NOT_FOUND", "Work not found")
            if is_local_work_id(work.aweme_id) or target_account is None:
                liked, bookmarked, existing = await self._read_current(target_account_id, work_id)
                row = existing or await self.works.set_local_interaction(
                    target_account_id,
                    work_id,
                    liked=liked,
                    bookmarked=bookmarked,
                    liked_sync_status="local_only",
                    bookmarked_sync_status="local_only",
                    clear_last_sync_error=True,
                )
                return await self._finish(
                    work,
                    target_account,
                    row,
                    sync_outcome="local_only",
                    video_available=None,
                    message="Local works are stored only in ReDou",
                )

            target_account = await self.accounts.get(target_account.id)
            self.accounts.require_sync_ready(target_account)
            upstream_write_enabled = self.settings.current.interaction_upstream_sync_enabled
            if direction == "push" and not upstream_write_enabled:
                raise AppError(
                    409,
                    "INTERACTION_UPSTREAM_SYNC_DISABLED",
                    "Syncing likes and bookmarks back to Douyin is disabled in settings",
                )
            current_liked, current_bookmarked, existing = await self._read_current(
                target_account.id, work_id
            )

            push_liked: bool | None = None
            push_bookmarked: bool | None = None
            if direction == "push":
                push_liked = current_liked
                push_bookmarked = current_bookmarked
            elif direction == "auto" and upstream_write_enabled and existing is not None:
                if existing.liked_sync_status in {"sync_failed", "pending_sync"}:
                    push_liked = current_liked
                if existing.bookmarked_sync_status in {"sync_failed", "pending_sync"}:
                    push_bookmarked = current_bookmarked

            return await self._execute_upstream_sync(
                work,
                target_account,
                liked=push_liked,
                bookmarked=push_bookmarked,
                previous_liked=current_liked,
                previous_bookmarked=current_bookmarked,
                pull_unrequested=True,
            )

    async def _execute_upstream_sync(
        self,
        work: Work,
        account: Account,
        *,
        liked: bool | None,
        bookmarked: bool | None,
        previous_liked: bool,
        previous_bookmarked: bool,
        pull_unrequested: bool = False,
    ) -> InteractionMutationResult:
        liked_changed = liked is not None
        bookmarked_changed = bookmarked is not None
        try:
            credentials = await self.accounts.credentials(account)
        except AppError as error:
            updated_work, row = await self.works.finish_interaction_sync(
                account.id,
                work.id,
                liked_changed=liked_changed,
                bookmarked_changed=bookmarked_changed,
                sync_status="sync_failed",
                last_sync_error=error.code,
            )
            return await self._finish(
                updated_work,
                account,
                row,
                sync_outcome="sync_failed",
                video_available=None,
                sync_error_code=error.code,
                message=error.message,
            )

        adapter = self.accounts.adapter(account)
        try:
            detail = await adapter.fetch_work_detail(credentials, work.aweme_id)
            if detail.aweme_id != work.aweme_id:
                raise CollectorError("Douyin returned a different work", code="UNEXPECTED_WORK_ID")
            if detail.availability != "active" or detail.is_ignored:
                if not detail.is_ignored:
                    await self._persist_refreshed_work(detail)
                updated_work, row = await self.works.finish_interaction_sync(
                    account.id,
                    work.id,
                    liked_changed=liked_changed or pull_unrequested,
                    bookmarked_changed=bookmarked_changed or pull_unrequested,
                    liked_value=liked if liked is not None else previous_liked,
                    bookmarked_value=bookmarked if bookmarked is not None else previous_bookmarked,
                    sync_status="upstream_unavailable",
                )
                return await self._finish(
                    updated_work,
                    account,
                    row,
                    sync_outcome="upstream_unavailable",
                    video_available=False,
                    message="Original video is unavailable on Douyin; kept local state",
                )

            refreshed = await self._persist_refreshed_work(detail)
            if refreshed is not None:
                work = refreshed

            digg_delta = 0
            collect_delta = 0
            if liked is not None:
                if detail.user_digged is None or detail.user_digged != liked:
                    await adapter.set_work_like(credentials, work.aweme_id, liked=liked)
                    if detail.user_digged is not None or previous_liked != liked:
                        digg_delta = 1 if liked else -1

            if bookmarked is not None:
                if detail.user_collected is None or detail.user_collected != bookmarked:
                    aweme_type = (
                        detail.aweme_type
                        if detail.aweme_type is not None
                        else (68 if work.work_type in {"image_album", "live_album"} else 0)
                    )
                    await adapter.set_work_bookmark(
                        credentials,
                        work.aweme_id,
                        bookmarked=bookmarked,
                        aweme_type=aweme_type,
                    )
                    if detail.user_collected is not None or previous_bookmarked != bookmarked:
                        collect_delta = 1 if bookmarked else -1

            final_liked = liked if liked is not None else detail.user_digged
            final_bookmarked = bookmarked if bookmarked is not None else detail.user_collected

            updated_work, row = await self.works.finish_interaction_sync(
                account.id,
                work.id,
                liked_changed=liked_changed or (pull_unrequested and final_liked is not None),
                bookmarked_changed=bookmarked_changed
                or (pull_unrequested and final_bookmarked is not None),
                liked_value=final_liked,
                bookmarked_value=final_bookmarked,
                sync_status="synced",
                digg_delta=digg_delta,
                collect_delta=collect_delta,
                other_observed_liked=None if liked_changed else detail.user_digged,
                other_observed_bookmarked=None if bookmarked_changed else detail.user_collected,
            )
            return await self._finish(
                updated_work,
                account,
                row,
                sync_outcome="synced",
                video_available=True,
                message="Synced with Douyin",
            )
        except ContentUnavailableError as error:
            updated = await self._mark_unavailable_work(work, error)
            updated_work, row = await self.works.finish_interaction_sync(
                account.id,
                updated.id,
                liked_changed=liked_changed or pull_unrequested,
                bookmarked_changed=bookmarked_changed or pull_unrequested,
                liked_value=liked if liked is not None else previous_liked,
                bookmarked_value=bookmarked if bookmarked is not None else previous_bookmarked,
                sync_status="upstream_unavailable",
            )
            return await self._finish(
                updated_work,
                account,
                row,
                sync_outcome="upstream_unavailable",
                video_available=False,
                message="Original video is unavailable on Douyin; kept local state",
            )
        except (SessionExpiredError, VerificationRequiredError) as error:
            status = (
                "verification_required"
                if isinstance(error, VerificationRequiredError)
                else "session_expired"
            )
            code, reason = AUTH_FAILURES[status]
            await self.accounts.trip(
                account.id,
                None,
                expected_credentials_updated_at=account.credentials_updated_at,
                status=status,
            )
            updated_work, row = await self.works.finish_interaction_sync(
                account.id,
                work.id,
                liked_changed=liked_changed,
                bookmarked_changed=bookmarked_changed,
                sync_status="sync_failed",
                last_sync_error=code,
            )
            return await self._finish(
                updated_work,
                account,
                row,
                sync_outcome="sync_failed",
                video_available=None,
                sync_error_code=code,
                message=reason,
            )
        except RateLimitedError as error:
            cooldown = max(300.0, error.retry_after_seconds or 0.0)
            await self.accounts.apply_rate_limit(
                account.id,
                account.credentials_updated_at,
                datetime.now(UTC) + timedelta(seconds=cooldown),
            )
            updated_work, row = await self.works.finish_interaction_sync(
                account.id,
                work.id,
                liked_changed=liked_changed,
                bookmarked_changed=bookmarked_changed,
                sync_status="sync_failed",
                last_sync_error="UPSTREAM_RATE_LIMITED",
            )
            return await self._finish(
                updated_work,
                account,
                row,
                sync_outcome="sync_failed",
                video_available=None,
                sync_error_code="UPSTREAM_RATE_LIMITED",
                message="Douyin request rate limited",
            )
        except CollectorError as error:
            code = error.code or "UPSTREAM_ERROR"
            updated_work, row = await self.works.finish_interaction_sync(
                account.id,
                work.id,
                liked_changed=liked_changed,
                bookmarked_changed=bookmarked_changed,
                sync_status="sync_failed",
                last_sync_error=code,
            )
            return await self._finish(
                updated_work,
                account,
                row,
                sync_outcome="sync_failed",
                video_available=None,
                sync_error_code=code,
                message="Could not sync interaction with Douyin",
            )

    async def _finish(
        self,
        work: Work,
        account: Account | None,
        row: WorkInteraction,
        *,
        sync_outcome: SyncOutcome,
        video_available: bool | None,
        sync_error_code: str | None = None,
        message: str | None = None,
    ) -> InteractionMutationResult:
        self.bus.publish("work.interaction_updated", _interaction_event_payload(work, row))
        interactions = await self._list_interactions(work.id)
        return InteractionMutationResult(
            work=work,
            account=account,
            interaction=row,
            interactions=interactions,
            sync_outcome=sync_outcome,
            video_available=video_available,
            sync_error_code=sync_error_code,
            message=message,
        )
