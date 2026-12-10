from fastapi import APIRouter, Request
from sqlalchemy import case, func, select

from app.api.v1.common import IdPath, Protected, not_found
from app.api.v1.schemas import CollectionView, RecordId, media_url
from app.db.models import Account, Collection, CollectionItem, MediaAsset, SyncCursor, Work
from app.repositories.jobs_repo import account_fields

router = APIRouter(prefix="/collections", tags=["collections"], dependencies=Protected)


async def _views(
    request: Request, collection_id: int | None = None, *, account_id: int | None = None,
) -> list[CollectionView]:
    db = request.app.state.db_manager
    async with db.read_session() as session:
        statement = (
            select(Collection, SyncCursor, Account)
            .join(Account, Account.id == Collection.account_id)
            .outerjoin(
                SyncCursor,
                (
                    (SyncCursor.account_id == Collection.account_id)
                    & (SyncCursor.scope_key == "collection:" + Collection.remote_id)
                ),
            )
            .order_by(Collection.name, Collection.id)
        )
        if collection_id is not None:
            statement = statement.where(Collection.id == collection_id)
        if account_id is not None:
            statement = statement.where(Collection.account_id == account_id)
        result = []
        for collection, cursor, account in (await session.execute(statement)).all():
            view = CollectionView.model_validate(collection).model_copy(
                update=account_fields(account, empty_label=True)
            )
            if cursor is not None:
                times = [cursor.last_deep_sync_at, cursor.last_incremental_at]
                view.last_sync_at = max((time for time in times if time), default=None)
            counts = (
                await session.execute(
                    select(
                        func.sum(case((Work.archive_status == "archived", 1), else_=0)),
                        func.sum(case((Work.availability != "active", 1), else_=0)),
                    )
                    .select_from(CollectionItem)
                    .join(Work)
                    .where(
                        CollectionItem.collection_id == collection.id,
                    )
                )
            ).one()
            view.archived_works = counts[0] or 0
            view.unavailable_works = counts[1] or 0
            covers = await session.scalars(
                select(MediaAsset.id)
                .join(
                    CollectionItem,
                    CollectionItem.work_id == MediaAsset.work_id,
                )
                .where(
                    CollectionItem.collection_id == collection.id,
                    MediaAsset.role == "cover_thumb",
                    MediaAsset.status == "ready",
                )
                .order_by(
                    (CollectionItem.state == "present").desc(),
                    CollectionItem.first_seen_at.desc(),
                    CollectionItem.id.desc(),
                )
                .limit(4)
            )
            view.cover_thumb_urls = [media_url(asset_id) for asset_id in covers]
            result.append(view)
        return result


@router.get("")
async def list_collections(request: Request, account_id: RecordId | None = None) -> list[CollectionView]:
    return await _views(request, account_id=account_id)


@router.get("/{collection_id}")
async def collection_detail(request: Request, collection_id: IdPath) -> CollectionView:
    results = await _views(request, collection_id)
    if not results:
        raise not_found("Collection not found")
    return results[0]
