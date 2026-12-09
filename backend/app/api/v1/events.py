import asyncio
from typing import Annotated

from fastapi import APIRouter, Header, Request
from pydantic import BaseModel
from sqlalchemy import select, update
from starlette.responses import StreamingResponse

from app.api.errors import ErrorEnvelope
from app.api.v1.common import IdPath, PageNumber, PageSize, Protected, not_found, page_rows
from app.api.v1.schemas import EventCategory, EventLevel, EventView, Page
from app.db.models import SystemEvent, utc_now
from app.services.event_bus import EventBus, Subscription
from app.services.notifier import event_payload

router = APIRouter(prefix="/events", tags=["events"], dependencies=Protected)


class EventStream(StreamingResponse):
    def __init__(self, events, bus: EventBus, subscription: Subscription):
        super().__init__(
            events,
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache, no-transform", "X-Accel-Buffering": "no"},
        )
        self.bus = bus
        self.subscription = subscription

    async def __call__(self, scope, receive, send) -> None:
        try:
            await super().__call__(scope, receive, send)
        finally:
            self.bus.unsubscribe(self.subscription)


class Acknowledgment(BaseModel):
    acknowledged_count: int


@router.get("")
async def list_events(
    request: Request,
    level: EventLevel | None = None,
    category: EventCategory | None = None,
    unacknowledged_only: bool = False,
    page: PageNumber = 1,
    page_size: PageSize = 50,
) -> Page[EventView]:
    query = select(SystemEvent).order_by(SystemEvent.id.desc())
    if level is not None:
        query = query.where(SystemEvent.level == level)
    if category is not None:
        query = query.where(SystemEvent.category == category)
    if unacknowledged_only:
        query = query.where(SystemEvent.acknowledged_at.is_(None))
    async with request.app.state.db_manager.read_session() as session:
        events, total = await page_rows(session, query, page, page_size)
    return Page[EventView](
        items=[EventView(**event_payload(event)) for event in events],
        total=total,
        page=page,
        page_size=page_size,
    )


@router.post("/ack-all")
async def ack_all(request: Request) -> Acknowledgment:
    async with request.app.state.db_manager.write_transaction() as session:
        result = await session.execute(
            update(SystemEvent)
            .where(
                SystemEvent.acknowledged_at.is_(None),
            )
            .values(acknowledged_at=utc_now())
        )
    return Acknowledgment(acknowledged_count=result.rowcount)


@router.post("/{event_id}/ack")
async def ack(request: Request, event_id: IdPath) -> EventView:
    async with request.app.state.db_manager.write_transaction() as session:
        event = await session.get(SystemEvent, event_id)
        if event is None:
            raise not_found("System event not found")
        event.acknowledged_at = event.acknowledged_at or utc_now()
    return EventView(**event_payload(event))


@router.get(
    "/stream",
    response_class=StreamingResponse,
    responses={
        200: {"content": {"text/event-stream": {"schema": {"type": "string"}}}},
        503: {"model": ErrorEnvelope, "description": "Event stream capacity exhausted"},
    },
)
async def stream(
    request: Request,
    last_event_id: Annotated[str | None, Header()] = None,
) -> StreamingResponse:
    state = request.app.state
    bus = state.event_bus
    subscription = bus.subscribe(last_event_id)

    async def events():
        yield ": connected\n\n"
        for event in subscription.replay:
            yield event.encode()
        subscription.replay.clear()
        while True:
            try:
                event = await asyncio.wait_for(
                    subscription.queue.get(),
                    state.settings.sse_heartbeat_seconds,
                )
            except TimeoutError:
                yield ": ping\n\n"
                continue
            if event is None:
                break
            yield event.encode()

    return EventStream(events(), bus, subscription)
