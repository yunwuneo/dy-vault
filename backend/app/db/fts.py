"""Translate literal search tokens into bound SQLite FTS5 or LIKE expressions."""

import re

from sqlalchemy import Integer, and_, literal_column, or_, select, table
from sqlalchemy.sql.elements import ColumnElement

from app.db.models import Work

_TEXT_FIELDS = (
    Work.desc_text,
    Work.author_nickname,
    Work.author_unique_id,
    Work.hashtags_text,
    Work.music_title,
)
_FTS = table("works_fts")
_FTS_ROW_ID = literal_column("works_fts.rowid", Integer)
_FTS_TABLE_NAME = literal_column("works_fts")
_ASCII_ID = re.compile(r"[0-9]{6,}")


def build_search_filter(
    q: str | None, *, aweme_id_prefix: bool = False
) -> ColumnElement[bool] | None:
    query = q.strip() if q else ""
    if not query:
        return None
    if "\x00" in query:
        raise ValueError("Search query contains a NUL character")
    local_id = query.lower()
    length = "{1,16}" if aweme_id_prefix else "{16}"
    if re.fullmatch(r"local_[0-9a-f]" + length, local_id):
        return (
            Work.aweme_id.startswith(local_id, autoescape=True)
            if aweme_id_prefix else Work.aweme_id == local_id
        )
    if _ASCII_ID.fullmatch(query):
        return Work.aweme_id.startswith(query) if aweme_id_prefix else Work.aweme_id == query

    clauses = []
    long_tokens = []
    for token in query.split():
        if len(token) >= 3:
            long_tokens.append('"' + token.replace('"', '""') + '"')
        else:
            clauses.append(
                or_(
                    *(field.contains(token, autoescape=True, escape="\\") for field in _TEXT_FIELDS)
                )
            )
    if long_tokens:
        matches = (
            select(_FTS_ROW_ID)
            .select_from(_FTS)
            .where(_FTS_TABLE_NAME.match(" AND ".join(long_tokens)))
        )
        clauses.append(Work.id.in_(matches))
    return and_(*clauses)
