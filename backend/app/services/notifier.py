import json
from typing import Any, Protocol

from app.db.models import SystemEvent
from app.repositories.jobs_repo import JobsRepository
from app.services.event_bus import EventBus


def event_payload(event: SystemEvent) -> dict[str, Any]:
    fields = (
        "id",
        "account_id",
        "job_id",
        "work_id",
        "level",
        "category",
        "code",
        "message",
        "acknowledged_at",
        "created_at",
    )
    return {
        **{field: getattr(event, field) for field in fields},
        "detail": json.loads(event.detail_json) if event.detail_json else None,
    }


class Notifier(Protocol):
    async def notify(
        self,
        level: str,
        category: str,
        code: str,
        message: str,
        *,
        account_id: int | None = None,
        job_id: int | None = None,
        work_id: int | None = None,
        detail: dict[str, Any] | None = None,
    ) -> SystemEvent: ...


class InAppEventNotifier:
    def __init__(self, jobs: JobsRepository, bus: EventBus):
        self.jobs = jobs
        self.bus = bus

    async def notify(
        self,
        level: str,
        category: str,
        code: str,
        message: str,
        *,
        account_id: int | None = None,
        job_id: int | None = None,
        work_id: int | None = None,
        detail: dict[str, Any] | None = None,
    ) -> SystemEvent:
        event = await self.jobs.create_system_event(
            level,
            category,
            code,
            message,
            account_id=account_id,
            job_id=job_id,
            work_id=work_id,
            detail=detail,
        )
        self.bus.publish("event.created", event_payload(event))
        return event
