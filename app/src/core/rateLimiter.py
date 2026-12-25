import logging
from uuid import UUID
import os
from fastapi import Request
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool

from src.cacheX.protocol import CacheXError
from src.core.security import verify_access_token

logger = logging.getLogger(__name__)

RATE_LIMIT = 100
WINDOW_MS = 60000


def get_client_identifier(request: Request):

    token = request.cookies.get("access_token")

    if token:
        user_id = verify_access_token(token)

        if user_id is not None:
            try:
                return f"user:{UUID(str(user_id))}"
            except (ValueError, TypeError):
                pass

    ip = request.client.host if request.client else "unknown"

    return f"ip:{ip}"


async def safe_incr(cache, key, ttl_ms):

    if cache is None:
        return None

    increment = getattr(cache, "incr", None)

    if increment is None:
        return None

    try:
        return await run_in_threadpool(
            increment,
            key,
            ttl_ms
        )

    except (OSError, EOFError, ValueError, CacheXError, RuntimeError) as e:
        logger.warning(
            f"Rate limiter unavailable for {key}: {e}"
        )

        return None


async def rate_limit_middleware(request: Request, call_next):

    if os.getenv("RATE_LIMIT_ENABLED", "true").lower() == "false":
        return await call_next(request)
    
    cache = getattr(request.app.state, "cache", None)

    identifier = get_client_identifier(request)

    key = f"rate_limit:{identifier}"

    count = await safe_incr(cache, key, WINDOW_MS)

    # Fail-open if CacheX is unavailable.
    if count is None:
        return await call_next(request)

    # Reject requests exceeding the limit.
    if count > RATE_LIMIT:

        return JSONResponse(
            status_code=429,
            content={
                "detail": "Too many requests. Please try again later."
            },
            headers={
                "Retry-After": str(WINDOW_MS // 1000)
            }
        )

    return await call_next(request)