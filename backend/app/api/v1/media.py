from typing import Annotated

from fastapi import APIRouter, Depends, Header, Request, Response

from app.api.errors import ErrorEnvelope
from app.api.v1.common import IdPath, Protected

router = APIRouter(prefix="/media", tags=["media"], dependencies=Protected)

_BINARY = {"application/octet-stream": {"schema": {"type": "string", "format": "binary"}}}
_MEDIA = {
    200: {"content": _BINARY},
    206: {"description": "Partial content", "content": _BINARY},
    304: {"description": "Not modified"},
    409: {"description": "Asset not ready", "model": ErrorEnvelope},
    416: {"description": "Range not satisfiable", "model": ErrorEnvelope},
}


def media_headers(
    range_header: Annotated[str | None, Header(alias="Range")] = None,
    if_none_match: Annotated[str | None, Header()] = None,
    if_range: Annotated[str | None, Header()] = None,
) -> dict[str, str | None]:
    return {"range_header": range_header, "if_none_match": if_none_match, "if_range": if_range}


MediaHeaders = Annotated[dict[str, str | None], Depends(media_headers)]


@router.get("/{asset_id}", response_class=Response, responses=_MEDIA)
async def inline(request: Request, asset_id: IdPath, headers: MediaHeaders) -> Response:
    return await request.app.state.media.respond(asset_id, method="GET", **headers)


@router.head("/{asset_id}", response_class=Response, responses=_MEDIA)
async def head(request: Request, asset_id: IdPath, headers: MediaHeaders) -> Response:
    return await request.app.state.media.respond(asset_id, method="HEAD", **headers)


@router.get("/{asset_id}/download", response_class=Response, responses=_MEDIA)
async def download(request: Request, asset_id: IdPath, headers: MediaHeaders) -> Response:
    return await request.app.state.media.respond(asset_id, method="GET", attachment=True, **headers)
