"""TaskFlow Phase 10.1: authentication unit tests.

Place in app/tests/unit/test_authentication.py.
Run from app: python -m pytest tests/unit/test_authentication.py -v

No real database, CacheX, broker, or worker is needed. The application
must still be importable with its normal local configuration.
"""

import importlib
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import Mock
from uuid import uuid4

import jwt
import pytest
from fastapi import HTTPException, WebSocketException

from src.core import dependencies as deps


@pytest.fixture
def auth_context(monkeypatch):
    # Patch the actual JWT utility module, without using a production key.
    jwt_module = importlib.import_module(deps.verify_access_token.__module__)
    secret = "taskflow-unit-test-only-secret-at-least-32-bytes"
    monkeypatch.setattr(jwt_module, "SECRET_KEY", secret)
    monkeypatch.setattr(jwt_module, "ALGORITHM", "HS256")

    user_id = uuid4()
    created = datetime.now(timezone.utc).replace(microsecond=0)
    # authenticate_user reads indices 0, 4, and 5 from the user row.
    user = (str(user_id), "test_user", "test@example.invalid",
            "unused", True, created.isoformat())
    lookup = Mock(return_value=user)
    monkeypatch.setattr(deps, "cached_lookup", lookup)
    expiration = int(datetime.now(timezone.utc).timestamp()) + 300

    def token(**overrides):
        claims = {"sub": str(user_id), "exp": expiration}
        claims.update(overrides)
        return jwt.encode(claims, secret, algorithm="HS256")

    return SimpleNamespace(
        token=token, user_id=user_id, created=created, lookup=lookup,
        user=user, expiration=expiration, secret=secret,
    )


def test_valid_token_returns_user_id(auth_context):
    assert deps.verify_access_token(auth_context.token()) == str(auth_context.user_id)


def test_valid_token_can_return_verified_expiration(auth_context):
    result = deps.verify_access_token(
        auth_context.token(), include_expiration=True
    )
    assert result == (str(auth_context.user_id), auth_context.expiration)


def test_expired_token_is_rejected(auth_context):
    token = auth_context.token(exp=1)
    assert deps.verify_access_token(token) is None


def test_invalid_signature_is_rejected(auth_context):
    token = jwt.encode(
        {"sub": str(auth_context.user_id), "exp": auth_context.expiration},
        "different-test-only-signing-secret-at-least-32-bytes",
        algorithm="HS256",
    )
    assert deps.verify_access_token(token) is None


@pytest.mark.parametrize("missing_claim", ["exp", "sub"])
def test_required_claim_is_rejected_when_absent(auth_context, missing_claim):
    claims = {"sub": str(auth_context.user_id), "exp": auth_context.expiration}
    del claims[missing_claim]
    token = jwt.encode(claims, auth_context.secret, algorithm="HS256")
    assert deps.verify_access_token(token) is None


def test_missing_token_does_not_query_user_data(auth_context):
    with pytest.raises(HTTPException) as exc:
        deps.authenticate_user(None)
    assert exc.value.status_code == 401
    auth_context.lookup.assert_not_called()


@pytest.mark.parametrize("kind", ["expired", "malformed"])
def test_invalid_token_does_not_query_user_data(auth_context, kind):
    token = auth_context.token(exp=1) if kind == "expired" else "not-a-jwt"
    with pytest.raises(HTTPException) as exc:
        deps.authenticate_user(token)
    assert exc.value.status_code == 401
    auth_context.lookup.assert_not_called()


def test_http_authentication_preserves_original_return_type(auth_context):
    result = deps.authenticate_user(auth_context.token(), cache=None)
    assert isinstance(result, tuple)
    assert result[0] == auth_context.user_id
    assert result[5] == auth_context.created


def test_websocket_authentication_can_return_expiration(auth_context):
    user, expiration = deps.authenticate_user(
        auth_context.token(), cache=None, include_expiration=True
    )
    assert user[0] == auth_context.user_id
    assert expiration == auth_context.expiration


def test_nonexistent_account_is_rejected(auth_context):
    auth_context.lookup.return_value = None
    with pytest.raises(HTTPException) as exc:
        deps.authenticate_user(auth_context.token())
    assert exc.value.status_code == 401


def test_inactive_account_is_rejected(auth_context):
    row = list(auth_context.user)
    row[4] = False
    auth_context.lookup.return_value = tuple(row)
    with pytest.raises(HTTPException) as exc:
        deps.authenticate_user(auth_context.token())
    assert exc.value.status_code == 403


@pytest.fixture
def allowed_origin(monkeypatch):
    origin = "http://127.0.0.1:8000"
    monkeypatch.setattr(deps, "ALLOWED_WS_ORIGINS", {origin})
    return origin


def test_websocket_rejects_untrusted_origin(auth_context, allowed_origin):
    ws = SimpleNamespace(
        headers={"origin": "https://untrusted.example.invalid"},
        cookies={"access_token": auth_context.token()},
    )
    with pytest.raises(WebSocketException) as exc:
        deps.get_current_websocket_user(ws)
    assert exc.value.code == 1008
    auth_context.lookup.assert_not_called()


def test_websocket_rejects_missing_cookie(auth_context, allowed_origin):
    ws = SimpleNamespace(headers={"origin": allowed_origin}, cookies={})
    with pytest.raises(WebSocketException) as exc:
        deps.get_current_websocket_user(ws)
    assert exc.value.code == 1008
    auth_context.lookup.assert_not_called()


def test_websocket_rejects_expired_token(auth_context, allowed_origin):
    ws = SimpleNamespace(
        headers={"origin": allowed_origin},
        cookies={"access_token": auth_context.token(exp=1)},
    )
    with pytest.raises(WebSocketException) as exc:
        deps.get_current_websocket_user(ws)
    assert exc.value.code == 1008
    auth_context.lookup.assert_not_called()


def test_websocket_accepts_valid_session(auth_context, allowed_origin):
    ws = SimpleNamespace(
        headers={"origin": allowed_origin},
        cookies={"access_token": auth_context.token()},
    )
    user, expiration = deps.get_current_websocket_user(ws)
    assert user[0] == auth_context.user_id
    assert expiration == auth_context.expiration
    assert auth_context.lookup.call_args.args[0] is None
