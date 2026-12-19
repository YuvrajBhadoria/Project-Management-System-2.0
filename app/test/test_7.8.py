"""TaskFlow Phase 7.8 regression tests.

Copy this file into TaskFlow/app and run:
    python test_phase_7_8.py

No actual task records are read or changed. Database operations and
authorization responses are mocked. The socket refusal test uses a real
ConnectionPool with a private, non-listening loopback port.

Optional real CacheX shutdown/restart test:
    python test_phase_7_8.py --live
Start CacheX first and use another terminal to stop/restart it when prompted.
Use your normal TaskFlow environment/configuration.
"""

import argparse
import os
import socket
import unittest
from unittest.mock import Mock, patch
from uuid import uuid4

from fastapi import HTTPException

from src.cacheX.pool import ConnectionPool
from src.core.cacheHelpers import safe_get, safe_set, safe_delete
from src.service import taskService as service


class TestPhase78(unittest.TestCase):
    def setUp(self):
        self.task_id = uuid4()
        self.project_id = uuid4()
        self.user_id = uuid4()
        self.key = f"task:{self.task_id}"
        self.task = {
            "id": self.task_id,
            "project_id": self.project_id,
            "created_by": self.user_id,
            "title": "Phase 7.8 test",
            "status": "todo",
        }
        self.cached_task = {
            k: str(v) if k in ("id", "project_id", "created_by") else v
            for k, v in self.task.items()
        }
        self.cache = Mock(spec=["get", "set", "delete"])
        self.cache.get.return_value = None
        self.cache.set.return_value = None  # SET can return TAG_NIL.
        self.cache.delete.return_value = 0  # Missing key is still valid.

    def test_helpers_preserve_empty_values_and_success(self):
        for value in ([], {}, 0, False, ""):
            self.cache.get.return_value = value
            self.assertEqual(safe_get(self.key, self.cache), value)
        self.assertTrue(safe_set(self.key, self.task, self.cache))
        self.assertTrue(safe_delete(self.key, self.cache))

    def test_helpers_handle_network_and_protocol_errors(self):
        for error in (ConnectionRefusedError("offline"),
                      EOFError("connection closed"),
                      TimeoutError("socket timeout"),
                      ValueError("message too long")):
            with self.subTest(error=type(error).__name__):
                self.cache.get.side_effect = error
                self.cache.set.side_effect = error
                self.cache.delete.side_effect = error
                self.assertIsNone(safe_get(self.key, self.cache))
                self.assertFalse(safe_set(self.key, self.task, self.cache))
                self.assertFalse(safe_delete(self.key, self.cache))

    def test_cache_hit_still_checks_authorization(self):
        self.cache.get.return_value = self.cached_task
        with patch.object(service.taskData, "getTaskById", autospec=True) as db, \
             patch.object(service, "checkProjectAccess") as access:
            self.assertEqual(
                service.getTaskDetails(self.task_id, self.user_id, self.cache),
                self.cached_task,
            )
            db.assert_not_called()
            access.assert_called_once_with(self.project_id, self.user_id)

    def test_cache_miss_reads_database_and_populates_cache(self):
        with patch.object(service.taskData, "getTaskById", return_value=self.task) as db, \
             patch.object(service, "checkProjectAccess") as access:
            result = service.getTaskDetails(self.task_id, self.user_id, self.cache)
        self.assertEqual(result, self.task)
        db.assert_called_once_with(self.task_id)
        access.assert_called_once_with(self.project_id, self.user_id)
        self.cache.set.assert_called_once_with(self.key, self.task, ttl_ms=30000)

    def test_offline_get_and_set_fall_back_to_database(self):
        self.cache.get.side_effect = ConnectionRefusedError("CacheX offline")
        self.cache.set.side_effect = ConnectionRefusedError("CacheX offline")
        with patch.object(service.taskData, "getTaskById", return_value=self.task) as db, \
             patch.object(service, "checkProjectAccess"):
            result = service.getTaskDetails(self.task_id, self.user_id, self.cache)
        self.assertEqual(result, self.task)
        db.assert_called_once_with(self.task_id)
        self.cache.set.assert_called_once()

    def test_oversized_cache_write_does_not_break_get(self):
        self.cache.set.side_effect = ValueError("Message too long")
        with patch.object(service.taskData, "getTaskById", return_value=self.task), \
             patch.object(service, "checkProjectAccess"):
            self.assertEqual(
                service.getTaskDetails(self.task_id, self.user_id, self.cache),
                self.task,
            )

    def test_not_found_remains_404_during_outage(self):
        self.cache.get.side_effect = ConnectionRefusedError("offline")
        with patch.object(service.taskData, "getTaskById", return_value=None), \
             patch.object(service, "checkProjectAccess") as access:
            with self.assertRaises(HTTPException) as raised:
                service.getTaskDetails(self.task_id, self.user_id, self.cache)
        self.assertEqual(raised.exception.status_code, 404)
        access.assert_not_called()
        self.cache.set.assert_not_called()

    def test_forbidden_remains_403_on_cache_hit_and_failure(self):
        for cached in (True, False):
            with self.subTest(cached=cached):
                self.cache.get.side_effect = (
                    None if cached else ConnectionRefusedError("offline")
                )
                self.cache.get.return_value = self.cached_task
                with patch.object(service.taskData, "getTaskById", return_value=self.task), \
                     patch.object(service, "checkProjectAccess",
                                  side_effect=HTTPException(status_code=403, detail="Denied")):
                    with self.assertRaises(HTTPException) as raised:
                        service.getTaskDetails(self.task_id, self.user_id, self.cache)
                    self.assertEqual(raised.exception.status_code, 403)
        self.cache.set.assert_not_called()

    def project_tasks(self):
        return service.getProjectTasks(
            self.project_id, self.user_id, 1, 20, None, None, None, self.cache
        )

    def test_version_lookup_failure_bypasses_all_list_caching(self):
        # If a second cache read happens, pretend it returns an obsolete list.
        self.cache.get.side_effect = [
            ConnectionRefusedError("version lookup failed"),
            [{"title": "STALE - must never be returned"}],
        ]
        fresh = [self.task]
        with patch.object(service.taskData, "getProjectTasks", return_value=fresh) as db, \
             patch.object(service, "checkProjectAccess") as access:
            self.assertEqual(self.project_tasks(), fresh)
        access.assert_called_once_with(self.project_id, self.user_id)
        db.assert_called_once()
        self.cache.get.assert_called_once()
        self.cache.set.assert_not_called()

    def test_empty_cached_list_is_a_hit(self):
        self.cache.get.side_effect = ["valid-version", []]
        with patch.object(service.taskData, "getProjectTasks") as db, \
             patch.object(service, "checkProjectAccess"):
            self.assertEqual(self.project_tasks(), [])
        db.assert_not_called()
        self.cache.set.assert_not_called()

    def test_update_survives_failed_invalidation(self):
        updated = {**self.task, "title": "Updated"}
        self.cache.delete.side_effect = ConnectionRefusedError("offline")
        self.cache.set.side_effect = ConnectionRefusedError("offline")
        with patch.object(service.taskData, "getTaskById", return_value=self.task), \
             patch.object(service, "checkProjectAccess", return_value=({}, {"role": "owner"})), \
             patch.object(service.taskData, "updateTask", return_value=updated) as db:
            result = service.updateTask(
                self.task_id, {"title": "Updated"}, self.user_id, self.cache
            )
        self.assertEqual(result, updated)
        db.assert_called_once()
        self.cache.delete.assert_called_once_with(self.key)
        self.cache.set.assert_called_once()
        self.assertEqual(
            self.cache.set.call_args.args[0],
            f"project:{self.project_id}:tasks:version",
        )

    def test_real_tcp_refusal_with_original_pool(self):
        # Hold an ephemeral port open without listening. No external server
        # can claim this port, and connecting to it must fail.
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as unused:
            unused.bind(("127.0.0.1", 0))
            port = unused.getsockname()[1]
            pool = ConnectionPool(host="127.0.0.1", port=port, max_connections=1)
            try:
                with patch.object(service.taskData, "getTaskById", return_value=self.task), \
                     patch.object(service, "checkProjectAccess"):
                    self.assertEqual(
                        service.getTaskDetails(self.task_id, self.user_id, pool),
                        self.task,
                    )
                self.assertEqual(pool.total_connections, 0)
            finally:
                pool.close()


def live_shutdown_restart():
    """Exercise the actual pool and CacheX with fake TaskFlow records."""
    task_id, project_id, user_id = uuid4(), uuid4(), uuid4()
    key = f"task:{task_id}"
    row = {"id": task_id, "project_id": project_id, "title": "Live test"}
    pool = ConnectionPool(
        host=os.getenv("CACHEX_HOST", "127.0.0.1"),
        port=int(os.getenv("CACHEX_PORT", "1234")),
        max_connections=1,
    )
    try:
        pool.set(key, row, ttl_ms=30000)
        with patch.object(service.taskData, "getTaskById", return_value=row) as db, \
             patch.object(service, "checkProjectAccess"):
            result = service.getTaskDetails(task_id, user_id, pool)
            assert result["title"] == row["title"]
            db.assert_not_called()
            print("PASS: live CacheX hit")
            input("Stop CacheX in another terminal, then press Enter: ")
            # Confirm the server really is unavailable before testing fallback.
            try:
                pool.get(key)
            except (OSError, EOFError, ValueError):
                pass
            else:
                raise AssertionError("CacheX still responded. Stop it before running the live test.")
            assert service.getTaskDetails(task_id, user_id, pool) == row
            db.assert_called_once_with(task_id)
            print("PASS: real server outage falls back to database operation")
            input("Restart CacheX, then press Enter: ")
            pool.set(key, row, ttl_ms=30000)
            db.reset_mock()
            assert service.getTaskDetails(task_id, user_id, pool)["title"] == row["title"]
            db.assert_not_called()
            print("PASS: same connection pool recovered and cache hits resumed")
    finally:
        safe_delete(key, pool)
        pool.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", action="store_true", help="also test a real CacheX restart")
    args = parser.parse_args()
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(TestPhase78)
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    if not result.wasSuccessful():
        raise SystemExit(1)
    if args.live:
        live_shutdown_restart()
    print("Phase 7.8 selected checks passed.")
