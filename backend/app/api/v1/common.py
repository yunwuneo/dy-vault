from typing import Annotated

from fastapi import Depends, Path, Query
from sqlalchemy import func, select

from app.api.errors import AppError
from app.security.auth import AuthContext, require_authenticated

Authenticated = Annotated[AuthContext, Depends(require_authenticated)]
Protected = [Depends(require_authenticated)]
IdPath = Annotated[int, Path(ge=1, lt=2**63)]
PageNumber = Annotated[int, Query(ge=1, le=2**31 - 1)]
PageSize = Annotated[int, Query(ge=1, le=100)]


def not_found(message: str) -> AppError:
    return AppError(404, "NOT_FOUND", message)


async def page_rows(session, statement, page: int, size: int, *, scalars: bool = True):
    total = await session.scalar(
        select(func.count()).select_from(statement.order_by(None).subquery())
    )
    result = await session.execute(statement.limit(size).offset((page - 1) * size))
    return (result.scalars().all() if scalars else result.all()), total
