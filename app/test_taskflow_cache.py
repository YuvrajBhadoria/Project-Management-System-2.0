"""Phase 7.4 smoke test. Run from TaskFlow's app directory:

    python -m src.test_taskflow_cache

Start PostgreSQL and CacheX before running this test.
Requires httpx for FastAPI's TestClient.
"""

from unittest.mock import patch
from uuid import uuid4

from fastapi.testclient import TestClient

from src.main import app
from src.cacheX.pool import ConnectionPool
from src.core.dependencies import get_current_user
from src.service import taskService


def test_cache_integration():
    key = f"taskflow:smoke-test:{uuid4()}"
    value = "cachex-is-working"
    task_id = uuid4()
    user_id = uuid4()

    # Entering the context runs FastAPI's startup lifespan.
    with TestClient(app) as http:
        cache = app.state.cache
        assert isinstance(cache, ConnectionPool)
        assert not cache.closed
        print("PASS: FastAPI initialized the CacheX pool")

        # Use the real pool, socket, protocol and CacheX server.
        try:
            cache.set(key, value)
            assert cache.get(key) == value
            cache.delete(key)
            assert cache.get(key) is None
        finally:
            # Only remove the unique key created for this test.
            cache.delete(key)

        print("PASS: CacheX SET, GET, DEL and missing-key response")

        # Supply a fake authenticated user and mock the service so that
        # no actual tasks or users have to be created in PostgreSQL.
        with patch.dict(app.dependency_overrides, {
            get_current_user: lambda: (user_id,)
        }):
            with patch.object(
                taskService,
                "getTaskDetails",
                autospec=True,
                return_value={"id": str(task_id)}
            ) as service:
                response = http.get(f"/tasks/{task_id}")

                assert response.status_code == 200, response.text
                assert response.json() == {"id": str(task_id)}
                service.assert_called_once_with(task_id, user_id, cache)

        print("PASS: GET /tasks/{task_id} received the shared pool")

    # Exiting the context runs FastAPI's shutdown lifespan.
    assert cache.closed
    print("PASS: FastAPI closed the CacheX pool")
    print("Phase 7.4 integration checks passed.")


if __name__ == "__main__":
    test_cache_integration()