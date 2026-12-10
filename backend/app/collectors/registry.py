from __future__ import annotations

from collections.abc import Callable

from app.collectors.base import CollectorAdapter
from app.collectors.cookie_parser import parse_credentials as parse_credentials
from app.collectors.errors import CollectorError
from app.collectors.f2_adapter.adapter import F2DouyinAdapter
from app.collectors.pacer import CompositeRequestPacer, RequestPacer

DEFAULT_ADAPTER = "f2"


class CollectorRegistry:
    def __init__(self) -> None:
        self._factories: dict[str, Callable[..., CollectorAdapter]] = {
            DEFAULT_ADAPTER: F2DouyinAdapter,
        }

    def register(self, name: str, factory: Callable[..., CollectorAdapter]) -> None:
        if not name or name in self._factories:
            raise ValueError("Collector adapter name is empty or already registered")
        self._factories[name] = factory

    def get(
        self, name: str = DEFAULT_ADAPTER, *, pacer: RequestPacer | CompositeRequestPacer | None = None
    ) -> CollectorAdapter:
        factory = self._factories.get(name)
        if factory is None:
            raise CollectorError("Unknown collector adapter", code="UNKNOWN_ADAPTER")
        return factory() if pacer is None else factory(pacer=pacer)


registry = CollectorRegistry()


def get_adapter(
    name: str = DEFAULT_ADAPTER, *, pacer: RequestPacer | CompositeRequestPacer | None = None
) -> CollectorAdapter:
    return registry.get(name, pacer=pacer)
