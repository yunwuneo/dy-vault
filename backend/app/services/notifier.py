import json
from typing import Any, Protocol

from app.db.models import Account, SystemEvent
from app.repositories.jobs_repo import JobsRepository, account_fields
from app.security.redaction import redact_mapping
from app.services.event_bus import EventBus
from app.services.notification_service import NotificationDispatcher


def event_payload(event: SystemEvent, account: Account | None = None) -> dict[str, Any]:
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
    detail = json.loads(event.detail_json) if event.detail_json else None
    occurrence_count = 1
    first_seen_at = event.created_at
    last_seen_at = event.created_at
    if isinstance(detail, dict):
        raw_count = detail.get("occurrence_count")
        if isinstance(raw_count, int) and raw_count >= 1:
            occurrence_count = raw_count
        if isinstance(detail.get("first_seen_at"), str):
            first_seen_at = detail["first_seen_at"]
        if isinstance(detail.get("last_seen_at"), str):
            last_seen_at = detail["last_seen_at"]
    return {
        **{field: getattr(event, field) for field in fields},
        "detail": detail,
        "occurrence_count": occurrence_count,
        "first_seen_at": first_seen_at,
        "last_seen_at": last_seen_at,
        **account_fields(account),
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
        account = await self.jobs.get(Account, account_id) if account_id is not None else None
        self.bus.publish("event.created", event_payload(event, account))
        return event


class CompositeNotifier:
    def __init__(self, primary: InAppEventNotifier, dispatcher: NotificationDispatcher):
        self.primary = primary
        self.dispatcher = dispatcher

    async def notify(self, level: str, category: str, code: str, message: str, **context) -> SystemEvent:
        event = await self.primary.notify(level, category, code, message, **context)
        account = await self.primary.jobs.get(Account, event.account_id) if event.account_id is not None else None
        self.dispatcher.enqueue(redact_mapping(event_payload(event, account)))
        return event
