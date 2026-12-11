"""Creator identity, archive aggregates and shared query predicates."""

import json

from sqlalchemy import String, and_, case, cast, func, literal, or_, select

from app.collectors.base import CollectedCreatorProfile
from app.collectors.identifiers import clean_creator_display_name, normalize_creator_nickname
from app.db.models import (
    Account,
    Creator,
    CreatorWork,
    MediaAsset,
    SyncCursor,
    SyncJob,
    Work,
    WorkRelation,
)
from app.security.redaction import redact_mapping, redact_text

CREATOR_SCOPES = ("creators", "single_creator")
ACTIVE_CREATOR_JOB_SCOPES = ("all", *CREATOR_SCOPES)
ACTIVE_CREATOR_IMPORT_STATUSES = ("scanning", "queued", "running")
COUNT_FIELDS = (
    "total_works",
    "archived_works",
    "remote_works",
    "local_works",
    "unavailable_works",
)


def creator_links_visible():
    return or_(
        CreatorWork.has_local_source == 1,
        and_(CreatorWork.state == "present", Creator.state == "active"),
    )


def enabled_creators(account_id: int):
    return select(Creator).where(
        Creator.account_id == account_id,
        Creator.state == "active",
        Creator.sync_enabled == 1,
        Creator.sec_uid.is_not(None),
    )


def creator_job_join():
    return and_(
        SyncJob.scope == "single_creator",
        SyncJob.account_id == Creator.account_id,
        SyncJob.target_ref == cast(Creator.id, String),
    )


def apply_creator_profile(
    creator: Creator,
    profile: CollectedCreatorProfile,
    now: str,
    *,
    authoritative: bool,
    keep_nickname: bool = False,
) -> None:
    nickname = clean_creator_display_name(profile.nickname)
    if not keep_nickname and (nickname or not creator.nickname):
        creator.nickname = nickname or profile.sec_uid[:16]
        creator.normalized_nickname = normalize_creator_nickname(creator.nickname)
    if authoritative:
        creator.uid = profile.uid
        creator.unique_id = profile.unique_id
        creator.signature = redact_text(profile.signature) if profile.signature else None
        creator.reported_aweme_count = profile.aweme_count
        creator.follower_count = profile.follower_count
        creator.is_private = int(profile.is_private)
        creator.upstream_status = (
            "banned" if profile.is_banned else "private" if profile.is_private else "normal"
        )
        creator.raw_meta_json = json.dumps(redact_mapping(profile.raw_meta), ensure_ascii=False)
        creator.profile_synced_at = now
    else:
        if profile.unique_id is not None:
            creator.unique_id = profile.unique_id
        if profile.signature is not None:
            creator.signature = redact_text(profile.signature)
    creator.updated_at = now


def _assets_for(creators, role):
    order = func.row_number().over(
        partition_by=CreatorWork.creator_id,
        order_by=(Work.published_at.desc().nulls_last(), Work.id.desc(), MediaAsset.id.desc()),
    )
    return (
        select(CreatorWork.creator_id, MediaAsset.id.label("asset_id"), order.label("position"))
        .join(Work, Work.id == CreatorWork.work_id)
        .join(MediaAsset, MediaAsset.work_id == Work.id)
        .where(
            CreatorWork.creator_id.in_(creators),
            MediaAsset.status == "ready",
            MediaAsset.role == role,
        )
    ).subquery()


def _aggregate(creators):
    # A hybrid link's last_seen_at can advance during USER_POST. Prefer the
    # accountless import observation for that link when the archive has one.
    imported_at = case(
        (CreatorWork.has_remote_source == 0, CreatorWork.last_seen_at),
        else_=func.coalesce(WorkRelation.last_seen_at, CreatorWork.last_seen_at),
    )
    return (
        select(
            CreatorWork.creator_id,
            func.count().label("total_works"),
            func.count().filter(Work.archive_status == "archived").label("archived_works"),
            func.sum(CreatorWork.has_remote_source).label("remote_works"),
            func.sum(CreatorWork.has_local_source).label("local_works"),
            func.count().filter(Work.availability != "active").label("unavailable_works"),
            func.max(imported_at).filter(CreatorWork.has_local_source == 1).label("last_import_at"),
        )
        .join(Work, Work.id == CreatorWork.work_id)
        .outerjoin(WorkRelation, and_(
            WorkRelation.work_id == CreatorWork.work_id,
            WorkRelation.source_type == "local_import",
            WorkRelation.account_id.is_(None),
        ))
        .where(CreatorWork.creator_id.in_(creators))
        .group_by(CreatorWork.creator_id)
        .subquery()
    )


def _view_statement(candidates, sort):
    totals = _aggregate(candidates)
    avatar = _assets_for(candidates, "author_avatar")
    covers = _assets_for(candidates, "cover_thumb")
    cursor_join = and_(
        SyncCursor.account_id == Creator.account_id,
        SyncCursor.scope_key == literal("creator:") + cast(Creator.id, String),
    )
    cover_rows = (
        select(covers.c.asset_id)
        .where(covers.c.creator_id == Creator.id, covers.c.position <= 4)
        .order_by(covers.c.position)
        .correlate(Creator)
        .subquery()
    )
    # The nested ORDER BY determines the preview order before aggregation.
    cover_ids = select(func.group_concat(cover_rows.c.asset_id)).scalar_subquery()
    query = (
        select(
            Creator,
            Account,
            SyncCursor,
            *(totals.c[name] for name in COUNT_FIELDS),
            totals.c.last_import_at,
            avatar.c.asset_id,
            cover_ids.label("cover_ids"),
        )
        .select_from(Creator)
        .join(Account, Account.id == Creator.account_id)
        .outerjoin(SyncCursor, cursor_join)
        .outerjoin(totals, totals.c.creator_id == Creator.id)
        .outerjoin(avatar, and_(avatar.c.creator_id == Creator.id, avatar.c.position == 1))
        .where(Creator.id.in_(candidates))
    )
    last_sync = func.max(
        func.coalesce(SyncCursor.last_incremental_at, ""),
        func.coalesce(SyncCursor.last_deep_sync_at, ""),
    )
    order = {
        "works_desc": func.coalesce(totals.c.total_works, 0).desc(),
        "created_desc": Creator.created_at.desc(),
        "name_asc": Creator.normalized_nickname.asc(),
        "last_sync_desc": last_sync.desc(),
    }
    return query.order_by(order[sort], Creator.id.desc())


def _view(row) -> dict:
    creator, account, cursor, *values = row
    *counts, last_import, avatar_id, covers = values
    return {
        **{
            col.name: getattr(creator, col.name)
            for col in Creator.__table__.columns
            if col.name not in {"raw_meta_json", "normalized_nickname"}
        },
        "kind": "local" if creator.sec_uid is None else "online",
        "account_label": account.label,
        "account_nickname": account.nickname,
        "account_archived_at": account.archived_at,
        **{name: value or 0 for name, value in zip(COUNT_FIELDS, counts, strict=True)},
        "avatar_url": f"/api/v1/media/{avatar_id}" if avatar_id else None,
        "cover_thumb_urls": [f"/api/v1/media/{asset_id}" for asset_id in covers.split(",")]
        if covers
        else [],
        "last_incremental_at": cursor.last_incremental_at if cursor else None,
        "last_deep_sync_at": cursor.last_deep_sync_at if cursor else None,
        "backfill_completed": bool(cursor and cursor.backfill_completed),
        "last_import_at": last_import,
    }


class CreatorsRepository:
    def __init__(self, db):
        self.db = db

    async def list(
        self,
        *,
        account_id,
        q,
        kind,
        sync_enabled,
        include_unsubscribed,
        sort,
        page,
        page_size,
    ):
        query = select(Creator.id).where(Creator.state != "merged")
        if not include_unsubscribed:
            query = query.where(Creator.state == "active")
        if account_id is not None:
            query = query.where(Creator.account_id == account_id)
        if q and (normalized := normalize_creator_nickname(q)):
            query = query.where(
                or_(
                    Creator.normalized_nickname.contains(normalized, autoescape=True),
                    Creator.unique_id.contains(q.strip(), autoescape=True),
                    Creator.sec_uid.contains(q.strip(), autoescape=True),
                )
            )
        if kind == "local":
            query = query.where(Creator.sec_uid.is_(None))
        elif kind in {"online", "remote"}:
            query = query.where(Creator.sec_uid.is_not(None))
        if sync_enabled is not None:
            query = query.where(Creator.sync_enabled == int(sync_enabled))
        async with self.db.read_session() as session:
            total = await session.scalar(select(func.count()).select_from(query.subquery()))
            statement = _view_statement(query, sort).limit(page_size).offset((page - 1) * page_size)
            rows = (await session.execute(statement)).all()
        return {
            "items": [_view(row) for row in rows],
            "total": total,
            "page": page,
            "page_size": page_size,
        }

    async def views(self, ids):
        if not ids:
            return {}
        query = select(Creator.id).where(Creator.id.in_(ids))
        async with self.db.read_session() as session:
            rows = (await session.execute(_view_statement(query, "created_desc"))).all()
        return {row[0].id: _view(row) for row in rows}
