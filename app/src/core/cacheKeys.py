from uuid import uuid4
from src.cacheX.protocol import CacheXError
from src.core.cacheHelpers import safe_get, safe_set
import logging

logger = logging.getLogger(__name__)


def get_project_tasks_version(cache, project_id):
    if cache is None:
        return None

    key = f"project:{project_id}:tasks:version"

    try:
        version = safe_get( key,cache) 
        return version if version is not None else "initial" 
    
    except (OSError, EOFError, ValueError,CacheXError) as e:
        logger.error(f"Cache error while getting key {key}: {e}")
        return None


def invalidate_project_tasks(cache, project_id):

    key = f"project:{project_id}:tasks:version"

    safe_set(key, str(uuid4()), cache)