from __future__ import annotations

import asyncio
import math
import random
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager


class RequestPacer:
    def __init__(
        self,
        min_delay_sec: float = 2.5,
        max_delay_sec: float = 5.5,
        *,
        max_backoff_factor: float = 4.0,
        clock: Callable[[], float] = time.monotonic,
        sleeper: Callable[[float], Awaitable[None]] = asyncio.sleep,
        rng: Callable[[float, float], float] = random.uniform,
    ) -> None:
        self.update_delays(min_delay_sec, max_delay_sec)
        self._max_backoff_factor = max(1.0, float(max_backoff_factor))
        self._backoff_factor = 1.0
        self._clock = clock
        self._sleeper = sleeper
        self._rng = rng
        self._last_started: float | None = None
        self._lock = asyncio.Lock()

    def update_delays(self, min_delay_sec: float, max_delay_sec: float) -> None:
        if not (0 <= min_delay_sec <= max_delay_sec and math.isfinite(max_delay_sec)):
            raise ValueError("Request delay range must be finite, ordered, and non-negative")
        self._delays = (min_delay_sec, max_delay_sec)

    @property
    def min_delay_sec(self) -> float:
        return self._delays[0]

    @property
    def max_delay_sec(self) -> float:
        return self._delays[1]

    @property
    def backoff_factor(self) -> float:
        return self._backoff_factor

    def record_success(self) -> None:
        if self._backoff_factor > 1.0:
            self._backoff_factor = max(1.0, self._backoff_factor * 0.75)
            if self._backoff_factor < 1.05:
                self._backoff_factor = 1.0

    def record_throttle(self, multiplier: float = 1.6) -> None:
        if multiplier > 1.0:
            self._backoff_factor = min(self._max_backoff_factor, self._backoff_factor * multiplier)

    def reset_backoff(self) -> None:
        self._backoff_factor = 1.0

    @asynccontextmanager
    async def _paced_lock(self) -> AsyncIterator[None]:
        async with self._lock:
            if self._last_started is not None:
                target_delay = self._rng(*self._delays) * self._backoff_factor
                remaining = self._last_started + target_delay - self._clock()
                if remaining > 0:
                    await self._sleeper(remaining)
            yield

    def _mark_started(self) -> None:
        self._last_started = self._clock()

    @asynccontextmanager
    async def request_slot(self) -> AsyncIterator[None]:
        """Serialize requests and pace their start times, including after failed attempts."""
        async with self._paced_lock():
            self._mark_started()
            yield


class CompositeRequestPacer:
    def __init__(self, local_pacer: RequestPacer, global_pacer: RequestPacer):
        self._local = local_pacer
        self._global = global_pacer

    @property
    def max_delay_sec(self) -> float:
        return max(self._local.max_delay_sec, self._global.max_delay_sec)

    @property
    def backoff_factor(self) -> float:
        return self._local.backoff_factor

    def record_success(self) -> None:
        self._local.record_success()
        self._global.record_success()

    def record_throttle(self, multiplier: float = 1.6) -> None:
        self._local.record_throttle(multiplier)
        self._global.record_throttle(min(1.25, multiplier))

    def reset_backoff(self) -> None:
        self._local.reset_backoff()

    @asynccontextmanager
    async def request_slot(self) -> AsyncIterator[None]:
        async with self._local._paced_lock(), self._global.request_slot():
            # A request may wait behind another account after its local delay.
            self._local._mark_started()
            yield
