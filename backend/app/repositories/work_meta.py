"""Build a self-contained offline snapshot from the committed archive rows."""

import json
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import (
    Account,
    Collection,
    CollectionItem,
    Creator,
    CreatorWork,
    MediaAsset,
    Work,
    WorkInteraction,
    WorkRelation,
    utc_now,
)
from app.storage.atomic import run_file_io
from app.storage.exporter import export_work_meta_json
from app.storage.layout import LibraryLayout

_STATS = ("digg", "comment", "collect", "share")


def statistics(work: Work) -> dict[str, int | None]:
    return {name: getattr(work, f"{name}_count") for name in _STATS}


async def export_committed_work(
    session: AsyncSession,
    layout: LibraryLayout,
    work: Work,
) -> None:
    direct = (
        await session.execute(
            select(WorkRelation, Account)
            .outerjoin(Account, Account.id == WorkRelation.account_id)
            .where(WorkRelation.work_id == work.id)
            .order_by(WorkRelation.id)
        )
    ).all()
    grouped = (
        await session.execute(
            select(CollectionItem, Account, Collection)
            .join(Collection, Collection.id == CollectionItem.collection_id)
            .join(Account, Account.id == Collection.account_id)
            .where(CollectionItem.work_id == work.id)
            .order_by(CollectionItem.id)
        )
    ).all()
    creators = (
        await session.execute(
            select(CreatorWork, Account, Creator)
            .join(Creator, Creator.id == CreatorWork.creator_id)
            .join(Account, Account.id == Creator.account_id)
            .where(CreatorWork.work_id == work.id)
            .order_by(CreatorWork.id)
        )
    ).all()
    assets = (
        await session.scalars(
            select(MediaAsset)
            .where(MediaAsset.work_id == work.id)
            .order_by(MediaAsset.role, MediaAsset.sort_order)
        )
    ).all()
    interaction_rows = (
        await session.execute(
            select(WorkInteraction, Account)
            .outerjoin(Account, Account.id == WorkInteraction.account_id)
            .where(WorkInteraction.work_id == work.id)
            .order_by(WorkInteraction.id)
        )
    ).all()
    relations = []
    for row in (*direct, *grouped, *creators):
        relation, account = row[:2]
        data = {
            "account": {
                "platform": account.platform,
                "sec_uid": account.sec_uid,
                "label": account.label,
            } if account is not None else None,
            "state": relation.state,
            "sort_position": relation.sort_position,
            "source_input_url": None,
            "first_seen_at": relation.first_seen_at,
            "last_seen_at": relation.last_seen_at,
            "removed_at": relation.removed_at,
        }
        if isinstance(relation, WorkRelation):
            data.update(
                source_type=relation.source_type, source_input_url=relation.source_input_url
            )
        elif isinstance(relation, CreatorWork):
            creator = row[2]
            data["creator"] = {
                "sec_uid": creator.sec_uid,
                "nickname": creator.nickname,
                "creator_state": creator.state,
                "has_remote_source": relation.has_remote_source,
                "has_local_source": relation.has_local_source,
            }
        else:
            collection = row[2]
            data["collection"] = {
                "remote_id": collection.remote_id,
                "name": collection.name,
                "collection_state": collection.state,
            }
        relations.append(data)

    asset_fields = (
        "role",
        "sort_order",
        "status",
        "mime_type",
        "sha256",
        "file_size_bytes",
        "width",
        "height",
        "duration_ms",
        "video_codec",
        "audio_codec",
        "bitrate",
        "fps",
        "gear_name",
        "is_h265",
    )
    work_path = Path(work.storage_rel_dir)
    entries = [
        {
            "filename": Path(asset.rel_path).relative_to(work_path).as_posix()
            if asset.rel_path
            else None,
            **{name: getattr(asset, name) for name in asset_fields},
        }
        for asset in assets
    ]
    payload = {
        "schema_version": 1,
        **{
            key: getattr(work, key)
            for key in (
                "platform",
                "aweme_id",
                "work_type",
                "availability",
                "archive_status",
                "is_stub",
                "upstream_reason",
                "share_url",
                "desc_text",
                "published_at",
                "published_at_unix",
                "ip_label",
            )
        },
        "hashtags": json.loads(work.hashtags_json),
        "author": {
            name: getattr(work, f"author_{name}")
            for name in (
                "sec_uid",
                "uid",
                "unique_id",
                "nickname",
                "signature",
            )
        },
        "music": {name: getattr(work, f"music_{name}") for name in ("id", "title", "author")},
        "statistics": statistics(work),
        "interactions": [
            {
                "account": (
                    {
                        "platform": account.platform,
                        "sec_uid": account.sec_uid,
                        "label": account.label,
                    }
                    if account is not None
                    else None
                ),
                "liked": bool(interaction.liked),
                "bookmarked": bool(interaction.bookmarked),
                "liked_sync_status": interaction.liked_sync_status,
                "bookmarked_sync_status": interaction.bookmarked_sync_status,
                "liked_updated_at": interaction.liked_updated_at,
                "bookmarked_updated_at": interaction.bookmarked_updated_at,
                "liked_synced_at": interaction.liked_synced_at,
                "bookmarked_synced_at": interaction.bookmarked_synced_at,
                "updated_at": interaction.updated_at,
            }
            for interaction, account in interaction_rows
        ],
        "relations": relations,
        "assets": entries,
        "timestamps": {
            **{
                key: getattr(work, key)
                for key in (
                    "first_seen_at",
                    "last_seen_at",
                    "archived_at",
                    "disappeared_at",
                )
            },
            "exported_at": utc_now(),
        },
    }
    directory = layout.work_dir(work.storage_rel_dir, aweme_id=work.aweme_id)
    await run_file_io(export_work_meta_json, directory, payload)
