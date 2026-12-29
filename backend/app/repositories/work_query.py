"""Works list filters and stable SQLite keyset pagination."""

import base64
import json
import re
from bisect import bisect_right
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import Select, and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.fts import build_search_filter
from app.db.models import (
    ARCHIVE_STATUSES,
    AVAILABILITIES,
    SOURCE_TYPES,
    WORK_TYPES,
    Account,
    Collection,
    CollectionItem,
    Creator,
    CreatorWork,
    Work,
    WorkInteraction,
    WorkRelation,
    format_utc,
    parse_utc,
)
from app.repositories.creators_repo import creator_links_visible
from app.repositories.random_feed import (
    RANDOM_RANK_MAX,
    RANDOM_SEED_MAX,
    RandomCandidate,
    generate_random_seed,
    rank_random_candidates,
    validate_random_seed,
)

_SORTS = {
    "first_seen_desc": Work.first_seen_at,
    "published_desc": Work.published_at,
    "published_asc": Work.published_at,
    "disappeared_desc": Work.disappeared_at,
    "size_desc": Work.total_size_bytes,
}
_CURSOR_CHARS = re.compile(r"[A-Za-z0-9_-]+={0,2}")


@dataclass(frozen=True)
class WorksPage:
    items: list[Work]
    total: int
    page: int | None
    page_size: int
    next_cursor: str | None


def _cursor_token(
    sort: str, value: str | int | None, work_id: int, *, seed: int | None = None
) -> str:
    payload: dict[str, str | int | None] = {"v": 1, "sort": sort, "val": value, "id": work_id}
    if sort == "random":
        payload["seed"] = seed
    data = json.dumps(payload, separators=(",", ":"))
    return base64.urlsafe_b64encode(data.encode()).decode().rstrip("=")


def _read_cursor(cursor: str, sort: str) -> tuple[str | int | None, int, int | None]:
    try:
        if len(cursor) > 512 or not _CURSOR_CHARS.fullmatch(cursor):
            raise ValueError
        data = json.loads(
            base64.b64decode(cursor + "=" * (-len(cursor) % 4), altchars=b"-_", validate=True)
        )
        if not isinstance(data, dict) or type(data.get("v")) is not int or data["v"] != 1:
            raise ValueError
        if data.get("sort") != sort:
            raise ValueError
        if sort == "random":
            if set(data) != {"v", "sort", "seed", "val", "id"}:
                raise ValueError
            seed, value, work_id = data["seed"], data["val"], data["id"]
            if type(seed) is not int or not 1 <= seed <= RANDOM_SEED_MAX:
                raise ValueError
            if type(value) is not int or not 0 <= value < RANDOM_RANK_MAX:
                raise ValueError
            if type(work_id) is not int or not 0 < work_id < 2**63:
                raise ValueError
            return value, work_id, seed
        if set(data) != {"v", "sort", "val", "id"}:
            raise ValueError
        value, work_id = data["val"], data["id"]
        if type(work_id) is not int or not 0 < work_id < 2**63:
            raise ValueError
        if value is None:
            if sort in {"first_seen_desc", "size_desc"}:
                raise ValueError
        elif sort in {"size_desc", "source_order"}:
            if type(value) is not int or not -(2**63) <= value < 2**63:
                raise ValueError
        elif not isinstance(value, str) or format_utc(parse_utc(value)) != value:
            raise ValueError
    except (ValueError, OverflowError, RecursionError):
        raise ValueError("Invalid cursor for the selected sort") from None
    return value, work_id, None


def _correlated_sources(
    account_id: int | None,
    source: str,
    collection_id: int | None,
    include_removed: bool,
    creator_id: int | None = None,
) -> tuple[Select, Select, Select, Select]:
    relations = select(WorkRelation.sort_position).where(WorkRelation.work_id == Work.id)
    memberships = (
        select(CollectionItem.sort_position)
        .join(Collection, Collection.id == CollectionItem.collection_id)
        .where(CollectionItem.work_id == Work.id)
    )
    creator_links = (
        select(CreatorWork.sort_position).join(Creator, Creator.id == CreatorWork.creator_id)
        .where(CreatorWork.work_id == Work.id)
    )
    interactions = select(WorkInteraction.id).where(WorkInteraction.work_id == Work.id)
    if creator_id is not None:
        creator_links = creator_links.where(CreatorWork.creator_id == creator_id)
    if account_id is not None:
        creator_links = creator_links.where(Creator.account_id == account_id)
        relations = relations.where(WorkRelation.account_id == account_id)
        memberships = memberships.where(Collection.account_id == account_id)
        interactions = interactions.where(WorkInteraction.account_id == account_id)
    if source == "local_import" and account_id is None:
        relations = relations.where(WorkRelation.account_id.is_(None))
    if source != "all":
        relations = relations.where(WorkRelation.source_type == source)
    if source == "like":
        interactions = interactions.where(WorkInteraction.liked == 1)
        if not include_removed:
            interactions = interactions.where(WorkInteraction.liked_sync_status == "synced")
    elif source == "bookmark":
        interactions = interactions.where(WorkInteraction.bookmarked == 1)
        if not include_removed:
            interactions = interactions.where(WorkInteraction.bookmarked_sync_status == "synced")
    elif source == "all":
        interactions = interactions.where(
            or_(WorkInteraction.liked == 1, WorkInteraction.bookmarked == 1)
        )
        if not include_removed:
            interactions = interactions.where(
                or_(
                    and_(WorkInteraction.liked == 1, WorkInteraction.liked_sync_status == "synced"),
                    and_(
                        WorkInteraction.bookmarked == 1,
                        WorkInteraction.bookmarked_sync_status == "synced",
                    ),
                )
            )
    else:
        interactions = interactions.where(False)
    if collection_id is not None:
        memberships = memberships.where(CollectionItem.collection_id == collection_id)
    if not include_removed:
        creator_links = creator_links.where(creator_links_visible())
        relations = relations.where(WorkRelation.state == "present")
        memberships = memberships.where(
            CollectionItem.state == "present", Collection.state == "present"
        )
    return relations, memberships, creator_links, interactions


def _effective_interaction_relation(relations: Select, source: str) -> Select:
    if source not in {"like", "bookmark"}:
        return relations
    flag = WorkInteraction.liked if source == "like" else WorkInteraction.bookmarked
    cleared = (
        select(WorkInteraction.id)
        .where(
            WorkInteraction.work_id == Work.id,
            WorkInteraction.account_id == WorkRelation.account_id,
            flag == 0,
        )
        .exists()
    )
    return relations.where(~cleared)


def work_belongs_to_account(account_id: int, *, include_removed: bool = True):
    return or_(*(query.exists() for query in _correlated_sources(account_id, "all", None, include_removed)))


def work_has_present_source():
    return or_(*(query.exists() for query in _correlated_sources(None, "all", None, False)))


async def list_works(
    session: AsyncSession,
    *,
    q: str | None = None,
    account_id: int | None = None,
    source: str = "all",
    collection_id: int | None = None,
    creator_id: int | None = None,
    include_removed_relations: bool = True,
    availability: str = "all",
    archive_status: str = "all",
    work_type: str = "all",
    codec: str = "all",
    author_sec_uid: str | None = None,
    published_from: str | datetime | None = None,
    published_to: str | datetime | None = None,
    sort: str = "first_seen_desc",
    seed: int | None = None,
    page: int | None = None,
    page_size: int = 24,
    cursor: str | None = None,
) -> WorksPage:
    if seed is not None:
        validate_random_seed(seed)
        if sort != "random":
            raise ValueError("seed is only allowed when sort is random")
    if page is not None and cursor is not None:
        raise ValueError("page and cursor are mutually exclusive")
    if (
        type(page_size) is not int
        or not 1 <= page_size <= 100
        or (
            page is not None
            and (type(page) is not int or page < 1 or (page - 1) * page_size >= 2**63)
        )
    ):
        raise ValueError("Invalid page or page_size")
    for value, allowed in (
        (source, (*SOURCE_TYPES, "creator")),
        (availability, (*AVAILABILITIES, "unavailable")),
        (archive_status, ARCHIVE_STATUSES),
        (work_type, WORK_TYPES),
        (codec, ("h264", "hevc", "other")),
    ):
        if value != "all" and value not in allowed:
            raise ValueError(f"Invalid works filter: {value}")

    if source == "local_import" and account_id is not None:
        raise ValueError("Local imports have no source account")
    if sort == "source_order":
        dimensions = sum((collection_id is not None, creator_id is not None, source not in {"all", "creator"}))
        if source == "local_import" or dimensions != 1 or (source == "creator" and creator_id is None):
            raise ValueError("source_order requires exactly one remote source, collection, or creator")
        if collection_id is None and creator_id is None and account_id is None:
            ids = list(await session.scalars(select(Account.id).limit(2)))
            if len(ids) > 1:
                raise ValueError("source_order requires an account ID for this source")
            if not ids:
                if cursor is not None:
                    _read_cursor(cursor, sort)
                return WorksPage([], 0, None if cursor is not None else (page or 1), page_size, None)
            account_id = ids[0]

    filters = []
    search_filter = build_search_filter(q)
    if search_filter is not None:
        filters.append(search_filter)
    relations, memberships, creator_links, interactions = _correlated_sources(
        account_id, source, collection_id, include_removed_relations, creator_id,
    )
    if source in {"like", "bookmark"}:
        filters.append(
            or_(
                interactions.exists(),
                _effective_interaction_relation(relations, source).exists(),
            )
        )
    elif source not in {"all", "creator"}:
        filters.append(relations.exists())
    if collection_id is not None:
        filters.append(memberships.exists())
    if creator_id is not None or source == "creator":
        filters.append(creator_links.exists())
    if (
        source == "all"
        and collection_id is None
        and creator_id is None
        and (account_id is not None or not include_removed_relations)
    ):
        filters.append(
            or_(
                relations.exists(),
                memberships.exists(),
                creator_links.exists(),
                interactions.exists(),
            )
        )

    if availability == "unavailable":
        filters.append(Work.availability != "active")
    elif availability != "all":
        filters.append(Work.availability == availability)
    if archive_status != "all":
        filters.append(Work.archive_status == archive_status)
    if work_type != "all":
        filters.append(Work.work_type == work_type)
    if codec == "other":
        filters.append(
            Work.primary_codec.is_not(None) & Work.primary_codec.not_in(("h264", "hevc"))
        )
    elif codec != "all":
        filters.append(Work.primary_codec == codec)
    if author_sec_uid is not None:
        filters.append(Work.author_sec_uid == author_sec_uid)
    if published_from is not None:
        earliest = parse_utc(published_from) if isinstance(published_from, str) else published_from
        filters.append(Work.published_at >= format_utc(earliest))
    if published_to is not None:
        latest = parse_utc(published_to) if isinstance(published_to, str) else published_to
        filters.append(Work.published_at <= format_utc(latest))

    if sort == "random":
        response_page = None if cursor is not None else (page or 1)
        if cursor is not None:
            cursor_val, cursor_id, cursor_seed = _read_cursor(cursor, "random")
            if seed is not None and seed != cursor_seed:
                raise ValueError("Invalid cursor for the selected random seed")
            assert cursor_seed is not None
            effective_seed = cursor_seed
        else:
            effective_seed = seed if seed is not None else generate_random_seed()
        candidate_rows = (
            await session.execute(
                select(
                    Work.id,
                    Work.author_sec_uid,
                    Work.author_uid,
                    Work.is_stub,
                    Work.archive_status,
                ).where(*filters)
            )
        ).all()
        total = len(candidate_rows)
        if total == 0:
            return WorksPage([], 0, response_page, page_size, None)
        candidates = [RandomCandidate(*row) for row in candidate_rows]
        ranked = rank_random_candidates(candidates, effective_seed)
        if cursor is not None:
            start = bisect_right(ranked, (cursor_val, cursor_id))
        else:
            start = (response_page - 1) * page_size
        window = ranked[start : start + page_size + 1]
        page_pairs = window[:page_size]
        next_cursor = (
            _cursor_token("random", page_pairs[-1][0], page_pairs[-1][1], seed=effective_seed)
            if len(window) > page_size
            else None
        )
        if not page_pairs:
            return WorksPage([], total, response_page, page_size, None)
        page_ids = [wid for _, wid in page_pairs]
        works = (await session.scalars(select(Work).where(Work.id.in_(page_ids)))).all()
        by_id = {work.id: work for work in works}
        return WorksPage(
            [by_id[wid] for wid in page_ids if wid in by_id],
            total,
            response_page,
            page_size,
            next_cursor,
        )

    if sort == "source_order":
        if creator_id is not None:
            order_query, position = creator_links, CreatorWork.sort_position
        elif collection_id is not None:
            order_query, position = memberships, CollectionItem.sort_position
        else:
            order_query, position = relations, WorkRelation.sort_position
        sort_key = order_query.order_by(position.asc().nulls_last()).limit(1).scalar_subquery()
    elif sort in _SORTS:
        sort_key = _SORTS[sort]
    else:
        raise ValueError("Invalid works sort")

    key_asc = sort in {"published_asc", "source_order"}
    id_asc = sort == "published_asc"
    order = sort_key.asc() if key_asc else sort_key.desc()
    id_order = Work.id.asc() if id_asc else Work.id.desc()
    query = select(Work, sort_key.label("sort_key")).where(*filters)
    response_page = None if cursor is not None else (page or 1)
    if cursor is not None:
        value, work_id, _ = _read_cursor(cursor, sort)
        next_id = Work.id > work_id if id_asc else Work.id < work_id
        if value is None:
            query = query.where(sort_key.is_(None), next_id)
        else:
            next_value = sort_key > value if key_asc else sort_key < value
            query = query.where(
                or_(next_value, and_(sort_key == value, next_id), sort_key.is_(None))
            )
    else:
        query = query.offset((response_page - 1) * page_size)
    total = await session.scalar(select(func.count()).select_from(Work).where(*filters))
    rows = (
        await session.execute(query.order_by(order.nulls_last(), id_order).limit(page_size + 1))
    ).all()
    result = rows[:page_size]
    next_cursor = (
        _cursor_token(sort, result[-1][1], result[-1][0].id) if len(rows) > page_size else None
    )
    return WorksPage([row[0] for row in result], total or 0, response_page, page_size, next_cursor)
