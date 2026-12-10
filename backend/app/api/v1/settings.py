from typing import Any

from fastapi import APIRouter, Request

from app.api.v1.common import Protected
from app.services.runtime_settings import RuntimeSettings

router = APIRouter(prefix="/settings", tags=["settings"], dependencies=Protected)


class SettingsPatch(RuntimeSettings):
    # Defaults are discarded with exclude_unset. Cross-field validation uses
    # the merged persisted settings inside the store's update lock.
    def ordered_delays(self) -> Any:
        return self


@router.get("")
async def get_settings(request: Request) -> RuntimeSettings:
    return request.app.state.runtime_settings.current


@router.patch("")
async def patch_settings(request: Request, data: SettingsPatch) -> RuntimeSettings:
    state = request.app.state
    settings = await state.runtime_settings.patch(data.model_dump(exclude_unset=True))
    state.accounts.refresh_pacers()
    await state.coordinator.settings_changed()
    await state.downloader.settings_changed()
    return settings
