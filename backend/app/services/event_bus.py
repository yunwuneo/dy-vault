"""In-process SSE delivery and bounded replay for committed state changes."""

import asyncio
import json
import time
from collections import deque
from dataclasses import dataclass
from typing import Any
from uuid import uuid4

from app.api.errors import AppError

_TRANSIENT_EVENTS = frozenset(
    {"download.progress", "import.progress", "storage.migration.progress"}
)


@dataclass(frozen=True)
class Event:
    id: str
    name: str
    data: dict[str, Any]

    def encode(self) -> str:
        return f"id: {self.id}\nevent: {self.name}\ndata: {json.dumps(self.data, ensure_ascii=False)}\n\n"


@dataclass(eq=False)
class Subscription:
    replay: list[Event]
    queue: asyncio.Queue[Event | None]


class EventBus:
    def __init__(self, capacity: int = 500, max_connections: int = 20, queue_size: int = 128):
        if min(capacity, max_connections, queue_size) < 1:
            raise ValueError("SSE buffer and connection limits must be positive")
        self.boot_id = uuid4().hex[:16]
        self.seq = 0
        self.live_progress: dict[int, tuple[int, int | None]] = {}
        self.live_import_progress: dict[int, dict] = {}
        self.live_storage_progress: dict[int, dict[str, Any]] = {}
        self._last_storage_progress: dict[int, float] = {}
        self._last_import_progress: dict[int, float] = {}
        self._last_progress: dict[int, float] = {}
        self._history: deque[Event] = deque(maxlen=capacity)
        self._evicted = 0
        self._subscribers: set[Subscription] = set()
        self._max_connections = max_connections
        self._queue_size = queue_size
        self._closed = False

    def _event(self, name: str, data: dict[str, Any]) -> Event:
        self.seq += 1
        return Event(f"{self.boot_id}:{self.seq}", name, data)

    def subscribe(self, last_event_id: str | None = None) -> Subscription:
        if self._closed or len(self._subscribers) >= self._max_connections:
            raise AppError(503, "SSE_UNAVAILABLE", "Event stream connection unavailable")
        replay = []
        if last_event_id:
            boot, _, position = last_event_id.partition(":")
            try:
                seq = int(position)
            except ValueError:
                seq = -1
            expired = self._evicted > 0 and seq <= self._evicted
            if boot != self.boot_id or not 0 <= seq <= self.seq or expired:
                replay.append(self._event("resync.required", {}))
            else:
                replay = [event for event in self._history if int(event.id.split(":")[1]) > seq]
        subscriber = Subscription(replay, asyncio.Queue(self._queue_size))
        self._subscribers.add(subscriber)
        return subscriber

    def unsubscribe(self, subscription: Subscription) -> None:
        self._subscribers.discard(subscription)

    def _disconnect(self, subscription: Subscription) -> None:
        self.unsubscribe(subscription)
        while not subscription.queue.empty():
            subscription.queue.get_nowait()
        subscription.replay.clear()
        subscription.queue.put_nowait(None)

    def shutdown(self) -> None:
        self._closed = True
        for subscription in tuple(self._subscribers):
            self._disconnect(subscription)

    def progress(
        self,
        task_id: int,
        downloaded: int,
        total: int | None,
        *,
        job_id: int,
        work_id: int,
        asset_id: int,
        account_id: int | None = None,
    ) -> None:
        self.live_progress[task_id] = (downloaded, total)
        now = time.monotonic()
        if now - self._last_progress.get(task_id, float("-inf")) >= 0.5:
            self._last_progress[task_id] = now
            self.publish(
                "download.progress",
                {
                    "id": task_id,
                    "task_id": task_id,
                    "job_id": job_id,
                    "account_id": account_id,
                    "work_id": work_id,
                    "asset_id": asset_id,
                    "status": "running",
                    "bytes_downloaded": downloaded,
                    "bytes_total": total,
                },
            )

    def clear_progress(self, task_id: int) -> None:
        self.live_progress.pop(task_id, None)
        self._last_progress.pop(task_id, None)

    def import_progress(self, batch_id: int, data: dict[str, Any]) -> None:
        progress = {"id": batch_id, "batch_id": batch_id, **data}
        self.live_import_progress[batch_id] = progress
        now = time.monotonic()
        if now - self._last_import_progress.get(batch_id, float("-inf")) >= 0.5:
            self._last_import_progress[batch_id] = now
            self.publish("import.progress", progress)

    def storage_migration_progress(self, payload: dict[str, Any]) -> None:
        migration_id = payload["id"]
        self.live_storage_progress[migration_id] = payload
        now = time.monotonic()
        if now - self._last_storage_progress.get(migration_id, float("-inf")) >= 0.5:
            self._last_storage_progress[migration_id] = now
            self.publish("storage.migration.progress", payload)

    def publish(self, name: str, data: dict[str, Any]) -> None:
        if name == "download.updated":
            self.clear_progress(data["id"])
        if name == "import.updated" and data["status"] not in {"scanning", "queued", "running"}:
            self.live_import_progress.pop(data["id"], None)
            self._last_import_progress.pop(data["id"], None)
        if (
            name == "storage.migration.updated"
            and data["status"] not in {"running", "switching"}
            and data["cleanup_status"] != "running"
        ):
            self.live_storage_progress.pop(data["id"], None)
            self._last_storage_progress.pop(data["id"], None)
        if self._closed:
            return
        event = self._event(name, data)
        if name not in _TRANSIENT_EVENTS:
            if len(self._history) == self._history.maxlen:
                self._evicted = int(self._history[0].id.split(":")[1])
            self._history.append(event)
        for subscriber in tuple(self._subscribers):
            queue = subscriber.queue
            if queue.full():
                queued = [queue.get_nowait() for _ in range(queue.qsize())]
                discard = next(
                    (index for index, item in enumerate(queued) if item.name in _TRANSIENT_EVENTS),
                    None,
                )
                if discard is not None:
                    queued.pop(discard)
                for item in queued:
                    queue.put_nowait(item)
                if queue.full():
                    if name not in _TRANSIENT_EVENTS:
                        self._disconnect(subscriber)
                    continue
            queue.put_nowait(event)
