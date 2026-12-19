from cacheX.client import CacheXClient

cache = CacheXClient()

try:
    cache.set("name", "Yuvraj")

    print(cache.get("name"))

    cache.set("city", "Bangalore")

    print(cache.get("city"))

    cache.delete("name")

    print(cache.get("name"))

finally:
    cache.close()