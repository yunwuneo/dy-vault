from fastapi import APIRouter, Request

from app import __version__

router = APIRouter(prefix="/system", tags=["system"])


@router.get("/health")
async def health(request: Request) -> dict[str, str]:
    return {
        "status": "ok",
        "version": __version__,
        "auth_mode": request.app.state.settings.auth_mode,
    }
