"""TaskFlow Phase 8.6.6 live integration checks.

Run from TaskFlow/app on the Linux/WSL machine that hosts RabbitMQ.
Requires a disposable dev DB, API and Celery worker running, Beat and all
other outbox publishers stopped. This script restarts local RabbitMQ,
starts/stops its own publisher processes and creates new test reports.
No existing reports are reset. Test records are retained for inspection.
"""
import argparse
import logging
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
from getpass import getpass
from urllib.parse import urlsplit
from uuid import UUID

import httpx


def require(condition, message):
    if not condition:
        raise AssertionError(message)


def systemctl(action, service, sudo=False):
    command = (["sudo", "-n"] if sudo else []) + ["systemctl", action, service]
    subprocess.run(command, check=True, timeout=90)


class Suite:
    def __init__(self, args, api, pool, outbox, row_factory, directory):
        self.args, self.api, self.pool = args, api, pool
        self.outbox, self.row_factory = outbox, row_factory
        self.directory = Path(directory)
        self.processes = []
        self.logfiles = []
        self.ids = []
        self.broker_needs_start = False
        self.passed = 0

    def sql(self, query, params=(), one=False):
        with self.pool.connection() as conn:
            with conn.cursor(row_factory=self.row_factory) as cur:
                cur.execute(query, params)
                if cur.description:
                    return cur.fetchone() if one else cur.fetchall()

    def state(self, report_id):
        rows = self.sql("""
            SELECT r.id, r.status, r.attempts AS report_attempts, r.result,
                   e.id AS event_id, e.attempts AS publish_attempts,
                   e.published_at, e.next_attempt_at, e.error_message
            FROM project_reports r
            JOIN outbox_events e
              ON e.event_type = 'report.requested'
             AND e.payload->>'report_id' = r.id::text
            WHERE r.id = %s
        """, (report_id,))
        require(len(rows) == 1, f"Expected one report/event pair for {report_id}; got {len(rows)}")
        return rows[0]

    def create_report(self):
        response = self.api.post(f"/projects/{self.args.project_id}/reports")
        require(response.status_code in (200, 201, 202),
                f"POST report returned HTTP {response.status_code}; check auth, access and API logs")
        report_id = str(UUID(str(response.json()["report_id"])))
        self.ids.append(report_id)
        self.state(report_id)
        print(f"  Created test report {report_id}", flush=True)
        return report_id

    def start_publisher(self):
        path = self.directory / f"publisher-{len(self.logfiles)+1}.log"
        with path.open("w", encoding="utf-8") as output:
            proc = subprocess.Popen(
                [sys.executable, "-u", "-m", "src.jobs.outbox_publisher"],
                cwd=Path.cwd(), stdout=output, stderr=subprocess.STDOUT,
                stdin=subprocess.DEVNULL,
            )
        self.processes.append(proc)
        self.logfiles.append(path)
        return proc

    def check_publishers(self):
        for proc in self.processes:
            require(proc.poll() is None,
                    f"Publisher exited with code {proc.returncode}; see log tail")

    def stop_publishers(self):
        for proc in self.processes:
            if proc.poll() is None:
                proc.terminate()
        for proc in self.processes:
            try:
                proc.wait(timeout=12)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=5)
        self.processes.clear()

    def wait(self, description, predicate, timeout=None):
        deadline = time.monotonic() + (timeout or self.args.timeout)
        while True:
            self.check_publishers()
            value = predicate()
            if value:
                return value
            if time.monotonic() >= deadline:
                raise AssertionError(f"Timed out: {description}")
            time.sleep(0.5)

    def complete(self, report_id):
        def check():
            row = self.state(report_id)
            require(row["status"] != "failed", f"Report failed: {report_id}")
            if row["status"] == "completed" and row["published_at"] is not None:
                return row
        row = self.wait(f"report {report_id} to be published and completed", check)
        require(row["report_attempts"] == 1,
                f"Expected one execution of {report_id}, got {row['report_attempts']}")
        return row

    def passed_test(self, name):
        self.passed += 1
        print(f"PASS: {name}", flush=True)

    def test_normal(self):
        print("\n[1/5] Normal publication", flush=True)
        self.start_publisher()
        report_id = self.create_report()
        row = self.complete(report_id)
        require(row["publish_attempts"] == 1, "Unexpected normal publication retries")
        self.passed_test("API, publisher and worker completed a fresh report")

    def test_broker_outage(self):
        print("\n[2/5] RabbitMQ outage and recovery", flush=True)
        # Set flag before stopping, so finally also handles partial stop errors.
        self.broker_needs_start = True
        try:
            systemctl("stop", self.args.service, sudo=True)
            report_id = self.create_report()

            def failed_publish():
                row = self.state(report_id)
                require(row["status"] == "pending", "Report executed while broker was offline")
                require(row["published_at"] is None, "Offline publication marked successful")
                return row if row["publish_attempts"] >= 1 and row["error_message"] else None

            self.wait("publisher to record a failed broker publication", failed_publish)
            print("  API accepted request and outbox recorded publication failure", flush=True)
        finally:
            systemctl("start", self.args.service, sudo=True)
            self.broker_needs_start = False

        row = self.complete(report_id)
        require(row["publish_attempts"] >= 2, "Expected at least one failure and one success")
        self.passed_test("RabbitMQ outage did not lose the report; publisher recovered")

    def test_publisher_outage(self):
        print("\n[3/5] Publisher outage", flush=True)
        self.stop_publishers()
        ids = [self.create_report() for _ in range(3)]
        for report_id in ids:
            row = self.state(report_id)
            require(row["status"] == "pending" and row["published_at"] is None
                    and row["publish_attempts"] == 0,
                    "An external publisher or Beat is processing the test reports")
        self.start_publisher()
        for report_id in ids:
            self.complete(report_id)
        self.passed_test("Reports survived publisher downtime")

    def test_concurrent(self):
        print("\n[4/5] Concurrent publishers and row locks", flush=True)
        self.stop_publishers()
        ids = [self.create_report() for _ in range(6)]
        event_ids = {self.state(i)["event_id"] for i in ids}
        # Exercise the real data-layer function with two simultaneous transactions.
        # Keep the first lock while asking a second connection for an event.
        with self.pool.connection(timeout=5) as c1:
            with c1.transaction():
                first = self.outbox.getNextEvent(c1)
                require(first is not None and first["id"] in event_ids,
                        "Unexpected first event; stop external activity")
                with self.pool.connection(timeout=5) as c2:
                    with c2.transaction():
                        second = self.outbox.getNextEvent(c2)
                        require(second is not None and second["id"] in event_ids,
                                "SKIP LOCKED failed to return a second test event")
                        require(first["id"] != second["id"],
                                "Both transactions selected the same locked event")
        print("  PASS: two open transactions selected distinct events", flush=True)
        self.start_publisher()
        self.start_publisher()
        for report_id in ids:
            row = self.complete(report_id)
            require(row["publish_attempts"] == 1,
                    f"Unexpected publication retry for {report_id}")
        self.passed_test("Concurrent publishers processed six events; SKIP LOCKED verified")
        return ids[0]

    def test_duplicate(self, report_id):
        print("\n[5/5] Duplicate publication", flush=True)
        from src.jobs.celery_app import celery_app
        before = self.state(report_id)
        self.sql("""
            UPDATE outbox_events
            SET published_at = NULL, next_attempt_at = NOW()
            WHERE id = %s AND published_at IS NOT NULL
        """, (before["event_id"],))

        def republished():
            row = self.state(report_id)
            return row if (row["published_at"] is not None
                           and row["publish_attempts"] > before["publish_attempts"]) else None

        self.wait("duplicate event to be republished", republished)
        # The outbox deliberately publishes with ignore_result=True, so separately
        # send a duplicate with results enabled to observe actual worker handling.
        result = celery_app.send_task(
            "src.jobs.tasks.generate_project_report",
            kwargs={"report_id": report_id},
            ignore_result=False,
            retry=False,
        )
        observed = result.get(timeout=self.args.timeout)
        require(observed == before["result"], "Duplicate did not return the stored report")
        after = self.state(report_id)
        require(after["status"] == "completed"
                and after["report_attempts"] == before["report_attempts"]
                and after["result"] == before["result"],
                "Duplicate changed the completed report")
        self.passed_test("Republished event and observed duplicate worker result; report unchanged")

    def run(self):
        self.test_normal()
        self.test_broker_outage()
        self.test_publisher_outage()
        report_id = self.test_concurrent()
        self.test_duplicate(report_id)

    def print_logs(self):
        for path in self.logfiles:
            print(f"\n--- {path.name} (last 20 lines) ---", file=sys.stderr)
            try:
                lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
                print("\n".join(lines[-20:]), file=sys.stderr)
            except OSError:
                pass

    def cleanup(self):
        self.stop_publishers()
        if self.broker_needs_start:
            print("Restoring RabbitMQ...", flush=True)
            systemctl("start", self.args.service, sudo=True)
            self.broker_needs_start = False


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project-id", help="UUID of a disposable development project")
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    parser.add_argument("--cookie-name", default="access_token")
    parser.add_argument("--bearer", action="store_true", help="Use Authorization header instead of cookie")
    parser.add_argument("--service", default="rabbitmq", help="Local systemd RabbitMQ unit")
    parser.add_argument("--timeout", type=int, default=120, help="Seconds to wait per operation")
    parser.add_argument("--allow-broker-restart", action="store_true",
                        help="Confirm local dev only; allow stopping and starting RabbitMQ")
    args = parser.parse_args()
    if not args.allow_broker_restart:
        parser.error("This test interrupts RabbitMQ. Use --allow-broker-restart ONLY on a disposable local setup.")
    if urlsplit(args.base_url).hostname not in ("127.0.0.1", "localhost", "::1"):
        parser.error("Only a local API URL is allowed")
    if args.timeout < 10:
        parser.error("--timeout must be at least 10")
    if not Path("src/jobs/outbox_publisher.py").is_file():
        parser.error("Run from TaskFlow/app, with src/jobs/outbox_publisher.py implemented")
    args.project_id = str(UUID(args.project_id or input("Development project UUID: ").strip()))
    token = os.getenv("TASKFLOW_TOKEN") or getpass("Paste your login cookie value (or bearer token): ").strip()
    require(bool(token), "Missing login token")

    from psycopg.rows import dict_row
    from src.data.database import pool
    from src.data import outboxData

    cookie = {} if args.bearer else {args.cookie_name: token}
    headers = {"Authorization": f"Bearer {token}"} if args.bearer else {}
    logging.getLogger("httpx").setLevel(logging.WARNING)
    print("Checking RabbitMQ and API...", flush=True)
    systemctl("is-active", args.service)
    # Confirm sudo permission now, before any reports are created.
    subprocess.run(["sudo", "-n", "-v"], check=True, timeout=10)
    with httpx.Client(base_url=args.base_url, cookies=cookie, headers=headers,
                      timeout=15, trust_env=False) as api:
        response = api.get(f"/projects/{args.project_id}/tasks", params={"limit": 1})
        require(response.status_code == 200,
                f"API preflight HTTP {response.status_code}; verify cookie name/value and project access")

        pool.open(wait=True)
        try:
            with tempfile.TemporaryDirectory(prefix="taskflow-outbox-") as logs:
                suite = Suite(args, api, pool, outboxData, dict_row, logs)
                try:
                    count = suite.sql(
                        "SELECT count(*) AS n FROM outbox_events WHERE published_at IS NULL",
                        one=True
                    )["n"]
                    require(count == 0, "Existing unpublished events found. Drain them first and stop external publishers.")
                    suite.run()
                    print(f"\nALL {suite.passed}/5 OUTBOX INTEGRATION TESTS PASSED", flush=True)
                except (Exception, KeyboardInterrupt) as e:
                    print(f"\nFAIL after {suite.passed}/5 tests: {e}", file=sys.stderr)
                    suite.print_logs()
                    return 1
                finally:
                    try:
                        suite.cleanup()
                    finally:
                        print("\nTest reports retained for inspection:", flush=True)
                        for report_id in suite.ids:
                            print(f"  {report_id}")
        finally:
            pool.close()
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (Exception, KeyboardInterrupt) as exc:
        print(f"Test stopped: {exc}", file=sys.stderr)
        sys.exit(1)
