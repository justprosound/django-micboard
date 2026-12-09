"""The vendor-client rate limit holds when several workers call at once."""

import contextlib
import threading
import time

from django.core.cache import cache

import pytest

from micboard.services.common.base import rate_limiter as limiter_module

CALLS_PER_SECOND = 20
WORKERS = 4


@pytest.fixture(autouse=True)
def _clean_cache():
    cache.clear()
    yield
    cache.clear()


def test_concurrent_workers_do_not_share_one_interval(monkeypatch) -> None:
    """Workers that start together are spread over separate intervals, one call each."""
    # Hold every worker between its read of the shared cache and its write, so they all see
    # the same "last call" the way separate processes do; a limiter that reads then writes
    # lets them all through at once.
    gate = threading.Barrier(WORKERS)
    real_get = cache.get

    def read_then_wait(*args, **kwargs):
        value = real_get(*args, **kwargs)
        with contextlib.suppress(threading.BrokenBarrierError):
            gate.wait(timeout=1)
        return value

    monkeypatch.setattr(limiter_module.cache, "get", read_then_wait)

    class Client:
        base_url = "https://vendor.private.example"

        @limiter_module.rate_limit(calls_per_second=CALLS_PER_SECOND)
        def read(self) -> float:
            return time.time()

    client = Client()
    started = threading.Barrier(WORKERS)
    intervals: list[int] = []
    lock = threading.Lock()

    def worker() -> None:
        started.wait()
        called_at = client.read()
        with lock:
            intervals.append(int(called_at * CALLS_PER_SECOND))

    threads = [threading.Thread(target=worker) for _ in range(WORKERS)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=10)

    assert len(intervals) == WORKERS
    assert len(set(intervals)) == WORKERS


def test_a_cache_that_ignores_its_outage_does_not_stall_calls(monkeypatch) -> None:
    """None from add means the cache is down: the call goes ahead instead of waiting forever."""
    monkeypatch.setattr(limiter_module.cache, "add", lambda *_args, **_kwargs: None)
    sleeps: list[float] = []
    monkeypatch.setattr(limiter_module.time, "sleep", sleeps.append)

    class Client:
        base_url = "https://vendor.private.example"

        @limiter_module.rate_limit(calls_per_second=CALLS_PER_SECOND)
        def read(self) -> str:
            return "ok"

    assert Client().read() == "ok"
    assert sleeps == []
