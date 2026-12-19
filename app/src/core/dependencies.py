from fastapi import Request, Depends, HTTPException
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from ..service import userService as service
from .security import verify_access_token
from uuid import UUID
from datetime import datetime
from src.core.cacheHelpers import cached_lookup


bearer_scheme = HTTPBearer()

def get_cache(request: Request):
    return request.app.state.cache

def get_current_user(req: Request):

    token = req.cookies.get("access_token")

    if not token:
        raise HTTPException(401, "Not authenticated")

    user_id = verify_access_token(token)

    if user_id is None:
        raise HTTPException(401, "Invalid or expired token")

    # Keep database validation for write operations.
    cache = get_cache(req) if req.method == "GET" else None

    user = cached_lookup(
        cache,
        f"user:{user_id}",
        lambda: service.getUserById(user_id)
    )

    if user is None:
        raise HTTPException(401, "User not found")

    if not user[4]:
        raise HTTPException(403, "Account is inactive")

    # Restore types changed by JSON serialization.
    user = list(user)

    user[0] = UUID(str(user[0]))

    if isinstance(user[5], str):
        user[5] = datetime.fromisoformat(user[5])

    return tuple(user)



