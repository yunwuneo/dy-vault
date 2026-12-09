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
        clock: Callable[[], float] = time.monotonic,
        sleeper: Callable[[float], Awaitable[None]] = asyncio.sleep,
        rng: Callable[[float, float], float] = random.uniform,
    ) -> None:
        self.update_delays(min_delay_sec, max_delay_sec)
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

    @asynccontextmanager
    async def request_slot(self) -> AsyncIterator[None]:
        """Serialize requests and pace their start times, including after failed attempts."""
        async with self._lock:
            if self._last_started is not None:
                remaining = self._last_started + self._rng(*self._delays) - self._clock()
                if remaining > 0:
                    await self._sleeper(remaining)
            self._last_started = self._clock()
            yield
