"""TaskFlow integration tests using a real, disposable PostgreSQL database.

Run from app with DATABASE_URL pointing to taskflow_test.
The FastAPI lifespan is deliberately not started: the real database pool is
opened here, CacheX is disabled, and no notification consumers are started.
Test-created users, projects, tasks and reports are retained in taskflow_test.
Do not run a worker, Beat, or publisher against this database during this suite.
"""

import os
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from threading import Barrier
from types import SimpleNamespace
from uuid import UUID, uuid4

import psycopg
import pytest
from fastapi.testclient import TestClient
from psycopg.conninfo import conninfo_to_dict
from psycopg.rows import dict_row


def require_test_database():
    if os.getenv("TASKFLOW_RUN_INTEGRATION") != "1":
        pytest.skip("Set TASKFLOW_RUN_INTEGRATION=1 to opt into live database tests")
    url = os.environ.get("DATABASE_URL")
    if not url:
        pytest.fail("DATABASE_URL must explicitly identify taskflow_test")
    if conninfo_to_dict(url).get("dbname") != "taskflow_test":
        pytest.fail("Refusing to run: DATABASE_URL must target taskflow_test")
    with psycopg.connect(url, connect_timeout=5) as conn:
        actual = conn.execute("SELECT current_database()").fetchone()[0]
        if actual != "taskflow_test":
            pytest.fail("Refusing to run against a database other than taskflow_test")
    return url


@pytest.fixture(scope="module")
def database():
    require_test_database()
    # Configure before importing the application. No real cache is used.
    os.environ["CACHE_ENABLED"] = "false"
    from src.data.database import pool

    if conninfo_to_dict(pool.conninfo).get("dbname") != "taskflow_test":
        pytest.fail("Application connection pool is not configured for taskflow_test")
    pool.open(wait=True)
    try:
        with pool.connection() as conn:
            actual = conn.execute("SELECT current_database()").fetchone()[0]
            if actual != "taskflow_test":
                pytest.fail("Application pool connected to the wrong database")
        yield pool
    finally:
        pool.close()


def sql(pool, query, params=()):
    with pool.connection() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute(query, params)
            return cur.fetchall() if cur.description else []


def ok(response, expected=(200, 201, 202, 204)):
    assert response.status_code in expected, (
        f"{response.request.method} {response.request.url.path}: "
        f"HTTP {response.status_code}. Response: {response.text[:400]}"
    )
    return response


def request_payload(client, path, values):
    """Choose only fields declared by the current API request model."""
    spec = client.get("/openapi.json").json()
    operation = spec["paths"][path]["post"]
    content = operation["requestBody"]["content"]
    content_type = next(
        (kind for kind in ("application/json", "application/x-www-form-urlencoded")
         if kind in content),
        None,
    )
    assert content_type, f"Unsupported request body for {path}"
    schema = content[content_type]["schema"]
    while "$ref" in schema:
        schema = spec["components"]["schemas"][schema["$ref"].split("/")[-1]]
    fields = schema.get("properties", {})
    if not fields:
        return content_type, values
    payload = {key: val for key, val in values.items() if key in fields}
    missing = set(schema.get("required", [])) - set(payload)
    assert not missing, f"{path}: fixture needs required fields {sorted(missing)}"
    return content_type, payload


def post_model(client, path, values):
    content_type, data = request_payload(client, path, values)
    return client.post(path, **({"json": data} if content_type == "application/json" else {"data": data}))


@pytest.fixture(scope="module")
def clients(database):
    from src.main import app
    # Instantiate without entering the TestClient lifespan context. That
    # prevents starting RabbitMQ consumers or the normal database/cache pools.
    app.state.cache = None
    a = TestClient(app, base_url="http://127.0.0.1:8000")
    b = TestClient(app, base_url="http://127.0.0.1:8000")
    anon = TestClient(app, base_url="http://127.0.0.1:8000")
    try:
        yield SimpleNamespace(owner=a, outsider=b, anon=anon)
    finally:
        a.close()
        b.close()
        anon.close()


def register_and_login(client, pool):
    suffix = uuid4().hex[:12]
    username = "tf_" + suffix
    email = username + "@example.com"
    password = "TfTest_" + uuid4().hex + "!"
    data = {
        "username": username,
        "email": email,
        "password": password,
        "full_name": "TaskFlow Integration Test",
        "name": "TaskFlow Integration Test",
    }
    ok(post_model(client, "/register", data))
    ok(post_model(client, "/login", data))
    assert client.cookies.get("access_token"), "Login did not return the access_token cookie"
    rows = sql(pool, "SELECT id FROM users WHERE username = %s", (username,))
    assert len(rows) == 1
    return SimpleNamespace(id=rows[0]["id"], username=username)


@pytest.fixture(scope="module")
def seeded(clients, database):
    owner = register_and_login(clients.owner, database)
    outsider = register_and_login(clients.outsider, database)
    suffix = uuid4().hex[:12]
    name = "Integration " + suffix
    slug = "integration-" + suffix
    ok(post_model(clients.owner, "/organizations", {"name": name, "slug": slug}))
    organization = sql(database, "SELECT id, slug FROM organizations WHERE name = %s", (name,))
    assert len(organization) == 1
    org_id, org_slug = organization[0]["id"], organization[0]["slug"]

    project_name = "Project " + suffix
    # The concrete route uses the organization slug.
    ok(clients.owner.post(f"/organizations/{org_slug}/projects", json={
        "name": project_name, "description": "Integration tests", "team_id": None,
    }))
    project = sql(database,
                  "SELECT id FROM projects WHERE organization_id = %s AND name = %s",
                  (org_id, project_name))
    assert len(project) == 1
    return SimpleNamespace(owner=owner, outsider=outsider, organization_id=org_id,
                           project_id=project[0]["id"])


def new_task(client, database, project_id):
    title = "Task " + uuid4().hex[:12]
    ok(client.post(f"/projects/{project_id}/tasks", json={
        "title": title, "description": "Integration test",
        "due_date": (date.today() + timedelta(days=1)).isoformat(),
    }))
    rows = sql(database, "SELECT id FROM task_model WHERE project_id = %s AND title = %s",
               (project_id, title))
    assert len(rows) == 1
    return rows[0]["id"], title


@pytest.fixture(scope="module")
def sample_task(clients, seeded, database):
    task_id, title = new_task(clients.owner, database, seeded.project_id)
    return SimpleNamespace(id=task_id, title=title)


def test_required_database_schema(database):
    rows = sql(database, "SELECT tablename FROM pg_tables WHERE schemaname = 'public'")
    tables = {r["tablename"] for r in rows}
    required = {"users", "organizations", "organization_members", "projects",
                "task_model", "project_reports", "outbox_events", "notifications"}
    assert required <= tables, f"Missing tables: {required - tables}"


def test_registration_login_and_current_user(clients, seeded):
    ok(clients.owner.get("/users/me"))
    assert seeded.owner.id != seeded.outsider.id


def test_authenticated_task_creation_and_retrieval(clients, seeded, sample_task):
    response = ok(clients.owner.get(f"/tasks/{sample_task.id}"))
    assert sample_task.title in response.text


def test_unauthenticated_request_rejected(clients, sample_task):
    response = clients.anon.get(f"/tasks/{sample_task.id}")
    assert response.status_code == 401


def test_unrelated_user_cannot_access_task(clients, sample_task):
    response = clients.outsider.get(f"/tasks/{sample_task.id}")
    assert response.status_code == 403


def test_unrelated_user_cannot_edit_task(clients, database, sample_task):
    response = clients.outsider.patch(f"/tasks/{sample_task.id}", json={"title": "Denied"})
    assert response.status_code == 403
    row = sql(database, "SELECT title FROM task_model WHERE id = %s", (sample_task.id,))
    assert row[0]["title"] != "Denied"


def test_past_due_date_is_rejected(clients, seeded):
    response = clients.owner.post(f"/projects/{seeded.project_id}/tasks", json={
        "title": "Past task", "due_date": (date.today() - timedelta(days=1)).isoformat(),
    })
    assert response.status_code == 400


def test_task_update_commits_to_database(clients, seeded, database):
    task_id, _ = new_task(clients.owner, database, seeded.project_id)
    new_title = "Updated " + uuid4().hex[:10]
    ok(clients.owner.patch(f"/tasks/{task_id}", json={"title": new_title}))
    rows = sql(database, "SELECT title FROM task_model WHERE id = %s", (task_id,))
    assert rows[0]["title"] == new_title
    assert new_title in ok(clients.owner.get(f"/tasks/{task_id}")).text


def test_task_list_and_pagination(clients, seeded, sample_task):
    response = ok(clients.owner.get(f"/projects/{seeded.project_id}/tasks",
                                    params={"page": 1, "limit": 100}))
    assert str(sample_task.id) in response.text
    ok(clients.owner.get(f"/projects/{seeded.project_id}/tasks",
                         params={"page": 1, "limit": 1}))


def test_report_request_creates_durable_outbox_event(clients, seeded, database):
    result = ok(clients.owner.post(f"/projects/{seeded.project_id}/reports")).json()
    report_id = UUID(str(result["report_id"]))
    rows = sql(database, """
        SELECT r.id, r.status, e.id AS event_id, e.published_at
        FROM project_reports r
        JOIN outbox_events e ON e.event_type = 'report.requested'
          AND e.payload->>'report_id' = r.id::text
        WHERE r.id = %s
    """, (report_id,))
    assert len(rows) == 1
    assert rows[0]["status"] == "pending"
    assert rows[0]["published_at"] is None


def test_atomic_report_claim_and_fencing(clients, seeded, database):
    from src.data import reportData

    result = ok(clients.owner.post(f"/projects/{seeded.project_id}/reports")).json()
    report_id = str(UUID(str(result["report_id"])))
    barrier = Barrier(2)

    def claim():
        barrier.wait(timeout=5)
        return reportData.claimReport(report_id)

    with ThreadPoolExecutor(max_workers=2) as executor:
        first, second = executor.submit(claim), executor.submit(claim)
        results = [first.result(timeout=10), second.result(timeout=10)]
    winners = [row for row in results if row is not None]
    assert len(winners) == 1, "Exactly one worker should claim a pending report"
    attempt = winners[0]["attempts"]

    report = {"total_tasks": 1, "completed_tasks": 0}
    assert reportData.completeReport(report_id, attempt + 1, report) is None
    assert reportData.completeReport(report_id, attempt, report) is not None
    rows = sql(database, "SELECT status, result FROM project_reports WHERE id = %s",
               (report_id,))
    assert rows[0]["status"] == "completed"
    assert rows[0]["result"] == report


def test_notification_and_outbox_are_atomic_and_deduplicated(database, seeded, sample_task):
    from src.data import notificationData

    # Real SQL, same transaction, guaranteed rollback at the end of the test.
    with database.connection() as conn:
        with conn.transaction(force_rollback=True):
            message = "Integration notification " + uuid4().hex
            first = notificationData.createNotification(
                conn, sample_task.id, seeded.owner.id, "deadline", message
            )
            second = notificationData.createNotification(
                conn, sample_task.id, seeded.owner.id, "deadline", message
            )
            assert first is not None
            assert second is None
            with conn.cursor(row_factory=dict_row) as cur:
                cur.execute("SELECT id FROM notifications WHERE task_id = %s AND user_id = %s",
                            (sample_task.id, seeded.owner.id))
                notifications = cur.fetchall()
                assert len(notifications) == 1
                notification_id = notifications[0]["id"]
                cur.execute("""SELECT id FROM outbox_events
                    WHERE event_type = 'notification.created'
                    AND payload->>'notification_id' = %s""", (str(notification_id),))
                assert len(cur.fetchall()) == 1
    assert not sql(database, "SELECT id FROM notifications WHERE id = %s", (notification_id,))
    assert not sql(database, """SELECT id FROM outbox_events
        WHERE event_type = 'notification.created'
          AND payload->>'notification_id' = %s""", (str(notification_id),))
