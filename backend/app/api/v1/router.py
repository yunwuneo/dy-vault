from fastapi import APIRouter

from app.api.errors import ErrorEnvelope
from app.api.v1 import (
    accounts,
    auth,
    collections,
    creators,
    events,
    imports,
    jobs,
    media,
    notifications,
    settings,
    storage,
    system,
    works,
)

router = APIRouter(
    prefix="/api/v1",
    responses={
        422: {"model": ErrorEnvelope, "description": "Request validation failed"},
        "default": {"model": ErrorEnvelope, "description": "API error"},
    },
)
for module in (
    system,
    auth,
    accounts,
    works,
    collections,
    creators,
    media,
    jobs,
    events,
    settings,
    imports,
    notifications,
    storage,
):
    router.include_router(module.router)
