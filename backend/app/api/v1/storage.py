from __future__ import annotations

from fastapi import APIRouter, Depends, Request
from starlette.datastructures import MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.api.errors import is_storage_request
from app.api.v1.common import IdPath, PageNumber, PageSize, require_same_origin_mutation
from app.api.v1.schemas import (
    StorageCleanupInput,
    StorageMigrationDetailView,
    StorageMigrationInput,
    StorageMigrationListResponse,
    StorageMountsResponse,
    StorageProbeInput,
    StorageProbeView,
    StorageResetInput,
    StorageStatusView,
    StorageSwitchInput,
    StorageSwitchResponse,
)
from app.security.auth import require_storage_manage_access

router = APIRouter(
    prefix="/storage", tags=["storage"], dependencies=[Depends(require_storage_manage_access)]
)


class StorageNoStoreMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or not is_storage_request(Request(scope)):
            return await self.app(scope, receive, send)

        async def send_no_store(message: Message) -> None:
            if message["type"] == "http.response.start":
                MutableHeaders(scope=message)["Cache-Control"] = "no-store"
            await send(message)

        await self.app(scope, receive, send_no_store)


@router.get("", response_model=StorageStatusView)
async def status(request: Request) -> dict:
    return await request.app.state.storage_service.get_status()


@router.post(
    "/reload",
    dependencies=[Depends(require_same_origin_mutation)],
    response_model=StorageStatusView,
)
async def reload(request: Request) -> dict:
    return await request.app.state.storage_service.reload()


@router.get("/mounts", response_model=StorageMountsResponse)
async def mounts(request: Request) -> dict:
    return await request.app.state.storage_service.list_mounts()


@router.post(
    "/probe", dependencies=[Depends(require_same_origin_mutation)], response_model=StorageProbeView
)
async def probe(request: Request, data: StorageProbeInput) -> dict:
    return await request.app.state.storage_service.probe(data.path)


@router.post(
    "/migrations",
    status_code=202,
    dependencies=[Depends(require_same_origin_mutation)],
    response_model=StorageMigrationDetailView,
)
async def migrate(request: Request, data: StorageMigrationInput) -> dict:
    return await request.app.state.storage_service.start_migration(**data.model_dump())


@router.post(
    "/switch",
    dependencies=[Depends(require_same_origin_mutation)],
    response_model=StorageSwitchResponse,
)
async def switch(request: Request, data: StorageSwitchInput) -> dict:
    return await request.app.state.storage_service.switch_location(**data.model_dump())


@router.post(
    "/reset-to-default",
    dependencies=[Depends(require_same_origin_mutation)],
    response_model=StorageSwitchResponse,
)
async def reset(request: Request, data: StorageResetInput) -> dict:
    return await request.app.state.storage_service.reset_to_default(**data.model_dump())


@router.get("/migrations", response_model=StorageMigrationListResponse)
async def list_migrations(request: Request, page: PageNumber = 1, page_size: PageSize = 50) -> dict:
    return await request.app.state.storage_service.list_migrations(page, page_size)


@router.get("/migrations/{migration_id}", response_model=StorageMigrationDetailView)
async def get_migration(request: Request, migration_id: IdPath) -> dict:
    return await request.app.state.storage_service.get_migration(migration_id)


@router.post(
    "/migrations/{migration_id}/cancel",
    dependencies=[Depends(require_same_origin_mutation)],
    response_model=StorageMigrationDetailView,
)
async def cancel(request: Request, migration_id: IdPath) -> dict:
    return await request.app.state.storage_service.cancel(migration_id)


@router.post(
    "/migrations/{migration_id}/cleanup-source",
    status_code=202,
    dependencies=[Depends(require_same_origin_mutation)],
    response_model=StorageMigrationDetailView,
)
async def cleanup(request: Request, migration_id: IdPath, data: StorageCleanupInput) -> dict:
    return await request.app.state.storage_service.start_cleanup_source(
        migration_id, data.confirm_source_path
    )
