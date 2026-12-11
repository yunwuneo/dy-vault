from fastapi import APIRouter, Depends, Request, Response

from app.api.v1.common import (
    IdPath,
    PageNumber,
    PageSize,
    Protected,
    require_same_origin_mutation,
)
from app.api.v1.import_schemas import (
    ImportBatchView,
    ImportBulkSelect,
    ImportBulkSelectView,
    ImportCommitInput,
    ImportCommitStatus,
    ImportConfigView,
    ImportCreatorAction,
    ImportCreatorConfigPatch,
    ImportCreatorGroupKey,
    ImportCreatorGroupView,
    ImportCreatorOptions,
    ImportCreatorRemap,
    ImportDirectoriesView,
    ImportFormat,
    ImportItemPatch,
    ImportItemView,
    ImportMatchFilter,
    ImportMode,
    ImportScanInput,
    ImportSearch,
    ImportStatus,
    ImportSubpath,
    ImportUploadFilesView,
    ImportUploadInput,
)
from app.api.v1.schemas import Page

router = APIRouter(prefix="/imports", tags=["imports"], dependencies=Protected)


_MUTATION = [Depends(require_same_origin_mutation)]


@router.get("/config", response_model=ImportConfigView)
async def config(request: Request):
    return await request.app.state.importer.config()


@router.get("/directories", response_model=ImportDirectoriesView)
async def directories(request: Request, subpath: ImportSubpath = ""):
    return await request.app.state.importer.directories(subpath)


@router.post("/scans", status_code=202, response_model=ImportBatchView, dependencies=_MUTATION)
async def create_scan(request: Request, data: ImportScanInput | None = None):
    data = data or ImportScanInput()
    return await request.app.state.importer.start_scan(**data.model_dump())


@router.post("/uploads", status_code=201, response_model=ImportBatchView, dependencies=_MUTATION)
async def create_upload(request: Request, data: ImportUploadInput | None = None):
    return await request.app.state.importer.create_upload(
        **(data or ImportUploadInput()).model_dump()
    )


@router.post(
    "/uploads/{batch_id}/files",
    response_model=ImportUploadFilesView,
    dependencies=_MUTATION,
    openapi_extra={
        "requestBody": {
            "required": True,
            "content": {
                "multipart/form-data": {
                    "schema": {
                        "type": "object",
                        "required": ["files"],
                        "properties": {
                            "files": {
                                "type": "array",
                                "items": {"type": "string", "format": "binary"},
                                "maxItems": 100,
                            },
                            "relative_paths": {"type": "array", "items": {"type": "string"}},
                            "last_modified_ms": {"type": "array", "items": {"type": "integer"}},
                        },
                    },
                }
            },
        }
    },
)
async def upload_files(request: Request, batch_id: IdPath):
    return await request.app.state.importer.upload(batch_id, request)


@router.post(
    "/uploads/{batch_id}/scan",
    status_code=202,
    response_model=ImportBatchView,
    dependencies=_MUTATION,
)
async def scan_upload(request: Request, batch_id: IdPath, data: ImportCreatorOptions | None = None):
    options = data.model_dump(exclude_unset=True) if data else {}
    return await request.app.state.importer.scan_upload(batch_id, **options)


@router.get("/batches", response_model=Page[ImportBatchView])
async def list_batches(
    request: Request,
    status: ImportStatus | None = None,
    mode: ImportMode | None = None,
    page: PageNumber = 1,
    page_size: PageSize = 20,
):
    return await request.app.state.importer.list_batches(
        status=status,
        mode=mode,
        page=page,
        page_size=page_size,
    )


@router.get("/batches/{batch_id}", response_model=ImportBatchView)
async def get_batch(request: Request, batch_id: IdPath):
    return await request.app.state.importer.get_batch(batch_id)


@router.get("/batches/{batch_id}/creator-groups", response_model=Page[ImportCreatorGroupView])
async def list_creator_groups(
    request: Request, batch_id: IdPath, page: PageNumber = 1, page_size: PageSize = 25
):
    return await request.app.state.importer.list_creator_groups(batch_id, page, page_size)


@router.patch(
    "/batches/{batch_id}/creator-config", response_model=ImportBatchView, dependencies=_MUTATION
)
async def update_creator_config(request: Request, batch_id: IdPath, data: ImportCreatorConfigPatch):
    return await request.app.state.importer.update_creator_config(
        batch_id, data.model_dump(exclude_unset=True)
    )


@router.post(
    "/batches/{batch_id}/creator-groups/remap",
    response_model=ImportBatchView,
    dependencies=_MUTATION,
)
async def remap_creator_group(request: Request, batch_id: IdPath, data: ImportCreatorRemap):
    return await request.app.state.importer.remap_creator_group(
        batch_id, **data.model_dump(exclude_none=True)
    )


@router.get("/batches/{batch_id}/items", response_model=Page[ImportItemView])
async def list_items(
    request: Request,
    batch_id: IdPath,
    match_status: ImportMatchFilter | None = None,
    commit_status: ImportCommitStatus | None = None,
    detected_format: ImportFormat | None = None,
    selected: bool | None = None,
    edited_only: bool | None = None,
    creator_group_key: ImportCreatorGroupKey | None = None,
    creator_action: ImportCreatorAction | None = None,
    q: ImportSearch | None = None,
    page: PageNumber = 1,
    page_size: PageSize = 25,
):
    return await request.app.state.importer.list_items(
        batch_id,
        match_status=match_status,
        commit_status=commit_status,
        detected_format=detected_format,
        selected=selected,
        edited_only=edited_only,
        creator_group_key=creator_group_key,
        creator_action=creator_action,
        q=q,
        page=page,
        page_size=page_size,
    )


@router.patch(
    "/batches/{batch_id}/items/{item_id}", response_model=ImportItemView, dependencies=_MUTATION
)
async def edit_item(request: Request, batch_id: IdPath, item_id: IdPath, data: ImportItemPatch):
    return await request.app.state.importer.edit_item(
        batch_id, item_id, data.model_dump(exclude_unset=True)
    )


@router.post(
    "/batches/{batch_id}/items/bulk-select",
    response_model=ImportBulkSelectView,
    dependencies=_MUTATION,
)
async def bulk_select(request: Request, batch_id: IdPath, data: ImportBulkSelect):
    return await request.app.state.importer.bulk_select(batch_id, **data.model_dump())


@router.post(
    "/batches/{batch_id}/commit",
    status_code=202,
    response_model=ImportBatchView,
    dependencies=_MUTATION,
)
async def commit(request: Request, batch_id: IdPath, data: ImportCommitInput | None = None):
    return await request.app.state.importer.commit(
        batch_id, **(data or ImportCommitInput()).model_dump()
    )


@router.post("/batches/{batch_id}/cancel", response_model=ImportBatchView, dependencies=_MUTATION)
async def cancel(request: Request, batch_id: IdPath):
    return await request.app.state.importer.cancel(batch_id)


@router.delete("/batches/{batch_id}", status_code=204, dependencies=_MUTATION)
async def delete_batch(request: Request, batch_id: IdPath) -> Response:
    await request.app.state.importer.delete(batch_id)
    return Response(status_code=204)
