from fastapi import Request, Depends, HTTPException,WebSocket, WebSocketException, status
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from ..service import userService as service
from .security import verify_access_token
from uuid import UUID
from datetime import datetime
from src.core.cacheHelpers import cached_lookup


ALLOWED_WS_ORIGINS = {
    "http://localhost:8000",
    "http://127.0.0.1:8000",
    "http://localhost:8001",
    "http://127.0.0.1:8001"
}

bearer_scheme = HTTPBearer()

def get_cache(request: Request):
    return request.app.state.cache

def authenticate_user(token, cache=None,include_expiration=False):

    if not token:
        raise HTTPException(401, "Not authenticated")

    verified = verify_access_token(token,
                                   include_expiration=include_expiration)

    if verified is None:
        raise HTTPException(401, "Invalid or expired token")
    
    expiration = None
    
    if include_expiration:
        user_id, expiration = verified
    else:
        user_id = verified
        
    user = cached_lookup(
        cache,
        f"user:{user_id}",
        lambda: service.getUserById(user_id)
    )

    if user is None:
        raise HTTPException(401, "User not found")

    if not user[4]:
        raise HTTPException(403, "Account is inactive")

    user = list(user)

    user[0] = UUID(str(user[0]))

    if isinstance(user[5], str):
        user[5] = datetime.fromisoformat(user[5])

    user = tuple(user)
    
    if include_expiration:
        return user, expiration
    
    return user


def get_current_user(req: Request):

    token = req.cookies.get("access_token")

    cache = get_cache(req) if req.method == "GET" else None

    return authenticate_user(token, cache)


def get_current_websocket_user(websocket: WebSocket):

    origin = websocket.headers.get("origin")

    print(f"[WS] Origin: {origin}", flush=True)

    if origin not in ALLOWED_WS_ORIGINS:
        print("[WS] Rejected: Origin not allowed", flush=True)

        raise WebSocketException(
            code=status.WS_1008_POLICY_VIOLATION
        )

    token = websocket.cookies.get("access_token")

    print(f"[WS] Cookie present: {bool(token)}", flush=True)

    try:
        user, expiration = authenticate_user(
            token,
            cache=None,
            include_expiration=True,
        )

        print("[WS] Authentication successful", flush=True)

        return user, expiration

    except HTTPException as e:

        print(
            f"[WS] Authentication failed: {e.detail}",
            flush=True
        )

        raise WebSocketException(
            code=status.WS_1008_POLICY_VIOLATION,
            reason=str(e.detail)
        ) from e