import logging
from src.cacheX.protocol import CacheXError 

logger = logging.getLogger(__name__)

def safe_get(key,cache):
    try:
        return cache.get( key)
    
    except (OSError, EOFError, ValueError,CacheXError) as e:
        logger.error(f"Cache error while getting key {key}: {e}")
        return None
    
def safe_set(key, value, cache, ttl_ms=None):
    try:
        cache.set( key, value, ttl_ms=ttl_ms)
        return True
    except (OSError, EOFError, ValueError,CacheXError) as e:
        logger.error(f"Cache error while setting key {key}: {e}")
        return False

def safe_delete(key, cache):
    try:
        cache.delete(key)
        return True
    except (OSError, EOFError, ValueError,CacheXError) as e:
        logger.error(f"Cache error while deleting key {key}: {e}")
        return False
