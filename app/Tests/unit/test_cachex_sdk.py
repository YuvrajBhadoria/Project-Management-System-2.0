"""TaskFlow Phase 10.1: CacheX SDK unit tests.

Place in app/tests/unit/test_cachex_sdk.py.
Run from app: python -m pytest tests/unit/test_cachex_sdk.py -v

No real CacheX server is needed. The pool's TCP clients are mocked.
"""

import importlib
import struct
from datetime import date, datetime, timezone
from unittest.mock import Mock
from uuid import uuid4

import pytest

from src.cacheX.protocol import encode_request, decode_response, K_MAX_MSG
from src.cacheX.serializer import serialize, deserialize
from src.cacheX.pool import ConnectionPool
from src.core.cacheHelpers import safe_get, safe_set, safe_delete


def test_request_frame_contains_length_argument_count_and_arguments():
    args = ["set", "hello", "world"]
    frame = encode_request(args)
    length, argc = struct.unpack_from("<II", frame, 0)
    assert length == len(frame) - 4
    assert argc == len(args)

    offset = 8
    recovered = []
    for _ in range(argc):
        arg_len = struct.unpack_from("<I", frame, offset)[0]
        offset += 4
        recovered.append(bytes(frame[offset:offset + arg_len]))
        offset += arg_len

    assert recovered == [arg.encode() for arg in args]
    assert offset == len(frame)


def test_request_length_counts_utf8_bytes():
    frame = encode_request(["set", "key", "café"])
    expected = ["set".encode(), "key".encode(), "café".encode()]
    offset = 8
    for raw in expected:
        length = struct.unpack_from("<I", frame, offset)[0]
        assert length == len(raw)
        offset += 4
        assert frame[offset:offset + length] == raw
        offset += length
    assert offset == len(frame)
    assert struct.unpack_from("<I", frame)[0] == len(frame) - 4


def test_oversized_request_is_rejected():
    with pytest.raises(ValueError):
        encode_request(["set", "key", "x" * (K_MAX_MSG + 1)])


@pytest.mark.parametrize(
    "raw,expected",
    [
        (b"\x00", None),
        (b"\x03" + struct.pack("<q", -123), -123),
        (b"\x03" + struct.pack("<q", 2**40), 2**40),
        (b"\x04" + struct.pack("<d", 2.5), 2.5),
    ],
)
def test_decode_scalar_response(raw, expected):
    value, consumed = decode_response(raw)
    assert value == expected
    assert consumed == len(raw)


def test_decode_string_response():
    encoded = "café".encode()
    raw = b"\x02" + struct.pack("<I", len(encoded)) + encoded
    value, consumed = decode_response(raw)
    if isinstance(value, bytes):
        value = value.decode()
    assert value == "café"
    assert consumed == len(raw)


def test_decode_array_response():
    raw = (
        b"\x05" + struct.pack("<I", 3)
        + b"\x00"
        + b"\x03" + struct.pack("<q", 7)
        + b"\x04" + struct.pack("<d", 1.5)
    )
    value, consumed = decode_response(raw)
    assert value == [None, 7, 1.5]
    assert consumed == len(raw)


@pytest.mark.parametrize("value", [None, False, 0, "", [], {}, [1, "hello", True], {"x": [1, None]}])
def test_serialization_preserves_json_values(value):
    result = deserialize(serialize(value))
    assert result == value
    assert type(result) is type(value)


def test_serialization_handles_common_database_types():
    uid = uuid4()
    day = date(2026, 12, 24)
    timestamp = datetime(2026, 12, 24, 12, 30, tzinfo=timezone.utc)
    result = deserialize(serialize({"id": uid, "date": day, "timestamp": timestamp}))
    assert str(result["id"]) == str(uid)
    assert str(result["date"]) == day.isoformat()
    restored = result["timestamp"]
    if isinstance(restored, str):
        restored = datetime.fromisoformat(restored)
    assert restored == timestamp


@pytest.fixture
def fake_pool(monkeypatch):
    module = importlib.import_module(ConnectionPool.__module__)
    instances = []

    def make_client(*args, **kwargs):
        client = Mock(spec=["sock", "close", "execute"])
        client.sock = object()

        def close():
            client.sock = None

        client.close.side_effect = close
        instances.append(client)
        return client

    factory = Mock(side_effect=make_client)
    monkeypatch.setattr(module, "CacheXClient", factory)

    pool = ConnectionPool(max_connections=1, timeout=0.5, wait_timeout=0.05)
    try:
        yield pool, instances, factory
    finally:
        pool.close()


def test_pool_is_lazy_and_reuses_healthy_connection(fake_pool):
    pool, instances, factory = fake_pool
    factory.assert_not_called()

    with pool.connection() as first:
        assert pool.total_connections == 1

    assert len(pool.available) == 1
    with pool.connection() as second:
        assert first is second

    assert len(instances) == 1


def test_pool_exhaustion_raises_timeout(fake_pool):
    pool, _, factory = fake_pool
    with pool.connection():
        with pytest.raises(TimeoutError):
            pool.acquire()
    assert factory.call_count == 1


def test_pool_discards_broken_connection(fake_pool):
    pool, instances, _ = fake_pool
    with pool.connection() as first:
        first.sock = None

    assert pool.total_connections == 0
    assert len(pool.available) == 0

    with pool.connection() as replacement:
        assert replacement is not first
    assert len(instances) == 2


def test_pool_connection_failure_releases_capacity(fake_pool):
    pool, _, factory = fake_pool
    factory.side_effect = ConnectionRefusedError("test peer unavailable")

    with pytest.raises(ConnectionRefusedError):
        pool.acquire()

    assert pool.total_connections == 0
    assert len(pool.available) == 0


def test_pool_close_discards_idle_clients(fake_pool):
    pool, _, _ = fake_pool
    with pool.connection() as first:
        pass

    pool.close()
    assert pool.closed
    assert pool.total_connections == 0
    assert len(pool.available) == 0
    assert first.sock is None

    with pytest.raises(RuntimeError):
        pool.acquire()


def test_pool_set_serializes_and_sets_ttl(fake_pool):
    pool, _, _ = fake_pool
    value = {"title": "test", "done": False}
    with pool.connection() as client:
        client.execute.return_value = None

    pool.set("key", value, ttl_ms=15000)
    calls = client.execute.call_args_list
    assert len(calls) == 2
    assert calls[0].args[:2] == ("set", "key")
    assert deserialize(calls[0].args[2]) == value
    assert calls[1].args[:2] == ("pexpire", "key")
    assert str(calls[1].args[2]) == "15000"


def test_pool_get_deserializes_and_preserves_cache_miss(fake_pool):
    pool, _, _ = fake_pool

    with pool.connection() as client:
        client.execute.side_effect = [serialize({"items": []}), None]

    assert pool.get("key") == {"items": []}
    assert pool.get("missing") is None


@pytest.mark.parametrize("ttl", [0, -1])
def test_pool_rejects_nonpositive_ttl(fake_pool, ttl):
    pool, _, factory = fake_pool
    with pytest.raises(ValueError):
        pool.set("key", "value", ttl_ms=ttl)
    factory.assert_not_called()


@pytest.mark.parametrize("value", [0, False, "", [], {}])
def test_safe_get_preserves_falsey_cache_hits(value):
    cache = Mock()
    cache.get.return_value = value
    assert safe_get("key", cache) == value


@pytest.mark.parametrize("error", [
    ConnectionRefusedError("offline"),
    TimeoutError("timeout"),
    EOFError("closed"),
    ValueError("invalid frame"),
])
def test_safe_helpers_handle_expected_cache_failures(error):
    cache = Mock()
    cache.get.side_effect = error
    cache.set.side_effect = error
    cache.delete.side_effect = error

    assert safe_get("key", cache) is None
    assert safe_set("key", {"test": True}, cache) is False
    assert safe_delete("key", cache) is False
