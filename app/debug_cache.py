import os
from uuid import uuid4

from dotenv import load_dotenv
from src.cacheX.pool import ConnectionPool

load_dotenv()

cache = ConnectionPool(
    host=os.getenv("CACHEX_HOST", "127.0.0.1"),
    port=int(os.getenv("CACHEX_PORT", "1234"))
)

key = f"debug:{uuid4()}"
value = {"message": "CacheX is working"}

try:
    cache.set(key, value, ttl_ms=30000)

    result = cache.get(key)

    print("Stored value:", result)
    print("Remaining TTL:", cache.ttl(key))

    assert result == value

    print("CACHE STORAGE TEST PASSED")

finally:
    try:
        cache.delete(key)
    finally:
        cache.close()