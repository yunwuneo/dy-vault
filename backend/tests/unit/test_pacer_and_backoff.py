import asyncio
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from app.collectors.pacer import CompositeRequestPacer, RequestPacer
from app.db.models import Account, DownloadTask, Work
from app.services import downloader
from app.services.downloader import MediaDownloader
from app.services.runtime_settings import RuntimeSettings


async def test_composite_pacer_counts_spacing_from_actual_request_start():
    now = 0

    async def advance(delay):
        nonlocal now
        now += delay

    def pacer(delay):
        return RequestPacer(delay, delay, clock=lambda: now, sleeper=advance)

    shared = pacer(2)
    first_local = pacer(5)
    first = CompositeRequestPacer(first_local, shared)
    second = CompositeRequestPacer(pacer(5), shared)
    peer_entered = asyncio.Event()
    contender_ready = asyncio.Event()
    release_peer = asyncio.Event()
    starts = []

    async def request(owner, entered=None, ready=None, release=None):
        if ready:
            ready.set()
        async with owner.request_slot():
            starts.append((owner, now))
            if entered:
                entered.set()
            if release:
                await release.wait()

    async with asyncio.timeout(2), asyncio.TaskGroup() as tasks:
        tasks.create_task(request(second, entered=peer_entered, release=release_peer))
        await peer_entered.wait()
        tasks.create_task(request(first, ready=contender_ready))
        await contender_ready.wait()
        assert starts == [(second, 0)]
        now = 10
        release_peer.set()
    await request(first)
    await request(second)
    assert starts == [(second, 0), (first, 10), (first, 15), (second, 17)]

    first_local.update_delays(16, 16)
    shared.update_delays(6, 6)
    await request(second)
    await request(first)
    assert starts[-2:] == [(second, 23), (first, 31)]


@pytest.mark.parametrize(
    ("attempt", "factor", "retry_after", "expected"),
    [
        (1, 1, None, 20),
        (2, 1, None, 40),
        (3, 1, None, 80),
        (4, 1, None, 100),
        (1, 0.75, None, 15),
        (1, 1.25, None, 25),
        (4, 1.25, None, 100),
        (2, 1, 10, 40),
        (2, 1, 90, 90),
        (2, 1, 500, 100),
    ],
)
def test_download_backoff_calculation(monkeypatch, attempt, factor, retry_after, expected):
    now = datetime(2026, 12, 10, tzinfo=UTC)

    class FrozenClock:
        @staticmethod
        def now(zone):
            return now.astimezone(zone)

    def uniform(low, high):
        assert (low, high) == (0.75, 1.25)
        return factor

    monkeypatch.setattr(downloader, "datetime", FrozenClock)
    monkeypatch.setattr(downloader.random, "uniform", uniform)
    settings = RuntimeSettings(download_retry_base_delay_sec=20, download_retry_max_delay_sec=100)
    manager = SimpleNamespace(settings=SimpleNamespace(current=settings))
    task = DownloadTask(attempt_count=attempt, max_attempts=5, error_code="DOWNLOAD_TIMEOUT")
    account = Account()
    work = Work(availability="active")
    scheduled = MediaDownloader._retry_at(manager, task, account, work, retry_after=retry_after)
    assert datetime.fromisoformat(scheduled) == now + timedelta(seconds=expected)
