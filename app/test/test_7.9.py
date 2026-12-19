"""Phase 7.9: independent timeout and broken-connection recovery tests.

Copy into TaskFlow/app and run:
    python test_phase_7_9.py

No PostgreSQL or real CacheX server required. A tiny local TCP server
speaks the relevant part of CacheX's binary protocol and deliberately
withholds responses to trigger real socket timeouts.
"""

import json
import socket
import struct
import threading
import time
import unittest

from src.cacheX.pool import ConnectionPool
from src.core.cacheHelpers import safe_get


def read_exact(sock, size):
    data = bytearray()
    while len(data) < size:
        chunk = sock.recv(size - len(data))
        if not chunk:
            raise EOFError("Test peer closed the socket")
        data.extend(chunk)
    return bytes(data)


class TestServer:
    """Tiny test-only server: each connection either stalls or returns JSON."""

    def __init__(self, actions):
        self.actions = list(actions)
        self.errors = []
        self.stopping = threading.Event()
        self.listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.listener.bind(("127.0.0.1", 0))
        self.listener.listen(5)
        self.listener.settimeout(0.1)
        self.port = self.listener.getsockname()[1]
        self.thread = threading.Thread(target=self.run, daemon=True)

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, exc_type, exc, tb):
        self.stopping.set()
        self.listener.close()
        self.thread.join(timeout=3)
        if self.thread.is_alive() and exc is None:
            raise RuntimeError("Test server did not shut down")
        if self.errors and exc is None:
            raise RuntimeError(f"Test server error: {self.errors[0]}")

    def run(self):
        while self.actions and not self.stopping.is_set():
            try:
                conn, _ = self.listener.accept()
            except socket.timeout:
                continue
            except OSError:
                if self.stopping.is_set():
                    return
                raise

            action = self.actions.pop(0)
            with conn:
                conn.settimeout(2)
                try:
                    if action == "idle":
                        # The acquisition test holds TCP open without a command.
                        conn.recv(1)
                        continue

                    length = struct.unpack("<I", read_exact(conn, 4))[0]
                    read_exact(conn, length)

                    if action == "stall":
                        # Send no response. Wait for the timed-out client to
                        # close its socket, then accept a replacement connection.
                        conn.recv(1)
                    elif action == "reply":
                        value = json.dumps({"recovered": True}).encode("utf-8")
                        body = b"\x02" + struct.pack("<I", len(value)) + value
                        conn.sendall(struct.pack("<I", len(body)) + body)
                    else:
                        raise ValueError(f"Unknown test action: {action}")
                except (EOFError, OSError) as error:
                    if not self.stopping.is_set():
                        self.errors.append(error)
                except Exception as error:
                    self.errors.append(error)


class TestPhase79(unittest.TestCase):
    def make_pool(self, server, socket_timeout, wait_timeout):
        return ConnectionPool(
            host="127.0.0.1",
            port=server.port,
            max_connections=1,
            timeout=socket_timeout,
            wait_timeout=wait_timeout,
        )

    def test_socket_timeout_reaches_client(self):
        with TestServer(["idle"]) as server:
            pool = self.make_pool(server, socket_timeout=0.35, wait_timeout=1.2)
            try:
                with pool.connection() as client:
                    self.assertAlmostEqual(client.sock.gettimeout(), 0.35, places=2)
                    self.assertEqual(pool.total_connections, 1)
            finally:
                pool.close()

    def test_pool_wait_timeout_is_independent(self):
        with TestServer(["idle"]) as server:
            # The socket timeout is intentionally much longer than the pool
            # wait timeout so using the wrong variable makes this test fail.
            pool = self.make_pool(server, socket_timeout=1.5, wait_timeout=0.15)
            try:
                with pool.connection() as first:
                    started = time.monotonic()
                    with self.assertRaises(TimeoutError):
                        pool.acquire()
                    elapsed = time.monotonic() - started

                    print(f"\nPool acquisition timed out after {elapsed * 1000:.1f} ms")
                    self.assertGreaterEqual(elapsed, 0.10)
                    self.assertLess(elapsed, 1.0, "Pool waited for socket timeout instead")
                    self.assertEqual(pool.total_connections, 1)

                # Releasing the checked-out client should let it be reused.
                with pool.connection() as second:
                    self.assertIs(first, second)
            finally:
                pool.close()

    def test_socket_timeout_discards_connection_and_recovers(self):
        with TestServer(["stall", "reply"]) as server:
            pool = self.make_pool(server, socket_timeout=0.20, wait_timeout=1.0)
            try:
                started = time.monotonic()
                with self.assertRaises(TimeoutError):
                    with pool.connection() as client:
                        first = client
                        client.get("test:timeout")
                elapsed = time.monotonic() - started

                print(f"\nSocket read timed out after {elapsed * 1000:.1f} ms")
                self.assertGreaterEqual(elapsed, 0.14)
                self.assertLess(elapsed, 1.0)
                self.assertIsNone(first.sock)
                self.assertEqual(pool.total_connections, 0)
                self.assertEqual(len(pool.available), 0)

                # Same pool, fresh TCP connection, valid protocol response.
                self.assertEqual(pool.get("test:recovery"), {"recovered": True})
                self.assertEqual(pool.total_connections, 1)
                self.assertEqual(len(pool.available), 1)
                self.assertIsNot(pool.available[0], first)
            finally:
                pool.close()
            self.assertEqual(pool.total_connections, 0)

    def test_safe_get_handles_real_socket_timeout(self):
        with TestServer(["stall", "reply"]) as server:
            pool = self.make_pool(server, socket_timeout=0.20, wait_timeout=1.0)
            try:
                self.assertIsNone(safe_get("test:offline", pool))
                self.assertEqual(pool.total_connections, 0)
                self.assertEqual(
                    safe_get("test:recovery", pool), {"recovered": True}
                )
            finally:
                pool.close()


if __name__ == "__main__":
    unittest.main(verbosity=2)
