import logging
from src.cacheX.protocol import CacheXError 

logger = logging.getLogger(__name__)

def safe_get(key,cache):
    if cache is None:
        return None
    try:
        
        return cache.get( key)
    
    except (OSError, EOFError, ValueError,CacheXError) as e:
        logger.error(f"Cache error while getting key {key}: {e}")
        return None
    
def safe_set(key, value, cache, ttl_ms=None):
    if cache is None:
            return None
    
    try:
        cache.set( key, value, ttl_ms=ttl_ms)
        return True
    except (OSError, EOFError, ValueError,CacheXError) as e:
        logger.error(f"Cache error while setting key {key}: {e}")
        return False

def safe_delete(key, cache):
    if cache is None:
            return None
    try:
        cache.delete(key)
        return True
    except (OSError, EOFError, ValueError,CacheXError) as e:
        logger.error(f"Cache error while deleting key {key}: {e}")
        return False

def cached_lookup(cache, key, loader, ttl_ms=5000):

    if cache is None:
        return loader()

    cached = safe_get(key, cache)

    if isinstance(cached, dict) and "value" in cached:
        return cached["value"]

    value = loader()

    safe_set(key, {"value": value}, cache, ttl_ms=ttl_ms)

    return value