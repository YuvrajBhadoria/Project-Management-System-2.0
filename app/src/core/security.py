import os
import jwt

from jwt.exceptions import InvalidTokenError
from datetime import datetime, timedelta, timezone
from dotenv import load_dotenv

load_dotenv()

SECRET_KEY = os.getenv("JWT_SECRET_KEY")

if not SECRET_KEY:
    raise RuntimeError("JWT_SECRET_KEY is not configured")

ALGORITHM = "HS256"
ACCESS_TOKEN_EXPIRE_MINUTES = 30


COOKIE_NAME = "access_token"
COOKIE_HTTP_ONLY = True
COOKIE_SECURE = False  # True in production with HTTPS
COOKIE_SAMESITE = "lax"
COOKIE_MAX_AGE = ACCESS_TOKEN_EXPIRE_MINUTES * 60

def create_access_token(user_id: str):

    expire = datetime.now(timezone.utc) + timedelta(
        minutes=ACCESS_TOKEN_EXPIRE_MINUTES
    )

    payload = {
        "sub": user_id,
        "exp": expire
    }

    token = jwt.encode(
        payload,
        SECRET_KEY,
        algorithm=ALGORITHM
    )

    return token

def verify_access_token(token: str,include_expiration=False):
    try: 
        payload = jwt.decode(
                token,
                SECRET_KEY,
                algorithms=[ALGORITHM],
                options ={
                    "require": ["sub", "exp"],
                }
            )
        
        user_id = payload.get("sub")
        
        if user_id is None:
            return None

        if include_expiration:
            return user_id, int(payload["exp"])
        
        return user_id

    except InvalidTokenError,ValueError,TypeError,OverflowError:
         return None