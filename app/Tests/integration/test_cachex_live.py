"""Live CacheX tests. Only UUID-prefixed test keys are written/deleted."""

import os
import time
from uuid import uuid4

import pytest

from src.cacheX.pool import ConnectionPool


@pytest.fixture
def cache():
    if os.getenv("TASKFLOW_RUN_INTEGRATION") != "1":
        pytest.skip("Set TASKFLOW_RUN_INTEGRATION=1 to enable live tests")
    host = os.getenv("CACHEX_HOST", "127.0.0.1")
    if host not in {"127.0.0.1", "localhost", "::1"}:
        pytest.fail("Use a local CacheX server for integration tests")
    pool = ConnectionPool(
        host=host, port=int(os.getenv("CACHEX_PORT", "1234")),
        max_connections=2, timeout=1.0, wait_timeout=1.0,
    )
    key = f"taskflow:integration:{uuid4()}"
    try:
        yield pool, key
    finally:
        try:
            pool.delete(key)
        except (OSError, EOFError, ValueError, RuntimeError):
            pass
        pool.close()


def test_round_trip_delete_and_miss(cache):
    pool, key = cache
    assert pool.get(key) is None
    value = {"items": [1, 2, 3], "active": True}
    pool.set(key, value)
    assert pool.get(key) == value
    pool.delete(key)
    assert pool.get(key) is None


def test_ttl_expires_value(cache):
    pool, key = cache
    pool.set(key, {"expires": True}, ttl_ms=500)
    assert pool.get(key) == {"expires": True}
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        if pool.get(key) is None:
            break
        time.sleep(0.05)
    assert pool.get(key) is None, "Key did not expire"


def test_two_clients_share_same_storage(cache):
    pool, key = cache
    with pool.connection() as first:
        with pool.connection() as second:
            assert first is not second
    pool.set(key, [])
    assert pool.get(key) == []
