"""TaskFlow live E2E tests (Linux/WSL).

Place in app/Tests/e2e/. Reuses the already-passing API integration fixture
from Tests/integration/test_postgres_api.py. No development services are stopped.
Required: PostgreSQL taskflow_test, local RabbitMQ vhost taskflow_test, websockets.
Starts two isolated API processes, one Celery worker, and one outbox publisher.
"""

import os
import json
import signal
import socket
import subprocess
import sys
import time
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import unquote, urlsplit
from uuid import uuid4

import httpx
import pytest
from psycopg.conninfo import conninfo_to_dict

# Reuse the user's already-passing data-creation helpers rather than guessing
# their registration, organization and project request schemas again.
INTEGRATION = Path(__file__).resolve().parent.parent / "integration"
if not (INTEGRATION / "test_postgres_api.py").is_file():
    raise RuntimeError("Keep Tests/integration/test_postgres_api.py with the E2E suite")
sys.path.insert(0, str(INTEGRATION))
from test_postgres_api import seeded, new_task, sql, ok  # noqa: E402


def broker_vhost(url):
    return unquote(urlsplit(url).path.lstrip("/"))


def preflight():
    import psycopg
    if os.getenv("TASKFLOW_RUN_E2E") != "1":
        pytest.skip("Set TASKFLOW_RUN_E2E=1 to opt into live E2E tests")
    url = os.environ.get("DATABASE_URL", "")
    if not url or conninfo_to_dict(url).get("dbname") != "taskflow_test":
        pytest.fail("DATABASE_URL must explicitly target taskflow_test")
    with psycopg.connect(url, connect_timeout=5) as conn:
        if conn.execute("SELECT current_database()").fetchone()[0] != "taskflow_test":
            pytest.fail("Wrong PostgreSQL database")
    broker = os.environ.get("RABBITMQ_URL", "")
    if not broker or broker_vhost(broker) != "taskflow_test":
        pytest.fail("RABBITMQ_URL must explicitly target the taskflow_test vhost")
    if urlsplit(broker).hostname not in {"127.0.0.1", "localhost", "::1"}:
        pytest.fail("Use a local RabbitMQ broker")

    os.environ["CACHE_ENABLED"] = "false"
    from src.data.database import pool
    from src.jobs.celery_app import celery_app
    from src.jobs import notification_consumer

    if conninfo_to_dict(pool.conninfo).get("dbname") != "taskflow_test":
        pytest.fail("The application pool is not isolated")
    for connection in (celery_app.connection_for_write(), celery_app.connection_for_read()):
        if connection.virtual_host != "taskflow_test":
            pytest.fail("Celery broker config is not using RABBITMQ_URL / taskflow_test")
        if connection.hostname not in {"127.0.0.1", "localhost", "::1"}:
            pytest.fail("Celery is not configured for a local RabbitMQ broker")
    if broker_vhost(notification_consumer.RABBITMQ_URL) != "taskflow_test":
        pytest.fail("Notification consumer is not using the isolated vhost")
    if urlsplit(notification_consumer.RABBITMQ_URL).hostname not in {"127.0.0.1", "localhost", "::1"}:
        pytest.fail("Notification consumer is not using a local broker")
    with celery_app.connection_for_write(connect_timeout=5) as conn:
        conn.ensure_connection(max_retries=0)
    return pool, celery_app


def free_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


class Cluster:
    def __init__(self, logs):
        self.logs = logs
        self.processes = {}
        self.cwd = Path.cwd()
        self.node = f"taskflow-test-{uuid4().hex[:10]}@localhost"
        self.ports = {}

    def start(self, name, *args):
        filename = self.logs / f"{name}.log"
        with filename.open("w", encoding="utf-8") as output:
            proc = subprocess.Popen(
                [sys.executable, "-u", "-m", *args],
                cwd=self.cwd, env=os.environ.copy(), stdin=subprocess.DEVNULL,
                stdout=output, stderr=subprocess.STDOUT, start_new_session=True,
            )
        self.processes[name] = proc

    def check(self):
        for name, proc in self.processes.items():
            assert proc.poll() is None, (
                f"{name} exited with code {proc.returncode}; inspect {self.logs / (name + '.log')}"
            )

    def wait(self, predicate, description, timeout=60):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            self.check()
            value = predicate()
            if value:
                return value
            time.sleep(0.25)
        pytest.fail(f"Timed out: {description}; logs: {self.logs}")

    def start_api(self, name):
        port = self.ports[name] = free_port()
        self.start(name, "uvicorn", "src.main:app", "--host", "127.0.0.1",
                   "--port", str(port))
        def ready():
            try:
                return httpx.get(f"http://127.0.0.1:{port}/openapi.json",
                                 timeout=1, trust_env=False).status_code == 200
            except httpx.HTTPError:
                return False
        self.wait(ready, f"{name} startup", timeout=30)

    def stop(self, name):
        proc = self.processes.pop(name, None)
        if proc is None or proc.poll() is not None:
            return
        proc.terminate()
        try:
            proc.wait(timeout=15)
        except subprocess.TimeoutExpired:
            # Kill only the process group this test started, never system services.
            os.killpg(proc.pid, signal.SIGKILL)
            proc.wait(timeout=5)

    def close(self):
        for name in list(self.processes)[::-1]:
            self.stop(name)


@pytest.fixture(scope="module")
def cluster(tmp_path_factory):
    pool, celery_app = preflight()
    logs = tmp_path_factory.mktemp("taskflow-e2e-logs")
    c = Cluster(logs)
    pool.open(wait=True)
    try:
        with pool.connection() as conn:
            assert conn.execute("SELECT current_database()").fetchone()[0] == "taskflow_test"
        c.pool = pool
        c.start_api("api1")
        c.start_api("api2")
        c.start("worker", "celery", "-A", "src.jobs.celery_app:celery_app", "worker",
                "--loglevel=info", "--pool=prefork", "--concurrency=2",
                "--hostname", c.node)
        def worker_ready():
            try:
                return celery_app.control.inspect(
                    destination=[c.node], timeout=1
                ).ping()
            except (OSError, TimeoutError):
                return None
        c.wait(worker_ready, "Celery worker startup", timeout=45)
        c.start("publisher", "src.jobs.outbox_publisher")
        print(f"TaskFlow E2E process logs: {logs}", flush=True)
        yield c
    finally:
        c.close()
        pool.close()


@pytest.fixture(scope="module")
def database(cluster):
    # The imported, already-tested seeded fixture takes this pool.
    return cluster.pool


@pytest.fixture(scope="module")
def clients(cluster):
    base = f"http://127.0.0.1:{cluster.ports['api1']}"
    with httpx.Client(base_url=base, timeout=15, trust_env=False) as owner, \
         httpx.Client(base_url=base, timeout=15, trust_env=False) as outsider, \
         httpx.Client(base_url=base, timeout=15, trust_env=False) as anon:
        yield SimpleNamespace(owner=owner, outsider=outsider, anon=anon)


def open_socket(cluster, name, client):
    from websockets.sync.client import connect
    token = client.cookies.get("access_token")
    assert token, "Missing login cookie"
    return connect(
        f"ws://127.0.0.1:{cluster.ports[name]}/ws/notifications",
        # This is a development origin already allowed in TaskFlow.
        origin="http://127.0.0.1:8000",
        additional_headers={"Cookie": f"access_token={token}"},
        open_timeout=10, close_timeout=2,
    )


def wait_event(ws, event_id, timeout=30):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            raw = ws.recv(timeout=min(1.0, max(0.01, deadline-time.monotonic())))
        except TimeoutError:
            continue
        data = json.loads(raw)
        if data.get("event_id") == str(event_id):
            return data
    pytest.fail(f"WebSocket did not receive event {event_id}")


def probe_consumers(sockets, user_id):
    """Make sure both temporary queues are bound before the real job is sent."""
    from src.jobs.outbox_publisher import publish_notification_event
    event = {
        "id": uuid4(), "event_type": "notification.created",
        "payload": {"user_id": str(user_id), "notification_id": str(uuid4())},
    }
    # A probe is an isolated synthetic event. No database row is created.
    deadline = time.monotonic() + 15
    remaining = list(sockets)
    while remaining and time.monotonic() < deadline:
        publish_notification_event(event)
        for ws in list(remaining):
            try:
                data = json.loads(ws.recv(timeout=0.5))
                if data.get("event_id") == str(event["id"]):
                    remaining.remove(ws)
            except TimeoutError:
                pass
    assert not remaining, "One or more notification consumers are not ready"


def test_report_outbox_worker_end_to_end(cluster, clients, seeded, database):
    response = ok(clients.owner.post(f"/projects/{seeded.project_id}/reports"))
    report_id = response.json()["report_id"]
    def completed():
        rows = sql(database, """
            SELECT r.status, r.result, e.published_at
            FROM project_reports r
            JOIN outbox_events e ON e.event_type = 'report.requested'
              AND e.payload->>'report_id' = r.id::text
            WHERE r.id = %s
        """, (report_id,))
        if not rows:
            return None
        assert rows[0]["status"] != "failed", "The real Celery report job failed"
        return rows[0] if rows[0]["status"] == "completed" and rows[0]["published_at"] else None
    result = cluster.wait(completed, "report completion and outbox publication", timeout=90)
    assert result["result"] is not None
    ok(clients.owner.get(f"/reports/{report_id}"))


def create_assigned_task(clients, seeded, database):
    task_id, _ = new_task(clients.owner, database, seeded.project_id)
    ok(clients.owner.patch(f"/tasks/{task_id}/assign", json={
        "username": seeded.owner.username,
    }))
    return task_id


def trigger_deadlines():
    from src.jobs.tasks import check_upcoming_deadlines
    result = check_upcoming_deadlines.delay()
    return result.get(timeout=60)


def published_notification(cluster, database, task_id, user_id):
    def published():
        rows = sql(database, """
            SELECT n.id AS notification_id, e.id AS event_id, e.published_at
            FROM notifications n
            JOIN outbox_events e ON e.event_type = 'notification.created'
              AND e.payload->>'notification_id' = n.id::text
            WHERE n.task_id = %s AND n.user_id = %s
              AND n.notification_type = 'deadline'
        """, (task_id, user_id))
        assert len(rows) <= 1, "Duplicate notification or notification outbox event"
        return rows[0] if rows and rows[0]["published_at"] is not None else None
    return cluster.wait(published, "deadline notification publication", timeout=60)


def test_fanout_and_one_instance_failure(cluster, clients, seeded, database):
    with open_socket(cluster, "api1", clients.owner) as ws1:
        with open_socket(cluster, "api2", clients.owner) as ws2:
            probe_consumers([ws1, ws2], seeded.owner.id)
            task_id = create_assigned_task(clients, seeded, database)
            trigger_deadlines()
            event = published_notification(cluster, database, task_id, seeded.owner.id)
            first = wait_event(ws1, event["event_id"])
            second = wait_event(ws2, event["event_id"])
            assert first == second
            assert first["notification_id"] == str(event["notification_id"])

            # Repeating the job must not create another notification or event.
            trigger_deadlines()
            assert published_notification(cluster, database, task_id, seeded.owner.id) == event

        # The remaining process must keep its original socket alive.
        cluster.stop("api2")
        fresh_task = create_assigned_task(clients, seeded, database)
        trigger_deadlines()
        fresh_event = published_notification(cluster, database, fresh_task, seeded.owner.id)
        assert wait_event(ws1, fresh_event["event_id"])["notification_id"] == str(fresh_event["notification_id"])


def test_offline_notification_recovery(cluster, clients, seeded, database):
    # No WebSocket is open for this user here. The notification survives in DB.
    task_id = create_assigned_task(clients, seeded, database)
    trigger_deadlines()
    event = published_notification(cluster, database, task_id, seeded.owner.id)
    response = ok(clients.owner.get("/notifications", params={"page": 1, "limit": 100}))
    assert str(event["notification_id"]) in response.text
